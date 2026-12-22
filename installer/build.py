"""Build one local Windows installer and publish its signed update descriptor."""
import base64
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from ctypes import wintypes

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
LOCAL = Path(os.environ['LOCALAPPDATA'])
SIGNING = LOCAL / 'JianxuRelease' / 'signer.dpapi'
DIST = ROOT / 'desktop/node_modules/electron/dist'
CACHE = ROOT / '.runtime' / 'desktop-release'
PACKAGE = ROOT.parent / '剪序安装包.exe'
INSTALL = ROOT.parents[1] / '当前版本'
MANIFEST = CACHE / 'latest.json'
ISCC = LOCAL / 'Programs/Inno Setup 6/ISCC.exe'


class Blob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('ptr', ctypes.c_void_p)]


def protect(data, encode):
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(buffer))
    out = Blob()
    api = ctypes.WinDLL('crypt32', use_last_error=True)
    fn = api.CryptProtectData if encode else api.CryptUnprotectData
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out.ptr, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.ptr))


def signing_key():
    if not SIGNING.exists():
        if MANIFEST.exists():
            raise RuntimeError('原签名密钥不可用，已停止生成更新包')
        SIGNING.parent.mkdir(exist_ok=True, parents=True)
        with SIGNING.open('xb') as handle:
            handle.write(protect(Ed25519PrivateKey.generate().private_bytes_raw(), True))
    return Ed25519PrivateKey.from_private_bytes(protect(SIGNING.read_bytes(), False))


