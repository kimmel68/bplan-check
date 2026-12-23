"""Prüfbericht als eigenständiges HTML und als PDF (A4), aus derselben Auswertung."""
from __future__ import annotations

import html as _html
import io
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

import matplotlib

from . import lageplan
from .auswertung import STATUS_WORT, deutsch, nachkommastellen, regel_name, zahl
from .regeln import ERFUELLT, OFFEN, REGELN, TEXTHINWEIS, VERLETZT

WARNSATZ = ("Beta-Version. Technische Vorprüfung, keine rechtsverbindliche Auskunft. "
            "Nicht geprüft werden textliche Festsetzungen, Abstandsflächen und Landesrecht.")
FARBE = {ERFUELLT: "#1b5e20", VERLETZT: "#b71c1c", OFFEN: "#8a5a00"}
SCHRIFT = Path(matplotlib.get_data_path()) / "fonts" / "ttf"


def _datum(d):
    return f"{d:%d.%m.%Y}"


def _fassung(plan):
    if plan.baunvo_datum is None:
        return "unbekannt (Annahme nicht möglich)"
    text = f"Fassung vom {_datum(plan.baunvo_datum)}"
    if plan.baunvo_ist_annahme:
        text += " (Annahme: im Plan nicht angegeben)"
    return text


def _wert(e):
    """Ist- und Sollwert deutsch formatiert."""
    n = nachkommastellen(e.einheit)
    ist = zahl(e.ist, n) if e.ist is not None else "–"
    soll = zahl(e.soll, n) if e.soll is not None else "–"
    return ist, soll


def _einheit(e):
    return e.einheit if e.einheit else "–"


def _hinweise(e):
    """Hinweise ohne Duplikate, Rechenweg und Standardtext zuletzt."""
    aus = []
    for h in e.hinweise:
        h = deutsch(h)
        if h and h != deutsch(e.rechenweg) and h not in aus and h != TEXTHINWEIS:
            aus.append(h)
    return aus


def _von_hand(daten):
    return "; ".join(t for ts in daten.handeingaben.values() for t in ts)


def _zusammenfassung_zeilen(daten):
    return [("verletzt", daten.verletzt, VERLETZT), ("nicht prüfbar", daten.nicht_pruefbar, OFFEN),
            ("erfüllt", daten.erfuellt, ERFUELLT)]


# ---------------------------------------------------------------- HTML

