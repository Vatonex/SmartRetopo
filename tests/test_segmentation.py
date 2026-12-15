"""Tests of the part segmentation and segment-aware reduction (needs bpy)."""

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

from conftest import load_core  # noqa: E402

load_core()
import models  # noqa: E402
from smart_retopo.backends import blender_backend as bb  # noqa: E402
from smart_retopo.core import mesh_analysis as ma  # noqa: E402
from smart_retopo.core import optimization_loop as ol  # noqa: E402
from smart_retopo.core import segment_budget as sb  # noqa: E402
from smart_retopo.core import segmentation as sg  # noqa: E402
from smart_retopo.core import simplification as sp  # noqa: E402


@pytest.fixture(scope="module")
def creature():
    models.reset_scene()
    o = models.ai_creature(voxel=0.02)
    tm, _ = bb.mesh_to_trimesh(o)
    an = ma.run(ma.analyze(tm))
    proxy, _, _ = bb.decimate_reference(tm, 8000)
    labels = ma.run(sg.segment_mesh(tm, sg.SegmentSettings(target_segments=10), an.filtered_normals,
                                    an.thickness, proxy=proxy))
    seg = sg.build_segmentation(tm, labels, an.signals, an.importance, an.thickness)
    mw = np.array(o.matrix_world)
    fc = tm.face_centers() @ mw[:3, :3].T + mw[:3, 3]   # world space, where the parts were placed
    tm.world_centers = fc
    return tm, an, proxy, seg


def _majority(labels, mask):
    vals = labels[mask]
    assert len(vals) > 0
    c = np.bincount(vals)
    return int(c.argmax()), float(c.max()) / len(vals)


def test_parts_of_the_creature_are_separated(creature):
    tm, _an, _proxy, seg = creature
    fc = tm.world_centers
    lab = seg.labels
    regions = {
        # surfaces of the primitives the creature was built from (see models.ai_creature)
        "body": (np.abs(np.linalg.norm((fc - [0, 0, 0.6]) / [0.6, 0.45, 0.69], axis=1) - 1.0) < 0.1)
                & (np.abs(fc[:, 2] - 0.6) < 0.3) & (fc[:, 1] > 0.0),
        "head": (np.abs(np.linalg.norm(fc - [0, -0.25, 1.55], axis=1) - 0.35) < 0.05) & (fc[:, 1] < -0.3),
        "wing_l": (fc[:, 0] < -0.75) & (np.abs(fc[:, 2] - 1.0) < 0.25),
        "wing_r": (fc[:, 0] > 0.75) & (np.abs(fc[:, 2] - 1.0) < 0.25),
        "leg_l": (fc[:, 0] < -0.15) & (fc[:, 2] < -0.25),
        "leg_r": (fc[:, 0] > 0.15) & (fc[:, 2] < -0.25),
    }
    major = {}
    for name, mask in regions.items():
        major[name], purity = _majority(lab, mask)
        assert purity > 0.8, (name, purity)
    # body, head, wings and legs end up in different segments
    assert len({major[n] for n in ("body", "head", "wing_l", "leg_l")}) == 4, major
    assert major["wing_l"] != major["wing_r"] or major["wing_l"] != major["body"]
    assert 4 <= seg.count <= 14
    assert abs(sum(s.area_share for s in seg.segments) - 1.0) < 1e-6
    kinds = {s.kind for s in seg.segments}
    assert kinds <= set(sg.KINDS)


def test_head_kind_suggested(creature):
    tm, _an, _proxy, seg = creature
    fc = tm.world_centers
    head = (np.abs(np.linalg.norm(fc - [0, -0.25, 1.55], axis=1) - 0.35) < 0.05) & (fc[:, 1] < -0.3)
    h, _ = _majority(seg.labels, head)
    assert seg.segments[h].kind == "head"
    assert sum(s.kind == "head" for s in seg.segments) == 1


