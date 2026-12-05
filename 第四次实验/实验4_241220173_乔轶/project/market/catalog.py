"""Product write ownership, guards and synchronous offline events (M2)."""

from dataclasses import dataclass

from .common import Actor, money, require, text
from .states import ProductStateMachine, TransitionContext


@dataclass(frozen=True)
class ProductOfflineEvent:
    product_id: int
    seller_id: int
    actor: Actor
    reason: str
    deleted: bool = False


class ProductAppService:
    def __init__(self, db, clock, credit, audit, notify):
        self.db = db
        self.clock = clock
        self.credit = credit
        self.audit = audit
        self.notify = notify
        self.machine = ProductStateMachine(credit)
        self.offline_listeners = []

    def get(self, tx, product_id):
        row = tx.one("SELECT * FROM t_product WHERE id=? AND deleted=0", (product_id,))
        require(row is not None, "商品不存在或已删除", 404)
        return row

    def transition(self, tx, product, action, actor, reason=""):
        context = TransitionContext(product, action, actor, reason)
        target = self.machine.check(context, tx)
        changed = tx.execute(
            "UPDATE t_product SET state=?, version=version+1, updated_at=? "
            "WHERE id=? AND state=? AND version=? AND deleted=0",
            (target, self.clock.now(), product["id"], product["state"], product["version"]),
        ).rowcount
        require(changed == 1, "商品状态已变化，请刷新后重试")
        product["state"] = target
        product["version"] += 1
        return target

    def create(self, actor, command):
        actor.allow("SELLER")
        title = text(command.get("title"), "商品名称", 100)
        category = text(command.get("category_tag"), "分类标签", 50)
        description = text(command.get("description", ""), "商品描述", 2000, optional=True)
        price = money(command.get("price"))
        with self.db.transaction() as tx:
            self.credit.assert_available(tx, actor.id)
            product_id = tx.insert(
                "t_product",
                seller_id=actor.id,
                title=title,
                description=description,
                category_tag=category,
                price=price,
                state="DRAFT",
                created_at=self.clock.now(),
                updated_at=self.clock.now(),
            )
            self.audit.log(tx, actor, "CREATE", "PRODUCT", product_id, "", "DRAFT")
        return {"id": product_id}

    def edit(self, actor, product_id, command):
        actor.allow("SELLER")
        with self.db.transaction() as tx:
            product = self.get(tx, product_id)
            require(product["seller_id"] == actor.id, "只能修改自己的商品", 403)
            self.credit.assert_available(tx, actor.id)
            require(product["state"] != "COMPLETED", "已完成商品不可修改")
            fields = {}
            if "price" in command:
                fields["price"] = money(command["price"])
            content_fields = {"title": 100, "description": 2000, "category_tag": 50}
            for key, limit in content_fields.items():
                if key in command:
                    require(
                        product["state"] in ("DRAFT", "REJECTED", "OFFLINE"),
                        "商品内容只能在草稿、驳回或下架时修改",
                    )
                    fields[key] = text(command[key], key, limit, optional=key == "description")
            require(bool(fields), "没有可修改的字段", 400)
            clause = ", ".join(f"{key}=?" for key in fields)
            count = tx.execute(
                f"UPDATE t_product SET {clause}, version=version+1, updated_at=? "
                "WHERE id=? AND version=?",
                [*fields.values(), self.clock.now(), product_id, product["version"]],
            ).rowcount
            require(count == 1, "商品已被修改，请重试")
            self.audit.log(
                tx, actor, "EDIT_PRODUCT", "PRODUCT", product_id, product["state"], product["state"]
            )

    def submit(self, actor, product_id):
        with self.db.transaction() as tx:
            product = self.get(tx, product_id)
            before = product["state"]
            self.transition(tx, product, "SUBMIT", actor)
            self.audit.log(tx, actor, "SUBMIT", "PRODUCT", product_id, before, "PENDING")
            self.notify.admins(tx, "REVIEW", "有新的商品待审核", "PRODUCT", product_id)

    def review(self, actor, product_id, command):
        approved = command.get("approved")
        require(type(approved) is bool, "请明确是否通过审核", 400)
        reason = text(command.get("reason", ""), "审核理由", 500, optional=approved)
        action = "APPROVE" if approved else "REJECT"
        with self.db.transaction() as tx:
            product = self.get(tx, product_id)
            self.transition(tx, product, action, actor, reason)
            tx.execute("UPDATE t_product SET review_reason=? WHERE id=?", (reason, product_id))
            if not approved:
                self.credit.record(
                    tx,
                    actor,
                    product["seller_id"],
                    "REJECTED_PRODUCT",
                    "PRODUCT_REVIEW",
                    product_id * 1_000_000 + product["version"],
                    reason,
                )
            self.audit.log(
                tx,
                actor,
                action,
                "PRODUCT",
                product_id,
                "PENDING",
                product["state"],
                reason=reason,
                parties=(product["seller_id"],),
            )
            self.notify.send(
                tx,
                product["seller_id"],
                "REVIEW_RESULT",
                "商品审核通过" if approved else f"商品审核驳回：{reason}",
                "PRODUCT",
                product_id,
            )

    def offline(self, actor, product_id, command):
        reason = text(command.get("reason", ""), "下架理由", 500, optional=actor.role == "SELLER")
        with self.db.transaction() as tx:
            product = self.get(tx, product_id)
            before = product["state"]
            action = "ADMIN_OFFLINE" if actor.role == "ADMIN" else "SELLER_OFFLINE"
            self.transition(tx, product, action, actor, reason)
            event = ProductOfflineEvent(product_id, product["seller_id"], actor, reason)
            for listener in self.offline_listeners:
                listener(tx, event)
            if actor.role == "SELLER" and not reason:
                self.credit.record(
                    tx,
                    actor,
                    actor.id,
                    "OFFLINE_WITHOUT_REASON",
                    "PRODUCT_OFFLINE",
                    product_id * 1_000_000 + product["version"],
                    "卖家无理由下架商品",
                )
            self.audit.log(
                tx,
                actor,
                action,
                "PRODUCT",
                product_id,
                before,
                "OFFLINE",
                reason=reason,
                parties=(product["seller_id"],),
            )

    def delete(self, actor, product_id, command):
        actor.allow("ADMIN")
        reason = text(command.get("reason"), "违规依据", 500)
        with self.db.transaction() as tx:
            product = self.get(tx, product_id)
            require(product["state"] != "COMPLETED", "已完成的商品与订单不可删除")
            count = tx.execute(
                "UPDATE t_product SET deleted=1, version=version+1, updated_at=? "
                "WHERE id=? AND version=? AND deleted=0",
                (self.clock.now(), product_id, product["version"]),
            ).rowcount
            require(count == 1, "商品已被修改")
            event = ProductOfflineEvent(product_id, product["seller_id"], actor, reason, True)
            for listener in self.offline_listeners:
                listener(tx, event)
            self.audit.log(
                tx,
                actor,
                "DELETE_PRODUCT",
                "PRODUCT",
                product_id,
                product["state"],
                "DELETED",
                reason=reason,
                parties=(product["seller_id"],),
            )
            self.notify.send(
                tx, product["seller_id"], "PRODUCT_DELETED", reason, "PRODUCT", product_id
            )

    def attach_image(self, actor, product_id, url):
        actor.allow("SELLER")
        with self.db.transaction() as tx:
            product = self.get(tx, product_id)
            require(product["seller_id"] == actor.id, "只能修改自己的商品", 403)
            self.credit.assert_available(tx, actor.id)
            require(product["state"] in ("DRAFT", "REJECTED", "OFFLINE"), "当前状态不能编辑图片")
            count = tx.one(
                "SELECT COUNT(*) AS n FROM t_product_image WHERE product_id=?", (product_id,)
            )["n"]
            require(count < 6, "最多上传六张图片", 400)
            tx.insert("t_product_image", product_id=product_id, url=url, sort=count)
            self.audit.log(
                tx, actor, "ADD_IMAGE", "PRODUCT", product_id, product["state"], product["state"]
            )
