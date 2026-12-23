"""Beweise K1-K9 zum Regelkern."""
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest
from lxml import etree
from shapely.geometry import Polygon, box

from bplancheck.beispiel import erzeuge_quader
from bplancheck.grundstueck import lies_grundstueck
from bplancheck.ifcmodell import lies_modell
from bplancheck.regeln import Optionen, pruefe
from bplancheck.xplan import PlanFehler, lies_plan

WURZEL = Path(__file__).resolve().parents[1]
E0, N0 = 500000.0, 5900000.0
REGELN = ["baugrenze", "baulinie", "grz", "gfz", "vollgeschosse", "gebaeudehoehe"]


def echter_plan(name):
    """Die echten Pläne liegen nicht im Repository (testdaten/QUELLEN.md)."""
    pfad = WURZEL / "testdaten" / "bplaene" / f"{name}.gml"
    if not pfad.is_file():
        pytest.skip(f"{pfad.name} fehlt, Bezug: testdaten/QUELLEN.md")
    return pfad


def ring(x0, y0, x1, y1):
    return [(E0 + x0, N0 + y0), (E0 + x1, N0 + y0), (E0 + x1, N0 + y1), (E0 + x0, N0 + y1)]


def _poslist(punkte):
    return " ".join(f"{x:.3f} {y:.3f}" for x, y in punkte)


def _flaeche(punkte):
    return ('<gml:Polygon srsName="EPSG:25832"><gml:exterior><gml:LinearRing><gml:posList>'
            f'{_poslist(punkte + punkte[:1])}</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon>')


def schreibe_plan(pfad, gfz="0.5", z="<x:Z>2</x:Z>", baulinie=True, extra="", kopf=""):
    linie = ""
    if baulinie:
        linie = ('<gml:featureMember><x:BP_BauLinie gml:id="L1"><x:position>'
                 f'<gml:LineString srsName="EPSG:25832"><gml:posList>{_poslist([(E0 + 4, N0 + 5), (E0 + 16, N0 + 5)])}'
                 '</gml:posList></gml:LineString></x:position></x:BP_BauLinie></gml:featureMember>')
    pfad.write_text(f'''<?xml version="1.0" encoding="UTF-8"?>{kopf}
<x:XPlanAuszug xmlns:x="http://www.xplanung.de/xplangml/6/0" xmlns:gml="http://www.opengis.net/gml/3.2">
<gml:featureMember><x:BP_Plan gml:id="P1"><x:name>Kunstplan</x:name>
<x:raeumlicherGeltungsbereich>{_flaeche(ring(-10, -10, 30, 30))}</x:raeumlicherGeltungsbereich>
<x:rechtsverordnungsDatum>2020-01-01</x:rechtsverordnungsDatum></x:BP_Plan></gml:featureMember>
<gml:featureMember><x:BP_BaugebietsTeilFlaeche gml:id="B1"><x:position>{_flaeche(ring(0, 0, 20, 20))}</x:position>
<x:GRZ>0.25</x:GRZ><x:GFZ>{gfz}</x:GFZ></x:BP_BaugebietsTeilFlaeche></gml:featureMember>
<gml:featureMember><x:BP_UeberbaubareGrundstuecksFlaeche gml:id="U1"><x:position>{_flaeche(ring(4, 4, 16, 16))}</x:position>
{z}<x:hoehenangabe><x:XP_Hoehenangabe><x:hoehenbezug>1000</x:hoehenbezug><x:bezugspunkt>3000</x:bezugspunkt>
<x:h uom="m">10</x:h></x:XP_Hoehenangabe></x:hoehenangabe></x:BP_UeberbaubareGrundstuecksFlaeche></gml:featureMember>
{linie}{extra}</x:XPlanAuszug>''', encoding="utf-8")
    return pfad


def lauf(tmp_path, ecken, geschosse=2, gh=3.0, nhn=3.0, plan_args=None, georeferenz=True,
         versatz=None, optionen=None, grundstueck=None):
    plan = lies_plan(schreibe_plan(tmp_path / "plan.gml", **(plan_args or {})))
    ifc = tmp_path / "haus.ifc"
    erzeuge_quader(ifc, ecken, geschosse, gh, nhn, georeferenz=georeferenz)
    modell = lies_modell(ifc, versatz=versatz)
    ergebnisse = pruefe(plan, modell, grundstueck or Polygon(ring(0, 0, 20, 20)), optionen or Optionen())
    assert [e.regel for e in ergebnisse] == REGELN
    return {e.regel: e for e in ergebnisse}


