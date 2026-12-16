# Baking – Messwerte (Phase 5)

Gemessen mit `scripts/bake_eval.py` (Blender 5.3.1 als Python-Modul, Cycles auf der CPU, Hintergrundmodus) an den beiden Meshy-Modellen im Repository. Ergebnis jeweils mit 5.000 Dreiecken. Alle vier Maps mit den Standardeinstellungen des Add-ons (AO 64 Samples, Kanten aus dem Ergebnis ab 40°, Kantenzüge ab 3 % der Modellgröße). Die UVs werden beim ersten Durchlauf (1024 px) mit *xatlas* (Standard ab 0.6.0) erzeugt und für 512 und 2048 px weiterverwendet. Die Zeiten schwanken zwischen Läufen auf derselben Maschine um bis zu etwa 50 % (gemeinsam genutzte Cloud-CPU).

## Zeiten in Sekunden

| Modell | Modus | Auflösung | UVs | Normal | AO | Kanten-Maps | Gesamt |
|---|---|---|---|---|---|---|---|
| dorfwachen_hauptmann | smart | 1024 | 2.8 | 1.6 | 14.5 | 1.0 | 20.1 |
| dorfwachen_hauptmann | smart | 512 | 0.0 | 0.6 | 5.3 | 0.8 | 6.8 |
| dorfwachen_hauptmann | smart | 2048 | 0.0 | 5.8 | 58.4 | 2.6 | 67.7 |
| dorfwachen_hauptmann | stylized | 1024 | 2.7 | 1.7 | 14.9 | 1.3 | 21.0 |
| dorfwachen_hauptmann | stylized | 512 | 0.0 | 0.6 | 4.5 | 0.7 | 6.0 |
| dorfwachen_hauptmann | stylized | 2048 | 0.0 | 5.5 | 57.3 | 2.6 | 66.3 |
| luchsspaeher | smart | 1024 | 3.0 | 1.5 | 12.6 | 1.1 | 18.6 |
| luchsspaeher | smart | 512 | 0.0 | 0.5 | 3.9 | 0.7 | 5.4 |
| luchsspaeher | smart | 2048 | 0.0 | 5.4 | 48.4 | 2.1 | 56.8 |
| luchsspaeher | stylized | 1024 | 3.4 | 1.5 | 14.0 | 1.1 | 20.4 |
| luchsspaeher | stylized | 512 | 0.0 | 0.6 | 3.8 | 0.7 | 5.3 |
| luchsspaeher | stylized | 2048 | 0.0 | 5.5 | 49.5 | 2.3 | 58.3 |

## Erzeugte UVs (xatlas)

| Modell | Modus | Inseln | genutzte Texturfläche | Texeldichte p5 / p95 | gespiegelt (in ihrer Insel) | Kanten (davon konvex) |
|---|---|---|---|---|---|---|
| dorfwachen_hauptmann | smart | 277 | 55 % | 0.79 / 1.16 | 0.00 % | 2059 (1058) |
| dorfwachen_hauptmann | stylized | 304 | 57 % | 0.86 / 1.14 | 0.00 % | 1908 (1150) |
| luchsspaeher | smart | 378 | 51 % | 0.85 / 1.16 | 0.00 % | 1888 (1085) |
| luchsspaeher | stylized | 382 | 52 % | 0.89 / 1.17 | 0.00 % | 1930 (1269) |

Zum Vergleich Blenders *Smart UV Project* auf denselben Netzen:

| Modell | Modus | Inseln | genutzte Texturfläche | Texeldichte p5 / p95 | gespiegelt (in ihrer Insel) |
|---|---|---|---|---|---|
| dorfwachen_hauptmann | smart | 599 | 63 % | 0.78 / 1.13 | 0.00 % |
| dorfwachen_hauptmann | stylized | 523 | 63 % | 0.78 / 1.16 | 0.00 % |
| luchsspaeher | smart | 730 | 59 % | 0.80 / 1.18 | 0.00 % |
| luchsspaeher | stylized | 601 | 59 % | 0.80 / 1.18 | 0.00 % |

Zum Vergleich *Planar Charts* auf denselben Netzen:

| Modell | Modus | Inseln | genutzte Texturfläche | Texeldichte p5 / p95 | gespiegelt (in ihrer Insel) |
|---|---|---|---|---|---|
| dorfwachen_hauptmann | smart | 358 | 58 % | 0.73 / 1.18 | 0.04 % |
| dorfwachen_hauptmann | stylized | 323 | 57 % | 0.56 / 1.22 | 0.52 % |
| luchsspaeher | smart | 372 | 56 % | 0.65 / 1.18 | 0.24 % |
| luchsspaeher | stylized | 343 | 54 % | 0.37 / 1.20 | 0.86 % |

Texeldichte: Verhältnis von UV-Fläche zu 3D-Fläche je Dreieck, geteilt durch den Median (1,0 = überall gleich scharf).

