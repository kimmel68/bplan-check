"""Ergebnisansicht: Gesamturteil, großer Lageplan, sechs Regeln daneben und der Rechenweg der gewählten Regel."""

from __future__ import annotations

import re

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from ..auswertung import STATUS_WORT, deutsch, regel_name
from ..bericht import _hinweise, _wert
from ..regeln import ERFUELLT, OFFEN, TEXTHINWEIS, VERLETZT
from .gestaltung import STATUS_FARBE, Knopf, Rollbereich, Statuszeichen, farben, male_symbol, schrift, wechsel
from .plan_ansicht import PlanAnsicht, Planbild

ZEICHEN = {ERFUELLT: "gut", VERLETZT: "fehler", OFFEN: "offen"}
ERGEBNIS_ROLLE = Qt.ItemDataRole.UserRole


def werte_text(ergebnis) -> tuple[str, str]:
    """Ist und Soll mit Einheit."""
    ist, soll = _wert(ergebnis)
    einheit = ergebnis.einheit if ergebnis.einheit in ("m", "m²") else ""
    return tuple(f"{w} {einheit}".strip() if w != "–" else w for w in (ist, soll))


def rechenweg_teile(text: str) -> tuple[str, list[str]]:
    """Trennt den Rechenweg von der Aufzählung der Geschosse in eckigen Klammern dahinter."""
    treffer = re.fullmatch(r"(.*?)\s*\[(.*)\]\.?", deutsch(text), re.S)
    if not treffer:
        return deutsch(text), []
    return treffer[1], [t.replace("->", "→") for t in treffer[2].split("; ")]


class Regelzeile(QStyledItemDelegate):
    """Eine Regel: Zeichen, Name, Statuswort, darunter Ist und Soll."""

    HOEHE = 50

    def sizeHint(self, _option, _index) -> QSize:  # noqa: N802
        return QSize(280, self.HOEHE)

    def paint(self, p: QPainter, option, index) -> None:
        f = farben()
        e = index.data(ERGEBNIS_ROLLE)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect).adjusted(1, 1, -1, -1)
        gewaehlt = bool(option.state & QStyle.StateFlag.State_Selected)
        if gewaehlt or option.state & QStyle.StateFlag.State_MouseOver:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(f.akzent_hof if gewaehlt else f.grund))
            p.drawRoundedRect(r, 6, 6)
        if gewaehlt:
            p.setBrush(QColor(f.akzent))
            p.drawRoundedRect(QRectF(r.x(), r.y() + 8, 3, r.height() - 16), 1.5, 1.5)
        farbe = getattr(f, STATUS_FARBE[ZEICHEN[e.status]])
        male_symbol(p, ZEICHEN[e.status], farbe, QRectF(r.x() + 12, r.y() + 6, 20, 20))
        fett, klein = QFont(option.font), QFont(option.font)
        fett.setWeight(QFont.Weight.DemiBold)
        klein.setPixelSize(12)
        links = r.x() + 42
        breite = r.width() - 42 - 12
        oben = QRectF(links, r.y() + 5, breite, 22)
        p.setFont(fett)
        p.setPen(QColor(f.text))
        p.drawText(oben, Qt.AlignmentFlag.AlignVCenter, regel_name(e.regel))
        p.setPen(QColor(farbe))
        p.drawText(oben, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, STATUS_WORT[e.status])
        ist, soll = werte_text(e)
        p.setFont(klein)
        p.setPen(QColor(f.leise))
        p.drawText(QRectF(links, r.y() + 26, breite, 18), Qt.AlignmentFlag.AlignVCenter, f"Ist {ist}   Soll {soll}")
        p.restore()


