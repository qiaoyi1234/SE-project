"""Isolated test fixtures; an optional MySQL URL must name a *_test database."""

import os
import tempfile
import unittest
import uuid
from pathlib import Path
from urllib.parse import urlparse

from market.application import Application
from market.common import Actor, BusinessError, MutableClock


class MarketCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.clock = MutableClock()
        database = os.environ.get("MARKET_TEST_DATABASE", "")
        if database:
            if not urlparse(database).path.endswith("_test"):
                raise RuntimeError("测试 MySQL 数据库名称必须以 _test 结尾")
        else:
            database = str(Path(self.temp.name) / "market.sqlite3")
        self.app = Application(database, clock=self.clock)
        self.addCleanup(self.app.close)
        self.suffix = uuid.uuid4().hex[:12]
        self.buyer = self.actor("BUYER")
        self.seller = self.actor("SELLER")
        self.admin = self.actor("ADMIN")
        self.other = self.actor("BUYER")

    def actor(self, role):
        username = role.lower() + uuid.uuid4().hex[:12]
        result = self.app.account.register(
            {
                "username": username,
                "password": "Test12345",
                "role": role,
                "contact": username + "@example.test",
            },
            bootstrap=True,
        )
        return Actor(result["id"], username, role)

    def product(self, *, published=True, seller=None, **overrides):
        seller = seller or self.seller
        command = {
            "title": "机械键盘" + self.suffix,
            "price": "100.00",
            "category_tag": "数码" + self.suffix,
            "description": "九成新",
        }
        command.update(overrides)
        product_id = self.app.catalog.create(seller, command)["id"]
        if published:
            self.app.catalog.submit(seller, product_id)
            self.app.catalog.review(self.admin, product_id, {"approved": True})
        return product_id

    def order(self, product_id=None):
        product_id = product_id or self.product()
        reservation = self.app.trade.reserve(self.buyer, product_id)["id"]
        return self.app.trade.confirm(self.seller, reservation)["id"]

    def row(self, table, item_id):
        with self.app.db.transaction(write=False) as tx:
            return tx.one(f"SELECT * FROM {table} WHERE id=?", (item_id,))

    def count(self, table):
        with self.app.db.transaction(write=False) as tx:
            return tx.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]

    def reject(self, callable_, *args, status=None, **kwargs):
        with self.assertRaises(BusinessError) as result:
            callable_(*args, **kwargs)
        if status:
            self.assertEqual(result.exception.status, status)

    def record_violations(self, actor, count=5):
        with self.app.db.transaction() as tx:
            for index in range(count):
                self.app.credit.record(
                    tx,
                    self.admin,
                    actor.id,
                    "TEST",
                    "USER",
                    index,
                    "经核实的测试违规",
                )
