"""Beispielmodelle (IFC4) erzeugen."""
from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import ifcopenshell
import ifcopenshell.guid
import shapely
from shapely.affinity import rotate, translate
from shapely.geometry import Polygon, box, mapping

WAND, DECKE = 0.3, 0.2


class BeispielFehler(Exception):
    """Aus dem Plan lässt sich kein Beispiel ableiten."""


def erzeuge_quader(pfad, ecken_en, geschosse, geschosshoehe, hoehe_nhn, georeferenz=True, einheit="m"):
    """Schreibt einen Quader als IFC4. Lokaler Ursprung ist die erste Ecke, x-Achse zur zweiten."""
    je_m = {"m": 1.0, "mm": 1000.0}[einheit]
    e0, n0 = ecken_en[0]
    dx, dy = ecken_en[1][0] - e0, ecken_en[1][1] - n0
    laenge = math.hypot(dx, dy)
    c, s = dx / laenge, dy / laenge
    lokal = [((e - e0) * c + (n - n0) * s, -(e - e0) * s + (n - n0) * c) for e, n in ecken_en]
    if not Polygon(lokal).exterior.is_ccw:
        raise ValueError("Ecken müssen gegen den Uhrzeigersinn angegeben werden")

    f = ifcopenshell.file(schema="IFC4")
    neu = ifcopenshell.guid.new

    def punkt(*k):
        return f.createIfcCartesianPoint([float(v) * je_m for v in k])

    def achse(z=0.0):
        return f.createIfcAxis2Placement3D(punkt(0, 0, z), None, None)

    meter = f.createIfcSIUnit(None, "LENGTHUNIT", None, "METRE")
    laengeneinheit = meter if einheit == "m" else f.createIfcSIUnit(None, "LENGTHUNIT", "MILLI", "METRE")
    ctx = f.createIfcGeometricRepresentationContext(None, "Model", 3, 1e-5, achse(), None)
    projekt = f.createIfcProject(neu(), None, "Beispiel", RepresentationContexts=[ctx],
                                 UnitsInContext=f.createIfcUnitAssignment([laengeneinheit]))
    if georeferenz:
        crs = f.createIfcProjectedCRS("EPSG:25832", None, "ETRS89", "DHHN2016", "UTM", "32", meter)
        f.createIfcMapConversion(ctx, crs, float(e0), float(n0), float(hoehe_nhn), c, s, 1.0 / je_m)

    def ort(eltern, z=0.0):
        return f.createIfcLocalPlacement(eltern, achse(z))

    wurzel = ort(None)
    grundstueck = f.createIfcSite(neu(), None, "Grundstück", ObjectPlacement=wurzel)
    gebaeude = f.createIfcBuilding(neu(), None, "Gebäude", ObjectPlacement=ort(wurzel))
    f.createIfcRelAggregates(neu(), None, None, None, projekt, [grundstueck])
    f.createIfcRelAggregates(neu(), None, None, None, grundstueck, [gebaeude])

    def bauteil(klasse, name, ring, hoehe, eltern, typ=None):
        punkte = [punkt(*p) for p in ring]
        profil = f.createIfcArbitraryClosedProfileDef("AREA", None, f.createIfcPolyline(punkte + punkte[:1]))
        koerper = f.createIfcExtrudedAreaSolid(profil, achse(), f.createIfcDirection((0.0, 0.0, 1.0)), hoehe * je_m)
        form = f.createIfcShapeRepresentation(ctx, "Body", "SweptSolid", [koerper])
        e = f.create_entity(klasse, GlobalId=neu(), Name=name, ObjectPlacement=ort(eltern),
                            Representation=f.createIfcProductDefinitionShape(None, None, [form]))
        if typ:
            e.PredefinedType = typ
        return e

    innen = Polygon(lokal).buffer(-WAND, join_style="mitre")
    innenpunkte = [min(innen.exterior.coords, key=lambda q: math.dist(q, p)) for p in lokal]
    stockwerke = []
    for i in range(geschosse):
        z = i * geschosshoehe
        platz = ort(gebaeude.ObjectPlacement, z)
        st = f.createIfcBuildingStorey(neu(), None, f"Geschoss {i + 1}", ObjectPlacement=platz, Elevation=z * je_m)
        teile = [bauteil("IfcSlab", "Bodenplatte" if i == 0 else "Decke", lokal, DECKE, platz,
                         "BASESLAB" if i == 0 else "FLOOR")]
        for k in range(len(lokal)):
            j = (k + 1) % len(lokal)
            teile.append(bauteil("IfcWall", f"Außenwand {k + 1}",
                                 [lokal[k], lokal[j], innenpunkte[j], innenpunkte[k]], geschosshoehe, platz))
        f.createIfcRelContainedInSpatialStructure(neu(), None, None, None, teile, st)
        stockwerke.append(st)
    f.createIfcRelAggregates(neu(), None, None, None, gebaeude, stockwerke)
    f.write(str(pfad))


def _rechteck_in(flaeche, max_flaeche):
    """Möglichst grosses Rechteck (bis 20 x 12 m) in der Fläche, an ihrer Hauptrichtung ausgerichtet."""
    teil = max(getattr(flaeche, "geoms", [flaeche]), key=lambda g: g.area)
    if teil.is_empty or teil.area < 20:
        return None
    r = list(teil.minimum_rotated_rectangle.exterior.coords)
    a, b = max(((r[0], r[1]), (r[1], r[2])), key=lambda k: math.dist(*k))
    winkel = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
    mitte = shapely.maximum_inscribed_circle(teil, 0.1).coords[0]
    breit, tief = 20.0, 12.0
    while breit >= 4:
        rechteck = rotate(box(mitte[0] - breit / 2, mitte[1] - tief / 2, mitte[0] + breit / 2, mitte[1] + tief / 2),
                          winkel, origin=mitte)
        if teil.contains(rechteck) and rechteck.area <= max_flaeche:
            return rechteck, winkel
        breit, tief = breit * 0.9, tief * 0.9
    return None


