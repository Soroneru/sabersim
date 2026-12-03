@echo off
rem Create .venv and install requirements (safe to re-run)
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [setup] creating .venv ...
  where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
  if errorlevel 1 (
    echo [setup] failed to create .venv. Install Python 3.12+ first.
    exit /b 1
  )
)
echo [setup] installing requirements ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r app\requirements.txt
if errorlevel 1 (
  echo [setup] pip install failed.
  exit /b 1
)
echo [setup] done.
endlocal