class ErgebnisSeite(QWidget):
    zurueck = Signal()
    bericht = Signal()
    pdf = Signal()
    ordner = Signal()
    anderes_beispiel = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._auswertung = None

        self.zurueck_knopf = Knopf("Neue Prüfung", "still", "zurueck")
        self.urteil_zeichen = Statuszeichen(groesse=28, hof=False)
        self.urteil = schrift("", "titel", umbruch=True)
        self.herkunft = schrift("", "klein", umbruch=True)
        self.bericht_knopf = Knopf("Bericht öffnen", "haupt")
        self.pdf_knopf = Knopf("PDF öffnen")
        self.ordner_knopf = Knopf("Ordner öffnen")
        for knopf, signal in ((self.zurueck_knopf, self.zurueck), (self.bericht_knopf, self.bericht),
                              (self.pdf_knopf, self.pdf), (self.ordner_knopf, self.ordner)):
            knopf.clicked.connect(signal)

        titel = QVBoxLayout()
        titel.setSpacing(0)
        titel.addWidget(self.urteil)
        titel.addWidget(self.herkunft)
        kopf = QHBoxLayout()
        kopf.setContentsMargins(4, 0, 4, 0)
        kopf.setSpacing(8)
        kopf.addWidget(self.urteil_zeichen, 0, Qt.AlignmentFlag.AlignVCenter)
        kopf.addSpacing(4)
        kopf.addLayout(titel, 1)
        for knopf in (self.ordner_knopf, self.pdf_knopf, self.bericht_knopf):
            kopf.addWidget(knopf, 0, Qt.AlignmentFlag.AlignVCenter)

        self.plan = PlanAnsicht()
        self.plan_text = schrift("", "klein")
        links = QWidget()
        lage = QVBoxLayout(links)
        lage.setContentsMargins(4, 4, 4, 4)  # Platz für den Fokusrahmen
        lage.setSpacing(4)
        lage.addWidget(self.plan, 1)
        lage.addWidget(self.plan_text)

        self.liste = QListWidget()
        self.liste.setItemDelegate(Regelzeile(self.liste))
        self.liste.setMouseTracking(True)
        self.liste.setAccessibleName("Ergebnisse je Regel")
        self.liste.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.liste.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.liste.setFixedHeight(6 * Regelzeile.HOEHE + 10)
        self.liste.currentItemChanged.connect(self._gewaehlt)

        self.einzelheiten = QWidget()
        self._einzel = QVBoxLayout(self.einzelheiten)
        self._einzel.setContentsMargins(4, 0, 8, 0)
        self._einzel.setSpacing(8)
        rolle = Rollbereich(self.einzelheiten)
        rolle.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # mit den Pfeiltasten lesbar
        rolle.setProperty("fokusring", True)
        rolle.setAccessibleName("Rechenweg der gewählten Regel")
        self.beispiel_knopf = Knopf("Beispiel mit Verstößen ansehen")
        self.beispiel_knopf.clicked.connect(self.anderes_beispiel)
        rechts = QWidget()
        lage = QVBoxLayout(rechts)
        lage.setContentsMargins(4, 4, 4, 4)
        lage.setSpacing(16)
        lage.addWidget(self.liste)
        lage.addWidget(rolle, 1)
        lage.addWidget(self.beispiel_knopf)

        teiler = QSplitter(Qt.Orientation.Horizontal)
        teiler.setHandleWidth(16)
        teiler.setChildrenCollapsible(False)
        teiler.addWidget(links)
        teiler.addWidget(rechts)
        teiler.setStretchFactor(0, 1)
        teiler.setStretchFactor(1, 0)
        rechts.setMinimumWidth(328)
        teiler.setSizes([852, 372])

        ganz = QVBoxLayout(self)
        ganz.setContentsMargins(20, 12, 20, 12)
        ganz.setSpacing(8)
        ganz.addWidget(self.zurueck_knopf, 0, Qt.AlignmentFlag.AlignLeft)
        ganz.addLayout(kopf)
        ganz.addWidget(teiler, 1)
        wechsel.gewechselt.connect(self.liste.viewport().update)

    # ---- Inhalt -------------------------------------------------------------------------------------
    def zeige(self, lauf, planbild: Planbild, beispiel: str | None) -> None:
        a = self._auswertung = lauf.auswertung
        self.plan.setze(planbild)
        self.urteil_zeichen.setze("fehler" if a.verletzt else "offen" if a.nicht_pruefbar else "gut")
        self.urteil_zeichen.setAccessibleName(a.gesamturteil)
        self.urteil.setText(a.gesamturteil)
        self.herkunft.setText(f"Plan: {a.plan.name or 'ohne Namen'}  ·  Modell: {a.modell_datei}  ·  "
                              f"Grundstück: {a.grundstueck_datei}")
        self.beispiel_knopf.setVisible(beispiel is not None)
        self.beispiel_knopf.setText("Beispiel mit Verstößen ansehen" if beispiel == "passend"
                                    else "Beispiel ohne Verstöße ansehen")
        self.liste.blockSignals(True)
        self.liste.clear()
        for e in lauf.ergebnisse:
            ist, soll = werte_text(e)
            zeile = QListWidgetItem(regel_name(e.regel))
            zeile.setData(ERGEBNIS_ROLLE, e)
            zeile.setData(Qt.ItemDataRole.AccessibleTextRole,
                          f"{regel_name(e.regel)}: {STATUS_WORT[e.status]}. Ist {ist}, Soll {soll}.")
            self.liste.addItem(zeile)
        self.liste.blockSignals(False)
        # Zuerst zeigen, was Aufmerksamkeit braucht: Verstoß, dann nicht prüfbar, sonst die erste Regel.
        rang = {VERLETZT: 0, OFFEN: 1, ERFUELLT: 2}
        self.liste.setCurrentRow(min(range(len(lauf.ergebnisse)), key=lambda i: rang[lauf.ergebnisse[i].status]))
        self.liste.setFocus()

    def _gewaehlt(self, zeile, _vorher) -> None:
        if zeile is None:
            return
        e = zeile.data(ERGEBNIS_ROLLE)
        was = self.plan.hebe_hervor(e.regel)
        self.plan_text.setText(f"Blau hervorgehoben: {was}. Zoomen mit Mausrad oder + und −, verschieben durch Ziehen."
                               if was else "Zu dieser Regel gibt es im Lageplan nichts hervorzuheben.")
        self._fuelle_einzelheiten(e)

    def _fuelle_einzelheiten(self, e) -> None:
        while self._einzel.count():
            teil = self._einzel.takeAt(0)
            if teil.widget():
                teil.widget().hide()
                teil.widget().deleteLater()
        weg, einzelheiten = rechenweg_teile(e.rechenweg)

        def absatz(text, stufe="text"):
            etikett = schrift(text, stufe, umbruch=True)
            etikett.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            etikett.setTextFormat(Qt.TextFormat.PlainText)
            self._einzel.addWidget(etikett)

        titel = "Warum nicht prüfbar" if e.status == OFFEN else "So gerechnet"
        self._einzel.addWidget(schrift(f"{titel}: {regel_name(e.regel)}", "abschnitt"))
        absatz(weg)
        if e.status == OFFEN and "festgesetzt" in weg and e.regel not in ("baugrenze", "baulinie"):
            absatz("Kennst du den Wert? Ergänze ihn bei der Eingabe unter „Weitere Angaben“.")
        for zeile in einzelheiten:
            absatz(zeile, "leise")
        hinweise = _hinweise(e)
        eingabe = [deutsch(w) for w in self._auswertung.warnungen if deutsch(w) not in hinweise]
        for titel, texte in (("Hinweise", [*hinweise, TEXTHINWEIS]), ("Zur Eingabe", eingabe)):
            if texte:
                self._einzel.addSpacing(8)
                self._einzel.addWidget(schrift(titel, "betont"))
                for t in texte:
                    absatz(t, "leise")
        self._einzel.addStretch(1)
