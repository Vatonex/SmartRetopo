"""Live map preview: one map (AO, curvature or edge wear) baked at a small
resolution with the current settings and shown on the result object.

* The preview uses the same bake code as *Bake Detail Maps* (``bake_backend.bake``
  with ``preview=True``): widths are given in model size, so lines and bands look
  the same as in the final bake, only less sharp.
* The object's material slots are only re-assigned (never changed); turning the
  preview off restores the previous assignment. No files are written.
* While a preview is active, changing a setting of that map schedules a
  recomputation shortly after the last change (``bpy.app.timers``).
"""

from __future__ import annotations

import time

import bpy

from . import bake_backend as bk
from . import blender_backend as bb

LIVE_KEY = "sr_live_map"
RESTORE_KEY = "sr_preview_restore"
LIVE_PREFIX = "SRLive_"
MAPS = ("ao", "curvature", "edge_wear", "edge_highlight")
DEBOUNCE = 0.4                     # seconds after the last change

_pending = {}                      # object name -> time of the last change
_high_cache = {}                   # (source name, vertex count, modifiers) -> TriMesh
_status = {}                       # object name -> last message
_in_timer = False                  # True while the live-update timer runs (no edit-mode operators then)


def status(obj):
    return _status.get(obj.name, "") if obj else ""


def active_map(obj):
    return obj.get(LIVE_KEY) if obj is not None else None


def _source_mesh(obj, use_modifiers):
    """High-poly TriMesh of the result's original (cached); the result itself if it has none."""
    from ..operators import common

    src = bpy.data.objects.get(obj.get(common.RESULT_SOURCE_KEY) or "")
    target = src if src is not None else obj
    key = (target.name, len(target.data.vertices), bool(use_modifiers))
    tm = _high_cache.get(key)
    if tm is None:
        _high_cache.clear()
        tm, _ = bb.mesh_to_trimesh(target, use_evaluated=bool(use_modifiers))
        _high_cache[key] = tm
    return tm, src is not None


def _base(obj):
    return f"{LIVE_PREFIX}{bpy.path.clean_name(obj.name)}"


def _remember_slots(obj):
    if RESTORE_KEY not in obj:
        obj[RESTORE_KEY] = [m.name if m else "" for m in obj.data.materials]


def compute(context, obj, map_name):
    """Bake ``map_name`` at the preview resolution and show it. Returns a message."""
    from ..operators import bake as bake_op
    from ..operators import common

    s = context.scene.smart_retopo
    if map_name not in MAPS:
        raise ValueError(f"Unknown map '{map_name}'.")
    t0 = time.perf_counter()
    report = common.load_report(obj) or {}
    high, has_source = _source_mesh(obj, report.get("use_modifiers", s.use_modifiers))
    needs_source = (map_name == "ao" and s.ao_source == "ORIGINAL") or (
        map_name in ("curvature", "edge_wear") and s.curvature_source == "HIGH"
        and not (map_name == "curvature" and s.curvature_mode != "LEGACY"))
    if needs_source and not has_source:
        raise ValueError("This setting bakes from the original, but the object is not a SmartRetopo result.")
    res = int(s.live_resolution)
    bs = bake_op.bake_settings(s, _base(obj), "")
    bs.maps = (map_name,)
    bs.resolution = res
    bs.preview = True
    bs.recreate_uvs = False            # existing UVs are used; missing ones are created once
    bs.margin_px = 2
    _remember_slots(obj)
    from ..core import mesh_analysis as ma

    if not bk.has_uvs(obj):
        if _in_timer:
            raise ValueError("The object has no UVs; turn the preview off and on again to create them.")
        bake_op.prepare_uvs(context, obj, bs)

    rep = ma.run(bk.bake(context, obj, high, bs))
    img = bpy.data.images.get(rep["files"][map_name])
    show(obj, map_name, img, s)
    obj[LIVE_KEY] = map_name
    sec = time.perf_counter() - t0
    msg = f"{map_name.replace('_', ' ').title()} preview: {res} px in {sec:.1f} s"
    if rep.get("uv", {}).get("created"):
        msg += " (UVs created)"
    _status[obj.name] = msg
    return msg


