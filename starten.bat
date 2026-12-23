@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Die Python-Umgebung .venv fehlt. Bitte zuerst die README lesen.
  pause
  exit /b 1
)
set PYTHONPATH=src
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
echo B-Plan-Check wird gestartet ...
".venv\Scripts\python.exe" -m bplancheck.cli fenster
if errorlevel 1 pause
