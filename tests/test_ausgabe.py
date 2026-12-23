"""K5 (GPKG), K6 (BCF), Begleitdateien der Ebenen und Kamera."""
import json
import math
import xml.etree.ElementTree as ET
import zipfile

import geopandas as gpd
import ifcopenshell
import pyogrio
import pytest
from shapely.geometry import Polygon, box

from beispielwelt import E0, N0, drehung_ecken, lauf, ring
from bplancheck.auswertung import deutsch

EBENEN = ["verstoesse", "gebaeudeumriss", "grundstueck", "ueberbaubare_flaechen", "baugebiete"]


def test_deutsche_zahlen_lassen_ein_datum_stehen():
    assert deutsch("GRZ = 0.1600, Fassung vom 13.05.2017.") == "GRZ = 0,1600, Fassung vom 13.05.2017."


# K5
def test_k5_gpkg_ebenen_crs_und_flaeche(tmp_path):
    erg = lauf(tmp_path, ring(7, 5, 17, 15))  # Baugrenze verletzt, ist = 10,00 m²
    gpkg = erg.ausgabe / "ebenen.gpkg"
    assert gpkg.is_file()
    assert set(EBENEN) <= {n for n, _ in pyogrio.list_layers(gpkg)}
    v = gpd.read_file(gpkg, layer="verstoesse")
    assert len(v) == 1
    assert v.crs.to_epsg() == 25832
    zeile = v.iloc[0]
    assert {"regel", "status", "ist", "soll", "einheit", "rechenweg"} <= set(v.columns)
    assert zeile["regel"] == "baugrenze"
    assert v.geometry.area.iloc[0] == pytest.approx(zeile["ist"], abs=0.01)
    for name in EBENEN[1:]:
        g = gpd.read_file(gpkg, layer=name)
        assert g.crs.to_epsg() == 25832 and len(g) >= 1


def test_k5_leere_verstoesse_ebene_ist_trotzdem_da(tmp_path):
    erg = lauf(tmp_path, ring(5, 5, 15, 15))  # alles erfüllt
    gpkg = erg.ausgabe / "ebenen.gpkg"
    assert "verstoesse" in {n for n, _ in pyogrio.list_layers(gpkg)}
    assert len(gpd.read_file(gpkg, layer="verstoesse")) == 0
    geo = json.loads((erg.ausgabe / "verstoesse.geojson").read_text(encoding="utf-8"))
    assert geo["type"] == "FeatureCollection" and geo["features"] == []


def test_ebenen_stildateien_und_geojson(tmp_path):
    erg = lauf(tmp_path, ring(7, 5, 17, 15))
    for name in EBENEN:
        qml = erg.ausgabe / f"{name}.qml"
        assert qml.is_file()
        ET.fromstring(qml.read_text(encoding="utf-8"))  # wohlgeformt
    geo = json.loads((erg.ausgabe / "verstoesse.geojson").read_text(encoding="utf-8"))
    assert len(geo["features"]) == 1
    assert geo["features"][0]["properties"]["regel"] == "baugrenze"


# K6
def _kamera(viewpoint):
    cam = viewpoint.find("PerspectiveCamera")
    vp = [float(cam.find(f"CameraViewPoint/{k}").text) for k in "XYZ"]
    d = [float(cam.find(f"CameraDirection/{k}").text) for k in "XYZ"]
    return vp, d


