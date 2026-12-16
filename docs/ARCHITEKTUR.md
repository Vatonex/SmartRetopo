# Architektur

```
smart_retopo/                     ← Inhalt des installierbaren ZIP
├── __init__.py                   Registrierung (bl_info für Altinstallation)
├── blender_manifest.toml         Extension-Manifest (Blender ≥ 4.2)
├── properties.py                 Alle UI-Parameter (Scene.smart_retopo)
├── preferences.py                Add-on-Einstellungen (Debug-Logging)
├── presets_io.py                 Presets laden/anwenden/speichern
├── presets/presets.json          Mitgelieferte Presets
├── ui/
│   ├── panels.py                 N-Sidebar „SmartRetopo“ (Unterpanels)
│   └── tooltips.py               Alle Tooltip-Texte an einer Stelle
├── operators/
│   ├── common.py                 Modaler Job-Runner, Einstellungs-Mapping, Ergebnisobjekt
│   ├── analyze.py                Analyze Mesh / Show / Paint Importance Map
│   ├── optimize.py               Optimize Mesh / Generate Preview
│   ├── compare.py                Compare With Original (+ Decimate-Referenz)
│   ├── bake.py                   Bake Detail Maps
│   ├── segments.py               Segment Mesh, Anzeige, Auswahl, Zusammenführen, Trennen, Neu, Entfernen
│   ├── export.py                 Export FBX
│   ├── presets.py                Preset speichern/zurücksetzen
│   └── report.py                 Textbericht „SmartRetopo_Report“
├── core/                         ← Geometrie-Algorithmen, nur NumPy (+ mathutils für BVH)
│   ├── mesh_data.py              TriMesh: Topologie, Kanten, Inseln, Normalen
│   ├── feature_detection.py      Bilaterale Normalenfilterung, Diederwinkel, Feature-Kanten
│   ├── curvature.py              Mehrskalige Krümmung, markante Formen (Spitzen, Hörner)
│   ├── silhouette.py             Silhouetten-Relevanz aus 32 Blickrichtungen
│   ├── thin_geometry.py          Dicke per BVH-Raycast
│   ├── importance_map.py         Kombination der Signale → Wichtigkeit 0…1
│   ├── mesh_analysis.py          Ablauf der Analyse, Mesh-Statistik
│   ├── simplification.py         Gewichtete QEM-Edge-Collapse-Reduktion (optional mit Facetten-Ebenen)
│   ├── stylization.py            Stylized Low Poly: Detailfilter, VSA-Facetten, Abflachen, Facetten-Statistik
│   ├── remeshing.py              Rebuild Topology: adaptives, kantenerhaltendes Remeshing
│   ├── projection.py             Sichere Projektion aufs Original, Anpassung an Oberflächenproben
│   ├── validation.py             Qualitätsmetriken (Multi-View + Oberfläche)
│   ├── segmentation.py           Bauteil-Segmentierung (Grenzhinweise, Übersegmentierung, Zusammenführen)
│   ├── multiview.py              Mehrfachansichten: Bildsegmentierung ohne KI, 2D→3D-Projektion, Grenz-Stimmen
│   ├── guides.py                 Guide-Linien einbetten, Dichtefaktor, Messung der Einhaltung
│   ├── segment_budget.py         Mindestanzahl, fehlerausgleichendes Budget, Abweichung pro Segment
│   ├── uv_charts.py              UV-Aufteilung in ebene Scheiben („Planar Charts“), UV-Statistik
│   ├── bake_maps.py              Curvature/Edge Wear: Kantenraster im UV-Raum, Krümmung des Originals
│   └── optimization_loop.py      Analyse → Reduktion → Validierung → ggf. mehr Dreiecke
├── guided/                       Guided Retopology (eigenes Modul, eigener Reiter „SR Guided“)
│   ├── core.py                   Striche, Oberflächenprojektion, Loop Bridge, Patch Fill, Relax (NumPy + BVH)
│   ├── target.py                 Zielobjekt <Name>_Retopo, BMesh-Helfer, Guide-Typen, Pins
│   ├── operators.py              Start, Surface Draw (modal), Bridge, Fill, Relax, Project, Pin, Erase …
│   ├── hybrid.py                 Hybrid: bedeckte Flächen, Rest automatisch, Ränder verbinden
│   ├── tools.py                  Werkzeugleiste (WorkSpaceTools mit Blender-Icons)
│   ├── draw.py                   GPU-Overlay (Strich, Guide-Farben, Pins)
│   ├── properties.py             eigene Einstellungen (Scene.smart_retopo_guided)
│   └── ui.py                     Panels im Reiter „SR Guided“
├── wheels/                       xatlas-Wheels (MIT) für Windows/macOS/Linux, Python 3.11 und 3.13
├── backends/
│   ├── blender_backend.py        bpy ↔ NumPy, Decimate-Referenz, Quads, Shading
│   ├── quadriflow_backend.py     Blenders eingebautes QuadriFlow (reine Quads)
│   └── bake_backend.py           UVs, Cycles-Bakes (Normal, AO, Emission), Bilder, Bake-Material
└── utils/logging.py              Konsole + Textblock „SmartRetopo_Log“

tests/                            pytest (läuft mit dem bpy-Modul oder in Blender)
scripts/build_zip.py              baut dist/smart_retopo-<version>.zip
scripts/benchmark.py              Vergleich mit Decimate → docs/BENCHMARK.md
scripts/stylized_eval.py          Stylized Low Poly vs. Smart Reduction vs. Decimate → docs/STYLIZED.md
scripts/rebuild_eval.py           Rebuild Topology vs. QuadriFlow vs. Smart Reduction vs. Decimate → docs/REBUILD.md
scripts/bake_eval.py              Bake-Zeiten und UV-Statistik → docs/BAKING.md
scripts/regression_check.py       Regressionstest aller automatischen Workflows (Baseline in tests/regression/)
scripts/segment_eval.py           Segmentierung, Reduktion mit/ohne Segmente → docs/SEGMENTATION.md
```

