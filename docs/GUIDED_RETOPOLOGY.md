# Guided Retopology – Stand, Recherche und nächste Schritte

Stand: 16.12.2026, Version 0.10.0.

## 1. Grundsatz: bestehende Funktionen unverändert

* **Sicherung vor Beginn:** Branch `backup/v0.8.0-before-guided` (Stand 0.8.0)
  auf GitHub. Ein Git-Tag konnte über die Verbindung dieser Umgebung nicht
  hochgeladen werden; der Branch enthält denselben Commit.
* **Regressionstest:** `scripts/regression_check.py` installiert das Add-on wie
  ein Benutzer und führt alle automatischen Workflows mit festen Eingaben und
  Standardeinstellungen aus: Standardwerte und Presets, Analyze, Segment
  (mit/ohne Multi-View), Smart Reduction mit Qualitätskontrolle, mit Segmenten,
  Rebuild (Dreiecke/Quads), Stylized, Preview, Compare, Bake (UVs, alle vier
  Maps), FBX-Export – an einem Würfel, der Testfigur und dem Meshy-Hauptmann.
  Festgehalten werden Prüfsummen der Geometrie, Labels, UVs und Bildpixel
  sowie die Messwerte. Die Baseline `tests/regression/baseline_v0.8.0.json`
  ist von Lauf zu Lauf exakt reproduzierbar.
* **Ergebnis:** nach 0.9.0 (MVP), nach den neuen Werkzeugen und nach den
  freigegebenen Änderungen an bestehenden Kerndateien (0.10.0) jeweils
  **IDENTISCH** (keine einzige Abweichung).
* **Berührte bestehende Dateien in 0.9.0:** nur `smart_retopo/__init__.py`
  (drei Zeilen: Import und Registrierung des neuen Moduls) und die
  Versionsnummern.
* **Mit deiner Zustimmung in 0.10.0 erweitert** (nur zusätzliche, optionale
  Parameter; ohne Guides läuft exakt der bisherige Code):
  * `core/remeshing.py`: `remesh(..., guides=None)`;
  * `core/simplification.py`: `simplify(..., guide_edges=None)` und das Feld
    `guide_weight`;
  * `core/optimization_loop.py`: Feld `OptimizeSettings.guides = None`,
    Weitergabe an Smart Reduction und Rebuild, Feld `OptimizeResult.guides`;
  * `operators/optimize.py`: liest die Guide-Linien nur, wenn in „SR Guided“
    *Use Guides in Optimize Mesh* eingeschaltet ist (Standard: aus); Bericht
    um den Eintrag `guides` ergänzt.
  * Neu: `core/guides.py`.
* Guided Retopology hat eigene Einstellungen (`Scene.smart_retopo_guided`),
  einen eigenen Sidebar-Reiter **„SR Guided“** und arbeitet auf einem eigenen
  Zielobjekt `<Name>_Retopo`. Das High-Poly-Modell wird nie verändert.
  Neue Abhängigkeiten gibt es keine.

## 2. Drei Workflows

| Workflow | Stand |
|---|---|
| **Automatic Retopology** | unverändert im Reiter „SmartRetopo“ (Regressionstest identisch) |
| **Guided Retopology** | ✅ MVP im Reiter „SR Guided“ (siehe 3) |
| **Hybrid Retopology** | ✅ ab 0.10.0 (siehe 4) |

## 3. Umgesetzt (MVP)