_CSS = """
:root{color-scheme:light dark;--grund:#f3f4f6;--flaeche:#fff;--text:#1a1e24;--leise:#555d68;--linie:#d9dde2;
--gut:#17643a;--gut-hof:#e5f2ea;--offen:#754700;--offen-hof:#fcefd2;--fehler:#a11b1b;--fehler-hof:#fbe8e7}
@media screen and (prefers-color-scheme:dark){:root{--grund:#15181c;--flaeche:#1e2227;--text:#eceef1;
--leise:#a9b1bc;--linie:#363c44;--gut:#84d6a2;--gut-hof:#183122;--offen:#f0c06a;--offen-hof:#35290f;
--fehler:#ffa39c;--fehler-hof:#3c1d1c}}
*{box-sizing:border-box}
body{font:14px/20px "Segoe UI",system-ui,sans-serif;color:var(--text);background:var(--grund);margin:0 auto;
max-width:1008px;padding:32px 24px}
h1{font-size:14px;line-height:20px;font-weight:600;color:var(--leise);margin:0 0 8px}
h2{font-size:20px;line-height:28px;font-weight:600;margin:40px 0 12px}
h3{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;font-size:16px;line-height:24px;font-weight:600;margin:0 0 8px}
p{margin:0 0 8px}
.zeichen{width:20px;height:20px;flex:none;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;
stroke-linejoin:round}
.gesamturteil{display:flex;gap:12px;align-items:center;font-size:28px;line-height:36px;font-weight:600;margin:0 0 8px}
.gesamturteil span{display:flex}.gesamturteil .zeichen{width:36px;height:36px}
.farbe-verletzt{color:var(--fehler)}.farbe-nicht_pruefbar{color:var(--offen)}.farbe-erfuellt{color:var(--gut)}
.warnsatz{border-left:4px solid var(--offen);background:var(--offen-hof);padding:12px 16px;margin:16px 0}
.status{display:inline-flex;gap:6px;align-items:center;padding:4px 8px;border-radius:6px;font-size:14px;
line-height:20px;font-weight:600;white-space:nowrap}
.status.verletzt{color:var(--fehler);background:var(--fehler-hof)}
.status.erfuellt{color:var(--gut);background:var(--gut-hof)}
.status.nicht_pruefbar{color:var(--offen);background:var(--offen-hof)}
.keine{padding:4px 8px;color:var(--leise)}
table{border-collapse:collapse;width:100%;background:var(--flaeche);border:1px solid var(--linie)}
th,td{border-bottom:1px solid var(--linie);padding:8px 12px;text-align:left;vertical-align:top}
th{font-weight:600}
.uebersicht thead th{color:var(--leise);font-weight:400;font-size:12px;line-height:16px}
.uebersicht td.zahl,.uebersicht th.zahl{text-align:right;font-variant-numeric:tabular-nums}
.uebersicht td,.uebersicht tbody th{vertical-align:middle}
.angaben th{width:30%}
.lageplan{background:#fff;border:1px solid var(--linie);border-radius:8px;padding:16px}
.lageplan svg{display:block;width:100%;height:auto;max-height:720px}
.regel{border-top:1px solid var(--linie);padding:16px 0}
.regel dl{display:flex;flex-wrap:wrap;gap:8px 32px;margin:0 0 8px}
.regel dt{color:var(--leise);font-size:12px;line-height:16px}
.regel dd{margin:0;font-size:16px;line-height:24px;font-weight:600;font-variant-numeric:tabular-nums}
.rechenweg{max-width:75ch}
.hinweise{margin:0;padding-left:20px;color:var(--leise);max-width:75ch}
.hinweise li{margin:4px 0}
.klein{font-size:12px;line-height:16px;color:var(--leise)}
footer{margin-top:40px;border-top:1px solid var(--linie);padding-top:16px}
a{color:inherit}
a:focus-visible{outline:2px solid var(--text);outline-offset:2px}
@media print{:root{--grund:#fff}body{max-width:none;padding:0}.regel,.lageplan,tr{break-inside:avoid}}
"""

# Zeichen je Status, dieselben wie im Fenster. Status steht immer als Zeichen und Wort da.
_ZEICHEN = {
    ERFUELLT: '<circle cx="12" cy="12" r="9"/><path d="M8 12.4l2.8 2.8L16.2 9.6"/>',
    VERLETZT: '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
    OFFEN: '<circle cx="12" cy="12" r="9" stroke-dasharray="3.2 2.45"/>'
           '<path d="M9.6 9.8a2.5 2.5 0 1 1 3.7 2.2c-.9.5-1.3 1-1.3 1.8M12 16.7v.1"/>',
}


def _zeichen(status):
    return f'<svg class="zeichen" viewBox="0 0 24 24" aria-hidden="true">{_ZEICHEN[status]}</svg>'


def _status_html(status, text=None):
    return f'<span class="status {status}">{_zeichen(status)}{text or STATUS_WORT[status]}</span>'


