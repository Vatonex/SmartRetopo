"""Head-region comparison on the Meshy models in the repository root.

For each FBX and target count, SmartRetopo (default settings, fixed target)
and Blender Decimate (same triangle count) are compared in the top 14 % of
the figure's height: distance of densely sampled original surface points to
the reduced mesh, and number of triangles spent there. Writes
docs/BENCHMARK_KOPF.md.

Usage: python scripts/head_eval.py
"""

import os
import sys
import time
import types

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = types.ModuleType("smart_retopo")
pkg.__path__ = [os.path.join(ROOT, "smart_retopo")]
sys.modules["smart_retopo"] = pkg

import bpy  # noqa: E402

from smart_retopo.backends import blender_backend as bb  # noqa: E402
from smart_retopo.core import mesh_analysis as ma  # noqa: E402
from smart_retopo.core import optimization_loop as ol  # noqa: E402
from smart_retopo.core import thin_geometry as thg  # noqa: E402
from smart_retopo.core import validation as va  # noqa: E402

FRACTION = 0.14
TARGETS = (3000, 5000, 8000)


def head_stats(tm, pts, zcut, res):
    d, _ = va._nearest(thg.build_bvh(res), pts)
    n_head = int((res.face_centers()[:, 2] > zcut).sum())
    diag = tm.bbox_diagonal()
    return 100 * d.mean() / diag, 100 * np.percentile(d, 95) / diag, n_head


def main():
    rows = []
    for f in sorted(os.listdir(ROOT)):
        if not f.lower().endswith(".fbx"):
            continue
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=os.path.join(ROOT, f))
        obj = [o for o in bpy.context.scene.objects if o.type == "MESH"][0]
        tm, _ = bb.mesh_to_trimesh(obj)
        z = tm.verts[:, 2]
        zcut = z.max() - FRACTION * (z.max() - z.min())
        pts, _ = va.sample_surface(tm, 80000, np.random.default_rng(0))
        pts = pts[pts[:, 2] > zcut]
        label = f.replace("Meshy_AI_", "").split("_roh")[0].split("_2026")[0]
        for t in TARGETS:
            st = ol.OptimizeSettings()
            st.simplify.target_tris = t
            st.quality.enabled = False
            sr = ma.run(ol.optimize(tm, st)).mesh
            dec, _, _ = bb.decimate_reference(tm, sr.n_tris)
            a = head_stats(tm, pts, zcut, sr)
            b = head_stats(tm, pts, zcut, dec)
            rows.append((label, t, sr.n_tris, dec.n_tris, a, b))
            print(label, t, a, b, flush=True)
    L = ["# Kopfbereich: SmartRetopo vs. Decimate", "",
         f"Erzeugt mit `scripts/head_eval.py` am {time.strftime('%Y-%m-%d')} (Blender {bpy.app.version_string}).",
         f"Kopfbereich = oberste {int(FRACTION * 100)} % der Figurhöhe. Abstand = Abstand dicht abgetasteter "
         "Punkte der Originaloberfläche zum reduzierten Mesh, in % der Bounding-Box-Diagonale. "
         "Beide Verfahren mit identischer Gesamt-Dreieckszahl; SmartRetopo mit Standardeinstellungen.", "",
         "| Modell | Dreiecke | Kopf-Abstand Ø SR / Decimate | Kopf-Abstand 95 % SR / Decimate | "
         "Dreiecke im Kopf SR / Decimate |", "|---|---:|---:|---:|---:|"]
    for label, t, ns, nd, a, b in rows:
        L.append(f"| {label} | {ns:,} / {nd:,} | **{a[0]:.4f}** / {b[0]:.4f} | {a[1]:.4f} / {b[1]:.4f} | "
                 f"{a[2]} / {b[2]} |" if a[0] < b[0] else
                 f"| {label} | {ns:,} / {nd:,} | {a[0]:.4f} / **{b[0]:.4f}** | {a[1]:.4f} / {b[1]:.4f} | "
                 f"{a[2]} / {b[2]} |")
    with open(os.path.join(ROOT, "docs", "BENCHMARK_KOPF.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
