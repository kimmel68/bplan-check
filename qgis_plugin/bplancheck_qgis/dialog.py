"""Dialog: Eingaben sammeln, bplancheck über QProcess starten, Ebenen mit Stil in eine Gruppe laden.

Das Plugin rechnet nicht selbst. Es startet das Python aus den Einstellungen (mit installiertem bplancheck)
und liest danach die Ausgabedateien.
"""
import os
import time
from pathlib import Path

from qgis.core import QgsCoordinateTransform, QgsProject, QgsRectangle, QgsSettings, QgsVectorLayer
from qgis.PyQt.QtCore import QProcess, QProcessEnvironment, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                                 QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from .aufruf import baue_argumente, deute_lauf, neuer_laufordner, saubere_umgebung

EINSTELLUNG_PYTHON = "bplancheck/python"
# Ebenen aus ebenen.gpkg, oben zuerst
EBENEN = ("verstoesse", "gebaeudeumriss", "ueberbaubare_flaechen", "baugebiete", "grundstueck")
GRUPPE = "B-Plan-Check"


class BPlanCheckDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle("B-Plan-Check")
        self.setMinimumWidth(640)
        self._prozess = None
        self._ausgabe = None

        self.plan = QLineEdit()
        self.ifc = QLineEdit()
        self.grundstueck = QLineEdit()
        self.ausgabe = QLineEdit(os.path.join(os.path.expanduser("~"), "B-Plan-Check-Ergebnis"))
        self.versatz = QLineEdit()
        self.versatz.setPlaceholderText("nur ohne Georeferenz im Modell: ost,nord,drehung,hoehe")
        self.python = QLineEdit(QgsSettings().value(EINSTELLUNG_PYTHON, "", type=str))
        self.python.setPlaceholderText("Python mit installiertem bplancheck, z. B. .../venv/Scripts/python.exe")

        formular = QFormLayout()
        formular.addRow("Bebauungsplan (GML):", self._zeile(self.plan, self._waehle_datei(self.plan, "*.gml *.xml")))
        formular.addRow("Gebäudemodell (IFC):", self._zeile(self.ifc, self._waehle_datei(self.ifc, "*.ifc")))
        formular.addRow("Grundstück:", self._zeile(self.grundstueck,
                                                   self._waehle_datei(self.grundstueck, "*.geojson *.json *.wkt *.txt")))
        formular.addRow("Ausgabeordner:", self._zeile(self.ausgabe, self._waehle_ordner(self.ausgabe)))
        formular.addRow("Versatz:", self.versatz)
        formular.addRow("Python (Einstellung):", self._zeile(self.python, self._waehle_datei(self.python, "*.exe *")))

        self.knopf = QPushButton("Prüfen")
        self.knopf.clicked.connect(self.pruefen)
        self.bericht = QPushButton("Bericht öffnen")
        self.bericht.setEnabled(False)
        self.bericht.clicked.connect(self._bericht_oeffnen)
        self.status = QLabel("Bereit.")
        self.status.setWordWrap(True)
        self.protokoll = QPlainTextEdit()
        self.protokoll.setReadOnly(True)
        self.protokoll.setMaximumHeight(160)

        haupt = QVBoxLayout(self)
        haupt.addLayout(formular)
        knoepfe = QHBoxLayout()
        knoepfe.addWidget(self.knopf, 1)
        knoepfe.addWidget(self.bericht)
        haupt.addLayout(knoepfe)
        haupt.addWidget(self.status)
        haupt.addWidget(self.protokoll)

    # ------------------------------------------------------------ Hilfen für Eingabefelder
    @staticmethod
    def _zeile(feld, knopf):
        zeile = QHBoxLayout()
        zeile.setContentsMargins(0, 0, 0, 0)
        zeile.addWidget(feld)
        zeile.addWidget(knopf)
        widget = QWidget()
        widget.setLayout(zeile)
        return widget

    def _waehle_datei(self, feld, muster):
        def wahl():
            pfad, _ = QFileDialog.getOpenFileName(self, "Datei wählen", feld.text(), muster)
            if pfad:
                feld.setText(pfad)
        knopf = QPushButton("…")
        knopf.clicked.connect(wahl)
        return knopf

    def _waehle_ordner(self, feld):
        def wahl():
            pfad = QFileDialog.getExistingDirectory(self, "Ausgabeordner wählen", feld.text())
            if pfad:
                feld.setText(pfad)
        knopf = QPushButton("…")
        knopf.clicked.connect(wahl)
        return knopf

    # ------------------------------------------------------------ Lauf
    def pruefen(self):
        if self._prozess is not None:
            return
        fehlt = [n for n, feld in (("Bebauungsplan", self.plan), ("Gebäudemodell", self.ifc),
                                   ("Grundstück", self.grundstueck), ("Python", self.python))
                 if not feld.text().strip()]
        if fehlt:
            QMessageBox.warning(self, "B-Plan-Check", "Bitte angeben: " + ", ".join(fehlt) + ".")
            return
        QgsSettings().setValue(EINSTELLUNG_PYTHON, self.python.text().strip())
        # QGIS hält die geladenen Ebenen offen, darum schreibt jeder Lauf in einen eigenen Unterordner.
        self._ausgabe = neuer_laufordner(self.ausgabe.text().strip())
        args = baue_argumente(python=self.python.text().strip(), plan=self.plan.text().strip(),
                              ifc=self.ifc.text().strip(), grundstueck=self.grundstueck.text().strip(),
                              ausgabe=self._ausgabe, versatz=self.versatz.text().strip() or None)
        self._prozess = QProcess(self)
        umgebung = QProcessEnvironment()
        for name, wert in saubere_umgebung(os.environ).items():
            umgebung.insert(name, wert)
        self._prozess.setProcessEnvironment(umgebung)
        self._prozess.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._prozess.finished.connect(self._fertig)
        self._prozess.errorOccurred.connect(self._fehler)
        self.knopf.setEnabled(False)
        self.bericht.setEnabled(False)
        self.status.setText("Prüfung läuft …")
        self.protokoll.clear()
        self._beginn = time.time()
        self._prozess.start(args[0], args[1:])

    def _fehler(self, fehler):
        if fehler == QProcess.ProcessError.FailedToStart:
            self._abschluss("Das Python aus den Einstellungen kann nicht gestartet werden.", False)

    def _fertig(self, code, _status):
        ausgabe = bytes(self._prozess.readAllStandardOutput()).decode("utf-8", "replace")
        self.protokoll.setPlainText(ausgabe)
        self._abschluss(*deute_lauf(code, self._ausgabe, self._beginn))

    def _abschluss(self, text, gelungen):
        self._prozess = None
        self.knopf.setEnabled(True)
        self.bericht.setEnabled(gelungen)
        self.status.setText(text)
        if gelungen:
            self._ebenen_laden()

    def _bericht_oeffnen(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._ausgabe / "bericht.html")))

    # ------------------------------------------------------------ Ebenen in QGIS
    def _ebenen_laden(self):
        gpkg = self._ausgabe / "ebenen.gpkg"
        if not gpkg.is_file():
            return
        projekt = QgsProject.instance()
        wurzel = projekt.layerTreeRoot()
        alt = wurzel.findGroup(GRUPPE)
        if alt is not None:
            wurzel.removeChildNode(alt)
        leer = not projekt.mapLayers()
        gruppe = wurzel.insertGroup(0, GRUPPE)
        geladen = []
        for name in EBENEN:
            ebene = QgsVectorLayer(f"{gpkg}|layername={name}", name, "ogr")
            if not ebene.isValid():
                continue
            stil = self._ausgabe / f"{name}.qml"
            if stil.is_file():
                ebene.loadNamedStyle(str(stil))
            projekt.addMapLayer(ebene, False)
            gruppe.addLayer(ebene)
            geladen.append(ebene)
        self._hinzoomen(projekt, geladen, leer)

    def _hinzoomen(self, projekt, ebenen, leer):
        """Karte auf das Ergebnis richten. Ein leeres Projekt übernimmt das Koordinatensystem des Plans."""
        if not ebenen:
            return
        if leer:
            projekt.setCrs(ebenen[0].crs())
        rahmen = QgsRectangle()
        for ebene in ebenen:
            if ebene.featureCount() > 0:
                wandler = QgsCoordinateTransform(ebene.crs(), projekt.crs(), projekt)
                rahmen.combineExtentWith(wandler.transformBoundingBox(ebene.extent()))
        karte = self.iface.mapCanvas()
        if not rahmen.isEmpty():
            rahmen.scale(1.1)
            karte.setExtent(rahmen)
        karte.refresh()
