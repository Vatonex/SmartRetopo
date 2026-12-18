# SmartRetopo – Blender-Add-on

Intelligente, merkmalserhaltende Polygonreduktion für KI-generierte
High-Poly-Modelle (z. B. Meshy AI), optimiert für einfarbige
Brettspielfiguren in Unreal Engine.

**Stand: Phasen 1, 3, 4 und 5 plus Segmentierung, Guided und Hybrid Retopology, Version 0.16.2.** Getestet mit Blender 5.3.1 und
zwei echten Meshy-Modellen. Zielversion: Blender 5.3.2. Mindestversion:
Blender 4.2.

![Hauptmann, 3.000 Dreiecke: Original, SmartRetopo, Decimate](docs/images/hauptmann_3000_wire.jpg)
*Dorfwachen-Hauptmann (Meshy, 177.518 Dreiecke) auf 3.000 Dreiecke reduziert.
Links Original, Mitte SmartRetopo, rechts Blender Decimate. SmartRetopo
setzt mehr Dreiecke ins Gesicht (Nase, Augen, Kinn bleiben erkennbar) und
weniger in Umhang und Rockfalten.*

---

## Installation

1. Die Datei **`dist/smart_retopo-0.16.2.zip`** herunterladen (auf GitHub die
   Datei öffnen und auf „Download raw file“ klicken). Die ZIP **nicht entpacken**.
2. In Blender: **Edit → Preferences → Get Extensions**.
3. Oben rechts auf das **Pfeil-Menü (⌄)** klicken → **Install from Disk…** →
   die ZIP auswählen.
4. Im 3D-Viewport **N** drücken. In der Seitenleiste erscheint der Reiter
   **SmartRetopo**.

Deinstallieren: *Preferences → Get Extensions → SmartRetopo → Uninstall*.

Ältere Versionen: im Ordner [`releases/`](releases/README.md) liegt jede
Version als ZIP.

## Arbeitsablauf

1. Das High-Poly-Modell auswählen.
2. **Optimization Mode** wählen: *Smart Reduction* (möglichst originalgetreu),
   *Rebuild Topology* (neues, regelmäßiges Netz, optional Quads) oder
   *Stylized Low Poly* (kantiger Low-Poly-Look). Beide Letzteren sind unten beschrieben.
3. **Preset** wählen (z. B. *Standard Enemy*, 8.000 Dreiecke) oder die
   Zielanzahl selbst setzen.
4. **Analyze Mesh**: erkennt Kanten, Silhouette, dünne Teile und markante
   Formen und schreibt die *Importance Map* auf das Modell.
5. Optional **Show Importance Map** (Blau = wird stark reduziert, Rot = bleibt
   detailliert). Mit **Paint** lässt sich die Karte im Weight-Paint-Modus von
   Hand nachbessern, z. B. Gesicht oder Waffe rot malen. „Manual Importance
   Map“ wird dabei automatisch eingeschaltet.
6. **Generate Preview**: schnelle Vorschau als Drahtgitter, ohne Validierung.
7. **Optimize Mesh**: erzeugt das neue Objekt `<Name>_SR`. Das Original bleibt
   unverändert und wird nur ausgeblendet.
8. **Compare With Original**: misst Abweichungen und vergleicht mit Blenders
   Decimate-Modifier bei **gleicher** Dreieckszahl. Die Tabelle steht im
   Panel *Results*, ausführlich im Text-Editor unter `SmartRetopo_Report`.
9. Optional vorher **Segment Mesh** (Panel *Segments*): zerlegt die Figur in
   Bauteile, die du schützen und gewichten kannst (siehe unten).
10. Optional **Bake Detail Maps**: Normal-, AO-, Curvature- und Edge-Wear-Map
   als PNG (siehe unten).
11. **Export FBX**: exportiert das aktive Objekt für Unreal Engine.

Lange Berechnungen zeigen einen Fortschrittsbalken in der Statusleiste und
lassen sich mit **ESC** abbrechen. Alle Aktionen unterstützen Undo (Strg+Z).

## Guided und Hybrid Retopology (neu in 0.9.0 / 0.10.0)

Ein eigener Sidebar-Reiter **„SR Guided“** zum Zeichnen der Topologie direkt
auf der Oberfläche. Der automatische Workflow im Reiter „SmartRetopo“ bleibt
unverändert (Regressionstest: identische Ergebnisse) und braucht nie
Guide-Linien.

1. High-Poly-Modell wählen → **Start Guided Retopology**. Es entsteht ein
   eigenes Objekt `<Name>_Retopo` im Edit Mode; das High-Poly bleibt unverändert.
2. **Draw** (offene Kanten) oder **Loop** (geschlossene Loops): mit der linken
   Maustaste auf das Modell zeichnen, Rechtsklick/Esc beendet. Die Linien
   werden geglättet, auf *Vertex Count* (oder *Target Edge Length*) verteilt
   und auf die Oberfläche projiziert.
3. Zwei Loops wählen → **Bridge** (Quads dazwischen, ohne Verdrehung;
   *Bridge Rows* fügt Zwischen-Loops ein).
4. Einen geschlossenen Loop wählen → **Fill** (Quad-Gitter; im Redo-Panel F9
   unter *Variant* andere Aufteilungen ansehen).
5. **Contour** (Strich quer über Arm/Bein → Querschnitt-Loop), **Strip**
   (Quad-Streifen), **Mirror Axis** (gespiegelt, nur wo das Modell symmetrisch ist).
6. **Relax**, **Project**, **Pin/Unpin**, **Resample**, **Erase**, **Local Rebuild**
   (gewählte Flächen neu aufbauen, auch auf automatischen Ergebnissen).
7. Werkzeuge mit Icons auch in Blenders Werkzeugleiste (T, Edit Mode):
   SR Draw, SR Loop, SR Contour, SR Strip, SR Grab, SR Relax.
8. **Hybrid Retopology**: manuelle Flächen bleiben exakt, der Rest wird
   automatisch optimiert und angeschlossen.
9. Guide-Typen (Hard/Soft/Boundary/Density) wirken auf *Optimize Mesh*, wenn
   *Use Guides in Optimize Mesh* eingeschaltet ist (Standard: aus).

**Grenzen:** Alles Interaktive mit der Maus (Zeichnen, Grab, Relax-Pinsel,
Farben, Werkzeugleiste) konnte ich nur ohne Blender-Fenster prüfen; die
Verarbeitung dahinter ist automatisch getestet. Hard Constraints hält Smart
Reduction eng ein (6-mal näher an der Linie), Rebuild Topology nur grob.
Der Übergang im Hybrid-Modus ist geschlossen, aber kleinteilig.
Details, Recherche und die nächsten Schritte: [docs/GUIDED_RETOPOLOGY.md](docs/GUIDED_RETOPOLOGY.md).

