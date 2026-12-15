"""Build the installable add-on ZIP: dist/smart_retopo-<version>.zip

The archive has the layout produced by ``blender --command extension build``
(manifest at the archive root), so it can be installed in Blender 4.2+ via
Edit > Preferences > Get Extensions > (menu) Install from Disk.

Usage: python scripts/build_zip.py
"""

import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "smart_retopo")


def version():
    with open(os.path.join(PKG, "blender_manifest.toml"), encoding="utf-8") as fh:
        m = re.search(r'^version\s*=\s*"([^"]+)"', fh.read(), re.M)
    return m.group(1)


def build():
    out_dir = os.path.join(ROOT, "dist")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"smart_retopo-{version()}.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for base, dirs, files in os.walk(PKG):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for f in sorted(files):
                if f.endswith((".pyc", ".pyo")):
                    continue
                full = os.path.join(base, f)
                zf.write(full, os.path.relpath(full, PKG))
        for extra in ("README.md", "LICENSE"):
            p = os.path.join(ROOT, extra)
            if os.path.isfile(p):
                zf.write(p, extra)
    return out


if __name__ == "__main__":
    path = build()
    print(path)
    sys.exit(0)
