"""Einstieg in das Fenster (bplancheck fenster).

Die Oberfläche liegt in oberflaeche/ und braucht PySide6. Kommandozeile und QGIS-Plugin laden sie nie.
"""
from __future__ import annotations

from .cli import Bedienfehler


def starte():
    """Öffnet das Fenster und läuft, bis es geschlossen wird."""
    try:
        from .oberflaeche.hauptfenster import starte as oeffne
    except ImportError as e:
        if (e.name or "").partition(".")[0] != "PySide6":
            raise
        raise Bedienfehler("Für das Fenster fehlt PySide6. Installieren mit: "
                           "python -m pip install PySide6-Essentials") from None
    oeffne()