def html_text(daten) -> str:
    e = _html.escape
    kopf = [
        ("Plan", daten.plan.name or "(ohne Namen)"),
        ("Modell (IFC)", daten.modell_datei),
        ("Grundstück", daten.grundstueck_datei),
        ("Koordinatenbezugssystem", daten.plan.crs or "unbekannt"),
        ("Modell georeferenziert", "ja" if daten.modell.georeferenziert else "nein"),
        ("Datum", _datum(daten.datum)),
        ("Programmversion", daten.version),
        ("BauNVO-Fassung", _fassung(daten.plan)),
    ]
    if daten.handeingaben:
        kopf.append(("Festsetzungen", _von_hand(daten) + ": Wert von Hand eingegeben, nicht aus dem Plan"))
    kopf_zeilen = "".join(f"<tr><th scope=\"row\">{e(a)}</th><td>{e(b)}</td></tr>" for a, b in kopf)
    zusammen = " ".join(_status_html(schl, f"{n} {e(name)}") if n else f'<span class="keine">0 {e(name)}</span>'
                        for name, n, schl in _zusammenfassung_zeilen(daten))
    uebersicht, regeln = [], []
    for nr, regel in enumerate(REGELN, start=1):
        ergebnis = next(x for x in daten.ergebnisse if x.regel == regel)
        ist, soll = _wert(ergebnis)
        if ergebnis.einheit in ("m", "m²"):
            ist, soll = (f"{w} {ergebnis.einheit}" if w != "–" else w for w in (ist, soll))
        name = e(regel_name(regel))
        uebersicht.append(f"""<tr><th scope="row"><a href="#regel-{nr}">{name}</a></th>
<td>{_status_html(ergebnis.status)}</td><td class="zahl">{e(ist)}</td><td class="zahl">{e(soll)}</td></tr>""")
        hinweise = "".join(f"<li>{e(h)}</li>" for h in _hinweise(ergebnis))
        regeln.append(f"""<section class="regel" id="regel-{nr}"><h3>{nr}. {name} {_status_html(ergebnis.status)}</h3>
<dl><div><dt>Ist</dt><dd>{e(ist)}</dd></div><div><dt>Soll</dt><dd>{e(soll)}</dd></div></dl>
<p class="rechenweg"><b>Rechenweg:</b> {e(deutsch(ergebnis.rechenweg)).replace('-&gt;', '→')}</p>
{f'<ul class="hinweise">{hinweise}</ul>' if hinweise else ''}</section>""")
    eingabe = "".join(f"<li>{e(deutsch(w))}</li>" for w in daten.warnungen) or "<li>keine</li>"
    urteil = VERLETZT if daten.verletzt else OFFEN if daten.nicht_pruefbar else ERFUELLT
    return f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Prüfbericht B-Plan-Check: {e(daten.plan.name or 'ohne Namen')}</title>
