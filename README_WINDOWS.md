# Сборка Galaxy Colony Launcher на Windows

## Требования

- Windows 10/11 x64
- Python 3.11 или 3.12 x64 с сайта https://www.python.org/downloads/windows/
- при установке Python включить **Add Python to PATH**

## Сборка

Распакуй папку `launcher_client`, открой в ней PowerShell и выполни:

```powershell
py -3 -m pip install --upgrade pip
py -3 -m pip install PySide6 pyinstaller
.\build.bat
```

Готовый файл появится здесь:

```text
dist\GalaxyColonyLauncher.exe
```

Запускать нужно именно `GalaxyColonyLauncher.exe`. Для ярлыка: правой кнопкой по файлу → «Создать ярлык».

Лаунчер использует Java 21 из `%USERPROFILE%\.galaxy_colony_launcher\jre` или установит её сам при синхронизации. Сервер и NeoForge уже прописаны в коде.
