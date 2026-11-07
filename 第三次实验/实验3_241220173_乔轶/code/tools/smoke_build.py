"""Check an independently started .pyz over HTTP without exposing session secrets."""

import argparse
import json
import time
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8081")
    parser.add_argument("--output", default="smoke-build.json")
    args = parser.parse_args()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    checks = {}
    deadline = time.monotonic() + 10
    while True:
        try:
            with opener.open(args.base + "/api/v1/health", timeout=2) as response:
                checks["health"] = json.load(response)
            break
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)
    for key, path in (("html_status", "/"), ("javascript_status", "/app.js")):
        with opener.open(args.base + path) as response:
            checks[key] = response.status
    request = urllib.request.Request(
        args.base + "/api/v1/login",
        data=json.dumps({"username": "buyer", "password": "Demo12345"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with opener.open(request) as response:
        checks["login_status"] = response.status
        json.load(response)
        cookie = response.headers["Set-Cookie"].split(";", 1)[0]
    request = urllib.request.Request(args.base + "/api/v1/products", headers={"Cookie": cookie})
    with opener.open(request) as response:
        checks["products_status"] = response.status
        checks["products_total"] = json.load(response)["data"]["total"]
    output = json.dumps(checks, ensure_ascii=False, indent=2)
    Path(args.output).write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
