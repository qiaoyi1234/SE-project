"""Final local checks and isolated pyz smoke run; never modifies git state."""
import difflib
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
import yaml
ROOT=Path(__file__).resolve().parents[1]
repo=ROOT.parents[1]
records=ROOT/'test/records'
results={}
ci_status=json.loads((ROOT/'test/ci_status.json').read_text(encoding='utf-8'))
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
# The root workflow and submission copy must agree byte-for-byte.
workflow=repo/'.github/workflows/ci.yml'
assert workflow.read_bytes()==(ROOT/'project/.github/workflows/ci.yml').read_bytes()
config=yaml.load(workflow.read_text(encoding='utf-8'),Loader=yaml.BaseLoader)
assert set(config['on'])=={'push','pull_request','workflow_dispatch'}
assert config['on']['push']['branches']==['main']
assert config['jobs']['test']['env']['PYTHONPATH']=='project'
working=repo/config['jobs']['test']['defaults']['run']['working-directory']
assert working.resolve()==ROOT.resolve()
for path in ['project/requirements-lock.txt','project/tests','test/unit','test/integration','test/fuzz','analyze/CrossHair/fixed_contracts.py']:
 assert (working/path).exists(),path
results['workflow']={'syntax_checked':True,'root_copy_equal':True,'working_directory_exists':True,'remote_run_performed':bool(ci_status.get('remote_run_performed'))}
# Verify the preserved source before reporting fix comparisons.
manifest=json.loads((ROOT/'analyze/baseline_manifest.json').read_text(encoding='utf-8'))
for name,expected in manifest['files'].items():assert digest(ROOT/'analyze/baseline'/name)==expected,name
results['baseline_snapshot']={'files_verified':len(manifest['files']),'baseline_commit':manifest['git_baseline']}
changes=[]
for target in sorted((ROOT/'project/market').rglob('*')):
 if not target.is_file() or target.suffix not in ['.py','.js','.css','.html']:continue
 rel=target.relative_to(ROOT/'project')
 old=ROOT/'analyze/baseline'/rel
 before=old.read_text(encoding='utf-8').splitlines(keepends=True) if old.exists() else []
 after=target.read_text(encoding='utf-8').splitlines(keepends=True)
 changes.extend(difflib.unified_diff(before,after,fromfile='baseline/'+rel.as_posix(),tofile='project/'+rel.as_posix()))
(ROOT/'analyze/repair.patch').write_text(''.join(changes),encoding='utf-8')
# JavaScript syntax check of the exact final assets.
node=subprocess.run(['node','--check',str(ROOT/'project/market/web/app.js')],capture_output=True,text=True)
assert node.returncode==0,node.stderr
results['javascript_syntax']={'exit_code':node.returncode}
(records/'javascript_syntax.txt').write_text('COMMAND: node --check project/market/web/app.js\nExit code: 0\n'+node.stdout+node.stderr,encoding='utf-8')
# Independent artifact must contain only runtime package and entry point.
artifact=ROOT/'project/dist/campus-market.pyz'
with zipfile.ZipFile(artifact) as archive:
 assert archive.testzip() is None
 assert all(name.startswith('market/') or name=='__main__.py' for name in archive.namelist())
 assert not any('lab_mutants' in name for name in archive.namelist())
results['artifact']={'sha256':digest(artifact),'bytes':artifact.stat().st_size,'contains_mutants':False}
with tempfile.TemporaryDirectory(prefix='lab4-smoke-') as temporary:
 with socket.socket() as probe:
  probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
 command=[sys.executable,str(artifact),'--port',str(port),'--seed-demo','--data-dir',temporary]
 process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env={**os.environ,'PYTHONIOENCODING':'utf-8'})
 opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
 url=f'http://127.0.0.1:{port}'
 try:
  for _ in range(100):
   try:
    with opener.open(url+'/api/v1/health',timeout=1) as response:
     health=json.load(response);assert response.status==200
    break
   except OSError:time.sleep(.1)
  else:raise RuntimeError('artifact did not start')
  with opener.open(url+'/app.js') as response:
   assert '实验四' in response.read().decode()
  req=urllib.request.Request(url+'/api/v1/login',data=json.dumps({'username':'buyer','password':'Demo12345'}).encode(),headers={'Content-Type':'application/json'})
  with opener.open(req) as response:
   assert response.status==200;cookie=response.headers['Set-Cookie'].split(';',1)[0];json.load(response)
  with opener.open(urllib.request.Request(url+'/api/v1/products',headers={'Cookie':cookie})) as response:
   data=json.load(response);assert response.status==200 and data['data']['total']==5
  results['artifact_smoke']={'health_status':200,'javascript_status':200,'login_status':200,'products_status':200,'products_total':5,'lab4_label_verified':True}
 finally:
  process.terminate()
  output=process.communicate(timeout=10)[0].decode('utf-8',errors='replace')
  (records/'artifact_smoke.txt').write_text('COMMAND: python campus-market.pyz --port <isolated-port> --seed-demo --data-dir <temporary>\n'+output,encoding='utf-8')
# Required material completeness and nonempty evidence.
for name in ['Bandit','ChatGPT','CrossHair']:
 for verdict in ['true_positive','false_positive']:
  p=ROOT/f'analyze/{name}/{verdict}.json';value=json.loads(p.read_text(encoding='utf-8'));assert isinstance(value,dict)
 assert sum(len(json.loads((ROOT/f'analyze/{name}/{v}.json').read_text(encoding='utf-8'))) for v in ['true_positive','false_positive'])<=5
results['submission_materials']={'three_tool_tp_fp_pairs_valid':True,'report_pdf_exists':(ROOT/'实验报告.pdf').is_file(),'cloud_screenshot_pending':not bool(ci_status.get('github_actions_screenshot_available'))}
(records/'final_local_verification.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(results,ensure_ascii=False,indent=2))