Abweichungen vom vorgeschlagenen Aufbau: `meshoptimizer_backend.py` existiert
nicht (meshoptimizer bräuchte einen C++-Compiler beim Anwender, siehe
Technische Analyse). Leere Platzhalterdateien wurden bewusst vermieden. `presets_io.py` und
`operators/report.py` sind hinzugekommen.

## Datenfluss

```
Blender-Objekt ──(foreach_get, loop_triangles)──► TriMesh (NumPy, Objektraum)
        │                                              │
        │                    mesh_analysis.analyze ◄───┘
        │                      ├ feature_detection  (Kantenstärke je Kante, nur lange Kantenketten)
        │                      ├ curvature          (markante kleine Formen je Vertex)
        │                      ├ silhouette         (Außenumriss-Relevanz, geglättet)
        │                      ├ thin_geometry      (Dicke je Vertex, wirksam nur am Rand dünner Teile)
        │                      └ importance_map     → relativ normiert + Kopf-Priorität
        │                                              │
        │       (optional: von Hand gemalte Vertex Group „SR_Importance“)
        │                                              ▼
        │                    simplification.simplify (gewichtete QEM)
        │                      + Snapshots bei größeren Dreieckszahlen
        │                                              ▼
        │                    validation.compare  (je Kandidat, kleinster zuerst)
        │                                              ▼
        └──────────────── neues Objekt „<Name>_SR“ (gleiche Transform/Parent/Collections)
```

* **Original wird nie verändert.** Gelesen wird über `foreach_get`. Geschrieben
  werden nur die Vertex Group `SR_Importance` und das Farbattribut
  `SR_Importance_Color` (bei „Analyze Mesh“, damit man die Karte malen kann).
* **Alle Algorithmen sind Generatoren**, die `(Fortschritt, Meldung)` liefern.
  Der modale Operator führt sie in Zeitscheiben von 80 ms aus. Dadurch bleibt
  die Oberfläche bedienbar, ein Fortschrittsbalken ist sichtbar, und ESC bricht
  ohne Änderungen ab. In Skripten und im Hintergrundmodus läuft derselbe
  Generator synchron.
* **Erweiterbarkeit für KI (Phase 6):** Ein semantisches Modell muss nur ein
  weiteres Signal pro Vertex (0…1) liefern, z. B. „Gesicht“ oder „Hand“.
  `importance_map.combine` nimmt beliebige benannte Signale entgegen. Die
  Reduktion selbst bleibt unverändert.

## Gewichtete QEM im Detail (`core/simplification.py`)