## Segmente (neu in 0.7.0)

![Luchsspäher: automatisch erkannte Segmente](docs/images/segments_luchsspaeher.jpg)
*Automatische Segmente des Luchsspähers (ohne KI, 2 Sekunden). Kopf mit Kapuze
und Umhang, Arme, Dolch, Rock, Schwanz, Ober- und Unterschenkel sind getrennt.*

Im Panel **Segments** auf **Segment Mesh** klicken. SmartRetopo erkennt die
Bauteile aus der Form: konkave Falten, Sprünge in der Dicke, Normalenwechsel
und (falls vorhanden) UV-Nähte als schwacher Hinweis. Die Segmente sind nur
eine Zuordnung der Flächen; das Mesh wird nicht zerlegt.

Ab 0.8.0 gibt es zusätzlich **Multi-view Boundaries**: Die Figur wird aus 16
Richtungen „fotografiert“ (Strahlverfolgung, kein Renderer), jedes Bild ohne
KI in Regionen zerlegt (Tiefensprünge, Knicke) und auf die Flächen
zurückprojiziert. Gemessen an einer Testfigur mit 9 bekannten Bauteilen
bringt das keinen klaren Gewinn (mittlere Überdeckung 0,952 statt 0,950), daher
ist es standardmäßig aus. Ohne diese Option erkennt SmartRetopo die Bauteile
der Testfigur zu 95 % (schlechtestes Bauteil, ein Horn: 87 %).

* **Anzeigen:** Farbsymbol neben *Segment Mesh* (Solid-Ansicht, Attributfarben).
* **Liste:** Name, Flächenanteil, Schloss = geschützt. Darunter die
  Eigenschaften des gewählten Segments: Art (Vorschlag: Kopf, Waffe, Stoff,
  Gliedmaße, Accessoire), Schutz, Detailfaktor, Stilisierungsfaktor,
  Mindestanzahl Dreiecke, maximale Abweichung.
* **Bearbeiten:** *Select* (Flächen im Edit Mode auswählen), *Split* (Segment
  an seiner deutlichsten Falte teilen), *Merge Selected* (alle Segmente mit
  ausgewählten Flächen vereinen), *Selection to New* (Auswahl wird neues
  Segment), *Clear Segments*. Alles mit Undo.
* **Optimize Mesh** nutzt die Segmente, solange das Häkchen im Panelkopf an ist:
  geschützte Segmente und Detailfaktoren wirken auf die Reduktion, jedes
  Segment behält eine Mindestanzahl, Segmente werden an ihren Grenzen nicht
  eingeschnürt, und ein zweiter Durchlauf gibt Segmenten mit großer
  Abweichung mehr Dreiecke. Das Ergebnis trägt dieselben Segmente; der Bericht
  zeigt Budget, Dreiecke und Abweichung pro Segment.

**Gemessen** an beiden Figuren (3.000/5.000/8.000 Dreiecke, ohne eigene
Einstellungen, Details: [docs/SEGMENTATION.md](docs/SEGMENTATION.md)):

* Das ungenaueste Segment wird um 0–16 % genauer, die mittlere Abweichung
  (Chamfer) bleibt praktisch gleich (0–1,2 % höher). Der Hausdorff-Abstand ist fünfmal gleich
  oder besser (Hauptmann, 5.000: 0,36 statt 0,51 %), einmal etwas schlechter
  (Hauptmann, 3.000: 0,68 statt 0,65 %).
* Optimieren dauert mit Segmenten etwa doppelt so lange (zwei Durchläufe).
  *Balance Segment Budgets* schaltet den zweiten Durchlauf ab (diese
  Variante habe ich nicht eigens gemessen).
* Der Hauptnutzen ist die **Kontrolle**: Kopf schützen, Umhang stärker
  reduzieren, eine Waffe mit Mindestanzahl absichern.

**Grenzen:** Die Arten sind Regeln, keine Erkennung. Beim Hauptmann werden
Kopf und Schwert („Waffe“) richtig benannt; Kopf, Kapuze und Umhang des
Luchses landen in einem Segment (mit *Split* trennbar), sein Dolch wird nicht
als Waffe erkannt. Budgets pro Segment gibt es nur in *Smart Reduction*;
*Stylized Low Poly* nutzt den Stilisierungsfaktor, *Rebuild Topology*
überträgt und misst die Segmente nur. Neuronale Modelle sind nicht eingebaut (siehe [Plan](docs/SEGMENTIERUNG_PLAN.md)).

## Bake Detail Maps (neu in 0.5.0)

![Luchsspäher, Stylized: ohne Maps, mit allen Maps, nur AO + Edge Wear](docs/images/bake_luchsspaeher.jpg)
*Luchsspäher, Stylized Low Poly mit 5.000 Dreiecken. Links ohne Maps, Mitte mit
Normal Map + AO + Edge Wear (Normal Map seit 0.12.0 entfernt), rechts nur AO + Edge Wear.*

Das Ergebnisobjekt auswählen, im Panel **Baking** die Einstellungen prüfen und
**Bake Detail Maps** klicken. Die .blend-Datei muss vorher gespeichert sein
(oder einen absoluten Ordner wählen). Es entstehen im Ordner
`SmartRetopo_Bake` neben der .blend-Datei:

| Datei | Inhalt | Verwendung in Unreal |
|---|---|---|
| `<Name>_ao.png` | Ambient Occlusion des Originals | mit der Grundfarbe multiplizieren |
| `<Name>_curvature.png` | 0,5 grau = flach, heller = konvexe Kante, dunkler = konkave Kante | als Maske, sRGB ausschalten |
| `<Name>_edge_wear.png` | Weiß = abgenutzte, hervorgehobene Kante | Grundfarbe an Kanten aufhellen (Lerp mit hellerer Farbe), sRGB ausschalten |

* Alle Maps in **256, 512, 1024 oder 2048** Pixeln.
* **UVs** werden automatisch erzeugt, wenn das Ergebnis keine hat (oder bei
  „Recreate UVs“). Standard ist ab 0.6.0 **xatlas** (MIT, im Add-on
  mitgeliefert, nichts zu installieren): 37–54 % weniger Inseln als Blenders
  *Smart UV Project*, gleichmäßige Texelschärfe, keine gespiegelten Dreiecke.
  Smart UV Project und *Planar Charts* sind als Option vorhanden.
