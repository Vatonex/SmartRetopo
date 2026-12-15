# Segmentierung – Messwerte

Gemessen mit `scripts/segment_eval.py` (Blender 5.3.1 als Python-Modul, CPU, Hintergrundmodus) an den beiden Meshy-Modellen im Repository. Segmentierung mit den Standardeinstellungen des Add-ons.

## Segmentierung

| Modell | Dreiecke | Segmente | Zwischennetz (s) | Segmentierung (s) | vorgeschlagene Arten |
|---|---|---|---|---|---|
| dorfwachen_hauptmann | 177,518 | 14 | 1.1 | 1.0 | 1× accessory, 1× cloth, 1× head, 2× limb, 9× part |
| luchsspaeher | 163,504 | 13 | 0.9 | 1.3 | 2× accessory, 1× head, 3× limb, 7× part |

## Reduktion ohne und mit Segmenten (Smart Reduction, gleiche Dreieckszahl)

Mit Segmenten: Regel gegen Einschnürungen an Segmentgrenzen, Mindestanzahl je Segment und ein zweiter Durchlauf mit fehlerausgleichendem Budget. Abweichungen in % der Modellgröße; „Segment max“ = größte 95-%-Abweichung eines einzelnen Segments.

| Modell | Ziel | Variante | Dreiecke | IoU min | Chamfer | 95 % | Hausdorff | Segment max | Segment Mittel | Kopf | Zeit (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| dorfwachen_hauptmann | 3000 | ohne | 3000 | 0.9915 | 0.0608 | 0.169 | 0.653 | 0.236 | 0.177 | 0.172 | 15.5 |
| dorfwachen_hauptmann | 3000 | mit Segmenten | 3000 | 0.9905 | 0.0615 | 0.169 | 0.678 | 0.199 | 0.169 | 0.180 | 29.2 |
| dorfwachen_hauptmann | 5000 | ohne | 5000 | 0.9940 | 0.0353 | 0.097 | 0.506 | 0.119 | 0.099 | 0.086 | 15.3 |
| dorfwachen_hauptmann | 5000 | mit Segmenten | 5000 | 0.9941 | 0.0356 | 0.097 | 0.356 | 0.110 | 0.096 | 0.088 | 30.8 |
| dorfwachen_hauptmann | 8000 | ohne | 8000 | 0.9955 | 0.0233 | 0.063 | 0.211 | 0.078 | 0.065 | 0.056 | 15.7 |
| dorfwachen_hauptmann | 8000 | mit Segmenten | 8000 | 0.9955 | 0.0235 | 0.063 | 0.207 | 0.072 | 0.064 | 0.056 | 30.7 |
| luchsspaeher | 3000 | ohne | 3000 | 0.9794 | 0.0611 | 0.158 | 0.477 | 0.185 | 0.158 | 0.148 | 14.8 |
| luchsspaeher | 3000 | mit Segmenten | 3000 | 0.9792 | 0.0616 | 0.160 | 0.468 | 0.178 | 0.154 | 0.147 | 31.7 |
| luchsspaeher | 5000 | ohne | 5000 | 0.9858 | 0.0380 | 0.099 | 0.317 | 0.112 | 0.098 | 0.089 | 14.5 |
| luchsspaeher | 5000 | mit Segmenten | 5000 | 0.9858 | 0.0380 | 0.098 | 0.317 | 0.107 | 0.097 | 0.090 | 27.6 |
| luchsspaeher | 8000 | ohne | 8000 | 0.9903 | 0.0250 | 0.064 | 0.201 | 0.071 | 0.065 | 0.060 | 17.3 |
| luchsspaeher | 8000 | mit Segmenten | 8000 | 0.9904 | 0.0252 | 0.065 | 0.195 | 0.071 | 0.065 | 0.060 | 30.1 |