1. Jede Fläche liefert eine Ebenen-Quadrik mit Gewicht `area^γ` (γ = 0,5).
   Dazu kommen Constraint-Ebenen entlang offener Ränder und, nur wenn
   „Sharp Edge Protection“ über 0,8 steht, entlang von Feature-Kanten
   (nach Garland & Heckbert). Auf den Meshy-Modellen haben Kanten-Constraints
   die Qualität messbar verschlechtert; scharfe Kanten werden dort über die
   Importance Map geschützt.
2. Die Quadrik jedes Vertex wird mit `1 + Stärke × Wichtigkeit` skaliert.
   Wichtige Bereiche werden zuletzt vereinfacht und behalten ihre Lage.
3. Optimale Position: Lösung des 3×3-Systems (leicht regularisiert zur
   Kantenmitte, damit auch flache Bereiche und Kanten eindeutig sind).
   Die Endpunkte sind Alternativen, das Minimum gewinnt.
4. Vor jedem Collapse werden geprüft: Link-Bedingung (bleibt 2-manifold),
   Normalen-Flip, entartete Dreiecke, Einschnürung von Rändern, nicht-manifold
   Kanten, Inselschutz und Fehlergrenze. Collapses, die neue Splitterdreiecke
   erzeugen, werden hinter alle sauberen Collapses zurückgestellt.
5. Abgelehnte Kanten werden erneut geprüft, sobald sich ihre Umgebung ändert.
   Sonst bleiben am Ende nur „schlechte“ Collapses übrig.
6. Das Ziel ist ein Optimierungsziel: Ist kein gültiger Collapse unter der
   Fehlergrenze mehr möglich, endet die Reduktion früher, mit Meldung.

## Stylized Low Poly (`core/stylization.py`, `optimization_loop.optimize_stylized`)

Ziel ist ein bewusst kantiges Objekt: große ebene Flächen, die an klaren
Kanten aufeinandertreffen. „Shade Flat“ auf einem reduzierten Mesh reicht
dafür nicht, weil dann jedes unregelmäßige Dreieck seine eigene Richtung
zeigt. Der Modus macht die Geometrie selbst stückweise eben.

```
Original ─► Analyse (Importance Map, wie Smart Reduction)
        ─► 1. Detailfilter        bilaterale Normalenfilterung + normalengeführte
                                  Vertex-Verschiebung (Sun et al. 2007). Falten und
                                  Unebenheiten < Minimum Feature Size verschwinden,
                                  Knicke bleiben. Wichtige Bereiche werden weniger
                                  verschoben.
        ─► 2. Vor-Reduktion       gewichtete QEM auf ≥ 20.000 Dreiecke
                                  (3 × größter Kandidat der Qualitätsschleife)
        ─► 3. Facetten finden     Variational Shape Approximation (Cohen-Steiner,
                                  Alliez & Desbrun 2004, L2,1-Normalenmetrik) mit
                                  Teleportation. Anzahl ≈ Ziel / (2 + 8 · Facet Strength).
                                  Wichtige Bereiche erhalten kleinere Facetten,
                                  jede Insel mindestens 4.
        ─► 4. Facetten-Reduktion  QEM bis zum Ziel; die Ebene jedes Dreiecks wird
                                  durch die Ebene seiner Facette ersetzt (gemischt,
                                  vgl. Salinas, Lafarge & Alliez 2015). Innen kostet
                                  ein Collapse nichts, Ecken landen auf den
                                  Schnittlinien der Facetten.
        ─► 5. Abflachen           je Kandidat: Facetten-Label pro Dreieck (BVH),
                                  fast parallele Nachbarfacetten zusammenfassen,
                                  dann abwechselnd Ebenen einpassen und Vertices
                                  auf Ebene/Kante/Ecke setzen (begrenzte Verschiebung,
                                  Ränder fest, umklappende Flächen zurückgesetzt).
        ─► Validierung gegen das Original (wie Smart Reduction)
```

* Die Abweichung des Detailfilters allein wird gemessen. Liegt ihr
  95-%-Wert über der eingestellten Schwelle, wird die Flächenschwelle auf
  das 1,25-Fache davon angehoben und das als Warnung gemeldet.
* `facet_statistics` misst den Look tatsächlich: benachbarte Dreiecke mit
  weniger als 2° Normalenunterschied bilden eine flache Facette.
* Das Ergebnis trägt das Flächenattribut `SR_Facet` (Facetten-ID).

## Rebuild Topology (`core/remeshing.py`, `core/projection.py`, `optimization_loop.optimize_rebuild`)

