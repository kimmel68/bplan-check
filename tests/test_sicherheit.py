"""„Erfüllt“ darf nur dastehen, wenn nichts übergangen wurde, was das Ergebnis drehen könnte."""
import json
from pathlib import Path

import ifcopenshell
import pytest

from beispielwelt import grundstueck_geojson, haus, hoehe_xml, kasten, objekt_xml, ring, schreibe_plan
from bplancheck.cli import Bedienfehler, fuehre_aus, main
from bplancheck.ifcmodell import ModellFehler

# Baufenster 4..16 x 4..16, Baulinie y = 5, Grundstück 20 x 20, GRZ 0,25, GFZ 0,5, Z 2, Höhe 10 m NHN
RECHTECK = (6, 5, 14, 13)
ZWEI = [("EG", 0, kasten(RECHTECK)), ("OG", 3, kasten(RECHTECK))]


def eingaben(ordner, geschosse=ZWEI, schema="IFC4", **plan):
    return (schreibe_plan(ordner / "plan.gml", **plan), haus(ordner / "haus.ifc", geschosse, schema=schema),
            grundstueck_geojson(ordner / "g.geojson", ring(0, 0, 20, 20)))


def pruefung(ordner, geschosse=ZWEI, optionen=None, **plan):
    lauf = fuehre_aus(*eingaben(ordner, geschosse, **plan), ordner / "aus", nur_json=True, **(optionen or {}))
    lauf.regel = {e.regel: e for e in lauf.ergebnisse}
    return lauf


def alles_erfuellt(lauf):
    return {r: (e.status, e.hinweise) for r, e in lauf.regel.items() if e.status != "erfuellt"} == {}


def offen(lauf):
    return {r for r, e in lauf.regel.items() if e.status == "nicht_pruefbar"}


def mit(*teile, oben=()):
    """Das Testhaus mit zusätzlichen Bauteilen im Erdgeschoss oder im obersten Geschoss."""
    return [("EG", 0, [*kasten(RECHTECK), *teile]), ("OG", 3, [*kasten(RECHTECK), *oben])]


def test_testhaus_erfuellt_alles(tmp_path):
    lauf = pruefung(tmp_path)
    assert alles_erfuellt(lauf)
    assert lauf.auswertung.gesamturteil == "Alle sechs Regeln erfüllt."
    assert not any("nicht" in w and "geprüft" in w for w in lauf.warnungen)


# ------------------------------------------------------------ Modelldatei
def test_abgeschnittene_ifc_ist_ein_fehler(tmp_path):
    plan, ifc, gs = eingaben(tmp_path, [("EG", 0, kasten(RECHTECK)), ("OG", 3, kasten((0, 0, 20, 20)))])
    zeilen = ifc.read_text(encoding="utf-8").splitlines(keepends=True)
    schnitt = next(i for i, z in enumerate(zeilen) if "RELCONTAINEDINSPATIALSTRUCTURE" in z) + 1
    ifc.write_text("".join(zeilen[:schnitt]), encoding="utf-8")
    with pytest.raises(ModellFehler, match="unvollständig"):
        fuehre_aus(plan, ifc, gs, tmp_path / "aus")


def test_beschaedigte_ifc_wird_nicht_erfuellt(tmp_path):
    plan, ifc, gs = eingaben(tmp_path)
    zeilen = ifc.read_text(encoding="utf-8").splitlines(keepends=True)
    del zeilen[[i for i, z in enumerate(zeilen) if "IFCWALL(" in z][-1]]
    ifc.write_text("".join(zeilen), encoding="utf-8")
    lauf = fuehre_aus(plan, ifc, gs, tmp_path / "aus", nur_json=True)
    assert not any(e.status == "erfuellt" for e in lauf.ergebnisse)
    assert any("beschädigt" in w for w in lauf.warnungen)


def test_ifc2x3_wird_abgelehnt(tmp_path):
    plan, ifc, gs = eingaben(tmp_path, schema="IFC2X3")
    with pytest.raises(ModellFehler, match="IFC2X3.*als IFC4 exportieren"):
        fuehre_aus(plan, ifc, gs, tmp_path / "aus", versatz=(500000, 5900000, 0, 0))


def test_ifc4x3_wird_gelesen(tmp_path):
    lauf = fuehre_aus(*eingaben(tmp_path, schema="IFC4X3"), tmp_path / "aus", nur_json=True)
    assert {e.status for e in lauf.ergebnisse} == {"erfuellt"}


