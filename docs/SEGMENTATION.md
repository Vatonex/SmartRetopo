# Segmentierung – Messwerte

Gemessen mit `scripts/segment_eval.py` (Blender 5.3.1 als Python-Modul, CPU, Hintergrundmodus) an den beiden Meshy-Modellen im Repository. Segmentierung mit den Standardeinstellungen des Add-ons.

## Segmentierung

| Modell | Dreiecke | Segmente | Zwischennetz (s) | Segmentierung (s) | vorgeschlagene Arten |
|---|---|---|---|---|---|
| dorfwachen_hauptmann | 177,518 | 14 | 1.6 | 1.5 | 1× accessory, 1× cloth, 1× head, 2× limb, 8× part, 1× weapon |
| luchsspaeher | 163,504 | 13 | 0.9 | 0.8 | 2× accessory, 1× head, 3× limb, 7× part |

## Testfigur mit bekannten Bauteilen

Synthetische Figur aus 9 Grundkörpern (Rumpf, Kopf, 2 Hörner, 2 Flügel, 2 Beine, Brustplatte), verschmolzen zu einem verrauschten Netz (67.556 Dreiecke). Für jedes echte Bauteil die beste Überdeckung (IoU, flächengewichtet) mit einem gefundenen Segment; 1,0 = perfekt.

| Ziel-Segmente | Multi-View | gefundene Segmente | mittlere IoU | schlechteste IoU | Zeit (s) |
|---|---|---|---|---|---|
| 9 | aus | 9 | 0.844 | 0.264 | 0.4 |
| 9 | an | 9 | 0.847 | 0.265 | 1.2 |
| 12 | aus | 12 | 0.950 | 0.870 | 0.4 |
| 12 | an | 12 | 0.952 | 0.870 | 1.2 |

## Reduktion ohne und mit Segmenten (Smart Reduction, gleiche Dreieckszahl)

Mit Segmenten: Regel gegen Einschnürungen an Segmentgrenzen, Mindestanzahl je Segment und ein zweiter Durchlauf mit fehlerausgleichendem Budget. Abweichungen in % der Modellgröße; „Segment max“ = größte 95-%-Abweichung eines einzelnen Segments.

| Modell | Ziel | Variante | Dreiecke | IoU min | Chamfer | 95 % | Hausdorff | Segment max | Segment Mittel | Kopf | Zeit (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| dorfwachen_hauptmann | 3000 | ohne | 3000 | 0.9915 | 0.0608 | 0.169 | 0.653 | 0.236 | 0.177 | 0.172 | 16.7 |
| dorfwachen_hauptmann | 3000 | mit Segmenten | 3000 | 0.9905 | 0.0615 | 0.169 | 0.678 | 0.199 | 0.169 | 0.180 | 34.1 |
| dorfwachen_hauptmann | 5000 | ohne | 5000 | 0.9940 | 0.0353 | 0.097 | 0.506 | 0.119 | 0.099 | 0.086 | 16.4 |
| dorfwachen_hauptmann | 5000 | mit Segmenten | 5000 | 0.9941 | 0.0356 | 0.097 | 0.356 | 0.110 | 0.096 | 0.088 | 36.9 |
| dorfwachen_hauptmann | 8000 | ohne | 8000 | 0.9955 | 0.0233 | 0.063 | 0.211 | 0.078 | 0.065 | 0.056 | 17.4 |
| dorfwachen_hauptmann | 8000 | mit Segmenten | 8000 | 0.9955 | 0.0235 | 0.063 | 0.207 | 0.072 | 0.064 | 0.056 | 32.1 |
| luchsspaeher | 3000 | ohne | 3000 | 0.9794 | 0.0611 | 0.158 | 0.477 | 0.185 | 0.158 | 0.148 | 15.7 |
| luchsspaeher | 3000 | mit Segmenten | 3000 | 0.9792 | 0.0616 | 0.160 | 0.468 | 0.178 | 0.154 | 0.147 | 28.1 |
| luchsspaeher | 5000 | ohne | 5000 | 0.9858 | 0.0380 | 0.099 | 0.317 | 0.112 | 0.098 | 0.089 | 16.6 |
| luchsspaeher | 5000 | mit Segmenten | 5000 | 0.9858 | 0.0380 | 0.098 | 0.317 | 0.107 | 0.097 | 0.090 | 31.6 |
| luchsspaeher | 8000 | ohne | 8000 | 0.9903 | 0.0250 | 0.064 | 0.201 | 0.071 | 0.065 | 0.060 | 15.9 |
| luchsspaeher | 8000 | mit Segmenten | 8000 | 0.9904 | 0.0252 | 0.065 | 0.195 | 0.071 | 0.065 | 0.060 | 27.4 |
