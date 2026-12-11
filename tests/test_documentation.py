"""Відповідність документації та UML-діаграм реалізованому коду (день 19).

Тести читають вихідні файли діаграм у docs/ і порівнюють їх зі справжнім кодом:
ER-діаграму — зі схемою SQLite, діаграму станів — з ALLOWED_TRANSITIONS,
діаграму класів — з результатом генератора tools/gen_class_diagram.py,
діаграми послідовності — з методами класів. Якщо код зміниться, а діаграма ні,
тест не пройде.

Запуск: python -m unittest discover -s tests -v
"""

import html
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
sys.path.insert(0, str(ROOT))

import database  # noqa: E402
import main  # noqa: E402
import models  # noqa: E402
import pricing  # noqa: E402
import services  # noqa: E402


def read(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def sqlite_tables(script: str) -> dict[str, list[str]]:
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(script)
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        return {t: [r[1] for r in conn.execute(f"PRAGMA table_info({t})")] for t in names}
    finally:
        conn.close()


def sqlite_foreign_keys(script: str) -> set[tuple[str, str, str]]:
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(script)
        result = set()
        for (table,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
            for row in conn.execute(f"PRAGMA foreign_key_list({table})"):
                result.add((table, row[3], row[2]))            # (таблиця, стовпець, на яку посилається)
        return result
    finally:
        conn.close()


class ErDiagramTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        text = read("er-diagram.dot")
        cls.tables: dict[str, list[str]] = {}
        cls.fks: set[tuple[str, str, str]] = set()
        for name, body in re.findall(r"^  (\w+) \[label=<(.*?)>\];", text, re.S | re.M):
            rows = re.findall(r"<tr><td[^>]*>(?:<b>([^<]*)</b> )?(\w+)</td><td[^>]*>([^<]*)</td></tr>", body)
            cls.tables[name] = [column for _, column, _ in rows]
            for keys, column, type_text in rows:
                if "FK" in keys:
                    cls.fks.add((name, column, html.unescape(type_text).split("→")[1].strip()))

    def test_tables_and_columns_match_database(self):
        # порядок рядків на діаграмі може відрізнятися від порядку стовпців у CREATE TABLE
        as_sets = lambda tables: {t: set(cols) for t, cols in tables.items()}   # noqa: E731
        self.assertEqual(as_sets(self.tables), as_sets(sqlite_tables(database.SCHEMA)))

    def test_foreign_keys_match_database(self):
        self.assertEqual(self.fks, sqlite_foreign_keys(database.SCHEMA))

    def test_schema_sql_matches_database_module(self):
        script = read("schema.sql")
        self.assertEqual(sqlite_tables(script), sqlite_tables(database.SCHEMA))
        self.assertEqual(sqlite_foreign_keys(script), sqlite_foreign_keys(database.SCHEMA))


class StateDiagramTests(unittest.TestCase):

    def test_transitions_match_model(self):
        edges = set(re.findall(r"^  (\w+) -> (\w+)", read("state-diagram.dot"), re.M))
        expected = {(a.name, b.name) for a, targets in models.ALLOWED_TRANSITIONS.items() for b in targets}
        expected.add(("start", models.INITIAL_STATUS.name))
        expected |= {(s.name, "end") for s in models.OrderStatus if s.is_final}
        self.assertEqual(edges, expected)


class ClassDiagramTests(unittest.TestCase):

    def test_class_diagram_is_generated_from_current_code(self):
        """Генератор, запущений на копії проєкту, дає той самий class-diagram.dot, що в docs/."""
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp)
            for py in ROOT.glob("*.py"):
                shutil.copy(py, copy)
            (copy / "tools").mkdir()
            (copy / "docs").mkdir()
            shutil.copy(ROOT / "tools" / "gen_class_diagram.py", copy / "tools")
            result = subprocess.run([sys.executable, str(copy / "tools" / "gen_class_diagram.py")],
                                    capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            generated = (copy / "docs" / "class-diagram.dot").read_text(encoding="utf-8")
        self.assertEqual(generated, read("class-diagram.dot"))


class PatternDiagramTests(unittest.TestCase):

    def test_strategy_classes_exist(self):
        text = read("pattern-diagram.dot")
        for name in ("Tariff", "StandardTariff", "UrgentTariff",
                     "DiscountPolicy", "NoDiscount", "RegularClientDiscount"):
            with self.subTest(name):
                self.assertIn(name, text)
                self.assertTrue(hasattr(pricing, name))
        self.assertTrue(issubclass(pricing.UrgentTariff, pricing.Tariff))
        self.assertTrue(issubclass(pricing.RegularClientDiscount, pricing.DiscountPolicy))
        for method in ("apply_price", "term_days"):
            self.assertIn(f"+{method}(", text)
            self.assertTrue(hasattr(pricing.Tariff, method))


class SequenceDiagramTests(unittest.TestCase):
    """Кожен виклик методу на діаграмі послідовності існує у відповідному класі."""

    TARGETS = {
        "UI": [main.ConsoleApp],
        "S": [services.DryCleaningService],
        "O": [models.Order, models.OrderItem, models.Client, models],
        "P": [pricing.Tariff, pricing.DiscountPolicy, pricing],
        "DB": [database.Database],
    }

    def check(self, name: str) -> int:
        checked = 0
        for target, text in re.findall(r"^\s*\w+->>(\w+): (.*)$", read(name), re.M):
            for call in re.findall(r"\b([A-Za-z_]\w*)\(", text):
                owners = self.TARGETS.get(target)
                if owners is None:
                    continue
                with self.subTest(diagram=name, call=call):
                    self.assertTrue(any(hasattr(owner, call) for owner in owners),
                                    f"{call}() не знайдено для учасника {target}")
                checked += 1
        return checked

    def test_order_creation_diagram(self):
        self.assertGreater(self.check("sequence-order.mmd"), 15)

    def test_order_issue_diagram(self):
        self.assertGreaterEqual(self.check("sequence-issue.mmd"), 5)


class ReadmeTests(unittest.TestCase):

    def test_links_in_readme_point_to_existing_files(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        links = re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", text)
        self.assertGreater(len(links), 10)
        for link in links:
            if link.startswith("http"):
                continue
            with self.subTest(link):
                self.assertTrue((ROOT / link).exists(), link)


if __name__ == "__main__":
    unittest.main()
