"""K8: Argumentliste für das QGIS-Plugin (ohne QGIS-Importe) und das Zip-Skript."""
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from beispielwelt import ifc_quader, grundstueck_geojson, plan_xml, ring

WURZEL = Path(__file__).resolve().parents[1]
PLUGIN = WURZEL / "qgis_plugin"


def _lade(name, pfad):
    spec = importlib.util.spec_from_file_location(name, pfad)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


aufruf = _lade("aufruf", PLUGIN / "bplancheck_qgis" / "aufruf.py")


def test_k8_pfade_mit_leerzeichen_umlauten_und_ampersand_bleiben_ein_argument():
    plan = "C:/Pläne & Co/Bebauungsplan Nord.gml"
    ifc = "C:/Pläne & Co/Haus Ümlaut.ifc"
    grund = "C:/Pläne & Co/Grundstück mit Leerzeichen.geojson"
    ausg = "C:/Ausgabe & Ordner äöü/Lauf 1"
    args = aufruf.baue_argumente(python="C:/Program Files/Python312/python.exe", plan=plan, ifc=ifc,
                                 grundstueck=grund, ausgabe=ausg)
    assert args[:4] == ["C:/Program Files/Python312/python.exe", "-m", "bplancheck.cli", "pruefe"]
    assert args[args.index("--plan") + 1] == plan
    assert args[args.index("--ifc") + 1] == ifc
    assert args[args.index("--grundstueck") + 1] == grund
    assert args[args.index("--ausgabe") + 1] == ausg
    assert all(isinstance(a, str) for a in args)
    assert not any(" " in a and a.startswith("-") for a in args)


def test_optionen_werden_als_eigene_argumente_angehaengt():
    args = aufruf.baue_argumente(python="py", plan="p.gml", ifc="h.ifc", grundstueck="g.geojson",
                                 ausgabe="a", versatz="500000,5900000,30,100", gelaendehoehe=101.5,
                                 vollgeschosse=2, nur_json=True, festsetzungen="w.json")
    assert args[args.index("--versatz") + 1] == "500000,5900000,30,100"
    assert args[args.index("--gelaendehoehe") + 1] == "101.5"
    assert args[args.index("--vollgeschosse") + 1] == "2"
    assert "--nur-json" in args
    assert args[args.index("--festsetzungen") + 1] == "w.json"


def test_exitcodes_werden_gedeutet():
    texte = {aufruf.deute_exitcode(c) for c in (0, 1, 2, 3)}
    assert len(texte) == 4
    assert "Fehler" in aufruf.deute_exitcode(2)
    assert "erfüllt" in aufruf.deute_exitcode(0) and "nicht alle Regeln" in aufruf.deute_exitcode(3)


def test_aufruf_hat_keine_qgis_importe():
    text = (PLUGIN / "bplancheck_qgis" / "aufruf.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import)\s+(qgis|PyQt5)", text, re.M)


