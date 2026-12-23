"""Farben, Schrift, Knöpfe, Symbole und Statuszeichen der Oberfläche, hell und dunkel nach Systemeinstellung.

Die Werte sind für alle fünf Apps gleich, eigen sind nur Akzentfarbe und App-Icon.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QByteArray, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QFocusFrame,
    QFrame,
    QLabel,
    QProxyStyle,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QWidget,
)

BILDER = Path(__file__).resolve().parent / "bilder"


@dataclass(frozen=True)
class Farben:
    grund: str
    flaeche: str
    text: str
    leise: str
    linie: str
    rand: str
    gut: str
    gut_hof: str
    pruefen: str
    pruefen_hof: str
    fehler: str
    fehler_hof: str
    akzent: str
    akzent_hof: str
    akzent_stark: str  # Hauptknopf unter dem Mauszeiger
    auf_akzent: str


def _hell(akzent: str, hof: str, stark: str) -> Farben:
    return Farben("#F3F4F6", "#FFFFFF", "#1A1E24", "#555D68", "#D9DDE2", "#808995", "#17643A", "#E5F2EA",
                  "#754700", "#FCEFD2", "#A11B1B", "#FBE8E7", akzent, hof, stark, "#FFFFFF")


def _dunkel(akzent: str, hof: str, stark: str) -> Farben:
    return Farben("#15181C", "#1E2227", "#ECEEF1", "#A9B1BC", "#363C44", "#7B8592", "#84D6A2", "#183122",
                  "#F0C06A", "#35290F", "#FFA39C", "#3C1D1C", akzent, hof, stark, "#10141A")


HELL = _hell("#1C5A9E", "#E4EEF9", "#164A83")
DUNKEL = _dunkel("#8DBDF2", "#1B3048", "#A9CEF6")


# ---- Symbole: 24er Raster, Linie 2 px, runde Enden ---------------------------------------------
SYMBOLE = {
    "gut": '<circle cx="12" cy="12" r="9"/><path d="M8 12.4l2.8 2.8L16.2 9.6"/>',
    "fehler": '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
    "pruefen": '<path d="M12 3.5 21.5 20h-19zM12 10v4.5"/><path d="M12 17.2v.1"/>',
    "offen": '<circle cx="12" cy="12" r="9" stroke-dasharray="3.2 2.45"/>'
             '<path d="M9.6 9.8a2.5 2.5 0 1 1 3.7 2.2c-.9.5-1.3 1-1.3 1.8"/><path d="M12 16.7v.1"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "einpassen": '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
    "rechts": '<path d="M9 5l7 7-7 7"/>',
    "auf": '<path d="M5 9l7 7 7-7"/>',
    "zurueck": '<path d="M10 6l-6 6 6 6M4 12h16"/>',
}


def symbol_svg(name: str, farbe: str) -> bytes:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><g fill="none" stroke="{farbe}" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{SYMBOLE[name]}</g></svg>').encode()


def male_symbol(painter: QPainter, name: str, farbe: str, rechteck: QRectF) -> None:
    QSvgRenderer(QByteArray(symbol_svg(name, farbe))).render(painter, rechteck)


def symbol_pixmap(name: str, farbe: str, groesse: int = 20, dpr: float = 2.0) -> QPixmap:
    bild = QPixmap(round(groesse * dpr), round(groesse * dpr))
    bild.fill(Qt.GlobalColor.transparent)
    painter = QPainter(bild)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    male_symbol(painter, name, farbe, QRectF(0, 0, bild.width(), bild.height()))
    painter.end()
    bild.setDevicePixelRatio(dpr)
    return bild


# ---- Anwendung einrichten -----------------------------------------------------------------------
class _Wechsel(QObject):
    """Meldet den Wechsel zwischen hell und dunkel an alle Teile, die selbst malen."""

    gewechselt = Signal()


wechsel = _Wechsel()


def ist_dunkel() -> bool:
    return QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def farben() -> Farben:
    return DUNKEL if ist_dunkel() else HELL


def _palette(f: Farben) -> QPalette:
    p = QPalette()
    rolle = QPalette.ColorRole
    for r, wert in ((rolle.Window, f.grund), (rolle.WindowText, f.text), (rolle.Base, f.flaeche),
                    (rolle.AlternateBase, f.grund), (rolle.Text, f.text), (rolle.Button, f.flaeche),
                    (rolle.ButtonText, f.text), (rolle.PlaceholderText, f.leise), (rolle.Highlight, f.akzent),
                    (rolle.HighlightedText, f.auf_akzent), (rolle.Link, f.akzent), (rolle.LinkVisited, f.akzent),
                    (rolle.ToolTipBase, f.flaeche), (rolle.ToolTipText, f.text), (rolle.Accent, f.akzent),
                    (rolle.Mid, f.linie), (rolle.Midlight, f.linie), (rolle.Dark, f.rand), (rolle.Light, f.flaeche)):
        p.setColor(r, QColor(wert))
    for r in (rolle.WindowText, rolle.Text, rolle.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, r, QColor(f.rand))
    return p


def _stilblatt(f: Farben) -> str:
    return f"""
