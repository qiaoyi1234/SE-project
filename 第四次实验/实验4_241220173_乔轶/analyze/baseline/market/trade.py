"""Reservation and order aggregates with transactional state changes (M4)."""

import uuid

from .common import SYSTEM, ProductQueryApi, require
from .states import ORDER_LABELS, RESERVATION_LABELS


class ContactVisibilityPolicy:
    def __init__(self, clock):
        self.clock = clock

    def can_view(self, tx, actor, product_id, peer_id):
        if actor.role == "ADMIN" or actor.id == peer_id:
            return True
        product = tx.one("SELECT seller_id FROM t_product WHERE id=? AND deleted=0", (product_id,))
        if not product:
            return False
        seller = product["seller_id"]
        if actor.id == seller:
            buyer = peer_id
        elif peer_id == seller:
            buyer = actor.id
        else:
            return False
        return (
            tx.one(
                "SELECT r.id FROM t_reservation r WHERE r.product_id=? AND r.buyer_id=? "
                "AND r.deleted=0 AND r.closed=0 AND ("
                "(r.state='WAIT_SELLER' AND r.confirm_deadline>?) OR "
                "(r.state='CONFIRMED' AND EXISTS (SELECT 1 FROM t_order o "
                "WHERE o.reservation_id=r.id AND o.deleted=0 AND "
                "(o.state='PLACED' OR (o.state='WAIT_PLACE' AND o.place_deadline>?))))) LIMIT 1",
                (product_id, buyer, self.clock.now(), self.clock.now()),
            )
            is not None
        )


