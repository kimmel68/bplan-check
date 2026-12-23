"""Gemeinsame Hilfen für die Tests der zweiten Etappe (Berichte, Ebenen, BCF, Fenster)."""
import math
from pathlib import Path

from bplancheck.beispiel import erzeuge_quader
from bplancheck.cli import fuehre_aus

E0, N0 = 500000.0, 5900000.0
REGELN = ["baugrenze", "baulinie", "grz", "gfz", "vollgeschosse", "gebaeudehoehe"]


def ring(x0, y0, x1, y1):
    return [(E0 + x0, N0 + y0), (E0 + x1, N0 + y0), (E0 + x1, N0 + y1), (E0 + x0, N0 + y1)]


def _poslist(punkte):
    return " ".join(f"{x:.3f} {y:.3f}" for x, y in punkte)


def _flaeche(punkte):
    return ('<gml:Polygon srsName="EPSG:25832"><gml:exterior><gml:LinearRing><gml:posList>'
            f'{_poslist(punkte + punkte[:1])}</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon>')


def plan_xml(name="Kunstplan", gfz="0.5", z="<x:Z>2</x:Z>", baulinie=True, extra=""):
    """XPlanGML-6.0-Auszug mit einem Baugebiet, einer überbaubaren Fläche, Baulinie und Höhe."""
    linie = ""
    if baulinie:
        linie = ('<gml:featureMember><x:BP_BauLinie gml:id="L1"><x:position>'
                 f'<gml:LineString srsName="EPSG:25832"><gml:posList>{_poslist([(E0 + 4, N0 + 5), (E0 + 16, N0 + 5)])}'
                 '</gml:posList></gml:LineString></x:position></x:BP_BauLinie></gml:featureMember>')
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<x:XPlanAuszug xmlns:x="http://www.xplanung.de/xplangml/6/0" xmlns:gml="http://www.opengis.net/gml/3.2">
<gml:featureMember><x:BP_Plan gml:id="P1"><x:name>{name}</x:name>
<x:raeumlicherGeltungsbereich>{_flaeche(ring(-10, -10, 30, 30))}</x:raeumlicherGeltungsbereich>
<x:rechtsverordnungsDatum>2020-01-01</x:rechtsverordnungsDatum></x:BP_Plan></gml:featureMember>
<gml:featureMember><x:BP_BaugebietsTeilFlaeche gml:id="B1"><x:position>{_flaeche(ring(0, 0, 20, 20))}</x:position>
<x:GRZ>0.25</x:GRZ><x:GFZ>{gfz}</x:GFZ></x:BP_BaugebietsTeilFlaeche></gml:featureMember>
<gml:featureMember><x:BP_UeberbaubareGrundstuecksFlaeche gml:id="U1"><x:position>{_flaeche(ring(4, 4, 16, 16))}</x:position>
{z}<x:hoehenangabe><x:XP_Hoehenangabe><x:hoehenbezug>1000</x:hoehenbezug><x:bezugspunkt>3000</x:bezugspunkt>
<x:h uom="m">10</x:h></x:XP_Hoehenangabe></x:hoehenangabe></x:BP_UeberbaubareGrundstuecksFlaeche></gml:featureMember>
{linie}{extra}</x:XPlanAuszug>'''


def schreibe_plan(pfad, **kw):
    pfad = Path(pfad)
    pfad.write_text(plan_xml(**kw), encoding="utf-8")
    return pfad


def ifc_quader(pfad, ecken, geschosse=2, gh=3.0, nhn=3.0, georeferenz=True):
    erzeuge_quader(pfad, ecken, geschosse, gh, nhn, georeferenz=georeferenz)
    return pfad


def grundstueck_geojson(pfad, geometrie):
    """Schreibt ein Grundstück (Liste von Ringen) als GeoJSON-Polygon."""
    import json
    punkte = [list(p) for p in geometrie] + [list(geometrie[0])]
    pfad = Path(pfad)
    pfad.write_text(json.dumps({"type": "Polygon", "coordinates": [punkte]}), encoding="utf-8")
    return pfad


def lauf(tmp_path, ecken, geschosse=2, gh=3.0, nhn=3.0, name="Kunstplan", plan_kw=None,
         georeferenz=True, versatz=None, grundstueck=None, festsetzungen=None, nur_json=False,
         ordner="ausgabe", gelaendehoehe=None):
    """Führt die Prüfung über die Kommandozeilen-Schicht aus und liefert das Ergebnis."""
    tmp_path = Path(tmp_path)
    plan = schreibe_plan(tmp_path / "plan.gml", name=name, **(plan_kw or {}))
    ifc = ifc_quader(tmp_path / "haus.ifc", ecken, geschosse, gh, nhn, georeferenz=georeferenz)
    gs = grundstueck_geojson(tmp_path / "grundstueck.geojson", grundstueck or ring(0, 0, 20, 20))
    return fuehre_aus(plan, ifc, gs, tmp_path / ordner, versatz=versatz, festsetzungen=festsetzungen,
                      nur_json=nur_json, gelaendehoehe=gelaendehoehe)


def drehung_ecken(x0, y0, x1, y1, grad):
    """Rechteck in lokalen Koordinaten, um 'grad' gedreht und in das Kartensystem gelegt."""
    c, s = math.cos(math.radians(grad)), math.sin(math.radians(grad))
    return [(E0 + c * x - s * y, N0 + s * x + c * y) for x, y in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]]
