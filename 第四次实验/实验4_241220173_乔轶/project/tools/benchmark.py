"""REQ-020/022 reproducible HTTP measurements in an explicit, isolated database."""

import argparse
import json
import os
import platform
import statistics
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlparse

from market.account import password_hash
from market.application import Application
from market.common import Actor
from market.http import MarketHTTPServer


def request(port, path, *, cookie="", csrf="", method="GET", body=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        headers = {"Content-Type": "application/json", "Cookie": cookie, "X-CSRF-Token": csrf}
        connection.request(
            method, "/api/v1" + path, json.dumps(body or {}) if method != "GET" else None, headers
        )
        response = connection.getresponse()
        result = json.loads(response.read())
        return response.status, result, response.getheader("Set-Cookie", "")
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", default=os.environ.get("MARKET_BENCH_DATABASE", ""))
    parser.add_argument("--output", default="benchmark.json")
    args = parser.parse_args()
    if args.database and not urlparse(args.database).path.endswith("_bench"):
        parser.error("基准测试数据库名必须以 _bench 结尾")
    with tempfile.TemporaryDirectory() as temporary:
        app = Application(args.database or str(Path(temporary) / "bench.sqlite3"))
        with app.db.transaction(write=False) as tx:
            if tx.one("SELECT COUNT(*) AS n FROM t_product")["n"]:
                raise SystemExit("基准测试需要空库；请创建新的专用 _bench 数据库")
        prefix = "bench" + uuid.uuid4().hex[:10]
        encoded = password_hash("Bench12345")
        sellers, buyers, products = [], [], []
        with app.db.transaction() as tx:
            # Fixture creation reuses a hash; the measured API uses normal real authentication.
            for role, count, group in (("SELLER", 100, sellers), ("BUYER", 200, buyers)):
                for index in range(count):
                    name = f"{prefix}{role}{index}"
                    user_id = tx.insert(
                        "t_user",
                        username=name,
                        password_hash=encoded,
                        role=role,
                        contact="bench@example.test",
                        created_at=app.clock.now(),
                    )
                    tx.insert("t_login_attempt", user_id=user_id)
                    group.append(Actor(user_id, name, role))
            for seller in sellers:
                for index in range(100):
                    products.append(
                        tx.insert(
                            "t_product",
                            seller_id=seller.id,
                            title=f"{prefix}机械键盘{index}",
                            description="benchmark fixture",
                            category_tag="数码",
                            price=(index + 1) * 100,
                            state="PUBLISHED",
                            created_at=app.clock.now(),
                            updated_at=app.clock.now(),
                        )
                    )
            version = (
                tx.one("SELECT VERSION() AS version")["version"]
                if app.db.mysql
                else tx.one("SELECT sqlite_version() AS version")["version"]
            )
        server = MarketHTTPServer(("127.0.0.1", 0), app, Path(temporary) / "uploads")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_port
        credentials = {}

        def login(actor):
            if actor.id not in credentials:
                status, data, cookie = request(
                    port,
                    "/login",
                    method="POST",
                    body={"username": actor.username, "password": "Bench12345"},
                )
                if status != 200:
                    raise RuntimeError("Benchmark login failed")
                credentials[actor.id] = (cookie.split(";", 1)[0], data["data"]["csrf"])
            return credentials[actor.id]

        try:
            for buyer in buyers[:20]:
                login(buyer)
            barrier = threading.Barrier(20)
            query = (
                f"/products?keyword={prefix}&category=%E6%95%B0%E7%A0%81"
                "&min_price=0&max_price=1000&size=12"
            )

            def query_worker(index):
                cookie, _ = credentials[buyers[index].id]
                barrier.wait(timeout=20)
                rows = []
                for round_number in range(5):
                    start = time.perf_counter()
                    try:
                        status, body, _ = request(port, query, cookie=cookie)
                        success = status == 200 and body["data"]["total"] == 10000
                        error = "" if success else str(status)
                    except Exception as exception:
                        success, error = False, type(exception).__name__
                    seconds = time.perf_counter() - start
                    rows.append(
                        {
                            "worker": index,
                            "round": round_number,
                            "seconds": seconds,
                            "success": success,
                            "within_one_second": success and seconds <= 1,
                            "error": error,
                        }
                    )
                return rows

            with ThreadPoolExecutor(max_workers=20) as pool:
                measurements = [row for group in pool.map(query_worker, range(20)) for row in group]
            operations = []

            def invoke(actor, path):
                cookie, csrf = login(actor)
                start = time.perf_counter()
                try:
                    status, result, _ = request(port, path, method="POST", cookie=cookie, csrf=csrf)
                    operations.append(
                        {"path": path, "status": status, "seconds": time.perf_counter() - start}
                    )
                    return result.get("data") if status == 200 else None
                except Exception as error:
                    operations.append({"path": path, "status": 0, "error": type(error).__name__})
                    return None

            for index in range(200):
                buyer, seller = buyers[index], sellers[index // 100]
                product_id = products[index]
                first = invoke(buyer, f"/products/{product_id}/reserve")
                if first:
                    invoke(buyer, f"/reservations/{first['id']}/cancel")
                second = invoke(buyer, f"/products/{product_id}/reserve")
                if second:
                    order = invoke(seller, f"/reservations/{second['id']}/confirm")
                    if order:
                        invoke(buyer, f"/orders/{order['id']}/cancel")
                if (index + 1) % 50 == 0:
                    print(f"Reliability progress: {len(operations)}/1000 requests", flush=True)
            latencies = sorted(row["seconds"] for row in measurements)
            summary = {
                "environment": {
                    "platform": platform.platform(),
                    "python": platform.python_version(),
                    "logical_cpus": os.cpu_count(),
                    "database": "MySQL" if app.db.mysql else "SQLite",
                    "database_version": version,
                    "deployment": "one application instance; one local DB; no cache middleware",
                },
                "fixture": {
                    "sellers": 100,
                    "published_products": 10000,
                    "products_per_seller": 100,
                    "query": query,
                },
                "performance": {
                    "concurrency": 20,
                    "requests": len(measurements),
                    "within_one_second": sum(row["within_one_second"] for row in measurements),
                    "failed": sum(not row["success"] for row in measurements),
                    "p95_seconds": latencies[94],
                    "median_seconds": statistics.median(latencies),
                    "samples": measurements,
                },
                "reliability": {
                    "operations": len(operations),
                    "successful": sum(row["status"] == 200 for row in operations),
                    "unhandled_or_crash": sum(row["status"] in (0, 500) for row in operations),
                    "business_rejections": sum(
                        row["status"] not in (0, 200, 500) for row in operations
                    ),
                    "samples": operations,
                },
                "acceptance_note": (
                    "实际主机环境记录如上；4核/8GB约定环境需单独复测。"
                    "未执行真人新用户3分钟易用性验收。"
                ),
            }
            Path(args.output).resolve().parent.mkdir(parents=True, exist_ok=True)
            Path(args.output).write_text(
                json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(
                json.dumps(
                    {
                        "performance": {
                            k: v for k, v in summary["performance"].items() if k != "samples"
                        },
                        "reliability": {
                            k: v for k, v in summary["reliability"].items() if k != "samples"
                        },
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            if (
                summary["performance"]["within_one_second"] < 95
                or len(operations) != 1000
                or summary["reliability"]["successful"] != 1000
            ):
                raise SystemExit("Benchmark criteria were not met; inspect recorded samples")
        finally:
            server.shutdown()
            server.server_close()
            app.close()


if __name__ == "__main__":
    main()
