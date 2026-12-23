"""Startansicht: drei Dateien auswählen, weitere Angaben bei Bedarf, prüfen oder das Beispiel ausprobieren."""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..cli import Bedienfehler
from .gestaltung import Knopf, Laufbalken, Rollbereich, Statuszeichen, farben, male_symbol, schrift, wechsel

DATEIEN = (
    ("plan", "Bebauungsplan", "XPlanGML, Endung .gml oder .xml", (".gml", ".xml")),
    ("ifc", "Gebäudemodell", "IFC4, Endung .ifc", (".ifc",)),
    ("grundstueck", "Grundstück", "GeoJSON oder WKT, Endung .geojson, .json, .wkt oder .txt",
     (".geojson", ".json", ".wkt", ".txt")),
)
FESTSETZUNGEN = (
    ("GRZ", "GRZ", ""), ("GFZ", "GFZ", ""), ("Z", "Vollgeschosse höchstens", ""),
    ("Zzwingend", "Vollgeschosse zwingend", ""), ("hoehe", "Oberkante höchstens", "m über NHN"),
)
LAGE = (("ost", "Ostwert", "m"), ("nord", "Nordwert", "m"), ("drehung", "Drehung", "Grad"), ("hoehe", "Höhe", "m"))


class Eingabefehler(Bedienfehler):
    """Fehlerhafte Eingabe mit dem Namen des Feldes, an dem sie steht."""

    def __init__(self, feld: str, text: str) -> None:
        super().__init__(text)
        self.feld = feld


def lies_zahl(text: str, feld: str, name: str, *, negativ: bool = False) -> float | None:
    text = text.strip()
    if not text:
        return None
    try:
        zahl = float(text.replace(",", "."))
    except ValueError:
        raise Eingabefehler(feld, f"{name}: „{text}“ ist keine Zahl.") from None
    if not math.isfinite(zahl) or (zahl < 0 and not negativ):
        raise Eingabefehler(feld, f"{name}: bitte eine Zahl von 0 oder mehr angeben.")
    return zahl


def _anzahl(text: str, feld: str, name: str) -> int | None:
    zahl = lies_zahl(text, feld, name)
    if zahl is not None and zahl != int(zahl):
        raise Eingabefehler(feld, f"{name}: bitte eine ganze Zahl angeben.")
    return None if zahl is None else int(zahl)


class Dateifeld(QWidget):
    """Name, erwartetes Format, Pfad, Auswahlknopf und darunter die Meldung, wenn etwas nicht stimmt."""

    def __init__(self, name: str, format_text: str, endungen: tuple, parent=None) -> None:
        super().__init__(parent)
        self.name, self.endungen = name, endungen
        self.pfad = QLineEdit()
        self.pfad.setPlaceholderText("Datei hierher ziehen oder auswählen")
        self.pfad.setAccessibleName(f"{name}, {format_text}")
        self.pfad.setAcceptDrops(False)  # das ganze Fenster nimmt Dateien an
        self.knopf = Knopf("Auswählen …")
        self.knopf.setAccessibleName(f"{name} auswählen")
        self.meldung = schrift("", "fehler", umbruch=True)
        self.meldung.setVisible(False)
        kopf = QHBoxLayout()
        kopf.setSpacing(8)
        kopf.addWidget(schrift(name, "betont"))
        kopf.addWidget(schrift(format_text, "klein"))
        kopf.addStretch(1)
        zeile = QHBoxLayout()
        zeile.setSpacing(8)
        zeile.addWidget(self.pfad, 1)
        zeile.addWidget(self.knopf)
        lage = QVBoxLayout(self)
        lage.setContentsMargins(0, 0, 0, 0)
        lage.setSpacing(4)
        lage.addLayout(kopf)
        lage.addLayout(zeile)
        lage.addWidget(self.meldung)
        self.knopf.clicked.connect(self._waehle)
        self.pfad.textChanged.connect(lambda _t: self.melde(""))

    def _waehle(self) -> None:
        muster = " ".join("*" + e for e in self.endungen)
        start = str(Path(self.pfad.text()).parent) if self.pfad.text() else ""
        pfad, _ = QFileDialog.getOpenFileName(self, f"{self.name} auswählen", start,
                                              f"{self.name} ({muster});;Alle Dateien (*)")
        if pfad:
            self.pfad.setText(str(Path(pfad)))

    def melde(self, text: str) -> None:
        self.meldung.setText(text)
        self.meldung.setVisible(bool(text))
        markiere_fehler(self.pfad, bool(text))