def test_k6_bcf_struktur_topics_und_kamera_bei_gedrehtem_modell(tmp_path):
    grad = 30.0
    # Gebäude 10 x 8 m, um 30 Grad gedreht, Ursprung bei (12, 12); ragt über die überbaubare Fläche (4..16)
    c, s = math.cos(math.radians(grad)), math.sin(math.radians(grad))
    ursprung = (E0 + 12, N0 + 12)
    ecken = [(ursprung[0] + c * x - s * y, ursprung[1] + s * x + c * y)
             for x, y in [(0, 0), (10, 0), (10, 8), (0, 8)]]
    erg = lauf(tmp_path, ecken, grundstueck=ring(0, 0, 30, 30), plan_kw={"baulinie": False})
    verletzt = [e for e in erg.ergebnisse if e.status == "verletzt"]
    assert [e.regel for e in verletzt] == ["baugrenze"]

    with zipfile.ZipFile(erg.ausgabe / "verstoesse.bcf") as z:
        namen = z.namelist()
        assert "bcf.version" in namen
        ET.fromstring(z.read("bcf.version"))
        assert "2.1" in z.read("bcf.version").decode("utf-8")
        ordner = sorted({n.split("/")[0] for n in namen if "/" in n})
        assert len(ordner) == len(verletzt)  # ein Topic je Verstoß
        ifc = ifcopenshell.open(str(erg.ausgabe.parent / "haus.ifc"))
        guids = {e.GlobalId for e in ifc.by_type("IfcElement")}
        for o in ordner:
            assert len(o) == 36  # GUID als Ordnername
            markup = ET.fromstring(z.read(f"{o}/markup.bcf"))
            topic = markup.find("Topic")
            assert topic is not None and topic.get("Guid")
            assert topic.findtext("Title")
            assert topic.findtext("Priority")
            assert topic.findtext("CreationDate")
            assert topic.findtext("CreationAuthor") == "bplancheck"
            assert "m²" in topic.findtext("Description")  # Rechenweg steht im Topic
            assert z.read(f"{o}/snapshot.png")[:8] == b"\x89PNG\r\n\x1a\n"
            vp = ET.fromstring(z.read(f"{o}/viewpoint.bcfv"))
            cam_pos, cam_dir = _kamera(vp)
            komponenten = [c.get("IfcGuid") for c in vp.findall("Components/Selection/Component")]
            assert komponenten and set(komponenten) <= guids

            # Ort des Verstoßes in Modellkoordinaten: Ursprung und Achse aus den Ecken des Gebäudes
            umriss = Polygon(ecken)
            uebf = box(E0 + 4, N0 + 4, E0 + 16, N0 + 16)
            ort = umriss.difference(uebf).representative_point()
            ex, ey = ecken[1][0] - ecken[0][0], ecken[1][1] - ecken[0][1]
            laenge = math.hypot(ex, ey)
            ux, uy = ex / laenge, ey / laenge
            dx, dy = ort.x - ecken[0][0], ort.y - ecken[0][1]
            lx, ly = ux * dx + uy * dy, -uy * dx + ux * dy   # lokal, Meter
            # Blickachse (Horizontalprojektion) geht höchstens 1 m am Ort vorbei
            hx, hy = cam_dir[0], cam_dir[1]
            n = math.hypot(hx, hy)
            abstand = abs((lx - cam_pos[0]) * hy / n - (ly - cam_pos[1]) * hx / n)
            assert abstand <= 1.0, abstand
            # Kamera steht über dem Ort und blickt nach unten auf ihn
            assert cam_dir[2] < 0 and cam_pos[2] > 0
            # Kamera ist schräg: Blickrichtung hat horizontale und vertikale Anteile
            assert abs(cam_dir[2]) > 0.1 and n > 0.1


def test_k6_camera_zielt_ohne_drehung_auf_den_ort(tmp_path):
    erg = lauf(tmp_path, ring(7, 5, 17, 15), grundstueck=ring(0, 0, 30, 30))
    with zipfile.ZipFile(erg.ausgabe / "verstoesse.bcf") as z:
        ordner = [n.split("/")[0] for n in z.namelist() if n.endswith("markup.bcf")][0]
        vp = ET.fromstring(z.read(f"{ordner}/viewpoint.bcfv"))
    cam_pos, cam_dir = _kamera(vp)
    # Lokaler Nullpunkt ist die erste Ecke (E0+7, N0+5); der Verstoß liegt im Streifen x 16..17, y 5..15
    lx, ly = 16.5 - 7.0, 10.0 - 5.0
    hx, hy = cam_dir[0], cam_dir[1]
    n = math.hypot(hx, hy)
    abstand = abs((lx - cam_pos[0]) * hy / n - (ly - cam_pos[1]) * hx / n)
    assert abstand <= 1.0, abstand
    assert cam_dir[2] < 0


def test_kein_bcf_ohne_verstoss(tmp_path):
    erg = lauf(tmp_path, ring(5, 5, 15, 15))
    assert not (erg.ausgabe / "verstoesse.bcf").exists()


def test_lageplan_snapshot_und_bericht_bilder_existieren(tmp_path):
    erg = lauf(tmp_path, ring(7, 5, 17, 15))
    with zipfile.ZipFile(erg.ausgabe / "verstoesse.bcf") as z:
        bilder = [n for n in z.namelist() if n.endswith("snapshot.png")]
        assert len(bilder) == 1


def test_verstoss_stil_fuellt_nur_die_baugrenze():
    """In QGIS war bei einer GRZ-Verletzung das ganze Gebäude rot gefüllt und verdeckte die Überschreitung."""
    from bplancheck.ebenen import _verstoss_stil
    wurzel = ET.fromstring(_verstoss_stil())
    symbol = {r.get("filter"): r.get("symbol") for r in wurzel.iter("rule")}
    stil = {s.get("name"): next((o.get("value") for o in s.iter("Option") if o.get("name") == "style"), None)
            for s in wurzel.iter("symbol")}
    assert stil[symbol["\"regel\" = 'baugrenze'"]] == "solid"
    assert stil[symbol["ELSE"]] == "no"
