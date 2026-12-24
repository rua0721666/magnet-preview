@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3.11 -m venv .venv || goto fail
)
if not exist .venv\ready (
  .venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt || goto fail
  echo 1>.venv\ready
)
.venv\Scripts\python.exe server.py || goto fail
exit /b 0
:fail
echo Check Python 3.11 x64 and your network connection.
pause
exit /b 1
