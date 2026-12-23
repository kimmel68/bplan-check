"""Argumentliste für den Aufruf der Prüfung aus QGIS.

Ohne QGIS-Importe, damit die Logik ohne QGIS prüfbar ist. Die Liste geht an QProcess.start(programm,
argumente); es entsteht nie eine Shell-Zeile, deshalb bleiben Leerzeichen, Umlaute und & in Pfaden
je ein Argument.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

MODUL = "bplancheck.cli"
KEIN_ERGEBNIS = ("Die Prüfung ist nicht gelaufen, es gibt kein Ergebnis. Ist bplancheck in dem angegebenen Python "
                 "installiert? Die Meldung steht im Protokoll.")
# QGIS setzt diese Variablen und alle PYTHON*-Variablen für sich selbst. Ein anderes Python startet damit das Python
# von QGIS, findet seine Pakete nicht oder liest die falschen Koordinatensysteme.
QGIS_VARIABLEN = ("GDAL_DATA", "GDAL_DRIVER_PATH", "PROJ_LIB",
                  "PROJ_DATA", "GEOTIFF_CSV", "QT_PLUGIN_PATH", "SSL_CERT_FILE", "SSL_CERT_DIR")
EXITCODES = {
    0: "Alle Regeln geprüft und erfüllt. Der Bericht und die Ebenen liegen im Ausgabeordner.",
    1: "Verstöße gefunden. Der Bericht und die Ebenen liegen im Ausgabeordner.",
    2: "Fehler: Die Eingaben konnten nicht verarbeitet werden. Die Meldung steht im Protokoll.",
    3: "Kein Verstoß gefunden, aber nicht alle Regeln sind prüfbar. Die Gründe stehen im Bericht im Ausgabeordner.",
}


def _text(wert) -> str:
    if isinstance(wert, (list, tuple)):
        return ",".join(str(v) for v in wert)
    return str(wert)


def baue_argumente(*, python, plan, ifc, grundstueck, ausgabe, versatz=None, gelaendehoehe=None,
                   vollgeschosse=None, nur_json=False, festsetzungen=None) -> list:
    """Argumentliste mit dem Python aus den Einstellungen: [python, -m, bplancheck.cli, pruefe, ...]."""
    args = [_text(python), "-m", MODUL, "pruefe",
            "--plan", _text(plan), "--ifc", _text(ifc), "--grundstueck", _text(grundstueck),
            "--ausgabe", _text(ausgabe)]
    if versatz not in (None, ""):
        args += ["--versatz", _text(versatz)]
    if gelaendehoehe not in (None, ""):
        args += ["--gelaendehoehe", _text(gelaendehoehe)]
    if vollgeschosse not in (None, ""):
        args += ["--vollgeschosse", _text(vollgeschosse)]
    if festsetzungen not in (None, ""):
        args += ["--festsetzungen", _text(festsetzungen)]
    if nur_json:
        args.append("--nur-json")
    return args


def deute_exitcode(code: int) -> str:
    """Klartext zum Exitcode von bplancheck (0 alles erfüllt, 1 Verstoß, 2 Fehler, 3 nicht alles prüfbar)."""
    return EXITCODES.get(code, f"Unerwarteter Exitcode {code}. Das Protokoll enthält die Ausgabe.")


def saubere_umgebung(umgebung) -> dict:
    """Umgebung für das fremde Python: ohne die Variablen und Suchpfade, die QGIS für sich selbst setzt."""
    neu = {k: v for k, v in dict(umgebung).items() if k.upper() not in QGIS_VARIABLEN and not k.upper().startswith("PYTHON")}
    wurzel = next((v for k, v in neu.items() if k.upper() == "OSGEO4W_ROOT"), "")
    if wurzel:
        wurzel = os.path.normcase(os.path.normpath(wurzel))
        for k in [k for k in neu if k.upper() == "PATH"]:
            neu[k] = os.pathsep.join(
                t for t in neu[k].split(os.pathsep)
                if t and not (os.path.normcase(os.path.normpath(t)) + os.sep).startswith(wurzel + os.sep))
    neu["PYTHONUTF8"] = "1"
    return neu


def deute_lauf(code: int, ausgabe, beginn: float) -> tuple:
    """(Text, gelungen). Python endet auch bei einem Absturz mit 1, darum zählt nur eine frische Ergebnisdatei."""
    if code not in (0, 1, 3):
        return deute_exitcode(code), False
    ergebnis = Path(ausgabe) / "ergebnis.json"
    # 2 s Spielraum: manche Dateisysteme speichern Zeiten nur grob
    if not ergebnis.is_file() or ergebnis.stat().st_mtime < beginn - 2:
        return KEIN_ERGEBNIS, False
    try:
        daten = json.loads(ergebnis.read_text(encoding="utf-8"))
        status = [e["status"] for e in daten["ergebnisse"]]
        vorbehalte = "; ".join(daten.get("vorbehalte", []))
    except (OSError, ValueError, KeyError, TypeError):
        return KEIN_ERGEBNIS, False
    verletzt, offen = status.count("verletzt"), status.count("nicht_pruefbar")
    teile = [f"{status.count('erfuellt')} von {len(status)} Regeln erfüllt"]
    if verletzt:
        teile.append(f"{verletzt} verletzt")
    if offen:
        teile.append(f"{offen} nicht prüfbar")
    achtung = f" Achtung: {vorbehalte}." if vorbehalte else ""
    return f"{', '.join(teile)}.{achtung} Einzelheiten stehen im Bericht im Ausgabeordner.", True


def neuer_laufordner(basis) -> Path:
    """Unterordner nach Datum und Uhrzeit, den es noch nicht gibt. Angelegt wird er erst von der Prüfung."""
    name = time.strftime("%Y-%m-%d_%H-%M-%S")
    ordner, nummer = Path(basis) / name, 2
    while ordner.exists():
        ordner, nummer = Path(basis) / f"{name}_{nummer}", nummer + 1
    return ordner
