# B-Plan-Check (Beta)

> **Beta.** Das Programm läuft, ist aber noch nicht an Gebäudemodellen aus CAD-Programmen erprobt und noch nicht von einer
> Fachperson gegengelesen. Was bis zur Version 1.0 fehlt und wie du mittesten kannst, steht in
> [docs/vollversion.md](docs/vollversion.md).

Prüft ein IFC4-Gebäudemodell gegen einen XPlanGML-Bebauungsplan und zeigt, wo das Gebäude die Festsetzungen
verletzt. Das Ergebnis ist ein lesbarer Bericht (HTML und PDF), die Verstöße als Ebene für QGIS
(GeoPackage) und als BCF-Datei für das BIM-Programm. Ein Fenster führt Leute ohne Kommandozeile durch die Prüfung.

![Ergebnis einer Prüfung: Lageplan mit den Verstößen, daneben die sechs Regeln](docs/bilder/ergebnis.png)

**Technische Vorprüfung, keine rechtsverbindliche Auskunft.** Nicht geprüft werden textliche Festsetzungen,
Abstandsflächen und Landesrecht.

## Installation

Nötig sind Python 3.10 oder neuer und beim ersten Mal eine Internetverbindung. Getestet ist das Programm unter Windows.

- **Ohne Kommandozeile:** `starten.bat` doppelklicken. Beim ersten Start richtet sie alles ein, danach öffnet sie
  das Fenster.