Erzeugt ein neues, regelmäßiges Netz statt das vorhandene nur zu reduzieren.

```
Original ─► Analyse (Importance Map)
        ─► Startnetz: Smart Reduction auf 1,5 × Budget (wenige tausend Dreiecke statt 177.000)
        ─► Kantenlinien: Diederwinkel > Sharp Edge Threshold, kurze Rauschketten entfernt,
                         dazu offene Ränder und nicht-manifold Kanten; Ecken bleiben fest
        ─► 6 × (Botsch & Kobbelt 2004, erweitert):
              Zielkantenlänge L(v) = c / sqrt(Dichte), Dichte aus Importance Map und Krümmung,
              c so gewählt, dass das Dreiecksbudget passt (mit Rückkopplung)
              1. Kanten > 4/3 L teilen
              2. Kanten < 4/5 L zusammenlegen: Link-Bedingung, keine umklappenden Flächen,
                 keine neuen langen Kanten, QEM-Fehlergrenze (0,05 · L), Inseln und Linien geschützt
              3. Kanten drehen Richtung Valenz 6 (Rand 4), nur auf fast ebenen Stellen (< 15°)
              4. tangential entspannen (Kantenpunkte gleiten nur entlang ihrer Linie)
              5. auf das Original projizieren (SurfaceProjector)
        ─► Anpassung: QEM-Platzierung gegen Oberflächenproben des Originals (3 Runden)
        ─► Validierung; bei Bedarf größeres Budget (Qualitätsschleife)
```

**Sichere Projektion** (`SurfaceProjector`): Ein Oberflächenpunkt wird nur
übernommen, wenn er näher als die erlaubte Distanz liegt und die Normale
des getroffenen Dreiecks zur Punktnormale passt (gleiche Seite). Sonst
werden Strahlen entlang ± Normale geschossen. Ohne passenden Treffer
bleibt der Punkt auf seiner letzten Oberflächenposition und wird als
Projektionsfehler gezählt und gemeldet. So landen Punkte eines dünnen
Umhangs nicht auf der Rückseite und Finger nicht auf dem Nachbarfinger.

**Quads:** *Joined Triangles* fügt Dreieckspaare zusammen (behält die
adaptive Dichte). *QuadriFlow* nutzt Blenders eingebautes QuadriFlow auf
einem Startnetz mit 3 × Budget (mindestens 20.000 Dreiecke) und projiziert
das Ergebnis aufs Original. QuadriFlow verweigert die Meshy-Originale
direkt („needs to be manifold“), das reduzierte Startnetz nimmt es an.
QuadriFlow verteilt Quads gleichmäßig und folgt der Importance Map nicht.


## Baking (`backends/bake_backend.py`, `core/bake_maps.py`, `core/uv_charts.py`)

Ablauf von **Bake Detail Maps** (`operators/bake.py`, als Fortschritts-Generator):

1. **UVs** (nur wenn keine vorhanden oder „Recreate UVs“): neue UV-Map `SR_UV`.
   * *xatlas* (Standard ab 0.6.0): Die Schleifendreiecke des Ergebnisses gehen an
     `xatlas.Atlas` (Paket `xatlas` 0.0.11, als Wheel im Manifest eingetragen;
     Blender installiert beim Einrichten der Extension das passende Wheel).
     Packen mit `resolution` = Texturgröße, Padding ≈ 4 px pro 1024, `bruteForce`.
     Die UVs werden pro Schleife zurückgeschrieben. Fehlt das Paket, nimmt das
     Add-on Smart UV Project und meldet es.
   * *Smart UV Project*: `bpy.ops.uv.smart_project`.
   * *Planar Charts*: VSA-Segmentierung (aus `stylization.py`) in etwa
     `Dreiecke / 60` Bereiche. Jeder Bereich wird halbiert (BFS von den zwei
     entferntesten Flächen aus), bis er eine Scheibe ist (Euler-Charakteristik
     V − E + F = 1) und höchstens 5 % seiner Fläche mehr als 70° von der
     mittleren Normale abweicht. Die Bereichsgrenzen werden vorübergehend als
     Nähte markiert, dann `bpy.ops.uv.unwrap(method="CONFORMAL")`. Die
     ursprünglichen Naht-Markierungen werden danach wiederhergestellt.
   * Danach `bpy.ops.uv.pack_islands` mit Drehung, Form „Concave“ und einem
     Abstand von etwa 4 Texeln. Gemessen werden genutzte Fläche, Inselzahl,
     Texeldichte-Streuung und gespiegelte Dreiecke (pro Insel gezählt, weil eine
     ganz gespiegelte Insel zulässig ist).
