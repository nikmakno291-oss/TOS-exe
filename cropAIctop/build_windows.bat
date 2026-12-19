@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -m pip install --upgrade pip
py -m pip install -r requirements.txt pyinstaller
py -m PyInstaller --noconfirm --clean --onefile --windowed --name cropAIctop --add-data "web;web" --collect-all requests server.py
echo.
if exist "dist\cropAIctop.exe" (
  echo ГОТОВО: %CD%\dist\cropAIctop.exe
) else (
  echo Сборка не удалась. Проверь сообщения выше.
)
pause
