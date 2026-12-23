"""Lageplan: Geltungsbereich, Baugebiete, überbaubare Flächen, Grundstück, Umriss, Verstöße.

Eine Zeichnung für HTML (SVG, Text als Pfade), PDF und BCF-Ausschnitt (PNG).
"""
from __future__ import annotations

import io
import math

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import rc_context  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import PathPatch, Patch  # noqa: E402
from matplotlib.path import Path as MPath  # noqa: E402
from shapely import union_all  # noqa: E402
from shapely.geometry import box  # noqa: E402
from shapely.geometry.polygon import orient  # noqa: E402

from .auswertung import _in_plan  # noqa: E402
from .regeln import VERLETZT  # noqa: E402

FARBE = {
    "geltungsbereich": "#8a8a8a", "baugebiet": "#f3ecc4", "uebf": "#d5ead0", "uebf_rand": "#2e7d32",
    "baulinie": "#000000", "grundstueck": "#000000", "umriss": "#4f6272", "uebergangen": "#2c3a46",
    "verstoss": "#d7261e",
}
MIN_KANTE = 30.0  # m, kleinster Ausschnitt
# Nur diese Regeln haben einen Ort im Plan. GRZ, GFZ, Geschosse und Höhe betreffen das ganze
# Gebäude: Sie bekommen einen roten Umriss, sonst sähe das ganze Gebäude falsch platziert aus.
ORTS_REGELN = ("baugrenze", "baulinie")


def _pfad(geometrie):
    """Matplotlib-Pfad mit Löchern; Außenringe gegen den Uhrzeigersinn, Löcher im Uhrzeigersinn."""
    verts, codes = [], []
    for p in getattr(geometrie, "geoms", [geometrie]):
        if p.geom_type != "Polygon" or p.is_empty:
            continue
        p = orient(p, 1.0)
        for ring in [p.exterior, *p.interiors]:
            c = list(ring.coords)
            verts += c
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(c) - 2) + [MPath.CLOSEPOLY]
    return MPath(verts, codes) if verts else None


def _flaeche(ax, geometrie, **kw):
    pfad = _pfad(geometrie)
    if pfad is not None:
        ax.add_patch(PathPatch(pfad, **kw))


def _linie(ax, geometrie, **kw):
    for teil in getattr(geometrie, "geoms", [geometrie]):
        if teil.geom_type in ("LineString", "LinearRing") and not teil.is_empty:
            x, y = teil.xy
            ax.plot(x, y, **kw)


def _sichtfenster(daten, ausschnitt):
    if ausschnitt is not None:
        return box(*ausschnitt.bounds)
    teile = [g for g in [daten.grundstueck, *(
        [daten.umriss] if daten.modell.georeferenziert else [])] if g is not None and not g.is_empty]
    teile += [e.geometrie for e in daten.ergebnisse if e.status == VERLETZT and e.geometrie is not None]
    if not teile:
        teile = [daten.plan.geltungsbereich] if daten.plan.geltungsbereich is not None else [box(0, 0, 1, 1)]
    x0, y0, x1, y1 = union_all(teile).buffer(6, join_style="mitre").bounds
    mx, my = max(x1 - x0, MIN_KANTE), max(y1 - y0, MIN_KANTE)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return box(cx - mx / 2, cy - my / 2, cx + mx / 2, cy + my / 2)


def _massstab(breite_m):
    ziel = breite_m * 0.2
    basis = 10 ** math.floor(math.log10(ziel))
    for f in (5, 2, 1):
        if f * basis <= ziel:
            return f * basis
    return basis


