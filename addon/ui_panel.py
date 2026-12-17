"""Minimal, 1-Click N-Panel UI for RetopoForge."""

from __future__ import annotations

import time
from typing import Optional

import bpy
from bpy.props import BoolProperty, IntProperty, PointerProperty
from bpy.types import Operator, Panel, PropertyGroup

from . import retopo_engine


_pending_job: Optional[retopo_engine.PendingRetopoJob] = None
_last_status: str = ""
_last_source_name: str = ""
_last_retopo_name: str = ""


def _tag_view3d_redraw() -> None:
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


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
        _pending_job = None
        _last_status = "Timeout (huỷ)."
        _tag_view3d_redraw()
        return None

    if not retopo_engine.is_quadriflow_done(retopo_obj):
        return 0.15

    _pending_job = None
    try:
        res = retopo_engine.finalize_auto_retopo(bpy.context, job)
        _last_retopo_name = res.retopo_obj.name
        _last_status = f"{res.quads:,} quads | {res.tris} tris"
    except Exception as exc:
        _last_status = f"Lỗi: {exc}"
    finally:
        _tag_view3d_redraw()
    return None


class RetopoForgeSettings(PropertyGroup):
    target_faces: IntProperty(
        name="Target Faces",
        description="Số lượng mặt quad mục tiêu",
        default=1500,
        min=100,
        max=200000,
        soft_min=300,
        soft_max=20000,
    )
    symmetry_x: BoolProperty(
        name="Symmetry X",
        description="Bật nếu mesh đối xứng qua trục X",
        default=False,
    )
    keep_original: BoolProperty(
        name="Keep Original",
        description="Giữ lại bản sculpt gốc (ẩn đi sau khi retopo)",
        default=True,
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
    bl_description = "Chọn mesh rồi bấm để retopo thành quad sạch ngay lập tức"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        global _pending_job, _last_status, _last_source_name, _last_retopo_name

        if _pending_job is not None:
            self.report({"WARNING"}, "Đang chạy QuadriFlow, vui lòng đợi vài giây...")
            return {"CANCELLED"}

        obj = context.active_object
        if obj is None or obj.type != "MESH":
            self.report({"ERROR"}, "Hãy chọn một Mesh object trong 3D Viewport trước.")
            return {"CANCELLED"}

        settings = context.scene.retopoforge
        cfg = retopo_engine.RetopoConfig(
            target_faces=settings.target_faces,
            symmetry_x=settings.symmetry_x,
            keep_original=settings.keep_original,
            project_surface=True,
        )

        _last_source_name = obj.name
        try:
            status, res, job = retopo_engine.start_auto_retopo(context, obj, cfg)
        except Exception as exc:
            self.report({"ERROR"}, f"Auto Retopo lỗi: {exc}")
            return {"CANCELLED"}

        if status == "RUNNING_ASYNC" and job is not None:
            _pending_job = job
            _last_status = "Đang retopo..."
            if not bpy.app.timers.is_registered(_poll_quadriflow_timer):
                bpy.app.timers.register(_poll_quadriflow_timer, first_interval=0.15)
            _tag_view3d_redraw()
            return {"FINISHED"}

        if res is not None:
            _last_retopo_name = res.retopo_obj.name
            _last_status = f"{res.quads:,} quads | {res.tris} tris"
            self.report({"INFO"}, f"Xong: {_last_status}")
        return {"FINISHED"}


class RETOPOFORGE_OT_toggle_original(Operator):
    bl_idname = "retopoforge.toggle_original"
    bl_label = "Show/Hide Original"
    bl_description = "Ẩn hoặc hiện lại mesh gốc để so sánh"

    def execute(self, context):
        src = bpy.data.objects.get(_last_source_name)
        if src is None:
            self.report({"WARNING"}, "Chưa có mesh gốc.")
            return {"CANCELLED"}
        src.hide_set(not src.hide_get())
        return {"FINISHED"}


class RETOPOFORGE_OT_bake_texture(Operator):
    bl_idname = "retopoforge.bake_texture"
    bl_label = "Bake Texture"
    bl_description = "Tự tạo UV và bake lại Màu + Normal + Phát sáng từ mesh gốc sang mesh mới"

    def execute(self, context):
        global _last_status
        src = bpy.data.objects.get(_last_source_name)
        retopo = bpy.data.objects.get(_last_retopo_name) or context.active_object

        # Also support user manually selecting 2 meshes (retopo active, source selected)
        if src is None and retopo is not None and retopo.name.endswith("_Retopo"):
            guess_src = bpy.data.objects.get(retopo.name[:-7])
            if guess_src is not None:
                src = guess_src

        if src is None or retopo is None or src == retopo:
            self.report({"ERROR"}, "Hãy chạy Auto Retopo (bật Keep Original) trước khi Bake Texture.")
            return {"CANCELLED"}

        try:
            msg = retopo_engine.bake_textures_from_source(context, src, retopo, resolution=2048)
            _last_status = msg
            self.report({"INFO"}, msg)
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, f"Bake Texture lỗi: {exc}")
            return {"CANCELLED"}


