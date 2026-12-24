"""K9: Fenster ohne sichtbare Bedienung durchspielen (Beispielweg, Fehlerwege, Tastatur, ohne PySide6)."""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bplancheck.oberflaeche.gestaltung import richte_ein  # noqa: E402
from bplancheck.oberflaeche.hauptfenster import Hauptfenster  # noqa: E402

SRC = str(Path(__file__).resolve().parents[1] / "src")


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    richte_ein(a, "B-Plan-Check", "bplancheck.test")
    return a


def _warte(app, fenster, sekunden=120):
    """Wartet auf das Ende der Prüfung und liefert die längste Zeit, in der das Fenster nicht reagiert hat."""
    ende, letzte, luecke = time.monotonic() + sekunden, time.monotonic(), 0.0
    while fenster.beschaeftigt and time.monotonic() < ende:
        app.processEvents()
        jetzt = time.monotonic()
        luecke, letzte = max(luecke, jetzt - letzte), jetzt
        time.sleep(0.01)
    app.processEvents()
    assert not fenster.beschaeftigt, "Prüfung läuft nach 120 s noch"
    return luecke


@pytest.fixture()
def fenster(app, tmp_path):
    f = Hauptfenster(ausgabe_basis=tmp_path)
    f.show()
    yield f
    f.close()


def test_k9_beispielweg_erzeugt_bericht(app, fenster):
    fenster.beispiel_starten()
    assert fenster.beschaeftigt and not fenster.eingabe.pruefen_knopf.isEnabled()
    assert fenster.eingabe.lauf.isVisible(), "Laufende Prüfung ist nicht zu sehen"
    _warte(app, fenster)
    ordner = fenster.letzter_ausgabeordner
    assert ordner is not None
    assert (ordner / "bericht.html").is_file()
    assert (ordner / "bericht.pdf").is_file()
    assert fenster.seiten.currentWidget() is fenster.ergebnis
    assert fenster.ergebnis.liste.count() == 6
    assert fenster.ergebnis.urteil.text() == "Alle sechs Regeln erfüllt."


def test_beispiel_mit_verstoessen_regel_anklicken_zeigt_rechenweg_und_stelle(app, fenster):
    fenster.beispiel_starten("falsch")
    _warte(app, fenster)
    seite = fenster.ergebnis
    assert "6 Regeln verletzt" in seite.urteil.text()
    gesehen = set()
    for i in range(6):
        ziel = seite.liste.visualItemRect(seite.liste.item(i)).center()
        QTest.mouseClick(seite.liste.viewport(), Qt.MouseButton.LeftButton, pos=ziel)
        assert seite.liste.currentRow() == i
        ansage = seite.liste.item(i).data(Qt.ItemDataRole.AccessibleTextRole)
        assert "verletzt" in ansage, "Status fehlt für Vorleseprogramme"
        texte = [w.widget().text() for w in map(seite._einzel.itemAt, range(seite._einzel.count())) if w.widget()]
        gesehen.add(texte[1])
        assert seite.plan._regel is not None, "Im Lageplan ist nichts hervorgehoben"
    assert len(gesehen) == 6, "Jede Regel hat ihren eigenen Rechenweg"


def test_lageplan_zoomt_per_tastatur_und_passt_wieder_ein(app, fenster):
    fenster.beispiel_starten()
    _warte(app, fenster)
    plan = fenster.ergebnis.plan
    QTest.keyClick(plan, Qt.Key.Key_Plus)
    assert plan._zoom > 1 and plan.zoom_minus.isEnabled()
    QTest.keyClick(plan, Qt.Key.Key_Right)
    QTest.keyClick(plan, Qt.Key.Key_0)
    assert plan._zoom == 1 and not plan.zoom_minus.isEnabled()


def test_fehlende_dateien_stehen_am_feld(app, fenster):
    QTest.keyClick(fenster.eingabe.pruefen_knopf, Qt.Key.Key_Return)
    assert not fenster.beschaeftigt
    for feld in fenster.eingabe.dateien.values():
        assert feld.meldung.isVisible() and feld.name in feld.meldung.text()


def test_hineingezogene_dateien_landen_im_richtigen_feld(app, fenster, tmp_path):
    pfade = [tmp_path / n for n in ("Größe.geojson", "Haus.ifc", "Plan.gml")]
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in pfade])
    fenster.dropEvent(QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                                 Qt.KeyboardModifier.NoModifier))
    dateien = fenster.eingabe.dateien
    assert [Path(dateien[s].pfad.text()).name for s in ("grundstueck", "ifc", "plan")] == [p.name for p in pfade]


