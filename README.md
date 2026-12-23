# B-Plan-Check

Prüft ein IFC4-Gebäudemodell gegen einen XPlanGML-Bebauungsplan und zeigt, wo das Gebäude die Festsetzungen
verletzt. Das Ergebnis ist ein lesbarer Bericht (HTML und PDF), die Verstöße als Ebene für QGIS
(GeoPackage) und als BCF-Datei für das BIM-Programm. Ein Fenster führt Leute ohne Kommandozeile durch die Prüfung.

**Technische Vorprüfung, keine rechtsverbindliche Auskunft.** Nicht geprüft werden textliche Festsetzungen,
Abstandsflächen und Landesrecht.

## Schnellstart mit Beispiel

Das Paket enthält einen selbst erzeugten Beispielplan (Fantasiegemeinde, XPlanGML 6.0) mit Baugrenzen,
einer Baulinie, GRZ, GFZ, Z und Höhe. Dazu gibt es ein passendes und ein falsches Gebäude.

```bat
.venv\Scripts\python.exe -m bplancheck.cli beispiel ausgabe\beispiel
.venv\Scripts\python.exe -m bplancheck.cli pruefe --plan ausgabe\beispiel\beispielplan.gml --ifc ausgabe\beispiel\passend.ifc --grundstueck ausgabe\beispiel\grundstueck.geojson --ausgabe ausgabe\passend
.venv\Scripts\python.exe -m bplancheck.cli pruefe --plan ausgabe\beispiel\beispielplan.gml --ifc ausgabe\beispiel\falsch.ifc --grundstueck ausgabe\beispiel\grundstueck.geojson --ausgabe ausgabe\falsch
```

Das passende Gebäude erfüllt alle sechs Regeln (Exitcode 0). Das falsche verletzt alle sechs (Exitcode 1).
Mit `bplancheck fenster` öffnet sich das Fenster, der Knopf „Mit Beispiel ausprobieren“ führt den Beispielweg aus.

Installation im Projektordner: `.venv\Scripts\python.exe -m pip install -e .` (optional `[test]` für pytest).

## Eingaben

- **Bebauungsplan:** XPlanGML 5.2 bis 6.0 (GML). Bezugssystem EPSG:25831, 25832, 25833 oder vergleichbar ETRS89/UTM.
- **Gebäudemodell:** IFC4 mit Georeferenz (`IfcMapConversion` und `IfcProjectedCRS`). Ohne Georeferenz gibt
  `--versatz ost,nord,drehung_grad,hoehe` die Lage an; die Koordinaten werden dann im Bezugssystem des Plans angenommen.
  Ohne Georeferenz und ohne `--versatz` sind alle sechs Regeln „nicht prüfbar“.
- **Grundstück:** GeoJSON oder WKT, Fläche in EPSG:25832 oder in Grad (WGS84, wird umgerechnet).
- **Festsetzungen (optional):** `--festsetzungen werte.json` ergänzt fehlende Werte, siehe unten.
- **Weitere Optionen:** `--gelaendehoehe` (m NHN, für relative Höhenangaben), `--vollgeschosse` (feste Zahl),
  `--vollgeschoss-hoehe` (Standard 2,30 m), `--vollgeschoss-anteil` (Standard 2/3).

## Was jede Regel prüft

| Regel | Geprüft wird | Nicht geprüft |
|---|---|---|
| Baugrenze | Der Gebäudeumriss liegt in den überbaubaren Flächen (Toleranz 0,02 m). Ist = Fläche außerhalb in m². | Ausnahmen nach § 23 BauNVO, textliche Festsetzungen |
| Baulinie | Der Umriss steht auf der Baulinie (Kontakt in m, Toleranz 0,05 m). | Ermessen bei teilweisem Zurücktreten |
| GRZ | Grundfläche des Gebäudes geteilt durch die anrechenbare Grundstücksfläche im Baugebiet. | Garagen, Stellplätze, Zufahrten und Nebenanlagen (§ 19 Abs. 4 BauNVO) |
| GFZ | Summe der Vollgeschoss-Flächen geteilt durch die anrechenbare Grundstücksfläche. | Landesrechtliche Abweichungen |
| Vollgeschosse | Zahl der Vollgeschosse gegen Z bzw. Zzwingend (Höchst- und Mindestzahl). | Landesrechtliche Vollgeschoss-Definition, Kellergeschosse |
| Gebäudehöhe | Höchster Punkt des Modells (Dach und Aufbauten eingeschlossen) gegen die Höhenangabe (NHN oder Bezugspunkt 2000, 3000, 6000). | Traufhöhe (Bezugspunkt 1000), Dachformen |

Außerdem nicht geprüft: Abstandsflächen, Nutzungsart, Einfriedungen und alles, was nicht in XPlanGML als Wert steht.

