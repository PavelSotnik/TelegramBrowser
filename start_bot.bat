@echo off
echo Запуск Telegram браузер-бота...
echo.

REM Переход в директорию проекта
cd /d "%~dp0"

REM Активация виртуального окружения
call .venv\Scripts\activate.bat

REM Запуск бота
python run.py

pause
