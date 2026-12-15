"""Part segmentation of a mesh into logical face groups (pure NumPy + optional BVH).

No neural network is used. Several cues give every pair of neighbouring faces
a *boundary strength*:

* concave creases (the "minima rule": parts meet at concave valleys),
* jumps of the shape diameter (local thickness; arm vs. torso, blade vs. hand),
* normal changes (weak, from the noise-filtered normals),
* UV seams of an existing UV map (weak hint only: artist or AI UV layouts cut
  through parts, so UV islands are never taken as parts by themselves),
* different connected components (always separate: no adjacency between them).

The faces are first over-segmented (Felzenszwalb & Huttenlocher graph
segmentation on the face graph) and then merged greedily by the mean boundary
strength along their common border until the requested number of segments is
reached. Small leftovers are absorbed by their best neighbour.

Segments are a *logical* assignment of faces; the mesh is never split. Every
segment carries properties (relevance, silhouette, edge protection, budget
floor, maximum deviation, detail and stylization factors, protection flag)
that the reduction uses to distribute the triangle budget.
"""

from __future__ import annotations

import heapq
import json
import math
from dataclasses import asdict, dataclass, field

import numpy as np

from .curvature import smooth_values
from .mesh_data import TriMesh

KINDS = ("part", "head", "weapon", "cloth", "limb", "accessory")


@dataclass
class SegmentSettings:
    target_segments: int = 16
    detail: float = 0.5                 # 0 = coarse over-segmentation, 1 = fine
    w_concave: float = 1.0
    w_thickness: float = 0.7
    w_normal: float = 0.15
    w_uv_seam: float = 0.15
    w_view: float = 0.0                 # multi-view image boundaries (0 = off; measured: no gain, see docs)
    min_segment_area: float = 0.004     # fraction of the surface; smaller segments are absorbed
    concave_full_deg: float = 60.0      # concave dihedral angle that counts as a full boundary


@dataclass
class Segment:
    id: int
    name: str = ""
    kind: str = "part"
    faces: int = 0
    area_share: float = 0.0
    relevance: float = 0.0              # mean importance, 0..1
    silhouette: float = 0.0             # mean silhouette signal, 0..1
    edge_protection: float = 0.0        # mean sharp-edge signal, 0..1
    complexity: float = 0.0             # mean curvature detail, 0..1
    min_tris: int = 0                   # user floor (0 = automatic)
    max_deviation: float = 1.0          # % of the bounding-box diagonal (95th percentile)
    detail_factor: float = 1.0          # scales the importance map inside the segment
    stylize_factor: float = 1.0         # scales facet size / flattening (Stylized Low Poly)
    protected: bool = False
    source: str = "geometry"


@dataclass
class Segmentation:
    labels: np.ndarray                  # (m,) segment index of every triangle, 0..k-1
    segments: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    @property
    def count(self):
        return len(self.segments)

    def to_json(self):
        return json.dumps({"segments": [asdict(s) for s in self.segments], "stats": self.stats})

    @staticmethod
    def from_json(labels, text):
        d = json.loads(text) if text else {}
        segs = [Segment(**s) for s in d.get("segments", [])]
        seg = Segmentation(np.asarray(labels, dtype=np.int64), segs, d.get("stats", {}))
        seg.sync_segments()
        return seg

    def sync_segments(self):
        """Make the segment list match the labels (ids 0..k-1, kept properties)."""
        k = int(self.labels.max()) + 1 if len(self.labels) else 0
        by_id = {s.id: s for s in self.segments}
        self.segments = [by_id.get(i, Segment(i, name=f"Segment {i + 1}")) for i in range(k)]
        for i, s in enumerate(self.segments):
            s.id = i


# ------------------------------------------------------------------ cues
def face_thickness(mesh: TriMesh, vertex_thickness, diag):
    """Per-face log thickness (shape diameter), lightly smoothed."""
    th = np.asarray(vertex_thickness, dtype=np.float64)
    th = np.where(np.isfinite(th) & (th > 0), th, 0.5 * diag)
    th = smooth_values(mesh, np.log(np.maximum(th, 1e-4 * diag)), 2)
    return th[mesh.tris].mean(1)


