# Segmentierung – technische Analyse und Integrationsplan

Stand: 15.12.2026. Ursprünglich ein **Plan**. Umsetzungsstand ab Version 0.8.0:

| Schritt | Stand |
|---|---|
| A – xatlas, Textur-Verbesserungen | ✅ umgesetzt (0.6.0) |
| B – Datenmodell, Grenzsignale, Fusion | ✅ umgesetzt (0.7.0): Komponenten, UV-Nähte (Hinweis), konkave Falten, Dicke (SDF), Normalenwechsel. Statt eines gespeicherten Hierarchie-Baums wird beim Trennen das Segment neu aufgeteilt |
| C – Oberfläche | ✅ umgesetzt (0.7.0): Attribut, Farben, Liste, Auswahl, Zusammenführen, Trennen, Auswahl → neues Segment, Schutz, Eigenschaften |
| D – Budget pro Segment | ✅ umgesetzt (0.7.0) für Smart Reduction, mit einer Änderung gegenüber dem Plan (siehe unten); Stylized: Stilisierungsfaktor; Rebuild: nur Übertragung und Messung |
| E – Multi-View ohne KI, semantische Regeln | ✅ umgesetzt (0.8.0): Bildsegmentierung aus 16 Ansichten ohne KI, 2D-zu-3D-Projektion, Grenz-Stimmen als Option (gemessen ohne klaren Gewinn, daher standardmäßig aus); Regeln für Kopf, Waffe, Stoff, Gliedmaße, Accessoire |
| F – neuronale Backends | ❌ nicht umgesetzt (AMD-GPU, Lizenzen; siehe Abschnitt 2) |

**Änderung gegenüber 4.5:** Ein Budget nach Fläche × Komplexität × Relevanz
verschlechterte die Messwerte (Hauptmann, 5.000 Dreiecke: Chamfer 0,0405 statt
0,0353 %, Kopf ungenauer, weil der großflächige Umhang zu viele Dreiecke bekam).
Umgesetzt ist deshalb ein **fehlerausgleichendes** Budget: ein erster
Durchlauf, Messung der Abweichung pro Segment, ein zweiter Durchlauf mit mehr
Dreiecken für ungenaue Segmente. Constraint-Ebenen an Segmentgrenzen sind aus
demselben Grund standardmäßig aus. Messwerte: [SEGMENTATION.md](SEGMENTATION.md).

---

## 1. Ausgangslage in SmartRetopo 0.5.0

Was bereits existiert und von der Segmentierung genutzt werden kann:

| Baustein | Datei | Nutzen für die Segmentierung |
|---|---|---|
| `TriMesh` mit Kanten, Flächen-Nachbarschaft, Inseln | `core/mesh_data.py` | Connected Components, Graph über Flächen |
| Rauschgefilterte Normalen, Diederwinkel, konvex/konkav | `core/feature_detection.py` | Grenzen an konkaven Falzen (Minima-Regel) |
| Mehrskalige Krümmung | `core/curvature.py` | Krümmungsbasierte Grenzen |
| Dicke per BVH-Strahl (`local_thickness`) | `core/thin_geometry.py` | entspricht der *Shape Diameter Function* (SDF), dem klassischen Merkmal für Bauteile (Arm ≠ Rumpf) |
| Silhouetten-Relevanz aus 32 Richtungen | `core/silhouette.py` | Segment-Eigenschaft „Silhouettenrelevanz“ |
| Importance Map 0…1 | `core/importance_map.py` | Segment-Eigenschaft „geometrische Relevanz“ |
| VSA-Facetten (Normalen-Region-Growing) | `core/stylization.py` | Normal-based Region Growing ist schon da |
| Multi-View-Raycasts mit Flächen-ID pro Pixel | `core/validation.py` | Grundlage für 2D-zu-3D-Projektion von Bildmasken |
| Gewichtete QEM mit `source_vertex`-Zuordnung | `core/simplification.py` | Segment-Budgets und Übertragung der Labels aufs Ergebnis |
| UV-Charts, UV-Statistik | `core/uv_charts.py`, `backends/bake_backend.py` | UV-Inseln/Nähte lesen |

