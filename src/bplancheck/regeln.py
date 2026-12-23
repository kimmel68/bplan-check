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
from .ifcmodell import vereinige

ERFUELLT, VERLETZT, OFFEN = "erfuellt", "verletzt", "nicht_pruefbar"
REGELN = ("baugrenze", "baulinie", "grz", "gfz", "vollgeschosse", "gebaeudehoehe")
ETRS89 = {"EPSG:25831", "EPSG:25832", "EPSG:25833", "EPSG:4647", "EPSG:5650"}
TEXTHINWEIS = "Textliche Festsetzungen (Ausnahmen, Abweichungen) werden nicht ausgewertet."
EPS_REL = 1e-6   # nur Rechenungenauigkeit
EPS_H = 0.001    # m


@dataclass
class Optionen:
    gelaendehoehe: float | None = None
    vollgeschosse: int | None = None
    vollgeschoss_hoehe: float = 2.30
    vollgeschoss_anteil: float = 2 / 3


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


class _Lage:
    """Gemeinsame Daten aller Regeln."""

    def __init__(self, plan, modell, grundstueck, optionen):
        self.plan, self.modell, self.grundstueck, self.opt = plan, modell, grundstueck, optionen
        self.umriss = modell.umriss
        self.uebf_getroffen = [u for u in plan.uebf if u.geometrie.intersection(self.umriss).area > 0.05]

    def bg_unter(self, geo):
        return [b for b in self.plan.baugebiete if b.geometrie.intersection(geo).area > 0.05]

    def werte(self, uebf, bg, familie):
        """Werte einer Familie: überbaubare Fläche geht vor Baugebiet."""
        for quelle in (uebf, bg):
            if quelle is not None:
                w = {k: quelle.werte[k] for k in familie if k in quelle.werte}
                if w:
                    return w
        return {}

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


def _baugrenze(x):
    plan, umriss = x.plan, x.umriss
    if not any(u.geometrie.intersection(x.grundstueck).area > 0.5 for u in plan.uebf):
        return _offen("baugrenze", "Keine überbaubare Grundstücksfläche im Grundstück festgesetzt.")
    flaeche = shapely.union_all([u.geometrie for u in plan.uebf])
    zulaessig = flaeche.buffer(0.02, join_style="mitre")
    draussen = umriss.difference(zulaessig)
    if draussen.area > 1e-6:
        ganz = umriss.difference(flaeche)
        punkte = shapely.get_coordinates(shapely.segmentize(ganz, 0.1))
        tiefe = float(shapely.distance(shapely.points(punkte), flaeche).max())
        return Ergebnis(
            "baugrenze", VERLETZT, ist=round(ganz.area, 4), soll=0, einheit="m²",
            rechenweg=f"Gebäudeumriss {umriss.area:.2f} m², davon außerhalb der überbaubaren Flächen "
                      f"{ganz.area:.2f} m², größte Tiefe {tiefe:.2f} m (Toleranz 0,02 m).",
            hinweise=["Ein geringfügiges Vortreten von Gebäudeteilen kann nach § 23 BauNVO zugelassen werden."],
            geometrie=ganz)
    if x.modell.sonstiges.difference(zulaessig).area > 0.01:
        return _offen("baugrenze", "Der Umriss liegt innerhalb, aber andere Bauteile (z. B. Träger, Treppen, "
                                   "Proxy-Elemente) ragen über die überbaubare Fläche hinaus.")
    return Ergebnis("baugrenze", ERFUELLT, ist=0.0, soll=0, einheit="m²",
                    rechenweg=f"Gebäudeumriss {umriss.area:.2f} m² liegt innerhalb der überbaubaren Flächen "
                              "(Toleranz 0,02 m).")


def _baulinie(x):
    gs = x.grundstueck.buffer(0.05)
    linien = []
    for b in x.plan.baulinien:
        for teil in getattr(b.geometrie, "geoms", [b.geometrie]):
            drin = teil.intersection(gs)
            for stueck in getattr(drin, "geoms", [drin]):
                if stueck.geom_type == "LineString" and stueck.length > 0.5:
                    linien.append(stueck)
    if not linien:
        return _offen("baulinie", "keine Baulinie festgesetzt")
    rand = x.umriss.boundary
    zone = rand.buffer(0.05)
    ecken = shapely.points(shapely.get_coordinates(shapely.segmentize(rand, 0.25)))
    stati, texte, verletzt, kontakt_summe, laenge_summe = [], [], [], 0.0, 0.0
    for linie in linien:
        kontakt = linie.intersection(zone).length
        # Frontbreite des Gebäudes in Richtung der Linie
        lagen = shapely.line_locate_point(linie, ecken)
        front = float(lagen.max() - lagen.min())
        kontakt_summe += kontakt
        laenge_summe += linie.length
        texte.append(f"Kontakt {kontakt:.2f} m von {linie.length:.2f} m Baulinie im Grundstück "
                     f"(Gebäudebreite entlang der Linie {front:.2f} m)")
        if kontakt < 0.5:
            stati.append(VERLETZT)
            verletzt.append(linie)
        elif kontakt < front - 0.15:
            stati.append(OFFEN)
        else:
            stati.append(ERFUELLT)
    status = _schlechtester(stati)
    hinweise = []
    if status == OFFEN:
        hinweise.append("Der Umriss liegt nur teilweise auf der Baulinie; ob das Zurücktreten zulässig ist, "
                        "ist eine Ermessensfrage.")
    return Ergebnis("baulinie", status, ist=round(kontakt_summe, 3), soll=round(laenge_summe, 3), einheit="m",
                    rechenweg="; ".join(texte) + " (Toleranz 0,05 m).", hinweise=hinweise,
                    geometrie=shapely.union_all(verletzt) if verletzt else None)


