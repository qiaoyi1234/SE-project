"""Read-only product search, paging and role-aware details (M3)."""

from .common import integer, money, page_offset, require, text
from .states import PRODUCT_LABELS


def product_view(row):
    result = dict(row)
    result["price"] = f"{row['price'] / 100:.2f}"
    result["state_label"] = PRODUCT_LABELS[row["state"]]
    return result


class ProductSearchService:
    def __init__(self, db):
        self.db = db

    def search(self, actor, filters):
        conditions, params = ["p.deleted=0"], []
        scope = filters.get("scope", "public")
        require(scope in ("public", "mine", "review", "all"), "查询范围无效", 400)
        if scope == "mine":
            actor.allow("SELLER")
            conditions.append("p.seller_id=?")
            params.append(actor.id)
        elif scope in ("review", "all"):
            actor.allow("ADMIN")
            if scope == "review":
                conditions.append("p.state='PENDING'")
        else:
            conditions.append("p.state IN ('PUBLISHED', 'RESERVED', 'TRADING', 'COMPLETED')")
            if not filters.get("state"):
                conditions.append("p.state='PUBLISHED'")
        state = filters.get("state")
        if state:
            require(state in PRODUCT_LABELS, "商品状态无效", 400)
            conditions.append("p.state=?")
            params.append(state)
        for key, column, limit in (("keyword", "title", 100), ("category", "category_tag", 50)):
            if filters.get(key):
                value = text(filters[key], key, limit)
                value = value.replace("!", "!!").replace("%", "!%").replace("_", "!_")
                conditions.append(f"p.{column} LIKE ? ESCAPE '!'")
                params.append(f"%{value}%")
        lower, upper = filters.get("min_price"), filters.get("max_price")
        if lower not in (None, ""):
            lower = money(lower)
            conditions.append("p.price>=?")
            params.append(lower)
        if upper not in (None, ""):
            upper = money(upper)
            conditions.append("p.price<=?")
            params.append(upper)
        require(lower in (None, "") or upper in (None, "") or lower <= upper, "价格区间颠倒", 400)
        page = integer(filters.get("page", 1), "页码")
        size = integer(filters.get("size", 12), "每页数量", maximum=100)
        offset = page_offset(page, size)
        where = " AND ".join(conditions)
        with self.db.transaction(write=False) as tx:
            total = tx.one(f"SELECT COUNT(*) AS n FROM t_product p WHERE {where}", params)["n"]
            rows = tx.all(
                "SELECT p.*, u.username AS seller_name FROM t_product p "
                f"JOIN t_user u ON p.seller_id=u.id WHERE {where} "
                "ORDER BY p.created_at DESC, p.id DESC LIMIT ? OFFSET ?",
                [*params, size, offset],
            )
            images_by_product = {row["id"]: [] for row in rows}
            if rows:
                marks = ",".join("?" for _ in rows)
                images = tx.all(
                    f"SELECT product_id, url FROM t_product_image WHERE product_id IN ({marks}) "
                    "ORDER BY sort, id",
                    images_by_product,
                )
                for image in images:
                    images_by_product[image["product_id"]].append({"url": image["url"]})
            for row in rows:
                row["images"] = images_by_product[row["id"]]
        return {
            "items": [product_view(row) for row in rows],
            "total": total,
            "page": page,
            "size": size,
        }

    def detail(self, actor, product_id):
        with self.db.transaction(write=False) as tx:
            row = tx.one(
                "SELECT p.*, u.username AS seller_name FROM t_product p "
                "JOIN t_user u ON u.id=p.seller_id WHERE p.id=? AND p.deleted=0",
                (product_id,),
            )
            require(row is not None, "商品不存在", 404)
            require(
                actor.role == "ADMIN"
                or row["seller_id"] == actor.id
                or row["state"] in ("PUBLISHED", "RESERVED", "TRADING", "COMPLETED"),
                "无权查看未发布商品",
                403,
            )
            row["images"] = tx.all(
                "SELECT url FROM t_product_image WHERE product_id=? ORDER BY sort, id",
                (product_id,),
            )
            return product_view(row)
