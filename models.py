"""Класи предметної області: Client, Service, OrderItem, Order.

Структура відповідає docs/class-diagram.png та docs/data-model.md.
Правила, на які посилаються коментарі (BR-xx), описано в docs/requirements.md.

Модуль не працює з базою даних і не виводить нічого на екран:
тут лише дані сутностей та їхня поведінка. Збереження в SQLite
виконує database.py, а сценарії роботи користувача — services.py.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import Enum

from pricing import (
    NO_DISCOUNT,
    REGULAR_CLIENT,
    DiscountPolicy,
    PriceBreakdown,
    Tariff,
    discount_policy_for,
    tariff_for,
)

MONEY_STEP = Decimal("0.01")
MAX_ITEMS_IN_ORDER = 20                # BR-07
MAX_SERVICE_PRICE = Decimal("100000")  # BR-02
MIN_DURATION_DAYS, MAX_DURATION_DAYS = 1, 30  # BR-02


# ---------- Винятки ----------

class ValidationError(ValueError):
    """Некоректні дані, введені користувачем (BR-01, BR-02)."""


class BusinessRuleError(Exception):
    """Дія порушує бізнес-правило (BR-07 – BR-13)."""


class InvalidTransitionError(BusinessRuleError):
    """Спроба перевести замовлення в стан, не дозволений діаграмою станів (BR-08)."""

    def __init__(self, current: OrderStatus, target: OrderStatus) -> None:
        self.current, self.target = current, target
        if current.is_final:
            reason = f"стан «{current.label}» кінцевий, змінювати його не можна"
        else:
            allowed = ", ".join(f"«{s.label}»" for s in current.allowed_next())
            reason = f"зі стану «{current.label}» можна перейти лише в {allowed}"
        super().__init__(
            f"Недопустимий перехід статусу: {current.label} → {target.label} ({reason})."
        )


def money(value: Decimal) -> Decimal:
    """Округлення до копійок."""
    return value.quantize(MONEY_STEP, rounding=ROUND_HALF_UP)


def _to_decimal(value, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValidationError(f"{field}: очікується число.")
    try:
        result = Decimal(str(value).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{field}: очікується число.") from None
    if not result.is_finite():
        raise ValidationError(f"{field}: очікується число.")
    return result


MAX_NAME_LENGTH = 100        # назва послуги, тип виробу
MAX_COLOR_LENGTH = 50
MAX_DEFECTS_LENGTH = 300
MAX_COMMENT_LENGTH = 200     # причина скасування


def _required_text(value: str, field: str, max_length: int = 100) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise ValidationError(f"{field}: значення не може бути порожнім.")
    if len(text) > max_length:
        raise ValidationError(f"{field}: не більше {max_length} символів.")
    return text


# ---------- Переліки ----------

class OrderStatus(Enum):
    """Статус замовлення (BR-08)."""

    ACCEPTED = "Прийнято"
    IN_PROGRESS = "В роботі"
    READY = "Готово"
    ISSUED = "Видано"
    CANCELLED = "Скасовано"

    @property
    def label(self) -> str:
        return self.value

    @property
    def is_active(self) -> bool:
        """Замовлення ще не закрите (BR-10)."""
        return self in (OrderStatus.ACCEPTED, OrderStatus.IN_PROGRESS, OrderStatus.READY)

    @property
    def is_final(self) -> bool:
        """Кінцевий стан: виходів із нього немає (docs/states.md)."""
        return not ALLOWED_TRANSITIONS[self]

    def allowed_next(self) -> list[OrderStatus]:
        return [s for s in OrderStatus if s in ALLOWED_TRANSITIONS[self]]


# Машина станів замовлення (BR-08, docs/states.md, docs/state-diagram.png).
# Початковий стан — ACCEPTED; кінцеві — ISSUED і CANCELLED.
INITIAL_STATUS = OrderStatus.ACCEPTED

ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.ACCEPTED: {OrderStatus.IN_PROGRESS, OrderStatus.CANCELLED},
    OrderStatus.IN_PROGRESS: {OrderStatus.READY},
    OrderStatus.READY: {OrderStatus.ISSUED},
    OrderStatus.ISSUED: set(),
    OrderStatus.CANCELLED: set(),
}

# Подія (дія користувача), яка викликає кожен дозволений перехід
TRANSITION_EVENTS: dict[tuple[OrderStatus, OrderStatus], str] = {
    (OrderStatus.ACCEPTED, OrderStatus.IN_PROGRESS): "Передати в роботу",
    (OrderStatus.ACCEPTED, OrderStatus.CANCELLED): "Скасувати",
    (OrderStatus.IN_PROGRESS, OrderStatus.READY): "Позначити готовим",
    (OrderStatus.READY, OrderStatus.ISSUED): "Видати клієнту",
}


class PaymentMethod(Enum):
    """Спосіб оплати під час видачі замовлення (BR-13)."""

    CASH = "Готівка"
    CARD = "Картка"

    @property
    def label(self) -> str:
        return self.value


class Material(Enum):
    """Матеріал речі та коефіцієнт вартості (BR-03)."""

    NORMAL = ("Звичайна тканина (бавовна, льон, синтетика)", Decimal("1.0"))
    DELICATE = ("Делікатна тканина (вовна, шовк, кашемір)", Decimal("1.3"))
    LEATHER_FUR = ("Шкіра, замша, хутро", Decimal("1.5"))

    def __init__(self, label: str, coefficient: Decimal) -> None:
        self.label = label
        self.coefficient = coefficient


# ---------- Клієнт ----------

_NAME_PATTERN = re.compile(r"^[A-Za-zА-Яа-яЄєІіЇїҐґ'’ʼ\- ]+$")


def normalize_phone(phone: str) -> str:
    """Перевіряє телефон і приводить його до формату +380XXXXXXXXX (BR-01)."""
    digits = re.sub(r"[\s\-()]", "", str(phone or ""))
    if re.fullmatch(r"0\d{9}", digits):
        return "+38" + digits
    if re.fullmatch(r"380\d{9}", digits):
        return "+" + digits
    if re.fullmatch(r"\+380\d{9}", digits):
        return digits
    raise ValidationError(
        "Телефон: неправильний формат. Приклад: 0671234567 або +380671234567."
    )


def validate_full_name(full_name: str) -> str:
    """Перевіряє ПІБ: 2–100 символів, лише літери, пробіл, дефіс, апостроф (BR-01)."""
    name = _required_text(full_name, "ПІБ")
    if len(name) < 2 or not _NAME_PATTERN.fullmatch(name):
        raise ValidationError(
            "ПІБ: від 2 до 100 символів, лише літери, пробіли, дефіс та апостроф."
        )
    return name


class Client:
    """Клієнт хімчистки."""

    def __init__(self, full_name: str, phone: str,
                 registered_at: date | None = None, client_id: int | None = None) -> None:
        self.id = client_id
        self.full_name = validate_full_name(full_name)
        self.phone = normalize_phone(phone)
        self.registered_at = registered_at or date.today()
        self.orders: list[Order] = []

    def update(self, full_name: str | None = None, phone: str | None = None) -> None:
        """Змінює ПІБ і/або телефон. Унікальність телефону перевіряє services.py."""
        new_name = validate_full_name(full_name) if full_name is not None else self.full_name
        new_phone = normalize_phone(phone) if phone is not None else self.phone
        self.full_name, self.phone = new_name, new_phone

    def add_order(self, order: Order) -> None:
        if order not in self.orders:
            self.orders.append(order)

    def active_orders(self) -> list[Order]:
        return [o for o in self.orders if o.status.is_active]

    def has_active_orders(self) -> bool:
        """Є замовлення у статусах «Прийнято», «В роботі» або «Готово» (BR-10)."""
        return bool(self.active_orders())

    def issued_orders_count(self) -> int:
        return sum(1 for o in self.orders if o.status is OrderStatus.ISSUED)

    def is_regular(self) -> bool:
        """Постійний клієнт (BR-05): умову визначає стратегія RegularClientDiscount."""
        return REGULAR_CLIENT.applies_to(self)

    def __str__(self) -> str:
        mark = " [постійний клієнт]" if self.is_regular() else ""
        return f"#{self.id or '-'} {self.full_name}, {self.phone}{mark}"

    def __repr__(self) -> str:
        return f"Client(id={self.id!r}, full_name={self.full_name!r}, phone={self.phone!r})"


# ---------- Послуга ----------

def validate_price(value) -> Decimal:
    """Ціна послуги: більше 0 і не більше 100 000 грн, до 2 знаків після коми (BR-02)."""
    price = _to_decimal(value, "Ціна")
    if not (Decimal("0") < price <= MAX_SERVICE_PRICE):
        raise ValidationError(f"Ціна: більше 0 і не більше {MAX_SERVICE_PRICE} грн.")
    if price != price.quantize(MONEY_STEP, rounding=ROUND_HALF_UP):
        raise ValidationError("Ціна: не більше 2 знаків після коми (копійки).")
    return money(price)


def validate_service_name(value: str) -> str:
    return _required_text(value, "Назва послуги", MAX_NAME_LENGTH)


def validate_item_type(value: str) -> str:
    return _required_text(value, "Тип виробу", MAX_NAME_LENGTH)


def validate_color(value: str) -> str:
    return _required_text(value, "Колір", MAX_COLOR_LENGTH)


def optional_text(value: str, field: str, max_length: int) -> str:
    """Необов'язковий текст (дефекти, причина): порожній рядок дозволено, довжина обмежена."""
    text = " ".join(str(value or "").split())
    if len(text) > max_length:
        raise ValidationError(f"{field}: не більше {max_length} символів.")
    return text