def _verhaeltnis(x, regel, rel, ab, flaeche_ist, flaeche_max, hinweise, sperre=None):
    """GRZ/GFZ samt absolutem Wert GR/GF."""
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
    stati, texte, ist_aus, soll_aus, einheit = [], [], None, None, ""
    for i, (name, fam) in enumerate(zip((rel, ab), familien)):
        w = werte[i]
        if not w:
            continue
        if i == 0:
            flaechen = x.plan.baugebiete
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
            ist, gross, e = flaeche_ist / anrechenbar, flaeche_max / anrechenbar, ""
            text = f"{rel} = {flaeche_ist:.2f} m² / {anrechenbar:.2f} m² = {ist:.4f}"
        else:
            ist, gross, e = flaeche_ist, flaeche_max, "m²"
            text = f"{ab} = {ist:.2f} m²"
        oben = [w[k] for k in (fam[0], fam[2]) if k in w]
        unten = w.get(fam[1])
        verletzt = any(_ueber(ist, o) for o in oben) or (unten is not None and _unter(gross, unten))
        zweifel = not verletzt and (any(_ueber(gross, o) for o in oben)
                                    or (unten is not None and _unter(ist, unten)))
        status = VERLETZT if verletzt else OFFEN if zweifel else ERFUELLT
        if zweifel:
            hinweise.append("Der Umriss hat Innenhöfe oder Lücken; ob sie zur Fläche zählen, ist unklar.")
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


def _vollgeschosse_zaehlen(x):
    """(Liste (Geschoss, ist_vollgeschoss), Rechenweg, zaehlt_oberstes_nur_ueber_Oberkante)."""
    ober = sorted((g for g in x.modell.geschosse if g.oberirdisch), key=lambda g: g.hoehe)
    liste, texte, dach = [], [], False
    for i, g in enumerate(ober):
        naechste = ober[i + 1].hoehe if i + 1 < len(ober) else x.modell.oberkante
        hoch = naechste - g.hoehe
        flaeche = g.umriss.area
        anteil_ok = i == 0 or flaeche >= x.opt.vollgeschoss_anteil * ober[i - 1].umriss.area - 0.01
        voll = flaeche > 0 and hoch >= x.opt.vollgeschoss_hoehe - EPS_H and anteil_ok
        liste.append((g, voll))
        texte.append(f"{g.name}: Höhe {hoch:.2f} m, {flaeche:.2f} m² -> "
                     f"{'Vollgeschoss' if voll else 'kein Vollgeschoss'}")
        if voll and i == len(ober) - 1 and x.modell.dach_geneigt:
            dach = True
    n = x.opt.vollgeschosse
    if n is not None:
        groesste = sorted(range(len(liste)), key=lambda i: -liste[i][0].umriss.area)[:n]
        liste = [(g, i in groesste) for i, (g, _) in enumerate(liste)]
        texte = [f"Vollgeschosse vorgegeben (Option vollgeschosse = {n})"]
        dach = False
    return liste, "; ".join(texte), dach


def _gfz(x):
    liste, weg, _ = _vollgeschosse_zaehlen(x)
    voll = [g.umriss for g, v in liste if v]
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
    erg = _verhaeltnis(x, "gfz", "GFZ", "GF", sum(g.area for g in voll),
                       sum(_gefuellt(g).area for g in voll), hinweise, sperre)
    erg.rechenweg = f"{erg.rechenweg} [{weg}]"
    return erg


def _grz(x):
    hinweise = ["Garagen, Stellplätze, Zufahrten und Nebenanlagen sind nicht enthalten (§ 19 Abs. 4 BauNVO)."]
    return _verhaeltnis(x, "grz", "GRZ", "GR", x.umriss.area, _gefuellt(x.umriss).area, hinweise)


