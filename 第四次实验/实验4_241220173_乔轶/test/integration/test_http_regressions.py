"""Bottom-up integration: actual HTTP + services + SQLite + audit/notifications."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "project"))
from tests import test_http as inherited_http
from tests.support import MarketCase


class HTTPTests(MarketCase):
    def setUp(self):
        import threading
        from market.http import MarketHTTPServer
        super().setUp()
        self.server = MarketHTTPServer(("127.0.0.1", 0), self.app, Path(self.temp.name) / "uploads")
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_port

    request = inherited_http.HTTPTests.request
    login = inherited_http.HTTPTests.login


class BoundaryRegressionTests(HTTPTests):
    __test__ = True

    def test_unicode_admin_invite_is_safe_rejection(self):
        self.app.account.admin_invite = "ascii-secret"
        status, _, _ = self.request(
            "/api/v1/register",
            "POST",
            {
                "username": "extraadmin" + self.suffix,
                "password": "Test12345",
                "contact": "x",
                "role": "ADMIN",
                "admin_invite": "中文",
            },
        )
        self.assertEqual(status, 403)

    def test_non_ascii_csrf_is_safe_rejection(self):
        cookie, _ = self.login(self.buyer)
        self.assertEqual(
            self.request("/api/v1/logout", "POST", cookie=cookie, csrf="é")[0], 403
        )

    def test_big_ids_rejected_before_database_binding(self):
        cookie, csrf = self.login(self.buyer)
        for path, method in [
            ("/api/v1/products/9223372036854775808", "GET"),
            ("/api/v1/orders/9223372036854775808/place", "POST"),
            ("/api/v1/notifications/9223372036854775808/read", "POST"),
            ("/api/v1/reservations/9223372036854775808/cancel", "POST"),
        ]:
            with self.subTest(path=path):
                self.assertEqual(
                    self.request(path, method, cookie=cookie, csrf=csrf)[0], 400
                )

    def test_derived_offset_rejected_for_products_and_logs(self):
        cookie, _ = self.login(self.buyer)
        for path in ["products", "logs"]:
            self.assertEqual(
                self.request(
                    f"/api/v1/{path}?page=9223372036854775807&size=100", cookie=cookie
                )[0],
                400,
            )

    def test_unicode_configured_admin_invite_can_match(self):
        self.app.account.admin_invite = "中文邀请码"
        status, _, _ = self.request(
            "/api/v1/register",
            "POST",
            {
                "username": "extraadmin" + self.suffix,
                "password": "Test12345",
                "contact": "x",
                "role": "ADMIN",
                "admin_invite": "中文邀请码",
            },
        )
        self.assertEqual(status, 201)

    def test_deep_json_returns_400_over_real_http(self):
        from http.client import HTTPConnection

        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request(
            "POST",
            "/api/v1/login",
            b'{"x":' * 5000 + b"0" + b"}" * 5000,
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        self.assertEqual(response.status, 400)
        response.read()
        connection.close()
        self.assertEqual(self.request("/api/v1/health")[0], 200)
