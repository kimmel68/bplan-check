"""Hauptfenster: Startansicht und Ergebnisansicht. Die Prüfung läuft im Hintergrund, das Fenster bleibt bedienbar."""

from __future__ import annotations

import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QStackedWidget

from ..beispiel import PAKET_PLAN, BeispielFehler, erzeuge_beispiel_paket
from ..cli import Bedienfehler, fuehre_aus
from ..festsetzungen import FestsetzungFehler
from ..grundstueck import GrundstueckFehler
from ..ifcmodell import ModellFehler
from ..xplan import PlanFehler
from .eingabe import Eingabefehler, EingabeSeite
from .ergebnis import ErgebnisSeite
from .gestaltung import Fokusrahmen, richte_ein, setze_groesse
from .plan_ansicht import zeichne_plan

EIGENE_FEHLER = (Bedienfehler, PlanFehler, ModellFehler, GrundstueckFehler, BeispielFehler, FestsetzungFehler)
# Zu welchem Feld ein Fehler gehört und was dort hilft
HILFE = {
    PlanFehler: ("plan", "Gebraucht wird ein Bebauungsplan im Format XPlanGML, Version 5.2 bis 6.0."),
    ModellFehler: ("ifc", "Gebraucht wird ein Gebäudemodell im Format IFC4."),
    GrundstueckFehler: ("grundstueck", "Gebraucht wird die Grundstücksfläche als GeoJSON oder WKT."),
}


def fehlertext(fehler: Exception) -> str:
    """Was los ist und was hilft, ohne Fehlerklassen."""
    if isinstance(fehler, EIGENE_FEHLER):
        text = " ".join(str(fehler).split())
        return f"{text.rstrip('.')}. {HILFE[type(fehler)][1]}" if type(fehler) in HILFE else text
    if isinstance(fehler, OSError):
        return (f"Eine Datei kann nicht gelesen oder geschrieben werden: {fehler.filename or ''} "
                f"({fehler.strerror or fehler}). Ist sie in einem anderen Programm offen oder der Ordner "
                "schreibgeschützt?")
    return ("Die Dateien konnten nicht verarbeitet werden. Bitte prüfen, ob jede Datei im richtigen Feld steht "
            f"und vollständig ist. Meldung des Programms: {' '.join(str(fehler).split()) or type(fehler).__name__}")


