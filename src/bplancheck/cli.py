"""Kommandozeile: bplancheck pruefe | beispiel."""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from shapely.geometry import mapping

from .beispiel import BeispielFehler, erzeuge_beispiel
from .grundstueck import GrundstueckFehler, lies_grundstueck
from .ifcmodell import ModellFehler, lies_modell
from .regeln import VERLETZT, Optionen, pruefe
from .xplan import PlanFehler, lies_plan


class Bedienfehler(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, meldung):
        raise Bedienfehler(f"Aufruf fehlerhaft ({meldung}). Hilfe: {self.prog} --help")


def _zahl(text):
    z = float(text.replace(",", "."))
    if not math.isfinite(z):
        raise ValueError
    return z


def _anzahl(text):
    n = int(text)
    if n < 0:
        raise ValueError
    return n


def _versatz(text):
    teile = [_zahl(t) for t in text.split(";" if ";" in text else ",")]
    if len(teile) != 4:
        raise ValueError
    return tuple(teile)


_zahl.__name__, _anzahl.__name__, _versatz.__name__ = "Zahl", "Anzahl", "ost,nord,drehung,hoehe"


def _parser():
    p = _Parser(prog="bplancheck", description="IFC4-Modell gegen XPlanGML-Bebauungsplan prüfen.")
    sub = p.add_subparsers(dest="befehl", required=True, parser_class=_Parser)
    a = sub.add_parser("pruefe", help="Modell prüfen")
    for name in ("--plan", "--ifc", "--grundstueck", "--ausgabe"):
        a.add_argument(name, required=True)
    a.add_argument("--versatz", type=_versatz, help="ost,nord,drehung_grad,hoehe")
    a.add_argument("--gelaendehoehe", type=_zahl, help="m über NHN")
    a.add_argument("--vollgeschosse", type=_anzahl)
    a.add_argument("--vollgeschoss-hoehe", type=_zahl, default=2.30)
    a.add_argument("--vollgeschoss-anteil", type=_zahl, default=2 / 3)
    b = sub.add_parser("beispiel", help="Beispielmodelle erzeugen")
    b.add_argument("ordner")
    b.add_argument("--plan", required=True)
    return p


def _tabelle(ergebnisse):
    zeilen = [("Regel", "Status", "Ist", "Soll", "Einheit")]
    for e in ergebnisse:
        zeilen.append((e.regel, e.status, "-" if e.ist is None else f"{e.ist:g}",
                       "-" if e.soll is None else f"{e.soll:g}", e.einheit or "-"))
    breite = [max(len(z[i]) for z in zeilen) for i in range(5)]
    for z in zeilen:
        print("  ".join(t.ljust(b) for t, b in zip(z, breite)).rstrip())
    for e in ergebnisse:
        print(f"\n{e.regel}: {e.rechenweg}")
        for h in e.hinweise[:-1] if e.hinweise else []:
            if h != e.rechenweg:
                print(f"  Hinweis: {h}")


def _pruefen(args):
    opt = Optionen(args.gelaendehoehe, args.vollgeschosse, args.vollgeschoss_hoehe, args.vollgeschoss_anteil)
    if opt.vollgeschoss_hoehe <= 0 or not 0 < opt.vollgeschoss_anteil <= 1:
        raise Bedienfehler("Vollgeschoss-Höhe muss positiv sein, der Anteil zwischen 0 und 1 liegen.")
    plan = lies_plan(args.plan)
    grundstueck = lies_grundstueck(args.grundstueck)
    modell = lies_modell(args.ifc, versatz=args.versatz)
    ergebnisse = pruefe(plan, modell, grundstueck, opt)
    daten = {
        "plan": plan.name, "crs": plan.crs, "georeferenziert": modell.georeferenziert,
        "warnungen": plan.warnungen + modell.warnungen + grundstueck.hinweise,
        "ergebnisse": [{"regel": e.regel, "status": e.status, "ist": e.ist, "soll": e.soll,
                        "einheit": e.einheit, "rechenweg": e.rechenweg, "hinweise": e.hinweise,
                        "geometrie": None if e.geometrie is None or e.geometrie.is_empty
                        else mapping(e.geometrie)} for e in ergebnisse],
    }
    ausgabe = Path(args.ausgabe)
    ausgabe.mkdir(parents=True, exist_ok=True)
    (ausgabe / "ergebnis.json").write_text(json.dumps(daten, ensure_ascii=False, indent=2), encoding="utf-8")
    for w in daten["warnungen"]:
        print(f"Warnung: {w}")
    _tabelle(ergebnisse)
    return 1 if any(e.status == VERLETZT for e in ergebnisse) else 0


def main(argv=None):
    for strom in (sys.stdout, sys.stderr):
        if hasattr(strom, "reconfigure"):
            strom.reconfigure(errors="replace")
    try:
        args = _parser().parse_args(argv)
        if args.befehl == "beispiel":
            ordner = erzeuge_beispiel(args.plan, args.ordner)
            print(f"Beispiel geschrieben nach {ordner}: passend.ifc, falsch.ifc, grundstueck.geojson")
            return 0
        return _pruefen(args)
    except (Bedienfehler, PlanFehler, ModellFehler, GrundstueckFehler, BeispielFehler) as e:
        meldung = str(e)
    except OSError as e:
        meldung = f"Datei kann nicht gelesen oder geschrieben werden: {e.filename or ''} {e.strerror or ''}"
    except Exception as e:  # fremde Dateien: nie ein Traceback
        meldung = f"Die Eingaben konnten nicht verarbeitet werden ({e.__class__.__name__}: {e})"
    print("Fehler: " + " ".join(meldung.split()), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
