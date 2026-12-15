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
│   ├── validation.py             Qualitätsmetriken (Multi-View + Oberfläche)
│   └── optimization_loop.py      Analyse → Reduktion → Validierung → ggf. mehr Dreiecke
├── backends/
│   └── blender_backend.py        bpy ↔ NumPy, Decimate-Referenz, Quads, Shading
└── utils/logging.py              Konsole + Textblock „SmartRetopo_Log“

tests/                            pytest (läuft mit dem bpy-Modul oder in Blender)
scripts/build_zip.py              baut dist/smart_retopo-<version>.zip
scripts/benchmark.py              Vergleich mit Decimate → docs/BENCHMARK.md
scripts/stylized_eval.py          Stylized Low Poly vs. Smart Reduction vs. Decimate → docs/STYLIZED.md
```

Abweichungen vom vorgeschlagenen Aufbau: `remeshing.py`,
`projection.py`, `meshoptimizer_backend.py`, `quadriflow_backend.py` und
`bake.py` existieren noch nicht. Sie gehören zu späteren Phasen, und leere
Platzhalterdateien sollten bewusst vermieden werden. `presets_io.py` und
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