# ------------------------------------------------------------ übergangene Bauteile
@pytest.mark.parametrize("teil, name", [
    (("IfcRoof", (6, 5, 14, 19), 3, 0.2), "Dach"),
    (("IfcSlab", (6, 5, 14, 19), 3, 0.2, "ROOF"), "Platte"),
    (("IfcCovering", (6, 13, 14, 17), 0, 3), "Verkleidung"),
    (("IfcTank", (17, 14, 19, 18), 0, 2), "Tank"),
    (("IfcSlab/IfcReinforcingBar", (6, 13, 14, 17), 0, 0.1), "IfcReinforcingBar"),
])
def test_bauteil_ausserhalb_der_baugrenze_wird_genannt(tmp_path, teil, name):
    baugrenze = pruefung(tmp_path, mit(oben=[teil])).regel["baugrenze"]
    assert baugrenze.status == "nicht_pruefbar"
    assert "über die überbaubare Fläche hinaus" in baugrenze.hinweise[0] and name in baugrenze.hinweise[0]


def test_keller_ausserhalb_der_baugrenze_wird_genannt(tmp_path):
    lauf = pruefung(tmp_path, [("UG", -3, kasten((6, 5, 14, 19)), False), *ZWEI])
    assert offen(lauf) == {"baugrenze", "grz"}  # Grundfläche mit Keller 0,28 statt 0,16
    assert "Bauteile unter der Erde" in lauf.regel["grz"].hinweise[0]


def test_dachueberstand_im_baufenster_ist_kein_hindernis(tmp_path):
    dach = ("IfcRoof", (5.5, 4.5, 14.5, 13.5), 3, 0.2)
    lauf = pruefung(tmp_path, mit(("IfcFurniture", (8, 8, 9, 9), 0, 1), oben=[dach]))
    assert alles_erfuellt(lauf)
    assert any("Nicht zur Grundfläche gezählt: Dach" in h for h in lauf.regel["grz"].hinweise)


def test_wandschichten_zaehlen_wie_die_wand(tmp_path):
    lauf = pruefung(tmp_path, mit(("IfcWall/IfcBuildingElementPart", (6, 13, 14, 19), 0, 3)))
    assert lauf.regel["baugrenze"].status == "verletzt"


def test_bauteil_ohne_geometrie_macht_nichts_erfuellt(tmp_path):
    lauf = pruefung(tmp_path, mit(("IfcWall", (0, 0, 1, 1), 0, None)))
    assert offen(lauf) == set(lauf.regel)
    assert any("ohne Geometrie" in w for w in lauf.warnungen)


# ------------------------------------------------------------ übergangene Planangaben
@pytest.mark.parametrize("angabe", ["<x:ebene>-1</x:ebene>", "<x:rechtsstand>3000</x:rechtsstand>",
                                    "<x:geschossMax>1</x:geschossMax>"])
def test_eingeschraenktes_baufenster_ist_nicht_pruefbar(tmp_path, angabe):
    baugrenze = pruefung(tmp_path, uebf_werte=angabe).regel["baugrenze"]
    assert baugrenze.status == "nicht_pruefbar" and "Überbaubare Fläche U1" in baugrenze.hinweise[0]


def test_unterirdische_flaeche_neben_der_oberirdischen_stoert_nicht(tmp_path):
    unten = objekt_xml("BP_UeberbaubareGrundstuecksFlaeche", (2, 2, 18, 18), "<x:ebene>-1</x:ebene><x:Z>1</x:Z>")
    lauf = pruefung(tmp_path, extra=unten)
    assert alles_erfuellt(lauf)
    assert any("bleibt unberücksichtigt" in w for w in lauf.warnungen)


@pytest.mark.parametrize("angabe, wort", [
    ("<x:rechtsstand>5000</x:rechtsstand>", "nicht mehr in Kraft"),
    ("<x:rechtsstand>4500</x:rechtsstand>", "teilweise außer Kraft"),
    ("<x:wurdeGeaendertVonPlan><x:XP_VerbundenerPlan><x:planName>Nord 2</x:planName></x:XP_VerbundenerPlan>"
     "</x:wurdeGeaendertVonPlan>", "Nord 2"),
])
def test_ueberholter_plan_erfuellt_keine_regel(tmp_path, angabe, wort):
    lauf = pruefung(tmp_path, plan_werte=angabe)
    assert offen(lauf) == set(lauf.regel) and all(wort in e.hinweise[0] for e in lauf.ergebnisse)