def uv_seam_pairs(mesh: TriMesh, uv_tris, pairs):
    """True for face pairs whose shared edge is a UV seam.

    ``uv_tris`` (m, 3, 2) UVs per triangle corner (corner order = ``mesh.tris``)."""
    out = np.zeros(len(pairs), dtype=bool)
    t = mesh.tris
    for i, (a, b) in enumerate(np.asarray(pairs).tolist()):
        ta, tb = t[a].tolist(), t[b].tolist()
        for ca, v in enumerate(ta):
            if v in tb:
                cb = tb.index(v)
                if abs(uv_tris[a, ca, 0] - uv_tris[b, cb, 0]) > 1e-6 or \
                        abs(uv_tris[a, ca, 1] - uv_tris[b, cb, 1]) > 1e-6:
                    out[i] = True
                    break
    return out


def boundary_strength(mesh: TriMesh, settings: SegmentSettings, face_normals=None, vertex_thickness=None,
                      uv_tris=None, view_score=None):
    """(pairs (p, 2), strength (p,), border length (p,)) for all manifold face pairs."""
    s = settings
    pairs, edge_ids = mesh.face_adjacency_pairs()
    diag = mesh.bbox_diagonal()
    fn = mesh.face_normals() if face_normals is None else np.asarray(face_normals, dtype=np.float64)
    fc = mesh.face_centers()
    a, b = pairs[:, 0], pairs[:, 1]
    cosang = np.clip((fn[a] * fn[b]).sum(1), -1.0, 1.0)
    ang = np.arccos(cosang)
    concave = ((fc[b] - fc[a]) * fn[a]).sum(1) > 0.0
    cost = s.w_concave * np.where(concave, np.clip(ang / math.radians(s.concave_full_deg), 0, 1.5), 0.0)
    cost += s.w_normal * np.clip(ang / math.radians(90.0), 0, 1.0)
    if vertex_thickness is not None and s.w_thickness > 0:
        ft = face_thickness(mesh, vertex_thickness, diag)
        cost += s.w_thickness * np.abs(ft[a] - ft[b])
    if uv_tris is not None and s.w_uv_seam > 0:
        cost += s.w_uv_seam * uv_seam_pairs(mesh, uv_tris, pairs)
    if view_score is not None and s.w_view > 0:
        cost += s.w_view * np.asarray(view_score, dtype=np.float64)
    edges, _ = mesh.edges()
    e = edges[edge_ids]
    length = np.linalg.norm(mesh.verts[e[:, 0]] - mesh.verts[e[:, 1]], axis=1)
    return pairs, cost, length


# ------------------------------------------------------------ grouping
def _find(parent, x):
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def oversegment(n_faces, pairs, cost, area, k):
    """Felzenszwalb-Huttenlocher graph segmentation; returns labels 0..r-1."""
    parent = list(range(n_faces))
    size = area.astype(np.float64).tolist()
    internal = [0.0] * n_faces
    order = np.argsort(cost, kind="stable")
    pa = pairs[order, 0].tolist()
    pb = pairs[order, 1].tolist()
    cl = cost[order].tolist()
    for x, y, c in zip(pa, pb, cl):
        rx, ry = _find(parent, x), _find(parent, y)
        if rx == ry:
            continue
        if c <= min(internal[rx] + k / max(size[rx], 1e-30), internal[ry] + k / max(size[ry], 1e-30)):
            parent[ry] = rx
            size[rx] += size[ry]
            internal[rx] = max(internal[rx], internal[ry], c)
    roots = np.array([_find(parent, i) for i in range(n_faces)], dtype=np.int64)
    return np.unique(roots, return_inverse=True)[1]