2. **High-Poly-Seite:** eine temporäre Kopie des (ausgewerteten) Originals,
   gleiche Weltmatrix. Das Original selbst wird nie angefasst.
3. **Cycles-Bakes** `bpy.ops.object.bake(use_selected_to_active=True)`:
   Normal (Tangent Space, `normal_g = NEG_Y` für DirectX), AO, bei der Quelle
   „Original Surface“ zusätzlich Emission eines Farbattributs (R = Krümmung,
   G = Edge Wear). Ray-Abstand und AO-Distanz sind relativ zur Modellgröße.
   Während der Bakes (`_RenderState`) werden andere Objekte der Szene aus dem
   Rendering genommen, das Low-Poly wirft keinen Schatten und keine indirekten
   Strahlen (sonst verdunkelt es das AO), danach wird alles wiederhergestellt
   (Engine, Samples, Welt, Sichtbarkeiten).
4. **Kanten-Maps aus dem Ergebnis** (Standard, `bake_maps.rasterize_edge_maps`):
   Kanten mit Diederwinkel ab „Wear Edge Angle“ (Standard 40°), die in einem
   zusammenhängenden Kantenzug gleichen Vorzeichens von mindestens „Wear Min
   Length“ liegen (Union-Find über die Kanten), erhalten eine Stärke (+ konvex,
   − konkav, voll ab 30° darüber). Für jedes Dreieck werden die Texel in UV
   gerastert, auf 3D zurückgerechnet und ihr Abstand zu den Kanten an den drei
   Eckpunkten bestimmt. Ein Smoothstep-Abfall über „Wear Width“ ergibt Edge
   Wear (nur konvex) und Curvature (0,5 ± Stärke). Danach wird um den
   Bake-Rand in leere Texel erweitert.
5. Bilder als 8-Bit-PNG (Non-Color) speichern, Material `SR_Bake_<Name>` mit
   Bildknoten, Normal-Map-Knoten (bei DirectX wird G für die Vorschau in
   Blender zurückgespiegelt) und AO × Grundfarbe.

Der Job-Runner schließt beim Abbruch (ESC) den Generator. Dadurch läuft das
`finally` des Bakes, und das temporäre Objekt wird entfernt. Ein einzelner
Cycles-Bake ist nicht unterbrechbar.

## Segmente (`core/segmentation.py`, `core/segment_budget.py`, `operators/segments.py`)

**Speicherung:** Flächen-Attribut `SR_Segment` (INT, ein Wert pro Polygon),
Farbattribut `SR_Segment_Color` (Ecken, eine Farbe pro Segment) und die Liste
`Object.sr_segments` (Name, Art, Schutz, Detail- und Stilisierungsfaktor,
Mindestanzahl, maximale Abweichung, gemessene Werte). Das Mesh wird nicht
zerlegt. Alles ist Objektdaten, Undo funktioniert daher normal.

**Segment Mesh** (ohne KI):

1. Analyse wie bei *Analyze Mesh* (gefilterte Normalen, Dicke).
2. Bei dichten Netzen (> 30.000 Dreiecke) ein **Zwischennetz** mit 20.000
   Dreiecken (Blenders Decimate, ca. 1 s). Gemessen: Auf den 177.000 Dreiecken
   der Meshy-Figur sind die Winkel zwischen benachbarten Dreiecken so klein,
   dass keine Falte als Grenze erkannt wird (Ergebnis: 1 Segment).
3. **Grenzstärke** pro Flächenpaar: konkave Falte (Minima-Regel, volle Stärke
   ab 60°), Dickensprung |log SDF_a − log SDF_b|, Normalenwechsel (schwach),
   UV-Naht (schwach, nur ohne Zwischennetz direkt; sonst im Nachschärfen).
   Getrennte Komponenten haben keine Nachbarschaft und bleiben getrennt.
4. **Übersegmentierung** nach Felzenszwalb & Huttenlocher auf dem Flächengraph,
   danach **Zusammenführen** benachbarter Regionen nach mittlerer Grenzstärke
   (kleine Regionen zuerst) bis zur gewünschten Segmentzahl. Kleine Reste
   gehen an den besten Nachbarn, winzige Einzelteile an das nächste Segment.
   Lose Splitter ohne Nachbarn zählen nicht zur gewünschten Segmentzahl
   (vorher verdrängten sie echte Bauteile: ein Flügel der Testfigur landete
   im Rumpf).
