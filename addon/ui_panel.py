"""Clean 1-Click N-Panel UI for RetopoForge (Blender 5.0+)."""

from __future__ import annotations

import time
from typing import Optional

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup

from . import retopo_engine


_pending_job: Optional[retopo_engine.PendingRetopoJob] = None
_last_status: str = ""
_last_source_name: str = ""
_last_retopo_name: str = ""


def _poll_mesh_object(_self, obj: bpy.types.Object) -> bool:
    return obj is not None and obj.type == "MESH"


def _tag_view3d_redraw() -> None:
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _reset_runtime_state() -> None:
    global _pending_job, _last_status, _last_source_name, _last_retopo_name
    _pending_job = None
    _last_status = ""
    _last_source_name = ""
    _last_retopo_name = ""
    if bpy.app.timers.is_registered(_poll_quadriflow_timer):
        bpy.app.timers.unregister(_poll_quadriflow_timer)


@persistent
def _on_load_pre(_dummy=None) -> None:
    """Clear pending async job and cached object names when opening a new .blend file."""
    _reset_runtime_state()


def _resolve_source_and_retopo(
    context: bpy.types.Context,
) -> tuple[Optional[bpy.types.Object], Optional[bpy.types.Object]]:
    """Resolve (source_obj, retopo_obj) robustly from object props, UI override, or selection."""
    settings = context.scene.retopoforge
    retopo = context.active_object
    if retopo is None or retopo.type != "MESH":
        retopo = bpy.data.objects.get(_last_retopo_name)

    src = None
    # 1. Explicit UI Source override
    if settings.bake_source is not None and settings.bake_source != retopo:
        src = settings.bake_source

    # 2. Persistent custom property or *_Retopo name convention on active mesh
    if src is None and retopo is not None:
        src = retopo_engine.get_source_object(retopo)

    # 3. Manual 2-mesh selection (retopo is active, source is the other selected mesh)
    if src is None and retopo is not None:
        for obj in context.selected_objects:
            if obj != retopo and obj.type == "MESH":
                src = obj
                break

    # 4. Last-session module fallback
    if src is None and _last_source_name:
        cand = bpy.data.objects.get(_last_source_name)
        if cand is not None and cand != retopo and cand.type == "MESH":
            src = cand

    return src, retopo


def _poll_quadriflow_timer() -> Optional[float]:
    """Wait for Blender's background QuadriFlow job to finish, then finalize."""
    global _pending_job, _last_status, _last_retopo_name

    job = _pending_job
    if job is None:
        return None

    retopo_obj = bpy.data.objects.get(job.retopo_obj_name)
    if retopo_obj is None:
        _pending_job = None
        _tag_view3d_redraw()
        return None

    if time.monotonic() - job.started_time > 120.0:
        retopo_engine.clear_marker_attribute(retopo_obj)
        _pending_job = None
        _last_status = "Timed out (cancelled)."
        _tag_view3d_redraw()
        return None

    if not retopo_engine.is_quadriflow_done(retopo_obj):
        return 0.15

    _pending_job = None
    try:
        res = retopo_engine.finalize_auto_retopo(bpy.context, job)
        _last_retopo_name = res.retopo_obj.name
        _last_status = f"{res.quads:,} quads | {res.tris} tris (-{res.reduction_pct:.1f}%)"
    except Exception as exc:
        _last_status = f"Error: {exc}"
    finally:
        _tag_view3d_redraw()
    return None


class RetopoForgeSettings(PropertyGroup):
    # Retopo settings
    target_faces: IntProperty(
        name="Target Faces",
        description="Target quad face count",
        default=1500,
        min=100,
        max=200000,
        soft_min=300,
        soft_max=20000,
    )
    symmetry_x: BoolProperty(
        name="Symmetry X",
        description="Enable if the mesh is symmetric across the X axis",
        default=False,
    )
    keep_original: BoolProperty(
        name="Keep Original",
        description="Keep the original high-poly mesh (hidden after retopo)",
        default=True,
    )
    preserve_sharp: BoolProperty(
        name="Preserve Sharp",
        description="Preserve sharp edges (recommended for hard-surface & armor)",
        default=False,
    )
    preserve_boundary: BoolProperty(
        name="Preserve Boundary",
        description="Preserve open mesh borders (recommended for clothing, capes, helmets)",
        default=False,
    )

    # Bake PBR settings
    bake_resolution: EnumProperty(
        name="Resolution",
        description="Baked PBR texture resolution",
        items=[
            ("1024", "1K", "1024x1024 (Fast preview / mobile)"),
            ("2048", "2K", "2048x2048 (Standard game asset)"),
            ("4096", "4K", "4096x4096 (Hero asset / close-up)"),
        ],
        default="2048",
    )
    bake_auto_uv: BoolProperty(
        name="Overwrite UV",
        description="Regenerate Smart UV Project even if the mesh already has a UV map",
        default=False,
    )
    bake_roughness: BoolProperty(
        name="Roughness",
        description="Bake Roughness map (Non-Color)",
        default=True,
    )
    bake_metallic: BoolProperty(
        name="Metallic",
        description="Bake Metallic map (Non-Color, auto-skipped if model has no metal)",
        default=True,
    )
    bake_ao: BoolProperty(
        name="AO",
        description="Bake Ambient Occlusion map and blend subtly with Base Color",
        default=False,
    )
    bake_emit: BoolProperty(
        name="Glow",
        description="Bake Emission map (auto-skipped if model has no glowing areas)",
        default=True,
    )
    bake_source: PointerProperty(
        name="Source",
        description="Optional override for the high-poly source mesh when baking",
        type=bpy.types.Object,
        poll=_poll_mesh_object,
    )
    export_dir: StringProperty(
        name="Export Dir",
        description="Optional folder to export baked PNG textures (leave empty to pack in .blend only)",
        subtype="DIR_PATH",
        default="",
    )


