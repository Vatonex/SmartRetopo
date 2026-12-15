# Technische Analyse (Stand Phase 1)

## 1. Blender-Version

| Prüfung | Ergebnis |
|---|---|
| Zielversion des Auftraggebers | **5.3.2** (laut Auftraggeber). 5.3.2 ist noch nicht als Python-Modul auf PyPI; getestet wurde mit 5.3.1. Patch-Versionen ändern die Python-API nicht |
| Entwicklungs-/Testumgebung | Blender **5.3.1** als Python-Modul `bpy` (PyPI), Python 3.13, NumPy 2.5, Linux x86_64, Hintergrundmodus |
| Mindestversion des Add-ons | **4.2.0** (erste Version mit Extension-System und `blender_manifest.toml`) |

Alle verwendeten API-Aufrufe wurden in Blender 5.3.1 tatsächlich ausgeführt
(automatisierte Tests). Für Versionen zwischen 4.2 und 5.2 wird nur API
verwendet, die seit 4.2 unverändert existiert (`foreach_get/set`,
`loop_triangles`, `color_attributes.new(name, type, domain)`,
`vertex_groups`, `mathutils.bvhtree.BVHTree`, `bmesh.ops.join_triangles`,
`bpy.ops.export_scene.fbx`, `bpy.utils.extension_path_user`). Ein Test unter
4.2 selbst steht aus.

## 2. Bewertete Bibliotheken

| Bibliothek | Lizenz | Verfügbarkeit für Blender | Gewichtete Vereinfachung? | Entscheidung |
|---|---|---|---|---|
| **meshoptimizer** (zeux) | MIT | Python-Paket `meshoptimizer` 0.2.30a0 auf PyPI: **nur Quellpaket (Alpha), keine fertigen Wheels**. Würde beim Anwender einen C++-Compiler voraussetzen | C-API hat `meshopt_simplifyWithAttributes` mit `vertex_lock` und Attributgewichten. Eine echte Vertex-Wichtigkeit (Kostenfaktor pro Vertex) gibt es nicht direkt | **nicht integriert** (Phase 1). Späterer optionaler C++-Backend-Kandidat: eigene Wheels bauen und als Extension-Wheel bündeln |
| **fast-simplification** (PyVista) | MIT | 25 Wheels | nein (keine Gewichte, kein Feature-Schutz) | nicht geeignet |
| **pyfqmr** | MIT | 67 Wheels | nein (nur Rand-Erhalt) | nicht geeignet |
| **PyMeshLab** | GPL-3 | 25 Wheels, aber sehr groß (Qt, VCG, Plugins) | QEM mit Qualitäts-/Normalen-Optionen, aber ohne Pro-Vertex-Gewichte | zu schwer für ein Add-on. Eventuell als optionales Vergleichswerkzeug |
| **QuadriFlow** | MIT/BSD | **in Blender eingebaut** (`bpy.ops.object.quadriflow_remesh`, Remesh-Panel) | – (Retopologie, keine Reduktion) | **genutzt in Phase 3** als Quad-Methode. Lehnt die Meshy-Originale ab („needs to be manifold“), funktioniert auf dem reduzierten Startnetz (1,7 s bei 20.000 Dreiecken) |
| **Instant Meshes** | BSD | eigenständiges Programm, keine Python-API | – | nicht genutzt: nur als externes Programm verfügbar, würde eine zusätzliche Installation erfordern |
| **xatlas** (`pip install xatlas` 0.0.11) | MIT | fertige Wheels für Windows, macOS (Intel/ARM), Linux; Python 3.11 und 3.13 | – (UV-Erzeugung) | **genutzt ab 0.6.0** für die UVs beim Baken, als Wheel mitgeliefert. Gemessen: 37–54 % weniger UV-Inseln als Smart UV Project, 0,2 s (mit gründlichem Packen ca. 2 s) |
| **OpenCV** | Apache-2 | nicht in Blender enthalten, müsste gebündelt werden | – | **nicht nötig**: Silhouettenvergleich ist mit Raycasting und NumPy umgesetzt |
| **NumPy / mathutils / BMesh** | in Blender enthalten | immer verfügbar | – | **Basis der Implementierung** |

Fazit: Für die Kernanforderung, eine Reduktion mit **Pro-Vertex-Wichtigkeit,
Kanten-Constraints und Validierung**, gibt es keine fertige, als Wheel
verfügbare Bibliothek. Darum ist die gewichtete QEM selbst implementiert
(`core/simplification.py`), in reinem Python/NumPy, ohne Abhängigkeiten
außerhalb von Blender.

## 3. Laufzeit

Gemessen auf 4 vCPUs (Cloud-Container), siehe `docs/BENCHMARK.md`:

* 250.000 Dreiecke → 3.000: ca. 5 s Analyse + 18–23 s Reduktion
* 423.000 Dreiecke → 1.500: ca. 50 s gesamt

Die Laufzeit wird vom Python-Interpreter bestimmt (Prioritätswarteschlange,
Kostenberechnung, Gültigkeitsprüfung, gleichmäßig verteilt, laut Profiling
kein einzelner Hotspot). Blenders Decimate (C) ist bei typischen Modellen 13- bis 30-mal schneller
(Meshy-Modelle mit 170k Dreiecken: 13 bis 18 s statt etwa 1 s).
Eine spätere C++-Implementierung der Kernschleife (Phase-übergreifend
optional) kann das ausgleichen. Die Benutzeroberfläche friert nicht ein: Die
Berechnung läuft schrittweise in einem modalen Operator mit Fortschrittsanzeige
und ist mit ESC abbrechbar.

## 4. Grundlagen der Algorithmen

* Garland & Heckbert, *Surface Simplification Using Quadric Error Metrics*, SIGGRAPH 1997 (QEM, Randebenen)
* Zheng et al., *Bilateral Normal Filtering for Mesh Denoising*, IEEE TVCG 2011 (rauschrobuste Kantenerkennung)
* Hoppe, *New Quadric Metric for Simplifying Meshes with Appearance Attributes*, 1999 (Idee gewichteter Quadriken)
