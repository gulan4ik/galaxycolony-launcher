@echo off
REM Сборка Galaxy Colony Launcher для Windows (Python 3.10+)
py -3 -m pip install pyinstaller -q
py -3 -m PyInstaller --noconfirm --onefile --windowed --icon GalaxyColony.ico --name GalaxyColonyLauncher main.py
echo Готово: dist\GalaxyColonyLauncher.exe