def _live_images(obj):
    out = {}
    for m in MAPS:
        img = bpy.data.images.get(f"{_base(obj)}_{m}")
        if img is not None:
            out[m] = img
    return out


def show(obj, map_name, img, s):
    """Display material for the live map (``s.live_display``: MAP or MATERIAL)."""
    name = f"SR_LivePreview_{bpy.path.clean_name(obj.name)}"
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt = bk._ensure_material_nodes(mat)
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (900, 0)
    imgs = _live_images(obj)
    imgs[map_name] = img

    def tex(key, y):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = imgs[key]
        n.interpolation = "Linear"
        n.location = (-700, y)
        return n.outputs["Color"]

    def math(op, a, b=None, c=None, y=0, x=-300):
        n = nt.nodes.new("ShaderNodeMath")
        n.operation = op
        n.location = (x, y)
        for i, v in enumerate((a, b, c)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = float(v)
            else:
                nt.links.new(v, n.inputs[i])
        return n.outputs[0]

    def mix(a, b, fac, blend="MIX", y=0, x=300):
        n = nt.nodes.new("ShaderNodeMix")
        n.data_type = "RGBA"
        n.blend_type = blend
        n.location = (x, y)
        sk = {i.identifier: i for i in n.inputs}
        for key, v in (("Factor_Float", fac), ("A_Color", a), ("B_Color", b)):
            if isinstance(v, (tuple, list)):
                sk[key].default_value = v
            elif isinstance(v, (int, float)):
                sk[key].default_value = float(v)
            else:
                nt.links.new(v, sk[key])
        return next(o for o in n.outputs if o.identifier == "Result_Color")

    def curvature_view(c):
        view = s.live_curv_view
        if view == "CONVEX":
            return math("MAXIMUM", math("MULTIPLY_ADD", c, 2.0, -1.0, y=300), 0.0, y=300, x=-100)
        if view == "CONCAVE":
            return math("MAXIMUM", math("MULTIPLY_ADD", c, -2.0, 1.0, y=150), 0.0, y=150, x=-100)
        return c

    if s.live_display == "MAP":
        val = tex(map_name, 0)
        if map_name == "curvature":
            val = curvature_view(val)
        em = nt.nodes.new("ShaderNodeEmission")
        em.location = (600, 0)
        nt.links.new(val, em.inputs["Color"])
        nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    else:
        # the whole look (base colour, curvature, edge wear, AO) with the object's palette;
        # maps that are not baked (unticked) are left out, the previewed one is always in
        from . import look_material as lm

        use = {"ao": s.bake_ao, "curvature": s.bake_curvature, "edge_wear": s.bake_edge_wear,
               "edge_highlight": s.bake_edge_highlight}
        sel = {k: v for k, v in imgs.items() if use[k] or k == map_name}
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
        lm.wire(nt, bsdf, sel, bk.object_palette_seed(obj), glow=s.hl_glow)
        out.location = (bsdf.location.x + 400, 0)
    me = obj.data
    if len(me.materials):
        for i in range(len(me.materials)):
            me.materials[i] = mat
    else:
        me.materials.append(mat)


def recolor(obj):
    """Apply the object's (new) palette to its bake material and live preview."""
    from . import look_material as lm

    seed = bk.object_palette_seed(obj)
    done = 0
    names = {f"SR_LivePreview_{bpy.path.clean_name(obj.name)}"}
    names.update(m.name for m in obj.data.materials if m)
    restore = obj.get(RESTORE_KEY)
    if restore:
        names.update(n for n in restore if n)
    for n in names:
        m = bpy.data.materials.get(n)
        if m is not None and m.node_tree is not None and lm.set_palette(m.node_tree, seed):
            done += 1
    return done


def deactivate(obj):
    """Turn the live preview off: restore the material assignment, drop the live images."""
    restore = obj.get(RESTORE_KEY)
    me = obj.data
    if restore is not None:
        names = list(restore)
        if not names:
            me.materials.clear()
        else:
            for i, name in enumerate(names):
                if i < len(me.materials):
                    me.materials[i] = bpy.data.materials.get(name) if name else None
        del obj[RESTORE_KEY]
    if LIVE_KEY in obj:
        del obj[LIVE_KEY]
    for img in list(_live_images(obj).values()):
        bpy.data.images.remove(img)
    for m in list(bpy.data.materials):
        if m.users == 0 and (m.name.startswith(bk.BAKE_MATERIAL_PREFIX + LIVE_PREFIX)
                             or m.name.startswith("SR_LivePreview_")):
            bpy.data.materials.remove(m)
    _pending.pop(obj.name, None)
    _status.pop(obj.name, None)


# ------------------------------------------------------------- live updates
MAP_OF_SETTING = {
    "ao": ("ao_source", "ao_distance", "ao_samples", "ao_smoothing", "bake_ray_distance"),
    "curvature": ("curvature_mode", "curv_convex_strength", "curv_concave_strength", "curv_radius",
                  "curv_edge_width", "curv_min_angle", "curv_micro_filter", "curv_contrast", "curv_falloff",
                  "curv_smoothing", "curvature_source", "bake_ray_distance"),
    "edge_wear": ("curvature_source", "wear_style", "wear_edge_angle", "wear_min_length", "wear_width",
                  "wear_variation", "wear_corner_dots", "bake_ray_distance"),
    "edge_highlight": ("hl_edge_angle", "hl_tip_angle", "hl_width", "hl_length", "hl_min_length", "hl_variation",
                       "hl_opacity"),
}
DISPLAY_SETTINGS = ("live_display", "live_curv_view", "hl_glow")


def setting_changed(context, key):
    """Called from property updates: schedule a recomputation of the live map that uses ``key``."""
    obj = context.active_object if context else None
    if obj is not None and key == "hl_glow":
        # the glow is a material value: update the bake material right away as well
        from . import look_material as lm

        for mat in obj.data.materials:
            if mat is not None and mat.node_tree is not None:
                lm.set_glow(mat.node_tree, context.scene.smart_retopo.hl_glow)
    if obj is None or active_map(obj) is None:
        return
    m = active_map(obj)
    if key in DISPLAY_SETTINGS:
        img = bpy.data.images.get(f"{_base(obj)}_{m}")
        if img is not None:
            show(obj, m, img, context.scene.smart_retopo)
        return
    if key not in ("live_resolution", "bake_antialiasing", "bake_padding") and key not in MAP_OF_SETTING.get(m, ()):
        return
    _pending[obj.name] = time.monotonic()
    if not bpy.app.timers.is_registered(_timer):
        bpy.app.timers.register(_timer, first_interval=DEBOUNCE)


def _needs_operator(context, map_name):
    """Maps that are baked with Cycles (bpy.ops.object.bake): not run from the timer."""
    s = context.scene.smart_retopo
    if map_name == "ao":
        return True
    return s.curvature_source == "HIGH" and (map_name == "edge_wear" or
                                             (map_name == "curvature" and s.curvature_mode == "LEGACY"))


def _timer():
    global _in_timer
    now = time.monotonic()
    wait = None
    for name, t in list(_pending.items()):
        if now - t < DEBOUNCE:
            wait = DEBOUNCE - (now - t) if wait is None else min(wait, DEBOUNCE - (now - t))
            continue
        del _pending[name]
        obj = bpy.data.objects.get(name)
        if obj is None or active_map(obj) is None:
            continue
        if _needs_operator(bpy.context, active_map(obj)):
            # Cycles bakes are operators; running them from a timer can crash Blender
            _status[name] = "Settings changed: click the refresh button to update this preview"
            for win in bpy.context.window_manager.windows if bpy.context.window_manager else ():
                for area in win.screen.areas:
                    area.tag_redraw()
            continue
        try:
            _in_timer = True
            compute(bpy.context, obj, active_map(obj))
        except Exception as e:  # noqa: BLE001 - shown in the panel, the timer must not die
            _status[name] = f"Preview failed: {e}"
        finally:
            _in_timer = False
        for win in bpy.context.window_manager.windows if bpy.context.window_manager else ():
            for area in win.screen.areas:
                area.tag_redraw()
    return wait


def run_pending_now(context):
    """Run all scheduled recomputations immediately (used by tests)."""
    for name in list(_pending):
        _pending[name] = -1e9
    _timer()
