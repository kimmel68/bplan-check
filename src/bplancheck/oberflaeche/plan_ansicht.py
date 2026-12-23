"""Der Lageplan im Fenster: groß, zoombar, mit hervorgehobener Regel.

Gezeichnet wird er von lageplan.zeichne(). Hier kommt nur dazu, was die Ansicht braucht: der Ausschnitt
passt zur Form des Fensters, und zu jeder Regel lässt sich zeigen, worum es dabei im Plan geht.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QWidget
from shapely.geometry import box

from .. import lageplan
from .gestaltung import HELL, Symbolknopf, farben, wechsel

ZOOM_MAX = 40.0


@dataclass
class Planbild:
    """Der gezeichnete Plan: SVG, Lage von Karte und Legende darin und die Formen je Regel."""

    svg: bytes
    karte: QRectF
    legende: QRectF
    grenzen: tuple  # x0, y0, x1, y1 im Bezugssystem des Plans
    formen: dict = field(default_factory=dict)  # Regel -> (Text, [Geometrien])

    def punkt(self, x: float, y: float) -> QPointF:
        x0, y0, x1, y1 = self.grenzen
        return QPointF(self.karte.x() + (x - x0) / (x1 - x0) * self.karte.width(),
                       self.karte.y() + (y1 - y) / (y1 - y0) * self.karte.height())


def _formen(daten) -> dict:
    """Worum es bei einer Regel im Plan geht: Text und Geometrien zum Hervorheben."""
    gebaeude = [daten.umriss] if daten.modell.georeferenziert and not daten.umriss.is_empty else []
    grund = [daten.grundstueck] if daten.grundstueck is not None and not daten.grundstueck.is_empty else []
    mit_haus = " und Gebäude" if gebaeude else ""
    return {
        "baugrenze": ("überbaubare Grundstücksfläche", [u.geometrie for u in daten.plan.uebf]),
        "baulinie": ("Baulinie", [b.geometrie for b in daten.plan.baulinien]),
        "grz": ("Grundstück" + mit_haus, grund + gebaeude),
        "gfz": ("Grundstück" + mit_haus, grund + gebaeude),
        "vollgeschosse": ("Gebäude", gebaeude),
        "gebaeudehoehe": ("Gebäude", gebaeude),
    }


def zeichne_plan(daten, verhaeltnis: float = 1.45) -> Planbild:
    """Zeichnet den Lageplan so breit, dass er das Fenster füllt. Läuft im Hintergrund-Thread."""
    from matplotlib import pyplot, rc_context

    fig = lageplan.zeichne(daten)
    achse = fig.axes[0]
    (x0, x1), (y0, y1) = achse.get_xlim(), achse.get_ylim()
    pyplot.close(fig)
    breite, hoehe = x1 - x0, y1 - y0
    if breite / hoehe < verhaeltnis:
        breite = hoehe * verhaeltnis
    else:
        hoehe = breite / verhaeltnis
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    ausschnitt = box(mx - breite / 2, my - hoehe / 2, mx + breite / 2, my + hoehe / 2)

    # Die Karte nimmt in der Zeichnung 80 % der Breite und 66 % der Höhe ein.
    breite_cm = 24.0
    fig = lageplan.zeichne(daten, ausschnitt=ausschnitt, breite_cm=breite_cm,
                           hoehe_cm=breite_cm * 0.80 / verhaeltnis / 0.66)
    puffer = io.BytesIO()
    with rc_context({"svg.fonttype": "path"}):
        fig.savefig(puffer, format="svg")
    achse = fig.axes[0]
    w, h = fig.get_size_inches() * 72  # SVG-Einheiten
    lage = achse.get_position()
    karte = QRectF(lage.x0 * w, (1 - lage.y1) * h, lage.width * w, lage.height * h)
    kasten = fig.legends[0].get_window_extent().transformed(fig.transFigure.inverted())
    legende = QRectF(kasten.x0 * w, (1 - kasten.y1) * h, kasten.width * w, kasten.height * h)
    grenzen = (*achse.get_xlim(), *achse.get_ylim())
    pyplot.close(fig)
    return Planbild(puffer.getvalue(), karte, legende, (grenzen[0], grenzen[2], grenzen[1], grenzen[3]),
                    _formen(daten))


class PlanAnsicht(QWidget):
    """Zeigt ein Planbild. Mausrad oder +/− zoomt, Ziehen oder Pfeiltasten verschieben, 0 passt ein."""

    RAND = 8

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 240)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setProperty("fokusring", True)
        self.setAccessibleName("Lageplan")
        self._bild: Planbild | None = None
        self._svg = QSvgRenderer(self)
        self._zoom, self._mitte = 1.0, QPointF()
        self._griff: QPointF | None = None
        self._regel: str | None = None

        self.zoom_plus = Symbolknopf("plus", "Vergrößern (+)", self)
        self.zoom_minus = Symbolknopf("minus", "Verkleinern (−)", self)
        self.einpassen_knopf = Symbolknopf("einpassen", "Ganzen Ausschnitt zeigen (0)", self)
        self.zoom_plus.clicked.connect(lambda: self.zoome(1.4))
        self.zoom_minus.clicked.connect(lambda: self.zoome(1 / 1.4))
        self.einpassen_knopf.clicked.connect(self.einpassen)
        self._knoepfe = QWidget(self)
        zeile = QHBoxLayout(self._knoepfe)
        zeile.setContentsMargins(0, 0, 0, 0)
        zeile.setSpacing(4)
        for knopf in (self.zoom_minus, self.zoom_plus, self.einpassen_knopf):
            zeile.addWidget(knopf)
        wechsel.gewechselt.connect(self.update)

    # ---- Inhalt -----------------------------------------------------------------------------
    def setze(self, bild: Planbild) -> None:
        self._bild = bild
        self._svg.load(QByteArray(bild.svg))
        self._regel = None
        self.einpassen()

    def hebe_hervor(self, regel: str | None) -> str:
        """Hebt die Formen einer Regel hervor. Liefert, was hervorgehoben ist, sonst einen leeren Text."""
        text, formen = self._bild.formen.get(regel, ("", [])) if self._bild else ("", [])
        self._regel = regel if formen else None
        self.update()
        return text if formen else ""

    # ---- Zoom und Lage ------------------------------------------------------------------------
    def _kartenfeld(self) -> QRectF:
        """Platz für die Karte im Fenster, darunter die Legende."""
        r = QRectF(self.rect()).adjusted(self.RAND, self.RAND, -self.RAND, -self.RAND)
        if self._bild:
            r.setBottom(r.bottom() - self._legendenhoehe() - self.RAND)
        return r

    def _legendenmass(self) -> float:
        return min(1.35, (self.width() - 2 * self.RAND) / max(1.0, self._bild.legende.width()))

    def _legendenhoehe(self) -> float:
        return self._bild.legende.height() * self._legendenmass()

    def _mass(self) -> float:
        feld, karte = self._kartenfeld(), self._bild.karte
        return min(feld.width() / karte.width(), feld.height() / karte.height()) * self._zoom

    def _ziel(self) -> QRectF:
        """Rechteck der ganzen Karte in Fensterkoordinaten."""
        m, feld, karte = self._mass(), self._kartenfeld(), self._bild.karte
        c = feld.center()
        return QRectF(c.x() + (karte.x() - self._mitte.x()) * m, c.y() + (karte.y() - self._mitte.y()) * m,
                      karte.width() * m, karte.height() * m)

    def einpassen(self) -> None:
        self._zoom = 1.0
        if self._bild:
            self._mitte = self._bild.karte.center()
        self._aktualisiere()

    def zoome(self, faktor: float, um: QPointF | None = None) -> None:
        if not self._bild:
            return
        um = um or self._kartenfeld().center()
        vorher = (um - self._kartenfeld().center()) / self._mass()
        self._zoom = max(1.0, min(ZOOM_MAX, self._zoom * faktor))
        self._mitte += vorher - (um - self._kartenfeld().center()) / self._mass()
        self._begrenze()

    def verschiebe(self, dx: float, dy: float) -> None:
        if self._bild:
            self._mitte += QPointF(dx, dy) / self._mass()
            self._begrenze()

    def _begrenze(self) -> None:
        """Hält die Karte im Feld: nur so weit verschieben, wie sie übersteht."""
        karte, feld, m = self._bild.karte, self._kartenfeld(), self._mass()
        for achse, lang, platz in (("x", karte.width(), feld.width()), ("y", karte.height(), feld.height())):
            mitte = getattr(karte.center(), achse)()
            spiel = max(0.0, (lang - platz / m) / 2)
            wert = max(mitte - spiel, min(mitte + spiel, getattr(self._mitte, achse)()))
            getattr(self._mitte, "set" + achse.upper())(wert)
        self._aktualisiere()

    def _aktualisiere(self) -> None:
        self.zoom_minus.setEnabled(self._bild is not None and self._zoom > 1.001)
        self.einpassen_knopf.setEnabled(self._bild is not None and self._zoom > 1.001)
        self.zoom_plus.setEnabled(self._bild is not None and self._zoom < ZOOM_MAX)
        self.update()

    # ---- Eingaben -------------------------------------------------------------------------------
    def wheelEvent(self, ereignis) -> None:  # noqa: N802
        self.zoome(1.2 ** (ereignis.angleDelta().y() / 120), ereignis.position())
        ereignis.accept()

    def mousePressEvent(self, ereignis) -> None:  # noqa: N802
        if ereignis.button() == Qt.MouseButton.LeftButton and self._zoom > 1.001:
            self._griff = ereignis.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, ereignis) -> None:  # noqa: N802
        if self._griff is not None:
            weg = self._griff - ereignis.position()
            self._griff = ereignis.position()
            self.verschiebe(weg.x(), weg.y())

    def mouseReleaseEvent(self, _ereignis) -> None:  # noqa: N802
        self._griff = None
        self.unsetCursor()

    def keyPressEvent(self, ereignis) -> None:  # noqa: N802
        taste, k = ereignis.key(), Qt.Key
        if taste in (k.Key_Plus, k.Key_Equal):
            self.zoome(1.4)
        elif taste == k.Key_Minus:
            self.zoome(1 / 1.4)
        elif taste == k.Key_0:
            self.einpassen()
        elif taste in (k.Key_Left, k.Key_Right, k.Key_Up, k.Key_Down) and self._zoom > 1.001:
            dx, dy = {k.Key_Left: (-60, 0), k.Key_Right: (60, 0), k.Key_Up: (0, -60), k.Key_Down: (0, 60)}[taste]
            self.verschiebe(dx, dy)
        else:
            super().keyPressEvent(ereignis)

    def resizeEvent(self, _ereignis) -> None:  # noqa: N802
        if self._bild:
            self._begrenze()
        self._lege_knoepfe()

    def _lege_knoepfe(self) -> None:
        self._knoepfe.adjustSize()
        feld = self._kartenfeld()
        self._knoepfe.move(round(feld.right()) - self._knoepfe.width() - 8,
                           round(feld.bottom()) - self._knoepfe.height() - 8)

    # ---- Malen ------------------------------------------------------------------------------------
    def _pfad(self, geometrie) -> QPainterPath:
        """Geometrie in Fensterkoordinaten, auch mit Löchern und Linien."""
        ziel, karte, m = self._ziel(), self._bild.karte, self._mass()
        pfad = QPainterPath()
        for teil in getattr(geometrie, "geoms", [geometrie]):
            if teil.is_empty:
                continue
            ringe = [teil.exterior, *teil.interiors] if teil.geom_type == "Polygon" else [teil]
            for ring in ringe:
                for i, c in enumerate(ring.coords):
                    p = self._bild.punkt(c[0], c[1])
                    p = QPointF(ziel.x() + (p.x() - karte.x()) * m, ziel.y() + (p.y() - karte.y()) * m)
                    pfad.lineTo(p) if i else pfad.moveTo(p)
        return pfad

    def paintEvent(self, _ereignis) -> None:  # noqa: N802
        f = farben()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(f.linie), 1))
        painter.setBrush(QColor("#FFFFFF"))  # Der Plan bleibt auch im Dunkeln Papier
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        if self._bild is None:
            painter.end()
            return
        self._lege_knoepfe()
        feld, ziel = self._kartenfeld(), self._ziel()
        painter.save()
        painter.setClipRect(feld.intersected(ziel))
        self._svg.setViewBox(self._bild.karte)
        self._svg.render(painter, ziel)
        if self._regel:
            for geometrie in self._bild.formen[self._regel][1]:
                pfad = self._pfad(geometrie)
                for farbe, breite in (("#FFFFFF", 9), (HELL.akzent, 5)):
                    painter.setPen(QPen(QColor(farbe), breite, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                        Qt.PenJoinStyle.RoundJoin))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(pfad)
        painter.restore()
        m = self._legendenmass()
        legende = self._bild.legende
        platz = QRectF((self.width() - legende.width() * m) / 2, self.height() - self.RAND - legende.height() * m,
                       legende.width() * m, legende.height() * m)
        painter.setClipRect(platz)
        self._svg.setViewBox(legende)
        self._svg.render(painter, platz)
        painter.end()
