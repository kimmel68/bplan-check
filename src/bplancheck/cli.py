"""Kommandozeile: bplancheck pruefe | beispiel | fenster.

fuehre_aus() ist die gemeinsame Schicht für Kommandozeile, Fenster und QGIS-Plugin.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from shapely.geometry import mapping

from .auswertung import erstelle
from .beispiel import BeispielFehler, erzeuge_beispiel, erzeuge_beispiel_paket
from .bcf import schreibe_bcf
from .bericht import schreibe_html, schreibe_pdf
from .ebenen import EBENEN, schreibe_geojson, schreibe_gpkg, schreibe_stile
from .festsetzungen import FestsetzungFehler, handeingaben, lies_festsetzungen, wende_an
from .grundstueck import GrundstueckFehler, lies_grundstueck
from .ifcmodell import ModellFehler, lies_modell
from .regeln import OFFEN, TEXTHINWEIS, VERLETZT, Optionen, pruefe
from .xplan import PlanFehler, lies_plan

# alle Dateien, die ein Lauf im Ausgabeordner anlegen kann
AUSGABEN = ("ergebnis.json", "bericht.html", "bericht.pdf", "ebenen.gpkg", "verstoesse.geojson", "verstoesse.bcf",
            *(f"{name}.qml" for name in EBENEN))
EXITCODES = """Exitcodes von pruefe:
  0  alle sechs Regeln geprüft und erfüllt
  1  mindestens eine Regel verletzt
  2  Fehler, es gibt kein Ergebnis
  3  kein Verstoß gefunden, aber nicht alle Regeln prüfbar"""


class Bedienfehler(Exception):
    pass


@dataclass
class Lauf:
    """Ergebnis einer Prüfung und die Pfade der geschriebenen Dateien."""
    ausgabe: Path
    ergebnisse: list
    warnungen: list
    auswertung: object = None
    dateien: list = field(default_factory=list)

    @property
    def verletzt(self) -> int:
        return sum(1 for e in self.ergebnisse if e.status == VERLETZT)

    @property
    def nicht_pruefbar(self) -> int:
        return sum(1 for e in self.ergebnisse if e.status == OFFEN)

    @property
    def exitcode(self) -> int:
        return 1 if self.verletzt else 3 if self.nicht_pruefbar else 0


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
    a = sub.add_parser("pruefe", help="Modell prüfen", epilog=EXITCODES,
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--plan", "--ifc", "--grundstueck", "--ausgabe"):
        a.add_argument(name, required=True)
    a.add_argument("--versatz", type=_versatz, help="ost,nord,drehung_grad,hoehe (ohne Georeferenz im Modell)")
    a.add_argument("--gelaendehoehe", type=_zahl, help="Gelände in m über NHN, für Höhen über Gelände")
    a.add_argument("--bezugshoehe", type=_zahl, help="Bezugspunkt in m über NHN, für Höhen über Straße, Gehweg, "
                                                     "Erdgeschossfußboden oder einem Bezugspunkt des Plans")
    a.add_argument("--vollgeschosse", type=_anzahl)
    a.add_argument("--vollgeschoss-hoehe", type=_zahl, default=2.30)
    a.add_argument("--vollgeschoss-anteil", type=_zahl, default=2 / 3)
    a.add_argument("--festsetzungen", help="JSON mit fehlenden Werten (GRZ, GFZ, Z, Zzwingend, hoehe)")
    a.add_argument("--nur-json", action="store_true", help="nur ergebnis.json schreiben")
    b = sub.add_parser("beispiel", help="Beispielmodelle erzeugen")
    b.add_argument("ordner")
    b.add_argument("--plan", help="eigener Plan; ohne Angabe das Beispiel aus dem Paket")
    sub.add_parser("fenster", help="Fenster für die Prüfung ohne Kommandozeile starten")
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
        for h in e.hinweise:
            if h not in (e.rechenweg, TEXTHINWEIS):
                print(f"  Hinweis: {h}")


def _ergebnis_json(pfad, plan, modell, ergebnisse, warnungen, auswertung):
    daten = {
        "plan": plan.name, "crs": plan.crs, "georeferenziert": modell.georeferenziert,
        "gesamturteil": auswertung.gesamturteil, "vorbehalte": auswertung.vorbehalte, "warnungen": warnungen,
        "ergebnisse": [{"regel": e.regel, "status": e.status, "ist": e.ist, "soll": e.soll,
                        "einheit": e.einheit, "rechenweg": e.rechenweg, "hinweise": e.hinweise,
                        "geometrie": None if e.geometrie is None or e.geometrie.is_empty
                        else mapping(e.geometrie)} for e in ergebnisse],
    }
    pfad.write_text(json.dumps(daten, ensure_ascii=False, indent=2), encoding="utf-8")


def _tausche(neu: Path, ausgabe: Path) -> list:
    """Ersetzt die Dateien des letzten Laufs durch die neuen, ganz oder gar nicht."""
    alt = neu / "alt"
    alt.mkdir()
    getan = []  # (Pfad jetzt, Pfad vorher), um alles zurückzunehmen
    ziel = ausgabe
    try:
        for name in AUSGABEN:
            ziel = ausgabe / name
            if ziel.exists():
                ziel.replace(alt / name)
                getan.append((alt / name, ziel))
        dateien = []
        for name in AUSGABEN:
            ziel = ausgabe / name
            if (neu / name).exists():
                (neu / name).replace(ziel)
                getan.append((ziel, neu / name))
                dateien.append(ziel)
    except OSError:
        for jetzt, vorher in reversed(getan):
            jetzt.replace(vorher)
        alt.rmdir()
        raise Bedienfehler(f"{ziel} ist gesperrt, wahrscheinlich in einem anderen Programm geöffnet. Bitte dort "
                           "schließen oder einen anderen Ausgabeordner wählen. Die Ergebnisse des letzten Laufs sind "
                           "unverändert.") from None
    shutil.rmtree(alt, ignore_errors=True)
    return dateien


def fuehre_aus(plan_pfad, ifc_pfad, grundstueck_pfad, ausgabe, *, versatz=None, gelaendehoehe=None,
               vollgeschosse=None, vollgeschoss_hoehe=2.30, vollgeschoss_anteil=2 / 3, festsetzungen=None,
               nur_json=False, bezugshoehe=None) -> Lauf:
    """Prüft das Modell und schreibt alle Ausgaben. Wirft die Fehler der Eingabeschichten."""
    opt = Optionen(gelaendehoehe, vollgeschosse, vollgeschoss_hoehe, vollgeschoss_anteil, bezugshoehe)
    if opt.vollgeschoss_hoehe <= 0 or not 0 < opt.vollgeschoss_anteil <= 1:
        raise Bedienfehler("Vollgeschoss-Höhe muss positiv sein, der Anteil zwischen 0 und 1 liegen.")
    plan = lies_plan(plan_pfad)
    wende_an(plan, festsetzungen)
    grundstueck = lies_grundstueck(grundstueck_pfad)
    modell = lies_modell(ifc_pfad, versatz=versatz)
    ergebnisse = pruefe(plan, modell, grundstueck, opt)
    warnungen = plan.warnungen + ergebnisse.warnungen + modell.warnungen + grundstueck.hinweise
    auswertung = erstelle(plan, modell, grundstueck, ergebnisse, opt,
                          modell_datei=Path(ifc_pfad).name, grundstueck_datei=Path(grundstueck_pfad).name,
                          warnungen=warnungen, handeingaben=handeingaben(plan), vorbehalte=ergebnisse.vorbehalte)
    ausgabe = Path(ausgabe)
    lauf = Lauf(ausgabe=ausgabe, ergebnisse=ergebnisse, warnungen=warnungen, auswertung=auswertung)
    # Erst alles daneben schreiben: Bricht der Lauf ab, bleibt das letzte Ergebnis ganz.
    neu = ausgabe / f".neu-{uuid.uuid4().hex[:8]}"
    neu.mkdir(parents=True)
    try:
        _ergebnis_json(neu / "ergebnis.json", plan, modell, ergebnisse, warnungen, auswertung)
        if not nur_json:
            schreibe_html(neu / "bericht.html", auswertung)
            schreibe_pdf(neu / "bericht.pdf", auswertung)
            schreibe_gpkg(neu / "ebenen.gpkg", auswertung)
            schreibe_geojson(neu / "verstoesse.geojson", auswertung)
            schreibe_stile(neu)
            if lauf.verletzt and modell.georeferenziert:
                schreibe_bcf(neu / "verstoesse.bcf", auswertung)
        lauf.dateien = _tausche(neu, ausgabe)
    finally:
        if not (neu / "alt").exists():  # sonst liegt darin noch das letzte Ergebnis
            shutil.rmtree(neu, ignore_errors=True)
    return lauf


def _pruefen(args):
    festsetzungen = lies_festsetzungen(args.festsetzungen) if args.festsetzungen else None
    lauf = fuehre_aus(args.plan, args.ifc, args.grundstueck, args.ausgabe, versatz=args.versatz,
                      gelaendehoehe=args.gelaendehoehe, vollgeschosse=args.vollgeschosse,
                      vollgeschoss_hoehe=args.vollgeschoss_hoehe, vollgeschoss_anteil=args.vollgeschoss_anteil,
                      festsetzungen=festsetzungen, nur_json=args.nur_json, bezugshoehe=args.bezugshoehe)
    for w in lauf.warnungen:
        print(f"Warnung: {w}")
    _tabelle(lauf.ergebnisse)
    print()
    print(lauf.auswertung.gesamturteil if lauf.auswertung else "")
    if not args.nur_json:
        print(f"Bericht: {lauf.ausgabe / 'bericht.html'} (und bericht.pdf)")
        print(f"Ebenen: {lauf.ausgabe / 'ebenen.gpkg'}")
    return lauf.exitcode


def main(argv=None):
    for strom in (sys.stdout, sys.stderr):
        if hasattr(strom, "reconfigure"):
            strom.reconfigure(errors="replace")
    try:
        args = _parser().parse_args(argv)
        if args.befehl == "beispiel":
            if args.plan:
                ordner = erzeuge_beispiel(args.plan, args.ordner)
            else:
                ordner = erzeuge_beispiel_paket(args.ordner)
            print(f"Beispiel geschrieben nach {ordner}: passend.ifc, falsch.ifc, grundstueck.geojson")
            return 0
        if args.befehl == "fenster":
            from .fenster import starte
            starte()
            return 0
        return _pruefen(args)
    except (Bedienfehler, PlanFehler, ModellFehler, GrundstueckFehler, BeispielFehler,
            FestsetzungFehler) as e:
        meldung = str(e)
    except OSError as e:
        meldung = f"Datei kann nicht gelesen oder geschrieben werden: {e.filename or ''} {e.strerror or ''}"
    except Exception as e:  # fremde Dateien: nie ein Traceback
        meldung = f"Die Eingaben konnten nicht verarbeitet werden ({e.__class__.__name__}: {e})"
    print("Fehler: " + " ".join(meldung.split()), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
