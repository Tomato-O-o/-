"""Install the package-lock desktop runtime in a clean Windows x64 checkout."""
import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--archive', type=Path, help='Official Electron win32-x64 zip for offline installation')
    args = parser.parse_args()
    if sys.platform != 'win32' or platform.machine().lower() not in ('amd64','x86_64'):
        parser.error('需要 Windows x64')
    root = Path(__file__).resolve().parent
    modules = root / 'node_modules'
    if modules.exists():
        parser.error('请在没有 node_modules 的独立副本中运行，以免覆盖现有桌面依赖。')
    npm = shutil.which('npm.cmd')
    if not npm:
        parser.error('请先安装 Node.js 和 npm')
    subprocess.run([npm, 'ci', '--ignore-scripts', '--no-audit', '--no-fund'],
                   cwd=root, check=True, timeout=300)
    package = modules / 'electron'
    version = json.loads((root/'package.json').read_text('utf8'))['devDependencies']['electron']
    name = f'electron-v{version}-win32-x64.zip'
    dist = package / 'dist'
    if args.archive:
        expected = json.loads((package/'checksums.json').read_text('utf8'))[name]
        with args.archive.open('rb') as source:
            if hashlib.file_digest(source, 'sha256').hexdigest() != expected:
                raise ValueError('Electron 安装包与锁定版本校验值不符，请重新获取 '+name)
            source.seek(0)
            with zipfile.ZipFile(source) as archive:
                archive.extractall(dist)
        (package/'path.txt').write_text('electron.exe', encoding='ascii')
    else:
        subprocess.run(['node', 'node_modules/electron/install.js'], cwd=root, check=True, timeout=600)
    if not (dist/'electron.exe').is_file() or (dist/'version').read_text().strip().lstrip('v') != version:
        raise ValueError('Electron 版本或执行文件不匹配')
    print('Electron', version, 'Windows x64')


if __name__ == '__main__':
    main()