## Status

- **erfüllt:** Die Regel ist im Modell eingehalten.
- **verletzt:** Die Regel ist verletzt. Die Verstoßfläche steht im Lageplan rot und in der Ebene `verstoesse`.
- **nicht prüfbar:** Die Angaben reichen nicht für ein sicheres Urteil, zum Beispiel weil eine Festsetzung fehlt,
  das Modell nicht georeferenziert ist oder das Gebäude über die Fläche hinausragt. Das ist kein Bestehen.
  Der Gesamttext lautet dann „Kein Verstoß gefunden, aber N Regeln nicht prüfbar“.

## Ausgaben

`pruefe` schreibt in den Ausgabeordner:

- `bericht.html` (eigenständig, Lageplan als SVG) und `bericht.pdf` (A4, Seitenzahlen)
- `ebenen.gpkg` mit den Ebenen `verstoesse`, `gebaeudeumriss`, `grundstueck`, `ueberbaubare_flaechen`, `baugebiete`
  (Bezugssystem des Plans); die Ebene `verstoesse` ist auch leer vorhanden
- `verstoesse.geojson` und je Ebene eine Stildatei `*.qml`
- `verstoesse.bcf` (BCF 2.1), nur wenn es Verstöße gibt: je Verstoß ein Topic mit Rechenweg, einer Kamera
  schräg von oben auf den Ort (Modellkoordinaten in Metern) und den betroffenen Bauteilen (IfcGuid)
- `ergebnis.json` (maschinenlesbar)

Mit `--nur-json` nur `ergebnis.json`. Exitcode: 0 kein Verstoß, 1 Verstoß, 2 Fehler in den Eingaben.

## Festsetzungen von Hand

Fehlt im Plan ein Wert (GRZ, GFZ, Z, Zzwingend, Höhe), kann er von Hand ergänzt werden. Schlüssel sind die
gml:id des Flächen oder `grundstueck` für alle Flächen des Plans:

```json
{
  "grundstueck": {"GFZ": 0.8, "Z": 2},
  "B1": {"GRZ": 0.4},
  "U1": {"hoehe": {"h": 110.0, "hoehenbezug": "1000", "bezugspunkt": "3000"}}
}
```

Im Bericht steht bei jedem so ergänzten Wert „von Hand eingegeben“. Widerspricht eine Angabe dem Plan, gilt der
Planwert, und die Prüfung meldet eine Warnung.

## Fenster

`bplancheck fenster` öffnet ein Fenster mit drei Dateifeldern, Gelände- und Geschossoptionen, Eingabemaske für
fehlende Festsetzungen, Knopf „Prüfen“ (läuft im Hintergrund), Ergebnistabelle und den Knöpfen „Bericht öffnen“,
„Ordner öffnen“ und „Mit Beispiel ausprobieren“.

## QGIS

Das Plugin liegt in `qgis_plugin/bplancheck_qgis/`. Es rechnet nicht selbst, sondern startet das Python aus den
Einstellungen (mit installiertem bplancheck) mit `-m bplancheck.cli pruefe …` und lädt danach die Ebenen mit Stil
in eine Gruppe.

1. `.venv\Scripts\python.exe qgis_plugin\packen.py` erzeugt `qgis_plugin\dist\bplancheck_qgis.zip`.
2. In QGIS: Erweiterungen → Erweiterungen verwalten → Aus ZIP installieren (experimentelle Erweiterungen zulassen).
3. Im Dialog das Python mit installiertem bplancheck eintragen.

Jeder Lauf schreibt in einen eigenen Unterordner mit Datum und Uhrzeit.

Getestet mit QGIS 3.44 und QGIS 4.2 unter Windows.

## Grenzen

- Nur IFC4. IFC2X3 wird nicht gelesen.
- Ohne Georeferenz (IfcMapConversion) gibt es keinen Lageplan-Abgleich; nur mit `--versatz` oder Festsetzung.
- Textliche Festsetzungen, Ausnahmen, Abweichungen und Landesrecht werden nicht ausgewertet.
- Mehrere Gebäude oder mehrere Baugebiete mit unterschiedlichen Werten unter einem Gebäude führen zu „nicht prüfbar“.
- Die Testdaten in `testdaten/` stammen aus dem XLeitstelle-Repository, ihre Lizenz ist ungeklärt
  (siehe `testdaten/QUELLEN.md`). Das Beispiel im Paket ist eigens erzeugt.

## Lizenz

GPL-3.0-or-later, siehe `LICENSE`.

## Hinweis

Mit KI-Unterstützung geschrieben; fachliche Gegenprüfung durch Bauaufsicht oder Stadtplanung steht aus.
