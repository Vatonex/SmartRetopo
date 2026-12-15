# Rebuild Topology – Messwerte

Erzeugt mit `scripts/rebuild_eval.py`, Blender 5.3.1, Standardeinstellungen (Adaptive Density 0,6, 6 Iterationen), Qualitätsschleife aktiv (12 Ansichten, Silhouette mindestens 0,97, Flächenabweichung höchstens 1 %).

**RB** = Rebuild Topology (Dreiecke), **QF** = Rebuild mit QuadriFlow-Quads (gleiches Budget, für die Messung trianguliert, ohne Qualitätsschleife), **SR** = Smart Reduction und **DEC** = Blender Decimate mit der Dreieckszahl, die RB tatsächlich erzeugt hat. Abweichungen in % der Bounding-Box-Diagonale, gemessen gegen das unveränderte Original.

**Dreiecksqualität** 1 = gleichseitig, 0 = entartet (Mittelwert). **Valenz 6** = Anteil der inneren Punkte mit genau 6 Nachbarn (regelmäßiges Netz).

| Modell | Ziel | Methode | Dreiecke | Dreiecksqualität | Valenz 6 | IoU min | Chamfer % | p95 % | Hausdorff % | Zeit s |
|---|---|---|---|---|---|---|---|---|---|---|
| dorfwachen_hauptmann | 3000 | RB | 3308 | 0.69 | 53 % | 0.9865 | 0.077 | 0.211 | 0.744 | 20.3 |
| dorfwachen_hauptmann | 3000 | QF | 2780 (1390 Quads) | 0.82 | 38 % | 0.9454 | 0.235 | 0.721 | 5.704 | 16.2 |
| dorfwachen_hauptmann | 3000 | SR | 3308 | 0.66 | 28 % | 0.9922 | 0.055 | 0.151 | 0.491 | 16.5 |
| dorfwachen_hauptmann | 3000 | DEC | 3306 | 0.65 | 28 % | 0.9900 | 0.060 | 0.163 | 0.699 | 1.2 |
| dorfwachen_hauptmann | 5000 | RB | 5266 | 0.71 | 55 % | 0.9897 | 0.052 | 0.141 | 0.499 | 21.8 |
| dorfwachen_hauptmann | 5000 | QF | 4666 (2333 Quads) | 0.82 | 38 % | 0.9558 | 0.166 | 0.538 | 5.462 | 19.8 |
| dorfwachen_hauptmann | 5000 | SR | 5266 | 0.65 | 28 % | 0.9944 | 0.033 | 0.091 | 0.365 | 19.3 |
| dorfwachen_hauptmann | 5000 | DEC | 5266 | 0.65 | 26 % | 0.9941 | 0.039 | 0.105 | 0.329 | 1.1 |
| dorfwachen_hauptmann | 8000 | RB | 8098 | 0.72 | 56 % | 0.9918 | 0.035 | 0.097 | 0.290 | 25.8 |
| dorfwachen_hauptmann | 8000 | QF | 7668 (3834 Quads) | 0.82 | 37 % | 0.9682 | 0.115 | 0.383 | 5.574 | 22.1 |
| dorfwachen_hauptmann | 8000 | SR | 8098 | 0.65 | 28 % | 0.9955 | 0.023 | 0.062 | 0.203 | 18.0 |
| dorfwachen_hauptmann | 8000 | DEC | 8098 | 0.64 | 27 % | 0.9959 | 0.028 | 0.073 | 0.295 | 1.4 |
| luchsspaeher | 3000 | RB | 3466 | 0.69 | 48 % | 0.9726 | 0.064 | 0.168 | 0.994 | 23.6 |
| luchsspaeher | 3000 | QF | 2592 (1296 Quads) | 0.79 | 34 % | 0.9023 | 0.222 | 0.743 | 6.317 | 17.5 |
| luchsspaeher | 3000 | SR | 3466 | 0.66 | 27 % | 0.9831 | 0.053 | 0.139 | 0.468 | 17.2 |
| luchsspaeher | 3000 | DEC | 3466 | 0.66 | 27 % | 0.9813 | 0.060 | 0.153 | 0.438 | 1.2 |
| luchsspaeher | 5000 | RB | 5468 | 0.71 | 53 % | 0.9806 | 0.043 | 0.113 | 0.477 | 23.2 |
| luchsspaeher | 5000 | QF | 4288 (2144 Quads) | 0.79 | 37 % | 0.9199 | 0.183 | 0.613 | 5.329 | 18.6 |
| luchsspaeher | 5000 | SR | 5468 | 0.66 | 29 % | 0.9860 | 0.035 | 0.091 | 0.252 | 19.4 |
| luchsspaeher | 5000 | DEC | 5466 | 0.66 | 28 % | 0.9866 | 0.039 | 0.101 | 0.295 | 0.8 |
| luchsspaeher | 8000 | RB | 8340 | 0.72 | 57 % | 0.9855 | 0.031 | 0.079 | 0.481 | 28.5 |
| luchsspaeher | 8000 | QF | 6546 (3273 Quads) | 0.81 | 37 % | 0.9243 | 0.131 | 0.449 | 4.512 | 18.8 |
| luchsspaeher | 8000 | SR | 8340 | 0.67 | 31 % | 0.9904 | 0.024 | 0.062 | 0.195 | 17.4 |
| luchsspaeher | 8000 | DEC | 8340 | 0.66 | 28 % | 0.9906 | 0.027 | 0.069 | 0.202 | 0.9 |

## Qualitätsschleife und Warnungen (RB)

- **dorfwachen_hauptmann 3000**: Kandidaten 3308 ok.
  - Warnung: 7 vertices could not be projected safely onto the original surface and kept their position.
- **dorfwachen_hauptmann 5000**: Kandidaten 5266 ok.
  - Warnung: 1 vertices could not be projected safely onto the original surface and kept their position.
- **dorfwachen_hauptmann 8000**: Kandidaten 8098 ok.
  - Warnung: 3 vertices could not be projected safely onto the original surface and kept their position.
- **luchsspaeher 3000**: Kandidaten 3466 ok.
  - Warnung: 1 vertices could not be projected safely onto the original surface and kept their position.
  - Warnung: Remeshing produced 3466 triangles for a budget of 3000.
- **luchsspaeher 5000**: Kandidaten 5468 ok.
  - Warnung: 1 vertices could not be projected safely onto the original surface and kept their position.
- **luchsspaeher 8000**: Kandidaten 8340 ok.
  - Warnung: 1 vertices could not be projected safely onto the original surface and kept their position.
