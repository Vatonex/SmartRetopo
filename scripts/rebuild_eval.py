"""Rebuild Topology evaluation on the Meshy models in the repository root.

For each FBX and target count:

* Rebuild Topology (triangles) with default settings and the quality loop
  enabled (12 views), i.e. what the "Optimize Mesh" button does;
* Rebuild Topology with QuadriFlow quads (same budget, no quality loop);
* Smart Reduction and Blender Decimate at the triangle count the rebuild
  actually produced.

All are measured against the original with the same validation settings;
triangle shape and valence with ``remeshing.mesh_quality_stats``.
Writes docs/REBUILD.md and docs/rebuild.json.

Usage: python scripts/rebuild_eval.py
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
from smart_retopo.backends.quadriflow_backend import quadriflow_remesher  # noqa: E402
from smart_retopo.core import remeshing as rm  # noqa: E402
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
            s.rebuild = rm.RemeshSettings()
            t0 = time.perf_counter()
            r = ma.run(ol.optimize(tm, s))
            rb_sec = time.perf_counter() - t0
            n = r.mesh.n_tris
            sq = ol.OptimizeSettings()
            sq.simplify.target_tris = t
            sq.quality.enabled = False
            sq.rebuild = rm.RemeshSettings()
            t0 = time.perf_counter()
            try:
                rq = ma.run(ol.optimize(tm, sq, None, quadriflow_remesher))
                qf = (rq.mesh, time.perf_counter() - t0, len(rq.polygons))
            except RuntimeError as exc:
                qf = None
                print("QuadriFlow failed:", exc)
            s2 = ol.OptimizeSettings()
            s2.simplify.target_tris = n
            s2.quality.enabled = False
            t0 = time.perf_counter()
            r2 = ma.run(ol.optimize(tm, s2))
            sr_sec = time.perf_counter() - t0
            dec, _, dec_sec = bb.decimate_reference(tm, n)
            row = {"model": label, "target": t, "triangles": n, "warnings": r.warnings,
                   "candidates": [(c.triangles, c.passed) for c in r.candidates]}
            meshes = [("rb", r.mesh, rb_sec), ("sr", r2.mesh, sr_sec), ("dec", dec, dec_sec)]
            if qf is not None:
                meshes.insert(1, ("qf", qf[0], qf[1]))
            for tag, mesh, sec in meshes:
                m = ma.run(va.compare(tm, mesh, vs, cache))
                row[tag] = {k: m[k] for k in KEYS}
                row[tag].update(rm.mesh_quality_stats(mesh))
                row[tag]["triangles"] = mesh.n_tris
                row[tag]["seconds"] = sec
            if qf is not None:
                row["qf"]["quads"] = qf[2]
            rows.append(row)
            print(label, t, n, {k: round(v, 4) if isinstance(v, float) else v for k, v in row["rb"].items()},
                  flush=True)
    with open(os.path.join(ROOT, "docs", "rebuild.json"), "w") as fh:
        json.dump({"blender": bpy.app.version_string, "rows": rows}, fh, indent=1, default=float)
    write_md(rows)


def write_md(rows):
    lines = [
        "# Rebuild Topology – Messwerte",
        "",
        f"Erzeugt mit `scripts/rebuild_eval.py`, Blender {bpy.app.version_string}, Standardeinstellungen "
        "(Adaptive Density 0,6, 6 Iterationen), Qualitätsschleife aktiv (12 Ansichten, Silhouette mindestens "
        "0,97, Flächenabweichung höchstens 1 %).",
        "",
        "**RB** = Rebuild Topology (Dreiecke), **QF** = Rebuild mit QuadriFlow-Quads (gleiches Budget, "
        "für die Messung trianguliert, ohne Qualitätsschleife), **SR** = Smart Reduction und **DEC** = "
        "Blender Decimate mit der Dreieckszahl, die RB tatsächlich erzeugt hat. Abweichungen in % der "
        "Bounding-Box-Diagonale, gemessen gegen das unveränderte Original.",
        "",
        "**Dreiecksqualität** 1 = gleichseitig, 0 = entartet (Mittelwert). **Valenz 6** = Anteil der inneren "
        "Punkte mit genau 6 Nachbarn (regelmäßiges Netz).",
        "",
        "| Modell | Ziel | Methode | Dreiecke | Dreiecksqualität | Valenz 6 | IoU min | Chamfer % | p95 % | "
        "Hausdorff % | Zeit s |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        for tag, name in (("rb", "RB"), ("qf", "QF"), ("sr", "SR"), ("dec", "DEC")):
            if tag not in r:
                continue
            m = r[tag]
            tri = f"{m['triangles']}" + (f" ({m['quads']} Quads)" if tag == "qf" else "")
            lines.append(
                f"| {r['model']} | {r['target']} | {name} | {tri} | {m['triangle_quality_mean']:.2f} | "
                f"{m['valence6_pct']:.0f} % | {m['silhouette_iou_min']:.4f} | {m['chamfer_pct']:.3f} | "
                f"{m['p95_distance_pct']:.3f} | {m['hausdorff_pct']:.3f} | {m['seconds']:.1f} |")
    lines += ["", "## Qualitätsschleife und Warnungen (RB)", ""]
    for r in rows:
        cand = ", ".join(f"{n} {'ok' if p else 'nicht ok'}" for n, p in r["candidates"])
        lines.append(f"- **{r['model']} {r['target']}**: Kandidaten {cand}.")
        for w in r["warnings"]:
            lines.append(f"  - Warnung: {w}")
    with open(os.path.join(ROOT, "docs", "REBUILD.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