Die Reduktion arbeitet heute **pro Vertex** (Importance Map). Es gibt noch kein
Konzept „Bauteil“, kein Budget pro Bauteil und keine Bauteil-Oberfläche in Blender.

**Gemessen an den beiden Meshy-Modellen im Repository:**

* Beide sind **ein einziges, geschlossenes Netz** (1 Insel, 0 Randkanten,
  0 nicht-manifold Kanten). Connected Component Analysis liefert dort genau
  ein Segment. Schwert, Umhang und Körper hängen zusammen.
* Beide haben **keine UV-Koordinaten und kein Material** (FBX ohne Textur
  exportiert). UV-Inseln und UV-Nähte sind bei diesen Modellen keine
  Informationsquelle. Bei anderen Meshy-Exporten mit Textur sind sie es.

Die Segmentierung muss also vor allem aus der **Form** kommen.

---

## 2. Untersuchte Projekte

Alle fünf Repositories wurden geklont und gelesen (README, Lizenz, Abhängigkeiten,
Quellcode). **Ausgeführt** wurde nur xatlas. PartField und P3-SAM konnten hier
nicht ausgeführt werden: Diese Umgebung hat keine GPU und keinen Zugriff auf
Hugging Face (Modellgewichte). Die Hardware-Angaben unten stammen daher aus
Code und Dokumentation, nicht aus eigener Messung.

### 2.1 Übersicht