- **Mit Kommandozeile**, im Projektordner:

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
```

## Schnellstart mit Beispiel

Das Paket enthält einen selbst erzeugten Beispielplan (Fantasiegemeinde, XPlanGML 6.0) mit Baugrenzen,
einer Baulinie, GRZ, GFZ, Z und Höhe. Dazu gibt es ein passendes und ein falsches Gebäude.

```bat
.venv\Scripts\python.exe -m bplancheck.cli beispiel ausgabe\beispiel
.venv\Scripts\python.exe -m bplancheck.cli pruefe --plan ausgabe\beispiel\beispielplan.gml --ifc ausgabe\beispiel\passend.ifc --grundstueck ausgabe\beispiel\grundstueck.geojson --ausgabe ausgabe\passend
.venv\Scripts\python.exe -m bplancheck.cli pruefe --plan ausgabe\beispiel\beispielplan.gml --ifc ausgabe\beispiel\falsch.ifc --grundstueck ausgabe\beispiel\grundstueck.geojson --ausgabe ausgabe\falsch
```

Das passende Gebäude erfüllt alle sechs Regeln (Exitcode 0). Das falsche verletzt alle sechs (Exitcode 1).
Mit `.venv\Scripts\python.exe -m bplancheck.cli fenster` öffnet sich das Fenster, der Knopf „Mit Beispiel
ausprobieren“ führt den Beispielweg aus.

## Eingaben

- **Bebauungsplan:** XPlanGML 5.2 bis 6.0 (GML). Bezugssystem EPSG:25831, 25832, 25833 oder vergleichbar ETRS89/UTM.
- **Gebäudemodell:** IFC4 (auch IFC4X3) mit Georeferenz (`IfcMapConversion` und `IfcProjectedCRS`). Ohne Georeferenz gibt
  `--versatz ost,nord,drehung_grad,hoehe` die Lage an; die Koordinaten werden dann im Bezugssystem des Plans angenommen.
  Ohne Georeferenz und ohne `--versatz` sind alle sechs Regeln „nicht prüfbar“.
- **Grundstück:** GeoJSON oder WKT, Fläche in EPSG:25832 oder in Grad (WGS84, wird umgerechnet).
- **Festsetzungen (optional):** `--festsetzungen werte.json` ergänzt fehlende Werte, siehe unten.
- **Weitere Optionen:** `--gelaendehoehe` (m NHN, für Höhen über Gelände), `--bezugshoehe` (m NHN, für Höhen über
  Straßenmitte, Gehweg, Erdgeschossfußboden oder dem Bezugspunkt des Plans), `--vollgeschosse` (feste Zahl),
  `--vollgeschoss-hoehe` (Standard 2,30 m), `--vollgeschoss-anteil` (Standard 2/3).

## Was jede Regel prüft

| Regel | Geprüft wird | Nicht geprüft |
|---|---|---|
| Baugrenze | Der Gebäudeumriss liegt in den überbaubaren Flächen (Toleranz 0,02 m). Ist = Fläche außerhalb in m². | Ausnahmen nach § 23 BauNVO, textliche Festsetzungen |
| Baulinie | Der Umriss und jedes Geschoss stehen auf der Baulinie (Kontakt in m, Toleranz 0,05 m). | Ermessen bei teilweisem Zurücktreten |
| GRZ | Grundfläche des Gebäudes geteilt durch die anrechenbare Grundstücksfläche im Baugebiet. | Garagen, Stellplätze, Zufahrten und Nebenanlagen (§ 19 Abs. 4 BauNVO) |
| GFZ | Summe der Vollgeschoss-Flächen geteilt durch die anrechenbare Grundstücksfläche. | Landesrechtliche Abweichungen |
| Vollgeschosse | Zahl der Vollgeschosse gegen Z bzw. Zzwingend (Höchst- und Mindestzahl). | Landesrechtliche Vollgeschoss-Definition, Kellergeschosse |
| Gebäudehöhe | Höchster Punkt des Modells (Dach und Aufbauten eingeschlossen) gegen die Höhenangabe (NHN oder Bezugspunkt 2000, 3000, 6000). | Traufhöhe (Bezugspunkt 1000), Dachformen |

Zum Gebäudeumriss zählen Wände, Decken, Stützen, Vorhangfassaden und Scheiben der oberirdischen Geschosse (`IfcWall`,
`IfcSlab`, `IfcColumn`, `IfcCurtainWall`, `IfcPlate`) samt ihren Schichten. Dächer, Kellerbauteile und alle übrigen
Bauteile zählen nicht mit. Ragen sie über den Umriss hinaus und könnten sie ein Ergebnis ändern, ist die Regel „nicht
prüfbar“, und der Bericht nennt sie.

Außerdem nicht geprüft: Abstandsflächen, Nutzungsart, Einfriedungen, Baumassenzahl (BMZ), Bauweise, Dachform und alles,
was nicht in XPlanGML als Wert steht. Setzt der Plan am Gebäude BMZ, Bauweise oder Dachform fest, steht das bei den
Hinweisen zur Eingabe, die BMZ auch im Gesamturteil.

## Status

- **erfüllt:** Die Regel ist im Modell eingehalten.
- **verletzt:** Die Regel ist verletzt. Die Verstoßfläche steht im Lageplan rot und in der Ebene `verstoesse`.
- **nicht prüfbar:** Die Angaben reichen nicht für ein sicheres Urteil. Das ist kein Bestehen. Der Gesamttext lautet
  dann „Kein Verstoß gefunden, aber N Regeln nicht prüfbar“, der Grund steht bei der Regel.

Häufige Gründe für „nicht prüfbar“:

- Eine Festsetzung fehlt. Hat der Plan keine Baulinie, ist diese Regel immer „nicht prüfbar“.
- Das Modell hat keine Georeferenz, Bauteile ohne Geometrie oder ist beschädigt.
- Ein Dach, ein Keller oder ein anderes nicht mitgezähltes Bauteil ragt über die Baugrenze.
- Ein Geschoss liegt unter einem geneigten Dach und entscheidet über die Zahl der Vollgeschosse. Das regelt das
  Landesrecht; mit `--vollgeschosse` lässt sich die Zahl vorgeben.
- Das Modell hat dicht übereinander liegende Ebenen (eigene Ebene für die Decke, Podest, Galerie, versetzte Geschosse)
  und die Zahl der Vollgeschosse hängt davon ab, wie man sie zählt. Auch hier hilft `--vollgeschosse`.
- Das Modell enthält mehrere verschiedene Lagen oder ein verschobenes Koordinatensystem.
- Ein Teil des Gebäudes tritt von der Baulinie zurück oder kragt nur in einem Geschoss bis zu ihr aus.
- Die Festsetzung gilt laut Plan nur unter der Erde, nur für bestimmte Geschosse, befristet oder fällt künftig weg.
- Der Plan ist laut Datei ganz oder teilweise außer Kraft oder wurde durch einen anderen Plan geändert. Dann gilt keine
  Regel als erfüllt.

Ist ein Plan noch im Verfahren, wird gegen den Entwurf geprüft, und das Gesamturteil sagt es dazu.

## Ausgaben

`pruefe` schreibt in den Ausgabeordner:

- `bericht.html` (eigenständig, Lageplan als SVG) und `bericht.pdf` (A4, Seitenzahlen)
- `ebenen.gpkg` mit den Ebenen `verstoesse`, `gebaeudeumriss`, `grundstueck`, `ueberbaubare_flaechen`, `baugebiete`
  (Bezugssystem des Plans); die Ebene `verstoesse` ist auch leer vorhanden
- `verstoesse.geojson` und je Ebene eine Stildatei `*.qml`
- `verstoesse.bcf` (BCF 2.1), nur wenn es Verstöße gibt: je Verstoß ein Topic mit Rechenweg, einer Kamera
  schräg von oben auf den Ort (Modellkoordinaten in Metern) und den betroffenen Bauteilen (IfcGuid)
- `ergebnis.json` (maschinenlesbar)

Mit `--nur-json` nur `ergebnis.json`. Jeder Lauf ersetzt die Dateien des vorigen Laufs im selben Ordner, andere Dateien
bleiben. Ist eine davon gesperrt, etwa das PDF in einem Betrachter, bricht der Lauf ab und das alte Ergebnis bleibt ganz.

| Exitcode | Bedeutung |
|---|---|
| 0 | alle sechs Regeln geprüft und erfüllt |
| 1 | mindestens eine Regel verletzt |
| 2 | Fehler, es gibt kein Ergebnis |
| 3 | kein Verstoß gefunden, aber nicht alle Regeln prüfbar |

## Festsetzungen von Hand

Fehlt im Plan ein Wert (GRZ, GFZ, Z, Zzwingend, Höhe), kann er von Hand ergänzt werden. Schlüssel sind die
gml:id der Flächen oder `grundstueck` für alle Flächen des Plans:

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

`bplancheck fenster` öffnet ein Fenster mit drei Dateifeldern. Unter „Weitere Angaben“ stehen Geländehöhe, Bezugshöhe und die
Regeln für Vollgeschosse. Nach dem Prüfen zeigt es den Lageplan. Ein Klick auf eine Regel hebt die Stelle hervor und zeigt den
Rechenweg. Von dort öffnest du Bericht, PDF und Ordner.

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

- Nur IFC4 und IFC4X3. IFC2X3 wird mit einer Meldung abgelehnt.
- Ohne Georeferenz (IfcMapConversion) gibt es keinen Lageplan-Abgleich; nur mit `--versatz`.
- Textliche Festsetzungen, Ausnahmen, Abweichungen und Landesrecht werden nicht ausgewertet.
- Mehrere Gebäude oder mehrere Baugebiete mit unterschiedlichen Werten unter einem Gebäude führen zu „nicht prüfbar“.
- Geprüft wurde mit selbst erzeugten IFC-Modellen und vier echten Testplänen, nicht mit Modellen aus CAD-Programmen.

## Tests

```bat
.venv\Scripts\python.exe -m pip install -e .[test]
.venv\Scripts\python.exe -m pytest
```

Einige Tests nutzen vier Testpläne der XLeitstelle. Ihre Lizenz ist ungeklärt, deshalb liegen sie nicht im Repository
(Bezug: `testdaten/QUELLEN.md`). Ohne sie werden diese Tests übersprungen. Das Beispiel im Paket ist eigens erzeugt.

## Lizenz

GPL-3.0-or-later, siehe `LICENSE`.

## Hinweis

Mit KI-Unterstützung geschrieben; fachliche Gegenprüfung durch Bauaufsicht oder Stadtplanung steht aus.
