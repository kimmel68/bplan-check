"""Grundstuecksgrenze aus GeoJSON oder WKT lesen."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import shapely
from pyproj import Transformer
from shapely import union_all
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from .xplan import normiere_crs


class GrundstueckFehler(Exception):
    """Grundstücksdatei kann nicht gelesen werden."""


@dataclass
class Grundstueck:
    geometrie: BaseGeometry
    crs: str | None = None  # None: Bezugssystem des Plans
    hinweise: list = field(default_factory=list)


def _im_gradbereich(g) -> bool:
    x0, y0, x1, y1 = g.bounds
    return -180 <= x0 and x1 <= 180 and -90 <= y0 and y1 <= 90


def lies_grundstueck(pfad) -> Grundstueck:
    try:
        with open(pfad, encoding="utf-8-sig") as f:
            text = f.read().strip()
    except (OSError, UnicodeDecodeError):
        raise GrundstueckFehler(f"Grundstücksdatei kann nicht gelesen werden: {pfad}") from None
    crs, hinweise = None, []
    ist_json = text.startswith("{")
    try:
        if ist_json:
            d = json.loads(text)
            if d.get("crs"):
                name = d["crs"]["properties"]["name"]
                crs = "EPSG:4326" if "CRS84" in name else normiere_crs(name)
            if d.get("type") == "FeatureCollection":
                roh = [f["geometry"] for f in d["features"]]
            elif d.get("type") == "Feature":
                roh = [d["geometry"]]
            else:
                roh = [d]
            teile = [shape(g) for g in roh]
        else:
            m = re.match(r"SRID=(\d+)\s*;\s*", text, re.I)
            if m:
                crs, text = f"EPSG:{m[1]}", text[m.end():]
            teile = [shapely.from_wkt(text)]
        teile = [shapely.force_2d(t) for t in teile]
        if not teile or any(t.geom_type not in ("Polygon", "MultiPolygon") or not t.is_valid or t.area <= 0
                            for t in teile):
            raise ValueError
        g = union_all(teile)
    except Exception:
        raise GrundstueckFehler(f"Grundstück muss eine gültige Fläche als GeoJSON oder WKT sein: {pfad}") from None
    if crs is None and _im_gradbereich(g):
        if not ist_json:
            raise GrundstueckFehler(f"WKT in Grad braucht eine Angabe wie 'SRID=4326;': {pfad}")
        crs = "EPSG:4326"
    if crs == "EPSG:4326":
        t = Transformer.from_crs(4326, 25832, always_xy=True)
        g = shapely.transform(g, lambda xy: __import__("numpy").column_stack(t.transform(xy[:, 0], xy[:, 1])))
        crs = "EPSG:25832"
        hinweise.append("Grundstück von geografischen Koordinaten nach EPSG:25832 umgerechnet.")
    return Grundstueck(g, crs, hinweise)