def validate_defects(value: str) -> str:
    return optional_text(value, "Дефекти", MAX_DEFECTS_LENGTH)


def validate_duration(value) -> int:
    """Тривалість послуги: ціле число від 1 до 30 днів (BR-02)."""
    if isinstance(value, bool):
        raise ValidationError("Тривалість: очікується ціле число днів.")
    try:
        days = int(str(value).strip())
    except ValueError:
        raise ValidationError("Тривалість: очікується ціле число днів.") from None
    if not (MIN_DURATION_DAYS <= days <= MAX_DURATION_DAYS):
        raise ValidationError(f"Тривалість: від {MIN_DURATION_DAYS} до {MAX_DURATION_DAYS} днів.")
    return days


class Service:
    """Послуга з прайс-листа."""

    def __init__(self, name: str, base_price, duration_days,
                 is_active: bool = True, service_id: int | None = None) -> None:
        self.id = service_id
        self.name = ""
        self.base_price = Decimal("0")
        self.duration_days = 0
        self.update(name, base_price, duration_days)
        self.is_active = bool(is_active)

    @staticmethod
    def _validate(name, base_price, duration_days) -> tuple[str, Decimal, int]:
        return (validate_service_name(name),
                validate_price(base_price),
                validate_duration(duration_days))

    def update(self, name=None, base_price=None, duration_days=None) -> None:
        """Змінює назву, ціну й/або тривалість (BR-02).

        Уже оформлені замовлення не змінюються: у них збережено ціну
        на момент оформлення (BR-11).
        """
        name, price, days = self._validate(
            self.name if name is None else name,
            self.base_price if base_price is None else base_price,
            self.duration_days if duration_days is None else duration_days,
        )
        self.name, self.base_price, self.duration_days = name, price, days

    def activate(self) -> None:
        self.is_active = True

    def deactivate(self) -> None:
        """Послуга більше не пропонується для нових замовлень (BR-11)."""
        self.is_active = False

    def is_available(self) -> bool:
        return self.is_active

    # Послуги з однаковим id — це одна й та сама позиція прайс-листа
    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Service):
            return NotImplemented
        if self.id is not None and other.id is not None:
            return self.id == other.id
        return self is other

    def __hash__(self) -> int:
        return hash(("Service", self.id)) if self.id is not None else id(self)

    def __str__(self) -> str:
        state = "" if self.is_active else " (неактивна)"
        return f"#{self.id or '-'} {self.name}: {self.base_price} грн, {self.duration_days} дн.{state}"

    def __repr__(self) -> str:
        return f"Service(id={self.id!r}, name={self.name!r}, base_price={self.base_price!r})"