class TradeAppService:
    def __init__(self, db, clock, catalog: ProductQueryApi, credit, audit, notify, deadline=86400):
        self.db = db
        self.clock = clock
        self.catalog = catalog
        self.credit = credit
        self.audit = audit
        self.notify = notify
        self.deadline = deadline
        self.contacts = ContactVisibilityPolicy(clock)

    def _reservation(self, tx, reservation_id):
        row = tx.one("SELECT * FROM t_reservation WHERE id=? AND deleted=0", (reservation_id,))
        require(row is not None, "预约不存在", 404)
        return row

    def _order(self, tx, order_id):
        row = tx.one("SELECT * FROM t_order WHERE id=? AND deleted=0", (order_id,))
        require(row is not None, "订单不存在", 404)
        return row

    def _reservation_transition(self, tx, row, target, *, closed=False):
        count = tx.execute(
            "UPDATE t_reservation SET state=?, closed=?, version=version+1 "
            "WHERE id=? AND state=? AND version=? AND deleted=0 AND closed=0",
            (target, int(closed), row["id"], row["state"], row["version"]),
        ).rowcount
        require(count == 1, "预约状态已变化，请刷新后重试")

    def _order_transition(self, tx, row, target):
        count = tx.execute(
            "UPDATE t_order SET state=? WHERE id=? AND state=? AND deleted=0",
            (target, row["id"], row["state"]),
        ).rowcount
        require(count == 1, "订单状态已变化，请刷新后重试")

    def reserve(self, actor, product_id):
        actor.allow("BUYER")
        with self.db.transaction() as tx:
            product = self.catalog.get(tx, product_id)
            # The product CAS and generated active_key uniqueness both guard the invariant.
            self.catalog.transition(tx, product, "RESERVE", actor)
            reservation_id = tx.insert(
                "t_reservation",
                product_id=product_id,
                buyer_id=actor.id,
                state="WAIT_SELLER",
                confirm_deadline=self.clock.now() + self.deadline,
                created_at=self.clock.now(),
            )
            self.audit.log(
                tx,
                actor,
                "RESERVE",
                "RESERVATION",
                reservation_id,
                "",
                "WAIT_SELLER",
                parties=(product["seller_id"],),
            )
            self.notify.send(
                tx,
                product["seller_id"],
                "NEW_RESERVATION",
                "有买家预约，请在24小时内确认",
                "RESERVATION",
                reservation_id,
            )
        return {"id": reservation_id}

    def confirm(self, actor, reservation_id):
        actor.allow("SELLER")
        with self.db.transaction() as tx:
            reservation = self._reservation(tx, reservation_id)
            require(reservation["state"] == "WAIT_SELLER", "当前预约不可确认")
            require(reservation["confirm_deadline"] > self.clock.now(), "预约已超过确认时限")
            product = self.catalog.get(tx, reservation["product_id"])
            self.catalog.transition(tx, product, "CONFIRM", actor)
            self._reservation_transition(tx, reservation, "CONFIRMED")
            order_id = tx.insert(
                "t_order",
                reservation_id=reservation_id,
                product_id=product["id"],
                buyer_id=reservation["buyer_id"],
                seller_id=actor.id,
                state="WAIT_PLACE",
                price=product["price"],
                place_deadline=self.clock.now() + self.deadline,
                created_at=self.clock.now(),
            )
            self.audit.log(
                tx,
                actor,
                "CONFIRM",
                "RESERVATION",
                reservation_id,
                "WAIT_SELLER",
                "CONFIRMED",
                parties=(reservation["buyer_id"],),
            )
            self.audit.log(
                tx,
                actor,
                "CREATE_ORDER",
                "ORDER",
                order_id,
                "",
                "WAIT_PLACE",
                parties=(reservation["buyer_id"],),
            )
            self.notify.send(
                tx,
                reservation["buyer_id"],
                "CONFIRMED",
                "卖家已确认，请在24小时内下单",
                "ORDER",
                order_id,
            )
        return {"id": order_id}

    def cancel_reservation(self, actor, reservation_id):
        actor.allow("BUYER")
        with self.db.transaction() as tx:
            row = self._reservation(tx, reservation_id)
            require(row["buyer_id"] == actor.id, "只能取消自己的预约", 403)
            require(row["state"] == "WAIT_SELLER", "卖家确认前才能取消预约，请检查订单")
            product = self.catalog.get(tx, row["product_id"])
            self.catalog.transition(tx, product, "RELEASE", actor)
            self._reservation_transition(tx, row, "CANCELLED", closed=True)
            self.audit.log(
                tx,
                actor,
                "CANCEL_RESERVATION",
                "RESERVATION",
                reservation_id,
                "WAIT_SELLER",
                "CANCELLED",
                parties=(product["seller_id"],),
            )
            self.notify.send(
                tx,
                product["seller_id"],
                "CANCEL_RESERVATION",
                "买家取消了预约",
                "RESERVATION",
                reservation_id,
            )

    def place(self, actor, order_id):
        actor.allow("BUYER")
        with self.db.transaction() as tx:
            row = self._order(tx, order_id)
            require(row["buyer_id"] == actor.id, "只能操作自己的订单", 403)
            self.credit.assert_available(tx, actor.id)
            require(row["state"] == "WAIT_PLACE", "当前订单不可下单，请勿重复提交")
            require(row["place_deadline"] > self.clock.now(), "已超过下单时限")
            product = self.catalog.get(tx, row["product_id"])
            require(product["state"] == "TRADING", "商品不在交易中")
            self._order_transition(tx, row, "PLACED")
            number = "CM" + uuid.uuid4().hex.upper()
            tx.execute(
                "UPDATE t_order SET order_no=?, placed_at=? WHERE id=?",
                (number, self.clock.now(), order_id),
            )
            self.audit.log(
                tx,
                actor,
                "PLACE",
                "ORDER",
                order_id,
                "WAIT_PLACE",
                "PLACED",
                parties=(row["seller_id"],),
            )
            self.notify.send(
                tx, row["seller_id"], "PLACED", "买家已下单，请联系线下交付", "ORDER", order_id
            )
        return {"id": order_id, "order_no": number}

    def complete(self, actor, order_id):
        actor.allow("BUYER", "SELLER")
        with self.db.transaction() as tx:
            row = self._order(tx, order_id)
            require(actor.id in (row["buyer_id"], row["seller_id"]), "只能确认自己的交易", 403)
            require(row["state"] == "PLACED", "只有已下单订单可确认交付")
            product = self.catalog.get(tx, row["product_id"])
            self.catalog.transition(tx, product, "COMPLETE", actor)
            self._order_transition(tx, row, "COMPLETED")
            tx.execute("UPDATE t_order SET completed_at=? WHERE id=?", (self.clock.now(), order_id))
            tx.execute("UPDATE t_reservation SET closed=1 WHERE id=?", (row["reservation_id"],))
            self.audit.log(
                tx,
                actor,
                "COMPLETE",
                "ORDER",
                order_id,
                "PLACED",
                "COMPLETED",
                parties=(row["buyer_id"], row["seller_id"]),
            )
            for user_id in (row["buyer_id"], row["seller_id"]):
                self.notify.send(
                    tx, user_id, "COMPLETED", "线下交付完成，联系方式权限已回收", "ORDER", order_id
                )

    def cancel_order(self, actor, order_id):
        actor.allow("BUYER")
        with self.db.transaction() as tx:
            row = self._order(tx, order_id)
            require(row["buyer_id"] == actor.id, "只能取消自己的订单", 403)
            require(row["state"] in ("WAIT_PLACE", "PLACED"), "终态订单不可取消")
            product = self.catalog.get(tx, row["product_id"])
            self.catalog.transition(tx, product, "RELEASE", actor)
            self._order_transition(tx, row, "CANCELLED")
            tx.execute("UPDATE t_reservation SET closed=1 WHERE id=?", (row["reservation_id"],))
            self.credit.record(
                tx, actor, actor.id, "BUYER_CANCEL", "ORDER", order_id, "卖家确认后买家取消下单"
            )
            self.audit.log(
                tx,
                actor,
                "CANCEL_ORDER",
                "ORDER",
                order_id,
                row["state"],
                "CANCELLED",
                parties=(row["seller_id"],),
            )
            self.notify.send(
                tx,
                row["seller_id"],
                "CANCEL_ORDER",
                "买家已取消订单，商品恢复发布",
                "ORDER",
                order_id,
            )

    def on_product_offline(self, tx, event):
        """Synchronous listener: changes and notifications share the caller transaction."""
        reservations = tx.all(
            "SELECT * FROM t_reservation WHERE product_id=? AND closed=0 "
            "AND state IN ('WAIT_SELLER', 'CONFIRMED') AND deleted=0",
            (event.product_id,),
        )
        for row in reservations:
            self._reservation_transition(tx, row, "VOID", closed=True)
            self.audit.log(
                tx,
                event.actor,
                "VOID_RESERVATION",
                "RESERVATION",
                row["id"],
                row["state"],
                "VOID",
                reason=event.reason,
                parties=(row["buyer_id"], event.seller_id),
            )
            self.notify.send(
                tx,
                row["buyer_id"],
                "PRODUCT_OFFLINE",
                "商品被下架或删除，预约已作废",
                "RESERVATION",
                row["id"],
            )
        orders = tx.all(
            "SELECT * FROM t_order WHERE product_id=? AND state IN ('WAIT_PLACE', 'PLACED')",
            (event.product_id,),
        )
        # REQ-028 uses CANCELLED for deletion; ordinary offline uses VOID (REQ-024).
        target = "CANCELLED" if event.deleted else "VOID"
        for row in orders:
            self._order_transition(tx, row, target)
            self.audit.log(
                tx,
                event.actor,
                "VOID_ORDER",
                "ORDER",
                row["id"],
                row["state"],
                target,
                reason=event.reason,
                parties=(row["buyer_id"], event.seller_id),
            )
            self.notify.send(
                tx, row["buyer_id"], "ORDER_VOID", "商品不可交易，订单已终止", "ORDER", row["id"]
            )
        self.notify.send(
            tx,
            event.seller_id,
            "PRODUCT_OFFLINE",
            "商品已下架或删除，关联交易已终止",
            "PRODUCT",
            event.product_id,
        )

    def delete_reservation(self, actor, reservation_id, reason):
        actor.allow("ADMIN")
        from .common import text

        reason = text(reason, "违规依据", 500)
        with self.db.transaction() as tx:
            row = self._reservation(tx, reservation_id)
            order = tx.one("SELECT * FROM t_order WHERE reservation_id=?", (reservation_id,))
            require(not order or order["state"] != "COMPLETED", "已完成交易关联预约不可删除")
            product = self.catalog.get(tx, row["product_id"])
            if not row["closed"] and row["state"] in ("WAIT_SELLER", "CONFIRMED"):
                self.catalog.transition(tx, product, "RELEASE", actor)
                self._reservation_transition(tx, row, "VOID", closed=True)
            if order and order["state"] in ("WAIT_PLACE", "PLACED"):
                self._order_transition(tx, order, "VOID")
                self.audit.log(
                    tx,
                    actor,
                    "VOID_ORDER",
                    "ORDER",
                    order["id"],
                    order["state"],
                    "VOID",
                    reason=reason,
                    parties=(row["buyer_id"], product["seller_id"]),
                )
            tx.execute("UPDATE t_reservation SET deleted=1, closed=1 WHERE id=?", (reservation_id,))
            self.audit.log(
                tx,
                actor,
                "DELETE_RESERVATION",
                "RESERVATION",
                reservation_id,
                row["state"],
                "DELETED",
                reason=reason,
                parties=(row["buyer_id"], product["seller_id"]),
            )
            for user_id in (row["buyer_id"], product["seller_id"]):
                self.notify.send(
                    tx, user_id, "RESERVATION_DELETED", reason, "RESERVATION", reservation_id
                )

    def list_reservations(self, actor):
        with self.db.transaction(write=False) as tx:
            if actor.role == "ADMIN":
                where, params = "1=1", ()
            elif actor.role == "SELLER":
                where, params = "p.seller_id=?", (actor.id,)
            else:
                where, params = "r.buyer_id=?", (actor.id,)
            rows = tx.all(
                "SELECT r.*, p.title, p.seller_id, u.username AS buyer_name "
                "FROM t_reservation r JOIN t_product p ON p.id=r.product_id "
                f"JOIN t_user u ON u.id=r.buyer_id WHERE r.deleted=0 AND {where} "
                "ORDER BY r.id DESC LIMIT 200",
                params,
            )
            for row in rows:
                row["state_label"] = RESERVATION_LABELS[row["state"]]
            return rows

    def list_orders(self, actor):
        with self.db.transaction(write=False) as tx:
            where, params = (
                ("1=1", ())
                if actor.role == "ADMIN"
                else ("(o.buyer_id=? OR o.seller_id=?)", (actor.id, actor.id))
            )
            rows = tx.all(
                "SELECT o.*, p.title FROM t_order o JOIN t_product p ON p.id=o.product_id "
                f"WHERE o.deleted=0 AND {where} ORDER BY o.id DESC LIMIT 200",
                params,
            )
            for row in rows:
                row["state_label"] = ORDER_LABELS[row["state"]]
                row["price"] = f"{row['price'] / 100:.2f}"
            return rows

    def contact(self, actor, product_id, peer_id):
        with self.db.transaction(write=False) as tx:
            require(
                self.contacts.can_view(tx, actor, product_id, peer_id),
                "当前无权查看该联系方式",
                403,
            )
            row = tx.one("SELECT username, contact FROM t_user WHERE id=?", (peer_id,))
            require(row is not None, "用户不存在", 404)
            return row

    def expire_reservation(self, reservation_id):
        with self.db.transaction() as tx:
            row = self._reservation(tx, reservation_id)
            if row["state"] != "WAIT_SELLER" or row["confirm_deadline"] > self.clock.now():
                return False
            product = self.catalog.get(tx, row["product_id"])
            self.catalog.transition(tx, product, "RELEASE", SYSTEM)
            self._reservation_transition(tx, row, "EXPIRED", closed=True)
            self.credit.record(
                tx,
                SYSTEM,
                product["seller_id"],
                "SELLER_TIMEOUT",
                "RESERVATION",
                reservation_id,
                "卖家超过24小时未确认预约",
            )
            self.audit.log(
                tx,
                SYSTEM,
                "EXPIRE_RESERVATION",
                "RESERVATION",
                reservation_id,
                "WAIT_SELLER",
                "EXPIRED",
                parties=(row["buyer_id"], product["seller_id"]),
            )
            self.notify.send(
                tx,
                row["buyer_id"],
                "RESERVATION_EXPIRED",
                "卖家确认超时，预约已失效",
                "RESERVATION",
                reservation_id,
            )
            self.notify.admins(
                tx, "RESERVATION_EXPIRED", "预约因卖家确认超时失效", "RESERVATION", reservation_id
            )
            return True

    def expire_order(self, order_id):
        with self.db.transaction() as tx:
            row = self._order(tx, order_id)
            if row["state"] != "WAIT_PLACE" or row["place_deadline"] > self.clock.now():
                return False
            product = self.catalog.get(tx, row["product_id"])
            self.catalog.transition(tx, product, "RELEASE", SYSTEM)
            self._order_transition(tx, row, "CANCELLED")
            tx.execute("UPDATE t_reservation SET closed=1 WHERE id=?", (row["reservation_id"],))
            self.credit.record(
                tx,
                SYSTEM,
                row["buyer_id"],
                "BUYER_TIMEOUT",
                "ORDER",
                order_id,
                "买家超过24小时未下单",
            )
            self.audit.log(
                tx,
                SYSTEM,
                "EXPIRE_ORDER",
                "ORDER",
                order_id,
                "WAIT_PLACE",
                "CANCELLED",
                parties=(row["buyer_id"], row["seller_id"]),
            )
            for user_id in (row["buyer_id"], row["seller_id"]):
                self.notify.send(
                    tx, user_id, "ORDER_EXPIRED", "下单超时，订单已取消", "ORDER", order_id
                )
            return True