def test_leere_angabe_zur_planaenderung_stoert_nicht(tmp_path):
    """So stehen die Felder in den echten Plänen."""
    assert alles_erfuellt(pruefung(tmp_path, plan_werte="<x:wurdeGeaendertVonPlan/><x:rechtsstand>3000</x:rechtsstand>"))


@pytest.mark.parametrize("plan, wort", [
    ({"plan_werte": "<x:rechtsstand>2000</x:rechtsstand>"}, "Plan noch nicht in Kraft"),
    ({"bg_werte": "<x:BMZ>0.1</x:BMZ>"}, "BMZ nicht geprüft"),
])
def test_nicht_gepruefte_festsetzung_steht_im_gesamturteil(tmp_path, plan, wort):
    lauf = pruefung(tmp_path, **plan)
    assert wort in lauf.auswertung.gesamturteil and lauf.warnungen
    assert json.loads((lauf.ausgabe / "ergebnis.json").read_text(encoding="utf-8"))["vorbehalte"] == [wort]


def test_hoehenmass_im_baufenster(tmp_path):
    def hoehe(h, inhalt=""):
        plan = objekt_xml("BP_HoehenMass", (5, 5, 15, 15), inhalt + hoehe_xml(h))
        return pruefung(tmp_path, extra=plan).regel["gebaeudehoehe"]
    assert hoehe(5).status == "nicht_pruefbar"
    assert hoehe(9).status == "erfuellt"
    hinweis = hoehe(5, "<x:rechtscharakter>6000</x:rechtscharakter>")
    assert hinweis.status == "erfuellt" and any("Höhenmaß X1" in h for h in hinweis.hinweise)


def test_andere_flaeche_mit_eigener_geschosszahl(tmp_path):
    lauf = pruefung(tmp_path, extra=objekt_xml("BP_GemeinbedarfsFlaeche", (0, 0, 20, 20), "<x:Z>1</x:Z>"))
    assert offen(lauf) == {"vollgeschosse"}


def test_verstoss_bleibt_trotz_vorbehalt_am_plan(tmp_path):
    lauf = pruefung(tmp_path, [("EG", 0, kasten((6, 5, 14, 19)))], plan_werte="<x:rechtsstand>2000</x:rechtsstand>")
    assert lauf.regel["baugrenze"].status == "verletzt"


# ------------------------------------------------------------ Vollgeschosse, Baulinie, Höhe
DACHGESCHOSS = [("EG", 0, kasten(RECHTECK)),
                ("DG", 3, [("IfcSlab", RECHTECK, 0, 0.2), ("IfcWall", (6, 5, 6.3, 13), 0, 1),
                           ("Satteldach", RECHTECK, 1, 2.5)])]


def test_dachgeschoss_ist_kein_sicheres_vollgeschoss(tmp_path):
    eins = pruefung(tmp_path, DACHGESCHOSS, z="<x:Z>1</x:Z>").regel["vollgeschosse"]
    assert eins.status == "nicht_pruefbar" and "Landesrecht" in eins.hinweise[0]
    assert alles_erfuellt(pruefung(tmp_path, DACHGESCHOSS))  # bei Z = 2 ist es egal
    vorgegeben = pruefung(tmp_path, DACHGESCHOSS, {"vollgeschosse": 1}, z="<x:Z>1</x:Z>")
    assert vorgegeben.regel["vollgeschosse"].status == "erfuellt"


def test_fehlendes_geschoss_im_modell_faellt_auf(tmp_path):
    """Decke auf halber Höhe, darüber genug Raum: Das zweite Geschoss ist nicht als IfcBuildingStorey angelegt."""
    ohne_og = [("EG", 0, [*kasten(RECHTECK, 6), ("IfcSlab", RECHTECK, 2.8, 0.2)])]
    assert pruefung(tmp_path, ohne_og, z="<x:Z>1</x:Z>").regel["vollgeschosse"].status == "nicht_pruefbar"
    assert alles_erfuellt(pruefung(tmp_path, [("EG", 0, kasten(RECHTECK, 6))], z="<x:Z>1</x:Z>"))