class _RegionGraph:
    """Region adjacency with summed border length and length-weighted strength."""

    def __init__(self, labels, pairs, cost, length, area):
        self.area = np.bincount(labels, weights=area).tolist()
        self.total = float(sum(self.area))
        self.bl = {}
        self.bc = {}
        self.nb = {i: set() for i in range(len(self.area))}
        la, lb = labels[pairs[:, 0]], labels[pairs[:, 1]]
        diff = la != lb
        for x, y, ln, c in zip(la[diff].tolist(), lb[diff].tolist(), length[diff].tolist(), cost[diff].tolist()):
            key = (x, y) if x < y else (y, x)
            self.bl[key] = self.bl.get(key, 0.0) + ln
            self.bc[key] = self.bc.get(key, 0.0) + ln * c
            self.nb[x].add(y)
            self.nb[y].add(x)
        self.alive = set(range(len(self.area)))
        self.remap = list(range(len(self.area)))

    def mean_strength(self, x, y):
        key = (x, y) if x < y else (y, x)
        return self.bc[key] / max(self.bl[key], 1e-30)

    def score(self, x, y, small_area):
        # small regions merge first, independent of their border strength
        small = min(self.area[x], self.area[y]) / max(self.total, 1e-30)
        return self.mean_strength(x, y) * min(1.0, small / max(small_area, 1e-12)) ** 0.5

    def merge(self, x, y):
        """Merge y into x."""
        self.alive.discard(y)
        self.remap[y] = x
        self.area[x] += self.area[y]
        for z in list(self.nb[y]):
            if z == x:
                continue
            k1 = (y, z) if y < z else (z, y)
            k2 = (x, z) if x < z else (z, x)
            self.bl[k2] = self.bl.get(k2, 0.0) + self.bl.pop(k1)
            self.bc[k2] = self.bc.get(k2, 0.0) + self.bc.pop(k1)
            self.nb[z].discard(y)
            self.nb[z].add(x)
            self.nb[x].add(z)
        key = (x, y) if x < y else (y, x)
        self.bl.pop(key, None)
        self.bc.pop(key, None)
        self.nb[x].discard(y)
        self.nb[y] = set()

    def resolve(self, r):
        while self.remap[r] != r:
            r = self.remap[r]
        return r


def agglomerate(labels, pairs, cost, length, area, target, min_area_share, small_area=0.01):
    """Greedy merging of regions down to ``target`` segments; returns labels 0..k-1.

    Tiny regions without any neighbour (loose bits) cannot merge here; they do
    not count towards ``target`` and are assigned afterwards by distance."""
    g = _RegionGraph(labels, pairs, cost, length, area)
    loose = sum(1 for r in g.alive if not g.nb[r] and g.area[r] < min_area_share * g.total)
    target = target + loose
    heap = [(g.score(x, y, small_area), x, y) for (x, y) in g.bl]
    heapq.heapify(heap)

    def pop_merge(stop):
        while heap and not stop():
            sc, x, y = heapq.heappop(heap)
            if x not in g.alive or y not in g.alive or y not in g.nb[x]:
                continue
            if abs(sc - g.score(x, y, small_area)) > 1e-12:
                continue
            if g.area[y] > g.area[x]:
                x, y = y, x
            g.merge(x, y)
            for z in g.nb[x]:
                heapq.heappush(heap, (g.score(x, z, small_area), x, z))

    pop_merge(lambda: len(g.alive) <= target)
    # absorb leftovers below the minimum area into their best neighbour
    for r in sorted(g.alive, key=lambda r: g.area[r]):
        if r not in g.alive or g.area[r] >= min_area_share * g.total or not g.nb[r]:
            continue
        best = min(g.nb[r], key=lambda z: g.mean_strength(r, z))
        if g.area[best] >= g.area[r]:
            g.merge(best, r)
        else:
            g.merge(r, best)
    out = np.array([g.resolve(r) for r in labels.tolist()], dtype=np.int64)
    return np.unique(out, return_inverse=True)[1]


def _absorb_tiny_components(labels, mesh: TriMesh, min_area_share):
    """Segments without any neighbour (separate tiny islands) join the nearest segment."""
    area = mesh.face_areas()
    total = float(area.sum())
    k = int(labels.max()) + 1
    seg_area = np.bincount(labels, weights=area, minlength=k)
    fc = mesh.face_centers()
    cent = np.zeros((k, 3))
    for i in range(3):
        cent[:, i] = np.bincount(labels, weights=fc[:, i] * area, minlength=k) / np.maximum(seg_area, 1e-30)
    big = np.flatnonzero(seg_area >= min_area_share * total)
    if len(big) == 0 or len(big) == k:
        return labels
    out = labels.copy()
    for s in np.flatnonzero(seg_area < min_area_share * total).tolist():
        d = np.linalg.norm(cent[big] - cent[s], axis=1)
        out[labels == s] = big[int(np.argmin(d))]
    return np.unique(out, return_inverse=True)[1]


