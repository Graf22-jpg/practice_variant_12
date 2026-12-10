# Застосування патерна проєктування: Strategy

**Проєкт:** Система управління послугами хімчистки (варіант 12)
**Рівень складності:** I (високий, 10–12 балів)
**Код:** `pricing.py` (новий модуль, учасники патерна), `models.py` (`Order` — контекст), `main.py` (`print_totals`), `services.py` (відновлення стратегії з БД), `tests/test_pricing.py`
**Діаграма:** [pattern-diagram.png](pattern-diagram.png)

## 1. Аналіз структури та задача

Застосунок має чотири шари: `main.py` (меню), `services.py` (сценарії та SQL), `models.py` (сутності й правила), `database.py` (SQLite). Під час аналізу знайдено місце, де правила змінюються найчастіше і водночас були «зашиті» в код найгірше: **розрахунок вартості та строку замовлення**.

Правила BR-03 – BR-06 визначають ціну двома незалежними чинниками:

- **тарифом виконання**: звичайне або термінове (+50 %, строк удвічі коротший);
- **знижкою**: немає або постійний клієнт (−5 % від 5 виданих замовлень).

### Як було до змін

```python
# models.py, Order
def calculate_total(self):
    subtotal = sum(item.calculate_price() for item in self.items)
    if self.is_urgent:                              # правило тарифу №1
        subtotal *= URGENT_MARKUP
    self.discount = money(subtotal * REGULAR_DISCOUNT) if self.client.is_regular() else 0
    ...

def calculate_ready_date(self):
    days = max(item.max_duration() for item in self.items)
    if self.is_urgent and days:                     # правило тарифу №2
        days = max(1, math.ceil(days / 2))
    ...

# main.py, print_totals — ТА САМА логіка повторно, лише для показу
if order.is_urgent:                                 # правило тарифу №3
    markup = money(items_sum * (URGENT_MARKUP - 1))
    print(f"Терміновість: +{markup} грн (+50 %)")
if order.discount:
    print(f"Знижка: ... ({int(REGULAR_DISCOUNT * 100)} %, постійний клієнт)")
# і ще тексти «+50 %», «знижка 5 %» у трьох підказках меню
```

**Конкретні проблеми:**

1. **Розпорошеність.** Правило «термінове» перевіряється в трьох місцях двох модулів, а відсотки ще й записані текстом у підказках меню. Якщо змінити надбавку з 50 % на 40 %, доведеться правити 5 місць, і легко пропустити одне, після чого показана й збережена суми розійдуться.
2. **Дублювання.** Інтерфейс сам перераховував надбавку, тобто знав бізнес-правило, хоча за архітектурою не повинен.
3. **Закритість до розширення.** Новий тариф (наприклад, «експрес за 1 день») чи нова знижка (акція, студентська) вимагали б нових гілок `if/elif` усередині `Order` та в меню.
4. **Змішування відповідальностей.** `Order` одночасно керує складом, станами та знає всі деталі ціноутворення.

## 2. Вибір патерна та обґрунтування

Задача: **є кілька взаємозамінних алгоритмів однієї дії** (порахувати ціну й строк; порахувати знижку), алгоритм обирається під час роботи програми, а клієнтський код не повинен залежати від того, який саме обрано. Це класичне призначення патерна **Strategy** (поведінковий патерн GoF): він визначає сімейство алгоритмів, інкапсулює кожен з них і робить їх взаємозамінними.

| Розглянутий патерн | Чому не обрано |
|---|---|
| **State** (для статусів замовлення) | Переходи вже формалізовані таблицею `ALLOWED_TRANSITIONS` і тригерами SQLite (день 11). Поведінка в різних станах відрізняється лише дозволами, а не алгоритмами, тож класи станів додали б код без нової користі |
| **Template Method** | Розрахунок не має спільного «скелета» з кроками, що перевизначаються. Тариф і знижка змінюються **незалежно** (4 комбінації), і спадкування дало б комбінаторний ріст підкласів `Order` |
| **Decorator** (надбавки поверх ціни) | Надбавки не нашаровуються довільно: тариф завжди один, а тариф і знижка — два різні типи правил. Крім того, тариф визначає ще й **строк**, а не лише ціну |
| **Factory Method** | Вирішує задачу створення об'єктів, а не вибору алгоритму. Простий вибір стратегії (`tariff_for`) використано як допоміжну частину |

Strategy обрано, бо він:

