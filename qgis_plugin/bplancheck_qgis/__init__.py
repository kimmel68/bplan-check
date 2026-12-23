"""B-Plan-Check für QGIS: Einstieg des Plugins."""


def classFactory(iface):
    from .plugin import BPlanCheckPlugin

    return BPlanCheckPlugin(iface)