def test_falsche_datei_meldet_klartext_und_fenster_bleibt_bedienbar(app, fenster, tmp_path):
    fenster.beispiel_starten()
    _warte(app, fenster)
    fenster.neue_pruefung()
    kaputt = tmp_path / "kaputt.gml"
    kaputt.write_text("kein XML", encoding="utf-8")
    fenster.eingabe.dateien["plan"].pfad.setText(str(kaputt))
    fenster.pruefen()
    _warte(app, fenster)
    assert fenster.eingabe.fehler.isVisible()
    assert "XPlanGML" in fenster.letzter_fehler and "Error" not in fenster.letzter_fehler
    assert fenster.eingabe.pruefen_knopf.isEnabled()


@pytest.mark.parametrize("feld, eingabe, erwartet", [
    ("f_GRZ", "abc", "GRZ: „abc“ ist keine Zahl"), ("f_Z", "2,5", "Vollgeschosse höchstens: bitte eine ganze Zahl"),
    ("vh", "-1", "Mindesthöhe: bitte eine Zahl von 0 oder mehr"), ("lage_ost", "500000", "alle vier"),
    ("vollgeschosse", "zwei", "Zahl der Vollgeschosse: „zwei“ ist keine Zahl"),
])
def test_falsche_angabe_wird_erklaert_und_nicht_geprueft(app, fenster, feld, eingabe, erwartet):
    fenster.beispiel_starten()
    _warte(app, fenster)
    fenster.neue_pruefung()
    fenster.eingabe.felder[feld].setText(eingabe)
    fenster.pruefen()
    assert not fenster.beschaeftigt
    assert erwartet in fenster.eingabe._fehlertext.text()
    assert fenster.eingabe.mehr.isVisible(), "Das fehlerhafte Feld ist zugeklappt"
    if feld != "lage_ost":  # dort fehlt der nächste Wert
        assert fenster.eingabe.felder[feld].property("fehler") == "ja"
        assert fenster.focusWidget() is fenster.eingabe.felder[feld], "Der Fokus springt nicht zum Feld"


def test_weitere_angaben_kommen_in_der_pruefung_an(app, fenster):
    fenster.beispiel_starten()
    _warte(app, fenster)
    felder = fenster.eingabe.felder
    for schl, wert in (("f_GRZ", "0,4"), ("f_Z", "2"), ("f_hoehe", "110,5"), ("gelaende", "-1,5"),
                       ("bezug", "1,8"),
                       ("vollgeschosse", "3"), ("lage_ost", "500000"), ("lage_nord", "5900000,5"),
                       ("lage_drehung", "-12"), ("lage_hoehe", "0")):
        felder[schl].setText(wert)
    werte = fenster.eingabe.werte()
    assert werte["festsetzungen"] == {"grundstueck": {"GRZ": 0.4, "Z": 2, "hoehe": {"h": 110.5, "hoehenbezug": "1000", "bezugspunkt": "3000"}}}
    assert werte["versatz"] == (500000.0, 5900000.5, -12.0, 0.0)
    assert werte["gelaendehoehe"] == -1.5 and werte["vollgeschosse"] == 3 and werte["bezugshoehe"] == 1.8
    assert werte["vollgeschoss_hoehe"] == 2.3 and werte["vollgeschoss_anteil"] == 0.6667


def _plan_ohne(tmp_path, muster):
    from bplancheck.beispiel import PAKET_PLAN
    text = Path(PAKET_PLAN).read_text(encoding="utf-8")
    neu = re.sub(muster, "", text, flags=re.S)
    assert neu != text
    ziel = tmp_path / "ohne.gml"
    ziel.write_text(neu, encoding="utf-8")
    return ziel


def test_nicht_pruefbar_sieht_nicht_wie_in_ordnung_aus(app, fenster, tmp_path):
    fenster.beispiel_starten()
    _warte(app, fenster)
    fenster.eingabe.dateien["plan"].pfad.setText(str(_plan_ohne(tmp_path, r"<x:GRZ>.*?</x:GRZ>")))
    fenster.pruefen()
    _warte(app, fenster)
    seite = fenster.ergebnis
    assert seite.urteil.text() == "Kein Verstoß gefunden, aber 1 Regel nicht prüfbar."
    assert seite.urteil_zeichen._status == "offen"
    assert "nicht prüfbar" in seite.liste.currentItem().data(Qt.ItemDataRole.AccessibleTextRole)