def _ecken(rechteck):
    p = list(shapely.geometry.polygon.orient(rechteck, 1.0).exterior.coords)[:-1]
    return p


def erzeuge_beispiel(planpfad, ordner):
    """Schreibt grundstueck.geojson, passend.ifc und falsch.ifc."""
    from .xplan import lies_plan
    plan = lies_plan(planpfad)
    if plan.crs != "EPSG:25832" or plan.geltungsbereich is None:
        raise BeispielFehler("Beispiele brauchen einen Plan in EPSG:25832 mit Geltungsbereich.")
    alle = shapely.union_all([u.geometrie for u in plan.uebf]) if plan.uebf else Polygon()
    for u in sorted(plan.uebf, key=lambda u: -u.geometrie.area):
        for bg in plan.baugebiete:
            werte = {**bg.werte, **u.werte}
            z = werte.get("Zzwingend", werte.get("Z"))
            if not z or "GRZ" not in werte:
                continue
            gs = bg.geometrie
            andere = [o for o in plan.uebf if o is not u]
            frei = u.geometrie.intersection(gs).intersection(plan.geltungsbereich).buffer(-0.5)
            for o in andere:
                frei = frei.difference(o.geometrie)
            fund = _rechteck_in(frei, 0.8 * werte["GRZ"] * gs.area)
            if not fund:
                continue
            gut, winkel = fund
            angabe = next((h for h in werte.get("hoehen", []) if "h" in h
                           and h.get("hoehenbezug") in ("1000", "1100", "1200")
                           and h.get("bezugspunkt") in ("2000", "3000", "6000")), None)
            gh = 3.0
            basis = angabe["h"] - z * gh - 0.5 if angabe else 10.0
            falsch = _herausragend(gut, winkel, alle, gs.intersection(plan.geltungsbereich))
            if falsch is None:
                continue
            ordner = Path(ordner)
            ordner.mkdir(parents=True, exist_ok=True)
            erzeuge_quader(ordner / "passend.ifc", _ecken(gut), z, gh, basis)
            erzeuge_quader(ordner / "falsch.ifc", _ecken(falsch), z + 2, gh, basis)
            daten = {"type": "Feature", "properties": {"hinweis": "Beispielgrundstueck"},
                     "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::25832"}},
                     "geometry": mapping(gs)}
            (ordner / "grundstueck.geojson").write_text(json.dumps(daten), encoding="utf-8")
            return ordner
    raise BeispielFehler("Im Plan gibt es keine überbaubare Fläche mit GRZ und Geschosszahl für ein Beispiel.")


def _herausragend(rechteck, winkel, überbaubar, erlaubt):
    """Verschiebt das Rechteck, bis es mindestens 5 m2 aus den überbaubaren Flächen ragt."""
    for weg in range(1, 61):
        for richtung in (0, 90, 180, 270):
            w = math.radians(winkel + richtung)
            neu = translate(rechteck, weg * 0.5 * math.cos(w), weg * 0.5 * math.sin(w))
            if erlaubt.contains(neu) and neu.difference(überbaubar).area > 5:
                return neu
    return None


# ---------------------------------------------------------------- Beispiel aus dem Paket

PAKET_PLAN = Path(__file__).resolve().parent / "beispieldaten" / "beispielplan.gml"
PAKET_E0, PAKET_N0, PAKET_BASIS = 500000.0, 5900000.0, 100.0


def _rechteck(x0, y0, x1, y1):
    """Ecken gegen den Uhrzeigersinn, Koordinaten relativ zum Ursprung des Pakets."""
    return [(PAKET_E0 + x0, PAKET_N0 + y0), (PAKET_E0 + x1, PAKET_N0 + y0),
            (PAKET_E0 + x1, PAKET_N0 + y1), (PAKET_E0 + x0, PAKET_N0 + y1)]


def erzeuge_beispiel_paket(ordner) -> Path:
    """Schreibt passend.ifc, falsch.ifc, grundstueck.geojson und den Beispielplan.

    Die Maße sind von Hand festgelegt (siehe Kopf von beispieldaten/beispielplan.gml):
    passend 2 Geschosse zu 3 m auf 6..18 x 8..18 m, falsch 3 Geschosse zu 4 m auf 6..30 x 10..28 m.
    """
    ordner = Path(ordner)
    ordner.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PAKET_PLAN, ordner / "beispielplan.gml")
    erzeuge_quader(ordner / "passend.ifc", _rechteck(6, 8, 18, 18), 2, 3.0, PAKET_BASIS)
    erzeuge_quader(ordner / "falsch.ifc", _rechteck(6, 10, 30, 28), 3, 4.0, PAKET_BASIS)
    daten = {"type": "Feature", "properties": {"hinweis": "Beispielgrundstueck"},
             "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::25832"}},
             "geometry": mapping(Polygon(_rechteck(0, 0, 30, 30)))}
    (ordner / "grundstueck.geojson").write_text(json.dumps(daten), encoding="utf-8")
    return ordner
