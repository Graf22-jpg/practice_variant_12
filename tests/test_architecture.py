"""Перевірка розподілу відповідальностей між модулями (docs/integration-check.md).

Тести аналізують код (модуль ast) і перевіряють, що бізнес-логіка
відокремлена від SQLite та від консольного інтерфейсу.
Запуск: python -m unittest discover tests
"""

import ast
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_MODULES = {"models", "pricing", "services", "database", "console", "main", "demo_data"}


def parse(module: str) -> ast.Module:
    with open(os.path.join(ROOT, f"{module}.py"), encoding="utf-8") as f:
        return ast.parse(f.read())


def imported_modules(module: str) -> set[str]:
    """Модулі, які імпортуються під час виконання (без блоків if TYPE_CHECKING)."""
    names = set()
    for node in parse(module).body:
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def called_functions(module: str) -> set[str]:
    return {node.func.id for node in ast.walk(parse(module))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}


def string_constants(module: str) -> list[str]:
    return [node.value for node in ast.walk(parse(module))
            if isinstance(node, ast.Constant) and isinstance(node.value, str)]


class LayerSeparationTests(unittest.TestCase):

    def test_business_logic_does_not_depend_on_sqlite(self):
        """models.py і pricing.py — чиста предметна логіка: без БД, сервісів та інтерфейсу."""
        for module in ("models", "pricing"):
            with self.subTest(module):
                forbidden = imported_modules(module) & {"sqlite3", "database", "services", "console", "main"}
                self.assertEqual(forbidden, set())

    def test_business_logic_does_not_print_or_read_input(self):
        for module in ("models", "pricing", "services", "database"):
            with self.subTest(module):
                self.assertEqual(called_functions(module) & {"print", "input"}, set())

    def test_database_layer_knows_nothing_about_domain(self):
        self.assertEqual(imported_modules("database") & PROJECT_MODULES, set())

    def test_console_helpers_are_domain_independent(self):
        self.assertEqual(imported_modules("console") & {"sqlite3", "services", "main", "pricing"}, set())

    def test_user_interface_contains_no_sql(self):
        self.assertNotIn("sqlite3", imported_modules("main"))
        sql_words = ("SELECT ", "INSERT INTO", "UPDATE ", "DELETE FROM", "CREATE TABLE")
        for text in string_constants("main") + string_constants("console"):
            with self.subTest(text=text[:40]):
                self.assertFalse(any(word in text for word in sql_words))

    def test_dependency_direction(self):
        """Залежності спрямовані «вниз»: main -> services -> models -> pricing; database окремо."""
        self.assertNotIn("services", imported_modules("models"))
        self.assertNotIn("main", imported_modules("services"))
        self.assertNotIn("models", imported_modules("pricing"))

    def test_models_import_does_not_load_sqlite(self):
        """Бізнес-правила працюють без бази: імпорт models не завантажує sqlite3."""
        code = "import sys, models; print('sqlite3' in sys.modules)"
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), "False")


if __name__ == "__main__":
    unittest.main()
