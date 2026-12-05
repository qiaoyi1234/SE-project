"""Explicit, enumerable state transitions and guards from REQ-029."""

from dataclasses import dataclass

from .common import Actor, CreditPort, require, text

PRODUCT_LABELS = {
    "DRAFT": "草稿",
    "PENDING": "待审核",
    "REJECTED": "已驳回",
    "PUBLISHED": "已发布",
    "RESERVED": "已预约",
    "TRADING": "交易中",
    "COMPLETED": "已完成",
    "OFFLINE": "已下架",
}
RESERVATION_LABELS = {
    "WAIT_SELLER": "待卖家确认",
    "CONFIRMED": "已确认",
    "CANCELLED": "已取消",
    "EXPIRED": "已失效",
    "VOID": "已作废",
}
ORDER_LABELS = {
    "WAIT_PLACE": "待下单",
    "PLACED": "已下单",
    "COMPLETED": "已完成",
    "CANCELLED": "已取消",
    "VOID": "已作废",
}
RULES = {
    ("DRAFT", "SUBMIT"): "PENDING",
    ("REJECTED", "SUBMIT"): "PENDING",
    ("OFFLINE", "SUBMIT"): "PENDING",
    ("PENDING", "APPROVE"): "PUBLISHED",
    ("PENDING", "REJECT"): "REJECTED",
    ("PUBLISHED", "RESERVE"): "RESERVED",
    ("RESERVED", "CONFIRM"): "TRADING",
    ("TRADING", "COMPLETE"): "COMPLETED",
    ("PUBLISHED", "SELLER_OFFLINE"): "OFFLINE",
    ("RESERVED", "SELLER_OFFLINE"): "OFFLINE",
    ("PUBLISHED", "ADMIN_OFFLINE"): "OFFLINE",
    ("RESERVED", "ADMIN_OFFLINE"): "OFFLINE",
    ("TRADING", "ADMIN_OFFLINE"): "OFFLINE",
    ("RESERVED", "RELEASE"): "PUBLISHED",
    ("TRADING", "RELEASE"): "PUBLISHED",
}


@dataclass(frozen=True)
class TransitionContext:
    product: dict
    action: str
    actor: Actor
    reason: str


class StateGuard:
    def check(self, context, tx):
        require(not context.product["deleted"], "商品已删除", 404)
        require(
            (context.product["state"], context.action) in RULES,
            "当前商品状态不允许此操作，请刷新后重试",
        )


class RoleGuard:
    def check(self, context, tx):
        allowed = {
            "SUBMIT": ("SELLER",),
            "APPROVE": ("ADMIN",),
            "REJECT": ("ADMIN",),
            "RESERVE": ("BUYER",),
            "CONFIRM": ("SELLER",),
            "COMPLETE": ("BUYER", "SELLER"),
            "SELLER_OFFLINE": ("SELLER",),
            "ADMIN_OFFLINE": ("ADMIN",),
            "RELEASE": ("BUYER", "ADMIN", "SYSTEM"),
        }
        context.actor.allow(*allowed[context.action])


class OwnerGuard:
    def check(self, context, tx):
        if context.action in ("SUBMIT", "CONFIRM", "SELLER_OFFLINE"):
            require(context.product["seller_id"] == context.actor.id, "只能操作自己的商品", 403)
        if context.action == "RESERVE":
            require(context.product["seller_id"] != context.actor.id, "不能预约自己的商品", 403)


class BanGuard:
    def __init__(self, credit: CreditPort):
        self.credit = credit

    def check(self, context, tx):
        if context.action in ("SUBMIT", "RESERVE"):
            self.credit.assert_available(tx, context.actor.id)


class ReasonGuard:
    def check(self, context, tx):
        if context.action in ("REJECT", "ADMIN_OFFLINE"):
            text(context.reason, "违规依据或审核理由", 500)


class ProductStateMachine:
    def __init__(self, credit: CreditPort):
        self.guards = (StateGuard(), RoleGuard(), OwnerGuard(), BanGuard(credit), ReasonGuard())

    def check(self, context: TransitionContext, tx) -> str:
        for guard in self.guards:
            guard.check(context, tx)
        return RULES[(context.product["state"], context.action)]