# ------------------------------------------------------------------ main
PROXY_TRIS = 20000


def transfer_labels(proxy: TriMesh, proxy_labels, mesh: TriMesh):
    """Label of the nearest proxy face for every face of ``mesh`` (BVH lookup)."""
    from .thin_geometry import build_bvh
    from mathutils import Vector

    bvh = build_bvh(proxy)
    fc = mesh.face_centers()
    out = np.zeros(mesh.n_tris, dtype=np.int64)
    pl = np.asarray(proxy_labels, dtype=np.int64)
    find = bvh.find_nearest
    for i, c in enumerate(fc.tolist()):
        hit = find(Vector(c))
        if hit[2] is not None:
            out[i] = pl[hit[2]]
    return out


def refine_boundaries(mesh: TriMesh, labels, settings: SegmentSettings, face_normals=None, uv_tris=None,
                      iterations=4):
    """Move label boundaries onto nearby creases and UV seams of the full mesh.

    Each face takes the label with the strongest weighted support among itself
    and its neighbours; the weight of a neighbour drops across concave creases
    and UV seams, so boundaries settle there."""
    pairs, _ = mesh.face_adjacency_pairs()
    if not len(pairs):
        return labels
    fn = mesh.face_normals() if face_normals is None else np.asarray(face_normals, dtype=np.float64)
    fc = mesh.face_centers()
    a, b = pairs[:, 0], pairs[:, 1]
    ang = np.arccos(np.clip((fn[a] * fn[b]).sum(1), -1.0, 1.0))
    concave = ((fc[b] - fc[a]) * fn[a]).sum(1) > 0.0
    w = 1.0 - 0.9 * np.where(concave, np.clip(ang / math.radians(40.0), 0, 1), 0.0)
    if uv_tris is not None and settings.w_uv_seam > 0:
        w = w * (1.0 - min(0.9, 4.0 * settings.w_uv_seam) * uv_seam_pairs(mesh, uv_tris, pairs))
    lab = np.asarray(labels, dtype=np.int64).copy()
    k = int(lab.max()) + 1
    m = mesh.n_tris
    for _ in range(int(iterations)):
        border = lab[a] != lab[b]
        if not border.any():
            break
        cand = np.unique(np.concatenate([a[border], b[border]]))
        sel = np.isin(a, cand) | np.isin(b, cand)
        aa, bb_, ww = a[sel], b[sel], w[sel]
        # support[f, label] for candidate faces only (sparse via dict of arrays)
        idx = -np.ones(m, dtype=np.int64)
        idx[cand] = np.arange(len(cand))
        sup = np.zeros((len(cand), k))
        sup[np.arange(len(cand)), lab[cand]] += 1.0
        ia = idx[aa]
        ib = idx[bb_]
        ok = ia >= 0
        np.add.at(sup, (ia[ok], lab[bb_[ok]]), ww[ok])
        ok = ib >= 0
        np.add.at(sup, (ib[ok], lab[aa[ok]]), ww[ok])
        new = sup.argmax(1)
        if np.array_equal(new, lab[cand]):
            break
        lab[cand] = new
    return lab


def _connected_fragments(mesh: TriMesh, labels, min_faces_share=0.0005):
    """Re-label small disconnected fragments of a segment with their neighbour's label."""
    pairs, _ = mesh.face_adjacency_pairs()
    m = mesh.n_tris
    parent = np.arange(m)
    same = labels[pairs[:, 0]] == labels[pairs[:, 1]]
    for x, y in pairs[same].tolist():
        rx, ry = _find(parent, x), _find(parent, y)
        if rx != ry:
            parent[ry] = rx
    roots = np.array([_find(parent, i) for i in range(m)])
    comp, inv = np.unique(roots, return_inverse=True)
    size = np.bincount(inv)
    # largest fragment of every label keeps it
    out = labels.copy()
    best = {}
    for c in range(len(comp)):
        lab = int(labels[comp[c]])
        if lab not in best or size[c] > size[best[lab]]:
            best[lab] = c
    keep = np.zeros(len(comp), dtype=bool)
    keep[list(best.values())] = True
    small = ~keep
    if not small.any():
        return out
    # neighbour label for every small fragment: most frequent label across its border
    a, b = pairs[:, 0], pairs[:, 1]
    ca, cb = inv[a], inv[b]
    for c in np.flatnonzero(small).tolist():
        border = np.concatenate([labels[b[(ca == c) & (cb != c)]], labels[a[(cb == c) & (ca != c)]]])
        if len(border):
            out[inv == c] = np.bincount(border).argmax()
    return out