* **Curvature und Edge Wear** kommen standardmäßig aus den **Kanten des
  Ergebnisses**: Sie liegen genau auf den Kanten, die die flach schattierte
  Figur in Unreal zeigt. Ab 0.6.0 zählen nur Kanten ab 40° und nur
  zusammenhängende Kantenzüge ab 3 % der Modellgröße, kurze Rauschkanten
  fallen weg. Winkel, Mindestlänge und Breite sind einstellbar. Die Option
  „Original Surface“ misst stattdessen die Krümmung des Originals. Bei den
  Meshy-Modellen ist sie fleckig und deshalb nicht empfohlen.
* Das Ergebnis bekommt ein Material `SR_Bake_<Name>` mit den Maps zur
  Vorschau in Blender. Das Original bleibt unverändert. Der High-Poly-Teil des
  Bakes ist eine temporäre Kopie, die danach gelöscht wird. Render-Engine und
  Einstellungen der Szene werden wiederhergestellt.
* **Keine Normal Map mehr (ab 0.12.0):** Sie hat die runde Schattierung des
  Originals übertragen und die Facetten verschwinden lassen (Bild Mitte). Sie
  wurde deshalb vollständig entfernt.
* **Seams an den Bauteilen (ab 0.12.0, Option „Seams at Segments“, Standard an):**
  xatlas schneidet die UVs zusätzlich entlang der erkannten Bauteile. Brustpanzer,
  Umhang oder Stiefel bekommen eigene Inseln, und mehr Nähte liegen in den Spalten
  zwischen den Teilen statt auf glatten Flächen. Messwerte in [BAKING.md](docs/BAKING.md).

**Edge Wear ab 0.11.0 („Worn“):** klare, nicht weichgezeichnete Linien wie bei
Blenders Cavity-Shading: Jede Facettenkante bekommt eine Linie (ab 15°), flache
Kanten dünn und zart, scharfe Kanten dick und hell. Dicke und Deckkraft
wechseln entlang der Kante, stellenweise ist die Linie abgeplatzt (*Wear
Variation*, ab 0.12 standardmäßig 1,0; in 0.11 war es 0,7). Wo drei
oder mehr Kanten zusammentreffen, laufen die Linien in einem hellen Eckpunkt
zusammen. Der weiche Stil bis 0.10 ist als *Wear Style → Soft* weiter wählbar
(dafür *Wear Width* 0,6 % und *Wear Edge Angle* 40° einstellen). Die Curvature
Map ist unverändert.

![Edge Wear: Soft, Worn nah, Worn ganz](docs/images/wear_worn.jpg)

**AO ab 0.12.0:** Standardmäßig vom optimierten Netz selbst (*AO Source →
Result*), Distanz 6 %, 256 Samples, mit Glättung innerhalb der UV-Inseln:
saubere Schatten in den Spalten zwischen den Facetten statt der runden,
körnigen Schatten des Originals. Das bisherige Verhalten: *AO Source →
Original*, 20 %, 64 Samples, *AO Smoothing* 0. Vergleich und Messwerte:
[docs/BAKING.md](docs/BAKING.md).
*Links der bisherige Stil „Soft“, Mitte und rechts der neue Standard „Worn“
(Stylized-Hauptmann, 2048 px, Edge Wear hellt die rote Grundfarbe auf).*

![Edge Wear vorher/nachher](docs/images/wear_before_after.jpg)
*Edge Wear auf dem Hauptmann (Stylized). Links 0.5.0, rechts 0.6.0 mit xatlas
und gefilterten Kanten. Oben auf dem Modell, unten die Textur.*

**Gemessen** (beide Meshy-Figuren, 5.000 Dreiecke, alle vier Maps, CPU):
512 px ca. 6–7 s, 1024 px ca. 20–23 s, 2048 px ca. 64–78 s. Davon entfallen
über 80 % auf AO. Während eines einzelnen Cycles-Bakes reagiert Blender nicht.
ESC wirkt zwischen zwei Maps. Details: [docs/BAKING.md](docs/BAKING.md).

## Stabilität beim Baken (0.16.1)

Seit 0.16.0 ist *Component-aware Unwrap* der Standard. Diese Methode wechselt
mehrfach in den Edit Mode und nutzt Blenders Unwrap. Bis 0.16.0 geschah das
mitten im laufenden Bake, der in der Oberfläche schrittweise über einen Timer
abgearbeitet wird; solche Modus-Wechsel aus einem Timer können Blender zum
Absturz bringen. Ab 0.16.1:

* UVs, die Edit-Mode-Operatoren brauchen (Optimized xatlas, Component-aware,
  Smart UV Project, Planar Charts), werden sofort beim Klick auf *Bake Detail
  Maps* erzeugt, vor dem eigentlichen Bake. Blender reagiert dabei einige
  Sekunden nicht (Statuszeile „creating UVs“), danach läuft der Bake wie
  gewohnt mit Fortschrittsbalken.
* Die Live-Vorschau rechnet AO (und Karten aus dem Original) nicht mehr
  automatisch im Timer neu, weil dafür ein Cycles-Bake-Operator nötig ist; nach
  einer Änderung zeigt sie einen Hinweis, und der Aktualisieren-Knopf rechnet
  neu. Edge Wear, Highlight und Curvature (Ergebnis-Kanten) aktualisieren sich
  weiter automatisch. UVs werden nie aus dem Timer erzeugt.

**Schnellere AO (0.16.2):** AO des Ergebnisses wird intern mit höchstens 1024 px
gebacken und auf die Texturgröße hochskaliert. Bei 2048 px (Flammenwächterin,
4 CPU-Kerne): 44,8 s → 13,0 s, mittlerer Unterschied 0,4 %, bei 99 % der Pixel
unter 3,5 %. Während dieses einen Cycles-Schritts reagiert Blender weiterhin
nicht (Statuszeile „Baking ao of the result … may take a while“); bitte warten,
die Dauer hängt von der CPU ab.

Hinweis: Diese Abstürze lassen sich nur in der Blender-Oberfläche auslösen;
die automatischen Tests laufen im Hintergrundmodus ohne Fenster.

## Edge Highlight: leuchtende scharfe Kanten (neu in 0.16.0)

Eine zweite, feinere Kantenmaske (`<Name>_edge_highlight.png`, Tab
**Highlight**): nur sehr scharfe Außenkanten und spitze Zacken, als dünne,
klare Linien ohne Punkte, höchstens 60 % hell. Sie wird immer aus der
Geometrie des Ergebnisses berechnet.

