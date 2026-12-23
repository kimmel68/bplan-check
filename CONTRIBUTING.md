# Mitmachen bei B-Plan-Check

Fehlermeldungen, Testdateien und Verbesserungen sind willkommen.

## Fehler melden

Schreib dazu, was du getan hast, was du erwartet hast und was passiert ist, dazu Betriebssystem und Version.
Bebauungspläne und Gebäudemodelle nur anhängen, wenn du sie weitergeben darfst. Echte Bauvorhaben enthalten oft Namen und Adressen.

## Code beitragen

1. Repository klonen und eine Umgebung anlegen: `python -m venv .venv`
2. Umgebung aktivieren, unter Windows `.venv\Scripts\activate`, sonst `source .venv/bin/activate`
3. Installieren: `python -m pip install -e ".[test]"`
4. Testen: `python -m pytest`

Tests, die große Testdaten oder andere Programme brauchen, werden ohne diese übersprungen.

Zu jeder Änderung gehört ein Test, der ohne sie fehlschlägt. Eine Regel gilt nur dann als erfüllt, wenn das Programm sie wirklich prüfen konnte. Sonst heißt sie „nicht prüfbar“ und nennt den Grund.

Beiträge stehen wie das Projekt unter der GPL-3.0 oder einer späteren Version.