class Hauptfenster(QMainWindow):
    _fertig = Signal(object, object)
    _gescheitert = Signal(object)

    def __init__(self, ausgabe_basis=None) -> None:
        super().__init__()
        self.setWindowTitle("B-Plan-Check (Beta)")
        self.ausgabe_basis = Path(ausgabe_basis) if ausgabe_basis else Path.home() / "B-Plan-Check"
        self.beschaeftigt = False
        self.letzter_ausgabeordner: Path | None = None
        self.letzter_fehler: str | None = None
        self._beispiel: str | None = None
        self._beginn = 0.0

        self.eingabe = EingabeSeite()
        self.ergebnis = ErgebnisSeite()
        self.seiten = QStackedWidget()
        self.seiten.addWidget(self.eingabe)
        self.seiten.addWidget(self.ergebnis)
        self.setCentralWidget(self.seiten)
        setze_groesse(self, 1280, 820)
        self.setAcceptDrops(True)
        self._fokus = Fokusrahmen(self)

        self._uhr = QTimer(self)
        self._uhr.setInterval(500)
        self._uhr.timeout.connect(self._zeige_dauer)
        self._fertig.connect(self._zeige_ergebnis)
        self._gescheitert.connect(self._zeige_fehler)
        self.eingabe.pruefen.connect(self.pruefen)
        self.eingabe.beispiel.connect(self.beispiel_starten)
        self.ergebnis.zurueck.connect(self.neue_pruefung)
        self.ergebnis.bericht.connect(lambda: self._oeffne("bericht.html"))
        self.ergebnis.pdf.connect(lambda: self._oeffne("bericht.pdf"))
        self.ergebnis.ordner.connect(lambda: self._oeffne(""))
        self.ergebnis.anderes_beispiel.connect(
            lambda: self.beispiel_starten("falsch" if self._beispiel == "passend" else "passend"))
        self.eingabe.dateien["plan"].knopf.setFocus()

    # ---- Dateien hineinziehen ---------------------------------------------------------------------
    def dragEnterEvent(self, ereignis) -> None:  # noqa: N802
        if ereignis.mimeData().hasUrls() and not self.beschaeftigt:
            ereignis.acceptProposedAction()

    def dropEvent(self, ereignis) -> None:  # noqa: N802
        pfade = [Path(u.toLocalFile()) for u in ereignis.mimeData().urls() if u.isLocalFile()]
        if self.eingabe.nimm_dateien(pfade):
            ereignis.acceptProposedAction()
            self.eingabe.zeige_fehler("")
            self.seiten.setCurrentWidget(self.eingabe)
        else:
            self.eingabe.zeige_fehler("Diese Dateien passen zu keinem Feld. Gebraucht werden ein Bebauungsplan "
                                      "(.gml), ein Gebäudemodell (.ifc) und ein Grundstück (.geojson).")

    # ---- Prüfung ------------------------------------------------------------------------------------
    def pruefen(self) -> None:
        if self.beschaeftigt:
            return
        self.eingabe.zeige_fehler("")
        try:
            werte = self.eingabe.werte()
        except Eingabefehler as fehler:
            self.eingabe.zeige_eingabefehler(fehler)
            return
        self._beispiel = None
        ordner = self.eingabe.ausgabe.text().strip()
        self._starte(werte, Path(ordner) if ordner
                     else self.ausgabe_basis / datetime.now().strftime("pruefung-%Y%m%d-%H%M%S"))

    def beispiel_starten(self, art: str = "passend") -> None:
        """Legt das Beispiel aus dem Paket an, trägt es ein und prüft es."""
        if self.beschaeftigt:
            return
        self.eingabe.zeige_fehler("")
        ordner = self.ausgabe_basis / "beispiel"
        ausgabe = self.ausgabe_basis / f"beispiel-{'verstoesse' if art == 'falsch' else 'ergebnis'}"
        try:
            erzeuge_beispiel_paket(ordner)
        except (OSError, BeispielFehler) as fehler:
            self._zeige_fehler(fehler)
            return
        self.eingabe.setze_beispiel(PAKET_PLAN, ordner / f"{art}.ifc", ordner / "grundstueck.geojson", ausgabe)
        self._beispiel = art
        self._starte(self.eingabe.werte(), ausgabe)

    def _starte(self, werte: dict, ordner: Path) -> None:
        self.beschaeftigt, self.letzter_fehler = True, None
        self._beginn = time.monotonic()
        self.seiten.setCurrentWidget(self.eingabe)
        self._zeige_dauer()
        self._uhr.start()
        flaeche = self.ergebnis.plan.size()
        verhaeltnis = min(2.2, max(0.8, flaeche.width() / max(1, flaeche.height() - 90)))
        threading.Thread(target=self._arbeite, args=(werte, ordner, verhaeltnis), daemon=True).start()

    def _arbeite(self, werte: dict, ordner: Path, verhaeltnis: float) -> None:
        dateien = [werte.pop(k) for k in ("plan_pfad", "ifc_pfad", "grundstueck_pfad")]
        try:
            lauf = fuehre_aus(*dateien, ordner, **werte)
            planbild = zeichne_plan(lauf.auswertung, verhaeltnis)
        except Exception as fehler:  # noqa: BLE001 - jeder Fehler wird im Fenster erklärt
            self._gescheitert.emit(fehler)
        else:
            self._fertig.emit(lauf, planbild)

    def _zeige_dauer(self) -> None:
        sekunden = int(time.monotonic() - self._beginn)
        text = "Plan, Modell und Grundstück werden gelesen und verglichen."
        if sekunden >= 5:
            text += f" Läuft seit {sekunden} Sekunden. Beim ersten Mal kann es bis zu zwei Minuten dauern."
        self.eingabe.zeige_lauf(True, text)

    def _ende(self) -> None:
        self._uhr.stop()
        self.beschaeftigt = False
        self.eingabe.zeige_lauf(False)

    def _zeige_ergebnis(self, lauf, planbild) -> None:
        self._ende()
        self.letzter_ausgabeordner = lauf.ausgabe
        self.ergebnis.zeige(lauf, planbild, self._beispiel)
        self.seiten.setCurrentWidget(self.ergebnis)

    def _zeige_fehler(self, fehler: Exception) -> None:
        self._ende()
        text = fehlertext(fehler)
        for feld in self.eingabe.dateien.values():  # der ganze Pfad steht schon im Feld
            pfad = feld.pfad.text().strip()
            if pfad:
                text = text.replace(pfad, Path(pfad).name)
        self.letzter_fehler = text
        self.seiten.setCurrentWidget(self.eingabe)
        self.eingabe.zeige_fehler(self.letzter_fehler)
        if type(fehler) in HILFE:
            self.eingabe.markiere_datei(HILFE[type(fehler)][0])

    def neue_pruefung(self) -> None:
        """Zurück zu den Eingaben. Die Dateien bleiben eingetragen, der Ordner des Beispiels nicht."""
        if self._beispiel is not None:
            self.eingabe.ausgabe.clear()
        self.seiten.setCurrentWidget(self.eingabe)
        self.eingabe.dateien["plan"].knopf.setFocus()

    # ---- Öffnen ---------------------------------------------------------------------------------------
    def _oeffne(self, name: str) -> None:
        if self.letzter_ausgabeordner is None:
            return
        ziel = self.letzter_ausgabeordner / name
        if not ziel.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(ziel))):
            QMessageBox.warning(self, "B-Plan-Check", f"„{ziel}“ lässt sich nicht öffnen. Gibt es die Datei noch?")


def starte() -> None:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    richte_ein(app, "B-Plan-Check", "bplancheck.fenster")
    fenster = Hauptfenster()
    fenster.show()
    app.exec()
