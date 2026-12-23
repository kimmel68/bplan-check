"""K9: Fenster ohne sichtbare Bedienung durchspielen (Beispielweg)."""
import time

import pytest

tk = pytest.importorskip("tkinter")


def test_k9_beispielweg_erzeugt_bericht(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("kein Anzeigesystem verfügbar")
    try:
        from bplancheck import fenster
        app = fenster.Fenster(root, ausgabe_basis=tmp_path)
        app.beispiel_starten()
        ende = time.time() + 120
        while app.beschaeftigt and time.time() < ende:
            root.update()
            time.sleep(0.02)
        root.update()
        assert not app.beschaeftigt, "Prüfung läuft nach 120 s noch"
        ordner = app.letzter_ausgabeordner
        assert ordner is not None
        assert (ordner / "bericht.html").is_file()
        assert (ordner / "bericht.pdf").is_file()
        zeilen = app.ergebnistabelle.get_children()
        assert len(zeilen) == 6
        assert app.statuszeile.cget("text")
    finally:
        root.destroy()