| Werkzeug | Umsetzung | Getestet |
|---|---|---|
| **Surface Draw** (Draw) | Modaler Operator: Linke Maustaste zeichnet, jeder Mauspunkt wird per BVH-Strahl auf das High-Poly getroffen. Beim Loslassen: Glätten, Resampling (Vertex Count oder Zielkantenlänge, gleichmäßig oder krümmungsadaptiv), Projektion auf die Oberfläche (nächster Punkt, optional mit Abstand), Speichern als Vertices/Kanten im Zielobjekt. Gespeichert wird in 3D, die Linien bleiben bei Kamerabewegung richtig. Navigation (Mausrad, mittlere Maustaste) bleibt aktiv. | Verarbeitung: ja (automatisch). **Interaktives Zeichnen: nein** – braucht ein Blender-Fenster, das es hier nicht gibt |
| **Draw Loop** (Loop) | wie Draw, immer geschlossen | ja |
| Auto Connect | Strich-Enden verbinden sich mit vorhandenen Vertices innerhalb der Snap Distance; fast geschlossene Striche werden geschlossen | ja |
| **Loop Bridge** (Bridge) | Zwei gewählte Loops (oder offene Ketten) werden mit Quads verbunden. Richtung und Startvertex werden so gewählt, dass die Verbindungen am kürzesten sind (keine Verdrehung). Optional Zwischen-Loops (Rows), auf die Oberfläche projiziert. Ungleiche Vertexzahlen: kontrollierter Reißverschluss aus Quads und Dreiecken | ja (auch gedrehte/umgekehrte Loops) |
| **Smart Patch Fill** (Fill) | Geschlossener Loop mit gerader Vertexzahl: Aufteilung in vier Seiten an den schärfsten Ecken, sodass gegenüberliegende Seiten gleich lang sind, dann Quad-Gitter (Coons-Patch), innere Vertices projiziert und entspannt. **Varianten:** andere Eck-Aufteilungen über „Variant“ im Redo-Panel (F9), mit Vorschau durch Blenders Redo. Ungerade Vertexzahl: Dreiecke, zu Quads zusammengefasst, mit Hinweis | ja |
| **Relax** | Gleichmäßigere Verteilung, Vertices bleiben auf der Oberfläche, gepinnte Vertices und offene Ränder bleiben (Preserve Boundaries) | ja |
| **Project** | Gewählte (oder alle) Vertices auf die Oberfläche | ja |
| **Pin / Unpin** | Vertices fixieren (rote Punkte im Overlay) | ja |
| **Erase** | Gewählte Vertices mit Kanten/Flächen löschen | ja |
| **Resample** | Gewählte Ketten ohne Flächen neu verteilen und glätten | ja |
| **Guide Types** | Hard Constraint, Soft Constraint, Region Boundary, Density Guide als Kantenattribut, im Overlay farbig | Speichern ja; Overlay nicht (GPU) |
| **Undo** | Jede Aktion ist ein normaler Undo-Schritt; jeder gezeichnete Strich wird einzeln gespeichert | Undo im Hintergrundmodus nicht prüfbar |

## 4. Ab 0.10.0 zusätzlich

| Werkzeug | Umsetzung | Getestet |
|---|---|---|
| **Contour** | Strich quer über Arm, Bein, Finger oder Hals: Schnittebene aus Strichrichtung und Blickrichtung (wie RetopoFlow Contours), Querschnitt des High-Poly; das dem Strich nächste Stück wird zum Loop | ja (Zylinder: Radius exakt getroffen) |
| **Strip** | Quad-Streifen entlang des Strichs, *Strip Width*, *Quad Density* quer | ja |
| **Mirror Draw** | *Mirror Axis*: jeder Strich zusätzlich gespiegelt und auf die gegenüberliegende Oberfläche projiziert; liegt die Spiegelung weiter als die Snap Distance von der Oberfläche entfernt (asymmetrisches Modell), wird sie weggelassen und gemeldet | ja (auch asymmetrisch) |
| **Grab** | Werkzeug: Vertex unter der Maus entlang der Oberfläche ziehen, Nachbarn folgen mit weicher Abnahme (*Grab Radius*), gepinnte bleiben, Esc bricht ab | Abnahme ja; Ziehen mit der Maus nein (Fenster) |
| **Relax-Pinsel** | Werkzeug: über das Netz streichen, Punkte unter dem Pinsel werden gleichmäßiger und bleiben auf der Oberfläche | nein (Fenster) |
| **Werkzeugleiste** | SR Draw, SR Loop, SR Contour, SR Strip, SR Grab, SR Relax in Blenders linker Werkzeugleiste (T) im Edit Mode, mit Blenders eingebauten Werkzeug-Icons; im Panel große Buttons mit Icons | Registrierung ja; Bedienung nein (Fenster) |
| **Local Retopology** | Gewählte Flächen (Edit Mode) eines Zielobjekts *oder eines automatischen Ergebnisses* werden neu aufgebaut: ein Rand → Quad-Gitter, zwei Ränder → verbundene Ringe, sonst Dreiecke zu Quads zusammengefasst. Der Rand bleibt, alles andere bleibt unverändert, neue Punkte auf das High-Poly projiziert, Ausrichtung passend zu den Nachbarflächen | ja: keine Löcher, keine nicht-manifolden Kanten, Geometrie außerhalb unverändert |
| **Guide Constraints** | *Use Guides in Optimize Mesh* (Standard aus): Hard Constraints und Region Boundaries werden als Kantenzug ins Netz eingebettet (nächste Punkte auf die Linie, kürzester Kantenweg dazwischen). Smart Reduction: Collapses an der Linie nur entlang der Linie, Enden bleiben, Constraint-Ebenen. Rebuild: Linie als Feature-Linie, Enden als Ecken. Soft Constraints richten nur das Startnetz aus. Density Guides skalieren Dichte bzw. Wichtigkeit nahe der Linie | ja, mit Messung (unten) |
| **Hybrid Retopology** | Manuelle Flächen bleiben exakt erhalten; die von ihnen bedeckten Teile des Originals werden entfernt, der Rest läuft durch die bestehende Smart Reduction (Einstellungen des SmartRetopo-Reiters, Ziel *Hybrid Triangles*), dann werden die Ränder mit Übergangsflächen verbunden und die Qualität gemessen | ja: geschlossen (0 offene, 0 nicht-manifolde Kanten), manuelle Punkte unverändert, IoU 0,973 an der Testfigur |

