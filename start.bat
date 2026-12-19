@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PY=python"
python -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
if errorlevel 1 set "PY=py -3"
%PY% -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
if errorlevel 1 (
  echo 请安装 Python 3.9 或更高版本。
  goto fail
)
%PY% -c "import PIL, requests" >nul 2>&1
if errorlevel 1 (
  echo 缺少依赖，请运行 %PY% -m pip install -r requirements.txt
  goto fail
)
%PY% charflow/server.py --open %*
if errorlevel 1 goto fail
exit /b 0
:fail
pause
exit /b 1
