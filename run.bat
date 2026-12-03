@echo off
rem Start the HSR fastest-clear simulator in .venv (opens the browser)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  call "%~dp0setup.bat"
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
cd /d "%~dp0app"
"%~dp0.venv\Scripts\python.exe" -m hsrgui %*
pause