def markiere_fehler(feld: QLineEdit, an: bool) -> None:
    feld.setProperty("fehler", "ja" if an else "")
    feld.style().unpolish(feld)
    feld.style().polish(feld)


class Skizze(QWidget):
    """Beschriftete Skizze: was die Prüfung vergleicht und wie ein Verstoß aussieht."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 260)
        regel = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        regel.setHeightForWidth(True)
        self.setSizePolicy(regel)
        self.setAccessibleName("Skizze: Ein Gebäude ragt über die Baugrenze hinaus, der Teil außerhalb ist rot.")
        wechsel.gewechselt.connect(self.update)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, breite: int) -> int:  # noqa: N802
        return round(breite * 0.8)

    def paintEvent(self, _ereignis) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(farben().linie), 1))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        # Zeichenfläche 400 × 320, mittig eingepasst
        m = min(self.width() / 400, self.height() / 320)
        p.translate((self.width() - 400 * m) / 2, (self.height() - 350 * m) / 2)
        p.scale(m, m)

        def flaeche(punkte, fuellung, stift=Qt.PenStyle.NoPen):
            p.setPen(stift)
            p.setBrush(QColor(fuellung) if fuellung else Qt.BrushStyle.NoBrush)
            p.drawPolygon(QPolygonF([QPointF(*q) for q in punkte]))

        flaeche([(40, 62), (360, 50), (360, 300), (40, 300)], "#F3ECC4", QPen(QColor("#1A1E24"), 2))
        gestrichelt = QPen(QColor("#2E7D32"), 2)
        gestrichelt.setDashPattern([4, 3])
        flaeche([(84, 112), (288, 112), (288, 262), (84, 262)], "#D5EAD0", gestrichelt)
        flaeche([(140, 142), (326, 142), (326, 214), (232, 214), (232, 262), (140, 262)], "#4F6272")
        flaeche([(288, 142), (326, 142), (326, 214), (288, 214)], "#C8241C")
        flaeche([(140, 142), (326, 142), (326, 214), (232, 214), (232, 262), (140, 262)], None,
                QPen(QColor("#2C3A46"), 1.5))

        s = p.font()
        s.setPixelSize(13)
        p.setFont(s)
        mass = QFontMetricsF(s)

        def text(x, y, inhalt, farbe="#1A1E24", fett=False):
            s.setBold(fett)
            p.setFont(s)
            p.setPen(QColor(farbe))
            p.drawText(QPointF(x, y), inhalt)

        text(50, 84, "Grundstück")
        text(92, 132, "überbaubare Fläche", "#1F5E23")
        text(152, 184, "Gebäude aus", "#FFFFFF")
        text(152, 202, "dem IFC-Modell", "#FFFFFF")
        p.setPen(QPen(QColor("#A11B1B"), 1.5))
        p.drawLine(QPointF(307, 214), QPointF(307, 270))
        breite = mass.horizontalAdvance("außerhalb der Baugrenze")
        male_symbol(p, "fehler", "#A11B1B", QRectF(352 - breite - 24, 272, 18, 18))
        text(352 - breite, 286, "außerhalb der Baugrenze", "#A11B1B")
        p.end()


class EingabeSeite(QWidget):
    pruefen = Signal()
    beispiel = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.dateien = {schl: Dateifeld(name, text, endungen) for schl, name, text, endungen in DATEIEN}
        self.felder: dict[str, QLineEdit] = {}
        self._rueck: dict[str, QLabel] = {}

        spalte = QVBoxLayout()
        spalte.setContentsMargins(0, 0, 16, 0)
        spalte.setSpacing(16)
        titel = schrift("Passt das Gebäude in den Bebauungsplan?", "gross", umbruch=True)
        text = schrift("B-Plan-Check vergleicht ein Gebäudemodell mit sechs Festsetzungen des Plans: Baugrenze, "
                       "Baulinie, GRZ, GFZ, Vollgeschosse und Gebäudehöhe. Wähle dazu drei Dateien aus.",
                       "leise", umbruch=True)
        spalte.addWidget(titel)
        spalte.addWidget(text)
        spalte.addSpacing(8)
        for feld in self.dateien.values():
            spalte.addWidget(feld)
        self.mehr_knopf = Knopf("Weitere Angaben", "still", "rechts")
        self.mehr_knopf.setAccessibleDescription("Klappt zusätzliche Felder auf und zu")
        self.mehr = self._weitere_angaben()
        self.mehr.setVisible(False)
        self.mehr_knopf.clicked.connect(lambda: self.zeige_mehr(self.mehr.isHidden()))
        spalte.addWidget(self.mehr_knopf, 0, Qt.AlignmentFlag.AlignLeft)
        spalte.addWidget(self.mehr)

        inhalt = QWidget()
        inhalt.setLayout(spalte)
        self.rolle = Rollbereich(inhalt)

        # Fuß: Fehlermeldung, laufende Prüfung und die beiden Knöpfe
        self.fehler = QFrame()
        self.fehler.setProperty("art", "fehler")
        self._fehlertext = schrift("", umbruch=True)
        self._fehlertext.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        kasten = QVBoxLayout(self.fehler)
        kasten.setContentsMargins(16, 12, 16, 12)
        kasten.setSpacing(4)
        kasten.addWidget(schrift("Prüfung nicht möglich", "betont"))
        kasten.addWidget(self._fehlertext)
        self.fehler.setVisible(False)

        self.lauf = QWidget()
        balken = QVBoxLayout(self.lauf)
        balken.setContentsMargins(0, 0, 0, 0)
        balken.setSpacing(8)
        self.lauf_text = schrift("", umbruch=True)
        balken.addWidget(self.lauf_text)
        balken.addWidget(Laufbalken())
        self.lauf.setVisible(False)

        self.pruefen_knopf = Knopf("Prüfen", "haupt")
        self.beispiel_knopf = Knopf("Mit Beispiel ausprobieren")
        self.pruefen_knopf.clicked.connect(self.pruefen)
        self.beispiel_knopf.clicked.connect(self.beispiel)
        for feld in (*(d.pfad for d in self.dateien.values()), *self.felder.values(), self.ausgabe):
            feld.returnPressed.connect(self.pruefen)
        knoepfe = QHBoxLayout()
        knoepfe.setSpacing(8)
        knoepfe.addWidget(self.pruefen_knopf)
        knoepfe.addWidget(self.beispiel_knopf)
        knoepfe.addStretch(1)

        links = QVBoxLayout()
        links.setSpacing(16)
        links.addWidget(self.rolle)
        links.addWidget(self.fehler)
        links.addWidget(self.lauf)
        links.addLayout(knoepfe)
        links.addStretch(1)
        links.addWidget(schrift("Beta: noch nicht an Modellen aus CAD-Programmen erprobt und noch nicht fachlich "
                                "gegengelesen. Technische Vorprüfung, keine rechtsverbindliche Auskunft. Nicht geprüft "
                                "werden textliche Festsetzungen, Abstandsflächen und Landesrecht.", "klein", umbruch=True))

        ganz = QHBoxLayout(self)
        ganz.setContentsMargins(24, 24, 24, 24)
        ganz.setSpacing(24)
        ganz.addLayout(links, 11)
        ganz.addLayout(self._erklaerung(), 9)

    # ---- Aufbau ---------------------------------------------------------------------------------
    def _erklaerung(self) -> QVBoxLayout:
        """Rechts: die Skizze und was die drei möglichen Ergebnisse bedeuten."""
        lage = QVBoxLayout()
        lage.setSpacing(8)
        lage.addWidget(Skizze())
        lage.addSpacing(8)
        gitter = QGridLayout()
        gitter.setHorizontalSpacing(16)
        gitter.setVerticalSpacing(8)
        for i, (status, wort, text) in enumerate((
                ("gut", "erfüllt", "Das Modell hält die Festsetzung ein."),
                ("fehler", "verletzt", "Der Bericht zeigt, wo und um wie viel."),
                ("offen", "nicht prüfbar", "Die Angaben reichen nicht für ein Urteil. Das ist kein Bestehen."))):
            gitter.addWidget(Statuszeichen(status, wort), i, 0,
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            gitter.addWidget(schrift(text, "leise", umbruch=True), i, 1)
        gitter.setColumnStretch(1, 1)
        lage.addLayout(gitter)
        lage.addStretch(1)
        return lage

    def _zahlenfeld(self, schl: str, vorgabe: str = "", name: str = "") -> QLineEdit:
        feld = QLineEdit(vorgabe)
        feld.setMaximumWidth(120)
        feld.setAccessibleName(name)
        feld.textChanged.connect(lambda _t: self._feld_frei(schl))
        self.felder[schl] = feld
        return feld

    def _gruppe(self, titel: str, text: str, zeilen) -> QVBoxLayout:
        lage = QVBoxLayout()
        lage.setSpacing(8)
        lage.addWidget(schrift(titel, "betont"))
        lage.addWidget(schrift(text, "klein", umbruch=True))
        gitter = QGridLayout()
        gitter.setHorizontalSpacing(8)
        gitter.setVerticalSpacing(8)
        reihe = 0
        for schl, name, einheit, vorgabe, *hilfe in zeilen:
            feld = self._zahlenfeld(schl, vorgabe, f"{name} {einheit}".strip())
            etikett = QLabel(name)
            etikett.setBuddy(feld)
            gitter.addWidget(etikett, reihe, 0)
            gitter.addWidget(feld, reihe, 1)
            gitter.addWidget(schrift(einheit, "klein"), reihe, 2)
            reihe += 1
            if hilfe:
                feld.setAccessibleDescription(hilfe[0])
                gitter.addWidget(schrift(hilfe[0], "klein", umbruch=True), reihe, 0, 1, 3)
                reihe += 1
        gitter.setColumnMinimumWidth(0, 170)
        gitter.setColumnStretch(2, 1)
        lage.addLayout(gitter)
        return lage

    def _weitere_angaben(self) -> QWidget:
        mehr = QWidget()
        lage = QVBoxLayout(mehr)
        lage.setContentsMargins(0, 0, 0, 0)
        lage.setSpacing(24)
        lage.addLayout(self._gruppe(
            "Fehlt ein Wert im Plan?", "Hier ergänzen, er gilt für das ganze Grundstück. Steht der Wert im Plan, "
            "gilt der Plan.", [("f_" + s, n, e, "") for s, n, e in FESTSETZUNGEN]))
        lage.addLayout(self._gruppe(
            "Gelände und Geschosse", "Ab welcher Höhe und Fläche ein Geschoss als Vollgeschoss zählt, regelt das "
            "Land.",
            [("gelaende", "Geländehöhe", "m über NHN", ""),
             ("bezug", "Bezugshöhe", "m über NHN", "",
              "Höhe der Straße oder des Gehwegs, wenn der Plan seine Höhen darauf bezieht."),
             ("vollgeschosse", "Zahl der Vollgeschosse", "fest vorgeben", ""),
             ("vh", "Mindesthöhe", "m", "2,30"), ("anteil", "Mindestanteil", "zum Geschoss darunter", "0,6667")]))
        lage.addLayout(self._gruppe(
            "Hat das Modell keine Georeferenz?", "Dann hier die Lage des Modell-Ursprungs angeben, alle vier Werte.",
            [("lage_" + s, n, e, "") for s, n, e in LAGE]))
        ausgabe = QVBoxLayout()
        ausgabe.setSpacing(4)
        ausgabe.addWidget(schrift("Ausgabeordner", "betont"))
        ausgabe.addWidget(schrift("Leer lassen, dann legt das Programm einen Ordner je Prüfung an.", "klein", umbruch=True))
        zeile = QHBoxLayout()
        zeile.setSpacing(8)
        self.ausgabe = QLineEdit()
        self.ausgabe.setAccessibleName("Ausgabeordner")
        knopf = Knopf("Auswählen …")
        knopf.setAccessibleName("Ausgabeordner auswählen")
        knopf.clicked.connect(self._ordner_waehlen)
        zeile.addWidget(self.ausgabe, 1)
        zeile.addWidget(knopf)
        ausgabe.addLayout(zeile)
        lage.addLayout(ausgabe)
        return mehr

    def zeige_mehr(self, offen: bool) -> None:
        self.mehr.setVisible(offen)
        self.mehr_knopf.setze_symbol("auf" if offen else "rechts")
        self.mehr_knopf.setText("Weniger Angaben" if offen else "Weitere Angaben")

    def _ordner_waehlen(self) -> None:
        pfad = QFileDialog.getExistingDirectory(self, "Ausgabeordner auswählen", self.ausgabe.text())
        if pfad:
            self.ausgabe.setText(str(Path(pfad)))

    # ---- Dateien ----------------------------------------------------------------------------------
    def nimm_dateien(self, pfade: list[Path]) -> bool:
        """Verteilt hineingezogene Dateien nach ihrer Endung auf die drei Felder."""
        genommen = False
        for pfad in pfade:
            for feld in self.dateien.values():
                if pfad.suffix.lower() in feld.endungen:
                    feld.pfad.setText(str(pfad))
                    genommen = True
        return genommen

    # ---- Werte ------------------------------------------------------------------------------------
    def _wert(self, schl: str) -> str:
        return self.felder[schl].text()

    def werte(self) -> dict:
        """Liest alle Felder. Wirft Eingabefehler mit dem Namen des ersten fehlerhaften Feldes."""
        fehlend = [s for s, f in self.dateien.items() if not f.pfad.text().strip()]
        for schl in fehlend:
            self.dateien[schl].melde(f"Bitte eine Datei für „{self.dateien[schl].name}“ auswählen.")
        if fehlend:
            raise Eingabefehler(fehlend[0], "")
        for schl, feld in self.dateien.items():
            if not Path(feld.pfad.text().strip()).is_file():
                feld.melde("Diese Datei gibt es nicht. Bitte den Pfad prüfen oder neu auswählen.")
                raise Eingabefehler(schl, "")

        werte = {}
        for schl, name, _ in FESTSETZUNGEN:
            lies = _anzahl if schl in ("Z", "Zzwingend") else lies_zahl
            wert = lies(self._wert("f_" + schl), "f_" + schl, name)
            if wert is not None:
                # Codes aus XPlanung: Oberkante des Gebäudes (3000) über NHN (1000). Ohne sie bleibt die Regel offen.
                werte[schl] = {"h": wert, "hoehenbezug": "1000", "bezugspunkt": "3000"} if schl == "hoehe" else wert
        lage = [lies_zahl(self._wert("lage_" + s), "lage_" + s, n, negativ=True) for s, n, _ in LAGE]
        if any(w is not None for w in lage) and None in lage:
            erstes = LAGE[lage.index(None)]
            raise Eingabefehler("lage_" + erstes[0], "Für die Lage des Modells fehlen Werte. Bitte alle vier "
                                                     "angeben, 0 ist erlaubt.")
        hoehe = lies_zahl(self._wert("vh"), "vh", "Mindesthöhe")
        anteil = lies_zahl(self._wert("anteil"), "anteil", "Mindestanteil")
        return {
            "plan_pfad": self.dateien["plan"].pfad.text().strip(),
            "ifc_pfad": self.dateien["ifc"].pfad.text().strip(),
            "grundstueck_pfad": self.dateien["grundstueck"].pfad.text().strip(),
            "versatz": tuple(lage) if None not in lage else None,
            "gelaendehoehe": lies_zahl(self._wert("gelaende"), "gelaende", "Geländehöhe", negativ=True),
            "bezugshoehe": lies_zahl(self._wert("bezug"), "bezug", "Bezugshöhe", negativ=True),
            "vollgeschosse": _anzahl(self._wert("vollgeschosse"), "vollgeschosse", "Zahl der Vollgeschosse"),
            "vollgeschoss_hoehe": 2.30 if hoehe is None else hoehe,
            "vollgeschoss_anteil": 2 / 3 if anteil is None else anteil,
            "festsetzungen": {"grundstueck": werte} if werte else None,
        }

    def setze_beispiel(self, plan: Path, ifc: Path, grundstueck: Path, ausgabe: Path) -> None:
        for schl, pfad in (("plan", plan), ("ifc", ifc), ("grundstueck", grundstueck)):
            self.dateien[schl].pfad.setText(str(pfad))
        self.ausgabe.setText(str(ausgabe))
        for schl, feld in self.felder.items():
            feld.setText({"vh": "2,30", "anteil": "0,6667"}.get(schl, ""))

    # ---- Zustände ---------------------------------------------------------------------------------
    def _feld_frei(self, schl: str) -> None:
        if self.felder[schl].property("fehler") == "ja":
            markiere_fehler(self.felder[schl], False)
            self.zeige_fehler("")

    def zeige_eingabefehler(self, fehler: Eingabefehler) -> None:
        """Markiert das Feld, holt es ins Bild und setzt den Fokus hinein."""
        if fehler.feld in self.dateien:
            feld = self.dateien[fehler.feld].pfad
        else:
            feld = self.felder[fehler.feld]
            self.zeige_mehr(True)
            markiere_fehler(feld, True)
        self.zeige_fehler(str(fehler))
        feld.setFocus()
        self.rolle.ensureWidgetVisible(feld, 0, 60)

    def markiere_datei(self, schl: str) -> None:
        markiere_fehler(self.dateien[schl].pfad, True)
        self.dateien[schl].pfad.setFocus()

    def zeige_fehler(self, text: str) -> None:
        self._fehlertext.setText(text)
        self.fehler.setVisible(bool(text))
        self.fehler.setAccessibleName(f"Prüfung nicht möglich. {text}" if text else "")

    def zeige_lauf(self, laeuft: bool, text: str = "") -> None:
        self.lauf_text.setText(text)
        self.lauf.setVisible(laeuft)
        for teil in (*self.dateien.values(), self.mehr, self.mehr_knopf, self.pruefen_knopf, self.beispiel_knopf):
            teil.setEnabled(not laeuft)