![Luchsspäher, Stylized Low Poly, 5.000 Dreiecke](images/bake_luchsspaeher.jpg)
*Links ohne Maps, Mitte mit Normal Map + AO + Edge Wear (Normal Map seit 0.12.0 entfernt), rechts nur AO + Edge Wear
(Edge Wear hellt die Kanten auf). Cycles-Render, einfarbiges Material.*

## Beobachtungen

* **Normal Map und Stylized Low Poly vertragen sich schlecht.** Die Normal Map
  überträgt die runde Schattierung des Originals und lässt die Facetten
  verschwinden (Bild Mitte). Für den facettierten Look nur AO, Curvature und
  Edge Wear verwenden (Bild rechts). Ab 0.12.0 ist die Normal Map deshalb
  vollständig entfernt.
* **Edge Wear aus den Ergebniskanten** (Standard) liegt exakt auf den Kanten,
  die eine flach schattierte Figur in Unreal zeigt. Bei Smart-Reduction-Ergebnissen
  von KI-Meshes sind diese Linien stellenweise unterbrochen, weil das Netz
  dort selbst unruhig ist.
* **Edge Wear aus dem Original** (Option „Original Surface“) misst die
  Krümmung der Originaloberfläche. Bei den Meshy-Modellen ergibt das breite,
  fleckige Bereiche (z. B. die ganze Brustplatte, Stofffalten) statt klarer
  Kantenlinien. Mit kleinerem Messradius wird es zu Rauschen. Für diese
  Modelle daher nicht empfohlen.
* **AO** ist der langsamste Teil (über 80 % der Zeit bei 2048 px). Weniger
  „AO Samples“ beschleunigen ihn auf Kosten von Rauschen.
* **UVs (ab 0.6.0):** *xatlas* ist Standard. Gegenüber Smart UV Project
  erzeugt es 37–54 % weniger Inseln (also weniger Nähte und eine
  aufgeräumtere Textur), die gleichmäßigste Texeldichte und keine gespiegelten
  Dreiecke. Dafür nutzt es etwas weniger Texturfläche (51–57 % statt 59–63 %).
  *Planar Charts* hat bis zu 0,9 % gespiegelte Dreiecke innerhalb ihrer Insel
  (pro Insel gemessen; die frühere, globale Messung war fehlerhaft) und ist
  nur noch als Option vorhanden.
* **Edge Wear (ab 0.6.0):** Mindestwinkel 40° statt 30° und Kantenzüge erst ab
  3 % der Modellgröße. Das entfernt rund ein Viertel der Kanten (Hauptmann:
  2.848 → 2.059), vor allem kurze Rauschkanten.

![Edge Wear vorher/nachher](images/wear_before_after.jpg)
*Edge Wear auf dem Hauptmann (Stylized). Links 0.5.0 (Smart UV Project, 30°),
rechts 0.6.0 (xatlas, 40°, Kantenzüge ab 3 %). Oben auf dem Modell, unten die
Textur.*
* Während eines Cycles-Bakes reagiert Blender nicht (der Bake-Operator
  blockiert). Abbrechen mit ESC wirkt erst zwischen zwei Maps.


## Edge Wear „Worn“ (ab 0.11.0, Standard)

![Edge Wear: Soft, Worn](images/wear_worn.jpg)

* **Klare Linien:** Statt eines weichen Verlaufs wird jede Linie mit einem nur
  einen Texel breiten Kantenübergang gezeichnet (scharf, nicht verschwommen).
* **Wie Cavity-Shading:** Kanten ab 15° bekommen eine Linie; Dicke und
  Helligkeit wachsen mit dem Kantenwinkel bis zur vollen Stärke bei 70°.
* **Abgenutzt:** Dicke, Deckkraft und abgeplatzte Lücken wechseln entlang der
  Kante über ein 3D-Rauschen der Position (*Wear Variation*, 0 = gleichmäßig;
  Standard ab 0.12: 1,0, in 0.11: 0,7).
  Da das Rauschen von der Position und nicht von der einzelnen Kante abhängt,
  gibt es an Ecken keine Sprünge.
* **Ecken:** Wo mindestens drei Außenkanten zusammentreffen, entsteht ein
  heller Eckpunkt von etwa Linienbreite; in seiner Nähe gibt es keine Lücken,
  sodass die Linien sauber zusammenlaufen.
* **Unverändert:** die Curvature Map (sie nutzt weiter die Kanten ab 0,6981 rad
  ≈ 40° und das Band von 0,6 % der Modellgröße), alle anderen Maps und
  Funktionen. Regressionstest gegen 0.8.0: Abweichungen nur bei den
  Edge-Wear-Pixeln und den Edge-Wear-Einstellungen (*Wear Style*, *Wear
  Variation* neu; *Wear Width* 0,6 → 0,4 %; *Wear Edge Angle* 40° → 15°).
