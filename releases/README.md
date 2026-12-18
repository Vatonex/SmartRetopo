# SmartRetopo – alle Versionen

Jede Version als installierbare ZIP. Datei anklicken → „Download raw file“.
In Blender: *Edit → Preferences → Get Extensions → Pfeil-Menü (⌄) → Install from Disk…*
(ZIP nicht entpacken). Die neueste Version liegt zusätzlich unter `dist/`.

| Version | Datum | Inhalt | Download |
|---|---|---|---|
| 0.16.2 | 18.12.2026 | AO des Ergebnisses intern höchstens 1024 px, hochskaliert: bei 2048 px etwa 3,4-mal schneller (44,8 → 13,0 s), praktisch gleiches Ergebnis | [smart_retopo-0.16.2.zip](smart_retopo-0.16.2.zip) |
| 0.16.1 | 17.12.2026 | Absturzbehebung: UVs mit Edit-Mode-Operatoren (Component-aware u. a.) werden vor dem Bake erzeugt statt im Timer; Live-Vorschau startet keine Cycles-Bakes aus dem Timer. Ergebnisse unverändert | [smart_retopo-0.16.1.zip](smart_retopo-0.16.1.zip) |
| 0.16.0 | 17.12.2026 | Zweite Kantenmaske „Edge Highlight“: nur sehr scharfe Kanten und Spitzen, dünn (0,08 %), Glanzlänge 2 % an Enden, Ecken und Spitzen, max. 60 %, keine Punkte; Edge Wear ohne Eckpunkte; stimmigere, gefärbte Kantenfarben; Anti-Aliasing und 16 px Padding für sauberere Kanten; neue Standards 2048 px und Component-aware Unwrap; im Look-Material glänzend und leuchtend (Glow Strength); Tab „Highlight“ mit Live-Vorschau | [smart_retopo-0.16.0.zip](smart_retopo-0.16.0.zip) |
| 0.15.0 | 16.12.2026 | Look-Material: alle Maps auf einer Grundfarbe (Convex-Akzent, dunkle Concave-Übergänge, angeschlagene Kanten, AO), zufällige Palette aus einer Farbfamilie, New Palette; gebackene Maps unverändert | [smart_retopo-0.15.0.zip](smart_retopo-0.15.0.zip) |
| 0.14.0 | 16.12.2026 | Map-Tabs im Baking-Panel mit Live-Vorschau pro Map (Augen-Symbol, automatische Aktualisierung), Create UVs Now; Edge Wear und Signed/Broad Curvature schneller; Standardwerte und Bake-Ergebnisse unverändert | [smart_retopo-0.14.0.zip](smart_retopo-0.14.0.zip) |
| 0.13.0 | 16.12.2026 | Neue UV-Methoden Optimized xatlas und Component-aware Unwrap (85–92 % weniger UV-Inseln mit Large Components, keine Überlappungen), Signed/Sharp/Broad Curvature (16 Bit), Bake-Vorschau; Standardwerte unverändert | [smart_retopo-0.13.0.zip](smart_retopo-0.13.0.zip) |
| 0.12.0 | 16.12.2026 | AO vom Ergebnis-Netz, AO-Glättung, Edge Wear Variation 1,0, UV-Seams an Bauteilen, Normal Map entfernt | [smart_retopo-0.12.0.zip](smart_retopo-0.12.0.zip) |
| 0.11.0 | 16.12.2026 | Edge Wear „Worn“: klare, abgenutzte Linien wie Cavity-Shading, helle Eckpunkte; bisheriger Stil als „Soft“ wählbar | [smart_retopo-0.11.0.zip](smart_retopo-0.11.0.zip) |
| 0.10.0 | 16.12.2026 | Contour, Strip, Mirror, Grab, Relax-Pinsel, Werkzeugleiste mit Icons, Local und Hybrid Retopology, optionale Guide-Constraints. Automatische Funktionen unverändert | [smart_retopo-0.10.0.zip](smart_retopo-0.10.0.zip) |
| 0.9.0 | 16.12.2026 | Guided Retopology (MVP), eigener Reiter „SR Guided“ | [smart_retopo-0.9.0.zip](smart_retopo-0.9.0.zip) |
| 0.8.0 | 15.12.2026 | Mehrfachansichten (optional), bessere Bauteilerkennung. Stand vor den Guided-Erweiterungen | [smart_retopo-0.8.0.zip](smart_retopo-0.8.0.zip) |
| 0.7.0 | 15.12.2026 | Segmente ohne KI, Budget pro Segment | [smart_retopo-0.7.0.zip](smart_retopo-0.7.0.zip) |
| 0.6.0 | 15.12.2026 | xatlas-UVs, sauberere Edge-Wear-Linien | [smart_retopo-0.6.0.zip](smart_retopo-0.6.0.zip) |
| 0.5.0 | 15.12.2026 | Bake Detail Maps (Normal, AO, Curvature, Edge Wear) | [smart_retopo-0.5.0.zip](smart_retopo-0.5.0.zip) |
| 0.4.0 | 15.12.2026 | Rebuild Topology | [smart_retopo-0.4.0.zip](smart_retopo-0.4.0.zip) |
| 0.3.0 | 15.12.2026 | Stylized Low Poly | [smart_retopo-0.3.0.zip](smart_retopo-0.3.0.zip) |
| 0.2.0 | 15.12.2026 | Abstimmung an echten Meshy-Modellen | [smart_retopo-0.2.0.zip](smart_retopo-0.2.0.zip) |
| 0.1.0 | 15.12.2026 | Phase 1: Smart Reduction, Analyse, Qualitätsprüfung, FBX-Export | [smart_retopo-0.1.0.zip](smart_retopo-0.1.0.zip) |

`RELEASES.tsv` enthält zu jeder Version den Commit, aus dem die ZIP stammt.
Der Workflow „Create releases“ (Reiter *Actions* auf GitHub) legt daraus
GitHub-Releases mit Tags an.
