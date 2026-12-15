"""Segmentation evaluation on the Meshy models in the repository root.

For each FBX: analysis, automatic segmentation (timed), then Smart Reduction
at 3,000 / 5,000 / 8,000 triangles without and with segments (quality loop
off, so both runs end at the same triangle count). All results are measured
against the original with the same validation settings, plus the 95th
percentile deviation of every segment.

Writes docs/SEGMENTATION.md, docs/segmentation.json and a colour render of the
segments per model (docs/images/segments_<model>.jpg).

Usage: python scripts/segment_eval.py
"""

import json
import math
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = types.ModuleType("smart_retopo")
pkg.__path__ = [os.path.join(ROOT, "smart_retopo")]
sys.modules["smart_retopo"] = pkg

import bpy  # noqa: E402
import mathutils  # noqa: E402
import numpy as np  # noqa: E402

from smart_retopo.backends import blender_backend as bb  # noqa: E402
from smart_retopo.core import mesh_analysis as ma  # noqa: E402
from smart_retopo.core import optimization_loop as ol  # noqa: E402
from smart_retopo.core import segment_budget as sb  # noqa: E402
from smart_retopo.core import segmentation as sg  # noqa: E402
from smart_retopo.core import validation as va  # noqa: E402

TARGETS = (3000, 5000, 8000)
KEYS = ("silhouette_iou_min", "chamfer_pct", "p95_distance_pct", "hausdorff_pct", "nonmanifold_edges",
        "boundary_edges", "lost_islands")


def render_segments(tm, labels, matrix, path):
    me = bb.trimesh_to_mesh(tm, "seg_view")
    ob = bpy.data.objects.new("seg_view", me)
    bpy.context.scene.collection.objects.link(ob)
    ob.matrix_world = matrix
    for o in bpy.context.scene.objects:
        o.hide_render = o is not ob
    pal = sg.palette(int(labels.max()) + 1)
    for i, c in enumerate(pal):
        mt = bpy.data.materials.new(f"seg{i}")
        bsdf = [n for n in mt.node_tree.nodes if n.type == "BSDF_PRINCIPLED"][0]
        bsdf.inputs["Base Color"].default_value = tuple(c)
        me.materials.append(mt)
    me.polygons.foreach_set("material_index", labels.astype(np.int32))
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 12
    sc.cycles.device = "CPU"
    sc.render.resolution_x, sc.render.resolution_y = 600, 860
    sc.world = sc.world or bpy.data.worlds.new("w")
    sc.world.color = (0.5, 0.5, 0.5)
    ld = bpy.data.lights.new("sun", "SUN")
    ld.energy = 3.0
    lo = bpy.data.objects.new("sun", ld)
    sc.collection.objects.link(lo)
    lo.rotation_euler = (math.radians(50), 0, math.radians(30))
    bbx = [ob.matrix_world @ mathutils.Vector(c) for c in ob.bound_box]
    ctr = sum(bbx, mathutils.Vector()) / 8
    ext = [max(v[i] for v in bbx) - min(v[i] for v in bbx) for i in range(3)]
    cam = bpy.data.cameras.new("cam")
    cam.type = "ORTHO"
    cam.ortho_scale = max(ext[2], max(ext[0], ext[1]) * 860 / 600) * 1.05
    co = bpy.data.objects.new("cam", cam)
    sc.collection.objects.link(co)
    sc.camera = co
    tiles = []
    for k, ang in enumerate((20, 160)):
        a = math.radians(ang)
        d = mathutils.Vector((math.sin(a), -math.cos(a), 0.12)).normalized()
        co.location = ctr + d * max(ext) * 3
        co.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        tmp = path + f"_{k}.png"
        sc.render.filepath = tmp
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(tmp)
        tiles.append(np.array(img.pixels[:]).reshape(img.size[1], img.size[0], 4))
        os.remove(tmp)
    row = np.concatenate(tiles, 1)
    im = bpy.data.images.new("row", row.shape[1], row.shape[0])
    im.pixels = row.ravel()
    sc.render.image_settings.file_format = "JPEG"
    sc.render.image_settings.quality = 85
    im.save_render(path + ".jpg", scene=sc)


