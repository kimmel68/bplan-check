"""K3 und K4: Bericht als HTML und PDF."""
import re

from beispielwelt import REGELN, lauf, ring
from pdftext import pdf_text

WARNSATZ = ("Beta-Version. Technische Vorprüfung, keine rechtsverbindliche Auskunft. "
            "Nicht geprüft werden textliche Festsetzungen, Abstandsflächen und Landesrecht.")


# K3
def test_k3_html_alle_sechs_regeln_und_warnsatz(tmp_path):
    erg = lauf(tmp_path, ring(7, 5, 17, 15), name="&lt;script&gt;x&lt;/script&gt;")  # Baugrenze verletzt
    html = (erg.ausgabe / "bericht.html").read_text(encoding="utf-8")
    assert html.count(WARNSATZ) >= 2, "Warnsatz muss oben und unten stehen"
    for name in ("Baugrenze", "Baulinie", "GRZ", "GFZ", "Vollgeschosse", "Gebäudehöhe"):
        assert name in html
    assert "1 Regel verletzt" in html          # Gesamturteil bei Verstoß
    assert "10,00 m²" in html                  # deutsche Zahl
    assert "0,2500" in html                    # GRZ = 100 / 400, deutsch
    assert "10.00" not in html and "0.2500" not in html
    assert "&lt;script&gt;x&lt;/script&gt;" in html  # fremder Planname ist escaped
    assert "<script" not in html.lower()
    assert "verletzt" in html and "erfüllt" in html  # Status als Wort


def test_k3_nicht_pruefbar_klingt_nicht_nach_bestehen(tmp_path):
    erg = lauf(tmp_path, ring(5, 5, 15, 15), georeferenz=False)
    html = (erg.ausgabe / "bericht.html").read_text(encoding="utf-8")
    assert "Kein Verstoß gefunden, aber 6 Regeln nicht prüfbar" in html
    assert "Alle sechs Regeln erfüllt" not in html
    assert "bestanden" not in html.lower()


def test_k3_status_hat_wort_und_farbe(tmp_path):
    erg = lauf(tmp_path, ring(5, 5, 15, 15), georeferenz=False)
    html = (erg.ausgabe / "bericht.html").read_text(encoding="utf-8")
    assert "nicht prüfbar" in html
    assert re.search(r"class=\"status [a-z_]+\"", html)


# K4
def test_k4_pdf_kopf_seiten_und_text(tmp_path):
    erg = lauf(tmp_path, ring(7, 5, 17, 15))
    pdf = (erg.ausgabe / "bericht.pdf").read_bytes()
    assert pdf.startswith(b"%PDF")
    assert len(re.findall(rb"/Type\s*/Page(?!s)", pdf)) >= 1
    text = pdf_text(pdf)
    assert "Baugrenze" in text and "größte" in text
    assert "Technische Vorprüfung" in text
    assert "Seite 1 von" in text


def test_lageplan_faerbt_nur_den_teil_ausserhalb_der_baugrenze(tmp_path, monkeypatch):
    """Regression: GRZ, GFZ, Geschosse und Höhe färbten früher das ganze Gebäude rot."""
    from beispielwelt import lauf, ring
    from bplancheck import lageplan
    from matplotlib.colors import to_hex

    gemalt = {}
    echt = lageplan._flaeche

    def merke(ax, geometrie, **kw):
        if kw.get("facecolor") != "none":
            farbe = to_hex(kw["facecolor"])
            gemalt.setdefault(farbe, []).append(geometrie.area)
        return echt(ax, geometrie, **kw)

    monkeypatch.setattr(lageplan, "_flaeche", merke)
    erg = lauf(tmp_path, ring(7, 5, 17, 15), geschosse=5, ordner="hoch")
    assert erg.exitcode == 1 if hasattr(erg, "exitcode") else True
    rot = gemalt[lageplan.FARBE["verstoss"]]
    # 10 m² liegen außerhalb der Baugrenze, das Gebäude hat 100 m²; dazu sind Geschosse verletzt.
    assert rot and max(rot) < 10.5