def segment_mesh(mesh: TriMesh, settings: SegmentSettings | None = None, face_normals=None,
                 vertex_thickness=None, uv_tris=None, proxy: TriMesh | None = None):
    """Progress generator. Returns per-triangle labels 0..k-1.

    Dense meshes are segmented on ``proxy`` (a reduced copy with about
    ``PROXY_TRIS`` triangles): crease angles and thickness jumps between
    neighbouring faces only show at a coarser resolution. The labels are then
    transferred back and the boundaries refined on the full mesh."""
    s = settings or SegmentSettings()
    m = mesh.n_tris
    if m == 0:
        return np.zeros(0, dtype=np.int64)
    work = mesh
    work_normals, work_thick = face_normals, vertex_thickness
    if proxy is not None and proxy.n_tris < m:
        work = proxy
        work_normals = None
        yield 0.05, "Segmentation: thickness of the proxy"
        from .thin_geometry import local_thickness

        work_thick = local_thickness(proxy)
    view_score = None
    if s.w_view > 0:
        from .multiview import pair_separation

        pairs0, _ = work.face_adjacency_pairs()
        gen = pair_separation(work, pairs0)
        try:
            while True:
                f, msg = next(gen)
                yield 0.1 + 0.25 * f, msg
        except StopIteration as stop:
            view_score, _vstats = stop.value
    yield 0.35, "Segmentation: boundary cues"
    pairs, cost, length = boundary_strength(work, s, work_normals, work_thick,
                                            uv_tris if work is mesh else None, view_score)
    area = work.face_areas()
    yield 0.4, "Segmentation: over-segmentation"
    # region scale: smaller regions for higher detail (fraction of the surface)
    k = (0.002 * (0.1 ** float(np.clip(s.detail, 0.0, 1.0)))) * float(area.sum()) * 1.6
    over = oversegment(work.n_tris, pairs, cost, area, k)
    yield 0.55, f"Segmentation: merging {int(over.max()) + 1} regions"
    labels = agglomerate(over, pairs, cost, length, area, max(1, int(s.target_segments)), s.min_segment_area)
    labels = _absorb_tiny_components(labels, work, s.min_segment_area)
    if work is not mesh:
        yield 0.7, "Segmentation: transfer to the full mesh"
        labels = transfer_labels(work, labels, mesh)
        yield 0.85, "Segmentation: refining boundaries"
        labels = refine_boundaries(mesh, labels, s, face_normals, uv_tris)
        labels = _connected_fragments(mesh, labels)
        labels = np.unique(labels, return_inverse=True)[1]
    yield 1.0, "Segmentation done"
    return labels


def split_segment(mesh: TriMesh, labels, segment, settings: SegmentSettings | None = None, parts=2,
                  face_normals=None, vertex_thickness=None):
    """Split one segment into ``parts`` pieces with the same cues; returns new labels."""
    s = settings or SegmentSettings()
    labels = np.asarray(labels, dtype=np.int64)
    sel = np.flatnonzero(labels == segment)
    if len(sel) < 2:
        return labels.copy()
    pairs, cost, length = boundary_strength(mesh, s, face_normals, vertex_thickness)
    inside = (labels[pairs[:, 0]] == segment) & (labels[pairs[:, 1]] == segment)
    sub_index = -np.ones(mesh.n_tris, dtype=np.int64)
    sub_index[sel] = np.arange(len(sel))
    sp = sub_index[pairs[inside]]
    area = mesh.face_areas()[sel]
    k = 0.0002 * float(area.sum())
    over = oversegment(len(sel), sp, cost[inside], area, k)
    sub = agglomerate(over, sp, cost[inside], length[inside], area, parts, 0.0)
    out = labels.copy()
    nxt = int(labels.max()) + 1
    for j in range(1, int(sub.max()) + 1):
        out[sel[sub == j]] = nxt
        nxt += 1
    return out