QToolTip {{ background: {f.flaeche}; color: {f.text}; border: 1px solid {f.rand}; padding: 4px 8px; }}
QLabel[stufe="klein"] {{ font-size: 12px; color: {f.leise}; }}
QLabel[stufe="leise"] {{ color: {f.leise}; }}
QLabel[stufe="betont"] {{ font-weight: 600; }}
QLabel[stufe="abschnitt"] {{ font-size: 16px; font-weight: 600; }}
QLabel[stufe="titel"] {{ font-size: 20px; font-weight: 600; }}
QLabel[stufe="gross"] {{ font-size: 28px; font-weight: 600; }}
QLabel[stufe="fehler"] {{ color: {f.fehler}; }}

QPushButton, QToolButton {{ min-height: 34px; padding: 0 14px; border-radius: 6px; border: 1px solid {f.rand};
    background: {f.flaeche}; color: {f.text}; }}
QToolButton {{ min-width: 34px; padding: 0; }}
QPushButton:hover, QToolButton:hover {{ border-color: {f.akzent}; background: {f.akzent_hof}; }}
QPushButton:pressed, QToolButton:pressed, QToolButton:checked {{ background: {f.akzent_hof};
    border-color: {f.akzent}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {f.rand}; border-color: {f.linie}; background: {f.grund}; }}
QPushButton[art="haupt"] {{ background: {f.akzent}; border-color: {f.akzent}; color: {f.auf_akzent};
    font-weight: 600; padding: 0 20px; }}
QPushButton[art="haupt"]:hover, QPushButton[art="haupt"]:pressed {{ background: {f.akzent_stark};
    border-color: {f.akzent_stark}; }}
QPushButton[art="haupt"]:disabled {{ background: {f.linie}; border-color: {f.linie}; color: {f.leise}; }}
QPushButton[art="still"] {{ background: transparent; border-color: transparent; color: {f.akzent}; padding: 0 8px; }}
QPushButton[art="still"]:hover {{ background: {f.akzent_hof}; }}
QPushButton[art="still"]:disabled {{ color: {f.rand}; background: transparent; border-color: transparent; }}

QLineEdit, QPlainTextEdit {{ min-height: 32px; padding: 0 9px; border: 1px solid {f.rand}; border-radius: 6px;
    background: {f.flaeche}; color: {f.text}; selection-background-color: {f.akzent};
    selection-color: {f.auf_akzent}; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border: 2px solid {f.akzent}; padding: 0 8px; }}
