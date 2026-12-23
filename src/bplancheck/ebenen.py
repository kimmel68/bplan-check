"""Ebenen für QGIS: GeoPackage mit fünf Ebenen, verstoesse.geojson und je Ebene eine .qml-Stildatei.

Alle Ebenen liegen im Bezugssystem des Plans. Die Ebene verstoesse ist auch leer vorhanden.
"""
from __future__ import annotations

import json
import uuid
import warnings
from pathlib import Path
from xml.sax.saxutils import quoteattr

import geopandas as gpd
from shapely.geometry import mapping

from .auswertung import deutsch
from .regeln import VERLETZT

EBENEN = ("verstoesse", "gebaeudeumriss", "grundstueck", "ueberbaubare_flaechen", "baugebiete")
VERSTOSS_SPALTEN = ["regel", "status", "ist", "soll", "einheit", "rechenweg"]


def _zahl(v):
    return None if v is None else float(v)


def _werte_text(werte: dict) -> str:
    teile = []
    for k in ("GRZ", "GFZ", "Z", "Zzwingend", "Zmin", "Zmax"):
        if k in werte:
            teile.append(f"{k} {werte[k]:g}")
    for h in werte.get("hoehen", []):
        teile.append("Höhe " + " ".join(f"{k}={v}" for k, v in h.items()))
    return "; ".join(teile)


def _handeingabe(flaeche) -> str:
    return ", ".join(sorted(flaeche.handwerte))


def _verstoesse(daten):
    zeilen = []
    for e in daten.ergebnisse:
        if e.status == VERLETZT and e.geometrie is not None and not e.geometrie.is_empty:
            zeilen.append({"regel": e.regel, "status": e.status, "ist": _zahl(e.ist), "soll": _zahl(e.soll),
                           "einheit": e.einheit, "rechenweg": deutsch(e.rechenweg),
                           "geometry": e.geometrie})
    return zeilen


def _frame(zeilen, spalten, crs):
    gdf = gpd.GeoDataFrame(zeilen, columns=[*spalten, "geometry"], geometry="geometry", crs=crs)
    return gdf


def _ebenen(daten):
    """Liefert {Ebenenname: GeoDataFrame}."""
    crs = daten.plan.crs
    plan = daten.plan
    verst = _verstoesse(daten)
    ebenen = {"verstoesse": _frame(verst, VERSTOSS_SPALTEN, crs)}
    umriss = [] if daten.umriss is None or daten.umriss.is_empty else [{
        "name": "Gebäudeumriss", "oberkante_m": round(daten.modell.oberkante, 3),
        "oberkante_nhn": None if daten.modell.oberkante_nhn is None else round(daten.modell.oberkante_nhn, 3),
        "modell": daten.modell_datei, "georeferenziert": bool(daten.modell.georeferenziert),
        "geometry": daten.umriss}]
    ebenen["gebaeudeumriss"] = _frame(umriss, ["name", "oberkante_m", "oberkante_nhn", "modell",
                                               "georeferenziert"], crs if daten.modell.georeferenziert else None)
    grund = [] if daten.grundstueck is None or daten.grundstueck.is_empty else [{
        "name": "Grundstück", "datei": daten.grundstueck_datei, "geometry": daten.grundstueck}]
    ebenen["grundstueck"] = _frame(grund, ["name", "datei"], crs)
    ebenen["ueberbaubare_flaechen"] = _frame([{
        "gml_id": u.id, "Z": u.werte.get("Z"), "Zzwingend": u.werte.get("Zzwingend"),
        "hoehe": _werte_text({"hoehen": u.werte.get("hoehen", [])}) or None,
        "von_hand": _handeingabe(u) or None, "geometry": u.geometrie} for u in plan.uebf],
        ["gml_id", "Z", "Zzwingend", "hoehe", "von_hand"], crs)
    ebenen["baugebiete"] = _frame([{
        "gml_id": b.id, "GRZ": b.werte.get("GRZ"), "GFZ": b.werte.get("GFZ"),
        "werte": _werte_text(b.werte) or None, "von_hand": _handeingabe(b) or None, "geometry": b.geometrie}
        for b in plan.baugebiete], ["gml_id", "GRZ", "GFZ", "werte", "von_hand"], crs)
    return ebenen


def schreibe_gpkg(pfad, daten) -> Path:
    """GeoPackage mit den fünf Ebenen; bestehende Datei wird ersetzt."""
    pfad = Path(pfad)
    if pfad.exists():
        pfad.unlink()
    with warnings.catch_warnings():
        # Ohne Georeferenz gibt es keinen Gebäudeumriss im Bezugssystem des Plans; die Ebene bleibt ohne CRS.
        warnings.filterwarnings("ignore", message="'crs' was not provided", category=UserWarning)
        for i, (name, gdf) in enumerate(_ebenen(daten).items()):
            gdf.to_file(pfad, layer=name, driver="GPKG", mode="w" if i == 0 else "a", engine="pyogrio",
                        geometry_type="Unknown")
    return pfad


