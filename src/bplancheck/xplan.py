"""XPlanGML (5.2 bis 6.0) lesen. Versionsunabhaengig über lokale Elementnamen."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date

from lxml import etree
from shapely import make_valid, union_all
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

PFEILHOEHE = 0.005  # m, größte Abweichung beim Aufloesen von Bögen (Vorgabe: höchstens 0,01)

ZAHLEN = ("GRZ", "GRZmin", "GRZmax", "GFZ", "GFZmin", "GFZmax", "GR", "GRmin", "GRmax",
          "GF", "GFmin", "GFmax")
GESCHOSSE = ("Z", "Zzwingend", "Zmin", "Zmax")
# Fassungen der BauNVO (Inkrafttreten)
FASSUNGEN = (date(1962, 8, 1), date(1969, 1, 1), date(1977, 10, 1), date(1990, 1, 27),
             date(2017, 5, 13), date(2023, 7, 7))


class PlanFehler(Exception):
    """Plan kann nicht gelesen werden."""


@dataclass
class Flaeche:
    id: str
    geometrie: BaseGeometry
    werte: dict
    handwerte: set = field(default_factory=set)  # Werte, die über --festsetzungen ergänzt wurden


@dataclass
class Plan:
    name: str = ""
    crs: str | None = None
    geltungsbereich: BaseGeometry | None = None
    baugebiete: list = field(default_factory=list)
    uebf: list = field(default_factory=list)
    baulinien: list = field(default_factory=list)
    baunvo_datum: date | None = None
    baunvo_ist_annahme: bool = True
    warnungen: list = field(default_factory=list)
    fehler: list = field(default_factory=list)  # relevante, nicht lesbare Objekte


def normiere_crs(text: str | None) -> str | None:
    if not text:
        return None
    t = text.strip()
    m = re.search(r"EPSG\D*?(?:\d+(?:\.\d+)*[:/]+)?(\d{4,6})\s*$", t, re.I)
    return f"EPSG:{m.group(1)}" if m else t


def _name(el) -> str:
    return etree.QName(el).localname


def _kinder(el, *namen):
    return [k for k in el if isinstance(k.tag, str) and (not namen or _name(k) in namen)]


def _gml_id(el) -> str:
    for k, v in el.attrib.items():
        if k == "id" or k.endswith("}id"):
            return v
    return ""


class _Geometrie:
    """Liest GML-Geometrien und merkt sich die verwendeten Bezugssysteme."""

    def __init__(self):
        self.crs: set = set()

    def punkte(self, el):
        dim = None
        for e in [el, *el.iterancestors()]:
            if e.get("srsDimension"):
                dim = int(e.get("srsDimension"))
                break
        dim = dim or 2
        werte = []
        for k in el.iter():
            if isinstance(k.tag, str) and _name(k) in ("posList", "pos"):
                zahlen = [float(z) for z in (k.text or "").split()]
                d = int(k.get("srsDimension") or dim)
                if len(zahlen) % d or not all(map(math.isfinite, zahlen)):
                    raise ValueError("Koordinatenliste ist unvollständig")
                werte += [(zahlen[i], zahlen[i + 1]) for i in range(0, len(zahlen), d)]
        if not werte:
            raise ValueError("Geometrie ohne Koordinaten (Verweise werden nicht unterstützt)")
        return werte

    def kurve(self, el) -> list:
        n = _name(el)
        if n in ("LineString", "LineStringSegment", "LinearRing"):
            return self.punkte(el)
        if n in ("Arc", "ArcString"):
            p = self.punkte(el)
            if len(p) < 3 or len(p) % 2 == 0:
                raise ValueError("Bogen braucht drei Punkte")
            aus = [p[0]]
            for i in range(0, len(p) - 2, 2):
                aus += bogen(*p[i:i + 3])[1:]
            return aus
        if n in ("Curve", "Ring", "CompositeCurve", "segments", "curveMember", "OrientableCurve", "baseCurve"):
            aus: list = []
            teile = _kinder(el)
            if not teile:
                raise ValueError("leere oder verwiesene Kurve")
            for k in teile:
                teil = self.kurve(k)
                if aus and math.dist(aus[-1], teil[0]) > 0.05:
                    raise ValueError("Kurvensegmente schließen nicht an")
                aus += teil[1:] if aus else teil
            return aus
        raise ValueError(f"nicht unterstuetzte Geometrie {n}")

    def lies(self, el) -> list:
        """Liste von Polygonen bzw. Linien unterhalb eines Geometrieelements."""
        if el.get("srsName"):
            self.crs.add(normiere_crs(el.get("srsName")))
        n = _name(el)
        if n in ("Polygon", "PolygonPatch"):
            aussen, innen = None, []
            for k in _kinder(el, "exterior", "interior"):
                for ring in _kinder(k):
                    if _name(k) == "exterior":
                        aussen = self.kurve(ring)
                    else:
                        innen.append(self.kurve(ring))
            if aussen is None or len(aussen) < 4:
                raise ValueError("Fläche ohne gueltigen Aussenring")
            return [Polygon(aussen, innen)]
        if n in ("LineString", "Curve", "CompositeCurve"):
            return [LineString(self.kurve(el))]
        if n in ("MultiSurface", "MultiCurve", "Surface", "surfaceMember", "surfaceMembers",
                 "curveMember", "curveMembers", "patches", "CompositeSurface"):
            aus = [g for k in _kinder(el) for g in self.lies(k)]
            if not aus:
                raise ValueError("leere oder verwiesene Geometrie")
            return aus
        raise ValueError(f"nicht unterstuetzte Geometrie {n}")


def bogen(a, b, c) -> list:
    """Kreisbogen durch drei Punkte als Stuetzpunkte mit höchstens PFEILHOEHE Abweichung."""
    # relativ zu a rechnen, sonst gehen bei UTM-Werten Stellen verloren
    bx, by, cx, cy = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
    if math.hypot(cx, cy) < 1e-6:  # Vollkreis: b liegt gegenueber
        mx, my, richtung = bx / 2, by / 2, 1.0
        voll = True
    else:
        d = 2 * (bx * cy - by * cx)
        if abs(d) < 1e-9 * max(1.0, cx * cx + cy * cy):
            return [a, b, c]
        mx = (cy * (bx * bx + by * by) - by * (cx * cx + cy * cy)) / d
        my = (bx * (cx * cx + cy * cy) - cx * (bx * bx + by * by)) / d
        richtung = 1.0 if d > 0 else -1.0
        voll = False
    r = math.hypot(mx, my)
    w0 = math.atan2(-my, -mx)
    weite = 2 * math.pi if voll else (richtung * (math.atan2(cy - my, cx - mx) - w0)) % (2 * math.pi)
    schritt = 2 * math.acos(max(-1.0, 1 - PFEILHOEHE / r)) if r > PFEILHOEHE else math.pi / 4
    n = max(2, math.ceil(weite / min(schritt, math.pi / 8)))
    innen = [(a[0] + mx + r * math.cos(w0 + richtung * weite * i / n),
              a[1] + my + r * math.sin(w0 + richtung * weite * i / n)) for i in range(1, n)]
    return [a, *innen, c]


def _flaeche(leser, el, warnungen, gid):
    teile = leser.lies(el)
    if not all(isinstance(t, Polygon) for t in teile):
        raise ValueError("Fläche erwartet")
    gueltig = []
    for t in teile:
        if not t.is_valid:
            neu = make_valid(t)
            polys = [g for g in getattr(neu, "geoms", [neu]) if g.geom_type in ("Polygon", "MultiPolygon")]
            neu = union_all(polys)
            if abs(neu.area - t.area) > 0.5:
                raise ValueError("Fläche ist ungültig (z. B. Selbstüberschneidung)")
            warnungen.append(f"Geometrie {gid} war ungültig und wurde repariert.")
            t = neu
        gueltig.append(t)
    g = union_all(gueltig) if len(gueltig) > 1 else gueltig[0]
    if g.is_empty or not isinstance(g, (Polygon, MultiPolygon)) or g.area <= 0:
        raise ValueError("Fläche ist leer")
    return g


def _werte(el, warnungen, fehler) -> dict:
    werte: dict = {}
    for k in _kinder(el):
        n, text = _name(k), (k.text or "").strip()
        if n in ZAHLEN or n in GESCHOSSE:
            try:
                z = float(text)
                if not math.isfinite(z) or z < 0 or (n in GESCHOSSE and z != int(z)):
                    raise ValueError
                werte[n] = int(z) if n in GESCHOSSE else z
            except ValueError:
                fehler.append(f"Wert {n} in {_gml_id(el)} ist nicht lesbar.")
        elif n == "besondereArtDerBaulNutzung":
            werte[n] = text
        elif n == "hoehenangabe":
            for angabe in _kinder(k):
                d: dict = {}
                for f in _kinder(angabe):
                    t = (f.text or "").strip()
                    if _name(f) in ("h", "hMin", "hMax", "hZwingend"):
                        try:
                            d[_name(f)] = float(t)
                            if not math.isfinite(d[_name(f)]):
                                raise ValueError
                        except ValueError:
                            fehler.append(f"Höhenangabe in {_gml_id(el)} ist nicht lesbar.")
                    else:
                        d[_name(f)] = t
                werte.setdefault("hoehen", []).append(d)
    return werte


def _datum(text: str):
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    try:
        if m:
            return date(*map(int, m.groups()))
        m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text)
        if m:
            return date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        return None
    m = re.search(r"\b(19[6-9]\d|20\d\d)\b", text)
    return date(int(m[1]), 1, 1) if m else None


def _baum(pfad):
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False,
                             dtd_validation=False, huge_tree=False)
    try:
        with open(pfad, "rb") as f:
            baum = etree.parse(f, parser)
    except OSError as e:
        raise PlanFehler(f"Plan kann nicht geöffnet werden: {pfad} ({e.strerror or 'Lesefehler'})") from None
    except etree.XMLSyntaxError as e:
        raise PlanFehler(f"Plan ist kein gültiges XML: {pfad} (Zeile {e.lineno})") from None
    if baum.docinfo.doctype or baum.docinfo.internalDTD is not None:
        raise PlanFehler(f"Plan enthält eine DTD (DOCTYPE) und wird aus Sicherheitsgründen abgelehnt: {pfad}")
    return baum.getroot()


def lies_plan(pfad) -> Plan:
    wurzel = _baum(pfad)
    plan, leser = Plan(), _Geometrie()
    daten, texte, verordnung, plaene, bereiche = [], [], [], [], []
    for el in wurzel.iter():
        if not isinstance(el.tag, str):
            continue
        n = _name(el)
        if n == "versionBauNVODatum":
            daten.append(_datum(el.text or ""))
        elif n in ("BauNVOText", "versionBauNVOText"):
            texte.append(_datum(el.text or ""))
        elif n == "rechtsverordnungsDatum":
            verordnung.append(_datum(el.text or ""))
        art = {"BP_UeberbaubareGrundstuecksFlaeche": "uebf", "BP_BaugebietsTeilFlaeche": "bg",
               "BP_BauLinie": "linie", "BP_Plan": "plan", "BP_Bereich": "bereich"}.get(n)
        if not art:
            continue
        gid = _gml_id(el)
        if art == "plan":
            namen = _kinder(el, "name")
            plan.name = (namen[0].text or "").strip() if namen else ""
        tags = {"plan": "raeumlicherGeltungsbereich", "bereich": "geltungsbereich"}
        pos = _kinder(el, tags.get(art, "position"))
        try:
            if not pos or not _kinder(pos[0]):
                if art == "bereich":
                    continue
                raise ValueError("ohne Geometrie")
            geo = _kinder(pos[0])[0]
            if art == "linie":
                teile = leser.lies(geo)
                if not all(isinstance(t, LineString) for t in teile):
                    raise ValueError("Linie erwartet")
                g = teile[0] if len(teile) == 1 else MultiLineString(teile)
                plan.baulinien.append(Flaeche(gid, g, {}))
                continue
            g = _flaeche(leser, geo, plan.warnungen, gid)
        except (ValueError, IndexError, RecursionError) as e:
            plan.fehler.append(f"{n} {gid} nicht lesbar: {e}")
            continue
        if art == "plan":
            plaene.append(g)
        elif art == "bereich":
            bereiche.append(g)
        else:
            ziel = plan.uebf if art == "uebf" else plan.baugebiete
            ziel.append(Flaeche(gid, g, _werte(el, plan.warnungen, plan.fehler)))
    if len(plaene) > 1:
        plan.fehler.append("Die Datei enthält mehrere Bebauungsplaene.")
    gebiete = plaene or bereiche
    if gebiete:
        plan.geltungsbereich = union_all(gebiete)
    if not (plan.uebf or plan.baugebiete or plan.baulinien or gebiete):
        raise PlanFehler(f"Keine Bebauungsplan-Inhalte gefunden: {pfad}")
    if len(leser.crs) == 1:
        plan.crs = next(iter(leser.crs))
    elif len(leser.crs) > 1:
        plan.fehler.append("Der Plan mischt mehrere Koordinatenbezugssysteme: " + ", ".join(sorted(leser.crs)))

    # BauNVO-Fassung; bei Widerspruch gilt die aelteste (strengste) Angabe
    ausdruecklich = [d for d in daten if d] or [d for d in texte if d]
    if ausdruecklich:
        plan.baunvo_datum, plan.baunvo_ist_annahme = min(ausdruecklich), False
    else:
        vo = [d for d in verordnung if d]
        if vo:
            passend = [f for f in FASSUNGEN if f <= min(vo)]
            plan.baunvo_datum = passend[-1] if passend else None
        if plan.baunvo_datum:
            plan.warnungen.append(f"BauNVO-Fassung nicht angegeben; Annahme: Fassung vom {plan.baunvo_datum:%d.%m.%Y} "
                                  "nach dem Datum der Rechtsverordnung.")
        else:
            plan.warnungen.append("BauNVO-Fassung unbekannt.")
    plan.warnungen += plan.fehler
    return plan
