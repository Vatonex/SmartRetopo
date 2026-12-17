# UV-Mapping: Optimized xatlas und Component-aware Unwrap (ab 0.13.0)

Zwei zusätzliche UV-Methoden für *Bake Detail Maps*. Seit 0.16.0 ist
**Component-aware Unwrap** (Preset *Large Components*) der Standard, zusammen
mit 2048 px Texturgröße; **Legacy xatlas** (unverändert seit 0.12) bleibt
wählbar. Gemessen mit Blender 5.3.1 im
Hintergrundmodus an den Ergebnissen der beiden Meshy-Figuren (je 5.000
Dreiecke, Smart Reduction und Stylized Low Poly).

## Ursache der vielen kleinen Inseln

Untersucht an allen vier Ergebnis-Netzen:

* **Die Netze sind sauber:** jeweils genau ein zusammenhängendes Teil,
  keine nicht-manifold Kanten, keine offenen Ränder, keine doppelten Punkte.
  Normalen, Split Normals, Flat Shading, Materialgrenzen und vorhandene Seams
  spielen keine Rolle: xatlas bekommt nur Positionen und Dreiecke (keine
  Normalen, keine UVs), die Triangulierung ist die des Ergebnisses.
* **xatlas selbst** erzeugt an den starken Facettenknicken der Low-Poly-Netze
  viele Inseln aus nur 1–5 Dreiecken. Beim Hauptmann (Stylized) sind von 304
  Inseln 142 kleiner als 5 Dreiecke und 83 bestehen aus einem einzigen
  Dreieck.
* **Die Bauteil-Seams aus 0.12** (Option *Seams at Segments*) erhöhen die
  Inselzahl um weitere 5–15 %, weil keine Insel über eine Bauteilgrenze
  reichen darf.
* **Die xatlas-Parameter helfen kaum.** Verfügbare `ChartOptions` der
  mitgelieferten Version 0.0.11: `max_cost`, `max_iterations`,
  `normal_deviation_weight`, `normal_seam_weight`, `texture_seam_weight`,
  `straightness_weight`, `roundness_weight`, `max_chart_area`,
  `max_boundary_length`, `fix_winding`, `use_input_mesh_uvs`. Getestete
  Kombinationen (Inseln / davon kleiner als 0,1 % der Fläche):

| Einstellung | Hauptmann smart | Hauptmann stylized | Luchs smart | Luchs stylized |
|---|---|---|---|---|
| Legacy (mit Bauteil-Seams) | 319 / 188 | 348 / 229 | 400 / 276 | 411 / 283 |
| xatlas-Standard, ganzes Netz | 277 / 167 | 304 / 195 | 378 / 261 | 382 / 269 |
| `max_cost` 4 | 269 / 162 | 299 / 191 | 371 / 256 | 362 / 256 |
| `max_cost` 32 | 269 / 162 | 299 / 191 | 371 / 256 | 362 / 256 |
| `max_cost` 8, `normal_deviation_weight` 0,25 | 266 / 156 | 286 / 178 | 354 / 236 | 364 / 258 |
| `max_cost` 8, `max_iterations` 4 | 256 / 144 | 319 / 204 | 362 / 248 | 356 / 251 |
| `max_cost` 16, `normal_deviation_weight` 0,5, `straightness_weight` 2 | 263 / 158 | 286 / 177 | 365 / 257 | 357 / 249 |

  `max_cost` ab 4 ändert nichts mehr. Die Inselzahl sinkt mit keiner
  Kombination um mehr als etwa 10 %.
* **Legacy-Layouts haben echte Überlappungen:** Ein exakter Dreieckstest
  findet bei Legacy xatlas 5–29 Paare überlappender Dreiecke innerhalb von
  Inseln (zwei Dreiecke backen dann auf denselben Texel).

## Verfahren

Beide neuen Methoden (`backends/uv_backend.py`, `core/uv_unwrap.py`):

1. **Start:** xatlas-Inseln über das ganze Netz (`max_cost` 8,
   `normal_deviation_weight` 0,25: in der Messung nie schlechter als der
   xatlas-Standard).
2. **Jede Insel wird mit Blenders *Minimum Stretch* (SLIM) abgewickelt** und
   geprüft: kein umgeklapptes Dreieck, keine Selbstüberlappung (exakter
   Trennachsentest aller Dreieckspaare einer Insel). Inseln, die das nicht
   erfüllen, werden geteilt, bis jedes Teil gültig ist (ein Dreieck ist es
   immer).