def status(erg):
    return {k: e.status for k, e in erg.items()}


ALLES_GUT = dict.fromkeys(REGELN, "erfuellt")


# K1
@pytest.mark.parametrize("datei,uebf,bg", [("BPlan001_5-2", 15, 4), ("BPlan001_5-3", 17, 8),
                                           ("BPlan003_6-0", 7, 2), ("BPlan004_6-0", 7, 2)])
def test_k1_plaene(datei, uebf, bg):
    plan = lies_plan(echter_plan(datei))
    assert not plan.zweifel and not plan.vorbehalte and not plan.ungueltig
    assert not any(f.vorbehalte for f in plan.uebf + plan.baugebiete + plan.baulinien)
    assert (len(plan.uebf), len(plan.baugebiete)) == (uebf, bg)
    assert plan.crs == "EPSG:25832" and not plan.fehler
    for f in plan.uebf + plan.baugebiete:
        assert f.geometrie.is_valid and f.geometrie.area > 0 and f.id
    assert plan.geltungsbereich.is_valid
    if datei == "BPlan003_6-0":
        assert {f.werte["GRZ"] for f in plan.baugebiete} == {0.9, 0.6}


def test_k1_gauss_flaeche():
    pfad = echter_plan("BPlan003_6-0")
    ns = {"gml": "http://www.opengis.net/gml/3.2"}
    baum = etree.parse(str(pfad))
    for el in baum.getroot().iter("{*}BP_UeberbaubareGrundstuecksFlaeche"):
        if el.findall(".//gml:LinearRing", ns) and not el.findall(".//gml:interior", ns):
            break
    z = [float(t) for t in el.find(".//gml:posList", ns).text.split()]
    p = list(zip(z[0::2], z[1::2]))
    x0, y0 = p[0]
    gauss = abs(sum((a[0] - x0) * (b[1] - y0) - (b[0] - x0) * (a[1] - y0) for a, b in zip(p, p[1:]))) / 2
    gid = el.get("{http://www.opengis.net/gml/3.2}id")
    flaechen = {f.id: f for f in lies_plan(pfad).uebf}
    assert gid in flaechen
    assert flaechen[gid].geometrie.area == pytest.approx(gauss, abs=0.01)


# K2
def test_k2_halbkreis(tmp_path):
    curve = ('<gml:featureMember><x:BP_BaugebietsTeilFlaeche gml:id="B2"><x:position>'
             '<gml:Polygon srsName="EPSG:25832"><gml:exterior><gml:Ring><gml:curveMember><gml:Curve><gml:segments>'
             f'<gml:Arc><gml:posList>{_poslist([(E0 + 10, N0), (E0, N0 + 10), (E0 - 10, N0)])}</gml:posList></gml:Arc>'
             f'<gml:LineStringSegment><gml:posList>{_poslist([(E0 - 10, N0), (E0 + 10, N0)])}</gml:posList>'
             '</gml:LineStringSegment></gml:segments></gml:Curve></gml:curveMember></gml:Ring></gml:exterior>'
             '</gml:Polygon></x:position></x:BP_BaugebietsTeilFlaeche></gml:featureMember>')
    plan = lies_plan(schreibe_plan(tmp_path / "bogen.gml", extra=curve))
    f = {f.id: f for f in plan.baugebiete}
    assert "B2" in f
    assert f["B2"].geometrie.area == pytest.approx(math.pi * 50, rel=0.001)


# K3
@pytest.mark.parametrize("drehung,einheit", [(0, "m"), (30, "m"), (30, "mm"), (0, "mm")])
def test_k3_quader(tmp_path, drehung, einheit):
    c, s = math.cos(math.radians(drehung)), math.sin(math.radians(drehung))
    ecken = [(E0 + c * x - s * y, N0 + s * x + c * y) for x, y in [(0, 0), (10, 0), (10, 8), (0, 8)]]
    ifc = tmp_path / "Haus mit Ümlaut.ifc"
    erzeuge_quader(ifc, ecken, 2, 3.0, 12.0, einheit=einheit)
    m = lies_modell(ifc)
    assert m.georeferenziert
    assert m.crs == "EPSG:25832"
    assert m.umriss.area == pytest.approx(80, abs=0.01)
    assert m.oberkante == pytest.approx(6, abs=0.01)
    assert m.oberkante_nhn == pytest.approx(18, abs=0.01)
    assert m.umriss.hausdorff_distance(Polygon(ecken)) <= 0.01
    assert [g.oberirdisch for g in m.geschosse] == [True, True]