def icon(file):
    # Same green play symbol as the existing tray icon, in Windows ICO format.
    size = 64
    pixels = bytearray()
    for y in reversed(range(size)):
        for x in range(size):
            radius = max(0, abs(x-31.5)-19)**2 + max(0, abs(y-31.5)-19)**2
            play = 23 <= x <= 47 and abs(y-31.5)*3 <= (47-x)*2
            pixels.extend((29,26,25,255) if play else (117,247,196,255 if radius <= 144 else 0))
    dib = struct.pack('<IIIHHIIIIII',40,size,2*size,1,32,0,len(pixels),0,0,0,0) + pixels + bytes(size*size//8)
    file.write_bytes(struct.pack('<HHHBBBBHHII',0,1,1,size,size,0,0,1,32,len(dib),22) + dib)


def stage(payload, version, public):
    shutil.copytree(DIST, payload, ignore=shutil.ignore_patterns('default_app.asar', 'log'))
    (payload / 'electron.exe').rename(payload / '剪序.exe')
    icon(payload / 'jianxu.ico')
    desktop = payload / 'resources/app'
    desktop.mkdir(parents=True)
    for source in (ROOT / 'desktop').glob('*.cjs'):
        if 'smoke' not in source.name and 'test' not in source.name:
            shutil.copy2(source, desktop)
    shutil.copy2(ROOT / 'desktop/trial-form.js', desktop)
    info = json.loads((ROOT / 'desktop/package.json').read_text(encoding='utf8'))
    interpreter = Path(sys.executable).with_name('pythonw.exe')
    if not interpreter.is_file():
        raise RuntimeError('未找到 Python 无窗口运行环境')
    info.update(version=version, localRelease=dict(workspace=str(ROOT), publicKey=public,
                                                  pythonWindowless=str(interpreter)))
    (desktop / 'package.json').write_text(json.dumps(info), encoding='utf8')
    engine = payload / 'resources/engine'
    engine.mkdir()
    shutil.copytree(ROOT / 'web', engine / 'web')
    films = engine / 'p1'
    films.mkdir()
    for name in ('__init__.py', 'base.py', 'inventory.py', 'media.py', 'service.py',
                 'server.py', 'schema.sql', 'index.html', 'app.js', 'app.css'):
        shutil.copy2(ROOT / 'p1' / name, films / name)
    shots = engine / 'p0_mvp'
    shots.mkdir()
    for name in ('base.py', 'server.py', 'search.py', 'semantics.py', 'vectors.py',
                 'desk.html', 'desk.js', 'style.css'):
        shutil.copy2(ROOT / 'p0_mvp' / name, shots / name)
    # Program files live in the install directory. User data and existing model
    # runtimes stay on the original drive, including child processes.
    for source in ROOT.glob('*.py'):
        # Only standalone installers are excluded. fetch_siglip is imported at runtime.
        if source.name.startswith('test_') or source.name in {'fetch_model.py', 'fetch_speech.py'}:
            continue
        text = source.read_text(encoding='utf-8-sig')
        if source.name in ('engine.py','artwork.py','score.py','voiceover.py','speech_worker.py',
                           'reel_guard.py','daily_batch.py','motion_batch.py','fetch_siglip.py'):
            text = text.replace('Path(__file__).resolve().parent', 'Path(' + repr(str(ROOT)) + ')')
        text = re.sub(r"(?:library\.)?ROOT\s*/\s*'(?=web(?:/|')|[a-z_]+\.py')",
                      "Path(__file__).resolve().parent/'", text)
        compile(text, source.name, 'exec')
        (engine / source.name).write_text(text, encoding='utf8')
    shutil.copy2(ROOT / 'installer/service.py', engine)
    (engine / 'release.txt').write_text(version, encoding='utf8')


def build(version):
    if not re.fullmatch(r'(?:0|[1-9]\d{0,3})(?:\.(?:0|[1-9]\d{0,3})){2}', version):
        raise ValueError('请指定三段版本号')
    CACHE.mkdir(parents=True, exist_ok=True)
    key = signing_key()
    public = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    if MANIFEST.exists():
        previous = json.loads(MANIFEST.read_text('utf8'))
        key.public_key().verify(base64.b64decode(previous['signature']), previous['payload'].encode())
        prior = json.loads(previous['payload'])['version']
        if tuple(map(int, version.split('.'))) <= tuple(map(int, prior.split('.'))):
            raise ValueError('版本号必须高于现有安装包')
    with tempfile.TemporaryDirectory(dir=CACHE) as folder:
        temp = Path(folder)
        payload = temp / 'app'
        stage(payload, version, public)
        # Test the staged tree in isolation before replacing the installer or update manifest.
        subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(ROOT/'installer/verify_runtime.py'),
                        '--engine', str(payload/'resources/engine'), '--modules-only'], check=True,
                       timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)
        snapshot = temp / '程序快照.zip'
        with zipfile.ZipFile(snapshot, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=2) as archive:
            for name in ('app','engine'):
                for src in (payload/'resources'/name).rglob('*'):
                    if src.is_file():
                        archive.write(src, src.relative_to(payload/'resources'))
            for src in (ROOT/'installer').glob('*'):
                if src.is_file():
                    archive.write(src, 'installer/'+src.name)
        script = temp / 'setup.iss'
        script.write_text((ROOT / 'installer/setup.iss').read_text('utf8'), encoding='utf-8-sig')
        subprocess.run([str(ISCC), '/Qp', '/DRelease='+version, '/DPayload='+str(payload),
                        '/DProject='+str(ROOT), '/DInstall='+str(INSTALL), '/DProbeBase='+str(CACHE / 'checks'),
                        '/O'+str(temp), str(script)], check=True, stdout=subprocess.DEVNULL)
        package = temp / PACKAGE.name
        with package.open('rb') as handle:
            digest = hashlib.file_digest(handle, 'sha256').hexdigest()
        body = json.dumps(dict(product='jianxu-local', version=version, size=package.stat().st_size,
                               sha256=digest), separators=(',', ':'))
        signed = dict(payload=body, signature=base64.b64encode(key.sign(body.encode())).decode())
        desc = temp / 'latest.json'
        desc.write_text(json.dumps(signed), encoding='utf8')
        history = ROOT.parent / '历史版本' / version
        history.mkdir(exist_ok=False, parents=True)
        snapshot.replace(history/'程序快照.zip')
        shutil.copy2(desc, history/'版本校验.json')
        package.replace(PACKAGE)
        desc.replace(MANIFEST)
        print(version, PACKAGE, PACKAGE.stat().st_size, digest)


if __name__ == '__main__':
    build(sys.argv[1])
