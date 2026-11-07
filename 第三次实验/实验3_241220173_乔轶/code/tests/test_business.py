"""Requirement-driven tests for state, privacy, credit and transaction guarantees."""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from unittest.mock import patch

from market.common import SYSTEM, BusinessError, money, six_months
from market.states import PRODUCT_LABELS, RULES, StateGuard, TransitionContext

from .support import MarketCase


class AccountTests(MarketCase):
    def test_registration_uniqueness_hash_and_session(self):
        row = self.row("t_user", self.buyer.id)
        self.assertNotIn("Test12345", row["password_hash"])
        self.assertTrue(row["password_hash"].startswith("pbkdf2_sha256$"))
        self.reject(
            self.app.account.register,
            {
                "username": self.buyer.username,
                "password": "Test12345",
                "role": "BUYER",
                "contact": "x",
            },
        )
        token, csrf, user = self.app.account.login(
            {"username": self.buyer.username, "password": "Test12345"}
        )
        self.assertEqual(self.app.account.authenticate(token, csrf), self.buyer)
        self.assertNotIn("password_hash", user)
        self.reject(self.app.account.authenticate, token, "wrong", status=403)
        self.app.account.logout(token)
        self.reject(self.app.account.authenticate, token, status=401)

    def test_admin_registration_requires_invitation(self):
        command = {
            "username": "newadmin" + self.suffix,
            "password": "Test12345",
            "role": "ADMIN",
            "contact": "x",
        }
        self.reject(self.app.account.register, command, status=403)
        self.app.account.admin_invite = "invitation-secret"
        command["admin_invite"] = "invitation-secret"
        self.assertEqual(self.app.account.register(command)["role"], "ADMIN")

    def test_five_failures_lock_even_correct_password_then_expire(self):
        for _ in range(5):
            self.reject(
                self.app.account.login,
                {"username": self.buyer.username, "password": "incorrect"},
                status=401,
            )
        correct = {"username": self.buyer.username, "password": "Test12345"}
        self.reject(self.app.account.login, correct, status=423)
        self.clock.advance(1800)
        self.app.account.login(correct)
        with self.app.db.transaction(write=False) as tx:
            self.assertEqual(
                tx.one("SELECT fail_count FROM t_login_attempt WHERE user_id=?", (self.buyer.id,))[
                    "fail_count"
                ],
                0,
            )

    def test_success_resets_consecutive_failures(self):
        self.reject(
            self.app.account.login, {"username": self.buyer.username, "password": "incorrect"}
        )
        self.app.account.login({"username": self.buyer.username, "password": "Test12345"})
        with self.app.db.transaction(write=False) as tx:
            self.assertEqual(
                tx.one("SELECT fail_count FROM t_login_attempt WHERE user_id=?", (self.buyer.id,))[
                    "fail_count"
                ],
                0,
            )


