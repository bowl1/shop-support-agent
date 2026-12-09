"""Build a Linux API-only ZIP. Run on GitHub Ubuntu or in the supplied Docker builder."""
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
output=ROOT/'artifacts'/'backend'
if output.exists():shutil.rmtree(output)
output.mkdir(parents=True)
subprocess.run([sys.executable,'-m','pip','install','--disable-pip-version-check','--constraint',str(ROOT/'constraints.txt'),'--target',str(output/'.python_packages/lib/site-packages'),'.'],cwd=ROOT,check=True)
for name in ('app','data','alembic'):
    shutil.copytree(ROOT/name,output/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
for name in ('alembic.ini',):shutil.copy2(ROOT/name,output/name)
shutil.copy2(ROOT/'scripts/startup.sh',output/'startup.sh')
with zipfile.ZipFile(ROOT/'artifacts/backend.zip','w',zipfile.ZIP_DEFLATED) as archive:
    for path in output.rglob('*'):
        if path.is_file():archive.write(path,path.relative_to(output))
print('API-only package: artifacts/backend.zip')
