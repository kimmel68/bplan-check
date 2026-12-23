<?xml version="1.0" encoding="UTF-8"?>
<!--
  Selbst erzeugter Beispielplan (XPlanGML 6.0) für B-Plan-Check. Fantasiegemeinde, kein realer Plan.
  Koordinaten EPSG:25832, Ursprung E 500000 / N 5900000 m.
  Baugebiet B1 = Grundstück 0..30 x 0..30 m (900 m²), GRZ 0,4, GFZ 0,8.
  Überbaubare Fläche U1 = 4..26 x 8..22 m, Z 2, Höhe höchstens 110 m NHN.
  Baulinie y = 8 m, x 4..26 m.
-->
<x:XPlanAuszug xmlns:x="http://www.xplanung.de/xplangml/6/0" xmlns:gml="http://www.opengis.net/gml/3.2">
  <gml:featureMember>
    <x:BP_Plan gml:id="BP_Beispiel_1">
      <x:name>Bebauungsplan Nr. 1 Am Bachweg (Beispiel)</x:name>
      <x:versionBauNVODatum>2023-07-07</x:versionBauNVODatum>
      <x:rechtsverordnungsDatum>2024-03-01</x:rechtsverordnungsDatum>
      <x:raeumlicherGeltungsbereich>
        <gml:Polygon srsName="EPSG:25832">
          <gml:exterior>
            <gml:LinearRing>
              <gml:posList>499990 5899990 500040 5899990 500040 5900040 499990 5900040 499990 5899990</gml:posList>
            </gml:LinearRing>
          </gml:exterior>
        </gml:Polygon>
      </x:raeumlicherGeltungsbereich>
    </x:BP_Plan>
  </gml:featureMember>
  <gml:featureMember>
    <x:BP_BaugebietsTeilFlaeche gml:id="B1">
      <x:position>
        <gml:Polygon srsName="EPSG:25832">
          <gml:exterior>
            <gml:LinearRing>
              <gml:posList>500000 5900000 500030 5900000 500030 5900030 500000 5900030 500000 5900000</gml:posList>
            </gml:LinearRing>
          </gml:exterior>
        </gml:Polygon>
      </x:position>
      <x:GRZ>0.4</x:GRZ>
      <x:GFZ>0.8</x:GFZ>
    </x:BP_BaugebietsTeilFlaeche>
  </gml:featureMember>
  <gml:featureMember>
    <x:BP_UeberbaubareGrundstuecksFlaeche gml:id="U1">
      <x:position>
        <gml:Polygon srsName="EPSG:25832">
          <gml:exterior>
            <gml:LinearRing>
              <gml:posList>500004 5900008 500026 5900008 500026 5900022 500004 5900022 500004 5900008</gml:posList>
            </gml:LinearRing>
          </gml:exterior>
        </gml:Polygon>
      </x:position>
      <x:Z>2</x:Z>
      <x:hoehenangabe>
        <x:XP_Hoehenangabe>
          <x:hoehenbezug>1000</x:hoehenbezug>
          <x:bezugspunkt>3000</x:bezugspunkt>
          <x:h uom="m">110</x:h>
        </x:XP_Hoehenangabe>
      </x:hoehenangabe>
    </x:BP_UeberbaubareGrundstuecksFlaeche>
  </gml:featureMember>
  <gml:featureMember>
    <x:BP_BauLinie gml:id="BL1">
      <x:position>
        <gml:LineString srsName="EPSG:25832">
          <gml:posList>500004 5900008 500026 5900008</gml:posList>
        </gml:LineString>
      </x:position>
    </x:BP_BauLinie>
  </gml:featureMember>
</x:XPlanAuszug>