def _vollgeschosse(x):
    liste, weg, dach = _vollgeschosse_zaehlen(x)
    n_vorgabe = x.opt.vollgeschosse
    ergebnisse = []  # (status, ist, soll, text, fläche)
    familie = ("Z", "Zzwingend", "Zmin", "Zmax")
    for flaeche, u, b in x.stuecke_mit(familie):
        w = x.werte(u, b, familie)
        if n_vorgabe is not None:
            n = n_vorgabe
        else:
            n = sum(1 for g, voll in liste if voll and g.umriss.intersection(flaeche).area > 0.5)
        if not w:
            ergebnisse.append((OFFEN, n, None, f"{n} Vollgeschosse, für diesen Teil keine Festsetzung", None))
            continue
        oben = [w[k] for k in ("Z", "Zmax") if k in w]
        verletzt = any(n > o for o in oben)
        teile = [f"höchstens {o}" for o in oben]
        if "Zzwingend" in w:
            verletzt |= n != w["Zzwingend"]
            teile.append(f"zwingend {w['Zzwingend']}")
        if "Zmin" in w:
            verletzt |= n < w["Zmin"]
            teile.append(f"mindestens {w['Zmin']}")
        status = VERLETZT if verletzt else ERFUELLT
        if status == ERFUELLT and dach and ("Zzwingend" in w or "Zmin" in w):
            status = OFFEN
            teile.append("oberstes Geschoss liegt unter geneigtem Dach, Vollgeschoss unsicher")
        soll = w.get("Zzwingend", min(oben) if oben else w.get("Zmin"))
        ergebnisse.append((status, n, soll, f"{n} Vollgeschosse, {', '.join(teile)}", flaeche))
    return _zusammen("vollgeschosse", ergebnisse, "Vollgeschosse", weg,
                     ["Die Vollgeschoss-Definition ist Landesrecht (Optionen vollgeschoss_hoehe, "
                      "vollgeschoss_anteil). Ob Kellergeschosse über das Gelände ragen, wird nicht geprüft."])


def _zusammen(regel, ergebnisse, einheit, weg, hinweise):
    """Mehrere Gebäudeteile: der strengste Verstoss zählt."""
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
        hinweise = [massgebend[3], *hinweise]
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
    if code in (1000, 1100, 1200):
        ist, art = nhn, f"Oberkante {nhn:.2f} m NHN"
    elif code is not None and code >= 2000:
        gelaende = x.opt.gelaendehoehe
        if gelaende is None:
            return OFFEN, None, None, "Höhe ist relativ festgesetzt; Option gelaendehoehe fehlt"
        ist, art = nhn - gelaende, f"Oberkante {nhn:.2f} m - Bezugshöhe {gelaende:.2f} m = {nhn - gelaende:.2f} m"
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


def _gebaeudehoehe(x):
    teile = x.modell.teile
    baum = shapely.STRtree([p for p, _ in teile]) if teile else None
    stuecke = x.stuecke_mit(("hoehen",))
    mehrere = len(x.uebf_getroffen) > 1
    ergebnisse = []
    for flaeche, u, b in stuecke:
        angaben = x.werte(u, b, ("hoehen",)).get("hoehen", [])
        innen = flaeche.buffer(-0.005)
        oben = [teile[i][1] for i in baum.query(innen, predicate="intersects")] if baum is not None else []
        lokal = float(max(oben)) if oben else x.modell.oberkante
        if not angaben:
            ergebnisse.append((OFFEN, None, None, "Für diesen Teil keine Höhe festgesetzt", None))
        for a in angaben:
            status, ist, soll, text = _hoehe(x, a, lokal)
            if status == ERFUELLT and mehrere and ("hMin" in a or "hZwingend" in a):
                status, text = OFFEN, text + " (Mindesthöhe bei mehreren Flächen nicht sicher prüfbar)"
            ergebnisse.append((status, ist, soll, text, flaeche))
    if all(e[2] is None for e in ergebnisse) and ergebnisse:
        texte = list(dict.fromkeys(e[3] for e in ergebnisse))
        return _offen("gebaeudehoehe", "; ".join(texte), einheit="m")
    return _zusammen("gebaeudehoehe", ergebnisse, "m", "",
                     ["Die Oberkante ist der höchste Punkt des Modells einschließlich Dach und Aufbauten."])


def _sperrgrund(plan, modell, grundstueck):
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


def pruefe(plan, modell, grundstueck, optionen=None) -> list:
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
            modell = replace(modell, umriss=um(modell.umriss), sonstiges=um(modell.sonstiges),
                             geschosse=[replace(s, umriss=um(s.umriss)) for s in modell.geschosse],
                             teile=[(um(p), z) for p, z in modell.teile])
    if modell.georeferenziert and modell.crs is None and not any("--versatz" in w for w in modell.warnungen):
        grund = grund or "Das Bezugssystem des Modells ist nicht angegeben."
    grund = grund or _sperrgrund(plan, modell, geo)
    zusatz = [TEXTHINWEIS, *grundstueck.hinweise]
    if grund:
        return [Ergebnis(r, OFFEN, rechenweg=grund, hinweise=[grund, *zusatz]) for r in REGELN]
    x = _Lage(plan, modell, geo, optionen)
    ergebnisse = [f(x) for f in (_baugrenze, _baulinie, _grz, _gfz, _vollgeschosse, _gebaeudehoehe)]
    for e in ergebnisse:
        gruende = [g for regeln, g in modell.zweifel if e.regel in regeln]
        if gruende and (e.status == ERFUELLT):
            e.status = OFFEN
            e.hinweise = gruende + e.hinweise
        e.hinweise += zusatz
    return ergebnisse
