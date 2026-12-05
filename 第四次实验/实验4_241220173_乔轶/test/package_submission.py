"""Build and validate the exact four-entry lab-four submission archive."""
import hashlib
import json
import shutil
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
DEST = Path(r'C:\Users\乔轶\Desktop\实验4_241220173_乔轶.zip')
raw = subprocess.run(['git','-c','core.quotepath=false','ls-files','-z','--',ROOT.relative_to(REPO).as_posix()],cwd=REPO,capture_output=True,check=True).stdout
sources=[]
for name in raw.decode('utf-8').split('\0'):
    if not name:continue
    file=REPO/name
    rel=file.relative_to(ROOT)
    if rel.as_posix()=='实验报告.pdf' or rel.parts[0] in {'project','analyze','test'}:
        assert not any(part in {'.venv','__pycache__','tmp','dist','data','.pytest_cache','.hypothesis','.ruff_cache'} for part in rel.parts)
        sources.append((file,ROOT.name+'/'+rel.as_posix()))
assert sources
archive_temp=ROOT/'tmp'/'submission_pending.zip'
archive_temp.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(archive_temp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
    for file,name in sorted(sources,key=lambda v:v[1]):archive.write(file,name)
expected={name:hashlib.sha256(file.read_bytes()).hexdigest() for file,name in sources}
with zipfile.ZipFile(archive_temp) as archive:
    assert archive.testzip() is None
    assert set(archive.namelist())==set(expected)
    entries={name.split('/')[1] for name in archive.namelist()}
    assert entries=={'实验报告.pdf','project','analyze','test'},entries
    for name,sha in expected.items():
        payload=archive.read(name)
        assert hashlib.sha256(payload).hexdigest()==sha
        if name.endswith('.py'):compile(payload,name,'exec')
    for tool in ['Bandit','ChatGPT','CrossHair']:
        for verdict in ['true_positive','false_positive']:
            json.loads(archive.read(ROOT.name+f'/analyze/{tool}/{verdict}.json'))
    status=json.loads(archive.read(ROOT.name+'/test/ci_status.json'))
    assert status['conclusion']=='success' and status['github_actions_screenshot_available']
    for screenshot in status['screenshot_files']:assert ROOT.name+'/'+screenshot in expected
    assert archive.read(ROOT.name+'/实验报告.pdf')==(ROOT/'实验报告.pdf').read_bytes()
if DEST.exists():
    old=hashlib.sha256(DEST.read_bytes()).hexdigest()
    new=hashlib.sha256(archive_temp.read_bytes()).hexdigest()
    previous=ROOT/'tmp/latest_submission_validation.json'
    owned=previous.exists() and json.loads(previous.read_text(encoding='utf-8')).get('sha256')==old
    if old!=new and not owned:
        backup=DEST.with_name(DEST.stem+'_备份_'+datetime.now().strftime('%Y%m%d_%H%M%S')+DEST.suffix)
        shutil.copy2(DEST,backup)
shutil.copy2(archive_temp,DEST)
result={'archive':str(DEST),'root':ROOT.name,'root_entries':sorted(entries),'files':len(sources),'bytes':DEST.stat().st_size,'sha256':hashlib.sha256(DEST.read_bytes()).hexdigest(),'crc_verified':True,'all_file_hashes_verified':True,'all_python_syntax_verified':True,'report_matches_final':True,'cloud_run_id':status['run_id']}
(ROOT/'tmp/latest_submission_validation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False,indent=2))