class RETOPOFORGE_OT_set_faces(Operator):
    bl_idname = "retopoforge.set_faces"
    bl_label = "Set Target Faces"

    faces: IntProperty(default=1500)

    def execute(self, context):
        context.scene.retopoforge.target_faces = self.faces
        return {"FINISHED"}


class RETOPOFORGE_OT_run_retopo(Operator):
    bl_idname = "retopoforge.run_retopo"
    bl_label = "Auto Retopo"
    bl_description = "Generate clean quad topology from the selected high-poly mesh"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        global _pending_job, _last_status, _last_source_name, _last_retopo_name

        if _pending_job is not None:
            self.report({"WARNING"}, "QuadriFlow is already running, please wait or Cancel.")
            return {"CANCELLED"}

        obj = context.active_object
        if obj is None or obj.type != "MESH":
            self.report({"ERROR"}, "Please select a Mesh object in the 3D Viewport first.")
            return {"CANCELLED"}

        settings = context.scene.retopoforge
        cfg = retopo_engine.RetopoConfig(
            target_faces=settings.target_faces,
            symmetry_x=settings.symmetry_x,
            keep_original=settings.keep_original,
            project_surface=True,
            preserve_sharp=settings.preserve_sharp,
            preserve_boundary=settings.preserve_boundary,
        )

        _last_source_name = obj.name
        try:
            status, res, job = retopo_engine.start_auto_retopo(context, obj, cfg)
        except Exception as exc:
            self.report({"ERROR"}, f"Auto Retopo failed: {exc}")
            return {"CANCELLED"}

        if status == "RUNNING_ASYNC" and job is not None:
            _pending_job = job
            _last_status = "Retopologizing..."
            if not bpy.app.timers.is_registered(_poll_quadriflow_timer):
                bpy.app.timers.register(_poll_quadriflow_timer, first_interval=0.15)
            _tag_view3d_redraw()
            return {"FINISHED"}

        if res is not None:
            _last_retopo_name = res.retopo_obj.name
            _last_status = f"{res.quads:,} quads | {res.tris} tris (-{res.reduction_pct:.1f}%)"
            self.report({"INFO"}, f"Done: {_last_status}")
        return {"FINISHED"}


class RETOPOFORGE_OT_cancel_retopo(Operator):
    bl_idname = "retopoforge.cancel_retopo"
    bl_label = "Cancel"
    bl_description = "Cancel waiting for the background QuadriFlow job"

    def execute(self, context):
        global _pending_job, _last_status
        if _pending_job is not None:
            retopo_obj = bpy.data.objects.get(_pending_job.retopo_obj_name)
            retopo_engine.clear_marker_attribute(retopo_obj)
            _pending_job = None
        if bpy.app.timers.is_registered(_poll_quadriflow_timer):
            bpy.app.timers.unregister(_poll_quadriflow_timer)
        _last_status = "Cancelled by user."
        _tag_view3d_redraw()
        return {"FINISHED"}


class RETOPOFORGE_OT_toggle_original(Operator):
    bl_idname = "retopoforge.toggle_original"
    bl_label = "Show/Hide Original"
    bl_description = "Toggle visibility of the original high-poly mesh for comparison"

    def execute(self, context):
        src, _retopo = _resolve_source_and_retopo(context)
        if src is None:
            self.report({"WARNING"}, "Original source mesh not found.")
            return {"CANCELLED"}
        src.hide_set(not src.hide_get())
        return {"FINISHED"}


class RETOPOFORGE_OT_bake_texture(Operator):
    bl_idname = "retopoforge.bake_texture"
    bl_label = "Bake Texture"
    bl_description = "Auto-UV (if missing) and bake PBR maps from source mesh onto retopo mesh"

    def execute(self, context):
        global _last_status
        if _pending_job is not None:
            self.report({"WARNING"}, "Wait for Auto Retopo to finish before baking.")
            return {"CANCELLED"}

        src, retopo = _resolve_source_and_retopo(context)
        if src is None or retopo is None or src == retopo:
            self.report(
                {"ERROR"},
                "Source mesh not found. Run Auto Retopo (with Keep Original), select both meshes, or pick Source.",
            )
            return {"CANCELLED"}

        settings = context.scene.retopoforge
        cfg = retopo_engine.BakeConfig(
            resolution=int(settings.bake_resolution),
            auto_uv=settings.bake_auto_uv,
            bake_color=True,
            bake_normal=True,
            bake_roughness=settings.bake_roughness,
            bake_metallic=settings.bake_metallic,
            bake_ao=settings.bake_ao,
            bake_emit=settings.bake_emit,
            export_dir=settings.export_dir.strip(),
        )

        try:
            res = retopo_engine.bake_textures_from_source(context, src, retopo, config=cfg)
            _last_status = res.summary()
            self.report({"INFO"}, _last_status)
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, f"Bake Texture failed: {exc}")
            return {"CANCELLED"}


