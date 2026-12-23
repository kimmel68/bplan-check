# Von der Beta zur Version 1.0

Diese Seite sagt, was schon belegt ist, was noch fehlt und wie du mittesten kannst.

## Was belegt ist

| Bereich | Beleg |
|---|---|
| Sechs Regeln (Baugrenze, Baulinie, GRZ, GFZ, Vollgeschosse, Höhe) | selbst erzeugte Gebäude mit bekannten Ergebnissen |
| Plan lesen | vier echte XPlanGML-Testpläne |
| „Erfüllt“ steht nur da, wenn wirklich alles geprüft wurde | Gegenproben mit fehlenden Angaben und abgeschnittenen Dateien |
| QGIS-Plugin | QGIS 3.44 und 4.2 unter Windows |

Nicht belegt: Gebäudemodelle aus echten CAD-Programmen, die fachliche Richtigkeit in Grenzfällen, Linux und macOS.

## Testanleitung

**Teil 1, ein echtes Modell (etwa 30 Minuten)**

1. Aus Archicad, Revit, Allplan oder Vectorworks ein Gebäude als **IFC4** mit Georeferenz exportieren. Notiere Programm und Version.
2. Bebauungsplan als XPlanGML und das Grundstück als GeoJSON bereitlegen.
3. `starten.bat`, drei Dateien wählen, „Prüfen“.
4. Diese Tabelle ausfüllen:

| Frage | Deine Antwort |
|---|---|
| Liegt der Gebäudeumriss im Lageplan an der richtigen Stelle? | |
| Stimmt der Umriss mit dem Modell überein (Balkone, Dachüberstand, Keller)? | |
| Grundfläche laut Bericht und laut CAD-Programm | |
| Geschossfläche laut Bericht und laut CAD-Programm | |
| Höhe der Oberkante laut Bericht und laut CAD-Programm | |
| Zahl der Vollgeschosse laut Bericht und laut Bauantrag | |
| Welche Regel steht auf „nicht prüfbar“, und ist der Grund verständlich? | |

Bestanden: Lage stimmt, Flächen weichen höchstens 1 % ab, Höhe höchstens 5 cm, kein „erfüllt“ bei einer Regel, die das Gebäude verletzt.

**Teil 2, Gegenlesen durch eine Fachperson (etwa 60 Minuten)**

Der Abschnitt „Was jede Regel prüft“ in der README nennt jede Annahme. Zu jeder Regel zwei Fragen: Stimmt die Rechenweise mit BauNVO und
Praxis überein? In welchem Fall würde sie ein falsches „erfüllt“ liefern?

Ergebnisse bitte als Issue melden, ohne vertrauliche Pläne oder Modelle anzuhängen.

## Etappen

| Etappe | Inhalt | Fertig, wenn |
|---|---|---|
| 1 | Test mit Modellen aus mindestens drei CAD-Programmen | Tabelle oben dreimal bestanden, jeder Fehler hat einen Test |
| 2 | IFC2X3 lesen, weil viele Büros noch damit exportieren | dieselben Beispiele als IFC2X3 liefern dieselben Ergebnisse |
| 3 | Fachliche Gegenprüfung | beide Fragen zu allen sechs Regeln schriftlich beantwortet, Einwände eingebaut |
| 4 | Grundstück direkt aus dem Plan oder den Katasterdaten wählen | Prüfung ohne eigene GeoJSON-Datei möglich |
| 5 | Textliche Festsetzungen anzeigen, ohne sie zu bewerten | Bericht listet sie mit Fundstelle auf |
| 6 | Plugin im QGIS-Verzeichnis, Windows-Paket, Test unter Linux | Installation ohne Kommandozeile auf einem fremden Rechner |

Version 1.0 gibt es nach Etappe 3. Abstandsflächen und Landesrecht sind nicht geplant.
