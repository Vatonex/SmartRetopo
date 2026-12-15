# SmartRetopo – Blender-Add-on

Intelligente, merkmalserhaltende Polygonreduktion für KI-generierte
High-Poly-Modelle (z. B. Meshy AI), optimiert für einfarbige
Brettspielfiguren in Unreal Engine.

**Stand: Phase 1 (MVP), Version 0.2.0.** Getestet mit Blender 5.3.1 und
zwei echten Meshy-Modellen. Zielversion: Blender 5.3.2. Mindestversion:
Blender 4.2.

![Hauptmann, 3.000 Dreiecke: Original, SmartRetopo, Decimate](docs/images/hauptmann_3000_wire.jpg)
*Dorfwachen-Hauptmann (Meshy, 177.518 Dreiecke) auf 3.000 Dreiecke reduziert.
Links Original, Mitte SmartRetopo, rechts Blender Decimate. SmartRetopo
setzt mehr Dreiecke ins Gesicht (Nase, Augen, Kinn bleiben erkennbar) und
weniger in Umhang und Rockfalten.*

---

## Installation

1. Die Datei **`dist/smart_retopo-0.2.0.zip`** herunterladen (auf GitHub die
   Datei öffnen und auf „Download raw file“ klicken). Die ZIP **nicht entpacken**.
2. In Blender: **Edit → Preferences → Get Extensions**.
3. Oben rechts auf das **Pfeil-Menü (⌄)** klicken → **Install from Disk…** →
   die ZIP auswählen.
4. Im 3D-Viewport **N** drücken. In der Seitenleiste erscheint der Reiter
   **SmartRetopo**.

Deinstallieren: *Preferences → Get Extensions → SmartRetopo → Uninstall*.

## Arbeitsablauf

1. Das High-Poly-Modell auswählen.
2. **Preset** wählen (z. B. *Standard Enemy*, 8.000 Dreiecke) oder die
   Zielanzahl selbst setzen.
3. **Analyze Mesh**: erkennt Kanten, Silhouette, dünne Teile und markante
   Formen und schreibt die *Importance Map* auf das Modell.
4. Optional **Show Importance Map** (Blau = wird stark reduziert, Rot = bleibt
   detailliert). Mit **Paint** lässt sich die Karte im Weight-Paint-Modus von
   Hand nachbessern, z. B. Gesicht oder Waffe rot malen. „Manual Importance
   Map“ wird dabei automatisch eingeschaltet.
5. **Generate Preview**: schnelle Vorschau als Drahtgitter, ohne Validierung.
6. **Optimize Mesh**: erzeugt das neue Objekt `<Name>_SR`. Das Original bleibt
   unverändert und wird nur ausgeblendet.
7. **Compare With Original**: misst Abweichungen und vergleicht mit Blenders
   Decimate-Modifier bei **gleicher** Dreieckszahl. Die Tabelle steht im
   Panel *Results*, ausführlich im Text-Editor unter `SmartRetopo_Report`.
8. **Export FBX**: exportiert das aktive Objekt für Unreal Engine.

Lange Berechnungen zeigen einen Fortschrittsbalken in der Statusleiste und
lassen sich mit **ESC** abbrechen. Alle Aktionen unterstützen Undo (Strg+Z).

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
| **Rebuild Topology** (Phase 3) | ❌ nicht implementiert. Modus ist sichtbar, verweigert aber die Ausführung |
| **Stylized Low Poly** (Phase 4): Flächenvereinfachung, Facettierung | ❌ nicht implementiert. Regler sind sichtbar, aber deaktiviert und gekennzeichnet |
| **Bake Detail Maps** (Phase 5): UVs, Normal-, AO-, Curvature-, Edge-Wear-Maps | ❌ nicht implementiert. Button deaktiviert und gekennzeichnet |
| KI-Segmentierung (Phase 6) | ❌ nicht implementiert. Die Architektur ist vorbereitet (ein weiteres Signal in der Importance Map) |
| Vergleich mehrerer unterschiedlicher Parameter-Sätze (Phase 2) | ⚠️ teilweise: es werden mehrere Dreieckszahlen verglichen, nicht verschiedene Schutz-Gewichtungen |

Aktiv in der Analyse sind **Minimum Feature Size** und **Sharp Edge
Threshold** aus dem Bereich „Stylization“. Die übrigen Stylization-Regler
gehören zu Phase 4.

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

* **UV-Koordinaten und Texturen werden nicht übernommen.** Das Ergebnis hat
  keine UVs. Für einfarbige Figuren ist das unkritisch. Baking (Phase 5)
  erzeugt später neue UVs. Materialzuweisungen pro Fläche bleiben erhalten.
* Die Modifier des Originals werden als Eingabe verwendet („Use Modifiers“).
  Verändern sie die Vertexzahl, kann die Importance Map nicht als Vertex Group
  gespeichert und bemalt werden. Dann vorher die Modifier anwenden.
* Shape Keys, Rigging und Vertex-Farben des Originals werden nicht übertragen
  (für statische Figuren nicht nötig).

## Entwicklung

```bash
pip install bpy==5.3.1 pytest      # Blender als Python-Modul (Python 3.13)
python -m pytest tests/            # 14 Tests: Kernalgorithmen, Installation, alle Operatoren, UI
python scripts/build_zip.py        # → dist/smart_retopo-<version>.zip
python scripts/benchmark.py        # → docs/BENCHMARK.md (ca. 20 Minuten, nimmt *.fbx im Hauptordner mit)
python scripts/head_eval.py        # → docs/BENCHMARK_KOPF.md
python scripts/render_comparison.py ...   # Vergleichsbilder (Cycles, siehe Kopf der Datei)
```

Weitere Dokumentation:
[Architektur](docs/ARCHITEKTUR.md) ·
[Technische Analyse & Bibliotheken](docs/TECHNISCHE_ANALYSE.md) ·
[Benchmark](docs/BENCHMARK.md) ·
[Kopfbereich](docs/BENCHMARK_KOPF.md)

Lizenz: GPL-3.0-or-later (erforderlich für Blender-Add-ons, die `bpy` verwenden).