* **Bisheriger Stil:** *Wear Style → Soft* mit *Wear Width* 0,6 % und
  *Wear Edge Angle* 40° ergibt die Maske von 0.10.


## Ambient Occlusion vom Ergebnis (ab 0.12.0, Standard)

![AO-Varianten](images/ao_variants.jpg)
*Oben AO × rote Grundfarbe, unten nur die Maske (zur Anzeige aufgehellt).
Von links: 1 bis 0.11 (Original, 20 %, 64 Samples) · 2 Original, 6 % ·
3 Ergebnis, 6 % · 4 Ergebnis, 6 %, geglättet (neuer Standard) ·
5 Ergebnis, 12 %, geglättet.*

* **AO Source = Result:** Die AO wird vom optimierten Netz selbst gebacken
  (Cycles, ohne „Selected to Active“). Die Schatten folgen den Facetten und
  den Spalten zwischen den Platten; die runden Details des Originals, die zum
  kantigen Look nicht passen, fallen weg.
* **AO Distance 6 %** (bis 0.11: 20 %), **AO Samples 256** (bis 0.11: 64).
* **AO Smoothing 2:** Gauß-Glättung mit 2 Texeln (bei 1024 px, mit der
  Auflösung skaliert), nur innerhalb der UV-Inseln, danach wird der Rand neu
  aufgefüllt. Gemessen an der Stylized-Figur: Rauschen 5-mal geringer.
* **Zeit:** praktisch unverändert (Hauptmann, Stylized: 1024 px 19,5 s statt
  18,0 s; 2048 px 68,7 s statt 66,1 s; Smart: 21,3 s statt 19,3 s bzw.
  75,2 s statt 70,9 s).
* **Bisheriges Verhalten:** *AO Source → Original*, *AO Distance* 20 %,
  *AO Samples* 64, *AO Smoothing* 0.
* **Regressionstest:** Abweichungen gegenüber 0.8.0 nur bei den AO-Pixeln und
  -Einstellungen (sowie den Edge-Wear-Änderungen aus 0.11). Neue Baseline:
  `tests/regression/baseline_v0.12.0.json`.


## Seams an den Bauteilen (ab 0.12.0, Standard)

Option **Seams at Segments** (nur xatlas): Die UVs werden pro erkanntem Bauteil
(Attribut `SR_Segment`, fehlt es, wird es auf dem Ergebnis automatisch berechnet)
erzeugt. Keine UV-Insel reicht über eine Bauteilgrenze.

Gemessen an den 5.000-Dreiecke-Ergebnissen, 1024 px (ohne → mit Bauteil-Seams):

| Modell | Modus | Inseln | Genutzte Fläche | Naht in konkaven Spalten | Naht auf glatten Flächen |
|---|---|---|---|---|---|
| dorfwachen_hauptmann | smart | 277 → 319 | 54,8 → 55,1 % | 31,6 → 37,4 % | 20,2 → 16,4 % |
| dorfwachen_hauptmann | stylized | 304 → 348 | 56,7 → 56,5 % | 32,3 → 38,9 % | 14,7 → 11,5 % |
| luchsspaeher | smart | 378 → 400 | 51,4 → 51,5 % | 27,1 → 31,9 % | 28,4 → 22,8 % |
| luchsspaeher | stylized | 382 → 411 | 51,8 → 52,1 % | 26,0 → 29,7 % | 16,9 → 14,3 % |

Anteil der Nahtlänge an der gesamten Kantenlänge. Gespiegelte Dreiecke: 0 in allen Fällen.

![UV-Inseln ohne und mit Bauteil-Seams](images/uv_seams.jpg)
*Hauptmann, Stylized: links ohne, rechts mit Bauteil-Seams (je vorne und hinten, eine Farbe je UV-Insel).*

Grenze: xatlas teilt jedes Bauteil weiter in kleinere Inseln, damit die Textur
wenig verzerrt. Gliedmaßen wie der Arm bestehen deshalb weiterhin aus mehreren
Inseln.

## Normal Map entfernt (0.12.0)

Die Tangent-Space Normal Map vom Original ist entfernt. Sie hat die runde
Schattierung des Originals auf die facettierte Figur übertragen. Getestete
Alternativen („nur feine Details“) haben nicht überzeugt.

## UV-Mapping und Curvature ab 0.13.0

Neue UV-Methoden *Optimized xatlas* und *Component-aware Unwrap* sowie die
Curvature-Modi *Signed*, *Sharp* und *Broad*: siehe
[UV_MAPPING.md](UV_MAPPING.md) und [CURVATURE.md](CURVATURE.md). Die
Standardwerte und alle bisherigen Maps sind unverändert (Regressionstest).
Neu im Bake-Bericht: gemessene UV-Qualität (Inseln, Nähte, Verzerrung,
Überlappung, Auslastung) für jedes Layout, auch für Legacy.
