# Windows x64 复现与测试

用独立的干净源码副本，PowerShell 在仓库根目录执行。不要在运行中的安装目录操作。验证使用 CPython 3.12.10 x64 自带的 pip 25.0.1、Node 24.18.1、npm 11.16.0。虚拟环境放在仓库外，避免将其提交。不要设置指向开发目录的 PYTHONPATH。

## Python 依赖与测试

```powershell
$env:PYTHONPATH = $null
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONUTF8 = '1'
$venv = Join-Path $env:TEMP ('jx-' + [guid]::NewGuid().ToString('N'))
py -3.12 -I -m venv $venv
$python = Join-Path $venv 'Scripts/python.exe'
& $python -I -m pip --version
& $python -I -m pip install --only-binary=:all: --require-hashes -r requirements-windows.lock
if ($LASTEXITCODE) { throw '安装失败，请核对版本和 wheel 缓存' }
& $python -I -m pip check
if ($LASTEXITCODE) { throw '依赖检查失败' }
& $python -B -X utf8 -m unittest discover -s . -p 'test_*.py' -v
```

精确复现使用 requirements-windows.lock。它覆盖服务和根目录测试，含 HTTPX 和 Playwright，单一 OpenCV 发行包与 Click 8.2.1。requirements.txt 只列应用直接依赖。离线准备可在相同系统和解释器上运行 `python -m pip download --only-binary=:all: --require-hashes -r requirements-windows.lock -d <缓存目录>`，再给 install 增加 `--no-index --find-links <缓存目录>`。缓存和虚拟环境不入库。若要检查服务首页，用空闲端口在独立副本运行 `& $python -B -m uvicorn app:app --host 127.0.0.1 --port 18730`，检查首页响应后停止服务。

fixture_media.py 只生成临时测试图与视频。以下三项保留真实集成测试，缺前置资源时会按名称跳过。复测时须记录跳过数，对具备资源的本机再跑一次同一命令。

| 用例 | 必需的本机资源 |
|---|---|
| test_autoindex.IntakeTests.test_live_retry_and_recognition | 标注杯具演示视频、分类与搜索模型 |
| test_editor.Checks.test_local_model_and_clip_boundaries | 含真实镜头锚点的演示片与匹配模型 |
| test_desktop_shots.DesktopShots.test_desktop_search | P0 授权素材、镜头索引和只读数据库。写入仅在临时副本进行 |

P0 的独立集成测试需要对应本机数据库和原片。可在本机运行 `python -m unittest discover -s p0_mvp -p test_p0.py -v`。浏览器实测另需 Chromium，使用 `& $python -m playwright install chromium` 安装对应浏览器。真实账号历史核对、锁池、模型、视频、会话、上传记录均留在本机。

## Electron

在没有 desktop/node_modules 的独立副本运行。脚本以 package-lock.json 安装 npm 依赖，再按包内 SHA-256 验证官方 Windows x64 压缩包。使用 --archive 时仍需要 npm registry 或已准备的 npm 缓存。省略 --archive 则运行该版本的官方安装器在线获取二进制。安装出错时请在新副本复测，保留原日志。

```powershell
& $python -I desktop/install_windows.py --archive 'C:\cache\electron-v45.8.2-win32-x64.zip'
if ($LASTEXITCODE) { throw '桌面运行时安装失败' }
node --test --test-reporter=tap @(git ls-files 'test_*.cjs' 'desktop/*.test.cjs' 'desktop/test.cjs')
Push-Location desktop
try { & ./node_modules/electron/dist/electron.exe assist-smoke.cjs } finally { Pop-Location }
```

assist-smoke.cjs 使用隔离页面，不操作正式账号。桌面壳验证、业务主程序安装和平台审核分别记录。
