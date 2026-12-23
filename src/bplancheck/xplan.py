"""XPlanGML (5.2 bis 6.0) lesen. Versionsunabhaengig über lokale Elementnamen."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date

from lxml import etree
from shapely import make_valid, union_all
from shapely.geometry import LineString, MultiLineString, MultiPoint, MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry

PFEILHOEHE = 0.005  # m, größte Abweichung beim Aufloesen von Bögen (Vorgabe: höchstens 0,01)

ZAHLEN = ("GRZ", "GRZmin", "GRZmax", "GFZ", "GFZmin", "GFZmax", "GR", "GRmin", "GRmax",
          "GF", "GFmin", "GFmax")
GESCHOSSE = ("Z", "Zzwingend", "Zmin", "Zmax")
# Zulassen von mehr als dem Höchstwert, wird nur zum Einordnen eines Verstoßes gelesen
AUSNAHMEN = ("GRZ_Ausn", "GR_Ausn", "GFZ_Ausn", "GF_Ausn", "Z_Ausn", "Z_Staffel", "Z_Dach")
ALLE_REGELN = ("baugrenze", "baulinie", "grz", "gfz", "vollgeschosse", "gebaeudehoehe")
# Fassungen der BauNVO (Inkrafttreten)
FASSUNGEN = (date(1962, 8, 1), date(1969, 1, 1), date(1977, 10, 1), date(1990, 1, 27),
             date(2017, 5, 13), date(2023, 7, 7))


# Angaben an Baugebiet und überbaubarer Fläche, die keine eigene Festsetzung zu Maß oder Lage sind (Verweise,
# Beschriftung) oder schon an anderer Stelle stehen (Nutzungsart: README). Alles andere wird als "nicht ausgewertet"
# genannt, auch Angaben, die dieses Programm nicht kennt.
OHNE_MASS = {
    "uuid", "text", "gliederung1", "gliederung2", "aufschrift", "ebene", "rechtsstand", "rechtscharakter",
    "gesetzlicheGrundlage", "gehoertZuBereich", "wirdDargestelltDurch", "externeReferenz", "refBegruendungInhalt",
    "refTextInhalt", "abweichungText", "baugrenze", "baulinie", "position", "flaechenschluss", "boundedBy", "name",
    "description", "descriptionReference", "identifier", "metaDataProperty", "location", "nordwinkel", "istAusgleich",
    "startBedingung", "endeBedingung", "geschossMin", "geschossMax", "hoehenangabe", "allgArtDerBaulNutzung",
    "besondereArtDerBaulNutzung", "sondernutzung", "detaillierteArtDerBaulNutzung", "detaillierteSondernutzung",
    "nutzungText", "zugunstenVon", "laermkontingent", "laermkontingentGebiet", "zusatzkontingent",
    "zusatzkontingentFlaeche", "richtungssektorGrenze", "wirdAusgeglichenDurchFlaeche", "wirdAusgeglichenDurchABE",
    "wirdAusgeglichenDurchSPEMassnahme", "wirdAusgeglichenDurchSPEFlaeche", "wirdAusgeglichenDurchMassnahme"}
_GRENZE = {"1000": "verboten", "2000": "erlaubt", "3000": "vorgeschrieben"}
# Codes aus dem Schema 6.0 in Worten
ANZEIGE = {
    "bauweise": {"1000": "offen", "2000": "geschlossen", "3000": "abweichend"},
    "bebauungsArt": {"1000": "nur Einzelhäuser", "2000": "nur Doppelhäuser", "3000": "nur Hausgruppen",
                     "4000": "nur Einzel- oder Doppelhäuser", "5000": "nur Einzelhäuser oder Hausgruppen",
                     "6000": "nur Doppelhäuser oder Hausgruppen", "7000": "nur Reihenhäuser"},
    "dachform": {"1000": "Flachdach", "2100": "Pultdach", "2200": "versetztes Pultdach", "3000": "kein Flachdach",
                 "3100": "Satteldach", "3200": "Walmdach", "3300": "Krüppelwalmdach", "3400": "Mansarddach",
                 "3500": "Zeltdach", "3600": "Kegeldach", "3700": "Kuppeldach", "3800": "Sheddach",
                 "3900": "Bogendach", "4000": "Turmdach", "4100": "Tonnendach", "5000": "gemischt"},
    "bebauungVordereGrenze": _GRENZE, "bebauungRueckwaertigeGrenze": _GRENZE, "bebauungSeitlicheGrenze": _GRENZE}
NAMEN = {"bauweise": "Bauweise", "bebauungsArt": "Hausform", "dachform": "Dachform", "dachgestaltung": "Dach",
         "DN": "Dachneigung höchstens", "DNmin": "Dachneigung mindestens", "DNmax": "Dachneigung höchstens",
         "DNzwingend": "Dachneigung zwingend", "FR": "Firstrichtung", "MZspezial": "besondere Maßzahlen",
         "bebauungVordereGrenze": "Bebauung der vorderen Grenze", "MaxZahlWohnungen": "Wohnungen höchstens",
         "bebauungRueckwaertigeGrenze": "Bebauung der hinteren Grenze",
         "bebauungSeitlicheGrenze": "Bebauung der seitlichen Grenze"}
# Maß der baulichen Nutzung ohne eigene Regel: steht im Gesamturteil
MASS_OHNE_REGEL = ("BMZ", "BMZ_Ausn", "BM", "BM_Ausn", "ZU", "ZUmin", "ZUmax", "ZUzwingend", "ZU_Ausn", "MZspezial")
ARTEN = {
    "BP_UeberbaubareGrundstuecksFlaeche": "Überbaubare Fläche", "BP_BaugebietsTeilFlaeche": "Baugebiet",
    "BP_BauLinie": "Baulinie", "BP_BauGrenze": "Baugrenze", "BP_HoehenMass": "Höhenmaß",
    "BP_NichtUeberbaubareGrundstuecksflaeche": "Nicht überbaubare Grundstücksfläche",
    "BP_FreiFlaeche": "Von Bebauung freizuhaltende Fläche",
    "BP_AbweichungVonBaugrenze": "Abweichung von der Baugrenze",
    "BP_AbweichungVonUeberbaubarerGrundstuecksFlaeche": "Abweichung von der überbaubaren Fläche",
    "BP_BesondererNutzungszweckFlaeche": "Fläche mit besonderem Nutzungszweck",
    "BP_GemeinbedarfsFlaeche": "Gemeinbedarfsfläche", "BP_SpielSportanlagenFlaeche": "Spiel- und Sportanlage",
    "BP_GruenFlaeche": "Grünfläche", "BP_VerEntsorgung": "Ver- und Entsorgung",
    "BP_NebenanlagenFlaeche": "Fläche für Nebenanlagen", "BP_GemeinschaftsanlagenFlaeche": "Gemeinschaftsanlage",
    "BP_NebenanlagenAusschlussFlaeche": "Fläche ohne Nebenanlagen", "BP_Wegerecht": "Wegerecht",
    "BP_StrassenVerkehrsFlaeche": "Straßenverkehrsfläche", "SO_Strassenverkehr": "Straßenverkehrsfläche",
    "BP_StrassenbegrenzungsLinie": "Straßenbegrenzungslinie", "BP_Veraenderungssperre": "Veränderungssperre",
    "BP_TextAbschnittFlaeche": "Fläche mit Textfestsetzung", "BP_TextlicheFestsetzungsFlaeche":
    "Fläche mit Textfestsetzung", "BP_KennzeichnungsFlaeche": "Gekennzeichnete Fläche",
    "BP_AnpflanzungBindungErhaltung": "Anpflanzung oder Erhaltung", "BP_Immissionsschutz": "Immissionsschutz",
    "BP_SchutzPflegeEntwicklungsFlaeche": "Fläche für Naturschutz", "BP_NutzungsartenGrenze": "Nutzungsgrenze",
    "BP_AbstandsFlaeche": "Abstandsfläche", "BP_AbstandsMass": "Abstandsmaß",
    "BP_GebaeudeFlaeche": "Vorhandenes Gebäude", "BP_Sichtflaeche": "Sichtfläche",
    "BP_GemeinschaftsanlagenZuordnung": "Zuordnung zu Gemeinschaftsanlagen",
    "BP_VerkehrsflaecheBesondererZweckbestimmung": "Besondere Verkehrsfläche",
    "BP_ZentralerVersorgungsbereich": "Zentraler Versorgungsbereich",
    "BP_UnverbindlicheVormerkung": "Unverbindliche Vormerkung", "SO_Schienenverkehrsrecht": "Bahnanlage"}
# BP_Rechtsstand (Schema 6.0)
IM_VERFAHREN = ("1000", "2000", "2100", "2200", "2250", "2300", "2400")
TEILWEISE_WEG = ("4500", "45000", "45001")
AUSSER_KRAFT = ("5000", "50000", "50001")


class PlanFehler(Exception):
    """Plan kann nicht gelesen werden."""


@dataclass
class Flaeche:
    id: str
    geometrie: BaseGeometry | None
    werte: dict
    handwerte: set = field(default_factory=set)  # Werte, die über --festsetzungen ergänzt wurden
    art: str = ""                                # Elementname im Plan
    verbindlich: bool = True                     # False: Hinweis, Kennzeichnung, nachrichtliche Übernahme
    vorbehalte: list = field(default_factory=list)   # (Regeln, Grund): die Festsetzung gilt hier nicht sicher
    geschoss_min: int | None = None              # Festsetzung gilt nur für diese Geschosse
    geschoss_max: int | None = None
    weitere: dict = field(default_factory=dict)  # festgesetzt, aber nicht ausgewertet: Name -> Wert
    text: str = ""

    @property
    def titel(self) -> str:
        name = ARTEN.get(self.art, self.art.partition("_")[2] or "Fläche")
        return f"{name} {self.id}".rstrip()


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
    ungueltig: str | None = None                # Plan gilt nicht mehr: Grund
    zweifel: list = field(default_factory=list)  # (betroffene Regeln, Grund)
    vorbehalte: list = field(default_factory=list)  # Kurztexte für das Gesamturteil
    bezugshoehe: float | None = None            # m NHN, für Höhen relativ zur Bezugshöhe des Plans
    weitere: list = field(default_factory=list)  # alle übrigen Planinhalte mit Lage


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
        if n == "Point":
            return [Point(self.punkte(el)[0])]
        if n in ("MultiSurface", "MultiCurve", "MultiPoint", "Surface", "surfaceMember", "surfaceMembers",
                 "curveMember", "curveMembers", "pointMember", "pointMembers", "patches", "CompositeSurface"):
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


def _werte(el, fehler) -> dict:
    werte: dict = {}
    for k in _kinder(el):
        n, text = _name(k), (k.text or "").strip()
        ganz = n in GESCHOSSE or n.startswith("Z_")
        if n in ZAHLEN or n in GESCHOSSE or n in AUSNAHMEN:
            try:
                z = float(text)
                if not math.isfinite(z) or z < 0 or (ganz and z != int(z)):
                    raise ValueError
                werte[n] = int(z) if ganz else z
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


def _text(el, *namen) -> str:
    """Text des ersten so benannten Kindes, sonst leer."""
    kinder = _kinder(el, *namen)
    return (kinder[0].text or "").strip() if kinder else ""


def _belegt(el, *namen) -> bool:
    """Ist eins der Kinder wirklich ausgefüllt (Text oder Verweis) und nicht nur als leeres Element da?"""
    return any((t.text or "").strip() or any(k.endswith("}href") and v for k, v in t.attrib.items())
               for k in _kinder(el, *namen) for t in k.iter() if isinstance(t.tag, str))


def _tag(text: str):
    """Datum eines xs:date-Feldes oder None."""
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _befristung(el) -> str | None:
    """Grund, warum eine Festsetzung mit Start- oder Endebedingung heute nicht sicher gilt."""
    heute = date.today()
    for name, gilt in (("startBedingung", lambda d: d <= heute), ("endeBedingung", lambda d: d > heute)):
        for b in _kinder(el, name):
            if not _belegt(el, name):
                continue
            felder = {_name(k): (k.text or "").strip() for k in b.iter()
                      if isinstance(k.tag, str) and len(k) == 0 and (k.text or "").strip()}
            tag = _tag(felder.pop("datumAbsolut", ""))
            if felder or tag is None or not gilt(tag):
                return "gilt laut Plan nur befristet oder unter einer Bedingung"
    return None


def _ganzzahl(el, name, fehler) -> int | None:
    text = _text(el, name)
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        fehler.append(f"Wert {name} in {_gml_id(el)} ist nicht lesbar.")
        return None


def _blaetter(el) -> str:
    """Inhalt eines Elements als Text; bei verschachtelten Angaben 'Name Wert, Name Wert'."""
    teile = [(_name(k), (k.text or "").strip()) for k in el.iter() if isinstance(k.tag, str) and len(k) == 0]
    if len(el) == 0:
        wert = teile[0][1]
        return ANZEIGE.get(_name(el), {}).get(wert, wert)
    return ", ".join(f"{n} {t}" for n, t in teile if t)


def _objekt(el, geometrie, fehler) -> Flaeche:
    """Fachobjekt mit Werten und allem, was seine Geltung einschränkt (Attribute von XP_Objekt und BP_Objekt)."""
    f = Flaeche(_gml_id(el), geometrie, _werte(el, fehler), art=_name(el), text=_text(el, "text"),
                geschoss_min=_ganzzahl(el, "geschossMin", fehler), geschoss_max=_ganzzahl(el, "geschossMax", fehler))
    ebene, stand, charakter = _ganzzahl(el, "ebene", fehler), _text(el, "rechtsstand"), _text(el, "rechtscharakter")
    if ebene:
        f.vorbehalte.append((ALLE_REGELN, f"liegt laut Plan {'unter' if ebene < 0 else 'über'} der Erdoberfläche "
                                          f"(Ebene {ebene})"))
    if stand == "3000":
        f.vorbehalte.append((ALLE_REGELN, "fällt laut Plan künftig weg (Rechtsstand 3000)"))
    elif stand not in ("", "1000", "2000"):
        f.vorbehalte.append((ALLE_REGELN, f"hat einen unbekannten Rechtsstand ({stand})"))
    # 1000 heißt in allen Fassungen Festsetzung; die übrigen Codes wurden mit 6.0 neu belegt
    f.verbindlich = charakter in ("", "1000", "9998")
    if not f.verbindlich:
        f.vorbehalte.append((ALLE_REGELN, f"ist laut Plan keine Festsetzung (Rechtscharakter {charakter})"))
    grund = _befristung(el)
    if grund:
        f.vorbehalte.append((ALLE_REGELN, grund))
    for k in _kinder(el):
        n = _name(k)
        if n in ZAHLEN or n in GESCHOSSE or n in AUSNAHMEN or n in OHNE_MASS:
            continue
        wert = _blaetter(k)
        if wert:
            f.weitere[n] = f"{f.weitere[n]}; {wert}" if n in f.weitere else wert
        if n == "MZspezial" and wert:
            f.vorbehalte.append((("grz", "gfz", "vollgeschosse"), f"hat besondere Maßzahlen als Text: {wert}"))
        if n == "dachgestaltung" and next(k.iter("{*}hoehenangabe"), None) is not None:
            f.vorbehalte.append((("gebaeudehoehe",), "setzt je Dachform eine eigene Höhe fest, die vorgeht"))
    return f


def _lies_planangaben(el, plan) -> None:
    """Rechtsstand, Bezugshöhe und Änderungen des ganzen Plans."""
    stand, ende = _text(el, "rechtsstand"), _tag(_text(el, "untergangsDatum"))
    if stand in AUSSER_KRAFT or (ende and ende <= date.today()):
        wann = f"Untergang am {ende:%d.%m.%Y}" if ende else f"Rechtsstand {stand}"
        plan.ungueltig = f"Der Plan ist laut Datei nicht mehr in Kraft ({wann}); seine Festsetzungen gelten nicht."
        plan.warnungen.append(plan.ungueltig)
    elif stand in TEILWEISE_WEG:
        grund = (f"Der Plan ist laut Datei teilweise außer Kraft (Rechtsstand {stand}). Ob die Festsetzungen am "
                 "Gebäude noch gelten, steht nicht darin.")
        plan.zweifel.append((ALLE_REGELN, grund))
        plan.warnungen.append(grund)
    elif stand in IM_VERFAHREN:
        plan.vorbehalte.append("Plan noch nicht in Kraft")
        plan.warnungen.append(f"Der Plan ist laut Datei noch im Verfahren (Rechtsstand {stand}). Geprüft wurde gegen "
                              "den Entwurf, nicht gegen geltendes Recht.")
    elif stand not in ("", "3000", "4000"):
        plan.vorbehalte.append("Rechtsstand des Plans unbekannt")
        plan.warnungen.append(f"Rechtsstand {stand} des Plans ist unbekannt. Bitte prüfen, ob der Plan gilt.")
    if _belegt(el, "wurdeGeaendertVonPlan", "wurdeGeaendertVonPlanBereich"):
        namen = [t.text.strip() for t in el.iter("{*}planName") if (t.text or "").strip()
                 and any(_name(a).startswith("wurdeGeaendertVon") for a in t.iterancestors())]
        grund = ("Der Plan wurde laut Datei durch einen anderen Plan geändert"
                 f"{' (' + ', '.join(namen) + ')' if namen else ''}. Dessen Festsetzungen sind nicht berücksichtigt.")
        plan.zweifel.append((ALLE_REGELN, grund))
        plan.warnungen.append(grund)
    # bis Version 5.4 ein Ja/Nein-Feld, ab 6.0 ein Objekt mit Daten
    if _belegt(el, "veraenderungssperre") and _text(el, "veraenderungssperre") not in ("false", "0"):
        plan.vorbehalte.append("Veränderungssperre")
        plan.warnungen.append("Für den Plan ist eine Veränderungssperre angegeben. Sie wird nicht ausgewertet.")
    hoehe = _text(el, "bezugshoehe")
    if hoehe:
        try:
            plan.bezugshoehe = float(hoehe)
        except ValueError:
            plan.warnungen.append("Die Bezugshöhe des Plans ist nicht lesbar.")


def _weiteres(el, crs, warnungen) -> Flaeche:
    """Übriger Planinhalt. Ohne lesbare Lage bleibt die Geometrie leer, der Plan bleibt trotzdem prüfbar."""
    leser, g = _Geometrie(), None
    try:
        teile = leser.lies(_kinder(_kinder(el, "position")[0])[0])
        art = {Polygon: lambda t: union_all([make_valid(x) for x in t]), LineString: MultiLineString,
               Point: MultiPoint}[type(teile[0])]
        g = art(teile) if leser.crs <= {crs} else None
    except (ValueError, IndexError, KeyError, TypeError, RecursionError):
        g = None
    return _objekt(el, g, warnungen)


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
    daten, texte, verordnung, plaene, bereiche, uebrige = [], [], [], [], [], []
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
            if n.startswith(("BP_", "SO_")) and _kinder(el, "position"):
                uebrige.append(el)
            continue
        gid = _gml_id(el)
        if art == "plan":
            plan.name = _text(el, "name")
            _lies_planangaben(el, plan)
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
                plan.baulinien.append(_objekt(el, g, plan.fehler))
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
            ziel.append(_objekt(el, g, plan.fehler))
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
    plan.weitere = [_weiteres(el, plan.crs, plan.warnungen) for el in uebrige]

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
