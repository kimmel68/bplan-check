"""K7: --festsetzungen ergänzt fehlende Werte und lässt Planwerte gelten."""
import json

import pytest

from beispielwelt import lauf, plan_xml, ring


def _plan_ohne_gfz(**kw):
    return plan_xml(**kw).replace("<x:GFZ>0.5</x:GFZ>", "")


def _lauf_ohne_gfz(ordner, festsetzungen):
    """Plan ohne GFZ-Angabe; Gebäude 10 x 10 m auf 400 m² Grundstück, zwei Geschosse."""
    from beispielwelt import ifc_quader, grundstueck_geojson
    from bplancheck.cli import fuehre_aus
    ordner.mkdir(parents=True, exist_ok=True)
    plan = ordner / "plan_ohne.gml"
    plan.write_text(_plan_ohne_gfz(), encoding="utf-8")
    ifc = ifc_quader(ordner / "haus.ifc", ring(5, 5, 15, 15), 2, 3.0, 3.0)
    gs = grundstueck_geojson(ordner / "g.geojson", ring(0, 0, 20, 20))
    return fuehre_aus(plan, ifc, gs, ordner / "ausgabe", festsetzungen=festsetzungen)


def test_k7_fehlende_gfz_wird_ergaenzt_und_gekennzeichnet(tmp_path):
    ohne = _lauf_ohne_gfz(tmp_path / "ohne", None)
    assert {e.regel: e.status for e in ohne.ergebnisse}["gfz"] == "nicht_pruefbar"
    assert "von Hand eingegeben" not in (ohne.ausgabe / "bericht.html").read_text(encoding="utf-8")

    mit = _lauf_ohne_gfz(tmp_path / "mit", {"grundstueck": {"GFZ": 0.5}})
    gfz = {e.regel: e for e in mit.ergebnisse}["gfz"]
    assert gfz.status == "erfuellt"
    assert gfz.ist == pytest.approx(0.5, abs=1e-6)
    html = (mit.ausgabe / "bericht.html").read_text(encoding="utf-8")
    assert "von Hand eingegeben" in html
    assert "0,5000" in html
    assert any("von Hand eingegeben" in h for h in gfz.hinweise)


def test_k7_festsetzung_je_gml_id(tmp_path):
    mit = _lauf_ohne_gfz(tmp_path / "id", {"B1": {"GFZ": 0.5}})
    assert {e.regel: e.status for e in mit.ergebnisse}["gfz"] == "erfuellt"


def test_k7_widerspruch_gilt_planwert_mit_warnung(tmp_path):
    plan = tmp_path / "plan.gml"
    plan.write_text(plan_xml(gfz="0.5"), encoding="utf-8")
    from beispielwelt import ifc_quader, grundstueck_geojson
    from bplancheck.cli import fuehre_aus
    ifc = ifc_quader(tmp_path / "haus.ifc", ring(5, 5, 15, 15), 2, 3.0, 3.0)
    gs = grundstueck_geojson(tmp_path / "g.geojson", ring(0, 0, 20, 20))
    erg = fuehre_aus(plan, ifc, gs, tmp_path / "ausgabe", festsetzungen={"B1": {"GFZ": 0.8}})
    gfz = {e.regel: e for e in erg.ergebnisse}["gfz"]
    assert gfz.soll == pytest.approx(0.5)            # Planwert gilt
    assert any("Planwert" in w for w in erg.warnungen)
    assert "von Hand eingegeben" not in (erg.ausgabe / "bericht.html").read_text(encoding="utf-8")


def test_unbekannte_gml_id_gibt_warnung(tmp_path):
    erg = lauf(tmp_path, ring(5, 5, 15, 15), festsetzungen={"GIBTSNICHT": {"GFZ": 0.5}})
    assert any("GIBTSNICHT" in w for w in erg.warnungen)


def test_festsetzungen_datei_wird_gelesen(tmp_path):
    from bplancheck.festsetzungen import lies_festsetzungen
    pfad = tmp_path / "werte.json"
    pfad.write_text(json.dumps({"grundstueck": {"GRZ": 0.4, "Z": 2}, "B1": {"GFZ": 0.8}}), encoding="utf-8")
    assert lies_festsetzungen(pfad) == {"grundstueck": {"GRZ": 0.4, "Z": 2}, "B1": {"GFZ": 0.8}}
    pfad.write_text("[1, 2]", encoding="utf-8")
    from bplancheck.festsetzungen import FestsetzungFehler
    with pytest.raises(FestsetzungFehler):
        lies_festsetzungen(pfad)
