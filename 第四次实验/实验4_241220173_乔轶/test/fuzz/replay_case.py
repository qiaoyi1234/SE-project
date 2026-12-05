"""Replay one saved failure as an isolated process; unexpected errors are uncaught."""
import argparse
import io
import json
import sys
import tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
parser=argparse.ArgumentParser()
parser.add_argument("--source",choices=["baseline","fixed"],required=True)
parser.add_argument("--case",required=True)
args=parser.parse_args()
sys.path.insert(0,str(ROOT/("analyze/baseline" if args.source=="baseline" else "project")))
from market.application import Application
from market.common import Actor, BusinessError
from market.http import MarketHandler
case=json.loads((ROOT/"test/fuzz/corpus"/(args.case+".json")).read_text(encoding="utf-8"))
value=case["value"]
class BodyHarness:
    def __init__(self,data):
        self.headers={"Content-Length":str(len(data)),"Content-Type":"application/json"}
        self.rfile=io.BytesIO(data)
with tempfile.TemporaryDirectory() as temp:
    app=Application(str(Path(temp)/"case.sqlite3"),admin_invite="ascii-secret")
    try:
        user=app.account.register({"username":"casebuyer","password":"Test12345","role":"BUYER","contact":"x"})
        def invoke():
            if args.case.startswith("D1"):
                return app.account.register({"username":"caseadmin","password":"Test12345","role":"ADMIN","contact":"x","admin_invite":value})
            if args.case.startswith("D2"):
                return app.search.search(Actor(user["id"],"casebuyer","BUYER"),{"page":value[0],"size":value[1]})
            return MarketHandler._body(BodyHarness(('{"x":'*value+'0'+'}'*value).encode()))
        try:
            invoke()
        except BusinessError as error:
            print("Controlled business rejection:",error.status,str(error))
        # Other exception types intentionally propagate to Python's top-level handler.
    finally:
        app.close()
