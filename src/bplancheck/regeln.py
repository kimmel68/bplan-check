"""Die sechs Prüfregeln. Im Zweifel immer 'nicht_pruefbar' mit Grund."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import substring

from .grundstueck import Grundstueck
from .ifcmodell import flaeche_unter_schraege, vereinige
from .xplan import MASS_OHNE_REGEL, NAMEN

ERFUELLT, VERLETZT, OFFEN = "erfuellt", "verletzt", "nicht_pruefbar"
REGELN = ("baugrenze", "baulinie", "grz", "gfz", "vollgeschosse", "gebaeudehoehe")
ETRS89 = {"EPSG:25831", "EPSG:25832", "EPSG:25833", "EPSG:4647", "EPSG:5650"}
TEXTHINWEIS = "Textliche Festsetzungen (Ausnahmen, Abweichungen) werden nicht ausgewertet."
INNENHOF = "Der Umriss hat Innenhöfe oder Lücken; ob sie zur Fläche zählen, ist unklar."
EPS_REL = 1e-6   # nur Rechenungenauigkeit
EPS_H = 0.001    # m
ABSOLUT = (1000, 1100, 1200)  # Höhenbezug NHN oder NN
# Bezug relativer Höhen, den nur die Bezugshöhe des Plans oder die Option bezugshoehe liefern kann
RELATIV = {2500: "Oberkante des Gehwegs", 3000: "Bezugshöhe des Plans", 3500: "Straßenmitte",
           4000: "Fußboden im Erdgeschoss"}
KEINE_GEBAEUDEHOEHE = ("3500", "4000", "4500", "5500", "6600")  # lichte Höhe, Sockel, Fußboden, Unterkante, Gelände


@dataclass
class Optionen:
    gelaendehoehe: float | None = None
    vollgeschosse: int | None = None
    vollgeschoss_hoehe: float = 2.30
    vollgeschoss_anteil: float = 2 / 3
    bezugshoehe: float | None = None


@dataclass
class Ergebnis:
    regel: str
    status: str
    ist: float | None = None
    soll: object = None
    einheit: str = ""
    rechenweg: str = ""
    hinweise: list = field(default_factory=list)
    geometrie: BaseGeometry | None = None


def _offen(regel, grund, **kw):
    hinweise = [grund, *kw.pop("hinweise", [])]
    return Ergebnis(regel, OFFEN, rechenweg=kw.pop("rechenweg", grund), hinweise=hinweise, **kw)


def _schlechtester(stati):
    return VERLETZT if VERLETZT in stati else OFFEN if OFFEN in stati or not stati else ERFUELLT


def _ueber(ist, soll):
    return ist > soll * (1 + EPS_REL) + 1e-9


def _unter(ist, soll):
    return ist < soll * (1 - EPS_REL) - 1e-9


def _transformiert(g, von, nach):
    t = Transformer.from_crs(von, nach, always_xy=True)
    return shapely.transform(g, lambda xy: np.column_stack(t.transform(xy[:, 0], xy[:, 1])))


def _aufzaehlung(teile, grenze=None) -> str:
    """'Dach „Walmdach“ (IfcRoof) 60.00 m²' für höchstens drei Bauteile; grenze: gemessen wird nur der Teil draußen."""
    flaechen = [(u.name, (u.grundriss.difference(grenze) if grenze is not None else u.grundriss).area) for u in teile]
    flaechen.sort(key=lambda t: -t[1])
    text = ", ".join(f"{name} {flaeche:.2f} m²" for name, flaeche in flaechen[:3])
    return text + (f" und {len(flaechen) - 3} weitere" if len(flaechen) > 3 else "")


class _Lage:
    """Gemeinsame Daten aller Regeln."""

    def __init__(self, plan, modell, grundstueck, optionen):
        self.plan, self.modell, self.grundstueck, self.opt = plan, modell, grundstueck, optionen
        self.umriss = modell.umriss
        self.uebf = self._geltend(plan.uebf)
        self.baugebiete = self._geltend(plan.baugebiete)
        self.uebf_getroffen = [u for u in self.uebf if u.geometrie.intersection(self.umriss).area > 0.05]
        self.benutzt: dict = {}   # Regel -> Vorbehalte der Festsetzungen, die sie verwendet
        self.gruende: dict = {}   # Regel -> warum sie nicht erfüllt heißen darf
        self.hinweise: dict = {}  # Regel -> was am Ergebnis nichts ändert, aber genannt werden muss
        self.oberirdisch = sorted((g for g in modell.geschosse if g.oberirdisch), key=lambda g: g.hoehe)

    # Ein Planinhalt mit Vorbehalt (fällt weg, liegt unter der Erde, ist nur ein Hinweis) wird fallen gelassen, wenn
    # unter dem Gebäude ein gleichartiger ohne Vorbehalt liegt. Sonst bleibt er und macht die Regel nicht prüfbar.
    def _ueberfluessig(self, flaechen):
        aus = []
        for f in flaechen:
            if not self._ganz_bedingt(f) or f.geometrie.intersection(self.umriss).area <= 0.05:
                continue
            sicher = [o.geometrie for o in flaechen if o.art == f.art and not self._ganz_bedingt(o)]
            if sicher and self.umriss.intersection(f.geometrie).difference(
                    shapely.union_all(sicher).buffer(0.02)).area <= 0.01:
                aus.append(f)
        return aus

    def _geltend(self, flaechen):
        weg = {id(f) for f in self._ueberfluessig(flaechen)}
        return [f for f in flaechen if id(f) not in weg]

    @staticmethod
    def _ganz_bedingt(f):
        return any(len(regeln) == len(REGELN) for regeln, _ in f.vorbehalte)

    def vorbehalt(self, f, regel):
        """Gründe, warum die Werte dieses Planinhalts für die Regel nicht sicher gelten."""
        return [f"{f.titel} {grund}." for regeln, grund in f.vorbehalte if regel in regeln]

    def nur_teilweise(self, f, regel):
        """Gründe, warum eine Baugrenze oder Baulinie nicht für das ganze Gebäude gilt."""
        aus = self.vorbehalt(f, regel)
        n = sum(1 for g in self.oberirdisch if g.umriss.area > 0.5)
        if (f.geschoss_min or 1) > 1 or (f.geschoss_max is not None and f.geschoss_max < n):
            von, bis = f.geschoss_min, f.geschoss_max
            bereich = f"ab Geschoss {von}" if bis is None else f"bis Geschoss {bis}" if von is None else \
                f"für Geschoss {von}" if von == bis else f"für Geschoss {von} bis {bis}"
            aus.append(f"{f.titel} gilt nur {bereich}, das Modell hat {n} oberirdische Geschosse.")
        # Eine Höhenangabe ohne Bezugspunkt begrenzt nach dem Schema die Festsetzung selbst.
        for a in f.werte.get("hoehen", []) if "hoehen" not in f.handwerte else []:
            if not a.get("bezugspunkt") and not a.get("abweichenderBezugspunkt") \
                    and _hoehe(self, {**a, "bezugspunkt": "3000"}, self.modell.oberkante)[0] != ERFUELLT:
                aus.append(f"{f.titel} hat eine Höhenangabe ohne Bezugspunkt und gilt damit nur bis zu dieser Höhe.")
        return aus

    @staticmethod
    def merke(ziel, regel, text):
        if text not in ziel.setdefault(regel, []):
            ziel[regel].append(text)

    def bg_unter(self, geo):
        return [b for b in self.baugebiete if b.geometrie.intersection(geo).area > 0.05]

    @staticmethod
    def quelle(uebf, bg, familie):
        """Planinhalt, dessen Werte gelten: überbaubare Fläche geht vor Baugebiet."""
        return next((q for q in (uebf, bg) if q is not None and any(k in q.werte for k in familie)), None)

    def werte(self, uebf, bg, familie):
        quelle = self.quelle(uebf, bg, familie)
        return {k: quelle.werte[k] for k in familie if k in quelle.werte} if quelle is not None else {}

    def nutze(self, regel, *quellen):
        """Merkt die Vorbehalte der Festsetzungen, auf die sich eine Regel stützt."""
        ziel = self.benutzt.setdefault(regel, [])
        ziel += [g for q in quellen if q is not None for g in self.vorbehalt(q, regel) if g not in ziel]

    def stuecke(self):
        """Gebäudeteile mit zugehoeriger UeGF und Baugebiet: (Fläche, uebf, bg)."""
        aus = []
        rest = self.umriss
        for u in [*self.uebf_getroffen, None]:
            teil = rest if u is None else self.umriss.intersection(u.geometrie)
            if u is not None:
                rest = rest.difference(u.geometrie)
            if teil.area <= 0.05:
                continue
            offen = teil
            for b in self.bg_unter(teil):
                aus.append((teil.intersection(b.geometrie), u, b))
                offen = offen.difference(b.geometrie)
            if offen.area > 0.5:
                aus.append((offen, u, None))
        return aus

    def stuecke_mit(self, familie):
        """Wie stuecke(); ein vorspringender Teil ohne eigenen Wert wird an den getroffenen UeGF gemessen."""
        aus = []
        for flaeche, u, b in self.stuecke():
            if u is None and not self.werte(u, b, familie) and self.uebf_getroffen:
                aus += [(flaeche, v, b) for v in self.uebf_getroffen]
            else:
                aus.append((flaeche, u, b))
        return aus


def _nicht_mitgezaehlt(teile, flaeche):
    """Sätze zu den nicht mitgezählten Bauteilen, die über die Fläche hinausragen."""
    aus = []
    for art, anfang in (("andere", "Nicht mitgezählte Bauteile"), ("dach", "Das Dach"),
                        ("unterirdisch", "Bauteile unter der Erde")):
        weg = [u for u in teile if u.art == art and u.grundriss.difference(flaeche).area > 0.01]
        if weg:
            aus.append(f"{anfang} {'ragt' if art == 'dach' else 'ragen'} über die überbaubare Fläche hinaus: "
                       f"{_aufzaehlung(weg, flaeche)}.")
    return aus


def _abweichung(x, draussen):
    """(deckt die Abweichung alles ab, Hinweise): Festsetzungen nach § 23 Abs. 3 Satz 3 BauNVO an dieser Stelle."""
    nah = [w for w in x.plan.weitere if w.art.startswith("BP_AbweichungVon") and w.verbindlich
           and w.geometrie is not None and w.geometrie.distance(draussen) < 0.5]
    flaechig = [w.geometrie for w in nah if w.geometrie.area > 0]
    ganz = bool(flaechig) and draussen.difference(shapely.union_all(flaechig).buffer(0.02)).area <= 1e-6
    return ganz, [f"Der Plan lässt hier Abweichungen zu ({w.titel}). Sie werden nicht ausgewertet." for w in nah]


def _baugrenze(x):
    umriss = x.umriss
    if not any(u.geometrie.intersection(x.grundstueck).area > 0.5 for u in x.uebf):
        return _offen("baugrenze", "Keine überbaubare Grundstücksfläche im Grundstück festgesetzt.")
    flaeche = shapely.union_all([u.geometrie for u in x.uebf])
    zulaessig = flaeche.buffer(0.02, join_style="mitre")
    lage = f"Gebäudeumriss {umriss.area:.2f} m² liegt innerhalb der überbaubaren Flächen (Toleranz 0,02 m)."
    if umriss.difference(zulaessig).area > 1e-6:
        ganz = umriss.difference(flaeche)
        punkte = shapely.get_coordinates(shapely.segmentize(ganz, 0.1))
        tiefe = float(shapely.distance(shapely.points(punkte), flaeche).max())
        weg = (f"Gebäudeumriss {umriss.area:.2f} m², davon außerhalb der überbaubaren Flächen "
               f"{ganz.area:.2f} m², größte Tiefe {tiefe:.2f} m (Toleranz 0,02 m).")
        erlaubt, hinweise = _abweichung(x, umriss.difference(zulaessig))
        if erlaubt:
            return _offen("baugrenze", hinweise[0], rechenweg=weg, hinweise=hinweise[1:], ist=round(ganz.area, 4),
                          soll=0, einheit="m²")
        return Ergebnis(
            "baugrenze", VERLETZT, ist=round(ganz.area, 4), soll=0, einheit="m²", rechenweg=weg,
            hinweise=[*hinweise, "Ein geringfügiges Vortreten von Gebäudeteilen kann nach § 23 BauNVO zugelassen "
                                 "werden."],
            geometrie=ganz)
    gruende = []
    bedingt = {id(u): x.nur_teilweise(u, "baugrenze") for u in x.uebf_getroffen}
    sicher = [u.geometrie for u in x.uebf if not bedingt.get(id(u))]
    if umriss.difference(shapely.union_all(sicher).buffer(0.02, join_style="mitre")).area > 1e-6:
        gruende += [g for u in x.uebf_getroffen for g in bedingt[id(u)]]
    gruende += _nicht_mitgezaehlt(x.modell.uebergangen, zulaessig)
    innen = umriss.buffer(-0.05)
    # Baugrenzen am Rand der überbaubaren Flächen stecken schon in diesen, auch zwischen zwei angrenzenden.
    raender = shapely.union_all([u.geometrie.boundary for u in x.uebf]).buffer(0.05)
    for w in x.plan.weitere:
        if w.geometrie is None or not w.verbindlich:
            continue
        if w.art == "BP_BauGrenze" and w.geometrie.difference(raender).intersection(innen).length > 0.1:
            gruende.append(f"{w.titel} verläuft durch das Gebäude, aber nicht am Rand einer überbaubaren Fläche.")
        if w.art in ("BP_NichtUeberbaubareGrundstuecksflaeche", "BP_FreiFlaeche") \
                and w.geometrie.intersection(innen).area > 0.05:
            gruende.append(f"{w.titel} liegt unter dem Gebäude.")
    if gruende:
        return _offen("baugrenze", gruende[0], rechenweg=lage, hinweise=gruende[1:], einheit="m²")
    return Ergebnis("baugrenze", ERFUELLT, ist=0.0, soll=0, einheit="m²", rechenweg=lage)


def _baulinie(x):
    gs = x.grundstueck.buffer(0.05)
    linien = []
    for b in x.plan.baulinien:
        for teil in getattr(b.geometrie, "geoms", [b.geometrie]):
            drin = teil.intersection(gs)
            for stueck in getattr(drin, "geoms", [drin]):
                if stueck.geom_type == "LineString" and stueck.length > 0.5:
                    linien.append((stueck, b))
    if not linien:
        return _offen("baulinie", "keine Baulinie festgesetzt")
    rand = x.umriss.boundary
    zone = rand.buffer(0.05)
    ecken = shapely.points(shapely.get_coordinates(shapely.segmentize(rand, 0.25)))
    andere = [u.grundriss for u in x.modell.uebergangen if u.art == "andere"]
    mit_anderen = vereinige([x.umriss, *andere]).boundary.buffer(0.05) if andere else zone
    stati, texte, verletzt, kontakt_summe, laenge_summe, hinweise = [], [], [], 0.0, 0.0, []
    for linie, festsetzung in linien:
        kontakt = linie.intersection(zone).length
        # Frontbreite des Gebäudes in Richtung der Linie
        lagen = shapely.line_locate_point(linie, ecken)
        front = float(lagen.max() - lagen.min())
        kontakt_summe += kontakt
        laenge_summe += linie.length
        texte.append(f"Kontakt {kontakt:.2f} m von {linie.length:.2f} m Baulinie im Grundstück "
                     f"(Gebäudebreite entlang der Linie {front:.2f} m)")
        teilweise = x.nur_teilweise(festsetzung, "baulinie")
        if kontakt < 0.5:
            status, gruende = VERLETZT, teilweise
            if linie.intersection(mit_anderen).length >= 0.5:
                gruende = [*gruende, "An der Baulinie stehen nur Bauteile, die nicht zum Umriss zählen."]
        elif kontakt < front - 0.15:
            status, gruende = OFFEN, ["Der Umriss liegt nur teilweise auf der Baulinie; ob das Zurücktreten zulässig "
                                      "ist, ist eine Ermessensfrage."]
        else:
            status = ERFUELLT
            zurueck = _geschosse_zurueck(x, linie, kontakt)
            # Steht jedes Geschoss auf der Linie, ist egal, für welche Geschosse sie gilt.
            gruende = x.vorbehalt(festsetzung, "baulinie") if not zurueck else [
                *teilweise, f"Nicht jedes Geschoss steht auf der Baulinie: {', '.join(zurueck)}. Ob das reicht, regelt "
                            "der Bebauungsplan oder die Bauaufsicht."]
        if gruende:
            status = OFFEN
            hinweise += [g for g in gruende if g not in hinweise]
        if status == VERLETZT:
            verletzt.append(linie)
        stati.append(status)
    status = _schlechtester(stati)
    return Ergebnis("baulinie", status, ist=round(kontakt_summe, 3), soll=round(laenge_summe, 3), einheit="m",
                    rechenweg="; ".join(texte) + " (Toleranz 0,05 m).", hinweise=hinweise,
                    geometrie=shapely.union_all(verletzt) if verletzt else None)


def _geschosse_zurueck(x, linie, kontakt):
    """Geschosse, die deutlich weniger auf der Baulinie stehen als das Gebäude im Ganzen."""
    aus = []
    for g in x.oberirdisch:
        if g.umriss.area <= 0.5:
            continue
        formen = [g.umriss] if g.durchgehend.is_empty else [g.umriss, vereinige([g.umriss, g.durchgehend])]
        if max(linie.intersection(f.boundary.buffer(0.05)).length for f in formen) < kontakt - 0.15:
            aus.append(f"{g.name} (Abstand {linie.distance(g.umriss):.2f} m)")
    return aus


def _verhaeltnis(x, regel, rel, ab, flaeche_ist, moeglich, hinweise, sperre=None):
    """GRZ/GFZ samt absolutem Wert GR/GF. moeglich: (Fläche, Grund), wenn auch eine andere Fläche gemeint sein kann."""
    familien = [(rel, rel + "min", rel + "max"), (ab, ab + "min", ab + "max")]
    stuecke = x.stuecke()
    signaturen = []
    for _, u, b in stuecke:
        sig = tuple(tuple(sorted(x.werte(u, b, f).items())) for f in familien)
        if sig not in signaturen:
            signaturen.append(sig)
    if not signaturen or all(not any(s) for s in signaturen):
        return _offen(regel, f"Keine {rel} oder {ab} festgesetzt.", hinweise=hinweise)
    if len(signaturen) > 1:
        return _offen(regel, f"Unterschiedliche oder teilweise fehlende Werte für {rel}/{ab} unter dem Gebäude.",
                      hinweise=hinweise)
    werte = [dict(s) for s in signaturen[0]]
    x.nutze(regel, *(q for _, u, b in stuecke for f in familien if (q := x.quelle(u, b, f)) is not None))
    stati, texte, ist_aus, soll_aus, einheit = [], [], None, None, ""
    for i, (name, fam) in enumerate(zip((rel, ab), familien)):
        w = werte[i]
        if not w:
            continue
        if i == 0:
            flaechen = x.baugebiete
            anrechenbar = x.grundstueck.intersection(shapely.union_all([b.geometrie for b in flaechen])).area \
                if flaechen else 0.0
            if anrechenbar <= 0.5:
                return _offen(regel, "Das Grundstück liegt in keinem Baugebiet; keine anrechenbare Fläche.",
                              hinweise=hinweise)
            for b in flaechen:
                eigene = {k: b.werte[k] for k in fam if k in b.werte}
                if b.geometrie.intersection(x.grundstueck).area > 1.0 and eigene and eigene != w \
                        and b.geometrie.intersection(x.umriss).area <= 0.05:
                    return _offen(regel, f"Das Grundstück liegt auch in einem Baugebiet mit anderer {rel}.",
                                  hinweise=hinweise)
            teiler, e = anrechenbar, ""
            ist = flaeche_ist / anrechenbar
            text = f"{rel} = {flaeche_ist:.2f} m² / {anrechenbar:.2f} m² = {ist:.4f}"
        else:
            teiler, ist, e = 1.0, flaeche_ist, "m²"
            text = f"{ab} = {ist:.2f} m²"
        oben = [w[k] for k in (fam[0], fam[2]) if k in w]
        unten = w.get(fam[1])

        def verstoss(wert):
            return any(_ueber(wert, o) for o in oben), unten is not None and _unter(wert, unten)
        zu_viel, zu_wenig = verstoss(ist)
        status, gruende = VERLETZT if zu_viel or zu_wenig else ERFUELLT, []
        for flaeche, grund in moeglich:  # nur was das Ergebnis dreht, zählt
            if any(verstoss(flaeche / teiler)) != (status == VERLETZT):
                zahl = f"{flaeche / teiler:.4f}" if i == 0 else f"{flaeche:.2f} m²"
                gruende.append(f"{grund} So gerechnet ist {name} = {zahl}.")
                break
        ausnahme = max((q.werte[name + "_Ausn"] for _, u, b in stuecke for q in (u, b)
                        if q is not None and name + "_Ausn" in q.werte), default=None)
        if ausnahme is not None and zu_viel and not zu_wenig and not _ueber(ist, ausnahme):
            gruende.append(f"Der Wert liegt über dem Höchstmaß, der Plan lässt ausnahmsweise bis {ausnahme:g} zu. "
                           "Über die Ausnahme entscheidet die Bauaufsicht.")
        if gruende:
            status = OFFEN
            hinweise[:0] = gruende
        text += "".join(f", höchstens {o:g}" for o in oben) + (f", mindestens {unten:g}" if unten is not None else "")
        texte.append(text)
        if ist_aus is None or (status != ERFUELLT and ERFUELLT in stati):
            ist_aus, einheit = round(ist, 6), e
            soll_aus = min(oben) if oben else unten
        stati.append(status)
    status = _schlechtester(stati)
    if sperre and status == ERFUELLT:
        return _offen(regel, sperre, ist=ist_aus, soll=soll_aus, einheit=einheit,
                      rechenweg="; ".join(texte), hinweise=hinweise)
    return Ergebnis(regel, status, ist=ist_aus, soll=soll_aus, einheit=einheit, rechenweg="; ".join(texte) + ".",
                    hinweise=hinweise, geometrie=x.umriss if status == VERLETZT else None)


def _gefuellt(g):
    return shapely.union_all([Polygon(p.exterior) for p in getattr(g, "geoms", [g])
                              if p.geom_type == "Polygon" and not p.is_empty])


def _uebereinander(a, b):
    """Liegen zwei Geschosse übereinander? Eine gemeinsame Wand zählt nicht."""
    a, b = _gefuellt(a.umriss), _gefuellt(b.umriss)
    return a.intersection(b).area > 0.1 * min(a.area, b.area)


def _freie_hoehen(ober, oberkante, mindest):
    """Höhe jedes Geschosses bis zur nächsten Ebene darüber, die selbst hoch genug für ein Vollgeschoss ist.

    So zählen Podeste und eigene Ebenen für Decken oder Rohböden nicht als Ende des Geschosses, und bei
    versetzten Geschossen endet es nicht an der Ebene nebenan.
    """
    frei = [0.0] * len(ober)
    for i in reversed(range(len(ober))):
        darueber = next((h.hoehe for j, h in enumerate(ober[i + 1:], i + 1)
                         if frei[j] >= mindest and _uebereinander(ober[i], h)), oberkante)
        frei[i] = darueber - ober[i].hoehe
    return frei


def _vollgeschosse_zaehlen(x):
    """(Liste (Geschoss, ist Vollgeschoss, Grund für Zweifel oder None), Rechenweg)."""
    ober = [g for g in x.oberirdisch if g.umriss.area > 0]
    mindest, anteil, n = x.opt.vollgeschoss_hoehe - EPS_H, x.opt.vollgeschoss_anteil, x.opt.vollgeschosse
    if n is not None:
        groesste = sorted(range(len(ober)), key=lambda i: -ober[i].umriss.area)[:n]
        return ([(g, i in groesste, None) for i, g in enumerate(ober)],
                f"Vollgeschosse vorgegeben (Option vollgeschosse = {n})")
    liste, texte = [], []
    frei = _freie_hoehen(ober, x.modell.oberkante, mindest)
    for i, g in enumerate(ober):
        hoch = (ober[i + 1].hoehe if i + 1 < len(ober) else x.modell.oberkante) - g.hoehe
        flaeche, grund = g.umriss.area, None
        darunter = next((ober[j] for j in reversed(range(i))
                         if frei[j] >= mindest and _uebereinander(ober[j], g)), None)
        gross_genug = darunter is None or flaeche >= anteil * darunter.umriss.area - 0.01
        voll = hoch >= mindest and gross_genug
        if voll:
            niedrig = flaeche_unter_schraege(x.modell.schraegen, g.lokal, g.hoehe, x.opt.vollgeschoss_hoehe).area
            if niedrig > 0.05 * flaeche:
                grund = (f"Geschoss '{g.name}' liegt unter einem geneigten Dach und ist auf {niedrig:.2f} m² niedriger "
                         f"als {x.opt.vollgeschoss_hoehe:g} m. Ob es ein Vollgeschoss ist, regelt das Landesrecht; "
                         "die Zahl der Vollgeschosse lässt sich vorgeben.")
        elif hoch >= mindest and i + 1 < len(ober):
            grund = (f"Geschoss '{g.name}' ist deutlich kleiner als das darunter, aber nicht das oberste. Ob es als "
                     "Vollgeschoss zählt, regelt das Landesrecht.")
        elif hoch < mindest <= frei[i]:
            grund = (f"Schon {hoch:.2f} m über Geschoss '{g.name}' liegt die Ebene '{ober[i + 1].name}' (Podest, Galerie, "
                     f"eigene Ebene für eine Decke oder versetztes Geschoss). Ob '{g.name}' als Vollgeschoss zählt, "
                     "ist unklar; die Zahl der Vollgeschosse lässt sich vorgeben.")
        liste.append((g, voll, grund))
        texte.append(f"{g.name}: Höhe {hoch:.2f} m, {flaeche:.2f} m² -> "
                     f"{'Vollgeschoss' if voll else 'kein Vollgeschoss'}{' (unsicher)' if grund else ''}")
    boden, bekannt = 0.0, x.opt.gelaendehoehe is not None and x.modell.oberkante_nhn is not None
    if bekannt:
        boden = x.opt.gelaendehoehe - (x.modell.oberkante_nhn - x.modell.oberkante)
    for g in x.modell.geschosse:
        if g.oberirdisch or g.decke is None or g.umriss.area <= 0.5:
            continue
        if g.decke - boden > 1.0 and g.decke - g.hoehe >= mindest:
            liste.append((g, False, f"Geschoss '{g.name}' heißt im Modell unterirdisch, seine Decke liegt aber "
                                    f"{g.decke - boden:.2f} m über dem {'Gelände' if bekannt else 'Modellnullpunkt'}."
                                    + ("" if bekannt else " Die Geländehöhe klärt das.")))
    return liste, "; ".join(texte)


def _gfz(x):
    liste, weg = _vollgeschosse_zaehlen(x)
    voll = [g for g, v, _ in liste if v]
    ist = sum(g.umriss.area for g in voll)

    def ganz(g):
        return _gefuellt(vereinige([g.umriss, g.durchgehend, g.daneben])).area
    zu_viel = [(g, grund) for g, v, grund in liste if v and grund]
    zu_wenig = [(g, grund) for g, v, grund in liste if not v and grund]
    alles = max(sum(ganz(g) for g in voll), ist)
    moeglich = [
        (ist - sum(g.umriss.area for g, _ in zu_viel), " ".join(grund for _, grund in zu_viel)),
        (sum(_gefuellt(g.umriss).area for g in voll), INNENHOF),
        (alles, "Bauteile, die nicht zum Geschossumriss zählen, ragen über ihn hinaus."),
        (alles + sum(ganz(g) for g, _ in zu_wenig), " ".join(grund for _, grund in zu_wenig))]
    hinweise = ["Summe der Umrisse der Vollgeschosse."]
    sperre = None
    datum = x.plan.baunvo_datum
    if x.plan.baunvo_ist_annahme:
        hinweise.append(f"Annahme zur BauNVO-Fassung: {datum:%d.%m.%Y}." if datum else "BauNVO-Fassung unbekannt.")
    if len(voll) < len(liste) and (datum is None or datum < date(1990, 1, 27)):
        sperre = ("Vor der BauNVO 1990 (oder bei unbekannter Fassung) zählen Aufenthaltsräume in "
                  "Nicht-Vollgeschossen mit.")
    if x.opt.vollgeschosse is not None and x.opt.vollgeschosse > len(liste):
        sperre = "Vorgegebene Zahl der Vollgeschosse ist grösser als die Zahl der modellierten Geschosse."
    erg = _verhaeltnis(x, "gfz", "GFZ", "GF", ist, moeglich, hinweise, sperre)
    erg.rechenweg = f"{erg.rechenweg} [{weg}]"
    if erg.status == ERFUELLT and zu_wenig:
        erg.hinweise.insert(0, f"Nicht jedes Geschoss ließ sich sicher einordnen. Zählen alle unsicheren mit, sind es "
                               f"höchstens {moeglich[-1][0]:.2f} m² Geschossfläche; auch dann ist die Regel erfüllt.")
    return erg


def _grz(x):
    hinweise = ["Garagen, Stellplätze, Zufahrten und Nebenanlagen sind nicht enthalten (§ 19 Abs. 4 BauNVO)."]
    form, moeglich = x.umriss, [(_gefuellt(x.umriss).area, INNENHOF)]
    for art, satz in (
            ("andere", "Bauteile, die nicht zum Umriss zählen, ragen über ihn hinaus: {}."),
            ("dach", "Das Dach ragt über den Umriss hinaus: {}. Ob der Überstand zur Grundfläche zählt, ist eine "
                     "Auslegungsfrage."),
            ("unterirdisch", "Bauteile unter der Erde ragen über den Umriss hinaus: {}. Sie zählen zur Grundfläche, "
                             "dürfen das Höchstmaß aber teils überschreiten (§ 19 Abs. 4 BauNVO).")):
        teile = [u for u in x.modell.uebergangen if u.art == art]
        if teile:
            form = vereinige([form, *(u.grundriss for u in teile)])
            moeglich.append((_gefuellt(form).area, satz.format(_aufzaehlung(teile, x.umriss))))
    erg = _verhaeltnis(x, "grz", "GRZ", "GR", x.umriss.area, moeglich, hinweise)
    if x.modell.uebergangen and erg.status != OFFEN:
        erg.hinweise.append(f"Nicht zur Grundfläche gezählt: {_aufzaehlung(x.modell.uebergangen, x.umriss)}.")
    return erg


def _vollgeschosse(x):
    liste, weg = _vollgeschosse_zaehlen(x)
    n_vorgabe = x.opt.vollgeschosse
    ergebnisse, gruende, je_nachdem = [], [], []  # ergebnisse: (status, ist, soll, text, fläche)
    familie = ("Z", "Zzwingend", "Zmin", "Zmax")
    for flaeche, u, b in x.stuecke_mit(familie):
        w = x.werte(u, b, familie)
        x.nutze("vollgeschosse", x.quelle(u, b, familie))
        getroffen = [(g, voll, grund) for g, voll, grund in liste if g.umriss.intersection(flaeche).area > 0.5]
        hier = [(voll, grund) for _, voll, grund in getroffen]
        n = n_vorgabe if n_vorgabe is not None else sum(1 for voll, _ in hier if voll)
        if not w:
            ergebnisse.append((OFFEN, n, None, f"{n} Vollgeschosse, für diesen Teil keine Festsetzung", None))
            continue
        oben = [w[k] for k in ("Z", "Zmax") if k in w]
        teile = [f"höchstens {o}" for o in oben]
        if "Zzwingend" in w:
            teile.append(f"zwingend {w['Zzwingend']}")
        if "Zmin" in w:
            teile.append(f"mindestens {w['Zmin']}")

        def verstoss(zahl):
            return any(zahl > o for o in oben) or zahl != w.get("Zzwingend", zahl) or zahl < w.get("Zmin", zahl)
        status = VERLETZT if verstoss(n) else ERFUELLT
        wenigstens = n - sum(1 for voll, grund in hier if voll and grund)
        zweifel = [grund for _, grund in hier if grund]
        if n_vorgabe is None:
            # Versetzte Geschosse nebeneinander: Übereinander liegen weniger, als es Ebenen gibt.
            sicher = [g for g, voll, grund in getroffen if voll and not grund]
            stapel = min((sum(1 for h in sicher if h is g or _uebereinander(g, h)) for g in sicher), default=0)
            if stapel < len(sicher):
                wenigstens = min(wenigstens, stapel)
                zweifel.append("Im Modell liegen Geschosse auf verschiedenen Höhen nebeneinander. Wie viele Vollgeschosse "
                               "das Gebäude hat, ist daraus nicht eindeutig; die Zahl lässt sich vorgeben.")
        moeglich = range(wenigstens, n + sum(1 for voll, grund in hier if not voll and grund) + 1)
        if any(verstoss(k) != verstoss(n) for k in moeglich):
            status = OFFEN
            gruende += [grund for grund in zweifel if grund not in gruende]
        elif len(moeglich) > 1:
            je_nachdem.append(f"Nicht jedes Geschoss ließ sich sicher einordnen: Je nach Zählweise sind es "
                              f"{max(moeglich[0], 0)} bis {moeglich[-1]} Vollgeschosse, das Urteil bleibt gleich.")
        extra = {k: max((q.werte.get(k, 0) for q in (u, b) if q is not None), default=0)
                 for k in ("Z_Ausn", "Z_Staffel", "Z_Dach")}
        mehr = max(extra["Z_Ausn"], min(oben, default=0) + extra["Z_Staffel"] + extra["Z_Dach"]) if oben else 0
        if status == VERLETZT and min(oben, default=n) < n <= mehr:
            status = OFFEN
            gruende.append(f"Der Plan lässt unter Bedingungen bis zu {mehr} Vollgeschosse zu (Ausnahme, Staffelgeschoss "
                           "oder Dachgeschoss). Ob sie erfüllt sind, wird nicht geprüft.")
        soll = w.get("Zzwingend", min(oben) if oben else w.get("Zmin"))
        ergebnisse.append((status, n, soll, f"{n} Vollgeschosse, {', '.join(teile)}", flaeche))
    return _zusammen("vollgeschosse", ergebnisse, "Vollgeschosse", weg,
                     [*dict.fromkeys(je_nachdem),
                      "Die Vollgeschoss-Definition ist Landesrecht (Optionen vollgeschoss_hoehe, "
                      "vollgeschoss_anteil). Ob Kellergeschosse über das Gelände ragen, wird nicht geprüft."], gruende)


def _zusammen(regel, ergebnisse, einheit, weg, hinweise, gruende=()):
    """Mehrere Gebäudeteile: der strengste Verstoss zählt. gruende: warum ein Teil nicht prüfbar ist."""
    if not ergebnisse or all(e[2] is None for e in ergebnisse):
        return _offen(regel, "Keine Festsetzung dazu unter dem Gebäude.", einheit=einheit,
                      ist=ergebnisse[0][1] if ergebnisse else None, hinweise=hinweise)
    status = _schlechtester([e[0] for e in ergebnisse])
    passend = [e for e in ergebnisse if e[0] == status]

    def abstand(e):
        return abs(e[1] - e[2]) if e[1] is not None and e[2] is not None else -1
    massgebend = max(passend, key=abstand) if status == VERLETZT else passend[0]
    text = "; ".join(dict.fromkeys(e[3] for e in ergebnisse))
    if status == OFFEN:
        hinweise = [*(gruende or [massgebend[3]]), *hinweise]
    geo = None
    if status == VERLETZT:
        geo = shapely.union_all([e[4] for e in passend])
    return Ergebnis(regel, status, ist=massgebend[1], soll=massgebend[2], einheit=einheit,
                    rechenweg=f"{text} [{weg}]" if weg else text, hinweise=hinweise, geometrie=geo)


def _hoehe(x, angabe, lokal):
    """(status, ist, soll, text) für eine XP_Hoehenangabe und eine lokale Oberkante."""
    punkt, bezug = angabe.get("bezugspunkt"), angabe.get("hoehenbezug")
    if punkt == "1000":
        return OFFEN, None, None, "Traufhöhe (TH) kann nicht geprüft werden"
    if punkt not in ("2000", "3000", "6000"):
        return OFFEN, None, None, f"Bezugspunkt fehlt oder wird nicht unterstützt ({punkt or 'keiner'})"
    nhn = x.modell.oberkante_nhn
    if nhn is None:
        return OFFEN, None, None, "Höhenlage des Modells ist nicht angegeben"
    nhn += lokal - x.modell.oberkante
    code = int(bezug) if (bezug or "").isdigit() else None
    if code in ABSOLUT:
        ist, art = nhn, f"Oberkante {nhn:.2f} m NHN"
    elif code == 2000 or code in RELATIV:
        if code == 2000:
            null, name = x.opt.gelaendehoehe, "Gelände"
            fehlt = "Höhe ist über dem Gelände festgesetzt; die Angabe „Geländehöhe“ fehlt"
        else:
            name = RELATIV[code]
            null = x.plan.bezugshoehe if code == 3000 and x.plan.bezugshoehe is not None else x.opt.bezugshoehe
            fehlt = (f"Höhe ist ab '{name}' festgesetzt; dafür fehlt die Angabe „Bezugshöhe“ (m über NHN), "
                     "die Geländehöhe gilt hier nicht")
        if null is None:
            return OFFEN, None, None, fehlt
        ist, art = nhn - null, f"Oberkante {nhn:.2f} m - {name} {null:.2f} m = {nhn - null:.2f} m"
    else:
        return OFFEN, None, None, f"Höhenbezug fehlt oder wird nicht unterstützt ({bezug or 'keiner'})"
    grenzen = []  # (Art, Wert, verletzt)
    for schluessel in ("h", "hMax"):
        if schluessel in angabe:
            grenzen.append(("höchstens", angabe[schluessel], ist > angabe[schluessel] + EPS_H))
    if "hMin" in angabe:
        grenzen.append(("mindestens", angabe["hMin"], ist < angabe["hMin"] - EPS_H))
    if "hZwingend" in angabe:
        grenzen.append(("zwingend", angabe["hZwingend"], abs(ist - angabe["hZwingend"]) > 0.01))
    if not grenzen:
        return OFFEN, round(ist, 4), None, "Höhenangabe ohne Wert"
    verletzt = [g for g in grenzen if g[2]]
    soll = (verletzt or grenzen)[0][1]
    text = art + ", " + ", ".join(f"{a} {w:g} m" for a, w, _ in grenzen)
    return (VERLETZT if verletzt else ERFUELLT), round(ist, 4), soll, text


def _neben_dem_umriss(x, stuecke, baum):
    """Höchster Punkt der Bauteile, die nicht über dem Umriss stehen, je Gebäudeteil (dem nächstgelegenen)."""
    aus = [None] * len(stuecke)
    drueber = set(baum.query(x.umriss.buffer(-0.005), predicate="intersects").tolist())
    formen = shapely.STRtree([s[0] for s in stuecke])
    for i, (form, z) in enumerate(x.modell.teile):
        if i not in drueber and z > x.modell.oberkante * 0.5:
            for j in np.atleast_1d(formen.nearest(form)):
                aus[j] = z if aus[j] is None else max(aus[j], z)
    return aus


def _gebaeudehoehe(x):
    teile = x.modell.teile
    baum = shapely.STRtree([p for p, _ in teile]) if teile else None
    stuecke = x.stuecke_mit(("hoehen",))
    mehrere = len(x.uebf_getroffen) > 1
    ergebnisse, gruende = [], []
    aussen = _neben_dem_umriss(x, stuecke, baum) if baum is not None and stuecke else [None] * len(stuecke)
    bezuege = {a.get("hoehenbezug") for _, u, b in stuecke for a in x.werte(u, b, ("hoehen",)).get("hoehen", [])}
    if len(bezuege & {str(c) for c in RELATIV}) > 1:
        x.opt = replace(x.opt, bezugshoehe=None)  # eine Zahl kann nicht für mehrere Bezüge gelten
        x.hinweise.setdefault("gebaeudehoehe", []).append(
            "Der Plan misst Höhen von verschiedenen Punkten aus; eine einzelne Bezugshöhe reicht dafür nicht.")
    for (flaeche, u, b), daneben in zip(stuecke, aussen):
        angaben = x.werte(u, b, ("hoehen",)).get("hoehen", [])
        x.nutze("gebaeudehoehe", x.quelle(u, b, ("hoehen",)))
        innen = flaeche.buffer(-0.005)
        oben = [teile[i][1] for i in baum.query(innen, predicate="intersects")] if baum is not None else []
        lokal = float(max(oben)) if oben else x.modell.oberkante
        if not angaben:
            ergebnisse.append((OFFEN, None, None, "Für diesen Teil keine Höhe festgesetzt", None))
        for a in angaben:
            status, ist, soll, text = _hoehe(x, a, lokal)
            if status == ERFUELLT and mehrere and ("hMin" in a or "hZwingend" in a):
                status, text = OFFEN, text + " (Mindesthöhe bei mehreren Flächen nicht sicher prüfbar)"
                gruende.append(text)
            if status == ERFUELLT and daneben is not None and daneben > lokal \
                    and _hoehe(x, a, daneben)[0] == VERLETZT:
                status = OFFEN
                gruende.append(f"Neben dem Gebäudeumriss steht ein Bauteil, das {daneben - lokal:.2f} m höher ist als "
                               "das Gebäude und über der festgesetzten Höhe liegt.")
            ergebnisse.append((status, ist, soll, text, flaeche))
    if all(e[2] is None for e in ergebnisse) and ergebnisse:
        texte = list(dict.fromkeys(e[3] for e in ergebnisse))
        return _offen("gebaeudehoehe", "; ".join(texte), einheit="m")
    return _zusammen("gebaeudehoehe", ergebnisse, "m", "",
                     ["Die Oberkante ist der höchste Punkt des Modells einschließlich Dach und Aufbauten."],
                     list(dict.fromkeys(gruende)))


def _hoehentext(a) -> str:
    """'höchstens 103 m über NHN' aus einer XP_Hoehenangabe."""
    code = int(a["hoehenbezug"]) if (a.get("hoehenbezug") or "").isdigit() else None
    bezug = "über NHN" if code in ABSOLUT else "über Gelände" if code == 2000 else \
        f"ab '{RELATIV[code]}'" if code in RELATIV else "ohne lesbaren Bezug"
    werte = [f"{wort} {a[k]:g} m" for k, wort in (("h", "höchstens"), ("hMax", "höchstens"), ("hMin", "mindestens"),
                                                  ("hZwingend", "zwingend")) if k in a]
    return f"{', '.join(werte) or 'eine Höhe ohne Wert'} {bezug}"


def _hoehenmass(x, w):
    """BP_HoehenMass: Festsetzung oder nur ein Hinweis auf die Geländehöhe, oft ohne nähere Angabe."""
    if w.geometrie is not None and w.geometrie.distance(
            shapely.union_all([x.grundstueck, *(u.geometrie for u in x.uebf_getroffen)])) > 0.05:
        return
    name = f"{w.titel}{f' ({w.text})' if w.text else ''}"
    for a in w.werte.get("hoehen", [{}]):
        text = _hoehentext(a)
        if not w.verbindlich or a.get("bezugspunkt") in KEINE_GEBAEUDEHOEHE:
            x.merke(x.hinweise, "gebaeudehoehe", f"{name}: {text}. Das ist keine Vorgabe für die Gebäudehöhe und wird "
                                                 "nicht geprüft.")
        elif _hoehe(x, {**a, "bezugspunkt": a.get("bezugspunkt") or "3000"}, x.modell.oberkante)[0] == ERFUELLT:
            x.merke(x.hinweise, "gebaeudehoehe", f"{name}: {text}. Das Gebäude hält das ein.")
        else:
            ort = "ohne lesbare Lage" if w.geometrie is None else "auf dem Grundstück"
            x.merke(x.gruende, "gebaeudehoehe", f"{name} {ort}: {text}. Das Gebäude hält das nicht nachweislich ein, "
                                                "und ob es dafür gilt, steht nicht im Plan.")


FAMILIEN = {"grz": ("GRZ", "GRZmin", "GRZmax", "GR", "GRmin", "GRmax"),
            "gfz": ("GFZ", "GFZmin", "GFZmax", "GF", "GFmin", "GFmax"),
            "vollgeschosse": ("Z", "Zzwingend", "Zmin", "Zmax"), "gebaeudehoehe": ("hoehen",)}


def _uebrige_planinhalte(x):
    """(Warnungen, Vorbehalte): was am Gebäude festgesetzt ist, aber keine der sechs Regeln auswertet."""
    warnungen, offen, arten = [], [], {}
    for f in [*x.plan.uebf, *x.plan.baugebiete]:
        if f not in x.uebf and f not in x.baugebiete:
            warnungen.append(f"{f.titel} {f.vorbehalte[0][1]} und bleibt unberücksichtigt.")
    for w in x.plan.weitere:
        if w.art == "BP_HoehenMass":
            _hoehenmass(x, w)
            continue
        if w.geometrie is None or not w.geometrie.intersects(x.umriss) or w.art == "BP_BauGrenze" \
                or (w.geometrie.area > 0 and w.geometrie.intersection(x.umriss).area <= 0.5):
            continue
        name = w.titel.removesuffix(w.id).rstrip()
        arten[name] = arten.get(name, 0) + 1
        for regel, familie in FAMILIEN.items():
            werte = [_hoehentext(a) for a in w.werte.get("hoehen", [])] if regel == "gebaeudehoehe" else \
                [f"{k} = {w.werte[k]:g}" for k in familie if k in w.werte]
            if werte and w.verbindlich:
                x.merke(x.gruende, regel, f"{w.titel} unter dem Gebäude setzt fest: {', '.join(werte)}. Werte solcher "
                                          "Flächen werden nicht ausgewertet.")
    for f in [*x.uebf_getroffen, *x.bg_unter(x.umriss), *(w for w in x.plan.weitere if w.geometrie is not None
              and w.geometrie.area > 0 and w.geometrie.intersection(x.umriss).area > 0.5)]:
        # An anderen Flächen (Kennzeichnung, Nebenanlagen) zählt nur, was das Gebäude betreffen kann.
        eigene = f in x.plan.uebf or f in x.plan.baugebiete
        weitere = {k: v for k, v in f.weitere.items() if eigene or k in NAMEN or k in MASS_OHNE_REGEL}
        if weitere:
            liste = ", ".join(f"{NAMEN.get(k, k)} = {v}" for k, v in weitere.items())
            warnungen.append(f"Festgesetzt, aber nicht geprüft ({f.titel}): {liste}.")
            offen += [k for k in weitere if k in MASS_OHNE_REGEL and k not in offen]
    if arten:
        liste = ", ".join(n if k == 1 else f"{n} ({k})" for n, k in arten.items())
        warnungen.append(f"Weitere Planinhalte am Gebäude, nicht geprüft: {liste}.")
    return warnungen, [f"{', '.join(NAMEN.get(k, k) for k in offen)} nicht geprüft"] if offen else []


def _sperrgrund(plan, modell, grundstueck):
    if plan.ungueltig:
        return plan.ungueltig
    if plan.fehler:
        return "Der Plan ist nicht vollständig lesbar: " + "; ".join(plan.fehler[:3])
    if not modell.georeferenziert:
        return "Modell ist nicht georeferenziert. " + " ".join(modell.warnungen)
    if not plan.crs:
        return "Der Plan nennt kein Koordinatenbezugssystem."
    if modell.umriss.is_empty:
        return "Im Modell wurde kein oberirdischer Gebäudeumriss gefunden."
    if plan.geltungsbereich is None:
        return "Der Plan hat keinen Geltungsbereich."
    if modell.umriss.difference(plan.geltungsbereich.buffer(0.02)).area > 0.01:
        return "Das Gebäude liegt (teilweise) außerhalb des Geltungsbereichs."
    if modell.umriss.difference(grundstueck.buffer(0.05, join_style="mitre")).area > 0.01:
        return "Das Gebäude liegt (teilweise) außerhalb des Grundstücks."
    return None


class Ergebnisse(list):
    """Die sechs Ergebnisse. warnungen und vorbehalte nennen, was am Gebäude festgesetzt, aber nicht geprüft ist."""

    def __init__(self, ergebnisse, warnungen=(), vorbehalte=()):
        super().__init__(ergebnisse)
        self.warnungen, self.vorbehalte = list(warnungen), list(vorbehalte)


def pruefe(plan, modell, grundstueck, optionen=None) -> Ergebnisse:
    optionen = optionen or Optionen()
    if not isinstance(grundstueck, Grundstueck):
        grundstueck = Grundstueck(grundstueck)
    geo, grund = grundstueck.geometrie, None
    # Bezugssysteme angleichen (nur innerhalb ETRS89 ohne Datumswechsel)
    for wer, crs in (("Modell", modell.crs), ("Grundstück", grundstueck.crs)):
        if crs is None or crs == plan.crs or plan.crs is None:
            continue
        if crs not in ETRS89 or plan.crs not in ETRS89:
            grund = f"{wer} hat das Bezugssystem {crs}, der Plan {plan.crs}; keine sichere Umrechnung."
        elif wer == "Grundstück":
            geo = _transformiert(geo, crs, plan.crs)
        else:
            def um(g, von=crs):
                return g if g.is_empty else _transformiert(g, von, plan.crs)
            modell = replace(modell, umriss=um(modell.umriss),
                             uebergangen=[replace(u, grundriss=um(u.grundriss)) for u in modell.uebergangen],
                             geschosse=[replace(s, umriss=um(s.umriss), durchgehend=um(s.durchgehend),
                                                daneben=um(s.daneben)) for s in modell.geschosse],
                             teile=[(um(p), z) for p, z in modell.teile])
    if modell.georeferenziert and modell.crs is None and not any("--versatz" in w for w in modell.warnungen):
        grund = grund or "Das Bezugssystem des Modells ist nicht angegeben."
    grund = grund or _sperrgrund(plan, modell, geo)
    zusatz = [TEXTHINWEIS, *grundstueck.hinweise]
    if grund:
        return Ergebnisse([Ergebnis(r, OFFEN, rechenweg=grund, hinweise=[grund, *zusatz]) for r in REGELN],
                          vorbehalte=plan.vorbehalte)
    x = _Lage(plan, modell, geo, optionen)
    ergebnisse = [f(x) for f in (_baugrenze, _baulinie, _grz, _gfz, _vollgeschosse, _gebaeudehoehe)]
    warnungen, vorbehalte = _uebrige_planinhalte(x)
    for e in ergebnisse:
        # Ein Zweifel am Modell oder an nicht ausgewerteten Planinhalten verhindert nur "erfüllt". Gilt aber die
        # Festsetzung selbst nicht sicher, ist auch ein Verstoß nicht sicher.
        zweifel = [g for regeln, g in [*modell.zweifel, *plan.zweifel] if e.regel in regeln]
        zweifel += x.gruende.get(e.regel, [])
        unsicher = x.benutzt.get(e.regel, [])
        if (zweifel and e.status == ERFUELLT) or (unsicher and e.status != OFFEN):
            e.status, e.geometrie = OFFEN, None
            e.hinweise = [*unsicher, *zweifel, *e.hinweise]
        else:
            e.hinweise += [*unsicher, *zweifel]
        e.hinweise = list(dict.fromkeys([*e.hinweise, *x.hinweise.get(e.regel, []), *zusatz]))
    return Ergebnisse(ergebnisse, warnungen, [*plan.vorbehalte, *vorbehalte])
