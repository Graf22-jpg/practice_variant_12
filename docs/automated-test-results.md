# Результати автоматизованого тестування (unittest)

**Проєкт:** Система управління послугами хімчистки (варіант 12)
**Дата запуску:** 11.12.2026
**Середовище:** Linux, Python 3.10.12, лише стандартна бібліотека (`unittest`, `sqlite3`, `tempfile`, `subprocess`)
**Команда запуску** (з кореневої папки проєкту):

```bash
python -m unittest discover -s tests -v
```

> **Оновлення (день 19).** Дефекти BUG-01..03 виправлено, тести дефектів тепер проходять, додано тести відповідності документації. Актуальний результат: **118 тестів, усі `ok`**. Див. [розділ 9](#9-повторний-запуск-після-виправлення-дефектів-день-19). Розділи 1–8 описують запуск дня 18.

## 1. Підсумок

| Показник | Значення |
|---|---|
| Усього тестів | **104** |
| Пройшли (`ok`) | **101** |
| Очікувані падіння (`expected failure`), відомі дефекти BUG-01..03 | **3** |
| Неочікувані падіння (`FAIL`) | 0 |
| Помилки виконання (`ERROR`) | 0 |
| Час виконання | ≈ 3,3 с |
| Підсумковий рядок unittest | `OK (expected failures=3)` |

Набір запущено **двічі поспіль**, обидва рази результат однаковий (`Ran 104 tests`, `OK (expected failures=3)`, код виходу 0). Отже, тести можна запускати повторно: вони не залежать від порядку запуску і від даних попереднього запуску.

## 2. Тестові файли

На цьому етапі додано чотири нові файли (47 тестів). Решту 57 тестів написано на попередніх днях.

| Файл | Що перевіряє | Тестів | Нові |
|---|---|---|---|
| `tests/test_models.py` | класи `Client`, `Service`, `OrderItem`, `Order` (без бази даних) | 18 | так |
| `tests/test_services.py` | бізнес-логіка `DryCleaningService` на базі `:memory:` | 14 | так |
| `tests/test_database.py` | модуль `database.py`: таблиці, тригери, транзакції, обмеження, збереження у файлі | 12 | так |
| `tests/test_known_bugs.py` | відкриті дефекти BUG-01..03 з `docs/bug-reports.md` | 3 | так |
| `tests/test_pricing.py` | патерн Strategy: тарифи та знижки | 10 | — |
| `tests/test_states.py` | модель станів замовлення та тригер SQLite | 12 | — |
| `tests/test_validation.py` | перевірка введення та обробка помилок БД | 12 | — |
| `tests/test_search.py` | пошук, фільтрація, сортування | 12 | — |
| `tests/test_architecture.py` | розділення шарів програми | 7 | — |
| `tests/test_integration.py` | 4 наскрізні сценарії через запуск `main.py` | 4 | — |
| **Разом** | | **104** | 47 нових + 57 попередніх |

## 3. Відповідність вимогам рівня 10–12 балів

Потрібно щонайменше 8 тестів: по 2 на класи, бізнес-логіку, помилки та SQLite. Нижче наведено частину тестів, що закривають кожну категорію (повний список — у розділі 5).

| Категорія | Вимога | Є | Приклади тестів |
|---|---|---|---|
| Класи | ≥ 2 | 18 | `test_client_is_created_with_normalized_phone`, `test_update_and_deactivate`, `test_price_uses_material_coefficient`, `test_adding_and_removing_items_recalculates_total_and_date` |
| Бізнес-логіка | ≥ 2 | 14 + 10 + 12 | `test_regular_client_discount_after_fifth_issue` (BR-05), `test_save_order_writes_all_related_tables`, `test_editing_order_updates_stored_total` (BR-04, терміновість ×1,5), `test_overdue_list_uses_ready_date` |
| Помилки | ≥ 2 | 12 + окремі тести в нових файлах | `test_failed_update_keeps_old_data`, `test_duplicate_service_is_rejected`, `test_last_item_cannot_be_removed`, `test_issue_requires_ready_status`, `test_phone_must_stay_unique_on_update`, `test_get_missing_client_raises_not_found` |
| SQLite | ≥ 2 | 12 + 14 + інші | `test_initialize_creates_tables_and_triggers`, `test_foreign_keys_are_enabled`, `test_transaction_rolls_back_on_sqlite_error`, `test_data_persistence_after_reopen`, `test_ukrainian_collation` |

## 4. Як побудовано тести

- **Принцип AAA (Arrange – Act – Assert).** Спочатку готуються дані (часто в `setUp`), потім виконується одна дія, потім перевіряється результат. Приклад:

  ```python
  def test_removing_service_recalculates_price(self):
      item = OrderItem("Пальто", Material.NORMAL, "чорне")   # Arrange
      item.add_service(self.dry)
      item.add_service(self.stain)
      item.remove_service(self.stain)                         # Act
      self.assertEqual(item.price, Decimal("300.00"))         # Assert
  ```

- **`setUp` / `tearDown`.** Для кожного тесту створюється новий об'єкт або нова база, а після тесту з'єднання закривається. Тести не залежать один від одного.
- **Окрема тестова база.** Тести SQLite і бізнес-логіки використовують `Database(":memory:")` (база в оперативній пам'яті) або тимчасову папку `tempfile.TemporaryDirectory()`, яку буде видалено. Основну базу `chemclean.db` тести не відкривають.
- **Перевірка збереження даних** (`test_data_persistence_after_reopen`): у тимчасовий файл записується клієнт, з'єднання закривається, база відкривається повторно, і перевіряється, що клієнт залишився.
- **Перевірка винятків** — через `with self.assertRaises(...)`, а також перевіряється, що після помилки дані не змінилися (наприклад, `test_failed_update_keeps_old_data`, `test_transaction_rolls_back_on_sqlite_error`).
- **`subTest`** застосовано там, де одна перевірка повторюється для кількох значень (три матеріали, кілька повідомлень про помилки). Якщо впаде одне значення, unittest покаже, яке саме.
- **Відомі дефекти** позначено декоратором `@unittest.expectedFailure`. Тест описує правильну поведінку, зараз не проходить, але не робить увесь запуск червоним. Після виправлення дефекту unittest повідомить про `unexpected success`, і декоратор треба буде прибрати.

## 5. Повний вивід запуску

Шляхи до тестів скорочено до `модуль.Клас`, решту виводу наведено без змін.

```text
test_business_logic_does_not_depend_on_sqlite (test_architecture.LayerSeparationTests)
models.py і pricing.py — чиста предметна логіка: без БД, сервісів та інтерфейсу. ... ok
test_business_logic_does_not_print_or_read_input (test_architecture.LayerSeparationTests) ... ok
test_console_helpers_are_domain_independent (test_architecture.LayerSeparationTests) ... ok
test_database_layer_knows_nothing_about_domain (test_architecture.LayerSeparationTests) ... ok
test_dependency_direction (test_architecture.LayerSeparationTests)
Залежності спрямовані «вниз»: main -> services -> models -> pricing; database окремо. ... ok
test_models_import_does_not_load_sqlite (test_architecture.LayerSeparationTests)
Бізнес-правила працюють без бази: імпорт models не завантажує sqlite3. ... ok
test_user_interface_contains_no_sql (test_architecture.LayerSeparationTests) ... ok
test_check_constraint_on_price (test_database.DatabaseTests) ... ok
test_execute_returns_new_id (test_database.DatabaseTests) ... ok
test_foreign_keys_are_enabled (test_database.DatabaseTests) ... ok
test_initialize_creates_tables_and_triggers (test_database.DatabaseTests) ... ok
test_initialize_is_idempotent_and_seeds_price_list_once (test_database.DatabaseTests) ... ok
test_transaction_rolls_back_on_python_error (test_database.DatabaseTests) ... ok
test_transaction_rolls_back_on_sqlite_error (test_database.DatabaseTests) ... ok
test_translate_error_messages (test_database.DatabaseTests) ... ok
test_ufold_and_like_pattern_work_for_cyrillic (test_database.DatabaseTests) ... ok
test_ukrainian_collation (test_database.DatabaseTests) ... ok
test_corrupted_file_is_reported (test_database.PersistenceTests) ... ok
test_data_persistence_after_reopen (test_database.PersistenceTests) ... ok
test_scenario_1_full_order_lifecycle (test_integration.EndToEndTests)
Новий клієнт здає 2 речі терміново -> в роботі -> готово -> видача з оплатою. ... ok
test_scenario_2_edit_cancel_and_delete_client (test_integration.EndToEndTests)
Зміна складу замовлення -> скасування -> видалення клієнта з каскадом. ... ok
test_scenario_3_price_list_changes_and_search (test_integration.EndToEndTests)
Зміна прайс-листа не впливає на старі замовлення; неактивна послуга недоступна. ... ok
test_scenario_4_wrong_input_does_not_break_the_flow (test_integration.EndToEndTests)
Неправильне введення на кожному кроці не перериває оформлення замовлення. ... ok
test_bug_01_order_with_20_items_can_be_saved (test_known_bugs.KnownBugsTests)
BUG-01 (TC-26): після 20-ї речі не пропонувати 21-шу, замовлення зберігається. ... expected failure
test_bug_02_full_order_rejects_new_item_before_input (test_known_bugs.KnownBugsTests)
BUG-02 (TC-27): ліміт 20 речей перевіряється до запиту даних нової речі. ... expected failure
test_bug_03_missing_folder_message_is_ukrainian (test_known_bugs.KnownBugsTests)
BUG-03 (TC-28): повідомлення без англійського тексту SQLite. ... expected failure
test_active_orders_depend_on_status (test_models.ClientTests) ... ok
test_client_is_created_with_normalized_phone (test_models.ClientTests) ... ok
test_failed_update_keeps_old_data (test_models.ClientTests) ... ok
test_update_changes_only_given_fields (test_models.ClientTests) ... ok
test_duplicate_service_is_rejected (test_models.OrderItemTests) ... ok
test_price_snapshot_is_kept_when_service_price_changes (test_models.OrderItemTests) ... ok
test_price_uses_material_coefficient (test_models.OrderItemTests) ... ok
test_removing_service_recalculates_price (test_models.OrderItemTests) ... ok
test_adding_and_removing_items_recalculates_total_and_date (test_models.OrderTests) ... ok
test_empty_order_fails_validation (test_models.OrderTests) ... ok
test_item_without_services_is_rejected (test_models.OrderTests) ... ok
test_last_item_cannot_be_removed (test_models.OrderTests) ... ok
test_new_order_is_linked_to_client (test_models.OrderTests) ... ok
test_overdue_only_for_active_unfinished_orders (test_models.OrderTests) ... ok
test_string_representation (test_models.OrderTests) ... ok
test_service_is_created_active_with_decimal_price (test_models.ServiceTests) ... ok
test_services_with_same_id_are_equal (test_models.ServiceTests) ... ok
test_update_and_deactivate (test_models.ServiceTests) ... ok
test_regular_discount_threshold (test_pricing.ConcreteStrategyTests) ... ok
test_standard_tariff (test_pricing.ConcreteStrategyTests) ... ok
test_strategy_selection (test_pricing.ConcreteStrategyTests) ... ok
test_urgent_tariff (test_pricing.ConcreteStrategyTests) ... ok
test_breakdown_is_consistent (test_pricing.ContextTests) ... ok
test_new_strategies_plug_in_without_changing_order (test_pricing.ContextTests)
Відкритість до розширення: новий тариф і нова знижка — лише нові класи. ... ok
test_regular_client_gets_discount_after_tariff (test_pricing.ContextTests) ... ok
test_results_match_business_rules (test_pricing.ContextTests) ... ok
test_tariff_change_only_for_accepted_order (test_pricing.ContextTests) ... ok
test_strategy_restored_from_database (test_pricing.PersistenceTests) ... ok
test_client_search_by_phone_fragment (test_search.SearchTests) ... ok
test_client_search_is_case_insensitive_for_cyrillic (test_search.SearchTests) ... ok
test_combined_conditions_use_and (test_search.SearchTests) ... ok
test_date_range_urgent_and_overdue (test_search.SearchTests) ... ok
test_item_text_searches_type_color_and_defects (test_search.SearchTests) ... ok
test_no_matches_returns_empty_list (test_search.SearchTests) ... ok
test_services_search_filter_sort (test_search.SearchTests) ... ok
test_sorting (test_search.SearchTests) ... ok
test_special_characters_are_literal (test_search.SearchTests) ... ok
test_status_filter_returns_only_matching (test_search.SearchTests) ... ok
test_ukrainian_alphabetical_order (test_search.SearchTests) ... ok
test_unknown_sort_field_is_rejected (test_search.SearchTests) ... ok
test_delete_client_with_closed_orders_removes_history (test_services.ClientOperationsTests) ... ok
test_get_missing_client_raises_not_found (test_services.ClientOperationsTests) ... ok
test_phone_must_stay_unique_on_update (test_services.ClientOperationsTests) ... ok
test_register_and_find_by_phone_in_any_format (test_services.ClientOperationsTests) ... ok
test_cancel_writes_reason_to_history (test_services.OrderProcessTests) ... ok
test_editing_order_updates_stored_total (test_services.OrderProcessTests) ... ok
test_issue_requires_ready_status (test_services.OrderProcessTests) ... ok
test_new_client_is_saved_together_with_order (test_services.OrderProcessTests) ... ok
test_overdue_list_uses_ready_date (test_services.OrderProcessTests) ... ok
test_regular_client_discount_after_fifth_issue (test_services.OrderProcessTests)
BR-05 наскрізно через базу: 5 видач -> знижка 5 % на наступне замовлення. ... ok
test_save_order_writes_all_related_tables (test_services.OrderProcessTests) ... ok
test_deactivated_service_is_not_offered (test_services.PriceListTests) ... ok
test_default_price_list_and_new_service (test_services.PriceListTests) ... ok
test_service_name_is_unique_ignoring_case (test_services.PriceListTests) ... ok
test_cancel_only_from_accepted (test_states.OrderStateModelTests) ... ok
test_every_allowed_transition_is_accepted (test_states.OrderStateModelTests) ... ok
test_every_forbidden_transition_is_rejected (test_states.OrderStateModelTests) ... ok
test_final_states_have_no_exits (test_states.OrderStateModelTests) ... ok
test_full_happy_path (test_states.OrderStateModelTests) ... ok
test_issue_without_payment_keeps_state (test_states.OrderStateModelTests) ... ok
test_new_order_starts_in_initial_state (test_states.OrderStateModelTests) ... ok
test_db_rejects_order_created_in_non_initial_state (test_states.OrderStatePersistenceTests) ... ok
test_db_requires_issue_date_for_issued_state (test_states.OrderStatePersistenceTests) ... ok
test_db_trigger_matches_model_for_all_pairs (test_states.OrderStatePersistenceTests)
Тригер SQLite дозволяє рівно ті переходи, що й ALLOWED_TRANSITIONS. ... ok
test_forbidden_transition_via_service_changes_nothing (test_states.OrderStatePersistenceTests) ... ok
test_state_and_history_are_saved (test_states.OrderStatePersistenceTests) ... ok
test_corrupted_database_file_is_reported (test_validation.DatabaseErrorTests) ... ok
test_failed_order_leaves_no_partial_data (test_validation.DatabaseErrorTests) ... ok
test_nonexistent_ids (test_validation.DatabaseErrorTests) ... ok
test_sqlite_constraints_give_readable_messages (test_validation.DatabaseErrorTests) ... ok
test_too_large_id_does_not_crash (test_validation.DatabaseErrorTests) ... ok
test_duration_range_and_type (test_validation.FieldValidationTests) ... ok
test_full_name (test_validation.FieldValidationTests) ... ok
test_menu_choice_range (test_validation.FieldValidationTests) ... ok
test_numbers_only_ascii_digits_and_limited_length (test_validation.FieldValidationTests) ... ok
test_phone_is_normalized (test_validation.FieldValidationTests) ... ok
test_price_range_type_and_kopecks (test_validation.FieldValidationTests) ... ok
test_text_length_limits (test_validation.FieldValidationTests) ... ok

----------------------------------------------------------------------
Ran 104 tests in 3.291s

OK (expected failures=3)
```

## 6. Що означають статуси unittest

| Статус | Значення | Що робити |
|---|---|---|
| `ok` | фактичний результат збігся з очікуваним | нічого |
| `FAIL` | перевірка `assert...` не виконалася: програма працює, але результат неправильний | шукати помилку в логіці програми (або в очікуваному значенні тесту) |
| `ERROR` | під час тесту виникло непередбачене виключення (помилка імпорту, `AttributeError`, некоректний SQL тощо) | виправити код, що аварійно завершився |
| `expected failure` | тест позначено `@expectedFailure`, і він, як і очікувалося, не пройшов (відомий дефект) | виправити дефект за звітом BUG-xx |
| `unexpected success` | тест з `@expectedFailure` раптом пройшов | дефект виправлено — прибрати декоратор |

### Перевірка, що тести справді знаходять помилки

Щоб переконатися, що тести не завжди «зелені», в **окремій копії** проєкту (поза репозиторієм) коефіцієнт делікатної тканини навмисно змінено з 1,3 на 1,2 (`models.py`, `Material.DELICATE`). Запуск `python -m unittest tests.test_models -v` дав:

```text
FAIL: test_price_uses_material_coefficient (tests.test_models.OrderItemTests) [DELICATE]
----------------------------------------------------------------------
Traceback (most recent call last):
  File ".../tests/test_models.py", line 96, in test_price_uses_material_coefficient
    self.assertEqual(item.price, Decimal(expected))      # (300 + 150) × коефіцієнт
AssertionError: Decimal('540.00') != Decimal('585.00')

----------------------------------------------------------------------
Ran 18 tests in 0.003s

FAILED (failures=1)
```

Тест точно вказав, яке значення неправильне (`[DELICATE]` з `subTest`): (300 + 150) × 1,2 = 540, а за правилом BR-03 має бути (300 + 150) × 1,3 = 585. Після перевірки копію видалено, у проєкті коефіцієнт залишився 1,3.

Так само перевірено тести дефектів: якщо прибрати `@expectedFailure`, усі три тести BUG-01..03 завершуються статусом `FAIL` (не `ERROR`) з повідомленнями `AssertionError`. Отже, вони падають саме через дефект, а не через помилку в самому тесті.

## 7. Основна база даних не змінюється

Контрольна сума і дата зміни `chemclean.db` до і після двох повних запусків:

| | MD5 | Розмір | Змінено |
|---|---|---|---|
| до запуску | `c9e012765acc03a04518199da42f268f` | 53 248 байт | 04.12.2026 15:06 |
| після запуску | `c9e012765acc03a04518199da42f268f` | 53 248 байт | 04.12.2026 15:06 |

Після тестів у папці проєкту не з'явилося нових файлів `.db`: тимчасові бази створюються в системній тимчасовій папці й видаляються автоматично.

## 8. Висновки

1. Автоматизовані тести охоплюють усі шари програми: класи предметної області, бізнес-логіку, роботу з SQLite, обробку помилок, інтерфейс (через наскрізні сценарії) та архітектуру.
2. 101 тест з 104 проходить. 3 тести фіксують відомі дефекти BUG-01..03, знайдені під час ручного тестування (день 17); їх позначено як очікувані падіння.
3. Тести повторювані: два запуски поспіль дали однаковий результат, основна база `chemclean.db` не змінилася.
4. Навмисне внесення помилки в код було виявлено тестом із зрозумілим повідомленням. Отже, тести перевіряють фактичну поведінку програми, а не лише запускають її.

## 9. Повторний запуск після виправлення дефектів (день 19)

**Дата:** 11.12.2026. **Середовище:** те саме. **Команда:** `python -m unittest discover -s tests -v`.

```text
----------------------------------------------------------------------
Ran 118 tests in 3.678s

OK
```

| Файл | Тестів | Зміни на дні 19 |
|---|---|---|
| `test_architecture.py` | 7 | — |
| `test_database.py` | 12 | — |
| `test_documentation.py` | 9 | **новий**: ER-діаграма й `schema.sql` відповідають схемі SQLite, діаграма станів — `ALLOWED_TRANSITIONS`, діаграма класів — генератору, діаграми послідовності — методам класів, посилання README — наявним файлам |
| `test_integration.py` | 4 | з'єднання з базою в допоміжному методі тепер явно закривається (раніше `with sqlite3.connect(...)` лише завершував транзакцію) |
| `test_known_bugs.py` | 8 | замість 3 тестів з `@expectedFailure` — 8 регресійних тестів BUG-01..03 без цього декоратора |
| `test_models.py` | 18 | — |
| `test_pricing.py` | 10 | — |
| `test_search.py` | 12 | — |
| `test_services.py` | 14 | — |
| `test_states.py` | 12 | — |
| `test_validation.py` | 12 | — |
| **Разом** | **118** | |

Вивід нових і змінених тестів:

```text
test_class_diagram_is_generated_from_current_code (test_documentation.ClassDiagramTests)
Генератор, запущений на копії проєкту, дає той самий class-diagram.dot, що в docs/. ... ok
test_foreign_keys_match_database (test_documentation.ErDiagramTests) ... ok
test_schema_sql_matches_database_module (test_documentation.ErDiagramTests) ... ok
test_tables_and_columns_match_database (test_documentation.ErDiagramTests) ... ok
test_strategy_classes_exist (test_documentation.PatternDiagramTests) ... ok
test_links_in_readme_point_to_existing_files (test_documentation.ReadmeTests) ... ok
test_order_creation_diagram (test_documentation.SequenceDiagramTests) ... ok
test_order_issue_diagram (test_documentation.SequenceDiagramTests) ... ok
test_transitions_match_model (test_documentation.StateDiagramTests) ... ok
test_order_model_reports_full (test_known_bugs.Bug01Tests) ... ok
test_order_with_20_items_is_saved_without_21st_question (test_known_bugs.Bug01Tests) ... ok
test_ensure_can_add_item_raises_for_full_order (test_known_bugs.Bug02Tests) ... ok
test_full_order_rejects_new_item_before_input (test_known_bugs.Bug02Tests) ... ok
test_folder_instead_of_file_is_translated (test_known_bugs.Bug03Tests) ... ok
test_missing_folder_message_is_ukrainian (test_known_bugs.Bug03Tests) ... ok
test_program_prints_message_and_exits_without_traceback (test_known_bugs.Bug03Tests) ... ok
test_translate_error_for_unable_to_open (test_known_bugs.Bug03Tests) ... ok
```

Що перевірено, щоб нові тести справді знаходили розбіжності. В окремій копії проєкту назву методу на діаграмі послідовності змінено на неіснуючу, а з моделі станів прибрано перехід «Прийнято → Скасовано». Обидва тести відповідності отримали статус `FAIL`, і за повідомленням було видно, що саме не збігається. Копію після перевірки видалено.

Основна база `chemclean.db` до і після запуску: MD5 `c9e012765acc03a04518199da42f268f`, без змін.

