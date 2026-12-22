"""Offline package checks. Run in a new interpreter with -I, without the development source on sys.path."""
import argparse
import ast
from contextlib import closing
import importlib
import importlib.util
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CURRENT = ROOT.parents[1]/'当前版本/resources/engine'


def report(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def verify_modules(folder):
    import engine
    names = {p.stem for p in folder.glob('*.py')}
    required = {p.stem for p in ROOT.glob('*.py')
                if not p.name.startswith('test_') and p.name not in ('fetch_model.py', 'fetch_speech.py')}
    failures = {}
    imports = set()
    for name in ['app', *sorted(names - {'app', 'voiceover'})]:
        try:
            mod = importlib.import_module(name)
            if Path(mod.__file__).resolve().parent != folder:
                raise ImportError('module imported from outside the package')
        except Exception as exc:
            failures[name] = f'{type(exc).__name__}: {exc}'
    for name in names:
        tree = ast.parse((folder/(name+'.py')).read_text('utf-8-sig'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(a.name.split('.')[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split('.')[0])
    # TTS and inference use separate native libraries, as in the desktop application.
    voice = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', '-c',
                            'import sys;sys.path.insert(0,sys.argv[1]);import voiceover,sherpa_onnx',
                            str(folder)], capture_output=True, timeout=40,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if voice.returncode:
        failures['voiceover'] = voice.stderr.decode('utf8',errors='replace').splitlines()[-1:] or ['worker failed']
    # engine uses the bundled executable ahead of the optional imageio_ffmpeg fallback.
    missing = {m for m in imports - {'sherpa_onnx'} if importlib.util.find_spec(m) is None}
    if engine.FF and Path(engine.FF).is_file():
        missing.discard('imageio_ffmpeg')
    missing.update(required - names)
    report(modules=len(names), imported=len(names - failures.keys()), missing=sorted(missing), failed=failures)
    if missing or failures:
        return False
    import fetch_siglip
    if fetch_siglip.TARGET.resolve() != (engine.ROOT/'models/siglip2').resolve():
        raise RuntimeError('incorrect model directory')
    files = [fetch_siglip.verified(key).name for key in fetch_siglip.FILES]
    report(multiframe='OK', scene_lexicon='OK', fetch_siglip='OK', verified_files=files)
    return True


def client():
    from fastapi.testclient import TestClient
    import app
    return TestClient(app.app,base_url=app.URL,headers={'X-Local-Edit':'1'})


def check_movies():
    import app
    # Independent inventory of the physical directory. Do not count arbitrary test MP4s.
    physical = app.OUT.resolve(strict=True)
    pattern = re.compile(r'成片-\d{8}-\d{6}-([a-f0-9]{32})\.mp4')
    disk = {m[1]:p.name for p in physical.glob('*.mp4') if p.is_file() and not p.is_symlink()
            and (m := pattern.fullmatch(p.name))}
    with closing(client()) as api:
        response = api.get('/guanghe/list')
        response.raise_for_status()
        rows = response.json()
        ids = {row['key'] for row in rows}
        report(route='GET /guanghe/list', http=response.status_code, total=len(rows), disk=len(disk),
               junction=app.OUT.is_junction(), on_list=len(disk.keys() & ids),
               other=len(ids - disk.keys()), missing=sorted(disk.keys() - ids))
        errors = {}
        for key, name in sorted(disk.items()):
            detail = api.get('/guanghe/'+key)
            if detail.status_code != 200 or detail.json().get('file') != name:
                errors[key] = detail.status_code
            if key == 'c8adf80e27204e50b4e6b7bee46d3c91':
                report(route='GET /guanghe/'+key,http=detail.status_code,file=detail.json().get('file'))
        report(route='GET /guanghe/{id}', correct=len(disk)-len(errors), errors=errors)
        return bool(disk) and not errors and disk.keys() <= ids and len(ids)==len(rows)


def check_render(tmp):
    import app
    import library
    import guanghe_stage
    # One known library clip suffices for a handoff test. Never ingest or bind new items.
    slots = ['daead157df602dcbe56aa556b0bb89fcc72566550c255732e4c0edfa7c3b4c12']
    brief = dict(prompt='蔓越莓干，15秒，3:4', names=[library.entry(k)['name'] for k in slots],
                 ratio='3:4',placement='feed',voice=False,strict_sources=True,local_cut=True,
                 fill_from_library=False,preview_only=True)
    app.OUT = tmp/'movies'
    app.OUT.mkdir()
    guanghe_stage.FINAL = tmp/'no-archives'
    data = dict(brief=json.dumps(brief),slots=json.dumps(slots),itemId='1061784269033')
    with closing(client()) as first:
        receipt = first.post('/assist/jobs',data=data)
        report(route='POST /assist/jobs',http=receipt.status_code,body=receipt.json())
        if receipt.status_code != 202:
            return False
        key = receipt.json()['job_id']
    with closing(client()) as second:
        if not re.fullmatch('[a-f0-9]{32}',key):
            return False
        phase = ''
        for _ in range(900):
            status = second.get('/jobs/'+key)
            status.raise_for_status()
            body = status.json()
            current = 'planning' if body.get('planning') else body['state']
            if current != phase:
                report(route='GET /jobs/'+key,http=status.status_code,phase=current,
                       state=body['state'],message=body.get('message'),file=body.get('file'))
                phase = current
            if body['state'] in ('ready','failed'):
                break
            time.sleep(1)
        if phase != 'ready':
            return False
        detail = second.get('/guanghe/'+key)
        entries = second.get('/guanghe/list').json()
        files = list(app.OUT.glob('*.mp4'))
        report(reconnected=True,detail=detail.status_code,files=len(files),jobs=len(app.jobs))
        return (len(files)==len(app.jobs)==1 and detail.status_code==200 and
                detail.json()['file']==files[0].name==body['file'] and
                [x['key'] for x in entries]==[key] and files[0].stat().st_size>0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--engine', type=Path, default=CURRENT)
    parser.add_argument('--modules-only', action='store_true')
    parser.add_argument('--render', action='store_true')
    args = parser.parse_args()
    folder = args.engine.resolve(strict=True)
    if not sys.flags.isolated:
        parser.error('use py -3.12 -I -B -X utf8 installer/verify_runtime.py')
    report(version=(folder/'release.txt').read_text('utf8'),engine=str(folder))
    sys.path.insert(0,str(folder))
    ok = verify_modules(folder)
    if args.modules_only:
        return ok
    import app
    import guanghe_stage
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        db = tmp/'review.sqlite'
        if guanghe_stage.DB.is_file():
            uri = guanghe_stage.DB.resolve().as_uri()+'?mode=ro'
            with closing(sqlite3.connect(uri,uri=True)) as original, closing(sqlite3.connect(db)) as copy:
                original.backup(copy)
        guanghe_stage.DB = db
        ok = check_movies() and ok
        if args.render and ok:
            try:
                ok = check_render(tmp)
            finally:
                app.pool.shutdown(wait=True)
    return ok


if __name__ == '__main__':
    sys.exit(0 if main() else 1)