| Einstellung | Standard | Wirkung |
|---|---|---|
| Highlight Edge Angle | 70° | nur konvexe Kanten ab diesem Winkel (volle Stärke 20° darüber) |
| Tip Sharpness | 100° | Spitzen ab diesem Winkeldefizit (360° minus Summe der Eckwinkel; Würfelecke 90°, dünne Zacke 150° und mehr); dort beginnen Glanzlinien, es werden keine Punkte gezeichnet |
| Highlight Width | 0,08 % | halbe Linienbreite (Edge Wear: 0,4 %) |
| Highlight Length | 2 % | Glanzlänge: das Licht sitzt nur an Enden, Ecken und Spitzen eines Kantenzugs und läuft entlang der Kante aus; 0 = ganze Kante |
| Highlight Min Length | 1,5 % | kürzere Kantenzüge fallen weg |
| Highlight Opacity | 0,6 | höchster Wert der Maske (die hellste Stelle leuchtet mit 60 %) |
| Highlight Variation | 0 | 0 = gleichmäßige Linien |
| Glow Strength | 1 | Leuchtstärke im Look-Material (wird nicht gebacken) |

Im Look-Material macht die Maske diese Stellen **glänzend** (Roughness 0,45 →
0,08), färbt sie in einen fast weißen Ton der Palette und lässt sie
**leuchten** (Emission × *Glow Strength*). In Unreal: Maske × Farbe × Stärke
in *Emissive*, und *Roughness* mit der Maske absenken. Ein sichtbares Glühen
um die Kanten entsteht erst mit Bloom (Unreal) bzw. Glare/Bloom im
Compositor (Blender).

![Highlight-Länge](docs/images/highlight_length.jpg)
*Die Maske am Hauptmann (Stylized, 2048 px, Breite 0,08 %): Länge 0 (ganze
Kante), 4 %, 2,5 %, 1,5 %. Leuchtender Anteil der Textur 9,7 ‰ → 6,7 → 5,4 →
4,1 ‰; mit den ersten Standardwerten (0,15 %, ganze Kante) waren es etwa
doppelt so viel wie bei Länge 0 hier. 568 Kantenstücke, 39 Spitzen.*

**Sauberere Kanten (ab 0.16.0):** Zwei neue Einstellungen ganz oben im Panel
*Baking*:

* **Anti-Aliasing** (Standard 2): Edge Wear, Edge Highlight und die Legacy-
  Curvature werden mit 2 × 2 Messpunkten pro Texel berechnet und gemittelt;
  das Abnutzungsrauschen wird dabei nie feiner als 4 Texel. Glattere Linien
  und Inselränder. 1 = wie bis 0.15 (schneller). Kosten: Edge Maps etwa
  1,5-mal so lang (Flammenwächterin 1024 px: 7,7 → 11,2 s).
* **Padding** (Standard 16 px, bisher 2 px bei 1024): Die Farben jeder UV-Insel
  werden weiter in den leeren Bereich daneben fortgesetzt. So entstehen keine
  dunklen oder ausgefransten Nähte, wenn Blender oder Unreal die Textur
  verkleinert anzeigen (Mipmaps).

Die größte Wirkung haben aber **Texture Size 2048** und **UV Method
„Component-aware Unwrap“** – beides ist seit 0.16.0 der Standard: Bei 1024 px ist eine Edge-Wear-Linie nur 2–5
Pixel breit (Highlight ≈ 1 Pixel) und wird zwangsläufig treppig. Bake-Zeit an
der Flammenwächterin: 33 s (vorher) → 44 s (neue Standards, 1024 px) → 138 s
(2048 px + Component-aware).

![Kantenqualität](docs/images/edge_quality.jpg)
*Flammenwächterin, Nahaufnahme: vorher (1024 px), neue Standards (1024 px),
2048 px mit Component-aware UVs. Oben das Look-Material, unten die Edge Wear.*

**Stimmigere Kantenfarben (ab 0.16.0):** Edge Wear und Highlight bleiben in
der Farbfamilie (hellere, aber deutlich gefärbte Varianten statt fast Weiß);
Edge-Wear-Stärke 0,75, Highlight-Tönung 0,35, Glow 1. Vorher wirkten die Kanten
fast weiß, und das Leuchten zog sie in der AgX-Darstellung weiter Richtung
Weiß. Alle Werte bleiben im Shader-Editor änderbar.

![Kantenfarben vorher/nachher](docs/images/tone_variants.jpg)
*Hauptmann: Look von 0.15 (ohne Highlight), 0.16 mit den ersten Werten, 0.16 neu.*

**Keine Punkte mehr (ab 0.16.0):** Die Edge Wear zeichnet an Knotenpunkten,
an denen drei oder mehr Kanten zusammenlaufen, keine hellen Punkte mehr; sie
wirkten vor allem an schwachen Kanten wie Punkte am Kantenende. Der Stil bis
0.15 ist mit *Corner Dots* (Tab Edge Wear) weiter wählbar.

![Punkte vorher/nachher](docs/images/dots_before_after.jpg)

**Übersicht aller Ebenen** (Hauptmann, Standardeinstellungen, 2048 px): oben die
einzelnen Maps und der Gesamt-Look aus der Nähe, unten der schrittweise Aufbau
des Look-Materials. Beleuchtung wie Blenders *Material Preview* (Studio-HDRI
„forest“, AgX), gerendert mit Cycles; das letzte Bild ist das vom Add-on
erzeugte Bake-Material.

![Ebenen-Übersicht](docs/images/hauptmann_layers.jpg)

![Ebenen-Übersicht Luchsspäher](docs/images/luchs_layers.jpg)
*Dasselbe für den Luchsspäher (531 Highlight-Kantenstücke, 71 Spitzen).*

## Look-Material mit allen Maps (neu in 0.15.0)

Nach *Bake Detail Maps* zeigt das Bake-Material `SR_Bake_<Name>` die ganze
Figur mit allen Maps auf einer Grundfarbe, so wie sie in Unreal gedacht sind.
Dieselbe Kette nutzen die Live-Vorschau (*On Base Color*) und *Baked Maps →
Material Preview*.

| Schritt | Wirkung | Standardstärke |
|---|---|---|
| Base Color | Grundfarbe der Figur | – |
| Convex Curvature `max(0, 2c − 1)` | subtile Betonung der Facetten (hellere Variante der Grundfarbe) | 0,35 |
| Concave Curvature `max(0, 1 − 2c)` | dunkle geometrische Übergänge (dunkle Variante) | 0,75 |
| Edge Wear | deutlich sichtbare, angeschlagene Kanten (hellere, aber klar gefärbte Variante) | 0,75 (bis 0.15: 0,9) |
| AO (Multiplizieren) | Tiefenwirkung zwischen den Modellbestandteilen | 0,8 |
| Edge Highlight (ab 0.16) | scharfe Kanten und Spitzen glänzen und leuchten (helle, gefärbte Variante) | Tönung 0,35, Glow 1 |
| Principled BSDF | Roughness 0,45; die Curvature ist nie mit *Normal* verbunden | – |

