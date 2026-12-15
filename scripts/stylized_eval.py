"""Stylized Low Poly evaluation on the Meshy models in the repository root.

For each FBX and target count:

* Stylized Low Poly with default settings and the quality loop enabled
  (12 views), i.e. exactly what the "Optimize Mesh" button does;
* Smart Reduction at the same final triangle count (no quality loop);
* Blender Decimate at the same triangle count.

All three are measured against the original with the same validation
settings; flatness is measured with ``stylization.facet_statistics``.
Writes docs/STYLIZED.md and docs/stylized.json.

Usage: python scripts/stylized_eval.py
"""

import json
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = types.ModuleType("smart_retopo")
pkg.__path__ = [os.path.join(ROOT, "smart_retopo")]
sys.modules["smart_retopo"] = pkg

import bpy  # noqa: E402

from smart_retopo.backends import blender_backend as bb  # noqa: E402
from smart_retopo.core import mesh_analysis as ma  # noqa: E402
from smart_retopo.core import optimization_loop as ol  # noqa: E402
from smart_retopo.core import stylization as st  # noqa: E402
from smart_retopo.core import validation as va  # noqa: E402

TARGETS = (3000, 5000, 8000)
KEYS = ("silhouette_iou_min", "contour_dev_mean_pct", "chamfer_pct", "p95_distance_pct", "hausdorff_pct",
        "surface_normal_dev_deg", "degenerate_triangles", "lost_islands")


def main():
    vs = va.ValidationSettings(n_views=12, resolution=192, n_samples=40000)
    rows = []
    for f in sorted(os.listdir(ROOT)):
        if not f.lower().endswith(".fbx"):
            continue
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=os.path.join(ROOT, f))
        obj = [o for o in bpy.context.scene.objects if o.type == "MESH"][0]
        tm, _ = bb.mesh_to_trimesh(obj)
        label = f.replace("Meshy_AI_", "").split("_roh")[0].split("_2026")[0]
        cache = {}
        for t in TARGETS:
            s = ol.OptimizeSettings()
            s.simplify.target_tris = t
            s.stylize = st.StylizeSettings()
            s.quality.min_silhouette_iou = 0.95   # add-on default for this mode
            t0 = time.perf_counter()
            r = ma.run(ol.optimize(tm, s))
            sty_sec = time.perf_counter() - t0
            n = r.mesh.n_tris
            s2 = ol.OptimizeSettings()
            s2.simplify.target_tris = n
            s2.quality.enabled = False
            t0 = time.perf_counter()
            r2 = ma.run(ol.optimize(tm, s2))
            sr_sec = time.perf_counter() - t0
            dec, _, dec_sec = bb.decimate_reference(tm, n)
            row = {"model": label, "target": t, "triangles": n, "warnings": r.warnings,
                   "candidates": [(c.triangles, c.passed) for c in r.candidates]}
            for tag, mesh, sec in (("sty", r.mesh, sty_sec), ("sr", r2.mesh, sr_sec), ("dec", dec, dec_sec)):
                m = ma.run(va.compare(tm, mesh, vs, cache))
                row[tag] = {k: m[k] for k in KEYS}
                row[tag].update(st.facet_statistics(mesh))
                row[tag]["triangles"] = mesh.n_tris
                row[tag]["seconds"] = sec
            row["sty"]["detail_filter_p95_pct"] = r.stylization["timings"].get("detail_filter_p95_pct")
            rows.append(row)
            print(label, t, n, {k: round(v, 4) if isinstance(v, float) else v for k, v in row["sty"].items()},
                  flush=True)
    with open(os.path.join(ROOT, "docs", "stylized.json"), "w") as fh:
        json.dump({"blender": bpy.app.version_string, "rows": rows}, fh, indent=1, default=float)
    write_md(rows)


def write_md(rows):
    lines = [
        "# Stylized Low Poly – Messwerte",
        "",
        f"Erzeugt mit `scripts/stylized_eval.py`, Blender {bpy.app.version_string}, Standardeinstellungen "
        "(Surface Flattening 0,5, Facet Strength 0,5, Small Detail Removal 0,5, Minimum Feature Size 1 %), "
        "Qualitätsschleife aktiv (12 Ansichten, Silhouette mindestens 0,95, Flächenabweichung höchstens 1 %).",
        "",
        "Smart Reduction (SR) und Decimate (DEC) werden mit derselben Dreieckszahl erzeugt, die der "
        "Stylized-Modus (STY) am Ende tatsächlich ausgibt. Alle Werte sind gegen das unveränderte Original "
        "gemessen. Abweichungen in % der Bounding-Box-Diagonale.",
        "",
        "**Flache Facetten** = Gruppen benachbarter Dreiecke, deren Normalen weniger als 2° voneinander "
        "abweichen. **Fläche in Mehrfach-Facetten** = Anteil der Oberfläche, der in solchen Gruppen aus "
        "mindestens zwei Dreiecken liegt (höher = großflächiger, kantiger Look).",
        "",
        "Der Stylized-Modus weicht absichtlich stärker vom Original ab (Falten und kleine Unebenheiten "
        "werden entfernt). Die Spalte *Filter allein* zeigt, wie viel davon schon der Detailfilter "
        "verursacht.",
        "",
        "| Modell | Ziel | Dreiecke | Methode | flache Facetten | Fläche in Mehrfach-Facetten | IoU min | "
        "Chamfer % | p95 % | Hausdorff % | Zeit s |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        for tag, name in (("sty", "STY"), ("sr", "SR"), ("dec", "DEC")):
            m = r[tag]
            lines.append(
                f"| {r['model']} | {r['target']} | {m['triangles']} | {name} | {m['flat_facets']} | "
                f"{100 * m['area_in_multi_triangle_facets']:.0f} % | {m['silhouette_iou_min']:.4f} | "
                f"{m['chamfer_pct']:.3f} | {m['p95_distance_pct']:.3f} | {m['hausdorff_pct']:.3f} | "
                f"{m['seconds']:.1f} |")
    lines += ["", "## Qualitätsschleife und Warnungen (Stylized)", ""]
    for r in rows:
        cand = ", ".join(f"{n} {'ok' if p else 'nicht ok'}" for n, p in r["candidates"])
        fp = r["sty"].get("detail_filter_p95_pct")
        lines.append(f"- **{r['model']} {r['target']}**: Kandidaten {cand}; Detailfilter allein p95 "
                     f"{fp:.3f} %." if fp is not None else f"- **{r['model']} {r['target']}**: Kandidaten {cand}.")
        for w in r["warnings"]:
            lines.append(f"  - Warnung: {w}")
    with open(os.path.join(ROOT, "docs", "STYLIZED.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
