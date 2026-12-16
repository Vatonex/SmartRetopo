# Guided Retopology – Stand, Recherche und nächste Schritte

Stand: 16.12.2026, Version 0.9.0 (MVP).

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
* **Ergebnis nach der Implementierung: IDENTISCH** (keine einzige Abweichung).
* **Berührte bestehende Dateien:** nur `smart_retopo/__init__.py`
  (drei hinzugefügte Zeilen: Import und Registrierung des neuen Moduls,
  Versionsnummer) und `blender_manifest.toml` (Versionsnummer). Kein
  bestehender Algorithmus, keine Einstellung, kein Panel wurde geändert.
* Guided Retopology hat eigene Einstellungen (`Scene.smart_retopo_guided`),
  einen eigenen Sidebar-Reiter **„SR Guided“** und arbeitet auf einem eigenen
  Zielobjekt `<Name>_Retopo`. Das High-Poly-Modell wird nie verändert.
  Neue Abhängigkeiten gibt es keine.

## 2. Drei Workflows

| Workflow | Stand |
|---|---|
| **Automatic Retopology** | unverändert im Reiter „SmartRetopo“ (Regressionstest identisch) |
| **Guided Retopology** | ✅ MVP im Reiter „SR Guided“ (siehe 3) |
| **Hybrid Retopology** | ❌ noch nicht umgesetzt; braucht Änderungen an bestehenden Komponenten, siehe 6 |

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

**Grab:** Blenders eigenes Verschieben (G), danach *Project*. Ein eigenes
Grab-Werkzeug gibt es nicht.

**Hinweis zu den Guide-Typen:** Sie werden gespeichert und angezeigt, haben
aber **noch keine Wirkung** auf die automatische Retopologie (siehe 6).

## 4. Nicht umgesetzt

Contour Loop, Draw Strip, Mirror Draw, ein eigenes Grab-Werkzeug,
Guide-based Automatic Retopology (Constraints), Local Retopology,
Hybrid Retopology. Das Panel nennt die fehlenden Werkzeuge ausdrücklich als
„not implemented yet“.

## 5. Recherche der Referenzprojekte

| Projekt | Lizenz | Ergebnis |
|---|---|---|
| [RetopoFlow](https://github.com/CGCookie/retopoflow) (3.4.11, Blender ≥ 4.2) | Code GPL-3 (kompatibel), Icons/Assets proprietär | Werkzeuge Contours, PolyStrips, Strokes, Patches, Loops, Relax, Tweak. Hängt an einem eigenen großen UI- und Mesh-Framework (CookieCutter, `rfcontext`), daher nicht sinnvoll herauslösbar. Übernommen wurden Ideen: Patch-Formen nach Eckenzahl mit gleich langen Gegenseiten, ausgerichtetes Verbinden von Loops. |
| Bsurfaces (`mesh_bsurfaces.py`, GitHub-Spiegel der Blender-Add-ons, 1.8.2) | GPL-2.0-or-later (kompatibel) | Erzeugt Flächen aus Grease-Pencil-/Annotation-Strichen über Kurven. Baut auf der Grease-Pencil-API auf, die sich mit Blender 4.3 grundlegend geändert hat. Nicht übernommen. |
| Grimtopo (extensions.blender.org) | – | Von hier nicht abrufbar (Seite durch die Netzwerkregeln dieser Umgebung gesperrt). Nicht geprüft. |
| QuadSketch (Superhive Market) | kommerziell | Nicht abrufbar und nicht frei; nicht verwendet. |

Der gesamte Code von Guided Retopology ist neu geschrieben
(`smart_retopo/guided/`).

## 6. Nächste Schritte – brauchen deine Zustimmung

Ohne Änderung bestehender Komponenten möglich (nur neue Dateien im Modul
`guided`):

* **Contour Loop, Draw Strip, Mirror Draw, Grab-Werkzeug.**
* **Local Retopology:** einen gewählten Bereich eines Zielobjekts oder eines
  automatischen Ergebnisses neu aufbauen; die bestehenden Algorithmen
  (`core/remeshing.py`) würden dafür nur *aufgerufen*, nicht geändert. Rand
  bleibt erhalten und wird angeschlossen.

Nur **mit Änderung bestehender Komponenten** möglich:

* **Guide Constraints in der automatischen Retopologie** und **Hybrid**
  (bestätigte manuelle Topologie bei späteren automatischen Läufen schützen):
  Dafür müssten `core/remeshing.py` (Rebuild Topology) und
  `core/simplification.py` (Smart Reduction) **zusätzliche, optionale
  Parameter** bekommen: Hard Constraints als feste Kantenzüge, Soft
  Constraints als Ausrichtung, Density Guides als Faktor im Dichtefeld,
  geschützte Flächen. Ohne Guides wären diese Parameter leer, und der
  Regressionstest müsste weiterhin **identisch** melden. Garantiert erhalten
  würden Hard Constraints nur dort, wo der Algorithmus es nachweislich kann;
  das würde gemessen und ehrlich dokumentiert.
