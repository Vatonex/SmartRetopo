"""The look material: all baked maps combined on one base colour, as intended for
a single-colour figure in Unreal, with a random palette from one colour family.

Node chain (every step is a labelled node, values can be changed in the editor):

    Base colour
    -> Convex Curvature   lighter tint of the base   subtle accent of the facets
    -> Concave Curvature  dark tint of the base      dark geometric transitions
    -> Edge Wear          light, desaturated tint    clearly visible chipped edges
    -> x AO (factor)                                 depth between the parts
    -> Edge Highlight     near-white tint of the hue     sharp edges and tips: glossy
                          (roughness 0.08) and glowing (emission, Glow Strength)
    -> Principled BSDF (roughness 0.45 elsewhere)

Curvature is split as in Unreal: Convex = max(0, 2c - 1), Concave = max(0, 1 - 2c)
(Map Range nodes, clamped). The curvature map is never connected to Normal.

Palette: one random hue per palette; all four colours are variations of it
(lightness and saturation), so they always belong to the same colour family.
"""

from __future__ import annotations

import colorsys
import random

LOOK_KEY = "sr_look_seed"
NODE_PREFIX = "SR_Look_"
# 0.16: edge wear 0.9 -> 0.75, highlight tint 0.6 -> 0.35, glow 3 -> 1 (white-looking accents before)
STRENGTH = {"convex": 0.35, "concave": 0.75, "edge_wear": 0.75, "ao": 0.8, "highlight": 0.35, "glow": 1.0}


def _lin(c):
    """sRGB (0..1) -> linear, for colour sockets."""
    return tuple(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c)


def palette(seed):
    """Four colours of one colour family (linear RGBA): base, convex, concave, wear."""
    rng = random.Random(int(seed))
    h = rng.random()
    s = rng.uniform(0.40, 0.75)
    v = rng.uniform(0.42, 0.62)

    def hsv(dh, ss, vv):
        return _lin(colorsys.hsv_to_rgb((h + dh) % 1.0, min(max(ss, 0.0), 1.0), min(max(vv, 0.0), 1.0))) + (1.0,)

    pal = {
        "base": hsv(0.0, s, v),
        "convex": hsv(rng.uniform(-0.03, 0.03), s * 0.75, min(1.0, v * 1.45 + 0.05)),
        "concave": hsv(rng.uniform(-0.02, 0.02), min(1.0, s * 1.15 + 0.05), v * 0.28),
        # accents stay in the colour family: lighter but still clearly tinted (not near white)
        "edge_wear": hsv(rng.uniform(-0.04, 0.04), s * 0.6, min(1.0, v * 1.45 + 0.1)),
        "_skip": rng.random(),       # keeps the random sequence (hues) of older palettes
        "highlight": hsv(rng.uniform(-0.02, 0.02), s * 0.5, min(1.0, v * 1.7 + 0.15)),
    }
    del pal["_skip"]
    return pal


def new_seed():
    return random.randrange(1, 2 ** 31 - 1)


BASE_COLOR_ATTR = "SR_BaseColor"     # per-face base colour (multi-colour figures)
GLOW_ATTR = "SR_Glow"                # per-face self-illumination 0..1 (e.g. flames)