3. **Nahtkosten pro Kante:** gute Nahtstellen sind konkave Knicke; bei
   *Component-aware* zusätzlich Bauteilgrenzen (*Segment Boundary Influence*)
   und schlecht sichtbare Kanten (*Hidden Seam Preference*; Sichtbarkeit pro
   Fläche aus 64 Richtungen mit Strahlen gegen das Modell selbst gemessen).
   Bauteilgrenzen sind nur eine Vorgabe, kein Zwangsschnitt: Eine falsche
   Segmentierung kann das Layout nicht zerschneiden.
4. **Zusammenlegen in Runden:** Nachbarinseln mit einer schlechten
   gemeinsamen Naht (sichtbar, konvex oder eben) oder kleine Inseln (unter
   0,2 % der Fläche, *Merge Small Islands*) werden paarweise zusammengelegt,
   neu abgewickelt und geprüft. Angenommen wird nur, was gültig ist und unter
   *Maximum UV Distortion* bleibt (95. Perzentil von Flächen- und
   Winkelverzerrung der Insel). *Seam Minimization* bestimmt, wie schlecht eine
   Naht sein muss, damit sie entfernt wird. *Island Size* begrenzt den
   Flächenanteil einer Insel.
5. **Ringe aufschneiden:** Schließt eine Zusammenlegung einen Ring (z. B. um
   einen Arm), sucht ein kürzester Weg (Dijkstra) über die günstigsten Kanten
   (konkav, verdeckt) eine Längsnaht. Geschlossene Flächen und Henkel werden
   nicht zusammengelegt.
6. **Packen:** gleiche Texeldichte (*Uniform Texel Density*), Blenders Packer
   mit *UV Padding* in Pixeln bei der Bake-Auflösung. Danach wird jede Insel
   des fertigen Layouts noch einmal geprüft; der Bericht nennt die Zahl
   ungültiger Inseln (in allen Messungen 0).

*Optimized xatlas* nutzt nur Schritt 3 ohne Bauteile und Sichtbarkeit.
Geometrie, Topologie und Normalen werden nie verändert, die Seam-Markierungen
des Netzes werden wiederhergestellt.

**Getrennte Projektionsverfahren** (zylindrisch, planar, sphärisch nach
PCA-Form) wurden nicht eingebaut: *Minimum Stretch* wickelt ebene Bereiche
ohne Verzerrung und aufgeschnittene Zylinder abwickelbar ab. Ein eigener
Projektionsweg hätte dafür keinen messbaren Vorteil. Neue Bibliotheken
(libigl, CGAL, trimesh) waren nicht nötig: Blender bringt *Minimum Stretch*
und den Packer mit, xatlas ist bereits enthalten.

## Einstellungen und Presets

| Einstellung | Precise | Balanced | Large Components |
|---|---|---|---|
| Island Size | Small (≤ 4 %) | Medium (≤ 15 %) | Large (unbegrenzt) |
| Seam Minimization | 0,3 | 0,6 | 0,9 |
| Maximum UV Distortion | 1,2 | 1,35 | 1,6 |
| Segment Boundary Influence | 0,8 | 0,6 | 0,4 |
| Hidden Seam Preference | 0,5 | 0,5 | 0,6 |
| Merge Small Islands | an | an | an |

Dazu *Uniform Texel Density* (an), *UV Padding* (4 px) und die vorhandene
*Bake Resolution*. Ein Preset setzt die Werte, sie bleiben danach einzeln
änderbar. Die Einstellungen erscheinen nur bei den neuen Methoden.

## Messwerte