def test_hoehe_von_hand_wird_wirklich_geprueft(app, fenster, tmp_path):
    fenster.beispiel_starten()
    _warte(app, fenster)
    ohne = _plan_ohne(tmp_path, r"<x:hoehenangabe>.*?</x:hoehenangabe>")
    for wert, status in (("110", "erfuellt"), ("105,9", "verletzt")):
        fenster.eingabe.dateien["plan"].pfad.setText(str(ohne))
        fenster.eingabe.felder["f_hoehe"].setText(wert)
        fenster.pruefen()
        _warte(app, fenster)
        ergebnis = {e.regel: e for e in fenster.ergebnis._auswertung.ergebnisse}["gebaeudehoehe"]
        assert ergebnis.status == status, ergebnis.rechenweg


def test_fenster_friert_waehrend_der_pruefung_nicht_ein(app, fenster):
    fenster.beispiel_starten("falsch")
    _warte(app, fenster)  # die erste Prüfung lädt die Bibliotheken, dabei stockt das Fenster einmal kurz
    fenster.beispiel_starten("falsch")
    assert _warte(app, fenster) < 1.0


def test_ohne_pyside6_laeuft_der_rest_und_das_fenster_sagt_was_fehlt(tmp_path):
    skript = """
import sys
class Sperre:
    def find_spec(self, name, pfad=None, ziel=None):
        if name.partition(".")[0] == "PySide6":
            raise ModuleNotFoundError("gesperrt", name="PySide6")
sys.meta_path.insert(0, Sperre())
from bplancheck.cli import main
assert main(["beispiel", sys.argv[1]]) == 0
sys.exit(main(["fenster"]))
"""
    lauf = subprocess.run([sys.executable, "-c", skript, str(tmp_path / "b")], capture_output=True, text=True,
                          encoding="utf-8", env=dict(os.environ, PYTHONPATH=SRC, PYTHONIOENCODING="utf-8"))
    assert lauf.returncode == 2
    assert "PySide6-Essentials" in lauf.stderr and "Traceback" not in lauf.stderr


def test_bezugshoehe_macht_die_hoehe_ueber_der_strasse_pruefbar(app, fenster, tmp_path):
    """Höhe über dem Gehweg (Code 3500): ohne Bezugshöhe offen, mit ihr geprüft."""
    from beispielwelt import grundstueck_geojson, hoehe_xml, ifc_quader, ring, schreibe_plan
    plan = schreibe_plan(tmp_path / "plan.gml", hoehe=hoehe_xml(10, bezug="3500"))
    ifc = ifc_quader(tmp_path / "haus.ifc", ring(7, 5, 15, 15), nhn=2.0)
    grund = grundstueck_geojson(tmp_path / "g.geojson", ring(0, 0, 20, 20))
    status = []
    for wert in ("", "2"):
        fenster.neue_pruefung()
        for schl, pfad in (("plan", plan), ("ifc", ifc), ("grundstueck", grund)):
            fenster.eingabe.dateien[schl].pfad.setText(str(pfad))
        fenster.eingabe.felder["bezug"].setText(wert)
        fenster.pruefen()
        _warte(app, fenster)
        assert fenster.ergebnis.liste.count() == 6, fenster.eingabe._fehlertext.text()
        status.append(fenster.ergebnis.liste.item(5).data(Qt.ItemDataRole.AccessibleTextRole))
    assert "nicht prüfbar" in status[0] and "erfüllt" in status[1]


def test_nicht_mitgerechnete_bauteile_stehen_gestrichelt_im_plan_und_in_der_legende(tmp_path):
    from beispielwelt import grundstueck_geojson, haus, ring, schreibe_plan
    from bplancheck import lageplan
    from bplancheck.cli import fuehre_aus
    wand = ("IfcWall", (7, 5, 15, 15), 0, 3)
    dach = ("Satteldach", (6.4, 4.4, 15.6, 15.6), 3, 2.5)
    legenden, striche = [], []
    for name, teile in (("ohne", [wand]), ("mit", [wand, dach])):
        lauf = fuehre_aus(schreibe_plan(tmp_path / "plan.gml"), haus(tmp_path / f"{name}.ifc", [("EG", 0, teile)]),
                          grundstueck_geojson(tmp_path / "g.geojson", ring(0, 0, 20, 20)), tmp_path / name)
        fig = lageplan.zeichne(lauf.auswertung)
        legenden.append([x.get_text() for x in fig.legends[0].get_texts()])
        striche.append({x.get_linestyle() for x in fig.axes[0].lines if x.get_color() == lageplan.FARBE["uebergangen"]})
        lageplan.plt.close(fig)
    wort = "Ragt über, nicht mitgerechnet"
    assert wort not in legenden[0] and wort in legenden[1]
    assert "--" not in striche[0] and "--" in striche[1]