def ground_truth_eval():
    """Synthetic creature with known parts: best IoU per part, with and without multi-view."""
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    import models
    from test_segmentation import _ground_truth, best_iou

    parts = []
    models.reset_scene()
    o = models.ai_creature(voxel=0.02, parts_out=parts)
    tm, _ = bb.mesh_to_trimesh(o)
    gt = _ground_truth(tm, parts, np.array(o.matrix_world))
    an = ma.run(ma.analyze(tm))
    proxy, _, _ = bb.decimate_reference(tm, 8000)
    out = []
    for target in (9, 12):
        for wv in (0.0, 0.5):
            t0 = time.perf_counter()
            lab = ma.run(sg.segment_mesh(tm, sg.SegmentSettings(target_segments=target, w_view=wv),
                                         an.filtered_normals, an.thickness, proxy=proxy))
            sec = time.perf_counter() - t0
            iou = best_iou(gt, lab, tm.face_areas(), len(parts))
            out.append({"target": target, "multiview": wv > 0, "segments": int(lab.max()) + 1,
                        "mean_iou": float(iou.mean()), "min_iou": float(iou.min()), "seconds": sec,
                        "parts": {p[0]: float(x) for p, x in zip(parts, iou)}})
            print("ground truth", out[-1]["target"], out[-1]["multiview"], round(out[-1]["mean_iou"], 3), flush=True)
    return out


def main():
    vs = va.ValidationSettings(n_views=12, resolution=192, n_samples=40000)
    rows = []
    seg_info = []
    gt_rows = ground_truth_eval()
    for f in sorted(os.listdir(ROOT)):
        if not f.lower().endswith(".fbx"):
            continue
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=os.path.join(ROOT, f))
        obj = [o for o in bpy.context.scene.objects if o.type == "MESH"][0]
        tm, _ = bb.mesh_to_trimesh(obj)
        label = f.replace("Meshy_AI_", "").split("_roh")[0].split("_2026")[0]
        an = ma.run(ma.analyze(tm))
        t0 = time.perf_counter()
        proxy, _, _ = bb.decimate_reference(tm, sg.PROXY_TRIS)
        t_proxy = time.perf_counter() - t0
        t0 = time.perf_counter()
        labels = ma.run(sg.segment_mesh(tm, sg.SegmentSettings(), an.filtered_normals, an.thickness, proxy=proxy))
        t_seg = time.perf_counter() - t0
        seg = sg.build_segmentation(tm, labels, an.signals, an.importance, an.thickness)
        seg_info.append({"model": label, "triangles": tm.n_tris, "segments": seg.count,
                         "seconds_proxy": t_proxy, "seconds_segmentation": t_seg,
                         "parts": [{"id": s.id, "kind": s.kind, "area_share": s.area_share,
                                    "relevance": s.relevance} for s in seg.segments]})
        print(label, "segments", seg.count, f"proxy {t_proxy:.1f}s segmentation {t_seg:.1f}s", flush=True)
        render_segments(tm, labels, obj.matrix_world.copy(), os.path.join(ROOT, "docs", "images", f"segments_{label}"))
        cache = {}
        for t in TARGETS:
            row = {"model": label, "target": t}
            for tag, use in (("plain", False), ("segments", True)):
                s = ol.OptimizeSettings()
                s.simplify.target_tris = t
                s.quality.enabled = False
                if use:
                    s.segmentation = seg
                t1 = time.perf_counter()
                r = ma.run(ol.optimize(tm, s))
                sec = time.perf_counter() - t1
                m = ma.run(va.compare(tm, r.mesh, vs, cache))
                dev = sb.segment_deviation(tm, labels, r.mesh)
                row[tag] = {k: m[k] for k in KEYS}
                row[tag].update({"triangles": r.mesh.n_tris, "seconds": sec,
                                 "segment_dev_max": float(dev.max()), "segment_dev_mean": float(dev.mean()),
                                 "segment_dev": dev.tolist(),
                                 "head_dev": float(max((d for d, s_ in zip(dev, seg.segments) if s_.kind == "head"),
                                                       default=float("nan")))})
            rows.append(row)
            print(label, t, {k: (round(v["chamfer_pct"], 4), round(v["hausdorff_pct"], 3),
                                 round(v["segment_dev_max"], 3)) for k, v in row.items() if isinstance(v, dict)},
                  flush=True)
    with open(os.path.join(ROOT, "docs", "segmentation.json"), "w") as fh:
        json.dump({"ground_truth": gt_rows, "segmentation": seg_info, "reduction": rows}, fh, indent=1)
    write_md(seg_info, rows, gt_rows)