# P1-102
@pytest.mark.parametrize("art", ["zwei_lagen", "verschoben"])
def test_mehrdeutige_lage_im_modell(tmp_path, art):
    plan, ifc, gs = eingaben(tmp_path)
    f = ifcopenshell.open(str(ifc))
    if art == "zwei_lagen":
        m = f.by_type("IfcMapConversion")[0]
        f.create_entity("IfcMapConversion", m.SourceCRS, m.TargetCRS, m.Eastings + 20, m.Northings,
                        m.OrthogonalHeight, m.XAxisAbscissa, m.XAxisOrdinate, m.Scale)
    else:
        kontext = f.by_type("IfcGeometricRepresentationContext", include_subtypes=False)[0]
        kontext.WorldCoordinateSystem = f.create_entity(
            "IfcAxis2Placement3D", f.create_entity("IfcCartesianPoint", (15.0, 0.0, 0.0)))
    f.write(str(ifc))
    lauf = fuehre_aus(plan, ifc, gs, tmp_path / "aus", nur_json=True)
    status = {e.regel: e.status for e in lauf.ergebnisse}
    assert status["baugrenze"] == status["baulinie"] == status["gebaeudehoehe"] == "nicht_pruefbar"
    assert any("nicht sicher georeferenziert" in w for w in lauf.warnungen)


def _zwei_haelften(versatz, geschosse=2, hoch=3):
    links, rechts = (6, 5, 10, 13), (10, 5, 14, 13)
    return sorted(((f"{seite} {i}", i * hoch + dz, kasten(teil)) for i in range(geschosse)
                   for seite, dz, teil in (("links", 0, links), ("rechts", versatz, rechts))), key=lambda g: g[1])


ZUSATZEBENEN = {
    "decke": ("Decke EG", 2.2, [("IfcSlab", RECHTECK, 0, 0.2)]),
    "rohboden": ("OK Rohboden", 2.9, [("IfcSlab", RECHTECK, 0, 0.1)]),
    "podest": ("Podest", 1.5, [("IfcSlab", (6, 5, 8, 7), 0, 0.2)])}


# P1-101: Eine zusätzliche Ebene darf aus zwei Vollgeschossen nicht still eines machen.
@pytest.mark.parametrize("ebene", ["decke", "podest"])
def test_zusaetzliche_ebene_macht_die_zaehlung_unsicher(tmp_path, ebene):
    haus_ = [ZWEI[0], ZUSATZEBENEN[ebene], ZWEI[1]]
    lauf = pruefung(tmp_path, haus_, z="<x:Z>1</x:Z>")
    assert offen(lauf) == {"vollgeschosse"}
    assert "Schon" in lauf.regel["vollgeschosse"].hinweise[0]
    zwei = pruefung(tmp_path, haus_)
    assert alles_erfuellt(zwei)  # Z = 2 passt in jeder Zählweise, der Bericht nennt sie
    assert "1 bis 2 Vollgeschosse" in zwei.regel["vollgeschosse"].hinweise[0]
    assert "höchstens" in zwei.regel["gfz"].hinweise[0]
    vorgegeben = pruefung(tmp_path, haus_, {"vollgeschosse": 2}, z="<x:Z>1</x:Z>")
    assert vorgegeben.regel["vollgeschosse"].status == "verletzt"


def test_rohboden_als_eigene_ebene_aendert_nichts(tmp_path):
    haus_ = [ZWEI[0], ZUSATZEBENEN["rohboden"], ZWEI[1]]
    assert pruefung(tmp_path, haus_, z="<x:Z>1</x:Z>").regel["vollgeschosse"].status == "verletzt"
    assert alles_erfuellt(pruefung(tmp_path, haus_))


@pytest.mark.parametrize("versatz", [0.5, 1.0, 1.4, 2.5])
def test_versetzte_geschosse_werden_nicht_falsch_gezaehlt(tmp_path, versatz):
    zwei = pruefung(tmp_path, _zwei_haelften(versatz))  # richtig wären zwei Vollgeschosse, der Plan erlaubt zwei
    assert zwei.regel["vollgeschosse"].status == "nicht_pruefbar"
    assert zwei.regel["gfz"].status != "verletzt"  # 128 m² auf 400 m², höchstens 0,5
    eins = pruefung(tmp_path, _zwei_haelften(versatz), z="<x:Z>1</x:Z>")
    assert eins.regel["vollgeschosse"].status != "erfuellt"
    drei = pruefung(tmp_path, _zwei_haelften(versatz, 3), z="<x:Z>1</x:Z>")
    assert drei.regel["vollgeschosse"].status != "erfuellt"


