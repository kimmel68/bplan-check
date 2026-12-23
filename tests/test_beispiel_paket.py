"""K2: Beispiel aus dem Paket. Alle Sollwerte sind von Hand gerechnet.

Paketplan (Fantasiegemeinde, EPSG:25832, Ursprung E0=500000, N0=5900000):
  Grundstück und Baugebiet B1: 0..30 x 0..30 m (900 m²), GRZ 0,4, GFZ 0,8
  Überbaubare Fläche U1: 4..26 x 8..22 m, Z 2, Höhe höchstens 110 m NHN
  Baulinie: y = 8 m, x 4..26 m (22 m)
  Passendes Gebäude: 6..18 x 8..18 m, 2 Geschosse zu 3 m, Basis 100 m NHN
  Falsches Gebäude: 6..30 x 10..28 m, 3 Geschosse zu 4 m, Basis 100 m NHN
"""
import pytest

from bplancheck.beispiel import erzeuge_beispiel_paket
from bplancheck.cli import fuehre_aus

REGELN = ["baugrenze", "baulinie", "grz", "gfz", "vollgeschosse", "gebaeudehoehe"]


@pytest.fixture(scope="module")
def paket(tmp_path_factory):
    return erzeuge_beispiel_paket(tmp_path_factory.mktemp("paket") / "beispiel")


def _lauf(paket, name, tmp_path):
    return fuehre_aus(paket / "beispielplan.gml", paket / f"{name}.ifc", paket / "grundstueck.geojson",
                      tmp_path / name)


def test_k2_passend_erfuellt_alle_sechs(paket, tmp_path):
    erg = _lauf(paket, "passend", tmp_path)
    e = {x.regel: x for x in erg.ergebnisse}
    assert [x.regel for x in erg.ergebnisse] == REGELN
    assert {x.status for x in erg.ergebnisse} == {"erfuellt"}
    assert e["baugrenze"].ist == pytest.approx(0.0, abs=0.01)                 # kein Vortreten
    assert e["grz"].ist == pytest.approx(120 / 900, abs=1e-4)                 # 0,1333
    assert e["grz"].soll == pytest.approx(0.4)
    assert e["gfz"].ist == pytest.approx(240 / 900, abs=1e-4)                 # 0,2667
    assert e["gfz"].soll == pytest.approx(0.8)
    assert e["vollgeschosse"].ist == 2 and e["vollgeschosse"].soll == 2
    assert e["gebaeudehoehe"].ist == pytest.approx(106.0, abs=0.01)           # Oberkante NHN
    assert e["gebaeudehoehe"].soll == pytest.approx(110.0)
    assert erg.verletzt == 0
    assert erg.nicht_pruefbar == 0


def test_k2_falsch_verletzt_alle_sechs(paket, tmp_path):
    erg = _lauf(paket, "falsch", tmp_path)
    e = {x.regel: x for x in erg.ergebnisse}
    assert {x.status for x in erg.ergebnisse} == {"verletzt"}
    assert e["baugrenze"].ist == pytest.approx(192.0, abs=0.05)               # 432 - 240 m² außerhalb
    assert e["baulinie"].ist == pytest.approx(0.0, abs=0.01)                  # keine Berührung
    assert e["baulinie"].soll == pytest.approx(22.0, abs=0.01)
    assert e["grz"].ist == pytest.approx(432 / 900, abs=1e-4)                 # 0,4800 > 0,4
    assert e["gfz"].ist == pytest.approx(1296 / 900, abs=1e-4)                # 1,4400 > 0,8
    assert e["vollgeschosse"].ist == 3 and e["vollgeschosse"].soll == 2
    assert e["gebaeudehoehe"].ist == pytest.approx(112.0, abs=0.01)
    assert e["gebaeudehoehe"].soll == pytest.approx(110.0)
    assert erg.verletzt == 6


def test_paket_enthaelt_plan_und_grundstueck(paket):
    assert (paket / "beispielplan.gml").is_file()
    assert (paket / "grundstueck.geojson").is_file()
    assert (paket / "passend.ifc").is_file() and (paket / "falsch.ifc").is_file()