<style>{_CSS}</style></head>
<body>
<h1>Prüfbericht B-Plan-Check</h1>
<p class="gesamturteil"><span class="farbe-{urteil}">{_zeichen(urteil)}</span>{e(daten.gesamturteil)}</p>
<p>{zusammen}</p>
<p class="warnsatz">{e(WARNSATZ)}</p>
<h2>Lageplan</h2>
<div class="lageplan">{lageplan.svg(daten)}</div>
<h2>Übersicht</h2>
<table class="uebersicht"><thead><tr><th scope="col">Regel</th><th scope="col">Status</th>
<th scope="col" class="zahl">Ist</th><th scope="col" class="zahl">Soll</th></tr></thead>
<tbody>{''.join(uebersicht)}</tbody></table>
<h2>Ergebnisse je Regel</h2>
{''.join(regeln)}
<h2>Eingaben</h2>
<table class="angaben">{kopf_zeilen}</table>
<h2>Hinweise zur Eingabe</h2>
<ul class="hinweise">{eingabe}</ul>
<footer><p class="warnsatz">{e(WARNSATZ)}</p>
<p class="klein">B-Plan-Check {e(daten.version)}, Stand {_datum(daten.datum)}. Mit KI-Unterstützung geschrieben; fachliche
Gegenprüfung durch Bauaufsicht oder Stadtplanung steht aus.</p></footer>
</body></html>
"""


def schreibe_html(pfad, daten) -> Path:
    pfad = Path(pfad)
    pfad.write_text(html_text(daten), encoding="utf-8")
    return pfad


# ---------------------------------------------------------------- PDF

_SCHRIFT_REGULAER = "BPlanSans"
_SCHRIFT_FETT = "BPlanSans-Fett"
_REGISTRIERT = False


def _schriften():
    global _REGISTRIERT
    if not _REGISTRIERT:
        pdfmetrics.registerFont(TTFont(_SCHRIFT_REGULAER, str(SCHRIFT / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont(_SCHRIFT_FETT, str(SCHRIFT / "DejaVuSans-Bold.ttf")))
        from reportlab.pdfbase.pdfmetrics import registerFontFamily
        registerFontFamily(_SCHRIFT_REGULAER, normal=_SCHRIFT_REGULAER, bold=_SCHRIFT_FETT,
                           italic=_SCHRIFT_REGULAER, boldItalic=_SCHRIFT_FETT)
        _REGISTRIERT = True


def _stile():
    s = {
        "titel": ParagraphStyle("titel", fontName=_SCHRIFT_FETT, fontSize=17, leading=21, spaceAfter=6),
        "h2": ParagraphStyle("h2", fontName=_SCHRIFT_FETT, fontSize=12.5, leading=16, spaceBefore=10,
                             spaceAfter=4, textColor=colors.HexColor("#222222")),
        "h3": ParagraphStyle("h3", fontName=_SCHRIFT_FETT, fontSize=10.5, leading=14, spaceBefore=8,
                             spaceAfter=3),
        "text": ParagraphStyle("text", fontName=_SCHRIFT_REGULAER, fontSize=9, leading=12, alignment=TA_LEFT),
        "zelle": ParagraphStyle("zelle", fontName=_SCHRIFT_REGULAER, fontSize=8.8, leading=11.5),
        "zelle_fett": ParagraphStyle("zelle_fett", fontName=_SCHRIFT_FETT, fontSize=8.8, leading=11.5),
        "klein": ParagraphStyle("klein", fontName=_SCHRIFT_REGULAER, fontSize=7.5, leading=9.5,
                                textColor=colors.HexColor("#444444")),
        "gesamt": ParagraphStyle("gesamt", fontName=_SCHRIFT_FETT, fontSize=11, leading=14),
    }
    return s


def _kanvas_mit_seiten(fuss_links):
    class _Kanvas(rl_canvas.Canvas):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self._gespeichert = []

        def showPage(self):
            self._gespeichert.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            gesamt = len(self._gespeichert)
            for zustand in self._gespeichert:
                self.__dict__.update(zustand)
                self.setFont(_SCHRIFT_REGULAER, 7.5)
                self.setFillColor(colors.HexColor("#444444"))
                self.drawString(18 * mm, 10 * mm, fuss_links)
                self.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Seite {self._pageNumber} von {gesamt}")
                super().showPage()
            super().save()
    return _Kanvas


def pdf_bytes(daten) -> bytes:
    _schriften()
    s = _stile()
    puffer = io.BytesIO()
    breite = A4[0] - 36 * mm
    fuss = "Beta-Version. Technische Vorprüfung, keine rechtsverbindliche Auskunft. B-Plan-Check " + daten.version

    def e(text):
        return escape(str(text))

    def warnbox(text):
        tabelle = Table([[Paragraph(e(text), s["zelle_fett"])]], colWidths=[breite])
        tabelle.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 1.2, colors.HexColor("#8a5a00")),
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fdf1d6")),
            ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        return tabelle

    def tabelle(zeilen, spalten):
        t = Table(zeilen, colWidths=spalten)
        t.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b5b5b5")),
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f2f2f2")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ]))
        return t

    geschichte = [Paragraph("Prüfbericht B-Plan-Check", s["titel"]), warnbox(WARNSATZ), Spacer(1, 6)]
    kopf = [
        ("Plan", daten.plan.name or "(ohne Namen)"),
        ("Modell (IFC)", daten.modell_datei),
        ("Grundstück", daten.grundstueck_datei),
        ("Koordinatenbezugssystem", daten.plan.crs or "unbekannt"),
        ("Datum", _datum(daten.datum)),
        ("Programmversion", daten.version),
        ("BauNVO-Fassung", _fassung(daten.plan)),
    ]
    if daten.handeingaben:
        kopf.append(("Festsetzungen", _von_hand(daten) + ": Wert von Hand eingegeben, nicht aus dem Plan"))
    geschichte.append(tabelle([[Paragraph(e(a), s["zelle_fett"]), Paragraph(e(b), s["zelle"])]
                               for a, b in kopf], [54 * mm, breite - 54 * mm]))
    geschichte.append(Paragraph("Zusammenfassung", s["h2"]))
    geschichte.append(Paragraph(e(daten.gesamturteil), s["gesamt"]))
    geschichte.append(Spacer(1, 4))
    zeilen = [[Paragraph(e(name), s["zelle_fett"]),
               Paragraph(f'<font color="{FARBE[schl]}"><b>{n}</b></font>', s["zelle"])]
              for name, n, schl in _zusammenfassung_zeilen(daten)]
    geschichte.append(tabelle(zeilen, [54 * mm, breite - 54 * mm]))

    bild = io.BytesIO(lageplan.png(daten, breite_cm=17.0, hoehe_cm=14.0, dpi=200))
    from reportlab.lib.utils import ImageReader
    lesen = ImageReader(bild)
    bw, bh = lesen.getSize()
    breite_bild = min(breite, 174 * mm, 128 * mm * bw / bh)  # passt so noch auf Seite 1
    geschichte.append(KeepTogether([Paragraph("Lageplan", s["h2"]),
                                    Image(bild, width=breite_bild, height=breite_bild * bh / bw)]))

    geschichte.append(PageBreak())
    geschichte.append(Paragraph("Ergebnisse je Regel", s["h2"]))
    for nr, regel in enumerate(REGELN, start=1):
        erg = next(x for x in daten.ergebnisse if x.regel == regel)
        ist, soll = _wert(erg)
        farbe = FARBE[erg.status]
        kopfzeile = Paragraph(f'{nr}. {e(regel_name(regel))} &nbsp; <font color="{farbe}"><b>'
                              f'{e(STATUS_WORT[erg.status])}</b></font>', s["h3"])
        block = [kopfzeile,
                 tabelle([[Paragraph("Ist", s["zelle_fett"]), Paragraph(e(ist), s["zelle"])],
                          [Paragraph("Soll", s["zelle_fett"]), Paragraph(e(soll), s["zelle"])],
                          [Paragraph("Einheit", s["zelle_fett"]), Paragraph(e(_einheit(erg)), s["zelle"])]],
                         [54 * mm, breite - 54 * mm]),
                 Spacer(1, 3),
                 Paragraph(f"<b>Rechenweg:</b> {e(deutsch(erg.rechenweg))}", s["text"])]
        for h in _hinweise(erg):
            block.append(Paragraph("• " + e(h), s["text"]))
        geschichte.append(KeepTogether(block))
        geschichte.append(Spacer(1, 2))
    geschichte.append(Paragraph("Hinweise zur Eingabe", s["h2"]))
    for w in daten.warnungen or ["keine"]:
        geschichte.append(Paragraph("• " + e(deutsch(w)), s["text"]))
    geschichte.append(Spacer(1, 8))
    geschichte.append(warnbox(WARNSATZ))
    geschichte.append(Spacer(1, 4))
    geschichte.append(Paragraph(e(
        "Mit KI-Unterstützung geschrieben; fachliche Gegenprüfung durch Bauaufsicht oder Stadtplanung steht aus."),
        s["klein"]))

    dok = SimpleDocTemplate(puffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=20 * mm,
                            title="Prüfbericht B-Plan-Check", author="B-Plan-Check",
                            subject=daten.plan.name or "")
    dok.build(geschichte, canvasmaker=_kanvas_mit_seiten(fuss))
    return puffer.getvalue()


def schreibe_pdf(pfad, daten) -> Path:
    pfad = Path(pfad)
    pfad.write_bytes(pdf_bytes(daten))
    return pfad