# ---------- Річ у замовленні ----------

class OrderItem:
    """Річ у замовленні з вибраними послугами."""

    def __init__(self, item_type: str, material: Material, color: str,
                 defects: str = "", item_id: int | None = None) -> None:
        if not isinstance(material, Material):
            raise ValidationError("Матеріал: оберіть значення зі списку.")
        self.id = item_id
        self.item_type = validate_item_type(item_type)
        self.material = material
        self.color = validate_color(color)
        self.defects = validate_defects(defects)
        # послуга -> ціна послуги на момент оформлення (BR-11)
        self.services: dict[Service, Decimal] = {}
        self.price = Decimal("0.00")

    def add_service(self, service: Service, price: Decimal | None = None) -> None:
        """Додає послугу до речі.

        price передається під час завантаження з БД (збережена ціна);
        для нової речі береться поточна ціна з прайс-листа.
        """
        if self.has_service(service):
            raise BusinessRuleError("Послугу вже додано до цієї речі.")   # E-09
        if price is None:
            if not service.is_available():
                raise BusinessRuleError(
                    "Послуга неактивна і недоступна для замовлення."      # E-10
                )
            price = service.base_price
        self.services[service] = money(Decimal(price))
        self.calculate_price()

    def remove_service(self, service: Service) -> None:
        if not self.has_service(service):
            raise BusinessRuleError("Цієї послуги немає в речі.")
        del self.services[service]
        self.calculate_price()

    def has_service(self, service: Service) -> bool:
        return service in self.services

    def max_duration(self) -> int:
        return max((s.duration_days for s in self.services), default=0)

    def calculate_price(self) -> Decimal:
        """Сума цін послуг × коефіцієнт матеріалу (BR-03)."""
        self.price = money(sum(self.services.values(), Decimal("0")) * self.material.coefficient)
        return self.price

    def __str__(self) -> str:
        names = ", ".join(s.name for s in self.services) or "послуги не вибрано"
        defects = f"; дефекти: {self.defects}" if self.defects else ""
        return (f"{self.item_type} ({self.material.label}, {self.color}{defects}) — "
                f"{names} — {self.price} грн")

    def __repr__(self) -> str:
        return f"OrderItem(id={self.id!r}, item_type={self.item_type!r}, price={self.price!r})"


