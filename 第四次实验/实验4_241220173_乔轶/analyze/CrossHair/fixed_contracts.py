"""Invoke actual repaired production arithmetic and state guards."""

from market.common import Actor, page_offset
from market.states import OwnerGuard, TransitionContext


def bounded_offset(page: int, size: int) -> int:
    """
    pre: 1 <= page <= 2**63 - 1
    pre: 1 <= size <= 100
    post: __return__ == ((page - 1) * size if (page - 1) * size <= 2**63 - 1 else -1)
    """
    try:
        return page_offset(page, size)
    except Exception as error:
        from market.common import BusinessError

        if isinstance(error, BusinessError):
            return -1  # Explicitly model a normal HTTP 400 rejection.
        raise


def owner_guard(owner: int, actor: int) -> bool:
    """post: __return__ == (owner == actor)"""
    from market.common import BusinessError

    context = TransitionContext(
        {"seller_id": owner}, "SUBMIT", Actor(actor, "seller", "SELLER"), ""
    )
    try:
        OwnerGuard().check(context, None)
        return True
    except BusinessError:
        return False