def split_segment_proxy(mesh: TriMesh, labels, segment, proxy: TriMesh, settings: SegmentSettings | None = None,
                        parts=2):
    """``split_segment`` for dense meshes: split on the proxy, transfer back.
    Only faces of ``segment`` change; returns compact labels."""
    from .thin_geometry import local_thickness

    labels = np.asarray(labels, dtype=np.int64)
    if proxy is None or proxy.n_tris >= mesh.n_tris:
        return np.unique(split_segment(mesh, labels, segment, settings, parts), return_inverse=True)[1]
    proxy_lab = transfer_labels(mesh, labels, proxy)
    if not (proxy_lab == segment).any():
        return labels.copy()
    old_max = int(proxy_lab.max())
    split = split_segment(proxy, proxy_lab, segment, settings, parts, vertex_thickness=local_thickness(proxy))
    back = transfer_labels(proxy, split, mesh)
    out = labels.copy()
    inside = labels == segment
    # faces of the segment take the new piece they fall into; everything else stays
    newpiece = inside & (back > old_max)
    out[newpiece] = int(labels.max()) + 1 + (back[newpiece] - old_max - 1)
    out = _connected_fragments(mesh, out)
    return np.unique(out, return_inverse=True)[1]


def merge_segments(labels, segment_ids):
    """Merge the given segments into the smallest id; returns compact labels."""
    ids = sorted({int(i) for i in segment_ids})
    out = np.asarray(labels, dtype=np.int64).copy()
    if len(ids) < 2:
        return out
    for i in ids[1:]:
        out[out == i] = ids[0]
    return np.unique(out, return_inverse=True)[1]


def assign_faces(labels, faces):
    """Move ``faces`` into a new segment; returns compact labels."""
    out = np.asarray(labels, dtype=np.int64).copy()
    out[np.asarray(faces, dtype=np.int64)] = int(out.max()) + 1
    return np.unique(out, return_inverse=True)[1]


# -------------------------------------------------------------- properties
def vertex_labels(mesh: TriMesh, labels):
    """Segment of every vertex: the segment with the largest incident area."""
    area = mesh.face_areas()
    k = int(labels.max()) + 1 if len(labels) else 1
    acc = np.zeros((mesh.n_verts, k))
    for c in range(3):
        np.add.at(acc, (mesh.tris[:, c], labels), area)
    return acc.argmax(1)


def _face_mean(mesh, values, labels, k):
    area = mesh.face_areas()
    fv = np.asarray(values, dtype=np.float64)[mesh.tris].mean(1)
    seg_area = np.bincount(labels, weights=area, minlength=k)
    return np.bincount(labels, weights=fv * area, minlength=k) / np.maximum(seg_area, 1e-30)


def suggest_kind(mesh: TriMesh, labels, k, head_signal=None, vertex_thickness=None):
    """Rule-based part kind per segment (suggestion only, editable by the user)."""
    diag = mesh.bbox_diagonal()
    area = mesh.face_areas()
    fc = mesh.face_centers()
    total = float(area.sum())
    thick = None
    if vertex_thickness is not None:
        # median, not mean: a few rays through hilts, cuffs or gaps would dominate a mean
        th = np.where(np.isfinite(vertex_thickness), vertex_thickness, diag)
        fth = th[mesh.tris].mean(1)
        thick = np.array([float(np.median(fth[labels == i])) if (labels == i).any() else diag for i in range(k)])
    shape = []
    for i in range(k):
        pts = fc[labels == i]
        if len(pts) >= 3:
            ev = np.sort(np.linalg.eigvalsh(np.cov((pts - pts.mean(0)).T)))[::-1]
            shape.append((math.sqrt(max(ev[0], 0.0) / max(ev[1], 1e-30)), 4.0 * math.sqrt(max(ev[0], 0.0))))
        else:
            shape.append((1.0, 0.0))
    # the head: the compact, not-thin segment with the most surface in the head region
    head_seg = -1
    if head_signal is not None:
        hf = np.asarray(head_signal, dtype=np.float64)[mesh.tris].mean(1)
        best = -np.inf
        for i in range(k):
            f = labels == i
            share = float(area[f].sum()) / max(total, 1e-30)
            t_i = float(thick[i]) / diag if thick is not None else 1.0
            if shape[i][0] >= 3.0 or share < 0.005 or t_i < 0.03:
                continue
            in_head = float((area[f] * (hf[f] > 0)).sum())
            if in_head > best and in_head > 0:
                best, head_seg = in_head, i
    kinds = []
    for i in range(k):
        f = labels == i
        share = float(area[f].sum()) / max(total, 1e-30)
        elong, length = shape[i]
        t = float(thick[i]) / diag if thick is not None else 1.0
        if i == head_seg:
            kinds.append("head")
        elif elong > 4.0 and t < 0.045 and length > 0.15 * diag:
            kinds.append("weapon")
        elif share > 0.08 and t < 0.02:
            kinds.append("cloth")
        elif elong > 2.5 and t < 0.08:
            kinds.append("limb")
        elif share < 0.01:
            kinds.append("accessory")
        else:
            kinds.append("part")
    return kinds