QLineEdit[fehler="ja"] {{ border: 2px solid {f.fehler}; padding: 0 8px; }}
QLineEdit:read-only {{ background: transparent; border-color: {f.linie}; }}
QLineEdit:disabled {{ color: {f.leise}; border-color: {f.linie}; }}
QComboBox, QAbstractSpinBox {{ min-height: 32px; }}

QListView, QTreeView {{ background: {f.flaeche}; border: 1px solid {f.linie}; border-radius: 8px; outline: 0;
    padding: 4px; }}
QListView:focus, QTreeView:focus {{ border-color: {f.akzent}; }}
QListView::item, QTreeView::item {{ min-height: 32px; border-radius: 4px; color: {f.text}; }}
QListView::item:hover, QTreeView::item:hover {{ background: {f.grund}; }}
QListView::item:selected, QTreeView::item:selected {{ background: {f.akzent_hof}; color: {f.text}; }}

QFrame[art="flaeche"] {{ background: {f.flaeche}; border: 1px solid {f.linie}; border-radius: 8px; }}
QFrame[art="fehler"] {{ background: {f.fehler_hof}; border: 1px solid {f.fehler}; border-radius: 8px; }}
QFrame[art="trennlinie"] {{ background: {f.linie}; border: 0; max-height: 1px; min-height: 1px; }}
QScrollArea, QScrollArea > QWidget > QWidget[art="inhalt"] {{ background: transparent; border: 0; }}

QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {f.rand}; border-radius: 3px; margin: 3px; }}
QScrollBar::handle:vertical {{ min-height: 32px; }}
QScrollBar::handle:horizontal {{ min-width: 32px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSplitter::handle {{ background: transparent; }}
"""


def richte_ein(app: QApplication, name: str, kennung: str) -> None:
    """Setzt Stil, Schrift, Farben und App-Icon. Folgt danach der Systemeinstellung für hell und dunkel."""
    app.setApplicationName(name)
    app.setApplicationDisplayName(name)
    app.setStyle("Fusion")
    schrift = QFont("Segoe UI") if sys.platform.startswith("win") else app.font()
    schrift.setPixelSize(14)
    app.setFont(schrift)
    app.setWindowIcon(app_icon())
    if sys.platform.startswith("win"):
        import ctypes

        # Ohne eigene Kennung zeigt die Taskleiste das Icon von Python.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(kennung)

    def anwenden(*_):
        app.setPalette(_palette(farben()))
        app.setStyleSheet(_stilblatt(farben()))
        wechsel.gewechselt.emit()

    if not app.property("gestaltung"):
        app.setProperty("gestaltung", True)
        app.styleHints().colorSchemeChanged.connect(anwenden)
    anwenden()


def setze_groesse(fenster: QWidget, breite: int, hoehe: int, kleinste: QSize = QSize(1000, 650)) -> None:
    """Anfangs- und Mindestgröße, nie größer als der Bildschirm (bei 200 % Skalierung bleiben oft nur 960 × 540)."""
    platz = fenster.screen().availableSize() - QSize(0, 32)  # Titelleiste
    fenster.setMinimumSize(kleinste.boundedTo(platz))
    fenster.resize(QSize(breite, hoehe).boundedTo(platz))


def app_icon() -> QIcon:
    return QIcon(str(BILDER / "app.ico"))


# ---- Bausteine ------------------------------------------------------------------------------------
def schrift(text: str, stufe: str = "text", umbruch: bool = False) -> QLabel:
    etikett = QLabel(text)
    etikett.setProperty("stufe", stufe)
    etikett.setWordWrap(umbruch)
    return etikett


class _MitEnter(QPushButton):
    """Löst mit der Eingabetaste genauso aus wie mit der Leertaste."""

    def keyPressEvent(self, ereignis) -> None:  # noqa: N802 - Qt-Name
        if ereignis.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(ereignis)


class Knopf(_MitEnter):
    """Knopf der Art haupt, neben oder still, mit Symbol, das hell und dunkel mitmacht."""

    def __init__(self, text: str, art: str = "neben", symbol: str | None = None, parent=None) -> None:
        super().__init__(text, parent)
        self.setProperty("art", art)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._art, self._symbol = art, symbol
        if symbol:
            self.setIconSize(QSize(18, 18))
            wechsel.gewechselt.connect(self._faerbe)
            self._faerbe()

    def setze_symbol(self, symbol: str) -> None:
        self._symbol = symbol
        self._faerbe()

    def _faerbe(self) -> None:
        f = farben()
        farbe = {"haupt": f.auf_akzent, "still": f.akzent}.get(self._art, f.text)
        icon = QIcon(symbol_pixmap(self._symbol, farbe, 18))
        icon.addPixmap(symbol_pixmap(self._symbol, f.rand, 18), QIcon.Mode.Disabled)
        self.setIcon(icon)


class Symbolknopf(_MitEnter):
    """Quadratischer Knopf nur mit Symbol. Der Name steht als Tooltip und für Vorleseprogramme bereit."""

    def __init__(self, symbol: str, name: str, parent=None) -> None:
        super().__init__(parent)
        self._symbol = symbol
        self.setFixedSize(36, 36)
        self.setStyleSheet("padding: 0;")
        self.setIconSize(QSize(18, 18))
        self.setToolTip(name)
        self.setAccessibleName(name)
        wechsel.gewechselt.connect(self._faerbe)
        self._faerbe()

    def _faerbe(self) -> None:
        f = farben()
        icon = QIcon(symbol_pixmap(self._symbol, f.text, 18))
        icon.addPixmap(symbol_pixmap(self._symbol, f.rand, 18), QIcon.Mode.Disabled)
        self.setIcon(icon)


STATUS_FARBE = {"gut": "gut", "fehler": "fehler", "pruefen": "pruefen", "offen": "pruefen"}


class Statuszeichen(QWidget):
    """Zeichen und Wort, auf Wunsch auf farbigem Hof. Nie nur Farbe."""

    def __init__(self, status: str = "", text: str = "", groesse: int = 20, hof: bool = True, parent=None) -> None:
        super().__init__(parent)
        self._groesse, self._hof = groesse, hof
        self._status, self._text = "", ""
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        wechsel.gewechselt.connect(self.update)
        self.setze(status, text)

    def setze(self, status: str, text: str = "") -> None:
        self._status, self._text = status, text
        self.setAccessibleName(text)
        self.updateGeometry()
        self.update()

    def text(self) -> str:
        return self._text

    def _schrift(self) -> QFont:
        s = QFont(self.font())
        s.setWeight(QFont.Weight.DemiBold)
        return s

    def sizeHint(self) -> QSize:
        from PySide6.QtGui import QFontMetrics

        rand = 8 if self._hof else 0
        breite = self._groesse + 2 * rand
        if self._text:
            breite += 6 + QFontMetrics(self._schrift()).horizontalAdvance(self._text) + (2 if self._hof else 0)
        return QSize(breite, max(self._groesse, 20) + (8 if self._hof else 0))

    def paintEvent(self, _ereignis) -> None:  # noqa: N802 - Qt-Name
        if not self._status:
            return
        f = farben()
        name = STATUS_FARBE[self._status]
        farbe = getattr(f, name)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._hof:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(getattr(f, name + "_hof")))
            painter.drawRoundedRect(QRectF(self.rect()), 6, 6)
        rand = 8 if self._hof else 0
        g = self._groesse
        male_symbol(painter, self._status, farbe, QRectF(rand, (self.height() - g) / 2, g, g))
        painter.setFont(self._schrift())
        painter.setPen(QColor(farbe))
        painter.drawText(QRectF(rand + g + 6, 0, self.width(), self.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text)
        painter.end()


class Rollbereich(QScrollArea):
    """Rollbarer Inhalt, der nur so hoch wird, wie er braucht."""

    def __init__(self, inhalt: QWidget, parent=None) -> None:
        super().__init__(parent)
        inhalt.setProperty("art", "inhalt")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWidget(inhalt)

    def sizeHint(self) -> QSize:
        inhalt, breite = self.widget(), self.viewport().width()
        hoehe = inhalt.heightForWidth(breite) if inhalt.hasHeightForWidth() else inhalt.sizeHint().height()
        return QSize(super().sizeHint().width(), hoehe)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        # Nie schmaler als der Inhalt: waagerecht wird nicht gerollt.
        return QSize(self.widget().minimumSizeHint().width() + 10, super().minimumSizeHint().height())

    def resizeEvent(self, ereignis) -> None:  # noqa: N802
        super().resizeEvent(ereignis)
        self.updateGeometry()


class _Rahmenstil(QProxyStyle):
    """Gibt dem Fokusrahmen 4 px Platz rundum und schneidet ihn nicht zu."""

    def pixelMetric(self, mass, option=None, widget=None) -> int:  # noqa: N802
        if mass in (QStyle.PixelMetric.PM_FocusFrameHMargin, QStyle.PixelMetric.PM_FocusFrameVMargin):
            return 4
        return super().pixelMetric(mass, option, widget)

    def styleHint(self, hinweis, option=None, widget=None, daten=None) -> int:  # noqa: N802
        if hinweis == QStyle.StyleHint.SH_FocusFrame_Mask:
            return 0
        return super().styleHint(hinweis, option, widget, daten)


class Fokusrahmen(QFocusFrame):
    """Ein Ring in Textfarbe um das Bedienelement, das gerade per Tastatur den Fokus hat."""

    def __init__(self, fenster: QWidget) -> None:
        super().__init__(fenster)
        self._stil = _Rahmenstil("Fusion")
        self._stil.setParent(self)
        self.setStyle(self._stil)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._fenster = fenster
        self.hide()
        QApplication.instance().focusChanged.connect(self._gewechselt)

    def _gewechselt(self, _alt, neu) -> None:
        passt = (isinstance(neu, (QAbstractButton, QComboBox, QAbstractSpinBox))
                 or (neu is not None and neu.property("fokusring")))
        if passt and neu.window() is self._fenster and self._fenster.testAttribute(
                Qt.WidgetAttribute.WA_KeyboardFocusChange):
            self.setWidget(neu)
        else:
            self.setWidget(None)

    def paintEvent(self, _ereignis) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(farben().text), 2))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 7, 7)
        painter.end()


class Laufbalken(QWidget):
    """Balken für laufende Arbeit: mit setze(fertig, gesamt) messbar, ohne Angabe wandernd."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Fortschritt")
        self._fertig, self._gesamt, self._lage = 0, 0, 0.0
        self._takt = self.startTimer(40)

    def setze(self, fertig: int, gesamt: int) -> None:
        self._fertig, self._gesamt = fertig, gesamt
        self.setAccessibleDescription(f"{fertig} von {gesamt}" if gesamt else "läuft")
        self.update()

    def timerEvent(self, _ereignis) -> None:  # noqa: N802
        if self.isVisible() and not self._gesamt:
            self._lage = (self._lage + 0.012) % 1.0
            self.update()

    def paintEvent(self, _ereignis) -> None:  # noqa: N802
        f = farben()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(f.linie))
        painter.drawRoundedRect(QRectF(self.rect()), 4, 4)
        painter.setBrush(QColor(f.akzent))
        b = self.width()
        if self._gesamt:
            anteil = min(1.0, self._fertig / self._gesamt)
            if anteil:
                painter.drawRoundedRect(QRectF(0, 0, max(8.0, b * anteil), 8), 4, 4)
        else:
            links = -0.3 * b + self._lage * 1.3 * b
            painter.setClipRect(self.rect())
            painter.drawRoundedRect(QRectF(links, 0, 0.3 * b, 8), 4, 4)
        painter.end()
