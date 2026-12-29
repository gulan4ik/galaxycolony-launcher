@echo off
setlocal
echo Installing launcher build dependencies...
py -3 -m pip install --upgrade PySide6 pyinstaller -q
if errorlevel 1 (
  echo Failed to install build dependencies.
  exit /b 1
)
echo Building standalone Galaxy Colony Launcher...
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --icon GalaxyColony.ico --collect-all PySide6 --name GalaxyColonyLauncher main.py
if errorlevel 1 exit /b 1
echo.
echo Ready: dist\GalaxyColonyLauncher.exe
