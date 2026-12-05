"""Record actual exit codes and tracebacks from baseline/fixed isolated drivers."""
import json
import os
import subprocess
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
results=[]
for case in ["D1-unicode-invite","D2-offset-overflow","D3-json-nesting"]:
    for source in ["baseline","fixed"]:
        command=[sys.executable,"test/fuzz/replay_case.py","--source",source,"--case",case]
        result=subprocess.run(command,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env={**os.environ,"PYTHONIOENCODING":"utf-8"},timeout=20)
        expected=1 if source=="baseline" else 0
        log=f"test/records/process_{source}_{case}.txt"
        (ROOT/log).write_text("COMMAND: "+subprocess.list2cmdline(command)+"\n"+result.stdout.decode("utf-8",errors="replace"),encoding="utf-8")
        assert result.returncode==expected,(case,source,result.returncode,result.stdout)
        results.append({"case":case,"source":source,"exit_code":result.returncode,"log":log})
        print(case,source,"exit",result.returncode,flush=True)
(ROOT/"test/records/crash_process_replay.json").write_text(json.dumps({"meaning":"Baseline isolated test drivers terminate with uncaught Python exceptions (exit 1); not a server-process crash or native segmentation fault.","results":results},indent=2),encoding="utf-8")
