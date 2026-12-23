"""Textauszug aus den PDF-Dateien des Berichts, ohne pypdf.

Liest Seiten-Inhalte (ASCII85/Flate), die Schriftzuordnung der Seitenressourcen und die ToUnicode-
Tabellen der eingebetteten Teilschriften. Reicht für die Prüfung, ob Wörter im Bericht stehen.
"""
import base64
import re
import zlib

_OBJ = re.compile(rb"(\d+) 0 obj\s*(.*?)\s*endobj", re.S)
_STREAM = re.compile(rb"stream\r?\n(.*?)endstream", re.S)


def _objekte(pdf: bytes) -> dict:
    return {int(m.group(1)): m.group(2) for m in _OBJ.finditer(pdf)}


def _daten(obj: bytes) -> bytes:
    m = _STREAM.search(obj)
    if not m:
        return b""
    roh = m.group(1)
    kopf = obj[:m.start()]
    if b"ASCII85Decode" in kopf:
        roh = roh.strip()
        if roh.endswith(b"~>"):
            roh = roh[:-2]
        roh = base64.a85decode(roh.strip(), adobe=False)
    if b"FlateDecode" in kopf:
        roh = zlib.decompressobj().decompress(roh)
    return roh


def _ref(text: bytes, name: bytes):
    m = re.search(rb"/" + re.escape(name) + rb"\s+(\d+) 0 R", text)
    return int(m.group(1)) if m else None


_HEX_BLOCK = re.compile(rb"beginbfchar(.*?)endbfchar", re.S)
_RANGE_BLOCK = re.compile(rb"beginbfrange(.*?)endbfrange", re.S)


def _tounicode(daten: bytes) -> dict:
    karte = {}
    for block in _HEX_BLOCK.findall(daten):
        for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            karte[int(src, 16)] = bytes.fromhex(dst.decode()).decode("utf-16-be", "replace")
    for block in _RANGE_BLOCK.findall(daten):
        for lo, hi, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            basis = int(dst, 16)
            for c in range(int(lo, 16), int(hi, 16) + 1):
                karte[c] = chr(basis + c - int(lo, 16))
    return karte


def _literal(text: bytes) -> bytes:
    out, i = bytearray(), 0
    while i < len(text):
        c = text[i]
        if c == 0x5C and i + 1 < len(text):  # Backslash
            n = text[i + 1]
            if 0x30 <= n <= 0x37:
                oktal = re.match(rb"[0-7]{1,3}", text[i + 1:]).group(0)
                out.append(int(oktal, 8) & 0xFF)
                i += 1 + len(oktal)
                continue
            out.append({ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}.get(n, n))
            i += 2
            continue
        out.append(c)
        i += 1
    return bytes(out)


def _zeichen(font_karte: dict, roh: bytes) -> str:
    return "".join(font_karte.get(b, "?") for b in roh)


def _seite_texte(inhalt: bytes, schriften: dict) -> str:
    teile = []
    aktuell = None
    for m in re.finditer(rb"/([^\s/\[\]()<>]+)\s+[-\d.]+\s+Tf|<([0-9A-Fa-f\s]*)>\s*Tj|\(((?:\\.|[^\\()])*)\)\s*Tj"
                         rb"|\[((?:\\.|[^\]\\])*)\]\s*TJ|\bT\*|\bET\b", inhalt):
        if m.group(1) is not None:
            aktuell = schriften.get(m.group(1), {})
        elif m.group(2) is not None:
            hexteil = re.sub(rb"\s", b"", m.group(2))
            teile.append(_zeichen(aktuell or {}, bytes.fromhex(hexteil.decode())))
        elif m.group(3) is not None:
            teile.append(_zeichen(aktuell or {}, _literal(m.group(3))))
        elif m.group(4) is not None:
            for s in re.finditer(rb"<([0-9A-Fa-f\s]*)>|\(((?:\\.|[^\\()])*)\)", m.group(4)):
                if s.group(1) is not None:
                    teile.append(_zeichen(aktuell or {}, bytes.fromhex(re.sub(rb"\s", b"", s.group(1)).decode())))
                else:
                    teile.append(_zeichen(aktuell or {}, _literal(s.group(2))))
        else:
            teile.append("\n")
    return "".join(teile)


def pdf_text(pdf: bytes) -> str:
    """Gesamttext aller Seiten, Seite für Seite zusammengefügt."""
    obj = _objekte(pdf)
    ausgabe = []
    for nr in sorted(obj):
        body = obj[nr]
        if not re.search(rb"/Type\s*/Page(?!s)", body):
            continue
        schriften = {}
        res = _ref(body, b"Resources")
        res_text = obj[res] if res is not None else body
        fonts_ref = _ref(res_text, b"Font")
        font_text = obj[fonts_ref] if fonts_ref is not None else res_text
        for name, ref in re.findall(rb"/([^\s/<>\[\]]+)\s+(\d+) 0 R", font_text):
            fo = obj.get(int(ref), b"")
            tu = _ref(fo, b"ToUnicode")
            schriften[name] = _tounicode(_daten(obj[tu])) if tu is not None and tu in obj else {}
        inhalt_ref = _ref(body, b"Contents")
        if inhalt_ref is None:
            continue
        ausgabe.append(_seite_texte(_daten(obj[inhalt_ref]), schriften))
    return "\n".join(ausgabe)
