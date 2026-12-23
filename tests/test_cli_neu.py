"""Kommandozeile der zweiten Etappe: Ausgabedateien, --nur-json, Beispiel ohne --plan, Exitcodes."""
import json
import os
import subprocess
import sys
from pathlib import Path

from beispielwelt import lauf, ring
from bplancheck.beispiel import erzeuge_beispiel_paket

SRC = Path(__file__).resolve().parents[1] / "src"


def cli(*args, cwd):
    env = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, "-m", "bplancheck.cli", *map(str, args)], cwd=cwd,
                          env=env, capture_output=True, text=True, encoding="utf-8")


def test_vollausgabe_ist_vollstaendig(tmp_path):
    erg = lauf(tmp_path, ring(7, 5, 17, 15))
    namen = {p.name for p in erg.ausgabe.iterdir()}
    for erwartet in ("ergebnis.json", "bericht.html", "bericht.pdf", "ebenen.gpkg", "verstoesse.geojson",
                     "verstoesse.bcf", "verstoesse.qml", "baugebiete.qml", "grundstueck.qml"):
        assert erwartet in namen, erwartet


def test_nur_json_schreibt_nur_die_ergebnisdatei(tmp_path):
    erg = lauf(tmp_path, ring(7, 5, 17, 15), nur_json=True)
    namen = {p.name for p in erg.ausgabe.iterdir()}
    assert namen == {"ergebnis.json"}
    daten = json.loads((erg.ausgabe / "ergebnis.json").read_text(encoding="utf-8"))
    assert daten["ergebnisse"][0]["regel"] == "baugrenze"


def test_cli_exitcode_verstoss_und_erfuellt(tmp_path):
    paket = erzeuge_beispiel_paket(tmp_path / "beispiel")
    r = cli("pruefe", "--plan", paket / "beispielplan.gml", "--ifc", paket / "passend.ifc",
            "--grundstueck", paket / "grundstueck.geojson", "--ausgabe", tmp_path / "p", cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    r = cli("pruefe", "--plan", paket / "beispielplan.gml", "--ifc", paket / "falsch.ifc",
            "--grundstueck", paket / "grundstueck.geojson", "--ausgabe", tmp_path / "f", cwd=tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr
    assert (tmp_path / "f" / "verstoesse.bcf").is_file()


def test_beispiel_ohne_plan_nutzt_paketplan(tmp_path):
    r = cli("beispiel", tmp_path / "bsp", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    for name in ("passend.ifc", "falsch.ifc", "grundstueck.geojson", "beispielplan.gml"):
        assert (tmp_path / "bsp" / name).is_file(), name


def test_festsetzungen_ueber_cli(tmp_path):
    from beispielwelt import plan_xml, ifc_quader, grundstueck_geojson
    (tmp_path / "plan.gml").write_text(plan_xml().replace("<x:GFZ>0.5</x:GFZ>", ""), encoding="utf-8")
    ifc_quader(tmp_path / "haus.ifc", ring(5, 5, 15, 15), 2, 3.0, 3.0)
    grundstueck_geojson(tmp_path / "g.geojson", ring(0, 0, 20, 20))
    (tmp_path / "werte.json").write_text(json.dumps({"grundstueck": {"GFZ": 0.5}}), encoding="utf-8")
    r = cli("pruefe", "--plan", tmp_path / "plan.gml", "--ifc", tmp_path / "haus.ifc",
            "--grundstueck", tmp_path / "g.geojson", "--ausgabe", tmp_path / "a",
            "--festsetzungen", tmp_path / "werte.json", cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "von Hand eingegeben" in (tmp_path / "a" / "bericht.html").read_text(encoding="utf-8")


def test_bedienfehler_bleibt_eine_zeile(tmp_path):
    r = cli("pruefe", cwd=tmp_path)
    assert r.returncode == 2 and len(r.stderr.strip().splitlines()) == 1