def write_md(seg_info, rows, gt_rows=()):
    L = ["# Segmentierung – Messwerte", "",
         "Gemessen mit `scripts/segment_eval.py` (Blender 5.3.1 als Python-Modul, CPU, Hintergrundmodus) an den "
         "beiden Meshy-Modellen im Repository. Segmentierung mit den Standardeinstellungen des Add-ons.", "",
         "## Segmentierung", "",
         "| Modell | Dreiecke | Segmente | Zwischennetz (s) | Segmentierung (s) | vorgeschlagene Arten |",
         "|---|---|---|---|---|---|"]
    for s in seg_info:
        kinds = {}
        for p in s["parts"]:
            kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
        kt = ", ".join(f"{v}× {k}" for k, v in sorted(kinds.items()))
        L.append(f"| {s['model']} | {s['triangles']:,} | {s['segments']} | {s['seconds_proxy']:.1f} | "
                 f"{s['seconds_segmentation']:.1f} | {kt} |")
    if gt_rows:
        L += ["", "## Testfigur mit bekannten Bauteilen", "",
              "Synthetische Figur aus 9 Grundkörpern (Rumpf, Kopf, 2 Hörner, 2 Flügel, 2 Beine, Brustplatte), "
              "verschmolzen zu einem verrauschten Netz (67.556 Dreiecke). Für jedes echte Bauteil die beste "
              "Überdeckung (IoU, flächengewichtet) mit einem gefundenen Segment; 1,0 = perfekt.", "",
              "| Ziel-Segmente | Multi-View | gefundene Segmente | mittlere IoU | schlechteste IoU | Zeit (s) |",
              "|---|---|---|---|---|---|"]
        for g in gt_rows:
            L.append(f"| {g['target']} | {'an' if g['multiview'] else 'aus'} | {g['segments']} | "
                     f"{g['mean_iou']:.3f} | {g['min_iou']:.3f} | {g['seconds']:.1f} |")
    L += ["", "## Reduktion ohne und mit Segmenten (Smart Reduction, gleiche Dreieckszahl)", "",
          "Mit Segmenten: Regel gegen Einschnürungen an Segmentgrenzen, Mindestanzahl je Segment und ein "
          "zweiter Durchlauf mit fehlerausgleichendem Budget. Abweichungen in % der Modellgröße; "
          "„Segment max“ = größte 95-%-Abweichung eines einzelnen Segments.", "",
          "| Modell | Ziel | Variante | Dreiecke | IoU min | Chamfer | 95 % | Hausdorff | Segment max | "
          "Segment Mittel | Kopf | Zeit (s) |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        for tag, name in (("plain", "ohne"), ("segments", "mit Segmenten")):
            m = r[tag]
            head = "–" if m["head_dev"] != m["head_dev"] else f"{m['head_dev']:.3f}"
            L.append(f"| {r['model']} | {r['target']} | {name} | {m['triangles']} | {m['silhouette_iou_min']:.4f} | "
                     f"{m['chamfer_pct']:.4f} | {m['p95_distance_pct']:.3f} | {m['hausdorff_pct']:.3f} | "
                     f"{m['segment_dev_max']:.3f} | {m['segment_dev_mean']:.3f} | {head} | {m['seconds']:.1f} |")
    L.append("")
    with open(os.path.join(ROOT, "docs", "SEGMENTATION.md"), "w") as fh:
        fh.write("\n".join(L))


if __name__ == "__main__":
    main()
