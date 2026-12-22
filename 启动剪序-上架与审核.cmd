@echo off
setlocal
cd /d "%~dp0desktop"
if not exist "node_modules\electron\dist\electron.exe" (
  echo Missing Electron. Run npm ci and npx install-electron in desktop.
  pause
  exit /b 1
)
start "" "%CD%\node_modules\electron\dist\electron.exe" "%CD%" --product-assist --shop-works