| Figur | Modus | UV-Methode | Inseln | sehr klein | Inselgröße | Naht | Fläche Ø / p95 | Winkel Ø / p95 | Texeldichte | umgekl. | Überlapp. | Auslastung | Padding | Zeit |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Hauptmann | Smart | Legacy xatlas | 319 | 188 | 2,7 % | 42,7 | 1,04 / 1,17 | 1,34 / 1,40 | 0,07 | 0 | 5 | 55,1 % | 0 | 2,3 s |
| Hauptmann | Smart | Optimized xatlas, Balanced | 59 | 18 | 6,2 % | 24,1 | 1,06 / 1,18 | 1,11 / 1,32 | 0,08 | 0 | 0 | 49,7 % | 0 | 17,7 s |
| Hauptmann | Smart | Component-aware, Precise | 162 | 63 | 3,1 % | 35,4 | 1,04 / 1,15 | 1,08 / 1,27 | 0,07 | 0 | 0 | 45,9 % | 0 | 17,5 s |
| Hauptmann | Smart | Component-aware, Balanced | 59 | 18 | 7,3 % | 23,6 | 1,06 / 1,19 | 1,12 / 1,32 | 0,09 | 0 | 0 | 49,3 % | 0 | 20,5 s |
| Hauptmann | Smart | Component-aware, Large Components | 26 | 4 | 19,2 % | 17,6 | 1,10 / 1,32 | 1,18 / 1,48 | 0,13 | 0 | 0 | 38,6 % | 0 | 16,1 s |
| Hauptmann | Stylized | Legacy xatlas | 348 | 229 | 2,6 % | 42,2 | 1,03 / 1,14 | 2,12 / 1,19 | 0,06 | 0 | 29 | 56,5 % | 0 | 3,1 s |
| Hauptmann | Stylized | Optimized xatlas, Balanced | 82 | 26 | 6,0 % | 28,9 | 1,05 / 1,16 | 1,11 / 1,29 | 0,08 | 0 | 0 | 48,3 % | 0 | 27,4 s |
| Hauptmann | Stylized | Component-aware, Precise | 144 | 49 | 2,9 % | 35,7 | 1,04 / 1,13 | 1,08 / 1,24 | 0,06 | 0 | 0 | 41,6 % | 0 | 33,0 s |
| Hauptmann | Stylized | Component-aware, Balanced | 83 | 25 | 6,2 % | 29,0 | 1,06 / 1,18 | 1,11 / 1,30 | 0,08 | 0 | 0 | 49,0 % | 0 | 26,9 s |
| Hauptmann | Stylized | Component-aware, Large Components | 45 | 10 | 17,0 % | 21,3 | 1,10 / 1,29 | 1,18 / 1,50 | 0,13 | 0 | 0 | 51,3 % | 0 | 22,4 s |
| Luchs | Smart | Legacy xatlas | 400 | 276 | 1,5 % | 31,0 | 1,05 / 1,19 | 1,07 / 1,14 | 0,08 | 0 | 16 | 51,5 % | 0 | 4,0 s |
| Luchs | Smart | Optimized xatlas, Balanced | 106 | 40 | 4,2 % | 21,2 | 1,06 / 1,17 | 1,12 / 1,30 | 0,08 | 0 | 0 | 46,6 % | 0 | 23,4 s |
| Luchs | Smart | Component-aware, Precise | 190 | 86 | 1,8 % | 26,4 | 1,04 / 1,12 | 1,09 / 1,24 | 0,06 | 0 | 0 | 41,4 % | 0 | 31,9 s |
| Luchs | Smart | Component-aware, Balanced | 98 | 41 | 4,2 % | 19,2 | 1,06 / 1,18 | 1,11 / 1,30 | 0,08 | 0 | 0 | 49,0 % | 0 | 26,7 s |
| Luchs | Smart | Component-aware, Large Components | 61 | 24 | 13,0 % | 15,1 | 1,11 / 1,36 | 1,20 / 1,51 | 0,15 | 0 | 0 | 46,6 % | 0 | 21,9 s |
| Luchs | Stylized | Legacy xatlas | 411 | 283 | 1,5 % | 31,7 | 1,03 / 1,10 | 1,08 / 1,13 | 0,06 | 0 | 19 | 52,1 % | 0 | 3,3 s |
| Luchs | Stylized | Optimized xatlas, Balanced | 92 | 38 | 4,4 % | 20,3 | 1,06 / 1,19 | 1,12 / 1,33 | 0,08 | 0 | 0 | 48,1 % | 0 | 31,4 s |
| Luchs | Stylized | Component-aware, Precise | 184 | 90 | 2,0 % | 26,6 | 1,04 / 1,14 | 1,09 / 1,29 | 0,07 | 0 | 0 | 42,3 % | 0 | 31,6 s |
| Luchs | Stylized | Component-aware, Balanced | 94 | 40 | 5,3 % | 20,3 | 1,06 / 1,20 | 1,12 / 1,32 | 0,09 | 0 | 0 | 48,3 % | 0 | 26,6 s |
| Luchs | Stylized | Component-aware, Large Components | 54 | 22 | 9,6 % | 15,7 | 1,10 / 1,32 | 1,20 / 1,51 | 0,14 | 0 | 0 | 47,3 % | 0 | 26,5 s |

Spalten: Inseln; davon sehr klein (< 0,1 % der Oberfläche); flächengewichtete
Inselgröße (Anteil der Oberfläche, den die Insel eines zufälligen Punkts im
Mittel hat); Nahtlänge relativ zur Modelldiagonale; Flächenverzerrung und
Winkelverzerrung jeweils Mittel / 95. Perzentil (1,0 = keine, flächengewichtet);
Streuung der Texeldichte (Standardabweichung des Logarithmus); umgeklappte
Dreiecke; überlappende Dreieckspaare innerhalb von Inseln (exakter Test);
Atlas-Auslastung bei 1024 px; Padding-Verletzungen (Texel verschiedener Inseln
näher als 2 px); Rechenzeit der UV-Erzeugung (CPU).