- зводить кожне правило в **одне місце** (клас стратегії);
- дає **дві незалежні осі** змін (тариф і знижка) без комбінаторного вибуху;
- дозволяє додати новий тариф чи знижку **новим класом**, без змін у `Order`, меню та SQL (принцип відкритості/закритості);
- прибирає бізнес-правила з інтерфейсу: меню бере назви й відсотки зі стратегій.

## 3. Учасники патерна

![Патерн Strategy](pattern-diagram.png)

| Роль у патерні | Клас | Відповідальність |
|---|---|---|
| **Context** | `Order` (`models.py`) | Зберігає посилання на поточні стратегії (`tariff`, `discount_policy`) і делегує їм розрахунок. Не містить жодного `if` про терміновість чи знижку |
| **Strategy** | `Tariff` (абстрактний, `pricing.py`) | Інтерфейс тарифу: `apply_price(items_sum)`, `term_days(max_duration)`, `note()` |
| **ConcreteStrategy** | `StandardTariff` | Ціна й строк без змін |
| **ConcreteStrategy** | `UrgentTariff` | Ціна × 1.5 (BR-04), строк ⌈d/2⌉, мінімум 1 день (BR-06) |
| **Strategy** | `DiscountPolicy` (абстрактний) | Інтерфейс знижки: `applies_to(client)`, `discount(amount)` |
| **ConcreteStrategy** | `NoDiscount` | Знижка 0 |
| **ConcreteStrategy** | `RegularClientDiscount` | Від 5 виданих замовлень −5 % (BR-05) |
| Вибір стратегії | `tariff_for(is_urgent)`, `discount_policy_for(client)` | Обирають стратегію: тариф за ознакою з БД, знижку — першу політику зі списку `DISCOUNT_POLICIES`, яка підходить клієнту |
| Клієнт патерна | `DryCleaningService`, `ConsoleApp` | Створюють замовлення і змінюють тариф (`set_urgent`), не знаючи формул |
| Результат | `PriceBreakdown` | Незмінна розкладка: сума за речі, надбавка, знижка, разом. Використовується для показу |

## 4. Реалізація

### Стратегії (`pricing.py`)

```python
class Tariff(ABC):
    code: str
    label: str
    @abstractmethod
    def apply_price(self, items_sum: Decimal) -> Decimal: ...
    @abstractmethod
    def term_days(self, max_duration: int) -> int: ...
    def note(self) -> str: return ""

class UrgentTariff(Tariff):
    code, label, markup = "URGENT", "Термінове виконання", Decimal("1.5")
    def apply_price(self, items_sum):  return _money(items_sum * self.markup)
    def term_days(self, max_duration): return max(1, math.ceil(max_duration / 2)) if max_duration else 0
    def note(self):                    return f"+{self.markup_percent} %, удвічі швидше"

class RegularClientDiscount(DiscountPolicy):
    def __init__(self, rate=Decimal("0.05"), min_issued=5): ...
    def applies_to(self, client): return client.issued_orders_count() >= self.min_issued
    def discount(self, amount):   return _money(amount * self.rate)
```

### Контекст (`Order`)

```python
def calculate_total(self) -> Decimal:
    items_sum = sum(item.calculate_price() for item in self.items)
    amount = self.tariff.apply_price(items_sum)              # делегування стратегії тарифу
    self.discount_policy = discount_policy_for(self.client)  # вибір стратегії знижки
    self.discount = self.discount_policy.discount(amount)    # делегування стратегії знижки
    self.total_price = amount - self.discount
    return self.total_price

def calculate_ready_date(self) -> date:
    max_duration = max((item.max_duration() for item in self.items), default=0)
    self.ready_date = self.accepted_at + timedelta(days=self.tariff.term_days(max_duration))
    return self.ready_date

def set_tariff(self, tariff: Tariff) -> None:   # заміна стратегії під час роботи
    self._ensure_editable()
    self.tariff = tariff
    self.recalculate()
```

`is_urgent` став похідною властивістю (`tariff.code == "URGENT"`). Через це база даних (`orders.is_urgent`), `services.py` і вся решта коду продовжують працювати без змін.

### Інтерфейс (`main.py`)

```python
def print_totals(order):
    bd = order.price_breakdown()
    print(f"Сума за речі: {bd.items_sum} грн")
    if bd.markup:
        print(f"Надбавка: +{bd.markup} грн ({bd.tariff.label.lower()}, {bd.tariff.note()})")
    if bd.discount:
        print(f"Знижка: -{bd.discount} грн ({bd.discount_policy.label.lower()})")
```

