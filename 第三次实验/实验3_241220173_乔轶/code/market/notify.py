"""Durable in-transaction notifications (M6); the UI polls after commit."""

from .common import require


class NotificationAppService:
    def __init__(self, db, clock):
        self.db = db
        self.clock = clock

    def send(self, tx, user_id, kind, content, target_type, target_id):
        tx.insert(
            "t_notification",
            user_id=user_id,
            kind=kind,
            content=content,
            target_type=target_type,
            target_id=target_id,
            created_at=self.clock.now(),
        )

    def admins(self, tx, kind, content, target_type, target_id):
        for admin in tx.all("SELECT id FROM t_user WHERE role='ADMIN'"):
            self.send(tx, admin["id"], kind, content, target_type, target_id)

    def list(self, actor, *, unread=False):
        with self.db.transaction(write=False) as tx:
            condition = " AND is_read=0" if unread else ""
            rows = tx.all(
                "SELECT * FROM t_notification WHERE user_id=?"
                f"{condition} ORDER BY id DESC LIMIT 200",
                (actor.id,),
            )
            count = tx.one(
                "SELECT COUNT(*) AS n FROM t_notification WHERE user_id=? AND is_read=0",
                (actor.id,),
            )["n"]
        return {"items": rows, "unread": count}

    def mark_read(self, actor, notification_id):
        with self.db.transaction() as tx:
            row = tx.one("SELECT user_id FROM t_notification WHERE id=?", (notification_id,))
            require(row is not None, "消息不存在", 404)
            require(row["user_id"] == actor.id, "无权读取他人消息", 403)
            tx.execute("UPDATE t_notification SET is_read=1 WHERE id=?", (notification_id,))
