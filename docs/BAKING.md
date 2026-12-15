# Baking – Messwerte (Phase 5)

Gemessen mit `scripts/bake_eval.py` (Blender 5.3.1 als Python-Modul, Cycles auf der CPU, Hintergrundmodus) an den beiden Meshy-Modellen im Repository. Ergebnis jeweils mit 5.000 Dreiecken. Alle vier Maps mit den Standardeinstellungen des Add-ons (AO 64 Samples, Kanten aus dem Ergebnis). Die UVs werden beim ersten Durchlauf (1024 px) mit *Planar Charts* erzeugt und für 512 und 2048 px weiterverwendet. Die Zeiten schwanken zwischen Läufen auf derselben Maschine um bis zu etwa 50 % (gemeinsam genutzte Cloud-CPU).

## Zeiten in Sekunden

| Modell | Modus | Auflösung | UVs | Normal | AO | Kanten-Maps | Gesamt |
|---|---|---|---|---|---|---|---|
| dorfwachen_hauptmann | smart | 1024 | 2.2 | 1.6 | 16.8 | 1.7 | 22.8 |
| dorfwachen_hauptmann | smart | 512 | 0.0 | 0.6 | 5.2 | 1.3 | 7.3 |
| dorfwachen_hauptmann | smart | 2048 | 0.0 | 6.8 | 66.8 | 3.2 | 78.1 |
| dorfwachen_hauptmann | stylized | 1024 | 3.6 | 1.8 | 16.6 | 1.1 | 23.4 |
| dorfwachen_hauptmann | stylized | 512 | 0.0 | 0.6 | 4.7 | 0.9 | 6.4 |
| dorfwachen_hauptmann | stylized | 2048 | 0.0 | 6.3 | 65.4 | 3.1 | 75.9 |
| luchsspaeher | smart | 1024 | 3.3 | 1.7 | 14.7 | 1.3 | 21.4 |
| luchsspaeher | smart | 512 | 0.0 | 0.6 | 4.3 | 1.1 | 6.1 |
| luchsspaeher | smart | 2048 | 0.0 | 6.5 | 59.7 | 3.6 | 71.2 |
| luchsspaeher | stylized | 1024 | 2.7 | 1.6 | 13.5 | 1.9 | 20.2 |
| luchsspaeher | stylized | 512 | 0.0 | 0.6 | 4.3 | 0.9 | 6.1 |
| luchsspaeher | stylized | 2048 | 0.0 | 6.1 | 54.1 | 3.2 | 64.4 |

## Erzeugte UVs (Planar Charts)

| Modell | Modus | Inseln | genutzte Texturfläche | Texeldichte p5 / p95 | gespiegelte Dreiecke | Kanten (davon konvex) |
|---|---|---|---|---|---|---|
| dorfwachen_hauptmann | smart | 358 | 58 % | 0.73 / 1.18 | 0.04 % | 2848 (1545) |
| dorfwachen_hauptmann | stylized | 323 | 57 % | 0.56 / 1.22 | 0.52 % | 2628 (1565) |
| luchsspaeher | smart | 372 | 56 % | 0.65 / 1.18 | 0.24 % | 2842 (1686) |
| luchsspaeher | stylized | 343 | 54 % | 0.37 / 1.20 | 0.86 % | 2696 (1736) |

Zum Vergleich Blenders *Smart UV Project* (gleiches Packen, gleicher Inselabstand) auf denselben Netzen:

| Modell | Modus | Inseln | genutzte Texturfläche | Texeldichte p5 / p95 | gespiegelte Dreiecke |
|---|---|---|---|---|---|
| dorfwachen_hauptmann | smart | 599 | 63 % | 0.78 / 1.13 | 0.00 % |
| dorfwachen_hauptmann | stylized | 523 | 63 % | 0.78 / 1.16 | 0.00 % |
| luchsspaeher | smart | 730 | 59 % | 0.80 / 1.18 | 0.00 % |
| luchsspaeher | stylized | 601 | 59 % | 0.80 / 1.18 | 0.00 % |

Texeldichte: Verhältnis von UV-Fläche zu 3D-Fläche je Dreieck, geteilt durch den Median (1,0 = überall gleich scharf).

![Luchsspäher, Stylized Low Poly, 5.000 Dreiecke](images/bake_luchsspaeher.jpg)
*Links ohne Maps, Mitte mit Normal Map + AO + Edge Wear, rechts nur AO + Edge Wear
(Edge Wear hellt die Kanten auf). Cycles-Render, einfarbiges Material.*

## Beobachtungen

* **Normal Map und Stylized Low Poly vertragen sich schlecht.** Die Normal Map
  überträgt die runde Schattierung des Originals und lässt die Facetten
  verschwinden (Bild Mitte). Für den facettierten Look nur AO, Curvature und
  Edge Wear verwenden (Bild rechts). Das Add-on gibt dazu nach dem Baken eine
  Warnung aus, wenn das Ergebnis aus dem Stylized-Modus stammt.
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
* **UVs:** Blenders Smart UV Project (Standard) nutzt etwas mehr Texturfläche,
  hat keine gespiegelten Dreiecke und eine gleichmäßigere Texeldichte. Die
  eigene Aufteilung *Planar Charts* erzeugt rund 40 % weniger Inseln und damit
  weniger Nähte, hat aber bis zu 0,9 % überlappende Dreiecke.
* Während eines Cycles-Bakes reagiert Blender nicht (der Bake-Operator
  blockiert). Abbrechen mit ESC wirkt erst zwischen zwei Maps.