# ---------- Замовлення ----------

class Order:
    """Замовлення (квитанція). Номер видає база даних під час збереження."""

    def __init__(self, client: Client, is_urgent: bool = False,
                 accepted_at: date | None = None, number: int | None = None,
                 status: OrderStatus = INITIAL_STATUS, tariff: Tariff | None = None) -> None:
        if not isinstance(client, Client):
            raise ValidationError("Замовлення можна створити лише для клієнта з бази.")
        self.number = number
        self.client = client
        self.accepted_at = accepted_at or date.today()
        # Strategy: тариф і політика знижки визначають ціну та строк (pricing.py)
        self.tariff: Tariff = tariff or tariff_for(is_urgent)
        self.discount_policy: DiscountPolicy = NO_DISCOUNT
        self.status = status
        self.items: list[OrderItem] = []
        self.discount = Decimal("0.00")
        self.total_price = Decimal("0.00")
        self.ready_date = self.accepted_at
        self.issued_at: date | None = None
        client.add_order(self)

    # --- склад замовлення (BR-07) ---

    def is_editable(self) -> bool:
        """Склад замовлення можна змінювати лише у статусі «Прийнято» (BR-07)."""
        return self.status is OrderStatus.ACCEPTED

    def _ensure_editable(self) -> None:
        if not self.is_editable():
            raise BusinessRuleError(
                "Склад можна змінювати лише для прийнятого замовлення."   # E-15
            )

    def add_item(self, item: OrderItem) -> None:
        self._ensure_editable()
        if not item.services:
            raise BusinessRuleError("Додайте до речі хоча б одну послугу.")  # E-08
        if len(self.items) >= MAX_ITEMS_IN_ORDER:
            raise BusinessRuleError(f"У замовленні може бути не більше {MAX_ITEMS_IN_ORDER} речей.")
        self.items.append(item)
        self.recalculate()

    def remove_item(self, item: OrderItem) -> None:
        self._ensure_editable()
        if item not in self.items:
            raise BusinessRuleError("Цієї речі немає в замовленні.")
        if len(self.items) == 1:
            raise BusinessRuleError("Замовлення має містити хоча б одну річ.")
        self.items.remove(item)
        self.recalculate()

    @property
    def is_urgent(self) -> bool:
        """Ознака терміновості, як її зберігає база даних (orders.is_urgent)."""
        return self.tariff.code == tariff_for(True).code

    def set_tariff(self, tariff: Tariff) -> None:
        """Заміна стратегії тарифу з перерахунком ціни й строку."""
        self._ensure_editable()
        self.tariff = tariff
        self.recalculate()

    def set_urgent(self, is_urgent: bool) -> None:
        self.set_tariff(tariff_for(is_urgent))

    def validate(self) -> None:
        """Перевірка перед підтвердженням замовлення (BR-07, E-08)."""
        if not self.items:
            raise BusinessRuleError("Додайте до замовлення хоча б одну річ.")
        for item in self.items:
            if not item.services:
                raise BusinessRuleError(f"Річ «{item.item_type}» не має жодної послуги.")

    # --- розрахунки ---

    def calculate_total(self) -> Decimal:
        """Вартість замовлення (BR-03 – BR-05).

        Сума за речі -> стратегія тарифу -> стратегія знижки. Order не знає,
        як саме рахуються надбавка й знижка: це вирішують стратегії.
        """
        items_sum = sum((item.calculate_price() for item in self.items), Decimal("0"))
        amount = self.tariff.apply_price(items_sum)
        self.discount_policy = discount_policy_for(self.client)
        self.discount = self.discount_policy.discount(amount)
        self.total_price = amount - self.discount
        return self.total_price

    def calculate_ready_date(self) -> date:
        """Дата приймання + строк за тарифом від найдовшої послуги (BR-06)."""
        max_duration = max((item.max_duration() for item in self.items), default=0)
        self.ready_date = self.accepted_at + timedelta(days=self.tariff.term_days(max_duration))
        return self.ready_date

    def price_breakdown(self) -> PriceBreakdown:
        """Розкладка збереженої вартості для показу: сума за речі, надбавка, знижка, разом."""
        items_sum = money(sum((item.price for item in self.items), Decimal("0")))
        amount = self.total_price + self.discount
        return PriceBreakdown(
            items_sum=items_sum,
            tariff=self.tariff,
            markup=amount - items_sum,
            discount_policy=self.discount_policy,
            discount=self.discount,
            total=self.total_price,
        )

    def recalculate(self) -> None:
        self.calculate_total()
        self.calculate_ready_date()

    # --- статуси (BR-08, BR-09, BR-13) ---

    def can_change_to(self, new_status: OrderStatus) -> bool:
        return new_status in ALLOWED_TRANSITIONS[self.status]

    def change_status(self, new_status: OrderStatus) -> None:
        """Єдине місце в моделі, де змінюється стан замовлення."""
        if not self.can_change_to(new_status):
            raise InvalidTransitionError(self.status, new_status)               # E-12
        self.status = new_status

    def cancel(self) -> None:
        if self.status is not OrderStatus.ACCEPTED:
            raise BusinessRuleError(                                    # E-13
                f"Скасувати можна лише прийняте замовлення. Поточний статус: {self.status.label}."
            )
        self.change_status(OrderStatus.CANCELLED)

    def issue(self, payment_confirmed: bool, issued_at: date | None = None) -> bool:
        """Видача клієнту. Повертає False, якщо оплату не підтверджено (BR-13)."""
        if self.status is not OrderStatus.READY:
            raise BusinessRuleError(                                    # E-14
                f"Видати можна лише готове замовлення. Поточний статус: {self.status.label}."
            )
        if not payment_confirmed:
            return False
        self.change_status(OrderStatus.ISSUED)
        self.issued_at = issued_at or date.today()
        return True

    def is_overdue(self, today: date | None = None) -> bool:
        """Прострочене: «Прийнято»/«В роботі» і дата готовності минула (BR-12)."""
        today = today or date.today()
        return self.status in (OrderStatus.ACCEPTED, OrderStatus.IN_PROGRESS) and today > self.ready_date

    def __str__(self) -> str:
        urgent = ", терміново" if self.is_urgent else ""
        return (f"Замовлення №{self.number or '-'} | {self.client.full_name} | "
                f"{self.status.label}{urgent} | речей: {len(self.items)} | "
                f"{self.total_price} грн | готовність: {self.ready_date:%d.%m.%Y}")

    def __repr__(self) -> str:
        return f"Order(number={self.number!r}, status={self.status.name}, total={self.total_price!r})"