class CatalogTests(MarketCase):
    def test_review_reject_resubmit_and_terminal_product(self):
        product_id = self.product(published=False)
        self.app.catalog.submit(self.seller, product_id)
        self.reject(self.app.catalog.submit, self.seller, product_id)
        self.reject(
            self.app.catalog.review,
            self.admin,
            product_id,
            {"approved": False, "reason": ""},
            status=400,
        )
        self.app.catalog.review(self.admin, product_id, {"approved": False, "reason": "描述违规"})
        self.assertEqual(len(self.app.credit.violations(self.seller)), 1)
        self.app.catalog.edit(self.seller, product_id, {"description": "修改后的描述"})
        self.app.catalog.submit(self.seller, product_id)
        self.app.catalog.review(self.admin, product_id, {"approved": True})
        self.assertEqual(self.row("t_product", product_id)["state"], "PUBLISHED")

    def test_price_validation_and_ownership(self):
        for invalid in ("-1", "NaN", "Infinity", "abc", "1.001", None, True):
            with self.subTest(invalid=invalid):
                self.reject(money, invalid, status=400)
        self.assertEqual(money("0"), 0)
        product_id = self.product()
        other_seller = self.actor("SELLER")
        for actor in (self.buyer, self.admin, other_seller):
            self.reject(self.app.catalog.edit, actor, product_id, {"price": "10"}, status=403)
        self.app.catalog.edit(self.seller, product_id, {"price": "10.00"})
        self.assertEqual(self.row("t_product", product_id)["price"], 1000)

    def test_search_combination_paging_ranges_and_wildcard_literals(self):
        self.product(title="键盘100%" + self.suffix, price="20.00")
        self.product(title="键盘" + self.suffix, price="30.00")
        self.product(title="书籍" + self.suffix, price="10.00")
        params = {
            "keyword": "键盘",
            "category": self.suffix,
            "min_price": "20",
            "max_price": "30",
            "size": 1,
        }
        page = self.app.search.search(self.buyer, params)
        self.assertEqual(page["total"], 2)
        self.assertEqual(len(page["items"]), 1)
        self.assertEqual(self.app.search.search(self.buyer, {**params, "page": 99})["items"], [])
        self.assertEqual(
            self.app.search.search(self.buyer, {"keyword": "%" + self.suffix})["total"], 1
        )
        self.reject(
            self.app.search.search, self.buyer, {"min_price": "20", "max_price": "10"}, status=400
        )
        self.reject(self.app.search.search, self.buyer, {"scope": "all"}, status=403)

    def test_all_fifteen_rules_and_every_other_state_action_rejected(self):
        guard = StateGuard()
        self.assertEqual(len(RULES), 15)
        actions = {action for _, action in RULES}
        for state in PRODUCT_LABELS:
            for action in actions:
                context = TransitionContext({"state": state, "deleted": 0}, action, SYSTEM, "")
                if (state, action) in RULES:
                    guard.check(context, None)
                else:
                    self.reject(guard.check, context, None)

    def test_seller_offline_republish_requires_review(self):
        product_id = self.product()
        self.app.catalog.offline(self.seller, product_id, {})
        self.assertEqual(len(self.app.credit.violations(self.seller)), 1)
        self.assertEqual(self.app.search.search(self.buyer, {"category": self.suffix})["total"], 0)
        self.reject(self.app.trade.reserve, self.buyer, product_id)
        self.app.catalog.submit(self.seller, product_id)
        self.app.catalog.review(self.admin, product_id, {"approved": True})
        self.app.trade.reserve(self.buyer, product_id)


