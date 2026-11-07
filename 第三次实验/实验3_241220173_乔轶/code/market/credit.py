"""Central violation accounting, reports and six-calendar-month bans (M5)."""

from .common import require, six_months, text


class CreditAppService:
    def __init__(self, db, clock, audit, notify):
        self.db = db
        self.clock = clock
        self.audit = audit
        self.notify = notify

    def assert_available(self, tx, user_id):
        user = tx.one("SELECT banned_until FROM t_user WHERE id=?", (user_id,))
        require(user is not None, "用户不存在", 404)
        require(user["banned_until"] <= self.clock.now(), "账号封禁期间不能执行此操作", 403)

    def record(self, tx, actor, user_id, kind, target_type, target_id, reason):
        # Lock the user's credit aggregate on MySQL; SQLite serializes writes at BEGIN.
        suffix = " FOR UPDATE" if tx.mysql else ""
        user = tx.one("SELECT * FROM t_user WHERE id=?" + suffix, (user_id,))
        require(user is not None, "用户不存在", 404)
        previous = tx.one(
            "SELECT id FROM t_violation WHERE user_id=? AND kind=? "
            "AND target_type=? AND target_id=?",
            (user_id, kind, target_type, target_id),
        )
        if previous:
            return
        violation_id = tx.insert(
            "t_violation",
            user_id=user_id,
            kind=kind,
            target_type=target_type,
            target_id=target_id,
            reason=reason,
            occurred_at=self.clock.now(),
        )
        self.audit.log(
            tx,
            actor,
            "VIOLATION",
            "VIOLATION",
            violation_id,
            "",
            kind,
            reason=reason,
            parties=(user_id,),
        )
        self.notify.send(tx, user_id, "VIOLATION", reason, target_type, target_id)
        count = tx.one(
            "SELECT COUNT(*) AS n FROM t_violation WHERE user_id=? AND occurred_at>=? "
            "AND occurred_at<=?",
            (user_id, six_months(self.clock.now(), -1), self.clock.now()),
        )["n"]
        if count >= 5 and user["banned_until"] <= self.clock.now():
            end = six_months(self.clock.now())
            tx.execute("UPDATE t_user SET banned_until=? WHERE id=?", (end, user_id))
            ban_id = tx.insert(
                "t_ban", user_id=user_id, start_at=self.clock.now(), end_at=end, status="ACTIVE"
            )
            self.audit.log(
                tx,
                actor,
                "BAN",
                "BAN",
                ban_id,
                "NORMAL",
                "BANNED",
                reason="六个月内累计五次违约",
                parties=(user_id,),
            )
            self.notify.send(tx, user_id, "BAN", "累计违约，账号已封禁六个月", "BAN", ban_id)

    def report(self, actor, command):
        actor.allow("BUYER", "SELLER")
        target_type = command.get("target_type")
        require(target_type in ("USER", "PRODUCT"), "举报对象类型无效", 400)
        from .common import integer

        target_id = integer(command.get("target_id"), "举报对象 ID")
        reason = text(command.get("reason"), "举报理由", 500)
        with self.db.transaction() as tx:
            if target_type == "USER":
                row = tx.one("SELECT id, role FROM t_user WHERE id=?", (target_id,))
                require(row is not None and row["role"] != "ADMIN", "举报对象不存在", 404)
                user_id = target_id
            else:
                row = tx.one(
                    "SELECT seller_id FROM t_product WHERE id=? AND deleted=0", (target_id,)
                )
                require(row is not None, "商品不存在", 404)
                user_id = row["seller_id"]
            require(user_id != actor.id, "不能举报自己或自己的商品", 403)
            report_id = tx.insert(
                "t_report",
                reporter_id=actor.id,
                target_type=target_type,
                target_id=target_id,
                reported_user_id=user_id,
                reason=reason,
                status="PENDING",
                created_at=self.clock.now(),
            )
            self.audit.log(
                tx,
                actor,
                "REPORT",
                "REPORT",
                report_id,
                "",
                "PENDING",
                reason=reason,
                parties=(user_id,),
            )
            self.notify.admins(tx, "REPORT", "有新的举报待核实", "REPORT", report_id)
        return {"id": report_id}

    def handle_report(self, actor, report_id, command):
        actor.allow("ADMIN")
        valid = command.get("valid")
        require(type(valid) is bool, "请明确举报是否成立", 400)
        reason = text(command.get("reason"), "核实理由", 500)
        with self.db.transaction() as tx:
            row = tx.one("SELECT * FROM t_report WHERE id=?", (report_id,))
            require(row is not None, "举报不存在", 404)
            state = "VALID" if valid else "INVALID"
            changed = tx.execute(
                "UPDATE t_report SET status=?, result_reason=?, handled_at=? "
                "WHERE id=? AND status='PENDING'",
                (state, reason, self.clock.now(), report_id),
            ).rowcount
            require(changed == 1, "举报已处理，请勿重复处理")
            if valid:
                self.record(
                    tx,
                    actor,
                    row["reported_user_id"],
                    "VERIFIED_REPORT",
                    "REPORT",
                    report_id,
                    reason,
                )
            parties = (row["reporter_id"], row["reported_user_id"])
            self.audit.log(
                tx,
                actor,
                "HANDLE_REPORT",
                "REPORT",
                report_id,
                "PENDING",
                state,
                reason=reason,
                parties=parties,
            )
            for user_id in parties:
                self.notify.send(tx, user_id, "REPORT_RESULT", reason, "REPORT", report_id)

    def reports(self, actor):
        with self.db.transaction(write=False) as tx:
            where, params = ("1=1", ()) if actor.role == "ADMIN" else ("reporter_id=?", (actor.id,))
            return tx.all(
                f"SELECT * FROM t_report WHERE {where} ORDER BY id DESC LIMIT 200", params
            )

    def violations(self, actor, user_id=None):
        user_id = user_id or actor.id
        require(actor.role == "ADMIN" or actor.id == user_id, "无权查询他人违约", 403)
        with self.db.transaction(write=False) as tx:
            return tx.all("SELECT * FROM t_violation WHERE user_id=? ORDER BY id DESC", (user_id,))

    def request_unban(self, actor, command):
        reason = text(command.get("reason"), "解封申请理由", 500)
        with self.db.transaction() as tx:
            user = tx.one("SELECT banned_until FROM t_user WHERE id=?", (actor.id,))
            require(user["banned_until"] > self.clock.now(), "当前账号未被封禁")
            pending = tx.one(
                "SELECT id FROM t_unban_request WHERE user_id=? AND status='PENDING'", (actor.id,)
            )
            require(pending is None, "已有待处理的解封申请")
            request_id = tx.insert(
                "t_unban_request",
                user_id=actor.id,
                reason=reason,
                status="PENDING",
                created_at=self.clock.now(),
            )
            self.audit.log(
                tx, actor, "REQUEST_UNBAN", "UNBAN", request_id, "", "PENDING", reason=reason
            )
            self.notify.admins(tx, "UNBAN_REQUEST", reason, "UNBAN", request_id)
        return {"id": request_id}

    def unban_requests(self, actor):
        with self.db.transaction(write=False) as tx:
            where, params = ("1=1", ()) if actor.role == "ADMIN" else ("user_id=?", (actor.id,))
            return tx.all(f"SELECT * FROM t_unban_request WHERE {where} ORDER BY id DESC", params)

    def handle_unban(self, actor, request_id, command):
        actor.allow("ADMIN")
        approved = command.get("approved")
        require(type(approved) is bool, "请明确是否同意解封", 400)
        reason = text(command.get("reason"), "审批理由", 500)
        with self.db.transaction() as tx:
            row = tx.one("SELECT * FROM t_unban_request WHERE id=?", (request_id,))
            require(row is not None, "申请不存在", 404)
            state = "APPROVED" if approved else "REJECTED"
            count = tx.execute(
                "UPDATE t_unban_request SET status=?, result_reason=? "
                "WHERE id=? AND status='PENDING'",
                (state, reason, request_id),
            ).rowcount
            require(count == 1, "申请已处理")
            if approved:
                tx.execute("UPDATE t_user SET banned_until=0 WHERE id=?", (row["user_id"],))
                tx.execute(
                    "UPDATE t_ban SET status='LIFTED' WHERE user_id=? AND status='ACTIVE'",
                    (row["user_id"],),
                )
            self.audit.log(
                tx,
                actor,
                "UNBAN" if approved else "REJECT_UNBAN",
                "UNBAN",
                request_id,
                "PENDING",
                state,
                reason=reason,
                parties=(row["user_id"],),
            )
            self.notify.send(tx, row["user_id"], "UNBAN_RESULT", reason, "UNBAN", request_id)

    def expire_bans(self, tx, actor):
        rows = tx.all(
            "SELECT * FROM t_ban WHERE status='ACTIVE' AND end_at<=?", (self.clock.now(),)
        )
        for row in rows:
            count = tx.execute(
                "UPDATE t_ban SET status='EXPIRED' WHERE id=? AND status='ACTIVE'", (row["id"],)
            ).rowcount
            if count:
                tx.execute(
                    "UPDATE t_user SET banned_until=0 WHERE id=? AND banned_until<=?",
                    (row["user_id"], self.clock.now()),
                )
                self.audit.log(
                    tx,
                    actor,
                    "UNBAN_EXPIRED",
                    "BAN",
                    row["id"],
                    "ACTIVE",
                    "EXPIRED",
                    parties=(row["user_id"],),
                )
                self.notify.send(
                    tx, row["user_id"], "UNBAN", "封禁期已满，账号已自动解封", "BAN", row["id"]
                )
