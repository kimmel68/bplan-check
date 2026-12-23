@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" if not exist ".venv\einrichtung-laeuft" goto bereit
call "%~dp0einrichten.bat"
if errorlevel 1 (
  pause
  exit /b 1
)
:bereit
set PYTHONPATH=src
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
echo B-Plan-Check wird gestartet ...
".venv\Scripts\python.exe" -m bplancheck.cli fenster
if errorlevel 1 pause