class RETOPOFORGE_OT_toggle_wire(Operator):
    bl_idname = "retopoforge.toggle_wire"
    bl_label = "Wireframe"
    bl_description = "Toggle wireframe overlay on the active object"

    def execute(self, context):
        obj = context.active_object or bpy.data.objects.get(_last_retopo_name)
        if obj is None:
            return {"CANCELLED"}
        state = not obj.show_wire
        obj.show_wire = state
        obj.show_all_edges = state
        return {"FINISHED"}


class RETOPOFORGE_PT_main_panel(Panel):
    bl_label = "RetopoForge"
    bl_idname = "RETOPOFORGE_PT_main_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "RetopoForge"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.retopoforge
        active = context.active_object

        # Active mesh indicator + face reduction stats
        if active is not None and active.type == "MESH":
            cur_faces = len(active.data.polygons)
            layout.label(text=f"Mesh: {active.name} ({cur_faces:,} faces)", icon="MESH_DATA")
            src_faces = active.get(retopo_engine.SOURCE_FACES_PROP)
            if isinstance(src_faces, int) and src_faces > 0 and active.get(retopo_engine.SOURCE_PROP):
                pct = (1.0 - (cur_faces / float(src_faces))) * 100.0
                layout.label(text=f"{src_faces:,} → {cur_faces:,} ({-pct:+.1f}%)", icon="MOD_DECIM")
        else:
            layout.label(text="Select a Mesh to Retopo", icon="INFO")

        # 1. Auto Retopo Box
        box = layout.box()
        box.prop(settings, "target_faces")
        row = box.row(align=True)
        for label, count in (("500", 500), ("1.5K", 1500), ("3K", 3000), ("6K", 6000)):
            op = row.operator("retopoforge.set_faces", text=label)
            op.faces = count

        row_opt1 = box.row(align=True)
        row_opt1.prop(settings, "symmetry_x", toggle=True)
        row_opt1.prop(settings, "keep_original", toggle=True)

        row_opt2 = box.row(align=True)
        row_opt2.prop(settings, "preserve_sharp", toggle=True)
        row_opt2.prop(settings, "preserve_boundary", toggle=True)

        # Big 1-click button (+ Cancel when running)
        row_run = layout.row(align=True)
        row_run.scale_y = 1.5
        if _pending_job is not None:
            sub = row_run.row(align=True)
            sub.enabled = False
            sub.operator("retopoforge.run_retopo", text="Processing...", icon="TIME")
            row_run.operator("retopoforge.cancel_retopo", text="", icon="X")
        else:
            row_run.operator("retopoforge.run_retopo", text="Auto Retopo", icon="MOD_REMESH")

        # 2. PBR Bake Box
        bake_box = layout.box()
        row_res = bake_box.row(align=True)
        row_res.prop(settings, "bake_resolution", expand=True)

        row_maps = bake_box.row(align=True)
        row_maps.prop(settings, "bake_roughness", toggle=True)
        row_maps.prop(settings, "bake_metallic", toggle=True)
        row_maps.prop(settings, "bake_ao", toggle=True)
        row_maps.prop(settings, "bake_emit", toggle=True)

        bake_box.prop(settings, "bake_auto_uv")
        bake_box.prop(settings, "bake_source")
        bake_box.prop(settings, "export_dir")

        row_bake = bake_box.row(align=True)
        row_bake.scale_y = 1.25
        row_bake.operator("retopoforge.bake_texture", text="Bake Texture", icon="TEXTURE")

        # 3. Quick Compare Utilities
        row_util = layout.row(align=True)
        row_util.operator("retopoforge.toggle_original", text="Original", icon="HIDE_OFF")
        row_util.operator("retopoforge.toggle_wire", text="Wire", icon="SHADING_WIRE")

        if _last_status:
            layout.label(text=_last_status, icon="CHECKMARK")


_CLASSES = (
    RetopoForgeSettings,
    RETOPOFORGE_OT_set_faces,
    RETOPOFORGE_OT_run_retopo,
    RETOPOFORGE_OT_cancel_retopo,
    RETOPOFORGE_OT_bake_texture,
    RETOPOFORGE_OT_toggle_original,
    RETOPOFORGE_OT_toggle_wire,
    RETOPOFORGE_PT_main_panel,
)


def register() -> None:
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.retopoforge = PointerProperty(type=RetopoForgeSettings)
    if _on_load_pre not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_on_load_pre)


def unregister() -> None:
    _reset_runtime_state()
    if _on_load_pre in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load_pre)
    if hasattr(bpy.types.Scene, "retopoforge"):
        del bpy.types.Scene.retopoforge
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