# ---------- Приклади об'єктів (запуск: python models.py) ----------

def _demo() -> None:
    today = date(2026, 12, 1)
    dry = Service("Хімчистка", 300, 3, service_id=1)
    stain = Service("Виведення плям", 150, 2, service_id=2)
    ironing = Service("Прасування", 80, 1, service_id=3)
    print("Прайс-лист:")
    for s in (dry, stain, ironing):
        print("  ", s)

    client = Client("Шевченко Олена", "067 123 45 67", client_id=1)
    print("\nКлієнт:", client)

    dress = OrderItem("Сукня", Material.DELICATE, "синій", "пляма на рукаві")
    dress.add_service(dry)
    dress.add_service(stain)
    coat = OrderItem("Пальто", Material.NORMAL, "чорний")
    coat.add_service(dry)
    coat.add_service(ironing)

    order = Order(client, accepted_at=today)
    order.add_item(dress)
    order.add_item(coat)
    order.validate()
    print("\nРечі:")
    for item in order.items:
        print("  ", item)
    print("\n", order, sep="")

    order.set_urgent(True)
    print("Терміново:", order)

    order.change_status(OrderStatus.IN_PROGRESS)
    try:
        order.cancel()
    except BusinessRuleError as error:
        print("Спроба скасувати:", error)
    order.change_status(OrderStatus.READY)
    print("Видача без оплати:", order.issue(payment_confirmed=False), "|", order.status.label)
    print("Видача з оплатою:", order.issue(payment_confirmed=True, issued_at=today), "|", order.status.label)
    print("Активні замовлення в клієнта:", client.has_active_orders())


if __name__ == "__main__":
    _demo()
