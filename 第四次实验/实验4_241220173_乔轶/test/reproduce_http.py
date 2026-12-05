"""Reproduce the same malformed requests on baseline/fixed real HTTP servers."""

import argparse
import json
import sys
import tempfile
import threading
from http.client import HTTPConnection
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--source", choices=["baseline", "fixed"], required=True)
args = parser.parse_args()
sys.path.insert(
    0, str(ROOT / ("analyze/baseline" if args.source == "baseline" else "project"))
)
from market.application import Application
from market.http import MarketHTTPServer

with tempfile.TemporaryDirectory() as temp:
    app = Application(str(Path(temp) / "test.sqlite3"), admin_invite="ascii-secret")
    app.account.register(
        {
            "username": "testbuyer",
            "password": "Test12345",
            "role": "BUYER",
            "contact": "test",
        }
    )
    server = MarketHTTPServer(("127.0.0.1", 0), app, Path(temp) / "uploads")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(path, method="GET", payload=None, cookie="", csrf=""):
        headers = {
            "Content-Type": "application/json",
            "Cookie": cookie,
            "X-CSRF-Token": csrf,
        }
        body = (
            payload
            if isinstance(payload, bytes)
            else json.dumps(payload).encode()
            if payload is not None
            else None
        )
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        status = response.status
        result = json.loads(response.read())
        head = dict(response.getheaders())
        connection.close()
        return status, result, head

    try:
        _, data, headers = request(
            "/api/v1/login", "POST", {"username": "testbuyer", "password": "Test12345"}
        )
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        csrf = data["data"]["csrf"]
        cases = [
            (
                "D1_unicode_invite",
                "/api/v1/register",
                "POST",
                {
                    "username": "testadmin",
                    "password": "Test12345",
                    "role": "ADMIN",
                    "contact": "x",
                    "admin_invite": "中文",
                },
                "",
                403,
            ),
            ("D1_non_ascii_csrf", "/api/v1/logout", "POST", {}, "é", 403),
            (
                "D2_big_id",
                "/api/v1/products/9223372036854775808",
                "GET",
                None,
                csrf,
                400,
            ),
            (
                "D2_product_offset",
                "/api/v1/products?page=9223372036854775807&size=100",
                "GET",
                None,
                csrf,
                400,
            ),
            (
                "D2_audit_offset",
                "/api/v1/logs?page=9223372036854775807&size=100",
                "GET",
                None,
                csrf,
                400,
            ),
            (
                "D3_json_depth",
                "/api/v1/login",
                "POST",
                b'{"x":' * 5000 + b"0" + b"}" * 5000,
                csrf,
                400,
            ),
        ]
        results = []
        for name, path, method, body, token, fixed_status in cases:
            status, result, _ = request(path, method, body, cookie, token)
            expected = 500 if args.source == "baseline" else fixed_status
            assert status == expected, (name, status, expected, result)
            results.append(
                {"id": name, "expected": expected, "actual": status, "response": result}
            )
            print(name, status, flush=True)
        assert request("/api/v1/health")[0] == 200
        (ROOT / f"test/records/http_{args.source}.json").write_text(
            json.dumps(
                {"source": args.source, "process_survived": True, "cases": results},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        app.close()
