@echo off
setlocal
pushd "%~dp0.." || exit /b 1

if not exist "web\dist\index.html" goto missing_web
if not exist "web\dist\assets\" goto missing_web

set "BUILD_PYTHON=.venv\Scripts\python.exe"
if not exist "%BUILD_PYTHON%" (
  call setup.bat
  if errorlevel 1 goto failed
)
"%BUILD_PYTHON%" -m pip install "pip>=26.2" || goto failed
"%BUILD_PYTHON%" -m pip install -r app\requirements.txt "PyInstaller>=6,<7" || goto failed

set "VERSION="
for /f "delims=" %%V in ('%BUILD_PYTHON% -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"') do set "VERSION=%%V"
if not defined VERSION goto failed
set "ARCHIVE=sabersim-v%VERSION%-windows"

set "PYINSTALLER_CONFIG_DIR=%CD%\build\pyinstaller-cache"
"%BUILD_PYTHON%" -m PyInstaller --noconfirm packaging\sabersim.spec || goto failed
"%BUILD_PYTHON%" -c "import shutil; shutil.make_archive('dist/%ARCHIVE%', 'zip', root_dir='dist', base_dir='sabersim')" || goto failed
"%BUILD_PYTHON%" -c "import hashlib; from pathlib import Path; archive = Path('dist/%ARCHIVE%.zip'); file = archive.open('rb'); digest = hashlib.file_digest(file, 'sha256').hexdigest(); file.close(); archive.with_suffix('.zip.sha256').write_text(f'{digest}  {archive.name}\n', encoding='ascii', newline='\n')" || goto failed

echo [build] dist\%ARCHIVE%.zip
echo [build] dist\%ARCHIVE%.zip.sha256
popd
exit /b 0

:missing_web
echo [build] web/dist is missing or incomplete. Run npm ci and npm run build in web/.
:failed
popd
exit /b 1
