"""Eine Datenstruktur für Bericht, Ebenen und BCF.

Alle Geometrien stehen danach im Bezugssystem des Plans (Modell und Grundstück werden dorthin umgerechnet).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from shapely.geometry.base import BaseGeometry

from . import __version__
from .regeln import ERFUELLT, ETRS89, OFFEN, VERLETZT, _transformiert

REGEL_NAMEN = {"baugrenze": "Baugrenze", "baulinie": "Baulinie", "grz": "GRZ", "gfz": "GFZ",
               "vollgeschosse": "Vollgeschosse", "gebaeudehoehe": "Gebäudehöhe"}
STATUS_WORT = {ERFUELLT: "erfüllt", VERLETZT: "verletzt", OFFEN: "nicht prüfbar"}


def zahl(wert, nachkommastellen: int = 2, einheit: str = "") -> str:
    """Deutsche Zahl: 0,2167 und 1.234,50 m²."""
    if wert is None:
        return "–"
    text = f"{wert:,.{nachkommastellen}f}".replace(",", "§").replace(".", ",").replace("§", ".")
    return f"{text} {einheit}".rstrip()


def deutsch(text: str) -> str:
    """Punkt-Dezimalzahlen aus den Rechenwegen auf deutsche Schreibweise umstellen (Datumsangaben bleiben)."""
    return re.sub(r"(?<![\d.])(\d+)\.(\d+)(?!\d|\.\d)", r"\1,\2", text or "")


def nachkommastellen(einheit: str) -> int:
    if einheit in ("m²", "m"):
        return 2
    if einheit == "Vollgeschosse":
        return 0
    return 4


@dataclass
class Auswertung:
    plan: object                 # xplan.Plan
    modell: object               # ifcmodell.Modell (Geometrie im Planbezugssystem nach erstelle())
    grundstueck: BaseGeometry    # Grundstück im Planbezugssystem
    grundstueck_crs: str | None
    ergebnisse: list
    optionen: object
    modell_datei: str
    grundstueck_datei: str
    umriss: BaseGeometry         # Gebäudeumriss im Planbezugssystem
    bauteile: list               # (IfcGuid, Grundriss) im Planbezugssystem
    handeingaben: dict = field(default_factory=dict)  # Regel -> Texte
    warnungen: list = field(default_factory=list)
    vorbehalte: list = field(default_factory=list)    # Kurztexte: gilt trotz Urteil nicht als geprüft
    datum: date = field(default_factory=date.today)
    version: str = __version__

    @property
    def zaehlung(self) -> dict:
        z = {ERFUELLT: 0, VERLETZT: 0, OFFEN: 0}
        for e in self.ergebnisse:
            z[e.status] += 1
        return z

    @property
    def verletzt(self) -> int:
        return self.zaehlung[VERLETZT]

    @property
    def nicht_pruefbar(self) -> int:
        return self.zaehlung[OFFEN]

    @property
    def erfuellt(self) -> int:
        return self.zaehlung[ERFUELLT]

    @property
    def gesamturteil(self) -> str:
        return self._urteil() + (f" Achtung: {'; '.join(self.vorbehalte)}." if self.vorbehalte else "")

    def _urteil(self) -> str:
        v, o = self.verletzt, self.nicht_pruefbar
        if v:
            text = f"Verstoß gefunden: {v} {'Regel' if v == 1 else 'Regeln'} verletzt"
            if o:
                text += f", {o} {'Regel' if o == 1 else 'Regeln'} nicht prüfbar"
            return text + "."
        if o:
            return f"Kein Verstoß gefunden, aber {o} {'Regel' if o == 1 else 'Regeln'} nicht prüfbar."
        return "Alle sechs Regeln erfüllt."


def _in_plan(geometrie, crs, plan_crs):
    if geometrie is None or geometrie.is_empty or crs is None or plan_crs is None or crs == plan_crs:
        return geometrie
    if crs in ETRS89 and plan_crs in ETRS89:
        return _transformiert(geometrie, crs, plan_crs)
    return geometrie


def erstelle(plan, modell, grundstueck, ergebnisse, optionen, *, modell_datei, grundstueck_datei,
             warnungen, handeingaben=None, vorbehalte=()) -> Auswertung:
    """Baut die Auswertung. grundstueck ist ein Grundstueck-Objekt (geometrie, crs)."""
    handeingaben = handeingaben or {}
    for e in ergebnisse:
        texte = handeingaben.get(e.regel)
        if texte:
            e.hinweise.append("Wert von Hand eingegeben (nicht aus dem Plan): " + "; ".join(texte) + ".")
    grund = _in_plan(grundstueck.geometrie, grundstueck.crs, plan.crs)
    umriss = _in_plan(modell.umriss, modell.crs, plan.crs)
    bauteile = [(guid, _in_plan(g, modell.crs, plan.crs)) for guid, g in getattr(modell, "bauteile", [])]
    return Auswertung(plan=plan, modell=modell, grundstueck=grund, grundstueck_crs=plan.crs,
                      ergebnisse=ergebnisse, optionen=optionen, modell_datei=modell_datei,
                      grundstueck_datei=grundstueck_datei, umriss=umriss, bauteile=bauteile,
                      handeingaben=handeingaben, warnungen=list(warnungen), vorbehalte=list(vorbehalte))


def status_wort(status: str) -> str:
    return STATUS_WORT[status]


def regel_name(regel: str) -> str:
    return REGEL_NAMEN[regel]