**Farbpalette:** Jede Figur bekommt eine zufällige Palette aus **einer
Farbfamilie** (ein Farbton, Grundfarbe, Facettenakzent, dunkle Übergänge und
Kantenfarbe als Varianten davon). Sie bleibt erhalten, bis du **New Palette**
(Farb-Symbol neben *Show* bzw. in der Live-Vorschau) klickst; dann werden Bake-
und Vorschau-Material sofort umgefärbt. Alle Farben und Stärken sind beschriftete
Knoten im Shader-Editor und lassen sich dort direkt ändern. Die gebackenen
Texturen ändern sich dadurch nicht.

![Look-Material in vier Paletten](docs/images/look_material.jpg)
*Hauptmann, Stylized, 1024 px, Sharp Curvature, vier zufällige Paletten.*

## Map-Einstellungen mit Live-Vorschau (neu in 0.14.0)

Im Panel *Baking* wählst du oben die Map: **AO**, **Curvature**, **Edge Wear**
oder **UVs**. Darunter stehen nur deren Einstellungen. Das Augen-Symbol
**Preview** zeigt die gewählte Map sofort auf dem Ergebnis, ein zweiter Klick
schaltet sie wieder aus. Solange die Vorschau an ist, wird sie kurz nach jeder
Änderung einer Einstellung dieser Map neu berechnet (0,4 s nach dem letzten
Schieben des Reglers).

* **Preview Size** 256, 512 (Standard) oder 1024 px. Breiten sind in
  Modellgröße angegeben: Welche Kanten eine Linie bekommen und wie breit
  Bänder sind, entspricht dem endgültigen Bake. Dünne Edge-Wear-Linien sind
  bei 256 px schmaler als ein Pixel und wirken dort blass und unscharf; für
  einen Eindruck der klaren Linien 512 oder 1024 px nehmen.
* **Show:** *On Base Color* (Grundfarbe mit den Maps wie in Unreal: AO
  multipliziert, Curvature hellt auf und dunkelt ab, Edge Wear in der *Wear
  Color*) oder *Map Only* (die Grauwerte selbst; bei Curvature wahlweise
  Signed, Convex Only, Concave Only).
* Gemessen am Hauptmann (Stylized, 5.000 Dreiecke): bei 256 px Edge Wear
  2,7 s, AO 1,2 s, Curvature Legacy 0,6 s, Sharp 1,7 s, Signed 3,5 s, Broad
  1,8 s; bei 512 px Edge Wear 3,5 s, AO 4,4 s, Sharp 2,8 s, Signed 5,8 s,
  Broad 3,7 s. Während der Berechnung reagiert Blender kurz nicht.
  Edge Wear und Signed/Broad Curvature sind dafür seit 0.14.0 deutlich
  schneller (Edge Wear unverändert Pixel für Pixel).

![Live-Vorschau](docs/images/live_preview.jpg)
*Hauptmann, Stylized. Von links: Vorschau „On Base Color“ (AO, Curvature,
Edge Wear, 256 px); Edge Wear „Map Only“ 256 px mit 15°; dieselbe mit 35° und
6 % Mindestlänge; dieselbe bei 1024 px.*
* Es werden keine Dateien geschrieben. Die Materialien werden nicht
  verändert, nur die Zuweisung getauscht; *Preview Off* stellt sie wieder her.
  *Bake Detail Maps* schaltet eine aktive Vorschau vorher aus.
* Hat das Ergebnis noch keine UVs, werden sie einmal mit der gewählten
  UV-Methode erzeugt. Im Tab **UVs** erzeugt *Create UVs Now* neue UVs mit den
  aktuellen UV-Einstellungen und aktualisiert eine aktive Vorschau.

## UV-Mapping und Signed Curvature (neu in 0.13.0)

Beides kam als **zusätzliche Optionen**. Seit 0.16.0 ist *Component-aware
Unwrap* (Preset *Large Components*) die Standard-UV-Methode und *Texture Size*
2048 der Standard (vorher Legacy xatlas und 1024). *Curvature Mode* bleibt
*Legacy*.

**UV Method** (Panel *Baking*, nur mit *Recreate UVs* oder ohne vorhandene UVs):

| Methode | Was sie macht |
|---|---|
| Legacy xatlas | wie bis 0.12 (Standard bis 0.15) |
| Optimized xatlas | xatlas-Inseln, danach werden kleine Inseln und schlecht platzierte Nähte zusammengelegt und mit Blenders *Minimum Stretch* neu abgewickelt |
| Component-aware Unwrap | wie Optimized, zusätzlich liegen Nähte bevorzugt an Bauteilgrenzen (Segmente, nur als Vorgabe) und an schlecht sichtbaren Stellen; ringförmige Teile wie Arme bekommen eine Längsnaht auf der verdeckten Seite |

Jede Zusammenlegung wird geprüft: keine Überlappung (exakter Dreieckstest),
kein umgeklapptes Dreieck, Verzerrung unter *Maximum UV Distortion*. Inseln,
die sich nicht gültig abwickeln lassen, werden geteilt, bis jedes Teil gültig
ist. Die 3D-Geometrie, die Normalen und deine Seam-Markierungen bleiben
unverändert. Presets: *Precise*, *Balanced*, *Large Components* (für die
einfarbigen Figuren gedacht). Messwerte und Bilder: [docs/UV_MAPPING.md](docs/UV_MAPPING.md).

**Curvature Mode**: *Signed*, *Sharp* und *Broad* berechnen eine echte,
vorzeichenbehaftete Krümmung des fertigen Low-Poly-Modells: 0,5 grau = eben,
weiß = konvex, schwarz = konkav, 16-Bit-PNG, linear (in Unreal sRGB
ausschalten). Gleicher Kantenwinkel ergibt auf jeder Figur denselben Grauwert
(keine Normierung pro Modell). Die Breite ist in Modellgröße angegeben und
hängt nicht von der Texturauflösung ab; an UV-Nähten sind die Werte auf beiden
Seiten gleich. Keine Zufallsvariation, keine Normal Map. In Unreal:
`Convex = max(0, 2·C − 1)`, `Concave = max(0, 1 − 2·C)`.
Die Vorschau (*Preview*: Signed / Convex Only / Concave Only / Material
Preview) tauscht nur die Materialzuweisung, *Bake Material* stellt sie wieder
her. Details: [docs/CURVATURE.md](docs/CURVATURE.md).

## Rebuild Topology (neu in 0.4.0)

![Hauptmann, ca. 5.000 Dreiecke: Original, Rebuild Topology, Smart Reduction](docs/images/hauptmann_rebuild_5000_wire.jpg)
*Links das Original, in der Mitte **Rebuild Topology** (5.266 Dreiecke), rechts Smart Reduction mit
gleicher Dreieckszahl. Rebuild erzeugt ein neues, gleichmäßiges Netz: ähnlich große, gut geformte
Dreiecke, dichter am Kopf und an stark gebogenen Stellen, Kanten entlang der Formlinien.*

