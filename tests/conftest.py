import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))


def load_core():
    """Import the add-on's core/backends without registering the add-on."""
    if "smart_retopo" not in sys.modules:
        pkg = types.ModuleType("smart_retopo")
        pkg.__path__ = [os.path.join(ROOT, "smart_retopo")]
        sys.modules["smart_retopo"] = pkg
    import importlib

    return importlib
