"""Trace one existing integrated business flow and enforce the TA's module rule."""
import json
import sys
import threading
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'project'))
from tests.test_http import HTTPTests

counts = Counter()
methods = set()
active = False
business = {'account', 'catalog', 'trade', 'credit', 'notify', 'audit'}
wanted = business | {'http', 'states', 'database'}

def trace(frame, event, arg):
    if active and event == 'call':
        path = frame.f_code.co_filename.replace('\\', '/')
        if '/market/' in path:
            module = path.rsplit('/', 1)[-1].removesuffix('.py')
            if module in wanted:
                counts[module] += 1
                methods.add(module + '.' + frame.f_code.co_name)

case = HTTPTests('test_complete_flow_over_http_and_duplicate_submission')
try:
    case.setUp()
    threading.setprofile_all_threads(trace)
    active = True
    case.test_complete_flow_over_http_and_duplicate_submission()
finally:
    active = False
    threading.setprofile_all_threads(None)
    case.doCleanups()
assert business.issubset(counts), sorted(business - counts.keys())
assert len(business) >= 5
record = {
    'test': 'tests.test_http.HTTPTests.test_complete_flow_over_http_and_duplicate_submission',
    'result': 'PASS',
    'method': 'Real HTTP + services + temporary SQLite, runtime calls traced during one flow',
    'flow': ['login', 'reserve', 'seller_confirm', 'place_order', 'complete', 'revoke_contact'],
    'business_modules': sorted(business),
    'business_module_count': len(business),
    'all_tracked_modules': dict(sorted(counts.items())),
    'observed_methods': sorted(methods),
    'minimum_required': 5,
}
output = ROOT / 'test/records/integration_modules.json'
output.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(record, ensure_ascii=False, indent=2))
