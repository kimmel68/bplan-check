"""Gemeinsame Hilfen für die Tests der zweiten Etappe (Berichte, Ebenen, BCF, Fenster)."""
import math
from pathlib import Path

import ifcopenshell
import ifcopenshell.guid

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


def hoehe_xml(h=10, bezug="1000", punkt="3000"):
    return (f"<x:hoehenangabe><x:XP_Hoehenangabe><x:hoehenbezug>{bezug}</x:hoehenbezug>"
            f'<x:bezugspunkt>{punkt}</x:bezugspunkt>\n<x:h uom="m">{h}</x:h></x:XP_Hoehenangabe></x:hoehenangabe>')


def objekt_xml(klasse, rechteck, inhalt="", gml_id="X1"):
    """Weiteres Planobjekt mit Flächengeometrie, für den Parameter extra."""
    return (f'<gml:featureMember><x:{klasse} gml:id="{gml_id}">{inhalt}<x:position>{_flaeche(ring(*rechteck))}'
            f'</x:position></x:{klasse}></gml:featureMember>')


def plan_xml(name="Kunstplan", gfz="0.5", z="<x:Z>2</x:Z>", baulinie=True, extra="", plan_werte="", bg_werte="",
             uebf_werte="", hoehe=None):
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
<x:rechtsverordnungsDatum>2020-01-01</x:rechtsverordnungsDatum>{plan_werte}</x:BP_Plan></gml:featureMember>
<gml:featureMember><x:BP_BaugebietsTeilFlaeche gml:id="B1"><x:position>{_flaeche(ring(0, 0, 20, 20))}</x:position>
<x:GRZ>0.25</x:GRZ><x:GFZ>{gfz}</x:GFZ>{bg_werte}</x:BP_BaugebietsTeilFlaeche></gml:featureMember>
<gml:featureMember><x:BP_UeberbaubareGrundstuecksFlaeche gml:id="U1"><x:position>{_flaeche(ring(4, 4, 16, 16))}</x:position>
{z}{uebf_werte}{hoehe or hoehe_xml()}</x:BP_UeberbaubareGrundstuecksFlaeche></gml:featureMember>
{linie}{extra}</x:XPlanAuszug>'''


def schreibe_plan(pfad, **kw):
    pfad = Path(pfad)
    pfad.write_text(plan_xml(**kw), encoding="utf-8")
    return pfad


def kasten(rechteck, hoehe=3.0):
    """Bodenplatte und vier Wände eines Geschosses, als Teile für haus()."""
    x0, y0, x1, y1 = rechteck
    return [("IfcSlab", rechteck, 0, 0.2), ("IfcWall", (x0, y0, x1, y0 + 0.3), 0, hoehe),
            ("IfcWall", (x0, y1 - 0.3, x1, y1), 0, hoehe), ("IfcWall", (x0, y0, x0 + 0.3, y1), 0, hoehe),
            ("IfcWall", (x1 - 0.3, y0, x1, y1), 0, hoehe)]


def haus(pfad, geschosse, nhn=2.0, schema="IFC4"):
    """Schreibt ein IFC-Modell aus Rechtecken. geschosse: Liste (Name, Höhe, Teile[, oberirdisch]).

    Ein Teil ist (Klasse, (x0, y0, x1, y1), z über Geschossboden, Höhe[, PredefinedType]). Höhe None: ohne Geometrie.
    Die Klasse "Satteldach" ergibt ein IfcRoof mit First in x-Richtung, eine Klasse "IfcWall/IfcSlab" einen Teil aus
    IfcSlab-Geometrie unter einer IfcWall ohne eigene Geometrie.
    """
    f = ifcopenshell.file(schema=schema)
    neu = ifcopenshell.guid.new

    def punkt(*k):
        return f.createIfcCartesianPoint([float(v) for v in k])

    def ort(eltern, z=0.0):
        return f.createIfcLocalPlacement(eltern, f.createIfcAxis2Placement3D(punkt(0, 0, z), None, None))

    def anlegen(klasse, name, **felder):
        return f.create_entity(klasse, GlobalId=neu(), Name=name, **felder)

    meter = f.createIfcSIUnit(None, "LENGTHUNIT", None, "METRE")
    ctx = f.createIfcGeometricRepresentationContext(
        None, "Model", 3, 1e-5, f.createIfcAxis2Placement3D(punkt(0, 0, 0), None, None), None)
    projekt = anlegen("IfcProject", "Test", RepresentationContexts=[ctx],
                      UnitsInContext=f.createIfcUnitAssignment([meter]))
    if schema != "IFC2X3":
        crs = f.createIfcProjectedCRS("EPSG:25832", None, None, None, None, None, meter)
        f.createIfcMapConversion(ctx, crs, E0, N0, float(nhn), 1.0, 0.0, 1.0)
    wurzel = ort(None)
    gebaeude = anlegen("IfcBuilding", "Haus", ObjectPlacement=wurzel)
    anlegen("IfcRelAggregates", None, RelatingObject=projekt, RelatedObjects=[gebaeude])

    def form(klasse, rechteck, hoehe):
        if hoehe is None:
            return None
        x0, y0, x1, y1 = rechteck
        if klasse == "Satteldach":
            mitte = (y0 + y1) / 2
            p = [punkt(*k) for k in ((x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0), (x0, mitte, hoehe),
                                     (x1, mitte, hoehe))]
            seiten = [f.createIfcFace([f.createIfcFaceOuterBound(f.createIfcPolyLoop([p[i] for i in s]), True)])
                      for s in ((0, 1, 5, 4), (2, 3, 4, 5), (0, 4, 3), (1, 2, 5), (0, 3, 2, 1))]
            koerper, art = f.createIfcFacetedBrep(f.createIfcClosedShell(seiten)), "Brep"
        else:
            ecken = [punkt(*k) for k in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
            profil = f.createIfcArbitraryClosedProfileDef("AREA", None, f.createIfcPolyline(ecken + ecken[:1]))
            lage = f.createIfcAxis2Placement3D(punkt(0, 0, 0), None, None)
            koerper = f.createIfcExtrudedAreaSolid(profil, lage, f.createIfcDirection((0.0, 0.0, 1.0)), float(hoehe))
            art = "SweptSolid"
        darstellung = f.createIfcShapeRepresentation(ctx, "Body", art, [koerper])
        return f.createIfcProductDefinitionShape(None, None, [darstellung])

    stockwerke = []
    for name, z, teile, *oben in geschosse:
        platz = ort(wurzel, z)
        st = anlegen("IfcBuildingStorey", name, ObjectPlacement=platz, Elevation=float(z))
        if oben:
            wert = f.createIfcPropertySingleValue("AboveGround", None, f.create_entity("IfcLogical", oben[0]), None)
            satz = anlegen("IfcPropertySet", "Pset_BuildingStoreyCommon", HasProperties=[wert])
            anlegen("IfcRelDefinesByProperties", None, RelatedObjects=[st], RelatingPropertyDefinition=satz)
        bauteile = []
        for klasse, rechteck, dz, hoehe, *typ in teile:
            ganzes, _, einzeln = klasse.partition("/")
            e = anlegen({"Satteldach": "IfcRoof"}.get(einzeln or ganzes, einzeln or ganzes), einzeln or ganzes,
                        ObjectPlacement=ort(platz, dz), Representation=form(klasse, rechteck, hoehe))
            if typ:
                e.PredefinedType = typ[0]
            if einzeln:
                teil, e = e, anlegen(ganzes, ganzes, ObjectPlacement=platz)
                anlegen("IfcRelAggregates", None, RelatingObject=e, RelatedObjects=[teil])
            bauteile.append(e)
        if bauteile:
            anlegen("IfcRelContainedInSpatialStructure", None, RelatedElements=bauteile, RelatingStructure=st)
        stockwerke.append(st)
    anlegen("IfcRelAggregates", None, RelatingObject=gebaeude, RelatedObjects=stockwerke)
    f.write(str(pfad))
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
