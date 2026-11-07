"""Per-unit-of-work connections with a SQLite and MySQL-compatible SQL schema."""

import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Full, LifoQueue
from urllib.parse import unquote, urlparse

from .common import BusinessError

SCHEMA = """
CREATE TABLE IF NOT EXISTS t_user (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 username VARCHAR(64) NOT NULL UNIQUE,
 password_hash VARCHAR(256) NOT NULL,
 role VARCHAR(16) NOT NULL,
 contact VARCHAR(120) NOT NULL,
 banned_until DOUBLE NOT NULL DEFAULT 0,
 created_at DOUBLE NOT NULL
);
CREATE TABLE IF NOT EXISTS t_login_attempt (
 user_id BIGINT PRIMARY KEY REFERENCES t_user(id),
 fail_count INTEGER NOT NULL DEFAULT 0,
 locked_until DOUBLE NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS t_session (
 token_hash VARCHAR(64) PRIMARY KEY,
 user_id BIGINT NOT NULL REFERENCES t_user(id),
 csrf VARCHAR(64) NOT NULL,
 expires_at DOUBLE NOT NULL
);
CREATE TABLE IF NOT EXISTS t_product (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 seller_id BIGINT NOT NULL REFERENCES t_user(id),
 title VARCHAR(100) NOT NULL,
 description VARCHAR(2000) NOT NULL,
 category_tag VARCHAR(50) NOT NULL,
 price BIGINT NOT NULL CHECK(price >= 0),
 state VARCHAR(20) NOT NULL,
 version INTEGER NOT NULL DEFAULT 0,
 deleted INTEGER NOT NULL DEFAULT 0,
 review_reason VARCHAR(500) NOT NULL DEFAULT '',
 created_at DOUBLE NOT NULL,
 updated_at DOUBLE NOT NULL
);
CREATE TABLE IF NOT EXISTS t_product_image (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 product_id BIGINT NOT NULL REFERENCES t_product(id),
 url VARCHAR(100) NOT NULL,
 sort INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS t_reservation (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 product_id BIGINT NOT NULL REFERENCES t_product(id),
 buyer_id BIGINT NOT NULL REFERENCES t_user(id),
 state VARCHAR(20) NOT NULL,
 closed INTEGER NOT NULL DEFAULT 0,
 deleted INTEGER NOT NULL DEFAULT 0,
 version INTEGER NOT NULL DEFAULT 0,
 confirm_deadline DOUBLE NOT NULL,
 created_at DOUBLE NOT NULL,
 active_key BIGINT GENERATED ALWAYS AS (
  CASE WHEN state IN ('WAIT_SELLER', 'CONFIRMED') AND closed=0 AND deleted=0
  THEN product_id ELSE NULL END
 ) STORED,
 UNIQUE(active_key)
);
CREATE TABLE IF NOT EXISTS t_order (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 reservation_id BIGINT NOT NULL UNIQUE REFERENCES t_reservation(id),
 product_id BIGINT NOT NULL REFERENCES t_product(id),
 buyer_id BIGINT NOT NULL REFERENCES t_user(id),
 seller_id BIGINT NOT NULL REFERENCES t_user(id),
 state VARCHAR(20) NOT NULL,
 order_no VARCHAR(64) UNIQUE,
 price BIGINT NOT NULL,
 place_deadline DOUBLE NOT NULL,
 created_at DOUBLE NOT NULL,
 placed_at DOUBLE,
 completed_at DOUBLE,
 deleted INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS t_violation (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 user_id BIGINT NOT NULL REFERENCES t_user(id),
 kind VARCHAR(40) NOT NULL,
 target_type VARCHAR(30) NOT NULL,
 target_id BIGINT NOT NULL,
 reason VARCHAR(500) NOT NULL,
 occurred_at DOUBLE NOT NULL,
 UNIQUE(user_id, kind, target_type, target_id)
);
CREATE TABLE IF NOT EXISTS t_ban (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 user_id BIGINT NOT NULL REFERENCES t_user(id),
 start_at DOUBLE NOT NULL,
 end_at DOUBLE NOT NULL,
 status VARCHAR(16) NOT NULL
);
CREATE TABLE IF NOT EXISTS t_report (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 reporter_id BIGINT NOT NULL REFERENCES t_user(id),
 target_type VARCHAR(16) NOT NULL,
 target_id BIGINT NOT NULL,
 reported_user_id BIGINT NOT NULL REFERENCES t_user(id),
 reason VARCHAR(500) NOT NULL,
 status VARCHAR(16) NOT NULL,
 result_reason VARCHAR(500) NOT NULL DEFAULT '',
 created_at DOUBLE NOT NULL,
 handled_at DOUBLE,
 UNIQUE(reporter_id, target_type, target_id)
);
CREATE TABLE IF NOT EXISTS t_unban_request (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 user_id BIGINT NOT NULL REFERENCES t_user(id),
 reason VARCHAR(500) NOT NULL,
 status VARCHAR(16) NOT NULL,
 result_reason VARCHAR(500) NOT NULL DEFAULT '',
 created_at DOUBLE NOT NULL
);
CREATE TABLE IF NOT EXISTS t_notification (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 user_id BIGINT NOT NULL REFERENCES t_user(id),
 kind VARCHAR(40) NOT NULL,
 content VARCHAR(1000) NOT NULL,
 target_type VARCHAR(30) NOT NULL,
 target_id BIGINT NOT NULL,
 is_read INTEGER NOT NULL DEFAULT 0,
 created_at DOUBLE NOT NULL
);
CREATE TABLE IF NOT EXISTS t_operation_log (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 operator_id BIGINT NOT NULL,
 action VARCHAR(40) NOT NULL,
 target_type VARCHAR(30) NOT NULL,
 target_id BIGINT NOT NULL,
 before_state VARCHAR(30) NOT NULL,
 after_state VARCHAR(30) NOT NULL,
 reason VARCHAR(500) NOT NULL,
 created_at DOUBLE NOT NULL
);
CREATE TABLE IF NOT EXISTS t_log_party (
 log_id BIGINT NOT NULL REFERENCES t_operation_log(id),
 user_id BIGINT NOT NULL REFERENCES t_user(id),
 PRIMARY KEY(log_id, user_id)
);
"""

