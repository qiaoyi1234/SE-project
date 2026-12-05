"""Correct counterparts; executable examples rather than production hooks."""

import hashlib
import secrets


def password_digest(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 260000).hex()


def reservation_token() -> str:
    return secrets.token_urlsafe(32)


def literal_search(keyword: str) -> str:
    return keyword


def deadline_open(now: int, deadline: int) -> bool:
    """post: __return__ == (now < deadline)"""
    return now < deadline


def can_edit(role: str, owner: int, actor: int) -> bool:
    """post: __return__ == (role == "SELLER" and owner == actor)"""
    return role == "SELLER" and owner == actor
