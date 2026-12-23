"""Festsetzungen von Hand: fehlende Werte des Plans ergänzen, Planwerte nie überschreiben.

Die JSON-Datei hat die Form {"grundstueck": {...}, "<gml:id>": {...}}. Erlaubte Namen: GRZ, GFZ, Z,
Zzwingend und hoehe (Objekt mit h, optional hoehenbezug und bezugspunkt).
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

GANZ = ("Z", "Zzwingend")
BAUGEBIET = ("GRZ", "GFZ")
# JSON-Name -> Schlüssel im Plan (xplan.py)
PLANSCHLUESSEL = {"GRZ": "GRZ", "GFZ": "GFZ", "Z": "Z", "Zzwingend": "Zzwingend", "hoehe": "hoehen"}
# Regel, die einen von Hand ergänzten Wert verwendet
REGEL = {"GRZ": "grz", "GFZ": "gfz", "Z": "vollgeschosse", "Zzwingend": "vollgeschosse", "hoehen": "gebaeudehoehe"}


class FestsetzungFehler(Exception):
    """Festsetzungsdatei ist nicht lesbar oder hat einen falschen Aufbau."""


def _zahl(wert, name):
    if isinstance(wert, bool) or not isinstance(wert, (int, float)) or not math.isfinite(wert) or wert < 0:
        raise FestsetzungFehler(f"Festsetzung {name} braucht eine Zahl von 0 oder mehr, nicht {wert!r}.")
    return int(wert) if name in GANZ else float(wert)


def _pruefe(name, wert):
    """Prüft einen Eintrag und liefert (Planschlüssel, Wert in Planform)."""
    if name not in PLANSCHLUESSEL:
        raise FestsetzungFehler(f"Unbekannte Festsetzung {name!r}; erlaubt sind GRZ, GFZ, Z, Zzwingend, hoehe.")
    if name == "hoehe":
        if not isinstance(wert, dict) or "h" not in wert:
            raise FestsetzungFehler("Festsetzung hoehe braucht ein Objekt mit dem Feld h (in m).")
        eintrag = {"h": _zahl(wert["h"], "hoehe.h")}
        for feld in ("hoehenbezug", "bezugspunkt"):
            if wert.get(feld) is not None:
                eintrag[feld] = str(wert[feld])
        return "hoehen", eintrag
    return name, _zahl(wert, name)


def lies_festsetzungen(pfad) -> dict:
    try:
        daten = json.loads(Path(pfad).read_text(encoding="utf-8-sig"))
    except OSError as e:
        raise FestsetzungFehler(f"Festsetzungsdatei kann nicht gelesen werden: {pfad} ({e.strerror})") from None
    except json.JSONDecodeError as e:
        raise FestsetzungFehler(f"Festsetzungsdatei ist kein gültiges JSON (Zeile {e.lineno}): {pfad}") from None
    if not isinstance(daten, dict):
        raise FestsetzungFehler('Festsetzungsdatei muss ein JSON-Objekt sein, z. B. {"grundstueck": {"GFZ": 0.8}}.')
    for schluessel, werte in daten.items():
        if not isinstance(werte, dict):
            raise FestsetzungFehler(f"Festsetzungen für {schluessel!r} müssen ein Objekt sein.")
        for name, wert in werte.items():
            _pruefe(name, wert)
    return daten


def _text(name, wert):
    if name == "hoehen":
        return f"{wert['h']:g} m".replace(".", ",")
    return f"{wert:g}".replace(".", ",")


def _gleich(name, alt, neu):
    if name == "hoehen":
        return len(alt) > 0 and any(abs(h.get("h", math.nan) - neu["h"]) < 1e-9 for h in alt)
    return abs(alt - neu) < 1e-9


def wende_an(plan, festsetzungen: dict | None) -> list:
    """Ergänzt fehlende Werte im Plan (in place). Planwerte bleiben, Widersprüche werden gemeldet."""
    warnungen: list = []
    if not festsetzungen:
        return warnungen
    alle = [*plan.baugebiete, *plan.uebf]
    ids = {f.id: f for f in alle}

    def setze(flaeche, name, wert, quelle):
        if name in flaeche.werte:
            if not _gleich(name, flaeche.werte[name], wert):
                warnungen.append(f"Festsetzung {_anzeige(name)} = {_text(name, wert)} für {quelle} "
                                 "widerspricht dem Planwert und wird nicht übernommen; es gilt der Planwert.")
            return
        if name == "hoehen":
            flaeche.werte["hoehen"] = [wert]
        else:
            flaeche.werte[name] = wert
        flaeche.handwerte.add(name)

    for schluessel, werte in festsetzungen.items():
        if schluessel == "grundstueck":
            for name, wert in werte.items():
                pname, pwert = _pruefe(name, wert)
                vorhanden = [f for f in alle if pname in f.werte]
                if vorhanden:
                    for f in vorhanden:
                        setze(f, pname, pwert, f"das ganze Grundstück ({f.id})")
                    continue
                ziele = plan.baugebiete if pname in BAUGEBIET else plan.uebf
                if not ziele:
                    warnungen.append(f"Festsetzung {_anzeige(pname)} kann nicht übernommen werden: "
                                     "der Plan hat keine passende Fläche.")
                    continue
                for f in ziele:
                    setze(f, pname, copy.deepcopy(pwert), f"das ganze Grundstück ({f.id})")
        else:
            flaeche = ids.get(schluessel)
            if flaeche is None:
                warnungen.append(f"Festsetzungen für {schluessel!r}: diese gml:id kommt im Plan nicht vor; "
                                 "die Festsetzung wird ignoriert.")
                continue
            for name, wert in werte.items():
                pname, pwert = _pruefe(name, wert)
                setze(flaeche, pname, copy.deepcopy(pwert), flaeche.id)
    plan.warnungen += warnungen
    return warnungen


def _anzeige(pname):
    return "hoehe" if pname == "hoehen" else pname


def handeingaben(plan) -> dict:
    """Regel -> Texte, welche Werte von Hand eingegeben wurden."""
    aus: dict = {}
    for f in [*plan.baugebiete, *plan.uebf]:
        for name in sorted(f.handwerte):
            aus.setdefault(REGEL[name], []).append(f"{_anzeige(name)} = {_text(name, f.werte[name] if name != 'hoehen' else f.werte['hoehen'][0])} je Fläche {f.id}")
    return aus