def build_segmentation(mesh: TriMesh, labels, signals=None, importance=None, vertex_thickness=None,
                       previous: Segmentation | None = None, source="geometry"):
    """Segment list with measured properties. User-edited fields of ``previous``
    segments (matched by id) are kept."""
    labels = np.asarray(labels, dtype=np.int64)
    k = int(labels.max()) + 1 if len(labels) else 0
    area = mesh.face_areas()
    total = float(area.sum())
    sig = signals or {}
    zeros = np.zeros(mesh.n_verts)
    rel = _face_mean(mesh, importance if importance is not None else zeros, labels, k)
    silh = _face_mean(mesh, sig.get("silhouette", zeros), labels, k)
    edge = _face_mean(mesh, sig.get("sharp_edges", zeros), labels, k)
    cplx = _face_mean(mesh, sig.get("detail", zeros), labels, k)
    kinds = suggest_kind(mesh, labels, k, sig.get("head"), vertex_thickness)
    counts = np.bincount(labels, minlength=k)
    prev = {s.id: s for s in previous.segments} if previous is not None else {}
    segs = []
    for i in range(k):
        p = prev.get(i)
        seg = Segment(
            id=i, name=p.name if p and p.name else f"{kinds[i].capitalize()} {i + 1}", kind=p.kind if p else kinds[i],
            faces=int(counts[i]), area_share=float(np.bincount(labels, weights=area, minlength=k)[i] / max(total, 1e-30)),
            relevance=float(rel[i]), silhouette=float(silh[i]), edge_protection=float(edge[i]),
            complexity=float(cplx[i]),
            # more relevant parts may deviate less: 1.5 % (unimportant) .. 0.5 % (very important)
            max_deviation=p.max_deviation if p else round(1.5 - 1.0 * float(np.clip(rel[i], 0, 1)), 3),
            min_tris=p.min_tris if p else 0, detail_factor=p.detail_factor if p else 1.0,
            stylize_factor=p.stylize_factor if p else 1.0, protected=p.protected if p else False,
            source=p.source if p else source)
        segs.append(seg)
    return Segmentation(labels, segs, {"segments": k, "faces": int(len(labels))})


def palette(k, seed=7):
    """Distinct colours (k, 4) for the viewport (golden-ratio hue steps)."""
    out = np.ones((k, 4))
    h = (np.arange(k) * 0.61803398875 + 0.13) % 1.0
    sat = 0.55 + 0.25 * ((np.arange(k) * 7919) % 3) / 2.0
    val = 0.95 - 0.2 * ((np.arange(k) * 104729) % 2)
    for i in range(k):
        hh = h[i] * 6.0
        c = val[i] * sat[i]
        x = c * (1 - abs(hh % 2 - 1))
        r, g, b = [(c, x, 0), (x, c, 0), (0, c, x), (0, x, c), (x, 0, c), (c, 0, x)][int(hh) % 6]
        mm = val[i] - c
        out[i, :3] = (r + mm, g + mm, b + mm)
    return out