INDEXES = {
    "idx_product_search": "t_product (state, deleted, category_tag, price)",
    "idx_product_owner": "t_product (seller_id, deleted)",
    "idx_reservation_deadline": "t_reservation (state, confirm_deadline)",
    "idx_reservation_buyer": "t_reservation (product_id, buyer_id, state)",
    "idx_order_deadline": "t_order (state, place_deadline)",
    "idx_order_buyer": "t_order (buyer_id, state)",
    "idx_violation_user_time": "t_violation (user_id, occurred_at)",
    "idx_oplog_target": "t_operation_log (target_type, target_id)",
    "idx_oplog_operator": "t_operation_log (operator_id, created_at)",
    "idx_notification_user": "t_notification (user_id, is_read)",
}


class UnitOfWork:
    def __init__(self, connection, mysql: bool):
        self.connection = connection
        self.mysql = mysql

    def execute(self, sql: str, params=()):
        if self.mysql:
            sql = sql.replace("?", "%s")
        cursor = self.connection.cursor()
        cursor.execute(sql, tuple(params))
        return cursor

    def one(self, sql: str, params=()) -> dict | None:
        cursor = self.execute(sql, params)
        row = cursor.fetchone()
        cursor.close()
        return dict(row) if row is not None else None

    def all(self, sql: str, params=()) -> list[dict]:
        cursor = self.execute(sql, params)
        rows = [dict(row) for row in cursor.fetchall()]
        cursor.close()
        return rows

    def insert(self, table: str, **values) -> int:
        # Identifiers are internal constants; all external values are bound parameters.
        columns = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        cursor = self.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", values.values())
        result = cursor.lastrowid
        cursor.close()
        return result


