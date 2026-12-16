# Signed Curvature Map (ab 0.13.0)

Zusätzliche Curvature-Modi neben der bisherigen Map (*Curvature Mode → Legacy*,
weiterhin Standard). Gemessen mit Blender 5.3.1 im Hintergrundmodus.

## Bedeutung der Grauwerte

| Wert | Bedeutung |
|---|---|
| 0,0 (schwarz) | stark konkav |
| < 0,5 (dunkelgrau) | schwach konkav |
| 0,5 | eben / neutral |
| > 0,5 (hellgrau) | schwach konvex |
| 1,0 (weiß) | stark konvex |

Gespeichert als **16-Bit-PNG**, lineare Daten (in Unreal *sRGB* ausschalten,
Kompression *Masks* oder *Grayscale*). Keine Normierung pro Modell: Ein
Kantenwinkel von 90° / *Curvature Contrast* ist auf jeder Figur voll weiß bzw.
schwarz. Keine Zufallsanteile (die bleiben in der Edge Wear Mask), keine
Normal Map.

Trennung im Material:

```
Convex  = max(0, 2 * Curvature - 1)
Concave = max(0, 1 - 2 * Curvature)
```

## Verfahren

Grundlage ist das **fertige Low-Poly-Modell** (die exportierte Geometrie). Auf
einer facettierten Oberfläche sitzt die gesamte mittlere Krümmung auf den
Kanten: vorzeichenbehafteter Diederwinkel × Kantenlänge. Ebene Facetten und
koplanare Dreieckskanten tragen nichts bei, daher ist das Ergebnis unabhängig
davon, wie eine ebene Fläche trianguliert ist.

1. **Kanten:** vorzeichenbehafteter Diederwinkel jeder Kante (+ konvex,
   − konkav). Kanten unter *Minimum Edge Angle* zählen als eben.
   *Micro Facet Filter* verwirft zusammenhängende gleichsinnige Kantenzüge, die
   kürzer sind als der eingestellte Anteil der Modellgröße.
   *Smoothing Iterations* gleicht die Winkel entlang der Kantenzüge an (gegen
   unruhige KI-Facetten).
2. **Ausbreitung auf die Flächen** im 3D-Raum, nicht als 2D-Unschärfe der
   Textur: Jeder Texel wird an seinem 3D-Punkt ausgewertet als
   `Σ Winkel · P(Abstand quer zur Kante / Breite) · L(Kantenstück um den Punkt)`.
   `P` ist ein Querprofil (Gauß bei *Transition Falloff* 1, schärfer bei
   kleineren Werten), `L` das Linienintegral entlang der Kante (eine lange,
   gerade Kante ergibt genau ihren Winkel; an Ecken addieren sich die Kanten,
   Ecken werden also stärker).
3. **Zwei Skalen:**
   * schmal (*Edge Width*): konvexe und konkave Kanten getrennt, eine Stufe
     zeigt beide;
   * breit (*Curvature Radius*): Netto-Krümmung (konvex minus konkav),
     umgerechnet in die Biegung über einen Radius. Eine wellige, insgesamt
     ebene Fläche bleibt grau, eine Wölbung wird hell.
4. **Kein Übergreifen** auf räumlich nahe, aber getrennte Teile: Eine Kante
   wirkt nur auf Flächen, die über die Oberfläche mit ihr verbunden sind
   (Breitensuche über Nachbarflächen bis zur Reichweite des Profils).
5. **Nicht ausgewertet** (bleiben 0,5): offene Ränder, nicht-manifold Kanten
   und Kanten zwischen Flächen mit widersprüchlicher Orientierung. Doppelte
   Punkte werden vorher zusammengeführt, UV-Nähte, Materialgrenzen und Split
   Normals spielen keine Rolle (es zählt nur die Geometrie).
6. **Anti-Aliasing:** 2 × 2 Abtastpunkte pro Texel für den schmalen Anteil,
   danach Dilatation in den Rand (UV Padding).

## Modi

| Modus | schmal | breit | gedacht für |
|---|---|---|---|
| Signed Curvature | 0,7 | 0,5 | Kantenlinien plus größere Wölbungen |
| Sharp Curvature | 1,0 | – | nur klare Kantenlinien (kantige Low-Poly-Miniaturen) |
| Broad Curvature | – | 1,0 | breite, weiche Bereiche, kleine Facettenkanten heben sich auf |

Standardwerte der neuen Einstellungen: *Edge Width* 0,4 %, *Curvature Radius*
2 %, *Minimum Edge Angle* 10°, *Micro Facet Filter* 1,5 %, *Curvature
Contrast* 1,5 (60° = voll), *Transition Falloff* 0,5, *Smoothing Iterations*
2, *Convex/Concave Strength* 1.

