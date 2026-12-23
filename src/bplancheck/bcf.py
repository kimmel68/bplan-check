"""BCF 2.1: je verletzter Regel ein Topic mit Kamera, betroffenen Bauteilen und Lageplan-Ausschnitt.

Die Kamera steht in Modellkoordinaten (Meter, lokales Bezugssystem des IFC-Modells). Der Ort des
Verstoßes wird aus dem Bezugssystem des Plans über die Georeferenz (IfcMapConversion bzw. --versatz)
zurückgerechnet.
"""
from __future__ import annotations

import datetime
import io
import uuid
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from pyproj import Transformer

from . import lageplan
from .auswertung import deutsch, regel_name
from .regeln import ETRS89, VERLETZT

PRIORITAET = "Major"
ABSTAND = 12.0  # m, Kamera steht 12 m westlich, 12 m südlich und 12 m über dem Ort (45 Grad nach unten)
ERSTELLER = "bplancheck"


def _modell_punkt(daten, x, y):
    """Punkt im Bezugssystem des Plans -> (x, y) lokal in Metern."""
    lage = daten.modell.lage
    if lage is None:
        raise ValueError("Modell ist nicht georeferenziert; BCF-Kamera nicht berechenbar.")
    massstab, c, si, ost, nord, _ = lage
    crs_modell, crs_plan = daten.modell.crs, daten.plan.crs
    if crs_modell and crs_plan and crs_modell != crs_plan:
        if crs_modell in ETRS89 and crs_plan in ETRS89:
            x, y = Transformer.from_crs(crs_plan, crs_modell, always_xy=True).transform(x, y)
    dx, dy = x - ost, y - nord
    return (c * dx + si * dy) / massstab, (-si * dx + c * dy) / massstab


def _ort(geometrie):
    """Repräsentativer Punkt des Verstoßes im Planbezugssystem."""
    teile = getattr(geometrie, "geoms", [geometrie])
    groesste = max(teile, key=lambda g: g.area if g.area > 0 else g.length)
    return groesste.representative_point()


def _kamera(daten, x, y):
    zh = daten.modell.oberkante * 0.5 if daten.modell.oberkante > 0 else 1.5
    lx, ly = x, y
    vp = (lx - ABSTAND, ly - ABSTAND, zh + ABSTAND)
    richtung = (ABSTAND, ABSTAND, -ABSTAND)
    n = (sum(v * v for v in richtung)) ** 0.5
    return vp, tuple(v / n for v in richtung)


def _xyz(tag, werte):
    return f"<{tag}>" + "".join(f"<{k}>{v:.6f}</{k}>" for k, v in zip("XYZ", werte)) + f"</{tag}>"


def _viewpoint(guid, vp, richtung, bauteile):
    komponenten = "".join(f'<Component IfcGuid="{escape(g)}"/>' for g in bauteile)
    teile = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<VisualizationInfo Guid="{guid}">',
        "<PerspectiveCamera>",
        _xyz("CameraViewPoint", vp), _xyz("CameraDirection", richtung), _xyz("CameraUpVector", (0, 0, 1)),
        "<FieldOfView>60</FieldOfView>",
        "</PerspectiveCamera>",
    ]
    if komponenten:
        teile.append(f"<Components><Selection>{komponenten}</Selection></Components>")
    teile.append("</VisualizationInfo>")
    return "\n".join(teile)


def _markup(topic_guid, vp_guid, titel, beschreibung, zeit, dateiname, regel):
    return "\n".join([
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<Markup>",
        "<Header><File IsExternal=\"false\">"
        f"<Filename>{escape(dateiname)}</Filename><Date>{zeit}</Date></File></Header>",
        f'<Topic Guid="{topic_guid}" TopicType="Issue" TopicStatus="Open">',
        f"<Title>{escape(titel)}</Title>",
        f"<Priority>{PRIORITAET}</Priority>",
        f"<Labels>bplancheck</Labels><Labels>{escape(regel)}</Labels>",
        f"<CreationDate>{zeit}</CreationDate>",
        f"<CreationAuthor>{ERSTELLER}</CreationAuthor>",
        f"<Description>{escape(beschreibung)}</Description>",
        "</Topic>",
        f'<Viewpoints Guid="{vp_guid}"><Viewpoint>viewpoint.bcfv</Viewpoint>'
        "<Snapshot>snapshot.png</Snapshot></Viewpoints>",
        "</Markup>",
    ])


def schreibe_bcf(pfad, daten) -> int:
    """Schreibt die BCF-Datei. Liefert die Zahl der Topics (= Zahl der verletzten Regeln)."""
    pfad = Path(pfad)
    verstoesse = [e for e in daten.ergebnisse if e.status == VERLETZT]
    zeit = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("bcf.version", '<?xml version="1.0" encoding="UTF-8"?>\n'
                   '<Version VersionId="2.1"><DetailedVersion>2.1</DetailedVersion></Version>')
        for e in verstoesse:
            geo = e.geometrie if e.geometrie is not None and not e.geometrie.is_empty else daten.umriss
            x, y = _modell_punkt(daten, *_ort(geo).coords[0])
            vp, richtung = _kamera(daten, x, y)
            guids = [g for g, bauteil in daten.bauteile
                     if bauteil is not None and not bauteil.is_empty and bauteil.intersects(geo.buffer(0.1))]
            if not guids and daten.umriss is not None and not daten.umriss.is_empty:
                guids = [g for g, bauteil in daten.bauteile if bauteil.intersects(daten.umriss.buffer(0.1))]
            topic, vis, ordner = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
            titel = f"{regel_name(e.regel)} verletzt"
            beschreibung = deutsch(e.rechenweg)
            z.writestr(f"{ordner}/markup.bcf", _markup(topic, vis, titel, beschreibung, zeit,
                                                       daten.modell_datei, e.regel))
            z.writestr(f"{ordner}/viewpoint.bcfv", _viewpoint(vis, vp, richtung, guids))
            bild = lageplan.png(daten, ausschnitt=lageplan.ausschnitt_um(geo), breite_cm=12.0, hoehe_cm=10.0,
                                dpi=110)
            z.writestr(f"{ordner}/snapshot.png", bild)
    pfad.write_bytes(puffer.getvalue())
    return len(verstoesse)