class RETOPOFORGE_OT_toggle_wire(Operator):
    bl_idname = "retopoforge.toggle_wire"
    bl_label = "Wireframe"
    bl_description = "Bật/tắt lưới wireframe trên object đang chọn"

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

        # Active mesh indicator
        if active is not None and active.type == "MESH":
            layout.label(text=f"Mesh: {active.name} ({len(active.data.polygons):,} faces)", icon="MESH_DATA")
        else:
            layout.label(text="Chọn 1 Mesh để Retopo", icon="INFO")

        # Target Face Count + quick presets
        box = layout.box()
        box.prop(settings, "target_faces")
        row = box.row(align=True)
        for label, count in (("500", 500), ("1.5K", 1500), ("3K", 3000), ("6K", 6000)):
            op = row.operator("retopoforge.set_faces", text=label)
            op.faces = count

        row_opt = box.row(align=True)
        row_opt.prop(settings, "symmetry_x", toggle=True)
        row_opt.prop(settings, "keep_original", toggle=True)

        # Big 1-click button
        col = layout.column(align=True)
        col.scale_y = 1.6
        if _pending_job is not None:
            col.enabled = False
            col.operator("retopoforge.run_retopo", text="Đang xử lý...", icon="TIME")
        else:
            col.operator("retopoforge.run_retopo", text="Auto Retopo", icon="MOD_REMESH")

        # Simple compare & bake buttons
        row_bake = layout.row(align=True)
        row_bake.scale_y = 1.25
        row_bake.operator("retopoforge.bake_texture", text="Bake Texture", icon="TEXTURE")

        row_util = layout.row(align=True)
        row_util.operator("retopoforge.toggle_original", text="Gốc", icon="HIDE_OFF")
        row_util.operator("retopoforge.toggle_wire", text="Wire", icon="SHADING_WIRE")

        if _last_status:
            layout.label(text=f"Kết quả: {_last_status}", icon="CHECKMARK")


_CLASSES = (
    RetopoForgeSettings,
    RETOPOFORGE_OT_set_faces,
    RETOPOFORGE_OT_run_retopo,
    RETOPOFORGE_OT_bake_texture,
    RETOPOFORGE_OT_toggle_original,
    RETOPOFORGE_OT_toggle_wire,
    RETOPOFORGE_PT_main_panel,
)


def register() -> None:
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.retopoforge = PointerProperty(type=RetopoForgeSettings)


def unregister() -> None:
    global _pending_job
    _pending_job = None
    if bpy.app.timers.is_registered(_poll_quadriflow_timer):
        bpy.app.timers.unregister(_poll_quadriflow_timer)
    if hasattr(bpy.types.Scene, "retopoforge"):
        del bpy.types.Scene.retopoforge
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
