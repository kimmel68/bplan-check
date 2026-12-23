"""Fenster für Leute ohne Kommandozeile (tkinter/ttk).

Die Prüfung läuft in einem Hintergrund-Thread; das Fenster bleibt bedienbar. Tk wird nur im Hauptthread
angesprochen: der Thread legt sein Ergebnis in eine Warteschlange, die über after() abgeholt wird.
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .auswertung import STATUS_WORT, regel_name, zahl
from .beispiel import PAKET_PLAN, erzeuge_beispiel_paket
from .cli import Bedienfehler, _versatz, fuehre_aus
from .regeln import ERFUELLT, OFFEN, VERLETZT

FARBE = {ERFUELLT: "#1b5e20", VERLETZT: "#b71c1c", OFFEN: "#8a5a00"}
TYPEN_PLAN = [("XPlanGML", "*.gml *.xml"), ("Alle Dateien", "*.*")]
TYPEN_IFC = [("IFC-Modell", "*.ifc"), ("Alle Dateien", "*.*")]
TYPEN_GRUND = [("GeoJSON oder WKT", "*.geojson *.json *.wkt *.txt"), ("Alle Dateien", "*.*")]
FESTSETZUNGEN = (("GRZ", "GRZ"), ("GFZ", "GFZ"), ("Z", "Z (Höchstzahl)"), ("Zzwingend", "Zzwingend"),
                 ("hoehe", "Höhe NHN (m, höchstens)"))


def _zahl(text: str, name: str) -> float | None:
    text = text.strip()
    if not text:
        return None
    try:
        z = float(text.replace(",", "."))
    except ValueError:
        raise Bedienfehler(f"{name}: „{text}“ ist keine Zahl.") from None
    if z != z or z in (float("inf"), float("-inf")) or z < 0:
        raise Bedienfehler(f"{name}: bitte eine Zahl von 0 oder mehr angeben.")
    return z


def _oeffnen(pfad: Path):
    if sys.platform.startswith("win") and hasattr(os, "startfile"):
        os.startfile(str(pfad))  # noqa: S606 - eigene Ausgabedatei
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(pfad)])
    else:
        subprocess.Popen(["xdg-open", str(pfad)])


class Fenster:
    def __init__(self, root: tk.Tk, ausgabe_basis=None):
        self.root = root
        self.ausgabe_basis = Path(ausgabe_basis) if ausgabe_basis else Path.home() / "B-Plan-Check"
        self.beschaeftigt = False
        self.letzter_ausgabeordner: Path | None = None
        self._warteschlange: queue.Queue = queue.Queue()
        self._felder: dict = {}
        self._bauen()
        self.root.after(100, self._abfragen)

    # ------------------------------------------------------------ Aufbau
    def _bauen(self):
        self.root.title("B-Plan-Check")
        self.root.minsize(760, 620)
        rahmen = ttk.Frame(self.root, padding=10)
        rahmen.grid(row=0, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        rahmen.columnconfigure(1, weight=1)

        eingaben = ttk.LabelFrame(rahmen, text="Eingaben", padding=8)
        eingaben.grid(row=0, column=0, columnspan=2, sticky="ew")
        eingaben.columnconfigure(1, weight=1)
        for zeile, (schl, titel, typen) in enumerate([
                ("plan", "Bebauungsplan (XPlanGML):", TYPEN_PLAN),
                ("ifc", "Gebäudemodell (IFC4):", TYPEN_IFC),
                ("grundstueck", "Grundstück (GeoJSON/WKT):", TYPEN_GRUND)]):
            ttk.Label(eingaben, text=titel).grid(row=zeile, column=0, sticky="w", pady=2)
            var = tk.StringVar()
            self._felder[schl] = var
            ttk.Entry(eingaben, textvariable=var).grid(row=zeile, column=1, sticky="ew", padx=6)
            ttk.Button(eingaben, text="Durchsuchen …",
                       command=lambda v=var, t=typen: self._datei_waehlen(v, t)).grid(row=zeile, column=2)
        ttk.Label(eingaben, text="Ausgabeordner (leer = automatisch):").grid(row=3, column=0, sticky="w", pady=2)
        self._felder["ausgabe"] = tk.StringVar()
        ttk.Entry(eingaben, textvariable=self._felder["ausgabe"]).grid(row=3, column=1, sticky="ew", padx=6)
        ttk.Button(eingaben, text="Ordner wählen …", command=self._ordner_waehlen).grid(row=3, column=2)

        optionen = ttk.LabelFrame(rahmen, text="Gelände und Geschosse", padding=8)
        optionen.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        optionen.columnconfigure(1, weight=1)
        bezeichnungen = [
            ("gelaende", "Geländehöhe (m NHN, optional):", ""),
            ("vollgeschosse", "Vollgeschosse fest (optional):", ""),
            ("vh", "Mindesthöhe Vollgeschoss (m):", "2,30"),
            ("anteil", "Mindestanteil zum Geschoss darunter:", "0,6667"),
            ("versatz", "Versatz ohne Georeferenz (ost,nord,drehung,hoehe):", ""),
        ]
        for zeile, (schl, titel, vorgabe) in enumerate(bezeichnungen):
            ttk.Label(optionen, text=titel).grid(row=zeile, column=0, sticky="w", pady=2)
            self._felder[schl] = tk.StringVar(value=vorgabe)
            ttk.Entry(optionen, textvariable=self._felder[schl], width=18).grid(row=zeile, column=1, sticky="w",
                                                                              padx=6)

        festsetzungen = ttk.LabelFrame(rahmen, text="Fehlende Festsetzungen (ganzes Grundstück)", padding=8)
        festsetzungen.grid(row=1, column=1, sticky="nsew", pady=(8, 0), padx=(8, 0))
        for zeile, (schl, titel) in enumerate(FESTSETZUNGEN):
            ttk.Label(festsetzungen, text=titel).grid(row=zeile, column=0, sticky="w", pady=2)
            self._felder["f_" + schl] = tk.StringVar()
            ttk.Entry(festsetzungen, textvariable=self._felder["f_" + schl], width=14).grid(row=zeile, column=1,
                                                                                           padx=6)
        ttk.Label(festsetzungen, text="Nur ausfüllen, was im Plan fehlt. Planwerte gelten vor.",
                  wraplength=260).grid(row=len(FESTSETZUNGEN), column=0, columnspan=2, sticky="w", pady=(6, 0))

        knoepfe = ttk.Frame(rahmen)
        knoepfe.grid(row=2, column=0, columnspan=2, sticky="ew", pady=8)
        self.knopf_pruefen = ttk.Button(knoepfe, text="Prüfen", command=self.pruefen)
        self.knopf_pruefen.pack(side="left")
        ttk.Button(knoepfe, text="Mit Beispiel ausprobieren", command=self.beispiel_starten).pack(side="left",
                                                                                                padx=6)
        self.knopf_bericht = ttk.Button(knoepfe, text="Bericht öffnen", command=self.bericht_oeffnen,
                                        state="disabled")
        self.knopf_bericht.pack(side="left")
        self.knopf_ordner = ttk.Button(knoepfe, text="Ordner öffnen", command=self.ordner_oeffnen,
                                       state="disabled")
        self.knopf_ordner.pack(side="left", padx=6)

        self.statuszeile = ttk.Label(rahmen, text="Bereit. Plan, Modell und Grundstück auswählen oder das Beispiel "
                                                  "ausprobieren.", wraplength=740)
        self.statuszeile.grid(row=3, column=0, columnspan=2, sticky="w")

        ergebnis = ttk.LabelFrame(rahmen, text="Ergebnis", padding=6)
        ergebnis.grid(row=4, column=0, columnspan=2, sticky="nsew", pady=(6, 0))
        rahmen.rowconfigure(4, weight=1)
        ergebnis.columnconfigure(0, weight=1)
        ergebnis.rowconfigure(0, weight=1)
        self.ergebnistabelle = ttk.Treeview(ergebnis, columns=("regel", "status", "ist", "soll", "einheit"),
                                            show="headings", height=7)
        for spalte, titel, breite in (("regel", "Regel", 160), ("status", "Status", 130), ("ist", "Ist", 150),
                                      ("soll", "Soll", 150), ("einheit", "Einheit", 110)):
            self.ergebnistabelle.heading(spalte, text=titel)
            self.ergebnistabelle.column(spalte, width=breite, stretch=True)
        for status, farbe in FARBE.items():
            self.ergebnistabelle.tag_configure(status, foreground=farbe)
        self.ergebnistabelle.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(ergebnis, orient="vertical", command=self.ergebnistabelle.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.ergebnistabelle.configure(yscrollcommand=scroll.set)

    # ------------------------------------------------------------ Dialoge
    def _datei_waehlen(self, var, typen):
        pfad = filedialog.askopenfilename(filetypes=typen)
        if pfad:
            var.set(pfad)

    def _ordner_waehlen(self):
        pfad = filedialog.askdirectory()
        if pfad:
            self._felder["ausgabe"].set(pfad)

    # ------------------------------------------------------------ Prüfung
    def _eingaben(self) -> dict:
        f = self._felder
        for schl, name in (("plan", "Bebauungsplan"), ("ifc", "Gebäudemodell"), ("grundstueck", "Grundstück")):
            if not f[schl].get().strip():
                raise Bedienfehler(f"Bitte den Eintrag „{name}“ auswählen.")
        versatz = f["versatz"].get().strip()
        festsetzungen = {}
        for schl, _ in FESTSETZUNGEN:
            wert = _zahl(f["f_" + schl].get(), f"Festsetzung {schl}")
            if wert is not None:
                festsetzungen.setdefault("grundstueck", {})[schl] = int(wert) if schl in ("Z", "Zzwingend") else wert
        if "hoehe" in festsetzungen.get("grundstueck", {}):
            festsetzungen["grundstueck"]["hoehe"] = {"h": festsetzungen["grundstueck"]["hoehe"]}
        vollgeschosse = f["vollgeschosse"].get().strip()
        anteil = _zahl(f["anteil"].get(), "Mindestanteil")
        vh = _zahl(f["vh"].get(), "Mindesthöhe Vollgeschoss")
        return {
            "plan_pfad": f["plan"].get().strip(), "ifc_pfad": f["ifc"].get().strip(),
            "grundstueck_pfad": f["grundstueck"].get().strip(),
            "versatz": _versatz(versatz) if versatz else None,
            "gelaendehoehe": _zahl(f["gelaende"].get(), "Geländehöhe"),
            "vollgeschosse": int(vollgeschosse) if vollgeschosse else None,
            "vollgeschoss_hoehe": 2.30 if vh is None else vh,
            "vollgeschoss_anteil": 2 / 3 if anteil is None else anteil,
            "festsetzungen": festsetzungen or None,
        }

    def pruefen(self):
        if self.beschaeftigt:
            return
        try:
            args = self._eingaben()
        except Bedienfehler as e:
            messagebox.showerror("B-Plan-Check", str(e))
            return
        except ValueError:
            messagebox.showerror("B-Plan-Check", "Versatz: bitte vier Zahlen ost,nord,drehung,hoehe angeben.")
            return
        ordner = self._felder["ausgabe"].get().strip()
        if not ordner:
            ordner = self.ausgabe_basis / datetime.now().strftime("pruefung-%Y%m%d-%H%M%S")
        self._starten(args, Path(ordner))

    def _starten(self, args: dict, ordner: Path):
        self.beschaeftigt = True
        self.knopf_pruefen.state(["disabled"])
        self.statuszeile.configure(text="Prüfung läuft … Das Fenster bleibt bedienbar.")
        threading.Thread(target=self._arbeiten, args=(args, ordner), daemon=True).start()

    def _arbeiten(self, args: dict, ordner: Path):
        try:
            lauf = fuehre_aus(args["plan_pfad"], args["ifc_pfad"], args["grundstueck_pfad"], ordner,
                              versatz=args["versatz"], gelaendehoehe=args["gelaendehoehe"],
                              vollgeschosse=args["vollgeschosse"], vollgeschoss_hoehe=args["vollgeschoss_hoehe"],
                              vollgeschoss_anteil=args["vollgeschoss_anteil"],
                              festsetzungen=args["festsetzungen"])
            self._warteschlange.put(("ok", lauf))
        except Exception as e:  # noqa: BLE001 - jede Fehlermeldung wird dem Benutzer gezeigt
            self._warteschlange.put(("fehler", f"{e.__class__.__name__}: {e}" if not isinstance(e, Bedienfehler)
                                     else str(e)))

    def _abfragen(self):
        try:
            while True:
                art, nutzlast = self._warteschlange.get_nowait()
                self.beschaeftigt = False
                self.knopf_pruefen.state(["!disabled"])
                if art == "ok":
                    self._zeige(nutzlast)
                else:
                    self.statuszeile.configure(text="Fehler: " + " ".join(str(nutzlast).split()))
                    messagebox.showerror("B-Plan-Check", str(nutzlast))
        except queue.Empty:
            pass
        self.root.after(100, self._abfragen)

    def _zeige(self, lauf):
        self.letzter_ausgabeordner = lauf.ausgabe
        self.ergebnistabelle.delete(*self.ergebnistabelle.get_children())
        for e in lauf.ergebnisse:
            n = 2 if e.einheit in ("m²", "m") else 4
            self.ergebnistabelle.insert("", "end", values=(
                regel_name(e.regel), STATUS_WORT[e.status],
                "–" if e.ist is None else zahl(e.ist, n),
                "–" if e.soll is None else zahl(e.soll, n),
                e.einheit or "–"), tags=(e.status,))
        self.statuszeile.configure(text=(lauf.auswertung.gesamturteil if lauf.auswertung else "")
                                   + f"  Ausgabe: {lauf.ausgabe}")
        self.knopf_bericht.state(["!disabled"])
        self.knopf_ordner.state(["!disabled"])

    # ------------------------------------------------------------ Beispiel und Knöpfe
    def beispiel_starten(self):
        """Erzeugt das Beispiel im Paket, trägt es ein und startet die Prüfung."""
        if self.beschaeftigt:
            return
        ordner = self.ausgabe_basis / "beispiel"
        erzeuge_beispiel_paket(ordner)
        self._felder["plan"].set(str(PAKET_PLAN))
        self._felder["ifc"].set(str(ordner / "passend.ifc"))
        self._felder["grundstueck"].set(str(ordner / "grundstueck.geojson"))
        self._felder["ausgabe"].set(str(self.ausgabe_basis / "beispiel-ergebnis"))
        for schl, _ in FESTSETZUNGEN:
            self._felder["f_" + schl].set("")
        self._felder["versatz"].set("")
        self.pruefen()

    def bericht_oeffnen(self):
        if self.letzter_ausgabeordner is None:
            return
        bericht = self.letzter_ausgabeordner / "bericht.html"
        if bericht.is_file():
            try:
                _oeffnen(bericht)
            except OSError:
                webbrowser.open(bericht.as_uri())

    def ordner_oeffnen(self):
        if self.letzter_ausgabeordner is None:
            return
        try:
            _oeffnen(self.letzter_ausgabeordner)
        except OSError as e:
            messagebox.showerror("B-Plan-Check", f"Ordner kann nicht geöffnet werden: {e.strerror}")


def starte():
    """Öffnet das Fenster (bplancheck fenster)."""
    try:
        root = tk.Tk()
    except tk.TclError as e:
        raise Bedienfehler(f"Das Fenster kann nicht geöffnet werden (kein Anzeigesystem?): {e}") from None
    Fenster(root)
    root.mainloop()