**Ergebnis gegenüber Legacy xatlas:**

| | Inseln | Nahtlänge |
|---|---|---|
| Large Components | −85 bis −92 % (z. B. Hauptmann Stylized 348 → 45) | −50 bis −59 % |
| Balanced | −75 bis −82 % | −31 bis −45 % |
| Precise | −49 bis −59 % | −15 bis −17 % |

* **Keine ungültigen UVs:** in allen 16 neuen Layouts 0 umgeklappte Dreiecke,
  0 überlappende Dreieckspaare, 0 Padding-Verletzungen. Legacy hat 5–29
  überlappende Paare.
* **Verzerrung:** steigt mit der Inselgröße. Large Components: 95. Perzentil
  der Flächenverzerrung 1,29–1,36 (Legacy 1,10–1,19), der Winkelverzerrung
  1,48–1,51 (Legacy 1,13–1,40). Precise: Flächenverzerrung auf Legacy-Niveau
  (1,12–1,15), Winkelverzerrung 1,24–1,29.
* **Texeldichte** streut etwas mehr (0,13–0,15 statt 0,06–0,08), die
  Atlas-Auslastung sinkt auf 39–51 % (Legacy 52–57 %).
* **Rechenzeit:** 16–33 s statt 2–4 s.
* Das Entwicklungsziel „mindestens 50 % weniger Inseln“ erreichen Balanced
  und Large Components bei allen vier Netzen.

![UV-Vergleich Hauptmann](images/uv_compare_hauptmann.jpg)
*Hauptmann, Stylized. Zeilen von oben: Legacy xatlas, Optimized xatlas
(Balanced), Component-aware (Large Components). Spalten: UV-Inseln farbig auf
dem Modell, Checker-Textur, Verzerrung (weiß = keine, rot = gedehnt oder
geschert, blau = gestaucht; volle Farbe bei Faktor 2), UV-Layout (rot wären
doppelt belegte Texel).*

![UV-Vergleich Luchs](images/uv_compare_luchs.jpg)
*Luchsspäher, Stylized, gleiche Anordnung.*

## Tests (automatisch)

`tests/test_uv_curvature.py`: Qualitätsmetriken (Überlappung, umgeklappte
Dreiecke, Inseln, Nähte) an bekannten Layouts; Aufschneiden einer Röhre
entlang der günstigsten Kante; Nahtkosten; Teilen ungültiger Inseln macht
immer Fortschritt; *Component-aware Unwrap* auf facettiertem Zylinder (Röhre
plus zwei Deckel: höchstens 3 Inseln), abgeschrägtem Würfel und zwei getrennten
Quadern: keine umgeklappten Dreiecke, keine Überlappung, UVs in 0–1, nicht
mehr Inseln als Legacy, Geometrie und Seam-Markierungen unverändert.
`tests/test_addon_e2e.py`: Installation aus der ZIP, Bake mit *Component-aware*
und *Sharp Curvature*, Presets, unveränderte Geometrie und Normalen.

Nicht als eigene Testmodelle vorhanden: „Händler“ und „Gepanzerter Ritter“
(keine Dateien im Repository), Arm mit Handschuh, Bein mit Stiefel und Umhang
nur als Teile der beiden Meshy-Figuren.

## Einschränkungen

* **Rechenzeit:** 16–33 s pro Figur statt 2–4 s, weil jede Zusammenlegung
  neu abgewickelt und geprüft wird.
* **Atlas-Auslastung:** große, unregelmäßige Inseln packen schlechter
  (39–51 % statt 52–57 %). Bei gleicher Texturgröße sinkt die Texeldichte
  entsprechend.
* **Verzerrung:** Large Components lässt bis 1,5 (95. Perzentil der
  Winkelverzerrung) zu; für die einfarbigen Figuren mit AO-, Curvature- und
  Edge-Wear-Masken unkritisch, für gemalte Texturen eher *Precise* nehmen.
* Ziel „50 % weniger Inseln“: erreicht (Large Components 85–92 % weniger).
* Nur im Hintergrundmodus getestet. In der Blender-Oberfläche nicht
  angesehen; Windows nicht getestet (xatlas-Wheel für Windows ist enthalten,
  *Minimum Stretch* und der Packer sind Blender-Bordmittel).