![Curvature-Modi](images/curvature_modes.jpg)
*Hauptmann, Stylized, 5.000 Dreiecke, UVs „Component-aware“, 1024 px. Von
links: Legacy, Signed, Sharp, Broad. Oben als Einfärbung einer roten
Grundfarbe (konvex aufgehellt, konkav abgedunkelt), unten die Map selbst
(unverfälschte Grauwerte).*

## Messwerte

Anteil der Texel: hell (> 0,6), dunkel (< 0,4), neutral (|Wert − 0,5| < 0,01).
Zeit nur für die Curvature Map (CPU).

| Figur | Modus | 512 px | 1024 px | 2048 px | hell | dunkel | neutral |
|---|---|---|---|---|---|---|---|
| Hauptmann | Signed | 18,5 s | 26,9 s | 68,7 s | 44,9 / 44,6 / 44,5 % | 15,2 / 14,9 / 14,8 % | 4,8 / 4,8 / 4,9 % |
| Hauptmann | Sharp | 3,7 s | 7,0 s | 21,2 s | 28,9 / 28,2 / 27,9 % | 16,0 / 15,6 / 15,4 % | 41,3 / 44,0 / 45,0 % |
| Hauptmann | Broad | 13,1 s | 19,8 s | 44,4 s | 54,0 / 54,0 / 54,0 % | 11,3 / 11,3 / 11,3 % | 3,4 / 3,4 / 3,4 % |
| Luchs | Signed | 20,5 s | 33,9 s | 82,2 s | 67,1 / 66,9 / 66,8 % | 9,9 / 9,8 / 9,7 % | 1,9 / 1,9 / 1,9 % |
| Luchs | Sharp | 3,9 s | 8,5 s | 23,5 s | 43,8 / 43,2 / 42,9 % | 13,6 / 13,4 / 13,3 % | 27,2 / 28,9 / 29,6 % |
| Luchs | Broad | 17,6 s | 26,9 s | 61,3 s | 75,8 / 75,8 / 75,8 % | 5,6 / 5,6 / 5,6 % | 1,5 / 1,5 / 1,5 % |

Werte je Zelle: 512 / 1024 / 2048 px. Der schlanke Luchs ist im Maßstab von
2 % der Modellgröße fast überall gewölbt, daher der hohe helle Anteil bei
Broad; mit größerem *Curvature Radius* oder kleinerem *Curvature Contrast*
wird die Map ruhiger.

Die Anteile ändern sich zwischen 512, 1024 und 2048 px um höchstens etwa einen
Prozentpunkt (bei Sharp bis 3,7 Punkte beim neutralen Anteil, weil feine Linien
bei 512 px durch das Anti-Aliasing etwas breiter wirken). Die physische Breite
hängt also nicht von der Auflösung ab.

## Tests (automatisch, `tests/test_uv_curvature.py`)

* ebene Fläche und unregelmäßig triangulierte ebene Fläche: überall exakt 0,5
  (alle drei Modi), offene Ränder ohne Wert;
* Würfel: 48 konvexe Kantenstücke, keine konkaven, koplanare Dreieckskanten
  ignoriert, Flächenmitten neutral, eine 90°-Kante voll weiß;
* Stufe: die innere Kante dunkel, die äußere hell;
* facettierter Zylinder: ebene Seitenflächen neutral; Broad auf dem
  geschlossenen konvexen Körper nirgends dunkel;
* zwei Würfel mit 0,4 % Abstand: kein Übergreifen der Kanten auf den anderen;
* gleicher Wert auf beiden Seiten einer Kante (UV-Naht), gleiche Anteile bei
  128 und 256 px;
* umgedrehtes Dreieck: dessen Kanten werden nicht ausgewertet.

## Vorschau in Blender

*Preview* im Panel *Baking*, dann *Show*:
*Signed Curvature*, *Convex Only*, *Concave Only* (Emission der jeweiligen
Werte) oder *Material Preview* (Grundfarbe × AO, Convex hellt auf, Concave
dunkelt ab, Edge Wear hellt die Kanten auf; die Curvature ist nie mit dem
Normal-Eingang verbunden). Die Vorschau legt eigene Materialien
`SR_Preview_…` an und tauscht nur die Zuweisung. *Bake Material* stellt die
vorherige Zuweisung wieder her, bestehende Materialien werden nicht verändert.

## Einschränkungen

* Die Ausbreitung nutzt den 3D-Abstand zur Kante, beschränkt auf über die
  Oberfläche verbundene Flächen. Auf den an die Kante grenzenden Flächen ist
  das der geodätische Abstand; über weitere Knicke hinweg ist es eine
  Näherung.
* Signed bei 2048 px dauert 70–80 s (Python, CPU). Sharp ist am schnellsten.
* Getestet nur im Hintergrundmodus. Die Vorschau-Schaltflächen sind
  automatisch getestet, aber nicht in der Blender-Oberfläche angesehen.
* Wirkung in Unreal nicht geprüft.