class TradeTests(MarketCase):
    def test_complete_flow_and_terminal_immutability(self):
        product_id = self.product()
        order_id = self.order(product_id)
        self.reject(self.app.trade.complete, self.seller, order_id)
        placed = self.app.trade.place(self.buyer, order_id)
        self.assertTrue(placed["order_no"].startswith("CM"))
        self.reject(self.app.trade.place, self.buyer, order_id)
        self.app.trade.complete(self.seller, order_id)
        self.assertEqual(self.row("t_product", product_id)["state"], "COMPLETED")
        self.assertEqual(self.row("t_order", order_id)["state"], "COMPLETED")
        self.reject(self.app.trade.complete, self.buyer, order_id)
        self.reject(self.app.trade.cancel_order, self.buyer, order_id)
        self.reject(self.app.catalog.edit, self.seller, product_id, {"price": "1"})
        self.reject(self.app.catalog.delete, self.admin, product_id, {"reason": "违规"})
        self.reject(self.app.catalog.offline, self.admin, product_id, {"reason": "违规"})

    def test_cancel_before_confirmation_and_rebook(self):
        product_id = self.product()
        reservation = self.app.trade.reserve(self.buyer, product_id)["id"]
        self.reject(self.app.trade.cancel_reservation, self.other, reservation, status=403)
        self.app.trade.cancel_reservation(self.buyer, reservation)
        self.reject(self.app.trade.confirm, self.seller, reservation)
        self.assertEqual(self.row("t_product", product_id)["state"], "PUBLISHED")
        self.app.trade.reserve(self.other, product_id)
        self.assertEqual(self.app.credit.violations(self.buyer), [])

    def test_order_cancel_in_both_open_states_releases_unique_key(self):
        for place in (False, True):
            product_id = self.product()
            order_id = self.order(product_id)
            if place:
                self.app.trade.place(self.buyer, order_id)
            self.reject(self.app.trade.cancel_order, self.seller, order_id, status=403)
            self.app.trade.cancel_order(self.buyer, order_id)
            self.reject(self.app.trade.cancel_order, self.buyer, order_id)
            self.app.trade.reserve(self.other, product_id)
        self.assertEqual(len(self.app.credit.violations(self.buyer)), 2)

    def test_contacts_are_visible_only_to_parties_and_reclaimed_on_end(self):
        product_id = self.product()
        self.reject(self.app.trade.contact, self.buyer, product_id, self.seller.id, status=403)
        self.app.trade.contact(self.admin, product_id, self.seller.id)
        reservation = self.app.trade.reserve(self.buyer, product_id)["id"]
        self.app.trade.contact(self.buyer, product_id, self.seller.id)
        self.app.trade.contact(self.seller, product_id, self.buyer.id)
        self.reject(self.app.trade.contact, self.other, product_id, self.seller.id, status=403)
        self.reject(self.app.trade.contact, self.buyer, product_id, self.other.id, status=403)
        self.app.trade.cancel_reservation(self.buyer, reservation)
        self.reject(self.app.trade.contact, self.buyer, product_id, self.seller.id, status=403)
        order_id = self.order(product_id)
        self.app.trade.place(self.buyer, order_id)
        self.app.trade.contact(self.buyer, product_id, self.seller.id)
        self.app.trade.complete(self.buyer, order_id)
        self.reject(self.app.trade.contact, self.buyer, product_id, self.seller.id, status=403)

    def test_twenty_concurrent_reservations_exactly_one_wins(self):
        product_id = self.product()
        barrier = threading.Barrier(20)

        def reserve(index):
            barrier.wait(timeout=20)
            try:
                actor = self.buyer if index % 2 else self.other
                self.app.trade.reserve(actor, product_id)
                return True
            except BusinessError:
                return False

        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(reserve, range(20)))
        self.assertEqual(sum(results), 1)
        with self.app.db.transaction(write=False) as tx:
            count = tx.one(
                "SELECT COUNT(*) AS n FROM t_reservation WHERE active_key=?", (product_id,)
            )["n"]
        self.assertEqual(count, 1)

    def test_unique_index_also_protects_direct_insert(self):
        product_id = self.product()
        self.app.trade.reserve(self.buyer, product_id)
        with self.assertRaises(BusinessError), self.app.db.transaction() as tx:
            tx.insert(
                "t_reservation",
                product_id=product_id,
                buyer_id=self.other.id,
                state="WAIT_SELLER",
                confirm_deadline=self.clock.now() + 100,
                created_at=self.clock.now(),
            )

    def test_racing_confirmation_and_cancel_leave_consistent_aggregate(self):
        product_id = self.product()
        reservation_id = self.app.trade.reserve(self.buyer, product_id)["id"]
        barrier = threading.Barrier(2)

        def operation(confirm):
            barrier.wait(timeout=10)
            try:
                if confirm:
                    self.app.trade.confirm(self.seller, reservation_id)
                else:
                    self.app.trade.cancel_reservation(self.buyer, reservation_id)
                return True
            except BusinessError:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(operation, (True, False))), 1)
        state = self.row("t_reservation", reservation_id)["state"]
        expected = "TRADING" if state == "CONFIRMED" else "PUBLISHED"
        self.assertEqual(self.row("t_product", product_id)["state"], expected)

    def test_product_offline_and_deletion_cascade(self):
        for delete in (False, True):
            product_id = self.product()
            order_id = self.order(product_id)
            self.reject(self.app.catalog.offline, self.seller, product_id, {"reason": "临时不用了"})
            self.reject(
                self.app.catalog.delete, self.seller, product_id, {"reason": "违规"}, status=403
            )
            self.reject(
                self.app.catalog.offline, self.admin, product_id, {"reason": ""}, status=400
            )
            if delete:
                self.app.catalog.delete(self.admin, product_id, {"reason": "经核实违规"})
            else:
                self.app.catalog.offline(self.admin, product_id, {"reason": "经核实违规"})
            order = self.row("t_order", order_id)
            self.assertEqual(order["state"], "CANCELLED" if delete else "VOID")
            self.assertEqual(self.row("t_reservation", order["reservation_id"])["state"], "VOID")
            self.reject(self.app.trade.contact, self.buyer, product_id, self.seller.id, status=403)
            self.assertEqual(self.row("t_product", product_id)["deleted"], int(delete))

    def test_admin_deleting_active_reservation_closes_order_and_releases(self):
        product_id = self.product()
        order_id = self.order(product_id)
        reservation_id = self.row("t_order", order_id)["reservation_id"]
        self.app.trade.delete_reservation(self.admin, reservation_id, "违规预约")
        self.assertEqual(self.row("t_reservation", reservation_id)["deleted"], 1)
        self.assertEqual(self.row("t_order", order_id)["state"], "VOID")
        self.assertEqual(self.row("t_product", product_id)["state"], "PUBLISHED")
        self.app.trade.reserve(self.other, product_id)

    def test_failure_rolls_back_product_order_notifications_and_audit(self):
        product_id = self.product()
        order_id = self.order(product_id)
        self.app.trade.place(self.buyer, order_id)
        before_logs, before_messages = self.count("t_operation_log"), self.count("t_notification")
        with (
            patch.object(
                self.app.notify, "send", side_effect=RuntimeError("injected disk failure")
            ),
            self.assertRaises(RuntimeError),
        ):
            self.app.trade.complete(self.buyer, order_id)
        self.assertEqual(self.row("t_product", product_id)["state"], "TRADING")
        self.assertEqual(self.row("t_order", order_id)["state"], "PLACED")
        self.assertEqual(self.count("t_operation_log"), before_logs)
        self.assertEqual(self.count("t_notification"), before_messages)