class Database:
    def __init__(self, location: str):
        self.location = location
        self.mysql = location.startswith("mysql://")
        self._pool = LifoQueue(maxsize=32)
        self._slots = threading.BoundedSemaphore(32)
        if not self.mysql:
            Path(location).resolve().parent.mkdir(parents=True, exist_ok=True)

    def connect(self):
        if self.mysql:
            if not self._slots.acquire(timeout=10):
                raise BusinessError("数据库连接繁忙，请稍后重试", 503)
            try:
                return self._mysql_connect()
            except Exception:
                self._slots.release()
                raise
        connection = sqlite3.connect(self.location, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    def _mysql_connect(self):
        try:
            cached = self._pool.get_nowait()
        except Empty:
            cached = None
        if cached is not None:
            try:
                # Reconnect stale idle connections before beginning a new unit of work.
                cached.ping(reconnect=True)
                return cached
            except Exception:
                cached.close()
        try:
            import pymysql
        except ImportError:
            raise RuntimeError("MySQL 模式需先安装 PyMySQL：pip install '.[mysql]'") from None
        url = urlparse(self.location)
        return pymysql.connect(
            host=url.hostname or "127.0.0.1",
            port=url.port or 3306,
            user=unquote(url.username or "root"),
            password=unquote(url.password or ""),
            database=url.path.lstrip("/"),
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=False,
            init_command="SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED",
        )

    def _release(self, connection):
        if self.mysql:
            try:
                self._pool.put_nowait(connection)
                return
            except Full:
                connection.close()
            finally:
                self._slots.release()
            return
        connection.close()

    def close(self):
        while True:
            try:
                self._pool.get_nowait().close()
            except Empty:
                break

    def warm_pool(self, size=20):
        """Establish baseline capacity before accepting the first concurrent requests."""
        if not self.mysql:
            return
        connections = []
        try:
            for _ in range(size):
                connections.append(self.connect())
        finally:
            for connection in connections:
                self._release(connection)

    @contextmanager
    def transaction(self, *, write=True):
        connection = self.connect()
        try:
            if not self.mysql:
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield UnitOfWork(connection, self.mysql)
            connection.commit()
        except sqlite3.IntegrityError as error:
            connection.rollback()
            raise BusinessError("重复提交或数据约束冲突") from error
        except Exception as error:
            connection.rollback()
            if self.mysql:
                import pymysql

                if isinstance(error, pymysql.IntegrityError):
                    raise BusinessError("重复提交或数据约束冲突") from error
                if isinstance(error, pymysql.OperationalError) and error.args[0] == 1644:
                    raise BusinessError("操作记录不可修改或删除", 403) from error
                if isinstance(error, pymysql.OperationalError) and error.args[0] in (1205, 1213):
                    raise BusinessError("并发操作冲突，请刷新后重试") from error
            raise
        finally:
            self._release(connection)

    def initialize(self):
        connection = self.connect()
        try:
            if not self.mysql:
                connection.execute("PRAGMA journal_mode=WAL")
            tx = UnitOfWork(connection, self.mysql)
            schema = SCHEMA
            if self.mysql:
                schema = schema.replace(
                    "INTEGER PRIMARY KEY AUTOINCREMENT", "BIGINT PRIMARY KEY AUTO_INCREMENT"
                )
            for statement in schema.split(";"):
                if statement.strip():
                    tx.execute(statement).close()
            if self.mysql:
                self._mysql_constraints(tx)
            existing = set()
            if self.mysql:
                rows = tx.all(
                    "SELECT INDEX_NAME AS name FROM information_schema.STATISTICS "
                    "WHERE TABLE_SCHEMA=DATABASE()"
                )
                existing = {row["name"] for row in rows}
            for name, definition in INDEXES.items():
                if self.mysql and name in existing:
                    continue
                qualifier = "" if self.mysql else "IF NOT EXISTS "
                tx.execute(f"CREATE INDEX {qualifier}{name} ON {definition}").close()
            if not self.mysql:
                for operation in ("UPDATE", "DELETE"):
                    tx.execute(
                        f"CREATE TRIGGER IF NOT EXISTS log_no_{operation.lower()} "
                        f"BEFORE {operation} ON t_operation_log "
                        "BEGIN SELECT RAISE(ABORT, 'audit logs are immutable'); END"
                    ).close()
            connection.commit()
        finally:
            self._release(connection)

    def _mysql_constraints(self, tx):
        # MySQL 8 ignores inline REFERENCES; install real table-level foreign keys.
        existing = {
            (row["table_name"], row["column_name"])
            for row in tx.all(
                "SELECT TABLE_NAME AS table_name, COLUMN_NAME AS column_name "
                "FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA=DATABASE() "
                "AND REFERENCED_TABLE_NAME IS NOT NULL"
            )
        }
        for statement in SCHEMA.split(";"):
            table_match = re.search(r"CREATE TABLE IF NOT EXISTS (\w+)", statement)
            if not table_match:
                continue
            table = table_match[1]
            foreign_keys = re.findall(r"(\w+) BIGINT[^\n,]*?REFERENCES (\w+)\((\w+)\)", statement)
            for column, target, target_column in foreign_keys:
                if (table, column) not in existing:
                    tx.execute(
                        f"ALTER TABLE {table} ADD CONSTRAINT fk_{table}_{column} "
                        f"FOREIGN KEY ({column}) REFERENCES {target} ({target_column})"
                    ).close()
        triggers = {
            row["name"]
            for row in tx.all(
                "SELECT TRIGGER_NAME AS name FROM information_schema.TRIGGERS "
                "WHERE TRIGGER_SCHEMA=DATABASE()"
            )
        }
        for operation in ("UPDATE", "DELETE"):
            name = "log_no_" + operation.lower()
            if name not in triggers:
                tx.execute(
                    f"CREATE TRIGGER {name} BEFORE {operation} ON t_operation_log FOR EACH ROW "
                    "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='audit logs are immutable'"
                ).close()
