"""Erzeugt das ZIP für „Aus ZIP installieren“ in QGIS: Ordner bplancheck_qgis/ mit LICENSE, ohne __pycache__.

Aufruf: python packen.py [ziel.zip]   (Standard: qgis_plugin/dist/bplancheck_qgis.zip)
"""
import sys
import zipfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
PLUGIN = HIER / "bplancheck_qgis"


def packen(ziel=None) -> Path:
    ziel = Path(ziel) if ziel else HIER / "dist" / "bplancheck_qgis.zip"
    ziel.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as z:
        for datei in sorted(PLUGIN.rglob("*")):
            if not datei.is_file() or "__pycache__" in datei.parts or datei.suffix == ".pyc":
                continue
            z.write(datei, f"bplancheck_qgis/{datei.relative_to(PLUGIN).as_posix()}")
        z.write(HIER.parent / "LICENSE", "bplancheck_qgis/LICENSE")
    return ziel


if __name__ == "__main__":
    print(packen(sys.argv[1] if len(sys.argv) > 1 else None))
