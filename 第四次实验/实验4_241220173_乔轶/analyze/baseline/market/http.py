"""Same-origin JSON API and responsive browser client, using the Python standard library."""

import json
import logging
import re
import secrets
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .common import BusinessError, integer, require

LOGGER = logging.getLogger(__name__)
MAX_BODY = 6 * 1024 * 1024


class MarketHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, address, app, upload_dir, *, secure_cookie=False):
        self.app = app
        self.upload_dir = Path(upload_dir)
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.secure_cookie = secure_cookie
        super().__init__(address, MarketHandler)


class MarketHandler(BaseHTTPRequestHandler):
    server_version = "CampusMarket/1.0"

    def log_message(self, format_string, *args):
        # Exclude user input, query strings and request bodies from logs.
        LOGGER.info("%s %s", self.command, urlsplit(self.path).path)

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler interface
        self._handle()

    def do_POST(self):  # noqa: N802
        self._handle()

    def do_PATCH(self):  # noqa: N802
        self._handle()

    def do_DELETE(self):  # noqa: N802
        self._handle()

    def _reply(self, status, body, *, content_type="application/json; charset=utf-8", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        )
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, data=None, message="成功", headers=None):
        body = json.dumps(
            {"code": status if status >= 400 else 0, "message": message, "data": data},
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
        self._reply(status, body, headers=headers)

    def _token(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            return ""
        return cookie["session"].value if "session" in cookie else ""

    def _cookie(self, token, *, expired=False):
        secure = "; Secure" if self.server.secure_cookie else ""
        age = 0 if expired else 43200
        return f"session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}{secure}"

    def _body(self, *, raw=False):
        length = integer(self.headers.get("Content-Length", "0"), "请求长度", 0, MAX_BODY)
        data = self.rfile.read(length)
        if raw:
            return data
        require(
            self.headers.get("Content-Type", "").split(";")[0] == "application/json",
            "请使用 JSON 请求",
            415,
        )
        try:
            result = json.loads(data)
        except (ValueError, UnicodeDecodeError):
            raise BusinessError("JSON 格式错误", 400) from None
        require(isinstance(result, dict), "请求内容必须是对象", 400)
        return result

    def _handle(self):
        try:
            self._dispatch()
        except BusinessError as error:
            self._json(error.status, message=str(error))
        except (BrokenPipeError, ConnectionResetError):
            LOGGER.debug("Client disconnected")
        except Exception:
            LOGGER.exception("Unhandled request error")
            try:
                self._json(500, message="服务暂时不可用，请稍后重试")
            except (BrokenPipeError, ConnectionError):
                LOGGER.debug("Client disconnected before error response")

    def _dispatch(self):
        path = urlsplit(self.path).path.rstrip("/") or "/"
        query = {key: values[-1] for key, values in parse_qs(urlsplit(self.path).query).items()}
        method = self.command
        app = self.server.app
        if method == "GET" and path in ("/", "/app.js", "/style.css"):
            filename = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css"}[path]
            mime = {"/": "text/html", "/app.js": "text/javascript", "/style.css": "text/css"}[path]
            self._reply(
                200,
                files("market").joinpath("web", filename).read_bytes(),
                content_type=mime + "; charset=utf-8",
            )
            return
        if path == "/api/v1/health" and method == "GET":
            self._json(200, {"status": "ok", "version": "1.0.0"})
            return
        # Browser-origin checks apply even to login/registration to avoid login CSRF.
        if method != "GET":
            origin = self.headers.get("Origin")
            if origin:
                require(urlsplit(origin).netloc == self.headers.get("Host"), "不允许跨站请求", 403)
            require(self.headers.get("Sec-Fetch-Site") != "cross-site", "不允许跨站请求", 403)
        if path == "/api/v1/register" and method == "POST":
            self._json(201, app.account.register(self._body()))
            return
        if path == "/api/v1/login" and method == "POST":
            token, csrf, user = app.account.login(self._body())
            self._json(
                200, {"user": user, "csrf": csrf}, headers={"Set-Cookie": self._cookie(token)}
            )
            return
        actor = app.account.authenticate(
            self._token(), self.headers.get("X-CSRF-Token", "") if method != "GET" else None
        )
        if path.startswith("/uploads/") and method == "GET":
            self._image(actor, path)
            return
        if path == "/api/v1/me" and method == "GET":
            with app.db.transaction(write=False) as tx:
                session = tx.one(
                    "SELECT csrf FROM t_session WHERE token_hash=?", (self._session_hash(),)
                )
            self._json(200, {"user": app.account.me(actor), "csrf": session["csrf"]})
            return
        if path == "/api/v1/logout" and method == "POST":
            app.account.logout(self._token())
            self._json(200, headers={"Set-Cookie": self._cookie("", expired=True)})
            return
        result = None
        if path == "/api/v1/products":
            if method == "GET":
                result = app.search.search(actor, query)
            elif method == "POST":
                result = app.catalog.create(actor, self._body())
            else:
                raise BusinessError("方法不允许", 405)
        elif match := re.fullmatch(r"/api/v1/products/(\d+)(?:/(\w+))?", path):
            item_id, action = int(match[1]), match[2]
            if not action and method == "GET":
                result = app.search.detail(actor, item_id)
            elif not action and method == "PATCH":
                result = app.catalog.edit(actor, item_id, self._body())
            elif not action and method == "DELETE":
                result = app.catalog.delete(actor, item_id, self._body())
            elif action == "reserve" and method == "POST":
                result = app.trade.reserve(actor, item_id)
            elif action == "submit" and method == "POST":
                result = app.catalog.submit(actor, item_id)
            elif action == "review" and method == "POST":
                result = app.catalog.review(actor, item_id, self._body())
            elif action == "offline" and method == "POST":
                result = app.catalog.offline(actor, item_id, self._body())
            elif action == "images" and method == "POST":
                result = self._upload(actor, item_id)
            elif action == "contact" and method == "GET":
                result = app.trade.contact(actor, item_id, integer(query.get("peer_id"), "对方 ID"))
            else:
                raise BusinessError("接口不存在", 404)
        elif path == "/api/v1/reservations" and method == "GET":
            result = app.trade.list_reservations(actor)
        elif match := re.fullmatch(r"/api/v1/reservations/(\d+)(?:/(\w+))?", path):
            item_id, action = int(match[1]), match[2]
            if action == "confirm" and method == "POST":
                result = app.trade.confirm(actor, item_id)
            elif action == "cancel" and method == "POST":
                result = app.trade.cancel_reservation(actor, item_id)
            elif action is None and method == "DELETE":
                result = app.trade.delete_reservation(actor, item_id, self._body().get("reason"))
            else:
                raise BusinessError("接口不存在", 404)
        elif path == "/api/v1/orders" and method == "GET":
            result = app.trade.list_orders(actor)
        elif match := re.fullmatch(r"/api/v1/orders/(\d+)/(place|cancel|complete)", path):
            require(method == "POST", "方法不允许", 405)
            operation = {
                "place": app.trade.place,
                "cancel": app.trade.cancel_order,
                "complete": app.trade.complete,
            }[match[2]]
            result = operation(actor, int(match[1]))
        elif path == "/api/v1/notifications" and method == "GET":
            result = app.notify.list(actor, unread=query.get("unread") == "1")
        elif match := re.fullmatch(r"/api/v1/notifications/(\d+)/read", path):
            require(method == "POST", "方法不允许", 405)
            result = app.notify.mark_read(actor, int(match[1]))
        elif path == "/api/v1/reports" and method == "GET":
            result = app.credit.reports(actor)
        elif path == "/api/v1/reports" and method == "POST":
            result = app.credit.report(actor, self._body())
        elif match := re.fullmatch(r"/api/v1/reports/(\d+)/handle", path):
            require(method == "POST", "方法不允许", 405)
            result = app.credit.handle_report(actor, int(match[1]), self._body())
        elif path == "/api/v1/unban-requests" and method == "GET":
            result = app.credit.unban_requests(actor)
        elif path == "/api/v1/unban-requests" and method == "POST":
            result = app.credit.request_unban(actor, self._body())
        elif match := re.fullmatch(r"/api/v1/unban-requests/(\d+)/handle", path):
            require(method == "POST", "方法不允许", 405)
            result = app.credit.handle_unban(actor, int(match[1]), self._body())
        elif path == "/api/v1/violations" and method == "GET":
            result = app.credit.violations(
                actor, integer(query["user_id"], "用户 ID") if query.get("user_id") else None
            )
        elif path == "/api/v1/users" and method == "GET":
            result = app.account.users(actor)
        elif path == "/api/v1/logs" and method == "GET":
            result = app.audit.query(actor, query)
        elif path == "/api/v1/statistics" and method == "GET":
            result = app.statistics.query(actor, query)
        else:
            raise BusinessError("接口不存在", 404)
        self._json(200, result)

    def _session_hash(self):
        from .account import token_hash

        return token_hash(self._token())

    def _upload(self, actor, product_id):
        mime = self.headers.get("Content-Type", "")
        data = self._body(raw=True)
        extensions = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
        require(mime in extensions, "仅支持 PNG、JPEG、WebP 图片", 415)
        valid = (
            (mime == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n"))
            or (mime == "image/jpeg" and data.startswith(b"\xff\xd8\xff"))
            or (mime == "image/webp" and data.startswith(b"RIFF") and data[8:12] == b"WEBP")
        )
        require(valid, "图片内容与类型不符", 400)
        name = secrets.token_hex(20) + extensions[mime]
        target = self.server.upload_dir / name
        try:
            target.write_bytes(data)
            self.server.app.catalog.attach_image(actor, product_id, "/uploads/" + name)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return {"url": "/uploads/" + name}

    def _image(self, actor, path):
        require(
            re.fullmatch(r"/uploads/[a-f0-9]{40}\.(png|jpg|webp)", path) is not None,
            "图片不存在",
            404,
        )
        with self.server.app.db.transaction(write=False) as tx:
            image = tx.one("SELECT product_id FROM t_product_image WHERE url=?", (path,))
        require(image is not None, "图片不存在", 404)
        self.server.app.search.detail(actor, image["product_id"])
        target = self.server.upload_dir / path.rsplit("/", 1)[-1]
        require(target.is_file(), "图片不存在", 404)
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}[target.suffix]
        self._reply(HTTPStatus.OK, target.read_bytes(), content_type=mime)