def test_versetzte_geschosse_zaehlen_zur_gfz(tmp_path):
    grenze = "<x:GFZ>0.2</x:GFZ>"
    assert "128.00" in pruefung(tmp_path, ZWEI).regel["gfz"].rechenweg
    for versatz in (0.5, 1.4):
        lauf = pruefung(tmp_path, _zwei_haelften(versatz), gfz=grenze)
        assert lauf.regel["gfz"].status != "erfuellt"


def test_ueberhang_an_der_baulinie(tmp_path):
    lauf = pruefung(tmp_path, [("EG", 0, kasten((6, 9, 14, 13))), ("OG", 3, kasten(RECHTECK))])
    baulinie = lauf.regel["baulinie"]
    assert baulinie.status == "nicht_pruefbar" and "EG (Abstand 4.00 m)" in " ".join(baulinie.hinweise)


def test_hoehe_ueber_strasse_braucht_eigenen_bezug(tmp_path):
    def hoehe(bezug, plan_werte="", **optionen):
        lauf = pruefung(tmp_path, optionen=optionen, hoehe=hoehe_xml(7, bezug), plan_werte=plan_werte)
        return lauf.regel["gebaeudehoehe"]
    nur_gelaende = hoehe("3500", gelaendehoehe=2.0)
    assert nur_gelaende.status == "nicht_pruefbar" and "Straßenmitte" in nur_gelaende.hinweise[0]
    assert hoehe("3500", bezugshoehe=2.0).status == "erfuellt"  # Oberkante 8 m NHN
    assert hoehe("3500", bezugshoehe=0.5).status == "verletzt"
    assert hoehe("2000", gelaendehoehe=2.0).status == "erfuellt"
    assert hoehe("3000", '<x:bezugshoehe uom="m">0.5</x:bezugshoehe>').status == "verletzt"


# ------------------------------------------------------------ Exitcode und Ausgabeordner
@pytest.mark.parametrize("z, code", [("<x:Z>2</x:Z>", 0), ("<x:Z>1</x:Z>", 1), ("", 3)])
def test_exitcode_unterscheidet_erfuellt_und_nicht_pruefbar(tmp_path, z, code):
    plan, ifc, gs = map(str, eingaben(tmp_path, z=z))
    assert main(["pruefe", "--plan", plan, "--ifc", ifc, "--grundstueck", gs, "--ausgabe", str(tmp_path / "aus"),
                 "--nur-json"]) == code


def _inhalt(ordner):
    return {p.name: p.read_bytes() for p in ordner.iterdir()}


def test_gesperrte_datei_laesst_das_alte_ergebnis_ganz(tmp_path, monkeypatch):
    plan, ifc, gs = eingaben(tmp_path)
    fuehre_aus(plan, ifc, gs, tmp_path / "aus")
    vorher = _inhalt(tmp_path / "aus")
    echt = Path.replace

    def gesperrt(self, ziel):
        if self == tmp_path / "aus" / "bericht.pdf":
            raise PermissionError(13, "gesperrt", str(self))
        return echt(self, ziel)
    monkeypatch.setattr(Path, "replace", gesperrt)
    haus(ifc, [("EG", 0, kasten((6, 5, 14, 19)))])
    with pytest.raises(Bedienfehler, match=r"bericht\.pdf ist gesperrt.*unverändert"):
        fuehre_aus(plan, ifc, gs, tmp_path / "aus")
    assert _inhalt(tmp_path / "aus") == vorher


def test_ordner_enthaelt_nur_den_letzten_lauf(tmp_path):
    plan, ifc, gs = eingaben(tmp_path, [("EG", 0, kasten((6, 5, 14, 19)))])
    fuehre_aus(plan, ifc, gs, tmp_path / "aus")
    (tmp_path / "aus" / "notiz.txt").write_text("bleibt", encoding="utf-8")
    fuehre_aus(plan, ifc, gs, tmp_path / "aus", nur_json=True)
    assert set(_inhalt(tmp_path / "aus")) == {"ergebnis.json", "notiz.txt"}