![Kopf in Nahaufnahme](docs/images/hauptmann_rebuild_kopf_wire.jpg)
![Luchsspäher](docs/images/luchs_rebuild_5000_wire.jpg)

**So arbeitet der Modus**, Details in der [Architektur](docs/ARCHITEKTUR.md):

1. **Startnetz:** Smart Reduction auf das 1,5-Fache des Budgets.
2. **Formlinien finden:** Knicke, offene Ränder und nicht-manifold Kanten. Sie bleiben als Linien
   erhalten, Eckpunkte bleiben fest.
3. **Sechs Umbau-Runden:** lange Kanten teilen, kurze zusammenlegen (mit Fehlergrenze), Kanten drehen
   Richtung sechs Nachbarn pro Punkt, Punkte entspannen und dann **sicher aufs Original projizieren**.
   Sicher heißt: Ein Punkt wird nur auf eine Fläche gesetzt, deren Normale zu seiner passt. So landen
   Punkte eines dünnen Umhangs nicht auf der Rückseite.
4. **Feinanpassung** an Oberflächenproben des Originals, damit Knicke wieder scharf werden.

**Regler** (Bereich *Target Geometry*, nur in diesem Modus sichtbar):

| Regler | Wirkung |
|---|---|
| Adaptive Density | 0 = gleich große Dreiecke, 1 = deutlich kleinere Dreiecke an wichtigen und gebogenen Stellen |
| Remesh Iterations | Anzahl der Umbau-Runden (Standard 6) |
| Topology → Quads, Quad Method | *Joined Triangles*: Dreieckspaare werden zu Quads verbunden (quad-dominant). *QuadriFlow*: Blenders eingebauter Quad-Remesher, reine Quads |

**Gemessen** ([alle Werte](docs/REBUILD.md)) bei gleicher Dreieckszahl gegenüber Smart Reduction:

* **Regelmäßiger:** Dreiecksqualität 0,69–0,72 statt 0,65–0,67. 48–57 % der Punkte haben die ideale
  Valenz 6 statt 27–31 %.
* **Etwas ungenauer:** mittlere Abweichung (Chamfer) 1,2- bis 1,6-mal so groß (0,031–0,077 % statt
  0,023–0,055 %), Silhouetten-IoU 0,973–0,992 statt 0,983–0,996. Gleichmäßige Dreiecke können eine Form
  mit derselben Anzahl grundsätzlich nicht ganz so genau abbilden wie die gezielt gesetzten Dreiecke
  der Reduktion.
* **Dreieckszahl:** bis zu 16 % über dem Ziel (Luchs: 3.466 statt 3.000), weil Formlinien Punkte
  festhalten. Eine Warnung erscheint ab 15 % Abweichung.
* **Laufzeit:** 20–29 s statt 16–19 s.

**QuadriFlow bei deinen Figuren:** Die Quads selbst sind sehr gleichmäßig (Dreiecksqualität 0,79–0,82),
aber QuadriFlow verliert Formen. Beim Hauptmann wurde der Kopf zu einem Kegel, die größte Abweichung
lag bei 4,5–6,3 %. Das Add-on prüft das Ergebnis deshalb. Erfüllt es die Qualitätsschwellen nicht,
wird automatisch das adaptive Remesh mit verbundenen Quads verwendet und eine Warnung angezeigt.
QuadriFlow lehnt außerdem die Meshy-Originale direkt ab („needs to be manifold“), deshalb bekommt es
das reduzierte Startnetz.

## Stylized Low Poly (neu in 0.3.0)

![Hauptmann, 5.000 Dreiecke: Original, Stylized Low Poly, Smart Reduction](docs/images/hauptmann_stylized_5000.jpg)
*Hauptmann mit 5.000 Dreiecken, flach schattiert. Links das Original, in der Mitte
**Stylized Low Poly**, rechts Smart Reduction mit gleicher Dreieckszahl. Brustpanzer,
Umhang und Rock bestehen im Stylized-Modus aus großen ebenen Flächen mit klaren Kanten
statt aus vielen unregelmäßig geneigten Dreiecken.*

![Kopf in Nahaufnahme](docs/images/hauptmann_stylized_kopf.jpg)
![Luchsspäher, 5.000 Dreiecke](docs/images/luchs_stylized_5000.jpg)

**So arbeitet der Modus**, Details in der [Architektur](docs/ARCHITEKTUR.md):

1. **Kleine Details entfernen:** Ein kantenerhaltender Filter glättet Rauschen und
   Unebenheiten, die kleiner als *Minimum Feature Size* sind. Knicke bleiben scharf.
2. **Ebene Facetten erkennen:** Die Oberfläche wird in große, möglichst ebene Bereiche
   zerlegt (Variational Shape Approximation). Wichtige Bereiche wie Kopf, Silhouette
   und dünne Teile bekommen kleinere Facetten.
3. **Reduzieren entlang der Facetten:** Die Polygonreduktion richtet sich nach diesen
   Ebenen. Innerhalb einer Facette werden Punkte frei entfernt, an den Übergängen
   entstehen klare Kanten.
4. **Abflachen:** Die Facetten werden tatsächlich eben gemacht, mit begrenzter
   Verschiebung und ohne umklappende Flächen.

**Regler** (Bereich *Stylization*):

| Regler | Wirkung |
|---|---|
| Facet Strength | Größe der Facetten: 0 ≈ 2 Dreiecke je Facette, 1 ≈ 10 |
| Surface Flattening | Wie weit Punkte verschoben werden dürfen, um Facetten eben zu machen (bis 1 % der Modellgröße) |
| Small Detail Removal | Stärke des Detailfilters |
| Minimum Feature Size | Größe, unterhalb derer Strukturen als Detail gelten. **Größere Stofffalten verschwinden erst bei höherem Wert** (z. B. 2–3 %) |
| Minimum Silhouette Similarity (Quality Control) | Eigener Wert für diesen Modus, Standard 0,95, weil Facetten runde Umrisse absichtlich begradigen |

**Gemessen** ([alle Werte](docs/STYLIZED.md)): Bei gleicher Dreieckszahl liegen im
Stylized-Modus **56–77 %** der Oberfläche in ebenen Facetten aus mehreren Dreiecken.
Bei Smart Reduction und Decimate sind es 18–39 %. Dafür weicht die Form stärker vom
Original ab, das ist bei diesem Stil gewollt: Chamfer 0,09–0,19 % statt 0,02–0,07 %,
Silhouetten-IoU 0,956–0,988 statt 0,986–0,996. Die Laufzeit beträgt 23–28 s statt
14–16 s.

