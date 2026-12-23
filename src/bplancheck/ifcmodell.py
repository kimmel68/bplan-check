"""IFC4-Modell lesen: Geschossumrisse, Gebäudeumriss, Oberkante und Lage."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace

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

# Diese Bauteile bilden den Gebäudeumriss. Alle anderen zählen nicht mit, werden aber gemerkt, wenn sie über ihn
# hinausragen (Modell.uebergangen).
UMRISS = ("IfcWall", "IfcSlab", "IfcColumn", "IfcCurtainWall", "IfcPlate")
# kein Teil des Gebäudes: Aussparungen, gedachte Grenzen, Oberflächenmerkmale
OHNE = ("IfcFeatureElementSubtraction", "IfcSurfaceFeature", "IfcVirtualElement")
GELAENDE = ("IfcGeographicElement", "IfcCivilElement")
OEFFNUNG = ("IfcDoor", "IfcWindow")
SCHRAEG = ("IfcRoof", *UMRISS, "IfcCovering", "IfcBuildingElementProxy", "IfcBuildingElementPart", "IfcMember",
           "IfcBeam")
UEBERSTAND = 0.02         # m, ab hier ragt ein Bauteil über den Umriss hinaus
UEBERSTAND_OEFFNUNG = 0.10  # m, Fensterbank und Türrahmen stehen immer etwas vor
RAUMHOEHE = 2.30          # m, darunter passt kein weiteres Geschoss
ALLE = ("baugrenze", "baulinie", "grz", "gfz", "vollgeschosse", "gebaeudehoehe")
GESCHOSSREGELN = ("gfz", "vollgeschosse")
BAUTEILNAMEN = {
    "IfcRoof": "Dach", "IfcSlab": "Platte", "IfcWall": "Wand", "IfcWallStandardCase": "Wand", "IfcColumn": "Stütze",
    "IfcCurtainWall": "Vorhangfassade", "IfcPlate": "Blech oder Scheibe", "IfcCovering": "Verkleidung",
    "IfcBuildingElementPart": "Bauteilschicht", "IfcBeam": "Träger", "IfcMember": "Stab", "IfcStair": "Treppe",
    "IfcStairFlight": "Treppenlauf", "IfcRamp": "Rampe", "IfcRampFlight": "Rampenlauf", "IfcRailing": "Geländer",
    "IfcFooting": "Fundament", "IfcPile": "Pfahl", "IfcChimney": "Schornstein", "IfcDoor": "Tür",
    "IfcWindow": "Fenster", "IfcBuildingElementProxy": "Bauteil ohne Art", "IfcProxy": "Bauteil ohne Art",
    "IfcTank": "Tank", "IfcShadingDevice": "Sonnenschutz", "IfcElementAssembly": "Baugruppe"}


class ModellFehler(Exception):
    """IFC-Datei kann nicht gelesen werden."""


@dataclass
class Geschoss:
    name: str
    hoehe: float  # m, lokal
    umriss: BaseGeometry
    oberirdisch: bool
    decke: float | None = None   # m, lokal: Höhe des nächsten Geschosses
    lokal: BaseGeometry = field(default_factory=Polygon)        # Umriss in Modellkoordinaten
    durchgehend: BaseGeometry = field(default_factory=Polygon)  # Wände, die aus einem anderen Geschoss hereinreichen
    daneben: BaseGeometry = field(default_factory=Polygon)      # übergangene Bauteile dieses Geschosses


@dataclass
class Uebergangen:
    """Bauteil, das nicht zum Umriss zählt, aber über ihn hinausragt."""
    art: str   # "dach", "unterirdisch" oder "andere"
    name: str
    grundriss: BaseGeometry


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
    uebergangen: list = field(default_factory=list)  # Uebergangen, nur was über den Umriss ragt
    schraegen: np.ndarray = field(default_factory=lambda: np.empty((0, 3, 3)))  # geneigte Dreiecke, lokal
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


def _schraege(dreiecke):
    """Dreiecke mit mehr als 3 und weniger als 85 Grad Neigung (Dachflächen, keine Wände und Decken)."""
    n = np.cross(dreiecke[:, 1] - dreiecke[:, 0], dreiecke[:, 2] - dreiecke[:, 0])
    laenge = np.linalg.norm(n, axis=1)
    senkrecht = np.abs(n[:, 2])
    return dreiecke[(senkrecht > 0.02) & (senkrecht > 0.087 * laenge) & (senkrecht < 0.9986 * laenge)]


def flaeche_unter_schraege(schraegen, grundriss, z, hoehe) -> BaseGeometry:
    """Teil des Grundrisses (lokal), über dem eine Schräge weniger als 'hoehe' über z liegt."""
    grenze, teile = z + hoehe, []
    if not len(schraegen):
        return Polygon()
    tief, hoch = schraegen[:, :, 2].min(axis=1), schraegen[:, :, 2].max(axis=1)
    for dreieck in schraegen[(tief < grenze - 0.01) & (hoch > z + 0.3)]:
        ecken = []
        for a, b in zip(dreieck, np.roll(dreieck, -1, axis=0)):
            if a[2] <= grenze:
                ecken.append(a[:2])
            if (a[2] - grenze) * (b[2] - grenze) < 0:
                ecken.append((a + (b - a) * (grenze - a[2]) / (b[2] - a[2]))[:2])
        if len(ecken) >= 3:
            teile.append(Polygon(ecken))
    return shapely.union_all([t for t in teile if t.area > 1e-6]).intersection(grundriss)


def _bauteilname(e) -> str:
    art = BAUTEILNAMEN.get(e.is_a(), e.is_a()[3:])
    return f"{art} „{e.Name}“ ({e.is_a()})" if e.Name else f"{art} #{e.id()} ({e.is_a()})"


def _hat_form(e, tiefe=0) -> bool:
    """Hat das Bauteil selbst oder eines seiner Teile eine Geometrie?"""
    if getattr(e, "Representation", None) is not None:
        return True
    return tiefe < 10 and any(_hat_form(t, tiefe + 1) for rel in (getattr(e, "IsDecomposedBy", None) or ())
                              for t in rel.RelatedObjects)


def _ahnen(e) -> list:
    """Bauteile, zu denen dieses Teil gehört (Wand einer Wandschicht, Dach einer Dachfläche)."""
    aus = []
    while len(aus) < 10 and (e := ifcopenshell.util.element.get_aggregate(e)) is not None and e.is_a("IfcElement"):
        aus.append(e)
    return aus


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


def _umwandlung(m):
    """Lage und Zielsystem einer IfcMapConversion zum Vergleichen."""
    x, y = m.XAxisAbscissa, m.XAxisOrdinate
    return (round(m.Eastings, 4), round(m.Northings, 4), round(m.OrthogonalHeight, 4),
            round(math.atan2(y or 0.0, 1.0 if x is None else x), 7), 1.0 if m.Scale is None else m.Scale,
            m.TargetCRS and m.TargetCRS.Name)


def _verschoben(kontext):
    """Liegt der Nullpunkt des Kontexts nicht im Ursprung, oder ist er gedreht?"""
    platz = kontext.WorldCoordinateSystem
    if platz is None or not platz.is_a("IfcAxis2Placement3D"):
        return False
    return not np.allclose(ifcopenshell.util.placement.get_axis2placement(platz), np.eye(4), atol=1e-6)


def _lage(datei, faktor, versatz, modell):
    """Liefert (massstab, cos, sin, ost, nord, hoehe) oder None."""
    umwandlungen = datei.by_type("IfcMapConversion")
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
    if any(_umwandlung(m) != _umwandlung(mc) for m in umwandlungen[1:]):
        modell.warnungen.append("Modell ist nicht sicher georeferenziert: Es enthält mehrere verschiedene Lagen "
                                "(IfcMapConversion).")
        return None
    if any(_verschoben(k) for k in datei.by_type("IfcGeometricRepresentationContext", include_subtypes=False)):
        modell.warnungen.append("Modell ist nicht sicher georeferenziert: Sein Koordinatensystem "
                                "(WorldCoordinateSystem) ist verschoben oder gedreht.")
        return None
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


def _oeffne(pfad, modell):
    """Öffnet die IFC-Datei. ifcopenshell liest auch abgeschnittene und beschädigte Dateien, ohne es zu sagen."""
    try:
        with open(pfad, "rb") as f:
            kopf = f.read(64)
            f.seek(max(0, f.seek(0, 2) - 4096))
            ende = f.read()
    except OSError as e:
        raise ModellFehler(f"IFC-Datei kann nicht gelesen werden: {pfad} ({e.strerror or 'Lesefehler'})") from None
    if b"ISO-10303-21" not in kopf:
        raise ModellFehler(f"Keine IFC-Datei (STEP): {pfad}")
    if not re.search(rb"END-ISO-10303-21\s*;", ende):
        raise ModellFehler(f"Die IFC-Datei ist unvollständig, ihr Ende fehlt: {pfad}. Bitte noch einmal "
                           "herunterladen oder neu exportieren.")
    ifcopenshell.get_log()  # Meldungen früherer Dateien verwerfen
    try:
        datei = ifcopenshell.open(str(pfad))
    except Exception:  # ifcopenshell wirft verschiedene Typen
        raise ModellFehler(f"Die IFC-Datei ist beschädigt oder hat ein unbekanntes Format: {pfad}") from None
    if not datei.schema.startswith("IFC4"):
        raise ModellFehler(f"Das Modell hat das Format {datei.schema}, gelesen wird nur IFC4: {pfad}. Bitte im "
                           "BIM-Programm als IFC4 exportieren.")
    schaeden = re.findall(r"\[error\]", ifcopenshell.get_log(), re.I)
    if schaeden:
        grund = (f"Die IFC-Datei ist beschädigt, Angaben sind nicht lesbar oder fehlen ({len(schaeden)}). Bitte neu "
                 "exportieren.")
        modell.zweifel.append((ALLE, grund))
        modell.warnungen.append(grund)
    return datei


def _zwischendecken(geschosse, hoehen, je_geschoss, gezaehlt, platten, schraegen, oberkante):
    """Geschosse, in denen Decken ein weiteres, nicht angelegtes Geschoss abteilen."""
    aus = []
    belegt = [s for s in geschosse if je_geschoss[s.id()]]
    for i, s in enumerate(belegt):
        oben = hoehen[belegt[i + 1].id()] if i + 1 < len(belegt) else oberkante
        flaeche = vereinige(je_geschoss[s.id()]).area
        for z in sorted({round(d, 1) for _, d in platten.get(s.id(), [])}):
            if z - hoehen[s.id()] < RAUMHOEHE or oben - z < RAUMHOEHE:
                continue
            decke = vereinige([g for g, d in platten[s.id()] if abs(d - z) < 0.3])
            darueber = vereinige([g for g, u, o in gezaehlt if o >= z + RAUMHOEHE and u <= z + 1.0]).convex_hull
            if min(decke.area, darueber.intersection(decke.convex_hull).area) < 0.3 * flaeche:
                continue
            if flaeche_unter_schraege(schraegen, decke, z, RAUMHOEHE).area < 0.4 * decke.area:
                aus.append(s)
                break
    return aus


def lies_modell(pfad, versatz=None) -> Modell:
    modell = Modell()
    datei = _oeffne(pfad, modell)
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

    ober_ids = [s for s in geschosse if oberirdisch[s.id()]]
    je_geschoss: dict = {s.id(): [] for s in geschosse}
    durchgehend: dict = {s.id(): [] for s in geschosse}
    alle, gebaeude_mit_bauteilen = [], set()
    uebrige = []                    # (Art, Name, Grundriss, Geschoss) der nicht mitgezählten Bauteile
    gezaehlt, platten = [], {}      # für die Suche nach Zwischendecken
    bauteile_roh, schraegen = [], []
    hoechster, hat_hoehe, fehlerhaft, ohne_form, gelaende = -math.inf, False, [], [], 0
    elemente = list(datei.by_type("IfcElement"))
    if datei.schema == "IFC4":  # IfcProxy ist kein IfcElement und fehlt ab IFC4X3
        elemente += datei.by_type("IfcProxy")
    for e in elemente:
        if any(e.is_a(k) for k in OHNE):
            continue
        if any(e.is_a(k) for k in GELAENDE):
            gelaende += _hat_form(e)
            continue
        if e.Representation is None:
            if not _hat_form(e) and not any(e.is_a(k) for k in OEFFNUNG):
                ohne_form.append(e)
            continue
        try:
            dreiecke = _dreiecke(e, einstellungen)
        except Exception as ex:  # ifcopenshell wirft verschiedene Typen
            fehlerhaft.append(f"{e.is_a()} #{e.id()} ({ex.__class__.__name__})")
            continue
        unten, oben = dreiecke[:, :, 2].min(), dreiecke[:, :, 2].max()
        geschoss, gebaeude = _behaelter(e)
        ahnen = _ahnen(e)
        ist_dach = any(a.is_a("IfcRoof") or (a.is_a("IfcSlab")
                                             and ifcopenshell.util.element.get_predefined_type(a) == "ROOF")
                       for a in (e, *ahnen))
        # Schichten einer Wand und Teile einer Vorhangfassade zählen wie das ganze Bauteil
        zaehlt = not ist_dach and (
            any(e.is_a(k) for k in UMRISS) or any(a.is_a("IfcCurtainWall") for a in ahnen)
            or (e.is_a("IfcBuildingElementPart") and any(a.is_a(k) for a in ahnen for k in UMRISS)))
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
        if ist_dach or any(e.is_a(k) for k in SCHRAEG):
            schraegen.append(_schraege(dreiecke))
        ziel = geschoss
        if zaehlt:
            if ziel is None and ueber:
                tiefer = [s for s in ober_ids if hoehen[s.id()] <= unten + 0.5]
                ziel = tiefer[-1] if tiefer else None
            if ziel is not None:
                je_geschoss[ziel.id()].append(grundriss)
                if e.is_a("IfcSlab"):
                    platten.setdefault(ziel.id(), []).append((grundriss, float(oben)))
            for s in ober_ids:  # Wand über mehrere Geschosse, nur einem davon zugeordnet
                if s != ziel and unten <= hoehen[s.id()] + 0.5 and oben >= hoehen[s.id()] + 1.0:
                    durchgehend[s.id()].append(grundriss)
            gezaehlt.append((grundriss, unten, oben))
        if ueber and zaehlt:
            alle.append(grundriss)
            if gebaeude is not None:
                gebaeude_mit_bauteilen.add(gebaeude.id())
            continue
        if not ueber:
            hinauf = bool(ober_ids) and oben >= hoehen[ober_ids[0].id()] + 1.0
            art = "andere" if hinauf else "unterirdisch"
        else:
            art = "dach" if ist_dach else "oeffnung" if any(e.is_a(k) for k in OEFFNUNG) else "andere"
        uebrige.append((art, _bauteilname(e), grundriss, geschoss))

    if fehlerhaft:
        modell.zweifel.append((ALLE, "Geometrie nicht lesbar: " + ", ".join(fehlerhaft[:5])))
    if ohne_form:
        text = (f"Bauteile ohne Geometrie im Modell ({len(ohne_form)}), ihre Lage ist unbekannt: "
                + ", ".join(_bauteilname(e) for e in ohne_form[:3]) + (" …" if len(ohne_form) > 3 else "."))
        modell.warnungen.append(text)
        if any(e.is_a("IfcBuildingElement") or e.is_a("IfcBuiltElement") for e in ohne_form):
            modell.zweifel.append((ALLE, text))
    if gelaende:
        modell.warnungen.append(f"Gelände und Außenanlagen im Modell ({gelaende} Elemente) werden nicht "
                                "berücksichtigt.")
    modell.schraegen = np.concatenate(schraegen) if schraegen else modell.schraegen
    modell.oberkante = hoechster if hat_hoehe else 0.0

    # Von den übrigen Bauteilen kann nur etwas ändern, was über den Umriss hinausragt.
    umriss = vereinige(alle)
    vorstehend: dict = {}
    if uebrige:
        formen = np.array([g for _, _, g, _ in uebrige], dtype=object)
        zone = {weit: umriss.buffer(weit, join_style="mitre") for weit in (UEBERSTAND, UEBERSTAND_OEFFNUNG)}
        for z in zone.values():
            shapely.prepare(z)
        drin = shapely.covered_by(formen, zone[UEBERSTAND])
        for (art, name, g, geschoss), innen in zip(uebrige, drin):
            if innen or g.difference(zone[UEBERSTAND_OEFFNUNG if art == "oeffnung" else UEBERSTAND]).area <= 0.01:
                continue
            art = "andere" if art == "oeffnung" else art
            modell.uebergangen.append(Uebergangen(art, name, g))
            if art == "andere" and geschoss is not None:
                vorstehend.setdefault(geschoss.id(), []).append(g)

    lokal = []
    for i, s in enumerate(geschosse):
        form = vereinige(je_geschoss[s.id()])
        lokal.append(Geschoss(s.Name or f"Geschoss {i + 1}", hoehen[s.id()], form, oberirdisch[s.id()],
                              hoehen[geschosse[i + 1].id()] if i + 1 < len(geschosse) else None, form,
                              vereinige(durchgehend[s.id()]), vereinige(vorstehend.get(s.id(), []))))
    ober = [g for g in lokal if g.oberirdisch]
    for s in _zwischendecken(ober_ids, hoehen, je_geschoss, gezaehlt, platten, modell.schraegen, modell.oberkante):
        modell.zweifel.append((GESCHOSSREGELN, f"Geschoss '{s.Name}' enthält Decken auf mehreren Höhen; "
                                               "wahrscheinlich fehlt im Modell ein Geschoss (IfcBuildingStorey)."))
    for i, g in enumerate(ober):
        naechste = ober[i + 1].hoehe if i + 1 < len(ober) else modell.oberkante
        if g.umriss.is_empty and naechste - g.hoehe >= 2.0:
            modell.zweifel.append((GESCHOSSREGELN, f"Geschoss '{g.name}' enthält keine Wände oder Decken."))
    if len({round(g.hoehe, 2) for g in ober}) != len(ober) or len(gebaeude_mit_bauteilen) > 1:
        modell.zweifel.append((GESCHOSSREGELN, "Mehrere Gebäude oder Geschosse auf gleicher Höhe: "
                                               "Geschosszählung nicht eindeutig."))
    if not ober:
        modell.zweifel.append((GESCHOSSREGELN, "Das Modell hat keine oberirdischen Geschosse (IfcBuildingStorey)."))

    if lage is None:
        modell.geschosse, modell.umriss = lokal, umriss
        modell.bauteile = bauteile_roh
        return modell
    s, c, si, ost, nord, hoehe = lage
    matrix = [s * c, -s * si, s * si, s * c, ost, nord]

    def nach_karte(g):
        return g if g.is_empty else affine_transform(g, matrix)

    modell.georeferenziert = True
    modell.lage = lage
    modell.bauteile = [(guid, nach_karte(g)) for guid, g in bauteile_roh]
    modell.geschosse = [replace(g, umriss=nach_karte(g.umriss), durchgehend=nach_karte(g.durchgehend),
                                daneben=nach_karte(g.daneben)) for g in lokal]
    modell.uebergangen = [replace(u, grundriss=nach_karte(u.grundriss)) for u in modell.uebergangen]
    modell.umriss = nach_karte(umriss)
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
