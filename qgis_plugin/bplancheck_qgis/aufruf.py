"""Argumentliste für den Aufruf der Prüfung aus QGIS.

Ohne QGIS-Importe, damit die Logik ohne QGIS prüfbar ist. Die Liste geht an QProcess.start(programm,
argumente); es entsteht nie eine Shell-Zeile, deshalb bleiben Leerzeichen, Umlaute und & in Pfaden
je ein Argument.
"""
from __future__ import annotations

MODUL = "bplancheck.cli"
EXITCODES = {
    0: "Kein Verstoß gefunden. Der Bericht und die Ebenen liegen im Ausgabeordner.",
    1: "Verstöße gefunden. Der Bericht und die Ebenen liegen im Ausgabeordner.",
    2: "Fehler: Die Eingaben konnten nicht verarbeitet werden. Die Meldung steht im Protokoll.",
}


def _text(wert) -> str:
    if isinstance(wert, (list, tuple)):
        return ",".join(str(v) for v in wert)
    return str(wert)


def baue_argumente(*, python, plan, ifc, grundstueck, ausgabe, versatz=None, gelaendehoehe=None,
                   vollgeschosse=None, nur_json=False, festsetzungen=None) -> list:
    """Argumentliste mit dem Python aus den Einstellungen: [python, -m, bplancheck.cli, pruefe, ...]."""
    args = [_text(python), "-m", MODUL, "pruefe",
            "--plan", _text(plan), "--ifc", _text(ifc), "--grundstueck", _text(grundstueck),
            "--ausgabe", _text(ausgabe)]
    if versatz not in (None, ""):
        args += ["--versatz", _text(versatz)]
    if gelaendehoehe not in (None, ""):
        args += ["--gelaendehoehe", _text(gelaendehoehe)]
    if vollgeschosse not in (None, ""):
        args += ["--vollgeschosse", _text(vollgeschosse)]
    if festsetzungen not in (None, ""):
        args += ["--festsetzungen", _text(festsetzungen)]
    if nur_json:
        args.append("--nur-json")
    return args


def deute_exitcode(code: int) -> str:
    """Klartext zum Exitcode von bplancheck (0 kein Verstoß, 1 Verstoß, 2 Fehler)."""
    return EXITCODES.get(code, f"Unerwarteter Exitcode {code}. Das Protokoll enthält die Ausgabe.")
