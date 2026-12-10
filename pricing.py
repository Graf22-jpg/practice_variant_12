"""Патерн Strategy: правила розрахунку вартості та строку замовлення.

Учасники патерна (docs/design-pattern.md, docs/pattern-diagram.png):
    Context              — Order (models.py): тримає посилання на стратегії
                           й делегує їм розрахунок, не знаючи конкретних правил;
    Strategy             — Tariff, DiscountPolicy: спільні інтерфейси;
    ConcreteStrategy     — StandardTariff, UrgentTariff (BR-04, BR-06),
                           NoDiscount, RegularClientDiscount (BR-05);
    вибір стратегії      — tariff_for(), discount_policy_for().

Новий тариф чи знижка додається новим класом, без змін у Order,
меню чи роботі з базою даних.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:                       # лише для підказок типів, без циклічного імпорту
    from models import Client

MONEY_STEP = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_STEP, rounding=ROUND_HALF_UP)


# ---------- Strategy 1: тариф (надбавка й строк виконання) ----------

class Tariff(ABC):
    """Тариф визначає, як змінюються ціна й строк залежно від швидкості виконання."""

    code: str = ""
    label: str = ""

    @abstractmethod
    def apply_price(self, items_sum: Decimal) -> Decimal:
        """Сума за речі -> сума за тарифом (до знижки)."""

    @abstractmethod
    def term_days(self, max_duration: int) -> int:
        """Найдовша послуга замовлення (днів) -> строк виконання за тарифом."""

    def note(self) -> str:
        """Коротке пояснення умов тарифу для користувача."""
        return ""

    def __repr__(self) -> str:
        return f"{type(self).__name__}()"


class StandardTariff(Tariff):
    """Звичайне виконання: ціна й строк без змін (BR-03, BR-06)."""

    code = "STANDARD"
    label = "Звичайне виконання"

    def apply_price(self, items_sum: Decimal) -> Decimal:
        return _money(items_sum)

    def term_days(self, max_duration: int) -> int:
        return max_duration


class UrgentTariff(Tariff):
    """Термінове виконання: +50 % до ціни, строк удвічі коротший, але не менше 1 дня (BR-04, BR-06)."""

    code = "URGENT"
    label = "Термінове виконання"
    markup = Decimal("1.5")

    def apply_price(self, items_sum: Decimal) -> Decimal:
        return _money(items_sum * self.markup)

    def term_days(self, max_duration: int) -> int:
        return max(1, math.ceil(max_duration / 2)) if max_duration else 0

    @property
    def markup_percent(self) -> int:
        return int((self.markup - 1) * 100)

    def note(self) -> str:
        return f"+{self.markup_percent} %, удвічі швидше"


STANDARD = StandardTariff()
URGENT = UrgentTariff()
TARIFFS: dict[str, Tariff] = {t.code: t for t in (STANDARD, URGENT)}


def tariff_for(is_urgent: bool) -> Tariff:
    """Вибір тарифу за ознакою терміновості, яку зберігає база даних (orders.is_urgent)."""
    return URGENT if is_urgent else STANDARD


# ---------- Strategy 2: знижка ----------

class DiscountPolicy(ABC):
    """Політика знижки: яку суму відняти від вартості за тарифом."""

    label: str = ""

    @abstractmethod
    def applies_to(self, client: Client) -> bool:
        """Чи має клієнт право на цю знижку."""

    @abstractmethod
    def discount(self, amount: Decimal) -> Decimal:
        """Сума знижки від вартості за тарифом."""

    def __repr__(self) -> str:
        return f"{type(self).__name__}()"


class NoDiscount(DiscountPolicy):
    label = "Без знижки"

    def applies_to(self, client: Client) -> bool:
        return True

    def discount(self, amount: Decimal) -> Decimal:
        return Decimal("0.00")


class RegularClientDiscount(DiscountPolicy):
    """Постійний клієнт: від min_issued виданих замовлень — знижка rate (BR-05)."""

    def __init__(self, rate: Decimal = Decimal("0.05"), min_issued: int = 5) -> None:
        self.rate = rate
        self.min_issued = min_issued
        self.label = f"Постійний клієнт ({self.percent} %)"

    @property
    def percent(self) -> int:
        return int(self.rate * 100)

    def applies_to(self, client: Client) -> bool:
        return client.issued_orders_count() >= self.min_issued

    def discount(self, amount: Decimal) -> Decimal:
        return _money(amount * self.rate)


NO_DISCOUNT = NoDiscount()
REGULAR_CLIENT = RegularClientDiscount()

# Політики в порядку пріоритету: перша, що підходить клієнту, застосовується
DISCOUNT_POLICIES: list[DiscountPolicy] = [REGULAR_CLIENT]


def discount_policy_for(client: Client) -> DiscountPolicy:
    """Вибір політики знижки для клієнта."""
    return next((p for p in DISCOUNT_POLICIES if p.applies_to(client)), NO_DISCOUNT)


# ---------- Результат розрахунку ----------

@dataclass(frozen=True)
class PriceBreakdown:
    """Розкладка вартості для показу користувачу (сума, надбавка, знижка, разом)."""

    items_sum: Decimal
    tariff: Tariff
    markup: Decimal
    discount_policy: DiscountPolicy
    discount: Decimal
    total: Decimal
