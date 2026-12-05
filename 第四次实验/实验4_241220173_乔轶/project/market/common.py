"""Shared contracts, validation and clocks (M0)."""

import calendar
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Protocol


class BusinessError(Exception):
    """An expected, safe-to-display rejection of a business operation."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def require(condition: bool, message: str, status: int = 409) -> None:
    if not condition:
        raise BusinessError(message, status)


def text(value: object, label: str, limit: int = 200, *, optional: bool = False) -> str:
    require(isinstance(value, str), f"{label}必须是文本", 400)
    value = value.strip()
    require(optional or bool(value), f"请填写{label}", 400)
    require(len(value) <= limit, f"{label}不能超过 {limit} 字", 400)
    return value


def integer(value: object, label: str, minimum: int = 1, maximum: int = 2**63 - 1) -> int:
    try:
        require(not isinstance(value, bool), f"{label}必须是整数", 400)
        number = int(str(value))
    except (ValueError, TypeError):
        raise BusinessError(f"{label}必须是整数", 400) from None
    require(minimum <= number <= maximum, f"{label}超出有效范围", 400)
    return number


def money(value: object) -> int:
    try:
        require(not isinstance(value, bool), "价格必须是数字", 400)
        price = Decimal(str(value))
        require(price.is_finite(), "价格必须是有限数字", 400)
        require(0 <= price <= Decimal("99999999.99"), "价格超出有效范围", 400)
        cents = price * 100
        require(cents == cents.to_integral_value(), "价格最多保留两位小数", 400)
        return int(cents)
    except InvalidOperation:
        raise BusinessError("价格必须是数字", 400) from None


def six_months(timestamp: float, direction: int = 1) -> float:
    """Use calendar months, clamping month-end dates, rather than 180 days."""
    current = datetime.fromtimestamp(timestamp, UTC)
    absolute = current.year * 12 + current.month - 1 + 6 * direction
    year, month = divmod(absolute, 12)
    month += 1
    day = min(current.day, calendar.monthrange(year, month)[1])
    return current.replace(year=year, month=month, day=day).timestamp()


class Clock:
    def now(self) -> float:
        return time.time()


class MutableClock(Clock):
    """Deterministic time for boundary, lockout and timeout tests."""

    def __init__(self, timestamp: float = 1794000000):
        self.timestamp = timestamp

    def now(self) -> float:
        return self.timestamp

    def advance(self, seconds: float) -> None:
        self.timestamp += seconds


@dataclass(frozen=True)
class Actor:
    id: int
    username: str
    role: str

    def allow(self, *roles: str) -> None:
        require(self.role in roles, "当前角色无权执行此操作", 403)


SYSTEM = Actor(0, "system", "SYSTEM")


class AuditPort(Protocol):
    def log(self, tx, actor, action, target_type, target_id, before, after, **kwargs): ...


class NotifyPort(Protocol):
    def send(self, tx, user_id, kind, content, target_type, target_id): ...


class CreditPort(Protocol):
    def record(self, tx, actor, user_id, kind, target_type, target_id, reason): ...

    def assert_available(self, tx, user_id): ...


class ProductQueryApi(Protocol):
    def get(self, tx, product_id): ...

    def transition(self, tx, product, action, actor, reason=""): ...


def page_offset(page: int, size: int) -> int:
    """Keep derived SQL offsets inside signed BIGINT, not merely each operand."""
    offset = (page - 1) * size
    require(0 <= offset <= 2**63 - 1, "分页位置超出有效范围", 400)
    return offset
