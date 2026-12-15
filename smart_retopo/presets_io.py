"""Loading, applying and saving presets.

Built-in presets live in ``presets/presets.json`` inside the add-on. When the
user saves a preset, the values are written to a user file outside the
add-on folder (so updates of the add-on do not overwrite them). User values
override built-in ones with the same key.
"""

from __future__ import annotations

import json
import os

import bpy

PRESET_FIELDS = (
    "target_tris",
    "silhouette_protection",
    "sharp_edge_protection",
    "thin_protection",
    "detail_preservation",
    "head_priority",
    "facet_strength",
)

_BUILTIN = os.path.join(os.path.dirname(__file__), "presets", "presets.json")


def user_preset_path(create=False):
    base = None
    try:  # Blender 4.2+ extensions
        base = bpy.utils.extension_path_user(__package__, path="presets", create=create)
    except Exception:
        base = None
    if not base:
        base = bpy.utils.user_resource("CONFIG", path="smart_retopo", create=create)
    return os.path.join(base, "user_presets.json")


def load_presets():
    with open(_BUILTIN, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    try:
        path = user_preset_path()
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as fh:
                user = json.load(fh)
            for key, vals in user.items():
                data.setdefault(key, {}).update(vals)
    except (OSError, ValueError):
        pass  # a broken user file must not break the add-on; built-ins still work
    return data


def apply_preset(settings, key):
    data = load_presets().get(key)
    if not data:
        return False
    for f in PRESET_FIELDS:
        if f in data:
            setattr(settings, f, data[f])
    settings.target_mode = "COUNT"
    return True


def save_preset(settings, key):
    path = user_preset_path(create=True)
    user = {}
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                user = json.load(fh)
        except (OSError, ValueError):
            user = {}
    user[key] = {f: getattr(settings, f) for f in PRESET_FIELDS}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(user, fh, indent=2)
    return path


def reset_user_presets():
    path = user_preset_path()
    if os.path.isfile(path):
        os.remove(path)
        return True
    return False