**Gemessen (Testfigur, 1.500 Dreiecke, eine harte Linie um den Rumpf):**

| Verfahren | mittlerer Abstand Linie → nächste Kante | größter Abstand |
|---|---|---|
| Smart Reduction ohne Guide | 0,0151 | 0,0527 |
| Smart Reduction mit Guide | **0,0026** | **0,0076** |
| Rebuild ohne Guide | 0,0192 | 0,0512 |
| Rebuild mit Guide | 0,0142 | 0,0411 |

(Einheiten des Modells; Diagonale der Testfigur etwa 4,1, d. h. 0,0026 ≈ 0,06 % der Modellgröße.) **Smart Reduction folgt Hard
Constraints eng; Rebuild Topology nur grob**, weil der Neuaufbau die
Linienpunkte danach wieder auf die Oberfläche projiziert und anpasst. Eine
Garantie, dass jede Linie exakt als Kante erhalten bleibt, gibt es in Rebuild
nicht. Stylized Low Poly nutzt keine Guides (Hinweis im Bericht).

**Hybrid – Grenze:** Der Übergang zwischen manuellem und automatischem Teil
besteht aus vielen schmalen Dreiecken (an der Testfigur 300 Übergangsflächen
für zwei Ränder), weil der Rand des automatischen Teils fein gezackt bleibt.
Das Ergebnis ist geschlossen, der Übergang aber nicht schön; *Local
Retopology* auf dem Übergangsring kann ihn nachträglich aufräumen.

## 5. Recherche der Referenzprojekte

| Projekt | Lizenz | Ergebnis |
|---|---|---|
| [RetopoFlow](https://github.com/CGCookie/retopoflow) (3.4.11, Blender ≥ 4.2) | Code GPL-3 (kompatibel), Icons/Assets proprietär | Werkzeuge Contours, PolyStrips, Strokes, Patches, Loops, Relax, Tweak. Hängt an einem eigenen großen UI- und Mesh-Framework (CookieCutter, `rfcontext`), daher nicht sinnvoll herauslösbar. Übernommen wurden Ideen: Patch-Formen nach Eckenzahl mit gleich langen Gegenseiten, ausgerichtetes Verbinden von Loops. |
| Bsurfaces (`mesh_bsurfaces.py`, GitHub-Spiegel der Blender-Add-ons, 1.8.2) | GPL-2.0-or-later (kompatibel) | Erzeugt Flächen aus Grease-Pencil-/Annotation-Strichen über Kurven. Baut auf der Grease-Pencil-API auf, die sich mit Blender 4.3 grundlegend geändert hat. Nicht übernommen. |
| Grimtopo (extensions.blender.org) | – | Von hier nicht abrufbar (Seite durch die Netzwerkregeln dieser Umgebung gesperrt). Nicht geprüft. |
| QuadSketch (Superhive Market) | kommerziell | Nicht abrufbar und nicht frei; nicht verwendet. |

Der gesamte Code von Guided Retopology ist neu geschrieben
(`smart_retopo/guided/`).

## 6. Offen

* Das interaktive Arbeiten mit der Maus (Zeichnen, Grab, Relax-Pinsel,
  Overlay-Farben, Werkzeugleiste) braucht ein Blender-Fenster und ist hier
  nicht getestet. Die Verarbeitung dahinter ist getestet.
* Guide Constraints in Rebuild Topology folgen der Linie nur grob (siehe 4).
* Der Übergang im Hybrid-Modus ist geschlossen, aber kleinteilig.
* Undo konnte im Hintergrundmodus nicht geprüft werden.
