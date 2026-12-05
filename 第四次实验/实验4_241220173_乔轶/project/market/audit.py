"""Immutable operation records and narrowly scoped queries (M7)."""

from .common import integer, page_offset, require, text


class AuditAppService:
    def __init__(self, db, clock):
        self.db = db
        self.clock = clock

    def log(
        self, tx, actor, action, target_type, target_id, before, after, *, reason="", parties=()
    ):
        log_id = tx.insert(
            "t_operation_log",
            operator_id=actor.id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            before_state=before or "",
            after_state=after or "",
            reason=reason,
            created_at=self.clock.now(),
        )
        involved = set(parties)
        if actor.id:
            involved.add(actor.id)
        for user_id in involved:
            tx.insert("t_log_party", log_id=log_id, user_id=user_id)

    def query(self, actor, filters):
        conditions, params = [], []
        if actor.role != "ADMIN":
            conditions.append(
                "EXISTS (SELECT 1 FROM t_log_party lp WHERE lp.log_id=l.id AND lp.user_id=?)"
            )
            params.append(actor.id)
        for key in ("operator_id", "target_id"):
            if filters.get(key):
                conditions.append(f"l.{key}=?")
                params.append(integer(filters[key], key, minimum=0))
        for key in ("action", "target_type"):
            if filters.get(key):
                conditions.append(f"l.{key}=?")
                params.append(text(filters[key], key, 40))
        start, end = filters.get("start"), filters.get("end")
        if start:
            start = integer(start, "开始时间", minimum=0)
            conditions.append("l.created_at>=?")
            params.append(start)
        if end:
            end = integer(end, "结束时间", minimum=0)
            conditions.append("l.created_at<=?")
            params.append(end)
        require(not (start and end) or start <= end, "时间范围颠倒", 400)
        page = integer(filters.get("page", 1), "页码")
        size = integer(filters.get("size", 30), "每页数量", maximum=100)
        offset = page_offset(page, size)
        where = " AND ".join(conditions) or "1=1"
        with self.db.transaction(write=False) as tx:
            total = tx.one(f"SELECT COUNT(*) AS n FROM t_operation_log l WHERE {where}", params)[
                "n"
            ]
            rows = tx.all(
                "SELECT l.*, COALESCE(u.username, 'system') AS operator_name "
                "FROM t_operation_log l LEFT JOIN t_user u ON u.id=l.operator_id "
                f"WHERE {where} ORDER BY l.id DESC LIMIT ? OFFSET ?",
                [*params, size, offset],
            )
        return {"items": rows, "total": total, "page": page, "size": size}


class StatisticsService:
    def __init__(self, db):
        self.db = db

    def query(self, actor, filters):
        actor.allow("ADMIN", "BUYER", "SELLER")
        subject = integer(filters.get("user_id") or actor.id, "用户 ID")
        require(actor.role == "ADMIN" or subject == actor.id, "只能查看自己的交易统计", 403)
        start = integer(filters.get("start") or 0, "开始时间", minimum=0)
        end = integer(filters.get("end") or 2**53, "结束时间", minimum=0)
        require(start <= end, "时间范围颠倒", 400)
        with self.db.transaction(write=False) as tx:
            require(tx.one("SELECT id FROM t_user WHERE id=?", (subject,)), "用户不存在", 404)
            categories = tx.all(
                "SELECT category_tag, COUNT(*) AS count FROM t_product "
                "WHERE state='PUBLISHED' AND deleted=0 GROUP BY category_tag ORDER BY category_tag"
            )
            completed = tx.one(
                "SELECT COUNT(*) AS n FROM t_product WHERE seller_id=? AND state='COMPLETED'",
                (subject,),
            )["n"]
            trades = tx.one(
                "SELECT COUNT(*) AS n FROM t_order WHERE state='COMPLETED' "
                "AND (buyer_id=? OR seller_id=?) AND completed_at>=? AND completed_at<=?",
                (subject, subject, start, end),
            )["n"]
            states = tx.all(
                "SELECT state, COUNT(*) AS count FROM t_product WHERE seller_id=? "
                "AND deleted=0 GROUP BY state",
                (subject,),
            )
        return {
            "on_sale_by_category": categories,
            "seller_completed": completed,
            "trades_in_range": trades,
            "seller_states": states,
            "user_id": subject,
        }