**Grenzen:**
* Feine Gesichtsdetails werden im Stylized-Modus stärker vereinfacht als bei Smart
  Reduction (siehe Nahaufnahme: die Nase wird flacher). Wer mehr Gesicht will, stellt
  *Head Priority* höher oder malt das Gesicht in der Importance Map rot.
* Einzelne Haarspitzen können verloren gehen.
* Beim Luchs auf 3.000 Dreiecke hat die Qualitätsschleife automatisch auf 5.466
  erhöht, um die Silhouettenschwelle einzuhalten.

## Funktionsstatus

| Anforderung | Status |
|---|---|
| Installierbares Add-on, N-Panel „SmartRetopo“, Tooltips zu allen Parametern | ✅ implementiert |
| Mesh-Analyse: Normalen, Diederwinkel, konvex/konkav, Krümmung (mehrskalig), Ränder, nicht-manifold Kanten, Inseln, dünne Geometrie, Flächengröße, Dichte, Silhouette aus 32 Richtungen | ✅ implementiert |
| Rauschrobuste Kantenerkennung (bilaterale Normalenfilterung, „Minimum Feature Size“) | ✅ implementiert |
| Importance Map 0…1 als Vertex Group `SR_Importance` und Farbattribut, per Weight Paint bearbeitbar | ✅ implementiert |
| Rauschfeste Importance Map für KI-Meshes: Kantenketten statt Einzelkanten, geglättete Außensilhouette, dünne Teile nur am Rand, relative Normierung | ✅ implementiert (0.2.0) |
| Kopf-Priorität (geometrische Regel: oberer Teil der Figur, abschaltbar) | ✅ implementiert (0.2.0). Keine echte Gesichtserkennung, die kommt mit Phase 6 |
| Gewichtete QEM-Reduktion mit Rand-Constraints (Kanten-Constraints ab „Sharp Edge Protection“ > 0,8), Schutz vor Flips, Löchern, nicht-manifold Ergebnissen, entarteten Dreiecken und Inselverlust | ✅ implementiert |
| Zielanzahl als Ziel, nicht als Zwang (Fehlergrenze, Begrenzung mit Meldung) | ✅ implementiert |
| Dreiecke oder Quads (Quads durch Zusammenfügen von Dreieckspaaren) | ✅ implementiert |
| Multi-View-Validierung (≥ 12 orthografische Ansichten): Silhouetten-IoU, Konturabweichung, Tiefe, Normalen, sichtbare Kanten, Chamfer, Hausdorff (approx.), 95%-Distanz, Topologiefehler | ✅ implementiert (eigentlich Phase 2) |
| Iterative Anpassung: Dreieckszahl wird schrittweise erhöht, bis die Schwellen erfüllt sind (begrenzte Iterationen) | ✅ implementiert (eigentlich Phase 2) |
| Vergleich mit Decimate bei identischer Dreieckszahl | ✅ implementiert |
| Presets (6 Stück, editierbar, eigene Werte speicherbar) | ✅ implementiert |
| Original wird nie überschrieben, Transform/Pivot/Parent/Collections bleiben erhalten, Undo | ✅ implementiert |
| Fortschrittsanzeige, Abbruch mit ESC, Fehler-Log (`SmartRetopo_Log`) | ✅ implementiert |
| FBX-Export | ✅ implementiert |
| **Rebuild Topology** (Phase 3): adaptives, kantenerhaltendes Remeshing (Split/Collapse/Flip/Relax), Dichte nach Importance Map und Krümmung, sichere Projektion aufs Original, Anpassung an die Originaloberfläche; Quads über zusammengefügte Dreiecke oder QuadriFlow | ✅ implementiert (0.4.0), siehe [Messwerte](docs/REBUILD.md) |
| **Stylized Low Poly** (Phase 4): Detailfilter (Falten, Unebenheiten), Erkennung ebener Facetten, facettenorientierte Reduktion, Abflachen der Facetten, Schutz wichtiger Bereiche | ✅ implementiert (0.3.0), siehe [Messwerte](docs/STYLIZED.md) |
| **Bake Detail Maps** (Phase 5): automatische UVs (xatlas, Seams an Bauteilen), AO, Curvature Map, Edge Wear Mask; 256–2048 px; PNG-Export; Vorschau-Material | ✅ implementiert (0.5.0), siehe [Messwerte](docs/BAKING.md). Getestet nur im Hintergrundmodus, nicht in der Blender-Oberfläche |
| **Segmente** (ohne KI): automatische Bauteile, Farbanzeige, Auswählen/Trennen/Zusammenführen/Neu/Schützen, Eigenschaften pro Segment, Mindestanzahl, fehlerausgleichendes Budget, keine Einschnürung an Grenzen, Bericht pro Segment | ✅ implementiert (0.7.0), siehe [Messwerte](docs/SEGMENTATION.md). Budget nur in Smart Reduction. Multi-View-Bildsegmentierung mit 2D→3D-Projektion ab 0.8.0 (Option, ohne messbaren Gewinn) |
| **Guided Retopology**: Draw, Loop, Contour, Strip, Mirror, Bridge, Fill, Relax (auch Pinsel), Grab, Project, Pin, Erase, Resample, Local Retopology, Guide-Typen, Werkzeugleiste mit Icons, eigener Reiter | ✅ implementiert (0.9.0/0.10.0); Mausbedienung nur ohne Fenster getestet |
| **Hybrid Retopology** und **Guide Constraints** in Smart Reduction / Rebuild (opt-in) | ✅ implementiert (0.10.0); Rebuild folgt Hard Constraints nur grob, Stylized nutzt keine Guides |
| **UV-Mapping** (0.13): Optimized xatlas, Component-aware Unwrap, Presets, UV-Qualitätsmetriken im Bericht | ✅ implementiert, siehe [Messwerte](docs/UV_MAPPING.md). Nur im Hintergrundmodus getestet; seit 0.16 Standard (Component-aware, Large Components) |
| **Signed Curvature** (0.13): Signed, Sharp, Broad, 16 Bit, Vorschau und Material-Vorschau | ✅ implementiert, siehe [Messwerte](docs/CURVATURE.md). Nur im Hintergrundmodus getestet; Standard bleibt Legacy |
| **Live-Vorschau der Maps** (0.14): Map-Tabs, Vorschau pro Map ein/aus, automatische Aktualisierung, Map Only / On Base Color, Create UVs Now | ✅ implementiert. Bedienung und automatische Aktualisierung im Hintergrundmodus getestet; der Timer und das Panel nicht in der Blender-Oberfläche angesehen |
| KI-Segmentierung (Phase 6) | ❌ nicht implementiert. Die Architektur ist vorbereitet (ein weiteres Signal in der Importance Map) |
| Vergleich mehrerer unterschiedlicher Parameter-Sätze (Phase 2) | ⚠️ teilweise: es werden mehrere Dreieckszahlen verglichen, nicht verschiedene Schutz-Gewichtungen |

