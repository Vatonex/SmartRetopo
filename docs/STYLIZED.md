# Stylized Low Poly – Messwerte

Erzeugt mit `scripts/stylized_eval.py`, Blender 5.3.1, Standardeinstellungen (Surface Flattening 0,5, Facet Strength 0,5, Small Detail Removal 0,5, Minimum Feature Size 1 %), Qualitätsschleife aktiv (12 Ansichten, Silhouette mindestens 0,95, Flächenabweichung höchstens 1 %).

Smart Reduction (SR) und Decimate (DEC) werden mit derselben Dreieckszahl erzeugt, die der Stylized-Modus (STY) am Ende tatsächlich ausgibt. Alle Werte sind gegen das unveränderte Original gemessen. Abweichungen in % der Bounding-Box-Diagonale.

**Flache Facetten** = Gruppen benachbarter Dreiecke, deren Normalen weniger als 2° voneinander abweichen. **Fläche in Mehrfach-Facetten** = Anteil der Oberfläche, der in solchen Gruppen aus mindestens zwei Dreiecken liegt (höher = großflächiger, kantiger Look).

Der Stylized-Modus weicht absichtlich stärker vom Original ab (Falten und kleine Unebenheiten werden entfernt). Die Spalte *Filter allein* zeigt, wie viel davon schon der Detailfilter verursacht.

| Modell | Ziel | Dreiecke | Methode | flache Facetten | Fläche in Mehrfach-Facetten | IoU min | Chamfer % | p95 % | Hausdorff % | Zeit s |
|---|---|---|---|---|---|---|---|---|---|---|
| dorfwachen_hauptmann | 3000 | 3000 | STY | 2110 | 66 % | 0.9778 | 0.185 | 0.515 | 1.183 | 22.6 |
| dorfwachen_hauptmann | 3000 | 3000 | SR | 2706 | 26 % | 0.9915 | 0.061 | 0.169 | 0.653 | 14.4 |
| dorfwachen_hauptmann | 3000 | 2998 | DEC | 2730 | 25 % | 0.9884 | 0.066 | 0.181 | 0.699 | 0.9 |
| dorfwachen_hauptmann | 5000 | 5000 | STY | 3262 | 73 % | 0.9819 | 0.132 | 0.362 | 0.924 | 23.8 |
| dorfwachen_hauptmann | 5000 | 5000 | SR | 4383 | 33 % | 0.9940 | 0.035 | 0.097 | 0.506 | 15.5 |
| dorfwachen_hauptmann | 5000 | 5000 | DEC | 4382 | 31 % | 0.9936 | 0.041 | 0.110 | 0.334 | 1.1 |
| dorfwachen_hauptmann | 8000 | 8000 | STY | 4860 | 77 % | 0.9878 | 0.093 | 0.256 | 0.854 | 23.7 |
| dorfwachen_hauptmann | 8000 | 8000 | SR | 6842 | 39 % | 0.9955 | 0.023 | 0.063 | 0.211 | 15.8 |
| dorfwachen_hauptmann | 8000 | 8000 | DEC | 6878 | 37 % | 0.9959 | 0.028 | 0.074 | 0.295 | 0.9 |
| luchsspaeher | 3000 | 5466 | STY | 4159 | 56 % | 0.9559 | 0.147 | 0.403 | 0.818 | 28.4 |
| luchsspaeher | 3000 | 5466 | SR | 5063 | 19 % | 0.9860 | 0.035 | 0.091 | 0.252 | 15.0 |
| luchsspaeher | 3000 | 5466 | DEC | 5065 | 20 % | 0.9866 | 0.039 | 0.101 | 0.295 | 0.9 |
| luchsspaeher | 5000 | 5000 | STY | 3366 | 70 % | 0.9631 | 0.119 | 0.334 | 0.756 | 24.9 |
| luchsspaeher | 5000 | 5000 | SR | 4633 | 18 % | 0.9858 | 0.038 | 0.099 | 0.317 | 15.7 |
| luchsspaeher | 5000 | 5000 | DEC | 4640 | 19 % | 0.9863 | 0.042 | 0.108 | 0.301 | 1.0 |
| luchsspaeher | 8000 | 8000 | STY | 4918 | 76 % | 0.9716 | 0.085 | 0.236 | 0.589 | 24.5 |
| luchsspaeher | 8000 | 8000 | SR | 7290 | 22 % | 0.9903 | 0.025 | 0.064 | 0.201 | 14.1 |
| luchsspaeher | 8000 | 8000 | DEC | 7324 | 22 % | 0.9908 | 0.028 | 0.071 | 0.202 | 0.6 |

## Qualitätsschleife und Warnungen (Stylized)

- **dorfwachen_hauptmann 3000**: Kandidaten 3000 ok; Detailfilter allein p95 0.029 %.
- **dorfwachen_hauptmann 5000**: Kandidaten 5000 ok; Detailfilter allein p95 0.029 %.
- **dorfwachen_hauptmann 8000**: Kandidaten 8000 ok; Detailfilter allein p95 0.029 %.
- **luchsspaeher 3000**: Kandidaten 3000 nicht ok, 4050 nicht ok, 5466 ok; Detailfilter allein p95 0.037 %.
  - Warnung: Triangle count raised from 3000 to 5466 to meet the quality thresholds.
- **luchsspaeher 5000**: Kandidaten 5000 ok; Detailfilter allein p95 0.037 %.
- **luchsspaeher 8000**: Kandidaten 8000 ok; Detailfilter allein p95 0.037 %.