# K4 (Grundstueck 400 m2, UeGF 12x12 von 4 bis 16, GRZ 0.25, GFZ 0.5, Z=2, OK 10 m, Baulinie y=5)
def test_k4_alles_erfuellt(tmp_path):
    erg = lauf(tmp_path, ring(5, 5, 15, 15))
    assert status(erg) == ALLES_GUT
    assert erg["grz"].ist == pytest.approx(0.25)
    assert erg["gfz"].ist == pytest.approx(0.5)
    assert erg["vollgeschosse"].ist == 2
    assert erg["gebaeudehoehe"].ist == pytest.approx(9.0)


@pytest.mark.parametrize("regel,ecken,kw,ist", [
    # x 7..17 ragt 1 m ueber x=16: 1 x 10 = 10 m2
    ("baugrenze", ring(7, 5, 17, 15), {}, 10.0),
    # 0,5 m hinter der Baulinie y=5: Kontaktlaenge 0
    ("baulinie", ring(5, 5.5, 15, 15.5), {}, 0.0),
    # 10,5 x 10 = 105 m2 / 400 = 0,2625
    ("grz", ring(5, 5, 15.5, 15), {"geschosse": 1}, 0.2625),
    # 2 x 100 / 400 = 0,5 bei Hoechstwert 0,4
    ("gfz", ring(5, 5, 15, 15), {"plan_args": {"gfz": "0.4"}}, 0.5),
    # 3 Geschosse zu 2,5 m: OK 1 + 7,5 = 8,5; GFZ 3 x 64 / 400 = 0,48
    ("vollgeschosse", ring(5, 5, 13, 13), {"geschosse": 3, "gh": 2.5, "nhn": 1.0}, 3),
    # 3 + 2 x 4 = 11 m NHN bei OK 10
    ("gebaeudehoehe", ring(5, 5, 15, 15), {"gh": 4.0}, 11.0),
])
def test_k4_gegenbeispiel(tmp_path, regel, ecken, kw, ist):
    erg = lauf(tmp_path, ecken, **kw)
    assert status(erg) == {**ALLES_GUT, regel: "verletzt"}
    assert erg[regel].ist == pytest.approx(ist, abs=1e-3)
    assert erg[regel].geometrie is not None and erg[regel].rechenweg


# K5
def test_k5_grenzfall(tmp_path):
    assert lauf(tmp_path, ring(5, 5, 15, 15))["grz"].status == "erfuellt"
    assert lauf(tmp_path, ring(5, 5, 15.1, 15), geschosse=1)["grz"].status == "verletzt"  # 0,2525


# K6
def test_k6_ohne_georeferenz(tmp_path):
    erg = lauf(tmp_path, ring(5, 5, 15, 15), georeferenz=False)
    assert set(status(erg).values()) == {"nicht_pruefbar"}
    assert all("georeferenz" in " ".join(e.hinweise).lower() for e in erg.values())
    erg = lauf(tmp_path, ring(5, 5, 15, 15), georeferenz=False, versatz=(E0 + 5, N0 + 5, 0, 3.0))
    assert status(erg) == ALLES_GUT


# K7
@pytest.mark.parametrize("n,soll", [(1, "verletzt"), (2, "erfuellt"), (3, "verletzt")])
def test_k7_zzwingend(tmp_path, n, soll):
    erg = lauf(tmp_path, ring(5, 5, 13, 13), geschosse=n, gh=2.5, nhn=1.0,
               plan_args={"z": "<x:Zzwingend>2</x:Zzwingend>"})
    assert erg["vollgeschosse"].status == soll


