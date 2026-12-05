"""Hypothesis discovers/minimizes exceptions on the preserved lab-three source.
Only local temporary SQLite data is used; no network or shell command target.
"""

import argparse
import io
import json
import sys
import tempfile
import traceback
from pathlib import Path
from hypothesis import find, settings, strategies as st

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument("--source", choices=["baseline", "fixed"], default="baseline")
args = parser.parse_args()
source = ROOT / ("analyze/baseline" if args.source == "baseline" else "project")
sys.path.insert(0, str(source))
from market.application import Application
from market.common import Actor, BusinessError
from market.http import MarketHandler

CORPUS = ROOT / "test/fuzz/corpus"
CORPUS.mkdir(parents=True, exist_ok=True)


class BodyHarness:
    def __init__(self, data):
        self.headers = {
            "Content-Length": str(len(data)),
            "Content-Type": "application/json",
        }
        self.rfile = io.BytesIO(data)


def decode(depth):
    raw = ('{"x":' * depth + "0" + "}" * depth).encode()
    return MarketHandler._body(BodyHarness(raw))


def outcome(function, value):
    try:
        function(value)
        return {"kind": "accepted"}
    except BusinessError as error:
        return {"kind": "rejected", "status": error.status, "message": str(error)}
    except Exception as error:
        return {
            "kind": "exception",
            "type": type(error).__name__,
            "message": str(error),
            "traceback": traceback.format_exc(),
        }


with tempfile.TemporaryDirectory() as temp:
    app = Application(str(Path(temp) / "fuzz.sqlite3"), admin_invite="ascii-secret")
    try:
        user = app.account.register(
            {
                "username": "fuzzbuyer",
                "password": "Test12345",
                "role": "BUYER",
                "contact": "test",
            }
        )
        actor = Actor(user["id"], "fuzzbuyer", "BUYER")

        def invite(value):
            return app.account.register(
                {
                    "username": "fuzzadmin",
                    "password": "Test12345",
                    "role": "ADMIN",
                    "contact": "test",
                    "admin_invite": value,
                }
            )

        def paging(value):
            page, size = value
            return app.search.search(actor, {"page": page, "size": size})

        targets = [
            (
                "D1-unicode-invite",
                st.text(
                    alphabet=st.characters(min_codepoint=0x20, max_codepoint=0x3FF),
                    min_size=0,
                    max_size=8,
                ),
                invite,
            ),
            (
                "D2-offset-overflow",
                st.tuples(st.integers(1, 2**63 - 1), st.integers(1, 100)),
                paging,
            ),
            ("D3-json-nesting", st.integers(1, 10000), decode),
        ]
        records = []
        for name, strategy, function in targets:
            if args.source == "baseline":
                attempts = [0]

                def unexpected(value):
                    attempts[0] += 1
                    return outcome(function, value)["kind"] == "exception"

                value = find(
                    strategy,
                    unexpected,
                    settings=settings(
                        max_examples=2000,
                        derandomize=True,
                        database=None,
                        deadline=None,
                    ),
                )
                result = outcome(function, value)
                record = {
                    "id": name,
                    "value": value,
                    "attempts_including_shrinking": attempts[0],
                    "baseline": result,
                }
                (CORPUS / (name + ".json")).write_text(
                    json.dumps(record, ensure_ascii=True, indent=2), encoding="utf-8"
                )
                if name == "D3-json-nesting":
                    (CORPUS / (name + ".body")).write_bytes(
                        ('{"x":' * value + "0" + "}" * value).encode()
                    )
            else:
                record = json.loads(
                    (CORPUS / (name + ".json")).read_text(encoding="utf-8")
                )
                value = record["value"]
                result = outcome(function, value)
                assert result["kind"] == "rejected" and result["status"] in (
                    400,
                    403,
                ), result
                record = {"id": name, "value": value, "fixed": result}
            records.append(record)
            print(
                name,
                repr(value),
                result["kind"],
                result.get("type", result.get("status")),
                flush=True,
            )
        (ROOT / f"test/records/fuzz_{args.source}.json").write_text(
            json.dumps(records, ensure_ascii=True, indent=2), encoding="utf-8"
        )
    finally:
        app.close()
