"""Composition root and bounded, idempotent timeout scanning."""

import logging
import threading

from .account import AccountService
from .audit import AuditAppService, StatisticsService
from .catalog import ProductAppService
from .common import SYSTEM, BusinessError, Clock
from .credit import CreditAppService
from .database import Database
from .notify import NotificationAppService
from .search import ProductSearchService
from .trade import TradeAppService

LOGGER = logging.getLogger(__name__)


class TimeoutJob:
    BATCH = 200

    def __init__(self, app):
        self.app = app
        self.stop_event = threading.Event()
        self.thread = None

    def scan(self):
        processed = 0
        for table, state, deadline, handler in (
            ("t_reservation", "WAIT_SELLER", "confirm_deadline", self.app.trade.expire_reservation),
            ("t_order", "WAIT_PLACE", "place_deadline", self.app.trade.expire_order),
        ):
            while True:
                with self.app.db.transaction(write=False) as tx:
                    rows = tx.all(
                        f"SELECT id FROM {table} WHERE state=? AND {deadline}<=? "
                        f"AND deleted=0 ORDER BY {deadline}, id LIMIT ?",
                        (state, self.app.clock.now(), self.BATCH),
                    )
                if not rows:
                    break
                progressed = 0
                for row in rows:
                    try:
                        progressed += int(handler(row["id"]))
                    except BusinessError:
                        # Another request may have already advanced the aggregate.
                        LOGGER.debug("Concurrent timeout conflict for %s/%s", table, row["id"])
                processed += progressed
                if not progressed:
                    break
        with self.app.db.transaction() as tx:
            self.app.credit.expire_bans(tx, SYSTEM)
        return processed

    def start(self, interval=30):
        def run():
            while not self.stop_event.wait(interval):
                try:
                    self.scan()
                except Exception:
                    LOGGER.exception("Timeout scan failed; the next scan will retry")

        self.thread = threading.Thread(target=run, name="timeout-job", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)


class Application:
    def __init__(self, database, *, clock=None, deadline=86400, admin_invite=""):
        self.clock = clock or Clock()
        self.db = Database(database)
        self.db.initialize()
        self.db.warm_pool()
        self.audit = AuditAppService(self.db, self.clock)
        self.notify = NotificationAppService(self.db, self.clock)
        self.credit = CreditAppService(self.db, self.clock, self.audit, self.notify)
        self.account = AccountService(self.db, self.clock, self.audit, admin_invite)
        self.catalog = ProductAppService(self.db, self.clock, self.credit, self.audit, self.notify)
        self.search = ProductSearchService(self.db)
        self.trade = TradeAppService(
            self.db, self.clock, self.catalog, self.credit, self.audit, self.notify, deadline
        )
        self.catalog.offline_listeners.append(self.trade.on_product_offline)
        self.statistics = StatisticsService(self.db)
        self.jobs = TimeoutJob(self)

    def close(self):
        self.jobs.stop()
        self.db.close()

    def seed_demo(self):
        """Only create missing demo accounts; never reset existing passwords/data."""
        from .common import Actor

        actors = {}
        for username, role in (("admin", "ADMIN"), ("seller", "SELLER"), ("buyer", "BUYER")):
            with self.db.transaction(write=False) as tx:
                row = tx.one("SELECT id FROM t_user WHERE username=?", (username,))
            if row is None:
                row = self.account.register(
                    {
                        "username": username,
                        "password": "Demo12345",
                        "role": role,
                        "contact": f"{username}@campus.example",
                    },
                    bootstrap=True,
                )
            actors[role] = Actor(row["id"], username, role)
        with self.db.transaction(write=False) as tx:
            exists = tx.one("SELECT COUNT(*) AS n FROM t_product")["n"]
        if not exists:
            goods = (
                ("罗技 K380 蓝牙键盘", "数码", "120.00", "九成新，支持多设备切换，校内面交。"),
                ("考研数学教材与真题", "图书", "45.00", "整套教材，无笔记，书角有轻微使用痕迹。"),
                ("宿舍护眼台灯", "生活", "35.00", "三档调光，配件齐全，支持当面验货。"),
                ("轻便运动跑鞋 42 码", "运动", "180.00", "只穿过两次，鞋盒仍在，欢迎试穿。"),
                ("便携蓝牙音箱", "数码", "68.00", "续航良好，附充电线。"),
                ("待审核：人体工学鼠标", "数码", "85.00", "待管理员审核后展示。"),
            )
            for index, (title, category, price, description) in enumerate(goods):
                product_id = self.catalog.create(
                    actors["SELLER"],
                    {
                        "title": title,
                        "category_tag": category,
                        "price": price,
                        "description": description,
                    },
                )["id"]
                self.catalog.submit(actors["SELLER"], product_id)
                if index < 5:
                    self.catalog.review(actors["ADMIN"], product_id, {"approved": True})