5. **Übertragung** aufs volle Netz (nächste Fläche per BVH), dann
   **Nachschärfen**: Flächen an Grenzen übernehmen das Label mit der stärksten
   gewichteten Nachbarschaft; über konkave Falten und UV-Nähte zählt ein
   Nachbar weniger, die Grenzen rutschen dorthin. Abgetrennte Splitter
   werden dem Nachbarn zugeschlagen.
6. **Eigenschaften** je Segment aus Importance Map, Silhouette, Kanten,
   Krümmung; **Art** per Regeln (Kopf: kompaktes Segment mit der meisten
   Fläche im Kopfbereich; Waffe: lang (Achsenverhältnis > 4), dünn (Median der
   Dicke < 4,5 % der Modellgröße); Stoff: großflächig, dünn;
   Gliedmaße: länglich; Accessoire: sehr klein). Nur Vorschläge.

**Mehrfachansichten** (`core/multiview.py`, Option „Multi-view Boundaries“):
16 orthografische Ansichten des Zwischennetzes per BVH-Strahl (192 px, mit
Flächen-ID, Tiefe und Normale pro Pixel). Jedes Bild wird ohne KI segmentiert:
Pixel werden an Tiefensprüngen (> 3 Pixelgrößen) und Knicken (> 35°) getrennt,
der Rest bildet zusammenhängende Regionen (Label-Propagation mit
Zeigersprüngen). Jeder Flächenmittelpunkt wird in jede Ansicht projiziert und
übernimmt dort die Region, wenn die Tiefe passt (2D→3D). Benachbarte Flächen,
die in einer Ansicht in verschiedenen Regionen liegen, bekommen eine
Trenn-Stimme; der Anteil trennender Ansichten geht als Grenzhinweis in die
Fusion ein. `region_images` ist austauschbar: Jede andere 2D-Segmentierung
(auch ein neuronales Netz), die pro Pixel eine Region liefert, kann die
gleiche Projektion nutzen. Gemessen an der Testfigur mit bekannten Bauteilen
brachte der Hinweis keinen klaren Gewinn; er ist deshalb standardmäßig aus.

**Trennen** läuft ebenfalls über das Zwischennetz (nur das aktive Segment wird
neu aufgeteilt), **Zusammenführen** und **Auswahl → neues Segment** arbeiten
direkt auf den Labels. Eigenschaften wandern mit (größte Überlappung).

**Reduktion mit Segmenten (Smart Reduction):**

* Die Importance Map wird pro Segment mit dem Detailfaktor skaliert, geschützte
  Segmente erhalten +0,5.
* In der QEM trägt jede Fläche ihr Segment. Ein Collapse wird abgelehnt, wenn
  ein Segment unter seine Mindestanzahl fiele, oder wenn eine Kante innerhalb
  eines Segments zwei Grenzpunkte verbindet (das würde das Segment
  einschnüren). Constraint-Ebenen an Segmentgrenzen sind abschaltbar und
  standardmäßig aus: gemessen am Hauptmann (5.000 Dreiecke) erhöhten sie den
  Chamfer-Abstand um 7 % (Gewicht 0,5) bzw. 11 % (Gewicht 2).
* **Zweiter Durchlauf** (Standard an): Nach dem ersten Durchlauf wird die
  95-%-Abweichung jedes Segments gemessen. Das Budget wird neu verteilt:
  Budget_i ∝ Dreiecke_i · (Abweichung_i / Mittel) · Detailfaktor_i
  (× 1,5 wenn geschützt), mindestens die Mindestanzahl. Der zweite Durchlauf
  hält jedes Segment bei mindestens 90 % seines Budgets.
* Das Ergebnis bekommt die Segmente zurück (über die Herkunft jeder Fläche) und
  einen Bericht mit Budget, Dreiecken und Abweichung pro Segment.

Stylized Low Poly nutzt den Stilisierungsfaktor (Schutz pro Vertex:
1 − (1 − Schutz) · Faktor). Rebuild Topology überträgt die Segmente nur aufs
Ergebnis und misst sie; Budgets pro Segment gibt es dort noch nicht.
