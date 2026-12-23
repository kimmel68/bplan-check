"""IFC4-Modell lesen: Geschossumrisse, Gebäudeumriss, Oberkante und Lage."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element
import ifcopenshell.util.placement
import ifcopenshell.util.unit
import numpy as np
import shapely
from shapely.affinity import affine_transform
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from .xplan import normiere_crs

UMRISS = ("IfcWall", "IfcSlab", "IfcColumn", "IfcCurtainWall", "IfcPlate")
# zählen nicht zum Umriss, ragen aber ggf. über ihn hinaus
SONSTIGE = ("IfcBeam", "IfcBuildingElementProxy", "IfcMember", "IfcStair", "IfcStairFlight",
            "IfcRamp", "IfcRampFlight", "IfcRailing", "IfcFooting", "IfcChimney")
OHNE = ("IfcOpeningElement", "IfcVirtualElement", "IfcGeographicElement", "IfcCivilElement",
        "IfcFeatureElement")
ALLE = ("baugrenze", "baulinie", "grz", "gfz", "vollgeschosse", "gebaeudehoehe")
GESCHOSSREGELN = ("gfz", "vollgeschosse")


class ModellFehler(Exception):
    """IFC-Datei kann nicht gelesen werden."""


@dataclass
class Geschoss:
    name: str
    hoehe: float  # m, lokal
    umriss: BaseGeometry
    oberirdisch: bool


@dataclass
class Modell:
    geschosse: list = field(default_factory=list)
    umriss: BaseGeometry = field(default_factory=Polygon)
    oberkante: float = 0.0          # m, lokal
    oberkante_nhn: float | None = None
    georeferenziert: bool = False
    crs: str | None = None
    warnungen: list = field(default_factory=list)
    zweifel: list = field(default_factory=list)   # (betroffene Regeln, Grund)
    teile: list = field(default_factory=list)     # (Grundriss, Oberkante lokal) je Dreieck
    sonstiges: BaseGeometry = field(default_factory=Polygon)
    dach_geneigt: bool = False
    bauteile: list = field(default_factory=list)  # (IfcGuid, Grundriss); Karte wenn georeferenziert
    lage: tuple | None = None   # (massstab, cos, sin, ost, nord, hoehe): lokal -> Karte


def vereinige(geometrien) -> BaseGeometry:
    """Vereinigung; Splitter und Spalte unter 1 cm werden geschlossen."""
    geo = [g for g in geometrien if g is not None and not g.is_empty]
    if not geo:
        return Polygon()
    u = shapely.union_all(geo)
    return u.buffer(0.005, join_style="mitre").buffer(-0.005, join_style="mitre").simplify(0.001)


def _dreiecke(element, einstellungen):
    form = ifcopenshell.geom.create_shape(einstellungen, element)
    v = np.array(form.geometry.verts, dtype=float).reshape(-1, 3)
    f = np.array(form.geometry.faces, dtype=int).reshape(-1, 3)
    if not len(f) or not np.isfinite(v).all():
        raise ValueError("keine Geometrie")
    return v[f]


def _projektion(dreiecke):
    xy = dreiecke[:, :, :2]
    a, b = xy[:, 1] - xy[:, 0], xy[:, 2] - xy[:, 0]
    flaeche = np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) / 2
    maske = flaeche > 1e-6
    if not maske.any():
        return Polygon(), []
    polys = shapely.polygons(xy[maske])
    zmax = dreiecke[maske, :, 2].max(axis=1)
    return shapely.union_all(polys), list(zip(polys, zmax))


def _behaelter(element):
    """Geschoss und Gebäude eines Bauteils (auch über Aggregationen)."""
    geschoss = gebaeude = None
    e, gesehen = element, set()
    while e is not None and e.id() not in gesehen:
        gesehen.add(e.id())
        if e.is_a("IfcBuildingStorey"):
            geschoss = geschoss or e
        if e.is_a("IfcBuilding"):
            gebaeude = e
        e = ifcopenshell.util.element.get_container(e) or ifcopenshell.util.element.get_aggregate(e)
    return geschoss, gebaeude


def _lage(datei, faktor, versatz, modell):
    """Liefert (massstab, cos, sin, ost, nord, hoehe) oder None."""
    umwandlungen = datei.by_type("IfcMapConversion") if datei.schema != "IFC2X3" else []
    if versatz is not None:
        ost, nord, drehung, hoehe = versatz
        if umwandlungen:
            modell.warnungen.append("Die Georeferenz des Modells wird durch --versatz ersetzt.")
        modell.warnungen.append("Lage aus --versatz; Koordinaten im Bezugssystem des Plans angenommen.")
        w = math.radians(drehung)
        return 1.0, math.cos(w), math.sin(w), ost, nord, hoehe
    if not umwandlungen:
        modell.warnungen.append("Modell ist nicht georeferenziert (IfcMapConversion fehlt).")
        return None
    mc = umwandlungen[0]
    crs = mc.TargetCRS
    if crs is None or not crs.is_a("IfcProjectedCRS"):
        modell.warnungen.append("Modell ist nicht georeferenziert (IfcProjectedCRS fehlt).")
        return None
    kartenfaktor = None
    if crs.MapUnit is not None:
        einheit = crs.MapUnit
        if einheit.is_a("IfcSIUnit") and einheit.Name == "METRE":
            kartenfaktor = ifcopenshell.util.unit.get_prefix_multiplier(einheit.Prefix) if einheit.Prefix else 1.0
        else:
            modell.warnungen.append("Modell ist nicht georeferenziert (Karteneinheit unbekannt).")
            return None
    massstab = mc.Scale
    if kartenfaktor is None:
        kartenfaktor = 1.0 if massstab is not None and math.isclose(massstab, faktor, rel_tol=0.01) else faktor
    if massstab is None:
        massstab = faktor / kartenfaktor
    wirksam = massstab * kartenfaktor / faktor
    if not 0.99 <= wirksam <= 1.01:
        modell.warnungen.append(f"Modell ist nicht sicher georeferenziert: Maßstab der IfcMapConversion "
                                f"({massstab}) passt nicht zur Längeneinheit.")
        return None
    ax = 1.0 if mc.XAxisAbscissa is None else mc.XAxisAbscissa
    ay = 0.0 if mc.XAxisOrdinate is None else mc.XAxisOrdinate
    laenge = math.hypot(ax, ay)
    if laenge < 1e-9:
        modell.warnungen.append("Modell ist nicht georeferenziert (Achsrichtung ist null).")
        return None
    modell.crs = normiere_crs(crs.Name)
    return (wirksam, ax / laenge, ay / laenge, mc.Eastings * kartenfaktor, mc.Northings * kartenfaktor,
            mc.OrthogonalHeight * kartenfaktor)


def lies_modell(pfad, versatz=None) -> Modell:
    try:
        with open(pfad, "rb") as f:
            kopf = f.read(64)
        if b"ISO-10303-21" not in kopf:
            raise ModellFehler(f"Keine IFC-Datei (STEP): {pfad}")
        datei = ifcopenshell.open(str(pfad))
    except OSError as e:
        raise ModellFehler(f"IFC-Datei kann nicht gelesen werden: {pfad} ({e.strerror or 'Lesefehler'})") from None
    modell = Modell()
    faktor = ifcopenshell.util.unit.calculate_unit_scale(datei)
    lage = _lage(datei, faktor, versatz, modell)
    einstellungen = ifcopenshell.geom.settings()
    einstellungen.set("use-world-coords", True)

    # Geschosse
    roh = []
    for s in datei.by_type("IfcBuildingStorey"):
        z = None
        if s.ObjectPlacement is not None:
            z = float(ifcopenshell.util.placement.get_local_placement(s.ObjectPlacement)[2, 3]) * faktor
        roh.append([s, z, None if s.Elevation is None else s.Elevation * faktor])
    platz = [r[1] for r in roh if r[1] is not None]
    nach_attribut = len(roh) > 1 and len(set(np.round(platz, 3))) <= 1 and all(r[2] is not None for r in roh)
    hoehen = {r[0].id(): (r[2] if nach_attribut or r[1] is None else r[1]) for r in roh}
    if any(h is None for h in hoehen.values()):
        modell.zweifel.append((GESCHOSSREGELN, "Ein Geschoss hat keine Höhenlage."))
    hoehen = {k: 0.0 if v is None else v for k, v in hoehen.items()}
    geschosse = sorted((r[0] for r in roh), key=lambda s: hoehen[s.id()])
    oberirdisch = {}
    ausdruecklich = set()
    for s in geschosse:
        wert = ifcopenshell.util.element.get_pset(s, "Pset_BuildingStoreyCommon", "AboveGround")
        if isinstance(wert, bool):
            oberirdisch[s.id()] = wert
            ausdruecklich.add(s.id())
        else:
            oberirdisch[s.id()] = hoehen[s.id()] >= -0.5
    for i, s in enumerate(geschosse[:-1]):
        decke = hoehen[geschosse[i + 1].id()]
        if not oberirdisch[s.id()] and s.id() not in ausdruecklich and decke > 1.0:
            modell.zweifel.append((ALLE, f"Unklar, ob das Geschoss '{s.Name}' oberirdisch ist "
                                         "(Property AboveGround fehlt)."))

    je_geschoss: dict = {s.id(): [] for s in geschosse}
    alle, sonstige, gebaeude_mit_bauteilen = [], [], set()
    bauteile_roh = []
    hoechster, hat_hoehe, fehlerhaft = -math.inf, False, []
    for e in datei.by_type("IfcElement"):
        if any(e.is_a(k) for k in OHNE) or e.Representation is None:
            continue
        try:
            dreiecke = _dreiecke(e, einstellungen)
        except Exception as ex:  # ifcopenshell wirft verschiedene Typen
            fehlerhaft.append(f"{e.is_a()} #{e.id()} ({ex.__class__.__name__})")
            continue
        unten, oben = dreiecke[:, :, 2].min(), dreiecke[:, :, 2].max()
        geschoss, gebaeude = _behaelter(e)
        ist_dach = e.is_a("IfcRoof") or (e.is_a("IfcSlab") and ifcopenshell.util.element.get_predefined_type(e) == "ROOF")
        ganz = ifcopenshell.util.element.get_aggregate(e)
        ist_dach = ist_dach or (ganz is not None and ganz.is_a("IfcRoof"))
        if geschoss is not None:
            ueber = oberirdisch[geschoss.id()]
        else:
            ueber = oben > 0.0 and unten >= -0.5
            if not ueber and oben > 1.0:
                modell.zweifel.append((ALLE, f"Bauteil #{e.id()} ist keinem Geschoss zugeordnet und reicht "
                                             "unter das Gelände."))
        grundriss, stuecke = _projektion(dreiecke)
        if not grundriss.is_empty:
            bauteile_roh.append((e.GlobalId, grundriss))
        if oben > hoechster:
            hoechster, hat_hoehe = float(oben), True
        modell.teile += stuecke
        if ist_dach:
            if oben - unten > 0.6:
                modell.dach_geneigt = True
            continue
        if not ueber:
            continue
        if e.is_a("IfcPlate") or any(e.is_a(k) for k in UMRISS):
            alle.append(grundriss)
            if gebaeude is not None:
                gebaeude_mit_bauteilen.add(gebaeude.id())
            ziel = geschoss
            if ziel is None:
                tiefer = [s for s in geschosse if oberirdisch[s.id()] and hoehen[s.id()] <= unten + 0.5]
                ziel = tiefer[-1] if tiefer else None
            if ziel is not None:
                je_geschoss[ziel.id()].append(grundriss)
        elif any(e.is_a(k) for k in SONSTIGE):
            sonstige.append(grundriss)

    if fehlerhaft:
        modell.zweifel.append((ALLE, "Geometrie nicht lesbar: " + ", ".join(fehlerhaft[:5])))
    lokal = [Geschoss(s.Name or f"Geschoss {i + 1}", hoehen[s.id()], vereinige(je_geschoss[s.id()]),
                      oberirdisch[s.id()]) for i, s in enumerate(geschosse)]
    ober = [g for g in lokal if g.oberirdisch]
    modell.oberkante = hoechster if hat_hoehe else 0.0
    for i, g in enumerate(ober):
        naechste = ober[i + 1].hoehe if i + 1 < len(ober) else modell.oberkante
        if g.umriss.is_empty and naechste - g.hoehe >= 2.0:
            modell.zweifel.append((GESCHOSSREGELN, f"Geschoss '{g.name}' enthält keine Wände oder Decken."))
    if len({round(g.hoehe, 2) for g in ober}) != len(ober) or len(gebaeude_mit_bauteilen) > 1:
        modell.zweifel.append((GESCHOSSREGELN, "Mehrere Gebäude oder Geschosse auf gleicher Höhe: "
                                               "Geschosszählung nicht eindeutig."))
    if not ober:
        modell.zweifel.append((GESCHOSSREGELN, "Das Modell hat keine oberirdischen Geschosse (IfcBuildingStorey)."))

    umriss = vereinige(alle)
    anderes = vereinige(sonstige)
    if lage is None:
        modell.geschosse, modell.umriss, modell.sonstiges = lokal, umriss, anderes
        modell.bauteile = bauteile_roh
        return modell
    s, c, si, ost, nord, hoehe = lage
    matrix = [s * c, -s * si, s * si, s * c, ost, nord]

    def nach_karte(g):
        return g if g.is_empty else affine_transform(g, matrix)

    modell.georeferenziert = True
    modell.lage = lage
    modell.bauteile = [(guid, nach_karte(g)) for guid, g in bauteile_roh]
    modell.geschosse = [Geschoss(g.name, g.hoehe, nach_karte(g.umriss), g.oberirdisch) for g in lokal]
    modell.umriss, modell.sonstiges = nach_karte(umriss), nach_karte(anderes)
    if modell.teile:
        polys = shapely.transform(np.array([p for p, _ in modell.teile]),
                                  lambda xy: xy @ np.array([[s * c, s * si], [-s * si, s * c]]) + [ost, nord])
        modell.teile = list(zip(polys, (z for _, z in modell.teile)))
    # Höhe 0 bei Boden auf Projektnull: Höhenlage wurde offenbar nicht angegeben
    if abs(hoehe) > 1e-9:
        modell.oberkante_nhn = modell.oberkante + hoehe
    elif min((g.hoehe for g in ober), default=0.0) > 3.0:
        modell.oberkante_nhn = modell.oberkante
    return modell
