"""Exercise the real HTTP boundary rather than bypassing the permission layer."""

import json
import threading
import time
from http.client import HTTPConnection
from pathlib import Path

from market.http import MarketHTTPServer

from .support import MarketCase


class HTTPTests(MarketCase):
    def setUp(self):
        super().setUp()
        self.server = MarketHTTPServer(("127.0.0.1", 0), self.app, Path(self.temp.name) / "uploads")
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_port

    def request(self, path, method="GET", body=None, *, cookie="", csrf="", headers=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        request_headers = {
            "Content-Type": "application/json",
            "Cookie": cookie,
            "X-CSRF-Token": csrf,
        }
        request_headers.update(headers or {})
        encoded = json.dumps(body or {}).encode() if method != "GET" else None
        connection.request(method, path, encoded, request_headers)
        response = connection.getresponse()
        raw = response.read()
        result = (
            json.loads(raw)
            if response.getheader("Content-Type", "").startswith("application/json")
            else raw
        )
        response_headers = dict(response.getheaders())
        connection.close()
        return response.status, result, response_headers

    def login(self, actor):
        status, body, headers = self.request(
            "/api/v1/login", "POST", {"username": actor.username, "password": "Test12345"}
        )
        self.assertEqual(status, 200)
        return headers["Set-Cookie"].split(";", 1)[0], body["data"]["csrf"]

    def test_static_health_and_malformed_json(self):
        self.assertEqual(self.request("/")[0], 200)
        self.assertEqual(self.request("/api/v1/health")[0], 200)
        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request(
            "POST", "/api/v1/login", b"{invalid", {"Content-Type": "application/json"}
        )
        response = connection.getresponse()
        self.assertEqual(response.status, 400)
        response.read()
        connection.close()

    def test_missing_session_csrf_and_cross_origin_rejected(self):
        self.assertEqual(self.request("/api/v1/products")[0], 401)
        cookie, csrf = self.login(self.buyer)
        status, body, headers = self.request("/api/v1/me", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertNotIn("password", json.dumps(body))
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(self.request("/api/v1/logout", "POST", cookie=cookie)[0], 403)
        self.assertEqual(
            self.request(
                "/api/v1/logout",
                "POST",
                cookie=cookie,
                csrf=csrf,
                headers={"Origin": "https://evil.example"},
            )[0],
            403,
        )
        self.assertEqual(self.request("/api/v1/logout", "POST", cookie=cookie, csrf=csrf)[0], 200)
        self.assertEqual(self.request("/api/v1/me", cookie=cookie)[0], 401)

    def test_direct_role_escalation_and_peer_data_denied(self):
        cookie, csrf = self.login(self.buyer)
        self.assertEqual(self.request("/api/v1/users", cookie=cookie)[0], 403)
        self.assertEqual(
            self.request(
                "/api/v1/products",
                "POST",
                {"title": "非法商品", "category_tag": "x", "price": "1"},
                cookie=cookie,
                csrf=csrf,
            )[0],
            403,
        )
        self.assertEqual(
            self.request("/api/v1/statistics?user_id=" + str(self.seller.id), cookie=cookie)[0], 403
        )
        self.assertEqual(
            self.request("/api/v1/logs/1", "PATCH", {}, cookie=cookie, csrf=csrf)[0], 404
        )

    def test_complete_flow_over_http_and_duplicate_submission(self):
        product_id = self.product()
        buyer_cookie, buyer_csrf = self.login(self.buyer)
        seller_cookie, seller_csrf = self.login(self.seller)
        status, body, _ = self.request(
            f"/api/v1/products/{product_id}/reserve", "POST", cookie=buyer_cookie, csrf=buyer_csrf
        )
        self.assertEqual(status, 200)
        reservation = body["data"]["id"]
        self.assertEqual(
            self.request(
                f"/api/v1/products/{product_id}/reserve",
                "POST",
                cookie=buyer_cookie,
                csrf=buyer_csrf,
            )[0],
            409,
        )
        status, body, _ = self.request(
            f"/api/v1/reservations/{reservation}/confirm",
            "POST",
            cookie=seller_cookie,
            csrf=seller_csrf,
        )
        self.assertEqual(status, 200)
        order_id = body["data"]["id"]
        self.assertEqual(
            self.request(
                f"/api/v1/orders/{order_id}/place", "POST", cookie=buyer_cookie, csrf=buyer_csrf
            )[0],
            200,
        )
        self.assertEqual(
            self.request(
                f"/api/v1/orders/{order_id}/complete",
                "POST",
                cookie=seller_cookie,
                csrf=seller_csrf,
            )[0],
            200,
        )
        self.assertEqual(
            self.request(
                f"/api/v1/products/{product_id}/contact?peer_id={self.seller.id}",
                cookie=buyer_cookie,
            )[0],
            403,
        )

    def test_timer_automatically_expires_without_manual_scan(self):
        product_id = self.product()
        reservation = self.app.trade.reserve(self.buyer, product_id)["id"]
        self.app.jobs.start(interval=0.05)
        self.addCleanup(self.app.jobs.stop)
        self.clock.advance(86400)
        until = time.monotonic() + 5
        while time.monotonic() < until:
            if self.row("t_reservation", reservation)["state"] == "EXPIRED":
                break
            time.sleep(0.02)
        self.assertEqual(self.row("t_reservation", reservation)["state"], "EXPIRED")
