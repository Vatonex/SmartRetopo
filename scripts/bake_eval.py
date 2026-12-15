"""Baking evaluation on the Meshy models in the repository root.

For each FBX: Smart Reduction and Stylized Low Poly at 5,000 triangles (no
quality loop, to keep the run short), then all four maps baked at 512, 1024
and 2048 px with the add-on's default settings. Records measured times, UV
layout statistics and feature-edge counts.

Writes docs/BAKING.md and docs/baking.json. The baked maps and a .blend per
model go to the folder given as first argument (default: /tmp/sr_bake_eval).

Usage: python scripts/bake_eval.py [output_folder]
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

from smart_retopo.backends import bake_backend as bk  # noqa: E402
from smart_retopo.backends import blender_backend as bb  # noqa: E402
from smart_retopo.core import mesh_analysis as ma  # noqa: E402
from smart_retopo.core import optimization_loop as ol  # noqa: E402
from smart_retopo.core import stylization as st  # noqa: E402

TARGET = 5000
RESOLUTIONS = (1024, 512, 2048)  # UVs are created in the first (1024 px) run


def main():
    out_root = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else "/tmp/sr_bake_eval"
    rows = []
    for f in sorted(os.listdir(ROOT)):
        if not f.lower().endswith(".fbx"):
            continue
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=os.path.join(ROOT, f))
        src = [o for o in bpy.context.scene.objects if o.type == "MESH"][0]
        tm, _ = bb.mesh_to_trimesh(src)
        label = f.replace("Meshy_AI_", "").split("_roh")[0].split("_2026")[0]
        for mode in ("smart", "stylized"):
            s = ol.OptimizeSettings()
            s.simplify.target_tris = TARGET
            s.quality.enabled = False
            if mode == "stylized":
                s.stylize = st.StylizeSettings()
            r = ma.run(ol.optimize(tm, s))
            low = bpy.data.objects.new(f"{label}_{mode}", bb.trimesh_to_mesh(r.mesh, f"{label}_{mode}"))
            bpy.context.scene.collection.objects.link(low)
            low.matrix_world = src.matrix_world.copy()
            bb.apply_shading(low.data, "FLAT", 0.61)
            # Blender's Smart UV Project on a copy, for comparison with the chart UVs
            cp = low.copy()
            cp.data = low.data.copy()
            bpy.context.scene.collection.objects.link(cp)
            smart_uv = bk.create_uvs(bpy.context, cp, "SMART", RESOLUTIONS[0])
            charts_uv = bk.create_uvs(bpy.context, cp, "CHARTS", RESOLUTIONS[0])
            cp_me = cp.data
            bpy.data.objects.remove(cp, do_unlink=True)
            bpy.data.meshes.remove(cp_me)
            for res in RESOLUTIONS:
                bs = bk.BakeSettings(resolution=res, uv_method="XATLAS", output_dir=os.path.join(out_root, label, mode, str(res)),
                                     base_name=low.name, margin_px=max(2, res // 512),
                                     recreate_uvs=(res == RESOLUTIONS[0]))
                rep = ma.run(bk.bake(bpy.context, low, tm, bs))
                row = {"model": label, "mode": mode, "triangles": r.mesh.n_tris, "input_triangles": tm.n_tris,
                       "resolution": res, "seconds": rep["seconds"], "uv": rep["uv"],
                       "feature_edges": rep.get("feature_edges"),
                       "feature_edges_convex": rep.get("feature_edges_convex"),
                       "files": rep["files"], "smart_uv": smart_uv, "charts_uv": charts_uv}
                rows.append(row)
                print(label, mode, res, {k: round(v, 2) for k, v in rep["seconds"].items()}, flush=True)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out_root, f"{label}.blend"))
    with open(os.path.join(ROOT, "docs", "baking.json"), "w") as fh:
        json.dump(rows, fh, indent=1)
    write_md(rows)


def write_md(rows):
    L = ["# Baking – Messwerte (Phase 5)", "",
         "Gemessen mit `scripts/bake_eval.py` (Blender 5.3.1 als Python-Modul, Cycles auf der CPU, "
         "Hintergrundmodus) an den beiden Meshy-Modellen im Repository. Ergebnis jeweils mit 5.000 Dreiecken. "
         "Alle vier Maps mit den Standardeinstellungen des Add-ons (AO 64 Samples, Kanten aus dem Ergebnis ab 40°, "
         "Kantenzüge ab 3 % der Modellgröße). "
         "Die UVs werden beim ersten Durchlauf (1024 px) mit *xatlas* (Standard ab 0.6.0) erzeugt und für 512 und 2048 px "
         "weiterverwendet. Die Zeiten schwanken zwischen Läufen auf derselben Maschine um bis zu etwa 50 % "
         "(gemeinsam genutzte Cloud-CPU).", "",
         "## Zeiten in Sekunden", "",
         "| Modell | Modus | Auflösung | UVs | Normal | AO | Kanten-Maps | Gesamt |",
         "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        sec = r["seconds"]
        L.append(f"| {r['model']} | {r['mode']} | {r['resolution']} | {sec.get('uv', 0):.1f} | "
                 f"{sec.get('normal', 0):.1f} | {sec.get('ao', 0):.1f} | {sec.get('edge_maps', 0):.1f} | "
                 f"{sec['total']:.1f} |")
    L += ["", "## Erzeugte UVs (xatlas)", "",
          "| Modell | Modus | Inseln | genutzte Texturfläche | Texeldichte p5 / p95 | gespiegelt (in ihrer Insel) | "
          "Kanten (davon konvex) |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        uv = r["uv"]
        if not uv.get("created"):
            continue
        L.append(f"| {r['model']} | {r['mode']} | {uv['islands']} | {100 * uv['coverage']:.0f} % | "
                 f"{uv['texel_ratio_p5']:.2f} / {uv['texel_ratio_p95']:.2f} | "
                 f"{100 * uv['flipped_share']:.2f} % | {r['feature_edges']} ({r['feature_edges_convex']}) |")
    for key, title in (("smart_uv", "Blenders *Smart UV Project*"), ("charts_uv", "*Planar Charts*")):
        L += ["", f"Zum Vergleich {title} auf denselben Netzen:", "",
              "| Modell | Modus | Inseln | genutzte Texturfläche | Texeldichte p5 / p95 | gespiegelt (in ihrer Insel) |",
              "|---|---|---|---|---|---|"]
        for r in rows:
            uv = r[key]
            if not r["uv"].get("created"):
                continue
            L.append(f"| {r['model']} | {r['mode']} | {uv['islands']} | {100 * uv['coverage']:.0f} % | "
                     f"{uv['texel_ratio_p5']:.2f} / {uv['texel_ratio_p95']:.2f} | {100 * uv['flipped_share']:.2f} % |")
    L += ["", "Texeldichte: Verhältnis von UV-Fläche zu 3D-Fläche je Dreieck, geteilt durch den Median "
          "(1,0 = überall gleich scharf).", ""]
    with open(os.path.join(ROOT, "docs", "BAKING.md"), "w") as fh:
        fh.write("\n".join(L))


if __name__ == "__main__":
    main()
