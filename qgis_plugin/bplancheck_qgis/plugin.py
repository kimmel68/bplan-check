"""QGIS-Plugin: Menüeintrag und Werkzeugleiste für den Dialog."""
from qgis.PyQt.QtWidgets import QAction

from .dialog import BPlanCheckDialog

MENU = "&B-Plan-Check"


class BPlanCheckPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.aktion = None
        self.dialog = None

    def initGui(self):
        self.aktion = QAction("B-Plan-Check prüfen …", self.iface.mainWindow())
        self.aktion.triggered.connect(self.starte)
        self.iface.addPluginToMenu(MENU, self.aktion)
        self.iface.addToolBarIcon(self.aktion)

    def unload(self):
        if self.aktion is not None:
            self.iface.removePluginMenu(MENU, self.aktion)
            self.iface.removeToolBarIcon(self.aktion)
            self.aktion = None
        if self.dialog is not None:
            self.dialog.close()
            self.dialog = None

    def starte(self):
        if self.dialog is None:
            self.dialog = BPlanCheckDialog(self.iface, self.iface.mainWindow())
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
