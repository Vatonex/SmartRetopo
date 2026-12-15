"""Logging to the console and to a Blender text block (``SmartRetopo_Log``)."""

from __future__ import annotations

import logging
import time

log = logging.getLogger("smart_retopo")
if not log.handlers:
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("[SmartRetopo] %(levelname)s: %(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)

TEXT_NAME = "SmartRetopo_Log"


def to_text(level: str, message: str):
    """Append a line to the log text block (visible in Blender's Text Editor)."""
    try:
        import bpy

        txt = bpy.data.texts.get(TEXT_NAME) or bpy.data.texts.new(TEXT_NAME)
        txt.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {level}: {message}\n")
    except Exception:  # writing the log must never break an operation
        pass


def info(msg):
    log.info(msg)
    to_text("INFO", msg)


def warning(msg):
    log.warning(msg)
    to_text("WARNING", msg)


def error(msg):
    log.error(msg)
    to_text("ERROR", msg)