class TimeoutCreditAuditTests(MarketCase):
    def test_reservation_timeout_boundary_notifies_and_is_idempotent(self):
        product_id = self.product()
        reservation = self.app.trade.reserve(self.buyer, product_id)["id"]
        self.clock.advance(86399)
        self.assertFalse(self.app.trade.expire_reservation(reservation))
        self.clock.advance(1)
        self.reject(self.app.trade.confirm, self.seller, reservation)
        self.reject(self.app.trade.contact, self.buyer, product_id, self.seller.id, status=403)
        self.app.jobs.scan()
        self.app.jobs.scan()
        self.assertEqual(self.row("t_reservation", reservation)["state"], "EXPIRED")
        self.assertEqual(len(self.app.credit.violations(self.seller)), 1)
        self.assertTrue(
            any(
                n["kind"] == "RESERVATION_EXPIRED"
                for n in self.app.notify.list(self.buyer)["items"]
            )
        )
        self.assertTrue(
            any(
                n["kind"] == "RESERVATION_EXPIRED"
                for n in self.app.notify.list(self.admin)["items"]
            )
        )
        self.app.trade.reserve(self.other, product_id)

    def test_order_timeout_releases_contact_and_unique_key(self):
        product_id = self.product()
        order_id = self.order(product_id)
        self.clock.advance(86400)
        self.reject(self.app.trade.place, self.buyer, order_id)
        self.app.jobs.scan()
        self.app.jobs.scan()
        self.assertEqual(self.row("t_order", order_id)["state"], "CANCELLED")
        self.assertEqual(len(self.app.credit.violations(self.buyer)), 1)
        self.reject(self.app.trade.contact, self.buyer, product_id, self.seller.id, status=403)
        self.app.trade.reserve(self.other, product_id)

    def test_calendar_month_boundaries(self):
        date = datetime(2026, 8, 31, tzinfo=UTC).timestamp()
        self.assertEqual(
            datetime.fromtimestamp(six_months(date), UTC).date().isoformat(), "2027-02-28"
        )

    def test_sliding_window_ban_permissions_expiry_and_early_unban(self):
        self.record_violations(self.buyer)
        self.assertTrue(self.app.account.me(self.buyer)["is_banned"])
        self.app.account.login({"username": self.buyer.username, "password": "Test12345"})
        product_id = self.product()
        self.app.search.search(self.buyer, {})
        self.reject(self.app.trade.reserve, self.buyer, product_id, status=403)
        request_id = self.app.credit.request_unban(self.buyer, {"reason": "申请整改后解封"})["id"]
        self.app.credit.handle_unban(
            self.admin, request_id, {"approved": True, "reason": "已确认整改"}
        )
        self.assertFalse(self.app.account.me(self.buyer)["is_banned"])
        self.record_violations(self.seller)
        self.reject(self.app.catalog.edit, self.seller, product_id, {"price": "1"}, status=403)
        self.clock.timestamp = six_months(self.clock.now())
        self.app.jobs.scan()
        self.assertFalse(self.app.account.me(self.seller)["is_banned"])

    def test_old_violations_do_not_count_in_sliding_window(self):
        self.record_violations(self.buyer, 4)
        self.clock.timestamp = six_months(self.clock.now()) + 1
        with self.app.db.transaction() as tx:
            self.app.credit.record(tx, self.admin, self.buyer.id, "NEW", "USER", 99, "新违规")
        self.assertFalse(self.app.account.me(self.buyer)["is_banned"])

    def test_duplicate_report_counts_once_and_retains_history(self):
        command = {"target_type": "USER", "target_id": self.seller.id, "reason": "违规行为"}
        report_id = self.app.credit.report(self.buyer, command)["id"]
        self.reject(self.app.credit.report, self.buyer, command)
        self.app.credit.handle_report(self.admin, report_id, {"valid": True, "reason": "已经核实"})
        self.reject(
            self.app.credit.handle_report, self.admin, report_id, {"valid": True, "reason": "重复"}
        )
        self.assertEqual(len(self.app.credit.violations(self.seller)), 1)
        self.clock.advance(364 * 86400)
        self.assertEqual(self.app.credit.reports(self.buyer)[0]["id"], report_id)

    def test_audit_scope_notifications_and_database_immutability(self):
        product_id = self.product()
        self.app.trade.reserve(self.buyer, product_id)
        buyer_logs = self.app.audit.query(self.buyer, {})["items"]
        unrelated = self.app.audit.query(self.other, {})["items"]
        self.assertTrue(buyer_logs)
        self.assertFalse(unrelated)
        self.assertEqual(
            self.app.audit.query(self.other, {"target_id": buyer_logs[0]["target_id"]})["items"], []
        )
        message = self.app.notify.list(self.seller)["items"][0]
        self.reject(self.app.notify.mark_read, self.buyer, message["id"], status=403)
        self.app.notify.mark_read(self.seller, message["id"])
        with self.assertRaises(BusinessError), self.app.db.transaction() as tx:
            tx.execute("DELETE FROM t_operation_log WHERE id=?", (buyer_logs[0]["id"],))
        with self.app.db.transaction(write=False) as tx:
            self.assertIsNotNone(
                tx.one("SELECT id FROM t_operation_log WHERE id=?", (buyer_logs[0]["id"],))
            )

    def test_statistics_use_exact_completed_and_published_scopes(self):
        product_id = self.product()
        self.product()
        order_id = self.order(product_id)
        self.app.trade.place(self.buyer, order_id)
        self.app.trade.complete(self.seller, order_id)
        stats = self.app.statistics.query(self.seller, {})
        category = next(
            c for c in stats["on_sale_by_category"] if c["category_tag"].endswith(self.suffix)
        )
        self.assertEqual(category["count"], 1)
        self.assertEqual(stats["seller_completed"], 1)
        self.assertEqual(stats["trades_in_range"], 1)
        self.reject(self.app.statistics.query, self.buyer, {"user_id": self.seller.id}, status=403)
        self.reject(self.app.statistics.query, self.buyer, {"start": 100, "end": 50}, status=400)

    def test_persistence_survives_application_restart(self):
        if self.app.db.mysql:
            self.skipTest(
                "SQLite restart-specific; MySQL persistence is exercised by new connections"
            )
        from market.application import Application

        product_id = self.product()
        restarted = Application(self.app.db.location, clock=self.clock)
        self.assertEqual(restarted.search.detail(self.buyer, product_id)["id"], product_id)
        connection = sqlite3.connect(self.app.db.location)
        try:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            connection.close()