def wire(nt, bsdf, images, seed, x0=-900, glow=None, base_attr=None, glow_attr=None):
    """Build the look in node tree ``nt`` feeding ``bsdf``.

    ``images``: {map name: existing image texture node or bpy image}; maps that are
    missing are skipped. Returns the palette used."""
    pal = palette(seed)

    def node(kind, name, label, loc):
        n = nt.nodes.new(kind)
        n.name = NODE_PREFIX + name
        n.label = label
        n.location = loc
        return n

    def tex(key, y):
        src = images[key]
        if hasattr(src, "outputs"):          # an image texture node already in the tree
            src.location = (x0, y)
            return src.outputs["Color"]
        n = node("ShaderNodeTexImage", "img_" + key, key, (x0, y))
        n.image = src
        n.interpolation = "Linear"
        return n.outputs["Color"]

    def rgb(key, label, y):
        n = node("ShaderNodeRGB", "col_" + key, label, (x0 + 300, y))
        n.outputs[0].default_value = pal[key]
        return n.outputs[0]

    def value(key, label, y, v=None):
        n = node("ShaderNodeValue", "str_" + key, label, (x0 + 300, y))
        n.outputs[0].default_value = STRENGTH[key] if v is None else float(v)
        return n.outputs[0]

    def mul(a, b, name, loc):
        n = node("ShaderNodeMath", name, "", loc)
        n.operation = "MULTIPLY"
        n.use_clamp = True
        nt.links.new(a, n.inputs[0])
        nt.links.new(b, n.inputs[1])
        return n.outputs[0]

    def mix(a, b, fac, blend, name, label, loc):
        n = node("ShaderNodeMix", name, label, loc)
        n.data_type = "RGBA"
        n.blend_type = blend
        n.clamp_factor = True
        sk = {i.identifier: i for i in n.inputs}
        nt.links.new(fac, sk["Factor_Float"])
        nt.links.new(a, sk["A_Color"])
        nt.links.new(b, sk["B_Color"])
        return next(o for o in n.outputs if o.identifier == "Result_Color")

    def map_range(src, f0, f1, name, label, loc):
        n = node("ShaderNodeMapRange", name, label, loc)
        n.clamp = True
        n.inputs["From Min"].default_value = f0
        n.inputs["From Max"].default_value = f1
        n.inputs["To Min"].default_value = 0.0
        n.inputs["To Max"].default_value = 1.0
        nt.links.new(src, n.inputs["Value"])
        return n.outputs["Result"]

    if base_attr:
        # multi-colour: the base colour comes from a face colour attribute and every
        # accent is derived from it (lighter / darker variant of each part's own colour)
        at = node("ShaderNodeAttribute", "base_attr", "Base Color (per part)", (x0, 650))
        at.attribute_name = base_attr
        base_out = at.outputs["Color"]

        def derived(key, label, y, toward, amount):
            n = node("ShaderNodeMix", "col_" + key, label, (x0 + 300, y))
            n.data_type = "RGBA"
            n.blend_type = "MIX"
            sk = {i.identifier: i for i in n.inputs}
            sk["Factor_Float"].default_value = amount
            nt.links.new(base_out, sk["A_Color"])
            sk["B_Color"].default_value = toward
            return next(o for o in n.outputs if o.identifier == "Result_Color")

        derived_cols = {
            "convex": derived("convex", "Convex Color = base, lighter", -150, (1, 1, 1, 1), 0.3),
            "concave": derived("concave", "Concave Color = base, darker", -550, (0, 0, 0, 1), 0.72),
            "edge_wear": derived("edge_wear", "Edge Wear Color = base, light", -950, (1, 1, 1, 1), 0.5),
            "highlight": derived("highlight", "Highlight Color = base, very light", -1550, (1, 1, 1, 1), 0.65),
        }

        def rgb(key, label, y):  # noqa: F811 - per-part variants instead of fixed palette colours
            return derived_cols[key] if key in derived_cols else base_out

        col = base_out
    else:
        col = rgb("base", "Base Color", 500)
    x = x0 + 600
    if "curvature" in images:
        c = tex("curvature", 200)
        convex = map_range(c, 0.5, 1.0, "convex", "Convex = max(0, 2c - 1)", (x0 + 300, 300))
        concave = map_range(c, 0.5, 0.0, "concave", "Concave = max(0, 1 - 2c)", (x0 + 300, 50))
        col = mix(col, rgb("convex", "Convex Color (facet accent)", -150),
                  mul(convex, value("convex", "Convex Strength", -350), "convex_f", (x, 300)),
                  "MIX", "mix_convex", "Convex Curvature: subtle facet accent", (x + 200, 400))
        col = mix(col, rgb("concave", "Concave Color (dark transitions)", -550),
                  mul(concave, value("concave", "Concave Strength", -750), "concave_f", (x, 50)),
                  "MIX", "mix_concave", "Concave Curvature: dark transitions", (x + 400, 250))
    if "edge_wear" in images:
        w = tex("edge_wear", -100)
        col = mix(col, rgb("edge_wear", "Edge Wear Color (chipped edges)", -950),
                  mul(w, value("edge_wear", "Edge Wear Strength", -1150), "wear_f", (x, -150)),
                  "MIX", "mix_wear", "Edge Wear: chipped edges", (x + 600, 100))
    if "ao" in images:
        a = tex("ao", -400)
        col = mix(col, a, value("ao", "AO Strength", -1350), "MULTIPLY", "mix_ao", "AO: depth between parts",
                  (x + 800, -50))
    bsdf.inputs["Roughness"].default_value = 0.45
    if "edge_highlight" in images:
        h = tex("edge_highlight", -700)
        hcol = rgb("highlight", "Highlight Color (glowing edges)", -1550)
        col = mix(col, hcol, mul(h, value("highlight", "Highlight Tint", -1750), "hl_f", (x, -450)),
                  "MIX", "mix_highlight", "Edge Highlight: sharp edges and tips", (x + 1000, -150))
        rough = node("ShaderNodeMapRange", "hl_rough", "Highlight: glossy (roughness 0.45 -> 0.08)", (x + 1000, -450))
        rough.clamp = True
        rough.inputs["To Min"].default_value = 0.45
        rough.inputs["To Max"].default_value = 0.08
        nt.links.new(h, rough.inputs["Value"])
        nt.links.new(rough.outputs["Result"], bsdf.inputs["Roughness"])
        nt.links.new(hcol, bsdf.inputs["Emission Color"])
        nt.links.new(mul(h, value("glow", "Glow Strength", -1950, glow), "hl_glow", (x + 1000, -650)),
                     bsdf.inputs["Emission Strength"])
    if glow_attr:
        # self-illuminated parts (e.g. flames): emit their own colour, glow 0..1 per face
        g = node("ShaderNodeAttribute", "glow_attr", "Glow (per part, 0..1)", (x0, 800))
        g.attribute_name = glow_attr
        pg = node("ShaderNodeValue", "part_glow", "Part Glow Strength", (x0 + 300, 800))
        pg.outputs[0].default_value = 0.8
        gs = mul(g.outputs["Fac"], pg.outputs[0], "part_glow_f", (x + 1000, 800))
        # glowing parts emit their own pure colour (not the light accent colours), so
        # flames stay saturated; elsewhere the highlight colour is kept
        glow_src = base_out if base_attr else col
        if bsdf.inputs["Emission Color"].is_linked:
            step = node("ShaderNodeMath", "glow_mask", "glowing part (glow > 0)", (x + 1000, 950))
            step.operation = "GREATER_THAN"
            nt.links.new(g.outputs["Fac"], step.inputs[0])
            step.inputs[1].default_value = 0.0
            ecol = mix(bsdf.inputs["Emission Color"].links[0].from_socket, glow_src, step.outputs[0], "MIX",
                       "glow_col", "Emission colour: highlight or glowing part", (x + 1200, 800))
        else:
            ecol = glow_src
        if bsdf.inputs["Emission Strength"].is_linked:
            add = node("ShaderNodeMath", "glow_sum", "Glow + Highlight", (x + 1200, 600))
            add.operation = "ADD"
            nt.links.new(bsdf.inputs["Emission Strength"].links[0].from_socket, add.inputs[0])
            nt.links.new(gs, add.inputs[1])
            gs = add.outputs[0]
        nt.links.new(ecol, bsdf.inputs["Emission Color"])
        nt.links.new(gs, bsdf.inputs["Emission Strength"])
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.location = (x + 1100, 0)
    for n in nt.nodes:
        if n.type == "OUTPUT_MATERIAL":
            n.location = (x + 1500, 0)
    return pal


def set_glow(nt, glow):
    n = nt.nodes.get(NODE_PREFIX + "str_glow")
    if n is None:
        return False
    n.outputs[0].default_value = float(glow)
    return True


def set_palette(nt, seed):
    """Recolour an existing look (the strengths and any edits elsewhere stay)."""
    pal = palette(seed)
    found = False
    for key, col in pal.items():
        n = nt.nodes.get(NODE_PREFIX + "col_" + key)
        if n is not None:
            n.outputs[0].default_value = col
            found = True
    return found