def test_aufruf_laeuft_mit_leerzeichen_und_umlauten_im_pfad(tmp_path):
    ordner = tmp_path / "Mein Ordner & Größe"
    ordner.mkdir()
    plan = ordner / "Plan äöü.gml"
    plan.write_text(plan_xml(), encoding="utf-8")
    ifc = ifc_quader(ordner / "Haus & Co.ifc", ring(5, 5, 15, 15), 2, 3.0, 3.0)
    gs = grundstueck_geojson(ordner / "Grund stück.geojson", ring(0, 0, 20, 20))
    args = aufruf.baue_argumente(python=sys.executable, plan=str(plan), ifc=str(ifc),
                                 grundstueck=str(gs), ausgabe=str(ordner / "Lauf & 1"))
    env = {**os.environ, "PYTHONPATH": str(WURZEL / "src"), "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (ordner / "Lauf & 1" / "ergebnis.json").is_file()


def test_packen_erzeugt_zip_mit_plugin_ordner(tmp_path):
    ziel = tmp_path / "bplancheck_qgis.zip"
    r = subprocess.run([sys.executable, str(PLUGIN / "packen.py"), str(ziel)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    with zipfile.ZipFile(ziel) as z:
        namen = z.namelist()
    assert "bplancheck_qgis/metadata.txt" in namen
    assert "bplancheck_qgis/plugin.py" in namen
    assert "bplancheck_qgis/LICENSE" in namen
    assert not any("__pycache__" in n for n in namen)


def test_metadata_angaben():
    text = (PLUGIN / "bplancheck_qgis" / "metadata.txt").read_text(encoding="utf-8")
    for zeile in ("qgisMinimumVersion=3.28", "experimental=True", "license=GPL-3.0"):
        assert zeile in text


def test_umgebung_von_qgis_wird_nicht_weitergegeben(tmp_path):
    """QGIS setzt PYTHONHOME und eigene Suchpfade. Damit fand das fremde Python bplancheck nicht."""
    qgis, eigen = str(tmp_path / "QGIS" / "bin"), str(tmp_path / "QGIS-Daten")
    neu = aufruf.saubere_umgebung({
        "PYTHONHOME": "x", "PythonPath": "y", "PYTHONEXECUTABLE": "e", "PROJ_LIB": "z", "GDAL_DATA": "g", "TEMP": "t",
        "OSGEO4W_ROOT": str(tmp_path / "QGIS"), "Path": os.pathsep.join([qgis, eigen])})
    assert {k for k in neu if k.upper().startswith("PYTHON")} == {"PYTHONUTF8"}
    assert not {k.upper() for k in neu} & {"PROJ_LIB", "GDAL_DATA"}
    assert neu["TEMP"] == "t"
    assert neu["Path"] == eigen


def _ergebnis(ordner, *status):
    (ordner / "ergebnis.json").write_text(
        json.dumps({"ergebnisse": [{"status": s} for s in status]}), encoding="utf-8")


def test_absturz_ist_kein_verstoss(tmp_path):
    """Python endet ohne bplancheck mit 1. Das stand als „Verstöße gefunden“ im Dialog."""
    text, gelungen = aufruf.deute_lauf(1, tmp_path, time.time())
    assert not gelungen and "kein Ergebnis" in text


def test_altes_ergebnis_zaehlt_nicht(tmp_path):
    _ergebnis(tmp_path, "erfuellt")
    assert aufruf.deute_lauf(0, tmp_path, time.time() + 60)[1] is False


def test_nicht_pruefbar_wird_genannt(tmp_path):
    _ergebnis(tmp_path, "erfuellt", "nicht_pruefbar", "nicht_pruefbar")
    text, gelungen = aufruf.deute_lauf(3, tmp_path, time.time())
    assert gelungen and "1 von 3 Regeln erfüllt" in text and "2 nicht prüfbar" in text


def test_vorbehalt_steht_im_dialog(tmp_path):
    (tmp_path / "ergebnis.json").write_text(
        json.dumps({"ergebnisse": [{"status": "erfuellt"}], "vorbehalte": ["Plan noch nicht in Kraft"]}),
        encoding="utf-8")
    assert "Achtung: Plan noch nicht in Kraft." in aufruf.deute_lauf(0, tmp_path, time.time())[0]


def test_enums_gelten_in_qt5_und_qt6():
    text = (PLUGIN / "bplancheck_qgis" / "dialog.py").read_text(encoding="utf-8")
    assert "QProcess.MergedChannels" not in text and "QProcess.FailedToStart" not in text


def test_jeder_lauf_bekommt_einen_eigenen_ordner(tmp_path):
    """QGIS hält ebenen.gpkg offen. Ein zweiter Lauf in denselben Ordner scheiterte daran."""
    erster = aufruf.neuer_laufordner(tmp_path)
    erster.mkdir()
    zweiter = aufruf.neuer_laufordner(tmp_path)
    assert erster != zweiter and not zweiter.exists() and zweiter.parent == tmp_path