Меню більше не обчислює надбавку й не містить відсотків: усе бере зі стратегій. Підказка «Термінове виконання (+50 %, удвічі швидше)?» формується з `URGENT.note()`.

## 5. Вплив на архітектуру

| Аспект | До | Після |
|---|---|---|
| Де записано правило «термінове» | 3 перевірки `if is_urgent` у `models.py` і `main.py` + тексти в меню | 1 клас `UrgentTariff` |
| Хто рахує надбавку для показу | `main.py` повторно (дублювання) | `Order.price_breakdown()`, з тих самих збережених сум, тож показ і БД не можуть розійтися |
| Константи `URGENT_MARKUP`, `REGULAR_DISCOUNT`, `REGULAR_MIN_ISSUED` | Імпортувалися в `models.py` і `main.py` | Видалені: параметри живуть у стратегіях |
| Новий тариф / нова знижка | Нові гілки `if` у `Order` і меню | Новий клас-стратегія (доведено тестом `test_new_strategies_plug_in_without_changing_order`) |
| Залежності модулів | `main.py` → бізнес-константи `models.py` | `models.py` → `pricing.py` (абстракції), `main.py` → `Order.price_breakdown()`. `pricing.py` нічого не імпортує з `models.py` під час виконання (лише для підказок типів), тож циклічних залежностей немає |
| Відповідальність `Order` | Склад, стани + усі деталі ціноутворення | Склад і стани; ціноутворення лише делегує |
| База даних, SQL, `services.py` | — | Без змін схеми. Стратегія відновлюється із `orders.is_urgent` і `orders.discount` |

**Обмеження, яке варто знати.** База даних зберігає тариф як `is_urgent` (так / ні). Для двох наявних тарифів цього достатньо. Якщо з'явиться третій тариф, у таблиці `orders` доведеться замінити `is_urgent` на текстове поле `tariff` з кодом стратегії: `Tariff.code` і словник `TARIFFS` для цього вже передбачено. Код `Order`, меню та розрахунків при цьому не зміниться.

## 6. Перевірка

### Основна функціональність не змінилася

Усі **36 тестів, написаних до рефакторингу** (стани, валідація, пошук), пройшли без змін. Приклади з User Stories дають ті самі результати:

| Сценарій | Очікувано (US-06) | Після рефакторингу |
|---|---|---|
| Шовкова сукня, хімчистка 300 грн | 390.00 грн, готовність 04.12 | 390.00 грн, 04.12 ✅ |
| Те саме, терміново | 585.00 грн, готовність 03.12 | 585.00 грн, 03.12 ✅ |
| Терміново, постійний клієнт | 585.00 − 5 % = 555.75 грн | 555.75 грн (знижка 29.25) ✅ |

### Вивід програми (демо-база)

```
Замовлення №2  (терміново, видано)
  Сума за речі:     585.00 грн
  Надбавка:         +292.50 грн (термінове виконання, +50 %, удвічі швидше)
  СПЛАЧЕНО:         877.50 грн

Оформлення нового замовлення:
Термінове виконання (+50 %, удвічі швидше)? (так/ні): так
  Сума за речі:     120.00 грн
  Надбавка:         +60.00 грн (термінове виконання, +50 %, удвічі швидше)
  ДО СПЛАТИ:        180.00 грн
```

### Нові тести (`tests/test_pricing.py`, 10 тестів)

| Тест | Що перевіряє |
|---|---|
| `test_standard_tariff`, `test_urgent_tariff` | Конкретні стратегії тарифу: ціна й строк (зокрема мінімум 1 день) |
| `test_regular_discount_threshold` | Знижка з'являється саме з 5-го виданого замовлення |
| `test_strategy_selection` | Правильний вибір стратегій |
| `test_results_match_business_rules` | Контекст `Order` дає результати US-06, `set_urgent` замінює стратегію |
| `test_regular_client_gets_discount_after_tariff` | Порядок: спочатку тариф, потім знижка |
| `test_breakdown_is_consistent` | Сума за речі + надбавка − знижка = разом |
| `test_new_strategies_plug_in_without_changing_order` | Новий тариф «Експрес» (×2, 1 день) і нова знижка «Акція −10 %» працюють **без жодної зміни** в `Order` |
| `test_tariff_change_only_for_accepted_order` | Тариф не можна змінити після передачі в роботу (BR-07) |
| `test_strategy_restored_from_database` | Після збереження й завантаження з SQLite стратегія та розкладка ті самі |

Разом у проєкті **46 тестів, усі пройдено**: `python -m unittest discover tests`.