def zeichne(daten, *, ausschnitt=None, breite_cm=17.0, hoehe_cm=14.0):
    """Liefert die Figur. ausschnitt: optionales Rechteck im Planbezugssystem."""
    sicht = _sichtfenster(daten, ausschnitt)
    x0, y0, x1, y1 = sicht.bounds
    fig = plt.figure(figsize=(breite_cm / 2.54, hoehe_cm / 2.54))
    ax = fig.add_axes([0.03, 0.24, 0.80, 0.66])
    ax.set_facecolor("white")
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_linewidth(0.6)

    plan = daten.plan
    legende = []
    if plan.geltungsbereich is not None:
        gb = plan.geltungsbereich.intersection(sicht)
        if not gb.is_empty:
            _linie(ax, gb.boundary, color=FARBE["geltungsbereich"], lw=1.0, ls=(0, (6, 3)), zorder=1)
            legende.append(Line2D([], [], color=FARBE["geltungsbereich"], lw=1.0, ls=(0, (6, 3)),
                                  label="Geltungsbereich"))
    for b in plan.baugebiete:
        g = b.geometrie.intersection(sicht)
        if not g.is_empty:
            _flaeche(ax, g, facecolor=FARBE["baugebiet"], edgecolor="none", zorder=0)
    if plan.baugebiete:
        legende.append(Patch(facecolor=FARBE["baugebiet"], edgecolor="#b8a86a", label="Baugebiet"))
    for u in plan.uebf:
        g = u.geometrie.intersection(sicht)
        if not g.is_empty:
            _flaeche(ax, g, facecolor=FARBE["uebf"], edgecolor=FARBE["uebf_rand"], lw=1.0, ls="--", zorder=2)
    if plan.uebf:
        legende.append(Patch(facecolor=FARBE["uebf"], edgecolor=FARBE["uebf_rand"], ls="--",
                             label="Überbaubare Grundstücksfläche"))
    for b in plan.baulinien:
        g = b.geometrie.intersection(sicht)
        if not g.is_empty:
            _linie(ax, g, color=FARBE["baulinie"], lw=1.8, zorder=3)
    if plan.baulinien:
        legende.append(Line2D([], [], color=FARBE["baulinie"], lw=1.8, label="Baulinie"))
    if daten.grundstueck is not None and not daten.grundstueck.is_empty:
        g = daten.grundstueck.intersection(sicht)
        if not g.is_empty:
            _linie(ax, g.boundary, color=FARBE["grundstueck"], lw=1.4, zorder=4)
            legende.append(Line2D([], [], color=FARBE["grundstueck"], lw=1.4, label="Grundstück"))
    if daten.modell.georeferenziert and not daten.umriss.is_empty:
        g = daten.umriss.intersection(sicht)
        if not g.is_empty:
            _flaeche(ax, g, facecolor=FARBE["umriss"], edgecolor="none", alpha=0.9, zorder=5)
            legende.append(Patch(facecolor=FARBE["umriss"], edgecolor="#2c3a46", label="Gebäudeumriss"))
    # Was über den Umriss ragt, aber nicht mitgerechnet ist: Dachüberstand, Balkon, Kellerteile
    ragt = [_in_plan(u.grundriss, daten.modell.crs, daten.plan.crs) for u in daten.modell.uebergangen]
    if daten.modell.georeferenziert and ragt:
        g = union_all(ragt).difference(daten.umriss).intersection(sicht)
        if not g.is_empty:
            strich = {"lw": 1.2, "ls": "--"}
            _flaeche(ax, g, facecolor=FARBE["umriss"], edgecolor="none", alpha=0.18, zorder=5)
            _linie(ax, g.boundary.difference(daten.umriss.buffer(0.02)), color=FARBE["uebergangen"], zorder=8,
                   **strich)
            legende.append(Patch(facecolor=FARBE["umriss"] + "2e", edgecolor=FARBE["uebergangen"],
                                 label="Ragt über, nicht mitgerechnet", **strich))
    verletzt = [e for e in daten.ergebnisse if e.status == VERLETZT]
    orte = [e for e in verletzt if e.regel in ORTS_REGELN and e.geometrie is not None]
    baulinie_verletzt = False
    for e in orte:
        g = e.geometrie.intersection(sicht)
        if g.is_empty:
            continue
        _flaeche(ax, g, facecolor=FARBE["verstoss"], edgecolor="none", zorder=6)
        if e.regel == "baulinie":
            _linie(ax, g, color=FARBE["verstoss"], lw=2.6, zorder=7)
            baulinie_verletzt = True
    ganzes_gebaeude = any(e.regel not in ORTS_REGELN for e in verletzt)
    if daten.modell.georeferenziert and not daten.umriss.is_empty:
        g = daten.umriss.intersection(sicht)
        _linie(ax, g.boundary, color=FARBE["verstoss"] if ganzes_gebaeude else "#2c3a46",
               lw=2.0 if ganzes_gebaeude else 1.3, zorder=8)
        if ganzes_gebaeude:
            legende.append(Patch(facecolor="none", edgecolor=FARBE["verstoss"], lw=2.0,
                                 label="Verstoß am ganzen Gebäude"))
    if any(e.regel == "baugrenze" for e in orte):
        legende.append(Patch(facecolor=FARBE["verstoss"], edgecolor="none", label="Außerhalb der Baugrenze"))
    if baulinie_verletzt:
        legende.append(Line2D([], [], color=FARBE["verstoss"], lw=2.6, label="Baulinie nicht eingehalten"))
    if not verletzt:
        legende.append(Patch(facecolor="none", edgecolor="none", label="Kein Verstoß"))

    # Maßstabsbalken unten links im Kartenfeld
    laenge = _massstab(x1 - x0)
    bx, by = x0 + (x1 - x0) * 0.05, y0 + (y1 - y0) * 0.06
    ax.plot([bx, bx + laenge / 2, bx + laenge], [by, by, by], color="black", lw=2.2, zorder=9,
            solid_capstyle="butt")
    ax.plot([bx, bx + laenge], [by, by], color="white", lw=0.8, zorder=9)
    ax.text(bx + laenge / 2, by + (y1 - y0) * 0.02, f"{laenge:g} m".replace(".", ","), ha="center",
            va="bottom", fontsize=8, zorder=9, bbox=dict(facecolor="white", edgecolor="none", pad=1.2))

    # Nordpfeil oben rechts im Kartenfeld, weiß hinterlegt
    ax.annotate("", xy=(0.93, 0.90), xytext=(0.93, 0.70), xycoords="axes fraction",
                arrowprops=dict(arrowstyle="-|>", color="black", lw=1.2), zorder=9)
    ax.text(0.93, 0.915, "N", transform=ax.transAxes, ha="center", va="bottom", fontsize=10,
            fontweight="bold", zorder=9, bbox=dict(facecolor="white", edgecolor="none", pad=1.0))

    if not daten.modell.georeferenziert:
        ax.text(0.5, 0.02, "Gebäude nicht eingezeichnet: Modell nicht georeferenziert",
                transform=ax.transAxes, ha="center", va="bottom", fontsize=8, color="#7a1f1f")
    fig.legend(handles=legende, loc="lower center", ncol=3, frameon=False, fontsize=8,
               bbox_to_anchor=(0.5, 0.0), columnspacing=1.4, handlelength=2.2)
    fig.text(0.03, 0.995, "Lageplan (Ausschnitt)", fontsize=9, fontweight="bold", va="top")
    fig.text(0.97, 0.995, "Koordinatenbezugssystem: " + (daten.plan.crs or "unbekannt"),
             fontsize=7, va="top", ha="right", color="#333333")
    return fig


def svg(daten, *, ausschnitt=None, breite_cm=17.0, hoehe_cm=14.0) -> str:
    fig = zeichne(daten, ausschnitt=ausschnitt, breite_cm=breite_cm, hoehe_cm=hoehe_cm)
    buf = io.BytesIO()
    with rc_context({"svg.fonttype": "path"}):
        fig.savefig(buf, format="svg", bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)
    text = buf.getvalue().decode("utf-8")
    text = text[text.index("<svg"):]
    return text


def png(daten, *, ausschnitt=None, breite_cm=17.0, hoehe_cm=14.0, dpi=200) -> bytes:
    fig = zeichne(daten, ausschnitt=ausschnitt, breite_cm=breite_cm, hoehe_cm=hoehe_cm)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight", pad_inches=0.08, facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def ausschnitt_um(geometrie, rand=8.0):
    """Quadratischer Ausschnitt um eine Geometrie (für den BCF-Schnappschuss)."""
    x0, y0, x1, y1 = geometrie.buffer(rand).bounds
    kante = max(x1 - x0, y1 - y0, MIN_KANTE)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return box(cx - kante / 2, cy - kante / 2, cx + kante / 2, cy + kante / 2)
