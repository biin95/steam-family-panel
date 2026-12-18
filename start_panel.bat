@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" run.py
  goto :eof
)

where py >nul 2>nul
if %errorlevel%==0 (
  py run.py
  goto :eof
)

where python >nul 2>nul
if %errorlevel%==0 (
  python run.py
  goto :eof
)

echo Python not found. Install Python 3.10+ or create .venv first.
pause