def test_merge_split_assign(creature):
    tm, _an, proxy, seg = creature
    lab = seg.labels
    k = int(lab.max()) + 1
    merged = sg.merge_segments(lab, [0, 1])
    assert merged.max() + 1 == k - 1
    assert len(np.unique(merged[(lab == 0) | (lab == 1)])) == 1
    big = int(np.bincount(lab).argmax())
    split = sg.split_segment_proxy(tm, lab, big, proxy)
    assert split.max() + 1 == k + 1
    # faces outside the split segment keep their grouping
    outside = lab != big
    pairs = np.stack([lab[outside], split[outside]], 1)
    assert len(np.unique(pairs, axis=0)) == len(np.unique(lab[outside]))
    sel = np.flatnonzero(lab == big)[:50]
    assigned = sg.assign_faces(lab, sel)
    assert assigned.max() + 1 == k + 1
    assert len(np.unique(assigned[sel])) == 1


def test_uv_seams_hint_and_json_roundtrip():
    models.reset_scene()
    bpy.ops.mesh.primitive_cube_add(size=2.0)
    tm, _ = bb.mesh_to_trimesh(bpy.context.active_object)
    pairs, _ = tm.face_adjacency_pairs()
    uv = np.zeros((tm.n_tris, 3, 2))
    uv[:6] += 0.5  # faces 0..5 in a different UV island
    seam = sg.uv_seam_pairs(tm, uv, pairs)
    a, b = pairs[:, 0], pairs[:, 1]
    assert np.array_equal(seam, (a < 6) != (b < 6))
    seg = sg.build_segmentation(tm, np.repeat([0, 1], 6))
    seg.segments[1].protected = True
    back = sg.Segmentation.from_json(seg.labels, seg.to_json())
    assert back.count == 2 and back.segments[1].protected


def test_balance_budgets():
    labels = np.repeat(np.arange(3), [1000, 1000, 100])
    seg = sg.Segmentation(labels, [sg.Segment(i, faces=int(n)) for i, n in enumerate([1000, 1000, 100])])
    b, w = sb.balance(seg, [300, 300, 30], [0.1, 0.2, 0.1], 630)
    assert not w
    assert b.sum() <= 630 and b[1] > b[0]
    seg.segments[0].protected = True
    b2, _ = sb.balance(seg, [300, 300, 30], [0.1, 0.1, 0.1], 630)
    assert b2[0] > b2[1]
    seg.segments[2].min_tris = 90
    b3, _ = sb.balance(seg, [300, 300, 30], [0.1, 0.1, 0.1], 630)
    assert b3[2] >= 90


def test_segment_aware_reduction(creature):
    tm, an, _proxy, seg = creature
    floors = sb.floors(seg)
    big = int(np.argmax([s.faces for s in seg.segments]))
    floors[big] = 600
    s = sp.SimplifySettings(target_tris=1200)
    r = ma.run(sp.simplify(tm, an.importance, an.edge_feature, s, segments=(seg.labels, floors)))
    assert r.segment_tris[big] >= 600
    assert (r.segment_tris >= np.minimum(floors, [x.faces for x in seg.segments])).all()
    st = ma.mesh_statistics(r.mesh)
    assert st["nonmanifold_edges"] == 0 and st["boundary_edges"] == 0
    assert len(r.source_face) == r.mesh.n_tris


def test_optimize_with_segments_reports_every_segment(creature):
    tm, _an, _proxy, seg = creature
    s = ol.OptimizeSettings()
    s.simplify.target_tris = 1500
    s.quality.enabled = False
    s.segmentation = seg
    r = ma.run(ol.optimize(tm, s))
    assert r.mesh.n_tris <= 1500
    assert len(r.segment_labels) == r.mesh.n_tris
    rep = r.segments
    assert rep["count"] == seg.count and rep["budgets_applied"]
    assert all(x["p95_deviation_pct"] is not None for x in rep["segments"])
    assert sum(x["triangles"] for x in rep["segments"]) == r.mesh.n_tris
    # a protected segment keeps relatively more triangles than unprotected
    head = max(range(seg.count), key=lambda i: seg.segments[i].relevance)
    share0 = rep["segments"][head]["triangles"] / r.mesh.n_tris
    seg.segments[head].protected = True
    r2 = ma.run(ol.optimize(tm, s))
    seg.segments[head].protected = False
    share1 = r2.segments["segments"][head]["triangles"] / r2.mesh.n_tris
    assert share1 > share0
