@echo off
rem Richtet die Python-Umgebung ein. starten.bat ruft diese Datei beim ersten Start selbst auf.
cd /d "%~dp0"
echo B-Plan-Check wird einmalig eingerichtet.
echo Das braucht Internet und dauert ein paar Minuten.
echo.
set PY=
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set PY=py -3
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set PY=python
if not defined PY (
  echo Es fehlt Python 3.10 oder neuer. Bitte von https://www.python.org/downloads/ installieren
  echo und danach diese Datei noch einmal starten.
  exit /b 1
)
%PY% -m venv .venv
if errorlevel 1 goto fehler
echo Einrichtung nicht abgeschlossen> ".venv\einrichtung-laeuft"
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -e "."
if errorlevel 1 goto fehler
del ".venv\einrichtung-laeuft"
echo.
echo Fertig eingerichtet.
exit /b 0
:fehler
echo.
echo Die Einrichtung hat nicht geklappt. Die Meldung steht oben.
echo Besteht eine Internetverbindung? Danach einfach noch einmal starten.
exit /b 1