# K8
def cli(*args, cwd):
    env = {**os.environ, "PYTHONPATH": str(WURZEL / "src"), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, "-m", "bplancheck.cli", *map(str, args)], cwd=cwd,
                          env=env, capture_output=True, text=True, encoding="utf-8")


def test_k8_beispiel_ueber_cli(tmp_path):
    plan = echter_plan("BPlan003_6-0")
    demo = tmp_path / "Dem o ä"
    r = cli("beispiel", demo, "--plan", plan, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert (demo / "passend.ifc").is_file() and (demo / "falsch.ifc").is_file()
    for name, code in (("passend", 3), ("falsch", 1)):  # der Plan hat keine Baulinie: nicht alles prüfbar
        aus = tmp_path / f"aus {name}"
        r = cli("pruefe", "--plan", plan, "--ifc", demo / f"{name}.ifc",
                "--grundstueck", demo / "grundstueck.geojson", "--ausgabe", aus, cwd=tmp_path)
        assert r.returncode == code, r.stdout + r.stderr
        daten = json.loads((aus / "ergebnis.json").read_text(encoding="utf-8"))
        st = {e["regel"]: e["status"] for e in daten["ergebnisse"]}
        if name == "passend":
            assert "verletzt" not in st.values()
            for regel in ("baugrenze", "grz", "vollgeschosse", "gebaeudehoehe"):
                assert st[regel] == "erfuellt", (regel, r.stdout)
        else:
            for regel in ("baugrenze", "vollgeschosse", "gebaeudehoehe"):
                assert st[regel] == "verletzt", (regel, r.stdout)


def test_cli_bedienfehler(tmp_path):
    r = cli("pruefe", "--plan", "gibtsnicht.gml", "--ifc", "x.ifc", "--grundstueck", "g.wkt",
            "--ausgabe", "a", cwd=tmp_path)
    assert r.returncode == 2
    assert len(r.stderr.strip().splitlines()) == 1 and "Traceback" not in r.stderr
    r = cli("pruefe", cwd=tmp_path)
    assert r.returncode == 2 and len(r.stderr.strip().splitlines()) == 1


# K9
def test_k9_externe_entitaet(tmp_path):
    geheim = tmp_path / "geheim.txt"
    geheim.write_text("GEHEIM123", encoding="utf-8")
    kopf = f'<!DOCTYPE x:XPlanAuszug [<!ENTITY g SYSTEM "{geheim.as_uri()}">]>'
    pfad = schreibe_plan(tmp_path / "boese.gml", kopf=kopf)
    pfad.write_text(pfad.read_text(encoding="utf-8").replace("Kunstplan", "&g;"), encoding="utf-8")
    with pytest.raises(PlanFehler) as info:
        lies_plan(pfad)
    assert "GEHEIM123" not in str(info.value)


def test_grundstueck_wgs84(tmp_path):
    from pyproj import Transformer
    t = Transformer.from_crs(25832, 4326, always_xy=True)
    punkte = [list(t.transform(x, y)) for x, y in ring(0, 0, 20, 20)]
    pfad = tmp_path / "g.geojson"
    pfad.write_text(json.dumps({"type": "Polygon", "coordinates": [punkte + punkte[:1]]}), encoding="utf-8")
    g = lies_grundstueck(pfad)
    assert g is not None
    assert g.geometrie.area == pytest.approx(400, abs=0.1)


# Zweifel: nie ein falsches "erfuellt"
def test_gebaeude_ausserhalb_grundstueck(tmp_path):
    erg = lauf(tmp_path, ring(5, 5, 15, 15), grundstueck=Polygon(ring(0, 0, 12, 20)))
    assert set(status(erg).values()) == {"nicht_pruefbar"}


def test_baulinie_nur_teilweise(tmp_path):
    # L-foermiger Ruecksprung ist mit Quader nicht baubar: schraeg gestellter Quader beruehrt nur mit einer Ecke
    ecken = [(E0 + 6, N0 + 5), (E0 + 13, N0 + 7), (E0 + 11, N0 + 14), (E0 + 4.5, N0 + 12)]
    assert lauf(tmp_path, ecken)["baulinie"].status == "verletzt"


def test_hoehenlage_unbekannt(tmp_path):
    assert lauf(tmp_path, ring(5, 5, 15, 15), nhn=0.0)["gebaeudehoehe"].status == "nicht_pruefbar"
