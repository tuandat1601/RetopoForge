"""RetopoForge — 1-Click Auto-Retopology Extension for Blender 5.0+."""

import importlib

if "ui_panel" in locals():
    from . import retopo_engine, ui_panel

    importlib.reload(retopo_engine)
    importlib.reload(ui_panel)
else:
    from . import ui_panel


def register() -> None:
    ui_panel.register()


def unregister() -> None:
    ui_panel.unregister()
