# SmartRetopo – Blender-Add-on

Intelligente, merkmalserhaltende Polygonreduktion für KI-generierte
High-Poly-Modelle (z. B. Meshy AI), optimiert für einfarbige
Brettspielfiguren in Unreal Engine.

**Stand: Phase 1 (MVP), Version 0.1.0.** Getestet mit Blender 5.3.1.
Mindestversion: Blender 4.2.

---

## Installation

1. Die Datei **`dist/smart_retopo-0.1.0.zip`** herunterladen (auf GitHub die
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
| Gewichtete QEM-Reduktion mit Kanten-/Rand-Constraints, Schutz vor Flips, Löchern, nicht-manifold Ergebnissen, entarteten Dreiecken und Inselverlust | ✅ implementiert |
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

Ausführlich mit allen Zahlen: [`docs/BENCHMARK.md`](docs/BENCHMARK.md)
(automatisch erzeugt, nichts von Hand eingetragen).

Kurzfassung bei gleicher Dreieckszahl, 9 Testfälle:

* **SmartRetopo besser** bei 46 Metrik-Vergleichen, **Decimate besser** bei 21,
  gleich bei 50.
* Deutlich besser beim KI-artigen Testmodell (423k → 1.500 Dreiecke):
  Silhouetten-IoU 0,981 statt 0,977, Hausdorff 0,73 % statt 1,11 %,
  mittlere Konturabweichung 0,088 % statt 0,118 %.
* Scharfe Kanten unter Rauschen: Ein verrauschter, unterteilter Würfel bleibt
  bei starker Reduktion ein Würfel. Ohne Rauschen wird er exakt auf 12
  Dreiecke reduziert (automatischer Test).
* **Schwächen:** Bei Modellen mit vielen kleinen separaten Teilen
  (`multi_island`) ist Decimate derzeit besser (Hausdorff 0,57 % statt 0,38 %).
  Bei glatten, organischen Formen ist die mittlere Abweichung oft etwas besser,
  die maximale manchmal schlechter.
* **Laufzeit:** SmartRetopo ist reines Python und etwa 15- bis 20-mal
  langsamer als Decimate (C): rund 20 s für 250k Dreiecke, rund 50 s für 420k.

**Noch nicht getestet:** echte Meshy-Modelle (es lagen keine vor; getestet
wurde ein synthetisches „KI-artiges“ Modell aus Voxel-Remesh und Rauschen),
Windows und macOS (der Code ist plattformunabhängig, aber ungetestet),
Blender-Versionen 4.2 bis 5.2.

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
python scripts/benchmark.py        # → docs/BENCHMARK.md (dauert ca. 10 Minuten)
```

Weitere Dokumentation:
[Architektur](docs/ARCHITEKTUR.md) ·
[Technische Analyse & Bibliotheken](docs/TECHNISCHE_ANALYSE.md) ·
[Benchmark](docs/BENCHMARK.md)

Lizenz: GPL-3.0-or-later (erforderlich für Blender-Add-ons, die `bpy` verwenden).
