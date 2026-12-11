# Перевірка відповідності UML-діаграм реалізованому коду

**Проєкт:** Система управління послугами хімчистки (варіант 12)
**Дата:** 11.12.2026 (день 19), після виправлення дефектів BUG-01..03

Кожну діаграму порівняно з кодом. Де можна, порівняння виконує автоматизований тест `tests/test_documentation.py`. Тест читає вихідний файл діаграми (`.dot`, `.mmd`, `.sql`) і зіставляє його з кодом. Якщо код зміниться, а діаграма ні, тест не пройде.

## 1. Підсумок

| Діаграма | Файл | З чим порівнювали | Спосіб | Результат | Що змінено |
|---|---|---|---|---|---|
| Use Case | [use-case.png](use-case.png) | пункти головного меню `ConsoleApp.run()` | вручну | була розбіжність | додано прецедент «Змінити склад замовлення» |
| Class | [class-diagram.png](class-diagram.png) | класи, атрибути й публічні методи в коді | автотест: повторна генерація `tools/gen_class_diagram.py` | була розбіжність | діаграму перегенеровано: у `Order` з'явилися `is_full()` і `ensure_can_add_item()` |
| ER | [er-diagram.png](er-diagram.png) | `database.SCHEMA` (фактична схема SQLite) | автотест: таблиці, стовпці, зовнішні ключі | відповідає | — |
| SQL-схема | [schema.sql](schema.sql) | `database.SCHEMA` | автотест | відповідає | — |
| State Machine | [state-diagram.png](state-diagram.png) | `ALLOWED_TRANSITIONS`, початковий і кінцеві стани | автотест | відповідає | — |
| Патерн Strategy | [pattern-diagram.png](pattern-diagram.png) | класи `pricing.py` та їх успадкування | автотест | відповідає | — |
| Sequence: оформлення замовлення | [sequence-order.png](sequence-order.png) | виклики методів `ConsoleApp`, `DryCleaningService`, `Order`, `Database` | автотест: кожен виклик на діаграмі існує в класі | **нова** | створено |
| Sequence: видача замовлення | [sequence-issue.png](sequence-issue.png) | те саме | автотест | **нова** | створено |

## 2. Знайдені розбіжності та їх усунення

### 2.1. Немає діаграм послідовності

Рівень I передбачає діаграму послідовності, але в `docs/` її не було. Тепер є дві, обидві побудовано за фактичним кодом:

- [sequence-order.png](sequence-order.png) (джерело [sequence-order.mmd](sequence-order.mmd)): основний сценарій «Оформлення замовлення». Показано взаємодію `ConsoleApp` → `DryCleaningService` → `Order` → стратегії `Tariff`/`DiscountPolicy` → `Database` → SQLite. На діаграмі видно цикл додавання речей з обмеженням 20 речей (виправлення BUG-01), одну транзакцію з INSERT у 4–5 таблиць, `COMMIT` або `ROLLBACK` з перекладом помилки.
- [sequence-issue.png](sequence-issue.png) (джерело [sequence-issue.mmd](sequence-issue.mmd)): «Видача замовлення». Спочатку перевіряється статус, далі `issue_order`: UPDATE з умовою `WHERE status='READY'`, перевірка тригерами, INSERT оплати та історії.

Діаграми в форматі Mermaid. Перегенерувати PNG можна командою `mmdc -i docs/sequence-order.mmd -o docs/sequence-order.png`.

### 2.2. Use Case: немає прецеденту «Змінити склад замовлення»

У головному меню є пункт «5. Змінити склад замовлення» (додати або видалити річ, змінити терміновість, вимоги FR-17, BR-07, E-15). На діаграмі прецедентів його не було. Прецедент додано й пов'язано з актором «Приймальник». Тепер 9 прецедентів діаграми відповідають 9 пунктам головного меню:

| Пункт меню | Прецедент | Актор |
|---|---|---|
| 1. Клієнти | Керувати клієнтами | Приймальник |
| 2. Прайс-лист послуг | Керувати прайс-листом | Адміністратор |
| 3. Оформити замовлення | Оформити замовлення | Приймальник |
| 4. Перегляд і пошук замовлень | Пошук і фільтрація замовлень | Приймальник |
| 5. Змінити склад замовлення | Змінити склад замовлення (**додано**) | Приймальник |
| 6. Змінити статус замовлення | Змінити статус замовлення | Приймальник |
| 7. Скасувати замовлення | Скасувати замовлення | Приймальник |
| 8. Видати замовлення клієнту | Видати замовлення | Приймальник |
| 9. Прострочені замовлення | Перегляд прострочених замовлень | Адміністратор |

Адміністратор успадковує всі можливості приймальника (узагальнення на діаграмі).

### 2.3. Class Diagram: нові методи після виправлення BUG-01/BUG-02

Виправлення додало до `Order` два методи. Діаграму перегенеровано з коду:

```bash
python tools/gen_class_diagram.py
dot -Tpng -Gdpi=110 docs/class-diagram.dot -o docs/class-diagram.png
```

Інших змін у діаграмі немає. Автотест `test_class_diagram_is_generated_from_current_code` запускає генератор на копії проєкту й перевіряє, що результат збігається з `docs/class-diagram.dot`.

## 3. Діаграми без змін

- **ER-діаграма.** 7 таблиць, усі стовпці та 6 зовнішніх ключів збігаються зі схемою, яку створює `database.py`. Порядок рядків у деяких таблицях на діаграмі відрізняється від порядку в `CREATE TABLE`. Це лише оформлення, тому тест порівнює набори стовпців.
- **`schema.sql`** створює ту саму структуру, що й `database.SCHEMA`: таблиці, стовпці й зовнішні ключі однакові.
- **State Machine.** Переходи `ACCEPTED→IN_PROGRESS`, `ACCEPTED→CANCELLED`, `IN_PROGRESS→READY`, `READY→ISSUED`, початковий стан `ACCEPTED`, кінцеві `ISSUED` і `CANCELLED` збігаються з `models.ALLOWED_TRANSITIONS`. Тригер `trg_orders_status_transition` перевіряє ті самі переходи (тест `test_db_trigger_matches_model_for_all_pairs` у `test_states.py`).
- **Патерн Strategy.** `Tariff` → `StandardTariff`, `UrgentTariff`; `DiscountPolicy` → `NoDiscount`, `RegularClientDiscount`; методи `apply_price`, `term_days`, `applies_to`, `discount` існують у коді.

## 4. Перевірка

```text
$ python -m unittest tests.test_documentation -v
test_class_diagram_is_generated_from_current_code ... ok
test_foreign_keys_match_database ... ok
test_schema_sql_matches_database_module ... ok
test_tables_and_columns_match_database ... ok
test_strategy_classes_exist ... ok
test_links_in_readme_point_to_existing_files ... ok
test_order_creation_diagram ... ok
test_order_issue_diagram ... ok
test_transitions_match_model ... ok

Ran 9 tests

OK
```
