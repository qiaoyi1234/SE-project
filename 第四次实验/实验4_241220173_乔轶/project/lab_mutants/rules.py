"""M4-M5: mutations of the marketplace's owner and deadline guards."""


def deadline_open(now: int, deadline: int) -> bool:
    """post: __return__ == (now < deadline)"""
    return now <= deadline


def can_edit(role: str, owner: int, actor: int) -> bool:
    """post: __return__ == (role == "SELLER" and owner == actor)"""
    return role == "SELLER" or owner == actor
