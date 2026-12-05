"""Accounts, PBKDF2 password hashes, lockout and server-side sessions (M1)."""

import hashlib
import hmac
import re
import secrets

from .common import Actor, BusinessError, require, text

HASH_ROUNDS = 260_000
SESSION_LIFETIME = 12 * 60 * 60


def password_hash(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), HASH_ROUNDS)
    return f"pbkdf2_sha256${HASH_ROUNDS}${salt}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    method, rounds, salt, expected = encoded.split("$")
    require(method == "pbkdf2_sha256", "密码格式无效", 500)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds)).hex()
    return hmac.compare_digest(digest, expected)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AccountService:
    def __init__(self, db, clock, audit, admin_invite=""):
        self.db = db
        self.clock = clock
        self.audit = audit
        self.admin_invite = admin_invite

    def register(self, command, *, bootstrap=False):
        username = text(command.get("username"), "用户名", 64)
        require(
            re.fullmatch(r"[\w.-]{3,64}", username) is not None,
            "用户名为 3-64 位字母数字或 ._-",
            400,
        )
        password = text(command.get("password"), "密码", 128)
        require(len(password) >= 8, "密码至少 8 位", 400)
        contact = text(command.get("contact"), "联系方式", 120)
        role = command.get("role")
        require(role in ("BUYER", "SELLER", "ADMIN"), "角色无效", 400)
        if role == "ADMIN" and not bootstrap:
            invitation = command.get("admin_invite", "")
            require(
                bool(self.admin_invite)
                and isinstance(invitation, str)
                and hmac.compare_digest(
                    invitation.encode("utf-8"), self.admin_invite.encode("utf-8")
                ),
                "管理员注册需要有效邀请码",
                403,
            )
        encoded = password_hash(password)
        with self.db.transaction() as tx:
            user_id = tx.insert(
                "t_user",
                username=username,
                password_hash=encoded,
                role=role,
                contact=contact,
                created_at=self.clock.now(),
            )
            tx.insert("t_login_attempt", user_id=user_id)
        return {"id": user_id, "username": username, "role": role}

    def login(self, command):
        username = text(command.get("username"), "用户名", 64)
        password = text(command.get("password"), "密码", 128)
        failure = None
        result = None
        with self.db.transaction() as tx:
            row = tx.one(
                "SELECT u.*, a.fail_count, a.locked_until FROM t_user u "
                "JOIN t_login_attempt a ON a.user_id=u.id WHERE username=?",
                (username,),
            )
            if row is None:
                # Avoid doing no password work for an unknown user.
                hashlib.pbkdf2_hmac("sha256", password.encode(), b"unknown-user", HASH_ROUNDS)
                failure = BusinessError("用户名或密码错误", 401)
            elif row["locked_until"] > self.clock.now():
                failure = BusinessError("连续登录失败，账号已锁定 30 分钟", 423)
            elif not verify_password(password, row["password_hash"]):
                count = row["fail_count"] + 1 if row["locked_until"] == 0 else 1
                locked_until = self.clock.now() + 1800 if count >= 5 else 0
                tx.execute(
                    "UPDATE t_login_attempt SET fail_count=?, locked_until=? WHERE user_id=?",
                    (count, locked_until, row["id"]),
                )
                failure = BusinessError("用户名或密码错误", 401)
            else:
                tx.execute(
                    "UPDATE t_login_attempt SET fail_count=0, locked_until=0 WHERE user_id=?",
                    (row["id"],),
                )
                token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
                tx.execute("DELETE FROM t_session WHERE expires_at<=?", (self.clock.now(),))
                tx.insert(
                    "t_session",
                    token_hash=token_hash(token),
                    user_id=row["id"],
                    csrf=csrf,
                    expires_at=self.clock.now() + SESSION_LIFETIME,
                )
                result = (token, csrf, self.public_user(row))
        # The failure counter must commit even though the login request is rejected.
        if failure:
            raise failure
        return result

    def authenticate(self, token, csrf=None):
        require(isinstance(token, str) and bool(token), "请先登录", 401)
        with self.db.transaction(write=False) as tx:
            row = tx.one(
                "SELECT u.*, s.csrf FROM t_session s JOIN t_user u ON u.id=s.user_id "
                "WHERE token_hash=? AND expires_at>?",
                (token_hash(token), self.clock.now()),
            )
            require(row is not None, "登录已过期，请重新登录", 401)
            if csrf is not None:
                require(
                    isinstance(csrf, str)
                    and csrf.isascii()
                    and hmac.compare_digest(row["csrf"], csrf),
                    "请求验证失败，请刷新页面",
                    403,
                )
            return Actor(row["id"], row["username"], row["role"])

    def logout(self, token):
        with self.db.transaction() as tx:
            tx.execute("DELETE FROM t_session WHERE token_hash=?", (token_hash(token),))

    def public_user(self, row):
        return {
            "id": row["id"],
            "username": row["username"],
            "role": row["role"],
            "banned_until": row["banned_until"],
            "is_banned": row["banned_until"] > self.clock.now(),
        }

    def me(self, actor):
        with self.db.transaction(write=False) as tx:
            row = tx.one("SELECT * FROM t_user WHERE id=?", (actor.id,))
            result = self.public_user(row)
            result["contact"] = row["contact"]
            result["violations"] = tx.one(
                "SELECT COUNT(*) AS n FROM t_violation WHERE user_id=?", (actor.id,)
            )["n"]
            return result

    def users(self, actor):
        actor.allow("ADMIN")
        with self.db.transaction(write=False) as tx:
            rows = tx.all("SELECT * FROM t_user ORDER BY id DESC LIMIT 500")
            return [{**self.public_user(row), "contact": row["contact"]} for row in rows]