**Minimum Feature Size** und **Sharp Edge Threshold** wirken in beiden
Modi. **Surface Flattening**, **Facet Strength** und **Small Detail Removal**
wirken nur im Modus *Stylized Low Poly*.

## Qualität: ehrlicher Vergleich mit Decimate

Alle Zahlen werden automatisch erzeugt, nichts ist von Hand eingetragen:
[`docs/BENCHMARK.md`](docs/BENCHMARK.md) (15 Testfälle) und
[`docs/BENCHMARK_KOPF.md`](docs/BENCHMARK_KOPF.md) (Kopfbereich).
Beide Verfahren werden immer bei **identischer Dreieckszahl** verglichen.

**Echte Meshy-Modelle** (Hauptmann 177k und Luchsspäher 163k Dreiecke,
jeweils auf 3.000 / 5.000 / 8.000 reduziert, also 6 Fälle):

* **Mittlere Abweichung (Chamfer) und 95%-Abweichung:** in allen 6 Fällen
  besser, um 7 % bis 17 %.
* **Kopfbereich:** in allen 6 Fällen 20 % bis 41 % weniger Abweichung, weil
  27 % bis 49 % mehr Dreiecke im Kopf landen.
* **Konturabweichung:** in allen 6 Fällen besser.
* **Silhouetten-IoU (schlechteste Ansicht):** in 3 Fällen besser, in 3 Fällen
  minimal schlechter (höchstens 0,0005).
* **Maximale Abweichung (Hausdorff):** in 3 von 6 Fällen schlechter. Das ist der
  Preis für mehr Detail an wichtigen Stellen: An unwichtigen Stellen (Umhang,
  Rockfalten) darf der Fehler größer werden.

![Signale der Importance Map](docs/images/hauptmann_signale.jpg)
*Analyse-Signale am Hauptmann, von links: Silhouette, scharfe Kanten,
Detail, offene Ränder, dünne Teile, Kopf-Priorität, kombinierte Importance
Map (Blau = darf stark reduziert werden, Rot = wichtig).*

**Synthetische Testmodelle** (9 Fälle): SmartRetopo ist deutlich besser beim
KI-artigen Testmodell (423k → 1.500: Hausdorff 0,67 % statt 1,11 %,
Konturabweichung 0,072 % statt 0,118 %). Ein verrauschter Würfel bleibt ein
Würfel. **Schwächen:** Bei vielen kleinen separaten Teilen (`multi_island`)
und bei der perfekten Kugel ist Decimate etwas besser.

**Insgesamt:** SmartRetopo ist bei 90 Metrik-Vergleichen besser, Decimate
bei 33, gleich bei 72.

**Laufzeit:** SmartRetopo ist reines Python, Decimate ist C-Code. Bei den
Meshy-Modellen (170k Dreiecke) braucht SmartRetopo 13 bis 18 s statt etwa 1 s
(13- bis 20-mal langsamer), bei 420k Dreiecken rund 50 s. In Sonderfällen ist
der Abstand deutlich größer (dünne Platte: 15 s statt 0,1 s).

**Noch nicht getestet:** Windows und macOS (der Code ist
plattformunabhängig, aber ungetestet) und Blender 5.3.2 selbst. Getestet
wurde mit 5.3.1, weil 5.3.2 noch nicht als Python-Modul verfügbar ist;
Patch-Versionen ändern die API nicht. Blender 4.2 bis 5.2 ist ebenfalls
ungetestet.

## Bekannte Einschränkungen

* **UV-Koordinaten und Texturen des Originals werden nicht übernommen.** Das
  Ergebnis hat zunächst keine UVs. *Bake Detail Maps* erzeugt neue UVs.
  Materialzuweisungen pro Fläche bleiben beim Optimieren erhalten. Beim Baken
  werden sie durch ein einzelnes Bake-Material ersetzt.
* Der FBX-Export bettet die gebackenen Texturen nicht ein. Die PNG-Dateien in
  Unreal separat importieren und im Material verbinden.
* Die Modifier des Originals werden als Eingabe verwendet („Use Modifiers“).
  Verändern sie die Vertexzahl, kann die Importance Map nicht als Vertex Group
  gespeichert und bemalt werden. Dann vorher die Modifier anwenden.
* Shape Keys, Rigging und Vertex-Farben des Originals werden nicht übertragen
  (für statische Figuren nicht nötig).

## Entwicklung

```bash
pip install bpy==5.3.1 pytest      # Blender als Python-Modul (Python 3.13)
python -m pytest tests/            # 64 Tests: Kernalgorithmen, Rebuild, Stylized, Baking, Installation, alle Operatoren, UI
python scripts/build_zip.py        # → dist/smart_retopo-<version>.zip
python scripts/benchmark.py        # → docs/BENCHMARK.md (ca. 20 Minuten, nimmt *.fbx im Hauptordner mit)
python scripts/head_eval.py        # → docs/BENCHMARK_KOPF.md
python scripts/stylized_eval.py    # → docs/STYLIZED.md (Stylized Low Poly, ca. 15 Minuten)
python scripts/rebuild_eval.py     # → docs/REBUILD.md (Rebuild Topology, ca. 20 Minuten)
python scripts/bake_eval.py        # → docs/BAKING.md (Baking, ca. 8 Minuten)
python scripts/segment_eval.py     # → docs/SEGMENTATION.md (Segmente, ca. 10 Minuten)
python scripts/regression_check.py compare tests/regression/baseline_v0.8.0.json /tmp/now.json --meshy
                                   # Regressionstest aller automatischen Workflows (ca. 4 Minuten)
python scripts/render_comparison.py ...   # Vergleichsbilder (Cycles, siehe Kopf der Datei)
```

Weitere Dokumentation:
[Architektur](docs/ARCHITEKTUR.md) ·
[Technische Analyse & Bibliotheken](docs/TECHNISCHE_ANALYSE.md) ·
[Benchmark](docs/BENCHMARK.md) ·
[Kopfbereich](docs/BENCHMARK_KOPF.md) ·
[Stylized Low Poly](docs/STYLIZED.md) ·
[Rebuild Topology](docs/REBUILD.md) ·
[Baking](docs/BAKING.md) ·
[Segmente – Messwerte](docs/SEGMENTATION.md) ·
[Guided Retopology](docs/GUIDED_RETOPOLOGY.md) ·
[Segmentierung – Plan](docs/SEGMENTIERUNG_PLAN.md)

Lizenz: GPL-3.0-or-later (erforderlich für Blender-Add-ons, die `bpy` verwenden).
