"""Reproduce analysis and tests locally; never commits or pushes to GitHub."""

import argparse
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--stage", choices=["analysis", "tests", "all"], default="all")
args = parser.parse_args()
RECORDS = ROOT / "test/records"
RECORDS.mkdir(parents=True, exist_ok=True)
env = os.environ.copy()
env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONPATH=str(ROOT / "project"))
results = []


def run(name, arguments, expected=(0,), timeout=240):
    started = time.monotonic()
    command = [sys.executable, *arguments]
    process = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
    )
    output = process.stdout.decode("utf-8", errors="replace")
    (RECORDS / (name + ".txt")).write_text(
        "COMMAND: " + subprocess.list2cmdline(command) + "\n" + output, encoding="utf-8"
    )
    record = {
        "name": name,
        "command": command,
        "exit_code": process.returncode,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "expected_exit_codes": list(expected),
        "ok": process.returncode in expected,
    }
    results.append(record)
    print(name, process.returncode, record["elapsed_seconds"], flush=True)
    if not record["ok"]:
        print(output[-5000:], flush=True)
    return record


if args.stage in ("analysis", "all"):
    run(
        "bandit_baseline",
        [
            "-m",
            "bandit",
            "-r",
            "analyze/baseline/market",
            "-c",
            "analyze/Bandit/bandit.yaml",
            "-f",
            "json",
            "-o",
            "analyze/Bandit/baseline_raw.json",
        ],
        (0, 1),
    )
    run(
        "bandit_mutants",
        [
            "-m",
            "bandit",
            "-r",
            "project/lab_mutants/security.py",
            "-f",
            "json",
            "-o",
            "analyze/Bandit/mutants_raw.json",
        ],
        (1,),
    )
    run(
        "bandit_fixed",
        [
            "-m",
            "bandit",
            "-r",
            "project/market",
            "-c",
            "analyze/Bandit/bandit.yaml",
            "-f",
            "json",
            "-o",
            "analyze/Bandit/fixed_raw.json",
        ],
        (0, 1),
    )
    run(
        "bandit_repaired_mutants",
        [
            "-m",
            "bandit",
            "project/lab_mutants/fixed.py",
            "-f",
            "json",
            "-o",
            "analyze/Bandit/repaired_mutants_raw.json",
        ],
        (0,),
    )
    run(
        "crosshair_baseline",
        [
            "-m",
            "crosshair",
            "check",
            "analyze/CrossHair/baseline_contracts.py",
            "--analysis_kind=PEP316",
            "--report_all",
            "--per_condition_timeout=10",
        ],
        (1,),
    )
    run(
        "crosshair_mutants",
        [
            "-m",
            "crosshair",
            "check",
            "project/lab_mutants/rules.py",
            "--analysis_kind=PEP316",
            "--report_all",
            "--per_condition_timeout=10",
        ],
        (1,),
    )
    run(
        "crosshair_fixed",
        [
            "-m",
            "crosshair",
            "check",
            "analyze/CrossHair/fixed_contracts.py",
            "project/lab_mutants/fixed.py",
            "--analysis_kind=PEP316",
            "--report_all",
            "--per_condition_timeout=15",
        ],
        (0,),
    )
    for name in ["crosshair_baseline", "crosshair_mutants", "crosshair_fixed"]:
        (ROOT / "analyze/CrossHair" / (name + ".txt")).write_text(
            (RECORDS / (name + ".txt")).read_text(encoding="utf-8"), encoding="utf-8"
        )
    run("http_baseline", ["test/reproduce_http.py", "--source", "baseline"], (0,))
    run("http_fixed", ["test/reproduce_http.py", "--source", "fixed"], (0,))
    run("fuzz_discovery", ["test/fuzz/discover.py", "--source", "baseline"], (0,))
    run("fuzz_replay_fixed", ["test/fuzz/discover.py", "--source", "fixed"], (0,))
    run("fuzz_process_replay", ["test/fuzz/reproduce_crashes.py"], (0,))
if args.stage in ("tests", "all"):
    run(
        "all_tests",
        [
            "-m",
            "pytest",
            "project/tests",
            "test/unit",
            "test/integration",
            "test/fuzz",
            "-c",
            "test/pytest.ini",
            "-v",
            "--hypothesis-show-statistics",
            "--junitxml=test/records/junit.xml",
            "--cov=market.request_validation",
            "--cov-branch",
            "--cov-report=term-missing",
            "--cov-report=json:test/records/coverage.json",
            "--cov-report=html:test/records/coverage_html",
            "--cov-fail-under=80",
        ],
        (0,),
        360,
    )
    run("compilation", ["-m", "compileall", "-q", "project/market"], (0,))
    run("ruff", ["-m", "ruff", "check", "project/market"], (0,))
    run("package_build", ["project/tools/build.py"], (0,))
versions = {
    package: importlib.metadata.version(package)
    for package in [
        "pytest",
        "pytest-cov",
        "hypothesis",
        "bandit",
        "crosshair-tool",
        "z3-solver",
        "ruff",
    ]
}
(RECORDS / f"execution_{args.stage}.json").write_text(
    json.dumps(
        {
            "python": sys.version,
            "platform": platform.platform(),
            "tools": versions,
            "results": results,
        },
        ensure_ascii=False,
        indent=2,
    ),
    encoding="utf-8",
)
if not all(r["ok"] for r in results):
    sys.exit(1)
