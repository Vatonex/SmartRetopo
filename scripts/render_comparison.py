"""Render the original and result objects side by side (Cycles, CPU).

args: blend target out(.png|.jpg) view(front|34|back|side) wire(0|1) [heat | NAME1,NAME2,...]
Without names the objects SR_<target> and DEC_<target> are shown.
Environment: HEAD=1 renders a 3x close-up of the top of the image (HY0/HY1 = vertical range).
"""
import sys, math
import bpy
from mathutils import Vector

blend, target, out, view, wire = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5] == "1"
heat = len(sys.argv) > 6 and sys.argv[6] == "heat"
names = sys.argv[6].split(",") if len(sys.argv) > 6 and not heat else None
bpy.ops.wm.open_mainfile(filepath=blend)
sc = bpy.context.scene
src = bpy.data.objects["mesh_node"]
objs = [src] if heat else ([src] + [bpy.data.objects[n] for n in names] if names else [src, bpy.data.objects[f"SR_{target}"], bpy.data.objects[f"DEC_{target}"]])
for o in bpy.data.objects:
    o.hide_render = o not in objs

# clay material (+ optional wireframe, importance heat)
def mat(wireframe, use_heat=False):
    m = bpy.data.materials.new("clay_w" if wireframe else "clay")
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.62, 0.55, 0.47, 1)
    bsdf.inputs["Roughness"].default_value = 0.6
    if use_heat:
        a = nt.nodes.new("ShaderNodeAttribute"); a.attribute_name = "SR_Importance_Color"
        nt.links.new(a.outputs["Color"], bsdf.inputs["Base Color"])
    if wireframe:
        w = nt.nodes.new("ShaderNodeWireframe"); w.use_pixel_size = True; w.inputs[0].default_value = 0.7
        mix = nt.nodes.new("ShaderNodeMixShader")
        dark = nt.nodes.new("ShaderNodeBsdfDiffuse"); dark.inputs[0].default_value = (0.05, 0.05, 0.05, 1)
        out_n = nt.nodes["Material Output"]
        nt.links.new(w.outputs[0], mix.inputs[0])
        nt.links.new(bsdf.outputs[0], mix.inputs[1])
        nt.links.new(dark.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out_n.inputs[0])
    return m

m_plain, m_wire = mat(False, heat), mat(True)
lo = Vector((1e9,) * 3); hi = Vector((-1e9,) * 3)
for v in src.data.vertices:
    p = src.matrix_world @ v.co
    lo = Vector(map(min, lo, p)); hi = Vector(map(max, hi, p))
size = hi - lo
center = (lo + hi) / 2
gap = max(size.x, size.y) * 1.15
base = src.location.copy()
for i, o in enumerate(objs):
    o.data.materials.clear()
    o.data.materials.append(m_wire if (wire and i > 0) else m_plain)
    o.data.polygons.foreach_set("use_smooth", [False] * len(o.data.polygons))
    o.location = (base.x + (i - (len(objs) - 1) / 2) * gap, base.y, base.z)
    o.data.update()

az = {"front": 0.0, "34": math.radians(35), "back": math.pi, "side": math.radians(90)}[view]
cam = bpy.data.cameras.new("c"); cam.type = "ORTHO"
cam.ortho_scale = max(size.z * 1.1, len(objs) * gap * 1.02)
co = bpy.data.objects.new("cam", cam); sc.collection.objects.link(co); sc.camera = co
d = 6.0
co.location = (center.x + d * math.sin(az), center.y - d * math.cos(az), center.z)
co.rotation_euler = (math.radians(90), 0, az)
sc.render.resolution_x = 360 * len(objs)
sc.render.resolution_y = int(sc.render.resolution_x * size.z * 1.1 / cam.ortho_scale) if len(objs) * gap * 1.02 > size.z * 1.1 else 520
# lights
sun = bpy.data.lights.new("sun", "SUN"); sun.energy = 3.0
so = bpy.data.objects.new("sun", sun); sc.collection.objects.link(so)
so.rotation_euler = (math.radians(50), 0, az + math.radians(-35))
world = bpy.data.worlds.new("w"); sc.world = world; world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.35, 0.37, 0.42, 1)
world.node_tree.nodes["Background"].inputs[1].default_value = 0.6
sc.render.engine = "CYCLES"; sc.cycles.samples = 24; sc.cycles.device = "CPU"
sc.cycles.use_denoising = False
import os
if os.environ.get("HEAD"):
    sc.render.resolution_percentage = 300
    sc.render.use_border = True; sc.render.use_crop_to_border = True
    sc.render.border_min_x, sc.render.border_max_x = 0.0, 1.0
    sc.render.border_min_y, sc.render.border_max_y = float(os.environ.get("HY0", "0.74")), float(os.environ.get("HY1", "0.99"))
if out.lower().endswith(".jpg"):
    sc.render.image_settings.file_format = "JPEG"
    sc.render.image_settings.quality = 85
sc.render.filepath = out
bpy.ops.render.render(write_still=True)
