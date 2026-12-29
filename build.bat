@echo off
REM Сборка Galaxy Colony Launcher для Windows (Python 3.10+)
python -m pip install --upgrade PySide6 pyinstaller -q
if errorlevel 1 (
    echo Ошибка установки зависимостей PySide6 / pyinstaller
    exit /b 1
)
python -m PyInstaller --noconfirm --onefile --windowed --icon GalaxyColony.ico --name GalaxyColonyLauncher main.py
if errorlevel 1 (
    echo Ошибка сборки PyInstaller
    exit /b 1
)
echo Готово: dist\GalaxyColonyLauncher.exe
