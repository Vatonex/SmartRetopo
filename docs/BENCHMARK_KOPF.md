# Kopfbereich: SmartRetopo vs. Decimate

Erzeugt mit `scripts/head_eval.py` am 2026-12-15 (Blender 5.3.1).
Kopfbereich = oberste 14 % der Figurhöhe. Abstand = Abstand dicht abgetasteter Punkte der Originaloberfläche zum reduzierten Mesh, in % der Bounding-Box-Diagonale. Beide Verfahren mit identischer Gesamt-Dreieckszahl; SmartRetopo mit Standardeinstellungen.

| Modell | Dreiecke | Kopf-Abstand Ø SR / Decimate | Kopf-Abstand 95 % SR / Decimate | Dreiecke im Kopf SR / Decimate |
|---|---:|---:|---:|---:|
| dorfwachen_hauptmann | 3,000 / 2,998 | **0.0616** / 0.0829 | 0.1698 / 0.2097 | 322 / 245 |
| dorfwachen_hauptmann | 5,000 / 5,000 | **0.0321** / 0.0543 | 0.0827 / 0.1405 | 538 / 425 |
| dorfwachen_hauptmann | 8,000 / 8,000 | **0.0222** / 0.0350 | 0.0563 / 0.0919 | 855 / 667 |
| luchsspaeher | 3,000 / 2,998 | **0.0430** / 0.0630 | 0.1070 / 0.1606 | 182 / 126 |
| luchsspaeher | 5,000 / 5,000 | **0.0290** / 0.0363 | 0.0711 / 0.0927 | 296 / 210 |
| luchsspaeher | 8,000 / 8,000 | **0.0180** / 0.0274 | 0.0430 / 0.0700 | 500 / 335 |