| Projekt | Was es ist | Lizenz | Einsatz in SmartRetopo |
|---|---|---|---|
| [RobLe3/cc-blender-skill](https://github.com/RobLe3/cc-blender-skill) | Anleitungspaket („Skills“) für KI-Agenten, die Blender per MCP steuern. Teil-Segmentierung nur für **2D-Referenzbilder** (OpenCV-Konturen, Watershed) | MIT | **Keine Bibliothek zum Einbinden.** Übernommen werden Ideen: Seed-Manifest für manuelle Teile, „Ambiguity Report“ statt stiller Fehlentscheidung |
| [jpcy/xatlas](https://github.com/jpcy/xatlas) | C++-Bibliothek für UV-Charts und Packing | MIT | **Ja**, als UV-Backend (verbessert die Texturen, siehe 2.4) |
| [mworchel/xatlas-python](https://github.com/mworchel/xatlas-python) | Python-Bindings, `pip install xatlas` 0.0.11 | MIT | **Ja.** Fertige Wheels für Python 3.11 und 3.13 auf Windows, macOS (Intel/ARM) und Linux. Kann als Wheel im Add-on mitgeliefert werden (Blender-Extensions unterstützen `wheels` im Manifest) |
| [nv-tlabs/PartField](https://github.com/nv-tlabs/PartField) | Neuronales Feature-Feld (ICCV 2025), Teile per Clustering, liefert eine **Hierarchie** | **NVIDIA License: nur nicht-kommerziell** (Forschung/Lehre), gilt auch für die Gewichte | nur optionales externes Backend für nicht-kommerzielle Nutzung |
| [Tencent-Hunyuan/Hunyuan3D-Part](https://github.com/Tencent-Hunyuan/Hunyuan3D-Part) (P3-SAM) | Native 3D-Teilsegmentierung mit Punkt-Prompts, trainiert auf 3,7 Mio. Modellen | **Tencent Community License: gilt nicht in der EU, in Großbritannien und Südkorea** | in der EU **nicht lizenziert nutzbar**, siehe 2.3 |

### 2.2 PartField im Detail

* **Software:** Python 3.10, PyTorch 2.4, CUDA 12.4, Lightning, torch-scatter,
  pymeshlab, mesh2sdf, tetgen, open3d u. a.
* **GPU-Bindung im Code:** `partfield_inference.py` startet mit
  `accelerator="gpu"`; im Modellcode stehen feste `.cuda()`-Aufrufe und
  Halbgenauigkeit (`float16`). Es gibt keine eigenen CUDA-Kernel; torch-scatter
  gibt es auch für die CPU.
* **CPU-Inferenz:** nur nach Code-Anpassungen (Gerät, fp16 → fp32) möglich.
  Geschwindigkeit unbekannt.
* **AMD-GPU:** nur über PyTorch-ROCm denkbar (vor allem Linux). Nicht getestet,
  vom Projekt nicht unterstützt.
* **Windows:** nicht dokumentiert. Die vielen geometrischen Abhängigkeiten machen
  die Installation aufwendig.
* **Eignung für KI-Fantasyfiguren:** Das README zeigt Beispiele mit
  KI-generierten Meshes (Trellis) und empfiehlt dafür Vorverarbeitung oder
  KMeans. Die Teil-Hierarchie (Baum statt fester Zahl) passt sehr gut zum
  gewünschten Zusammenführen/Trennen.
* **Hindernis:** Die Lizenz erlaubt nur nicht-kommerzielle Nutzung. Für Figuren
  in einem verkauften Spiel ist PartField damit ausgeschlossen, auch wenn das
  Endprodukt nur die reduzierten Meshes enthält. Ob die Lizenz die Nutzung von
  *Ausgaben* in kommerziellen Produkten abdeckt, ist eine Rechtsfrage. Ich werte
  sie vorsichtig als „nein“.

### 2.3 P3-SAM (Hunyuan3D-Part) im Detail

* **Software:** Python 3.10, PyTorch 2.4 + CUDA 12.1, **Sonata** (Meta,
  Point Transformer V3) als Merkmals-Netz, spconv, torch-scatter, optional
  FlashAttention, dazu eine **eigene CUDA-Erweiterung** (`utils/chamfer3D/*.cu`),
  die mit `nvcc` kompiliert werden muss. Der Demo-Code ruft durchgehend
  `.cuda()` auf.
* **Hardware:** praktisch nur **NVIDIA-GPU mit CUDA**. CPU und AMD würden
  Änderungen am Code und eine CPU-Variante der Chamfer-Erweiterung brauchen.
  Windows: nicht dokumentiert; spconv und die CUDA-Erweiterung sind dort
  erfahrungsgemäß schwer zu bauen.
* **Lizenz (entscheidend):** Die Tencent Hunyuan 3D-Part Community License
  „DOES NOT APPLY IN THE EUROPEAN UNION, UNITED KINGDOM AND SOUTH KOREA“, und
  Nutzung *sowie Ausgaben* außerhalb des Gebiets sind ausdrücklich nicht
  lizenziert (§ 1 l, § 5 c). Dazu kommen Auflagen ab 1 Mio. monatlich aktiven
  Nutzern und ein Verbot, Ausgaben zum Training anderer Modelle zu verwenden.
* **Zusätzlich:** Die Sonata-Gewichte, die P3-SAM beim Start lädt, stehen unter
  **CC-BY-NC 4.0** (nicht-kommerziell).
* **Eignung für KI-Fantasyfiguren:** laut Paper robust gegenüber beliebigen
  Meshes, interaktive Punkt-Prompts wären ideal für „hier klicken → Teil“.
  Technisch die stärkste Option, rechtlich für Nutzer in der EU nicht verwendbar.

### 2.4 xatlas – gemessen

UV-Erzeugung auf denselben 5.000-Dreiecks-Ergebnissen des Hauptmanns (1024 px):

| Verfahren | UV-Inseln | genutzte Fläche | Texeldichte p5/p95 | Dreiecke gespiegelt innerhalb ihrer Insel | Zeit |
|---|---|---|---|---|---|
| Smart UV Project (aktueller Standard) | 599 / 523 | 63 % | 0,78 / 1,13–1,16 | 0 | ca. 1 s |
| Planar Charts (eigene, 0.5.0) | 358 / 323 | 57–58 % | 0,56–0,73 / 1,18–1,22 | noch nicht korrekt gemessen* | ca. 2 s |
| **xatlas** | **277 / 304** | 57–58 % | **0,79–0,86 / 1,13–1,17** | **0** | **0,2 s** |

(Werte: Smart Reduction / Stylized.)

\* Beim Test ist mir ein Fehler in der eigenen Kennzahl „gespiegelte Dreiecke“
aufgefallen: Sie zählte gegen die Mehrheit des *gesamten* Layouts. Wird eine
ganze Insel gespiegelt abgelegt (bei xatlas üblich und für Normal Maps
unproblematisch), zählt sie fälschlich als Fehler. Die Kennzahl muss pro Insel
gemessen werden. Die Werte für *Planar Charts* in `docs/BAKING.md` werden damit
neu gemessen.

**Folgerung:** xatlas halbiert die Zahl der Nähte gegenüber Smart UV Project,
ohne Verzerrung oder überlappende Dreiecke. Das ist der wirksamste Einzelschritt
gegen „unschöne Texturen“ und lizenzrechtlich unproblematisch.

### 2.5 Lizenzrechtlich saubere Alternative für die neuronale Stufe

* **SAM 2** (Meta, [facebookresearch/sam2](https://github.com/facebookresearch/sam2)):
  Code **und Gewichte Apache 2.0**, also kommerziell nutzbar. Segmentiert
  **2D-Bilder** per Klick/Box. Die optionale CUDA-Erweiterung darf laut README
  fehlen. Läuft grundsätzlich auch auf der CPU (langsamer, nicht gemessen).
* Einsatz als **Multi-View Image Segmentation**: Das Modell wird aus 12–24
  Ansichten gerendert, SAM 2 segmentiert jedes Bild, und über die Flächen-ID
  jedes Pixels (die SmartRetopo für die Validierung schon berechnet) werden die
  Masken auf die Flächen zurückprojiziert und zusammengeführt. Das ist das
  Verfahren hinter SAMPart3D/SAMesh, mit einem kommerziell nutzbaren Modell.
* SAM 2 liefert **Masken ohne Namen**. „Gesicht“, „Hand“, „Waffe“ kommen dann aus
  geometrischen Regeln (Abschnitt 4.4) oder aus der Benennung durch dich.

---

## 3. Prototyp ohne KI (gemessen)

Um die Machbarkeit zu prüfen, habe ich außerhalb des Add-ons ein kurzes
Skript gebaut. Verfahren: konkave Falze (Minima-Regel) und Sprünge der Dicke
(SDF) als Grenzkosten, Übersegmentierung nach Felzenszwalb, dann
schrittweises Zusammenführen bis 16 Segmente. Gerechnet auf einem
20.000-Dreiecks-Zwischennetz.

![Prototyp Hauptmann](images/segment_prototype_dorfwachen_hauptmann.jpg)
![Prototyp Luchs](images/segment_prototype_luchsspaeher.jpg)

* **Zeit:** 0,3–0,4 s für die Segmentierung (plus ca. 15 s für das Zwischennetz,
  das die Optimierung ohnehin erzeugt).
* **Gut getrennt:** Hauptmann: Schwert, beide Handschuhe, Stiefel, Brustpanzer,
  Umhang, Rock. Luchs: Kopf mit Kapuze, Schal, Oberkörper, Arme, Rock,
  Schwanz, Dolch.
* **Fehler:** Beim Luchs landen beide Beine in einem Segment, beim Hauptmann
  Kopf und Schulterumhang. Die Größenverteilung ist unausgewogen (ein Segment
  mit 27–36 % der Fläche).
* **Bewertung:** Ohne KI ist eine brauchbare *geometrische* Zerlegung möglich.
  Sie muss aber per Hand korrigierbar sein, und „Gesicht“ als eigenes Segment
  erkennt sie nicht zuverlässig, weil das Gesicht keine konkave Grenze hat.

---

## 4. Zielarchitektur

### 4.1 Datenmodell

Neues Paket `smart_retopo/core/segmentation/`:

```
segmentation/
├── model.py         Segment, Segmentation (Face-Labels + Eigenschaften + Hierarchie)
├── graph.py         Flächengraph, Grenzkosten, Felzenszwalb, hierarchisches Zusammenführen
├── signals.py       Komponenten, UV-Inseln/-Nähte, Krümmung, konkave Falze, SDF, Normalen-Regionen
├── multiview.py     Ansichten rendern (Face-ID-Puffer), 2D-Masken → Flächen-Stimmen
├── semantics.py     Regeln: Kopf, Waffe/Stab, Umhang/Stoff, Gliedmaßen, Accessoires
├── properties.py    Segment-Eigenschaften aus Importance, Silhouette, Kanten
├── budget.py        Verteilung des Dreiecksbudgets
└── backends/        optionale neuronale Backends (siehe 4.6)
```

Ein **Segment** hat:

| Feld | Herkunft | Wirkung |
|---|---|---|
| `id`, `name`, `kind` (z. B. head/weapon/cloth/limb/body/accessory/unknown) | automatisch, editierbar | Anzeige, Presets je Art |
| `faces` (Face-Labels), `vertices` (abgeleitet) | Segmentierung | Zuordnung |
| `relevance` 0…1 | Mittel der Importance Map, gewichtet | Budget |
| `silhouette` 0…1 | Silhouetten-Signal | Budget, Schwellen der Validierung |
| `edge_protection` 0…1 | Dichte der Feature-Kanten | Kanten-Constraints in der QEM |
| `min_tris` | aus Fläche, Komplexität und Art | Untergrenze im Budget |
| `max_deviation` (% der Modellgröße) | aus Relevanz | Fehlergrenze pro Segment |
| `detail_factor` 0…2 | Standard 1, editierbar | Skaliert die Importance im Segment |
| `stylize_factor` 0…2 | Standard 1, editierbar | Facettengröße/Abflachen im Stylized-Modus |
| `protected` | manuell | Segment wird nur minimal reduziert |
| `source` | z. B. „geometry“, „multiview“, „manual“ | Nachvollziehbarkeit |

Die Segmentierung ist eine **logische Zuordnung** von Flächen. Das Mesh wird
nicht in Objekte zerlegt.

### 4.2 Kombination der Verfahren (Fusion)

Alle Verfahren liefern **Hinweise auf Grenzen** zwischen benachbarten Flächen,
keine fertigen Segmente. Für jede Kante zwischen zwei Flächen entsteht eine
Grenzstärke:

```
Grenze(e) = w_konkav · Konkavität(e)          Minima-Regel
          + w_sdf    · |log SDF_a − log SDF_b|  Dickensprung (Arm ↔ Rumpf)
          + w_krümm  · Krümmungssprung
          + w_normal · Normalenwechsel          (aus VSA-Regionen)
          + w_komp   · [verschiedene Komponenten]   (harte Grenze)
          + w_uvnaht · [UV-Naht]                (schwach, nur Hinweis)
          + w_view   · Anteil der Ansichten, in denen die 2D-Masken hier wechseln
          + w_nn     · Labelwechsel eines neuronalen Backends (falls vorhanden)
```

Danach: Übersegmentierung (Felzenszwalb, wie im Prototyp) → **hierarchisches
Zusammenführen** zu einem Baum. Ein Regler „Segment-Detail“ wählt die Ebene
im Baum. Der Baum macht Trennen und Zusammenführen später billig.

**UV-Inseln** gehen bewusst nur als schwacher Grenzhinweis ein, nicht als
Segmente. Ein Künstler-UV-Layout schneidet oft quer durch Bauteile, und
KI-Texturen haben häufig Hunderte kleiner Inseln.

### 4.3 Multi-View ohne KI

Auch ohne neuronales Netz lassen sich die Ansichten nutzen: In jeder Ansicht
werden Tiefen- und Normalensprünge in 2D erkannt (Kanten im Bild, wie sie die
Validierung schon berechnet). Was in vielen Ansichten als Bildkante erscheint,
ist eine stabile Teilgrenze, zum Beispiel ein Schwert vor dem Körper. Die
Projektion zurück aufs Mesh läuft über die vorhandenen Flächen-ID-Puffer. Mit
SAM 2 als Backend wird dieser Schritt durch echte Bildsegmentierung ersetzt.

### 4.4 Semantische Regeln (ohne KI)

Als **Vorschläge**, immer editierbar:

* **Kopf:** Segment im obersten Bereich, das den bisherigen Kopfbereich
  (`head_region`) überwiegend enthält. Ein eigenes Segment „Gesicht“ erkennt das
  Verfahren nicht zuverlässig (keine konkave Grenze). Lösung: Kopf als Ganzes
  schützen, Gesicht per Hand aus dem Kopf trennen.
* **Waffe/Stab:** langgestreckt (PCA-Hauptachse ≫ Querschnitt), dünn (kleine SDF),
  oft über die Körpersilhouette hinaus.
* **Stoff/Umhang:** großflächig und dünn (beidseitig kleine SDF), wenig Kanten.
* **Gliedmaßen:** schlauchförmig, Dicke entlang der Achse etwa konstant.
* **Accessoires:** klein, kompakt, oft eigene Komponente.

### 4.5 Budget und Reduktion pro Segment

1. **Verteilung:** Anteil_i ∝ Fläche_i^α · Komplexität_i · (1 + k · Relevanz_i) ·
   Detailfaktor_i, mindestens `min_tris_i`, geschützte Segmente mit festem
   Aufschlag. Die Summe ist das globale Ziel. Komplexität = Krümmungsenergie
   des Segments (bereits berechenbar). Reicht das globale Ziel nicht für alle
   Untergrenzen, wird das gemeldet und das Ziel erhöht (wie heute bei der
   Qualitätsschleife).
2. **Reduktion:** weiterhin **eine** gewichtete QEM über das ganze Netz, damit
   keine Risse entstehen können. Neu:
   * Jede Fläche trägt ihr Segment. Ein Collapse wird abgelehnt, wenn das
     Segment dadurch unter sein Budget fiele.
   * Importance und Fehlergrenze werden pro Segment skaliert
     (`detail_factor`, `max_deviation`).
3. **Übergänge:**
   * Kanten zwischen zwei Segmenten bekommen schwache Constraint-Ebenen (wie
     heute Feature-Kanten). Die Grenze bleibt dadurch erhalten und wandert nicht.
   * Ein Collapse über eine Segmentgrenze ist nur *entlang* der Grenze erlaubt.
   * Da alles ein Netz bleibt, sind Löcher und Risse ausgeschlossen. Sichtbare
     Nähte vermeidet die Schattierung: Segmentgrenzen werden nicht automatisch
     als Sharp Edges markiert.
4. **Übertragung aufs Ergebnis:** über `source_vertex` und Flächenmehrheit. Das
   Ergebnis bekommt dasselbe `SR_Segment`-Attribut.
5. **Validierung:** zusätzlich Chamfer/Hausdorff **pro Segment**. Fällt ein
   Segment durch, bekommt *dieses* Segment mehr Budget, nicht das ganze Modell.
6. **Stylized/Rebuild:** `stylize_factor` skaliert Facettenzahl und
   Abflach-Grenze pro Segment. Im Rebuild-Modus fließt das Budget in das
   Dichtefeld ein.

### 4.6 Neuronale Backends (optional)

* **Nicht in Blenders Python installieren.** PyTorch + CUDA + spconv in
  Blenders Python ist fehleranfällig und versionsabhängig. Stattdessen läuft
  jedes Backend als **eigener Prozess** in einer eigenen Python-Umgebung, die du
  in den Add-on-Einstellungen angibst. Austausch über Dateien (Mesh als `.ply`
  rein, Labels/Features als `.npz` raus).
* Schnittstelle: `available()`, `license_notice()`, `segment(mesh) → Face-Labels
  oder Merkmale`. Ein Backend liefert nur einen weiteren Grenzhinweis für die
  Fusion (4.2). Fällt es aus, läuft alles ohne KI weiter.
* **Vorgeschlagene Reihenfolge:**
  1. **SAM 2** (Apache 2.0) für Multi-View, CPU-fähig, kommerziell nutzbar.
  2. **PartField** nur mit ausdrücklichem Lizenzhinweis „nicht-kommerziell“.
  3. **P3-SAM:** Adapter nur, wenn du außerhalb von EU/UK/Südkorea arbeitest.
     Sonst nicht.

### 4.7 Blender-Oberfläche

* **Face-Attribut `SR_Segment`** (INT) auf dem Original und dem Ergebnis, dazu
  ein Farbattribut `SR_Segment_Color` (Farbe pro Segment, gut unterscheidbare
  Palette). Anzeige im Viewport per *Solid → Attribute*, wie die Importance
  Map heute.
* Neues Unterpanel **„Segments“**:
  * **Segment Mesh** (mit Regler „Segment-Detail“, Quellen an/aus);
  * Liste der Segmente (Name, Art, Farbe, Dreiecksbudget, Schutz-Schalter);
    Eigenschaften des gewählten Segments direkt editierbar;
  * **Select** (wählt die Flächen im Edit Mode);
  * **Merge Selected** (Segmente der gewählten Flächen zusammenführen);
  * **Split** (gewähltes Segment eine Ebene tiefer im Baum trennen) und
    **Assign Selection** (gewählte Flächen als neues Segment);
  * **Protect** und **Reset**.
* Gespeichert wird alles am Objekt (Attribut + JSON-Eigenschaft). Undo
  funktioniert dadurch mit Blenders eigener Undo-Funktion.

---

## 5. Texturen (dein Hinweis „noch etwas unschön“)

Unabhängig von der Segmentierung, mit messbarem Nutzen:

1. **xatlas als Standard-UV-Verfahren**, mitgeliefert als Wheel. Halb so viele
   Nähte wie bisher, keine Überlappungen (Abschnitt 2.4).
2. **Kennzahl „gespiegelte Dreiecke“ korrigieren** (pro Insel) und
   `docs/BAKING.md` neu messen.
3. Je nach deiner Antwort, was unschön aussieht:
   * **Nähte/Kanten in der Normal Map:** Normal Map mit Cage aus dem geglätteten
     Low-Poly backen und weniger Nähte (xatlas).
   * **Rauschen im AO:** mehr Samples als Standard und Entrauschen
     (Cycles-Denoiser beim Bake), oder AO-Werte aus Vertex-AO mitteln.
   * **Abgehackte Edge-Wear-Linien:** nur Kanten mit Mindestlänge oder entlang
     zusammenhängender Kantenketten verwenden (die Kettenlogik gibt es schon in
     `feature_detection.py`), Linienbreite an die Texelgröße koppeln.
   * **Treppenstufen:** 16-Bit-PNG für Normal und Curvature.
4. Segmentgrenzen können später als bevorzugte UV-Nähte dienen. Nähte liegen
   dann an Bauteilgrenzen statt mitten auf Flächen.

---

## 6. Umsetzungsphasen

| Schritt | Inhalt | Prüfung |
|---|---|---|
| A | xatlas-Backend, Kennzahl-Korrektur, Textur-Verbesserungen nach deiner Rückmeldung | Tests, BAKING.md neu, Vergleichsbilder |
| B | Datenmodell, Grenzsignale (Komponenten, UV, Krümmung, konkav, SDF, Normalen), Fusion, Hierarchie | synthetische Modelle mit bekannter Teilung (z. B. Würfel + Zylinder verschweißt, Figur mit Schwert), Meshy-Figuren visuell |
| C | Oberfläche: Attribut, Farben, Segmentliste, Merge/Split/Assign/Protect | UI-Test, End-to-End-Test |
| D | Budget pro Segment, segmentbewusste QEM, Grenz-Constraints, Validierung pro Segment | Vergleich mit/ohne Segmentierung bei **gleicher** Dreieckszahl, Abweichung pro Segment (z. B. Waffe, Kopf), keine Löcher/Risse |
| E | Multi-View-Grenzen ohne KI, semantische Regeln | Meshy-Figuren |
| F | Backend-Schnittstelle (eigener Prozess), SAM 2, optional PartField | nur mit passender Hardware bei dir; hier ohne GPU nicht ausführbar |

Jeder Schritt bekommt Tests und Messwerte. Nichts wird als fertig gemeldet, was
nicht gemessen ist.

---

## 7. Risiken und Grenzen

* **Ohne KI keine echte Semantik:** Kopf, Waffe und Umhang sind Regel-Vorschläge.
  Gesicht und Hände sind ohne Konkavitätsgrenze schwer zu trennen.
* **Neuronale Backends kann ich hier nicht ausführen** (keine GPU, kein Zugang
  zu Hugging Face). Ihr Adapter wäre ungetestet, bis du ihn auf deinem Rechner
  ausprobierst.
* **Mehr Rechenzeit:** Segmentierung ca. 0,5 s (gemessen im Prototyp), das
  Budget pro Segment verlangsamt die QEM geschätzt um 10–20 % (noch nicht gemessen).
* **Lizenzen:** PartField und P3-SAM (samt Sonata-Gewichten) schließen
  kommerzielle Nutzung bzw. die Nutzung in der EU aus. Das ist keine
  Rechtsberatung. Bei kommerzieller Nutzung vorher prüfen lassen.
