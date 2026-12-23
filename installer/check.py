"""Verify the actual installer in an isolated installation, profile and port."""
import json
from pathlib import Path
import shutil
import socket
import subprocess
import time
import uuid
import sys

from build import CACHE, PACKAGE, ROOT

folder = CACHE / 'checks' / uuid.uuid4().hex
folder.parent.mkdir(parents=True, exist_ok=True)
subprocess.run([PACKAGE, '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES',
                '/JXPROBE=1', '/DIR='+str(folder), '/LOG='+str(folder)+'.log'],check=True,timeout=120)
assert not list(folder.glob('unins*.exe'))
app = folder / 'resources/app'
backend = folder / 'resources/engine'
(folder / 'probe-data').mkdir()
with socket.socket() as s:
    s.bind(('127.0.0.1',0))
    port=s.getsockname()[1]
for file in (backend/'app.py',app/'policy.cjs',app/'preload.cjs'):
    file.write_text(file.read_text('utf8').replace('18730',str(port)),encoding='utf8')
file=backend/'service.py'
file.write_text(file.read_text('utf8').replace('    import app\n',
                '    import app\n    app.autoindex.Worker.resume = lambda self: None\n'
                '    assert Path(sys.executable).name.lower() == "pythonw.exe"\n'
                '    assert not ctypes.windll.kernel32.GetConsoleWindow()\n')
                .replace('JianxuStudioService','JianxuStudioProbe'+str(port)),encoding='utf8')
if '--retry-test' in sys.argv:
    # Isolated service only. Simulate a confirmed exit during the first startup.
    marker = backend / 'startup-probe'
    assert not marker.exists()
    file.write_text(file.read_text('utf8').replace(
        "    serve(int(sys.argv[1]))",
        "    marker = Path(__file__).with_name('startup-probe')\n"
        "    if not marker.exists():\n"
        "        marker.write_text('first')\n"
        "        raise SystemExit(47)\n"
        "    serve(int(sys.argv[1]))"),encoding='utf8')
shutil.copy2(ROOT/'installer/probe.cjs',app)
package=json.loads((app/'package.json').read_text('utf8'))
if '--upgrade' in sys.argv:
    package['version']='0.9.0'
    package['probeUpgrade']=True
    (backend/'release.txt').write_text(package['version'],encoding='utf8')
package['main']='probe.cjs'
(app/'package.json').write_text(json.dumps(package),encoding='utf8')
proc=subprocess.run([folder/'剪序.exe'],cwd=folder,timeout=60,creationflags=subprocess.CREATE_NO_WINDOW)
print(folder)
log=(folder/'probe.log').read_text('utf8')
print(log)
assert 'PASS' in log and proc.returncode == 0
if '--retry-test' in sys.argv:
    diagnostic = next((folder/'probe-data').rglob('startup.log')).read_text('utf8')
    assert marker.exists() and 'stopped exit-47' in diagnostic and 'launch 2' in diagnostic
    assert 'ready ' in diagnostic and 'launch 3' not in diagnostic
    print('RETRY PASS',diagnostic)
for _ in range(100):
    with socket.socket() as s:
        if s.connect_ex(('127.0.0.1',port)) != 0:
            print('service closed')
            break
    time.sleep(.1)
else:
    raise RuntimeError('service still running')

if '--upgrade' in sys.argv:
    assert 'handoff' in log
    upgrade_log=Path(str(folder)+'-upgrade.log')
    for _ in range(80):
        if upgrade_log.exists() and 'Installation process succeeded.' in upgrade_log.read_text('utf8',errors='replace'):
            break
        time.sleep(.5)
    else:
        raise RuntimeError('update not installed')
    result=json.loads((app/'package.json').read_text('utf8'))
    latest=json.loads(json.loads((CACHE/'latest.json').read_text('utf8'))['payload'])
    assert result['version']==latest['version'] and result['main']=='main.cjs'
    print('UPDATE PASS',result['version'])