def _geojson_crs(crs):
    if not crs:
        return None
    return {"type": "name", "properties": {"name": f"urn:ogc:def:crs:{crs.replace(':', '::')}"}}


def schreibe_geojson(pfad, daten) -> Path:
    """verstoesse.geojson mit den Verstößen (leere FeatureCollection, wenn es keine gibt)."""
    pfad = Path(pfad)
    merkmale = []
    for z in _verstoesse(daten):
        eig = {k: z[k] for k in VERSTOSS_SPALTEN}
        merkmale.append({"type": "Feature", "properties": eig, "geometry": mapping(z["geometry"])})
    dok = {"type": "FeatureCollection", "crs": _geojson_crs(daten.plan.crs), "features": merkmale}
    if dok["crs"] is None:
        del dok["crs"]
    pfad.write_text(json.dumps(dok, ensure_ascii=False, indent=1), encoding="utf-8")
    return pfad


# ---------------------------------------------------------------- Stile

def _eigen(name, wert):
    return f'<Option name="{name}" value={quoteattr(str(wert))} type="QString"/>'


def _fuell_symbol(name, farbe, rand, alpha=150, stil="solid", rand_stil="solid", rand_breite="0.5"):
    return f'''<symbol type="fill" name="{name}" alpha="1" clip_to_extent="1" force_rhr="0">
   <layer class="SimpleFill" locked="0" pass="0" enabled="1"><Option type="Map">
    {_eigen("color", f"{farbe},{alpha}")}{_eigen("outline_color", f"{rand},255")}
    {_eigen("outline_width", rand_breite)}{_eigen("outline_style", rand_stil)}{_eigen("style", stil)}
    {_eigen("joinstyle", "miter")}
   </Option></layer></symbol>'''


def _linien_symbol(name, farbe, breite="0.8", stil="solid"):
    return f'''<symbol type="line" name="{name}" alpha="1" clip_to_extent="1" force_rhr="0">
   <layer class="SimpleLine" locked="0" pass="0" enabled="1"><Option type="Map">
    {_eigen("line_color", f"{farbe},255")}{_eigen("line_width", breite)}{_eigen("line_style", stil)}
    {_eigen("joinstyle", "round")}{_eigen("capstyle", "round")}
   </Option></layer></symbol>'''


def _qml(xml_renderer: str) -> str:
    return f'''<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>
<qgis version="3.28.0" styleCategories="Symbology">
 {xml_renderer}
</qgis>
'''


def _einfach(symbol_xml):
    return (f'<renderer-v2 type="singleSymbol" symbollevels="0" enableorderby="0" forceraster="0">'
            f'<symbols>{symbol_xml}</symbols></renderer-v2>')


_STILE = {
    "gebaeudeumriss": lambda: _einfach(_fuell_symbol("0", "79,98,114", "44,58,70", 230)),
    "grundstueck": lambda: _einfach(_fuell_symbol("0", "255,255,255", "0,0,0", 0, stil="no", rand_breite="0.6")),
    "ueberbaubare_flaechen": lambda: _einfach(
        _fuell_symbol("0", "213,234,208", "46,125,50", 120, rand_stil="dash", rand_breite="0.4")),
    "baugebiete": lambda: _einfach(_fuell_symbol("0", "243,236,196", "184,168,106", 150)),
}


def _verstoss_stil():
    """Baulinie als Linie, Baugrenze gefüllt. Alles andere betrifft das ganze Gebäude und wird nur umrandet,
    sonst deckt es die Stelle zu, an der die Baugrenze überschritten ist."""
    def regel(name, titel, symbol):
        ausdruck = "ELSE" if name is None else f"\"regel\" = '{name}'"
        return (f'<rule key="{uuid.uuid4().hex}" filter={quoteattr(ausdruck)} label={quoteattr(titel)}'
                f' symbol="{symbol}"/>')
    return (
        '<renderer-v2 type="RuleRenderer" symbollevels="0" forceraster="0" enableorderby="0">'
        f'<rules key="{uuid.uuid4().hex}">'
        + regel("baulinie", "Baulinie nicht eingehalten", 0)
        + regel("baugrenze", "Außerhalb der Baugrenze", 1)
        + regel(None, "Ganzes Gebäude betroffen", 2)
        + "</rules><symbols>"
        + _linien_symbol("0", "215,25,28", "1.0")
        + _fuell_symbol("1", "215,25,28", "142,26,20", 150)
        + _fuell_symbol("2", "215,25,28", "215,25,28", 0, stil="no", rand_breite="0.8")
        + "</symbols></renderer-v2>")


def schreibe_stile(ordner) -> list:
    """Schreibt je Ebene eine .qml-Datei in den Ordner."""
    ordner = Path(ordner)
    ordner.mkdir(parents=True, exist_ok=True)
    geschrieben = []
    for name in EBENEN:
        xml = _verstoss_stil() if name == "verstoesse" else _STILE[name]()
        pfad = ordner / f"{name}.qml"
        pfad.write_text(_qml(xml), encoding="utf-8")
        geschrieben.append(pfad)
    return geschrieben
