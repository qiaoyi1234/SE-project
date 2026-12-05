"""Run locally with python -m market, or from the built .pyz archive."""

import argparse
import logging
import os
from pathlib import Path

from .application import Application
from .http import MarketHTTPServer


def main():
    parser = argparse.ArgumentParser(description="校园二手交易系统")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--database", default=os.environ.get("MARKET_DATABASE", ""))
    parser.add_argument("--seed-demo", action="store_true", help="首次创建演示账号与商品")
    parser.add_argument(
        "--deadline-seconds", type=int, default=86400, help="测试可缩短，默认24小时"
    )
    parser.add_argument("--scan-seconds", type=int, default=30)
    parser.add_argument("--secure-cookie", action="store_true", help="HTTPS反向代理后启用")
    args = parser.parse_args()
    if min(args.deadline_seconds, args.scan_seconds) <= 0:
        parser.error("时限和扫描间隔必须大于0")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    data_dir = Path(args.data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    database = args.database or str(data_dir / "market.sqlite3")
    app = Application(
        database,
        deadline=args.deadline_seconds,
        admin_invite=os.environ.get("MARKET_ADMIN_INVITE", ""),
    )
    if args.seed_demo:
        app.seed_demo()
    server = MarketHTTPServer(
        (args.host, args.port), app, data_dir / "uploads", secure_cookie=args.secure_cookie
    )
    app.jobs.scan()
    app.jobs.start(args.scan_seconds)
    print(f"校园二手交易系统：http://{args.host}:{server.server_port}", flush=True)
    if args.seed_demo:
        print("演示账号 admin / seller / buyer，演示密码均为 Demo12345", flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        server.server_close()


if __name__ == "__main__":
    main()
