"""Minimal, rock-solid 1-Click Auto-Retopology Engine for Blender 5.0+."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional, Tuple

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


OUTPUT_COLLECTION_NAME = "RetopoForge_Output"
MARKER_ATTR = "rf_qf_marker"


@dataclass
class RetopoConfig:
    target_faces: int = 2000
    symmetry_x: bool = False
    keep_original: bool = True
    project_surface: bool = True


@dataclass
class PendingRetopoJob:
    retopo_obj_name: str
    source_obj_name: str
    config: RetopoConfig
    started_time: float = 0.0


@dataclass
class RetopoResult:
    retopo_obj: bpy.types.Object
    source_obj: bpy.types.Object
    quads: int
    tris: int
    ngons: int


def _ensure_collection(name: str, scene: bpy.types.Scene) -> bpy.types.Collection:
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        scene.collection.children.link(col)
    return col


def _ensure_object_mode(context: bpy.types.Context) -> None:
    if context.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass


def _select_only(context: bpy.types.Context, obj: bpy.types.Object) -> None:
    for o in list(context.selected_objects):
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def is_quadriflow_done(retopo_obj: bpy.types.Object) -> bool:
    """True once QuadriFlow has replaced the mesh (wiping our temporary marker attribute)."""
    if retopo_obj is None or retopo_obj.data is None:
        return True
    return MARKER_ATTR not in retopo_obj.data.attributes


def _create_working_copy(
    context: bpy.types.Context,
    source_obj: bpy.types.Object,
) -> bpy.types.Object:
    """Duplicate evaluated `source_obj` with applied scale into RetopoForge_Output."""
    depsgraph = context.evaluated_depsgraph_get()
    eval_obj = source_obj.evaluated_get(depsgraph)
    temp_mesh = bpy.data.meshes.new_from_object(eval_obj)

    out_name = f"{source_obj.name}_Retopo"
    temp_mesh.name = f"{out_name}_Mesh"

    col = _ensure_collection(OUTPUT_COLLECTION_NAME, context.scene)
    old_obj = bpy.data.objects.get(out_name)
    if old_obj is not None:
        old_data = old_obj.data
        bpy.data.objects.remove(old_obj, do_unlink=True)
        if old_data is not None and old_data.users == 0:
            bpy.data.meshes.remove(old_data)

    new_obj = bpy.data.objects.new(out_name, temp_mesh)
    new_obj.matrix_world = source_obj.matrix_world.copy()
    col.objects.link(new_obj)

    _select_only(context, new_obj)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return new_obj


def _clean_and_check_manifold(mesh_obj: bpy.types.Object) -> bool:
    """Clean loose/degenerate geometry & recalc normals. Returns True if manifold."""
    bm = bmesh.new()
    bm.from_mesh(mesh_obj.data)

    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")

    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
    bmesh.ops.dissolve_degenerate(bm, dist=1e-5, edges=bm.edges[:])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])

    is_ok = (
        all((e.is_manifold and e.is_contiguous) or e.is_boundary for e in bm.edges)
        and all(v.is_manifold or v.is_boundary for v in bm.verts)
    )

    bm.to_mesh(mesh_obj.data)
    bm.free()
    mesh_obj.data.update()
    return is_ok


def _voxel_make_manifold(
    context: bpy.types.Context,
    mesh_obj: bpy.types.Object,
    resolution: float = 128.0,
) -> None:
    """Run a clean Voxel Remesh so non-manifold sculpts become watertight for QuadriFlow."""
    bbox = [Vector(c) for c in mesh_obj.bound_box]
    min_co = Vector((min(p.x for p in bbox), min(p.y for p in bbox), min(p.z for p in bbox)))
    max_co = Vector((max(p.x for p in bbox), max(p.y for p in bbox), max(p.z for p in bbox)))
    diag = (max_co - min_co).length
    mesh_obj.data.remesh_voxel_size = max(diag / float(resolution), 1e-4)
    mesh_obj.data.remesh_voxel_adaptivity = 0.0
    mesh_obj.data.use_remesh_preserve_volume = True

    _select_only(context, mesh_obj)
    bpy.ops.object.voxel_remesh()


def _project_to_source(
    context: bpy.types.Context,
    retopo_obj: bpy.types.Object,
    source_obj: bpy.types.Object,
) -> None:
    """Snap retopologized vertices tightly onto the original sculpt surface."""
    depsgraph = context.evaluated_depsgraph_get()
    eval_src = source_obj.evaluated_get(depsgraph)
    src_mesh = bpy.data.meshes.new_from_object(eval_src)

    bm_src = bmesh.new()
    bm_src.from_mesh(src_mesh)
    xform = retopo_obj.matrix_world.inverted() @ source_obj.matrix_world
    bmesh.ops.transform(bm_src, matrix=xform, verts=bm_src.verts[:])
    bvh = BVHTree.FromBMesh(bm_src)
    bm_src.free()
    bpy.data.meshes.remove(src_mesh)

    bm = bmesh.new()
    bm.from_mesh(retopo_obj.data)
    for v in bm.verts:
        loc, _norm, _idx, _dist = bvh.find_nearest(v.co)
        if loc is not None:
            v.co = loc
    bm.normal_update()
    bm.to_mesh(retopo_obj.data)
    bm.free()
    retopo_obj.data.update()


def start_auto_retopo(
    context: bpy.types.Context,
    source_obj: bpy.types.Object,
    config: RetopoConfig,
) -> Tuple[str, Optional[RetopoResult], Optional[PendingRetopoJob]]:
    """Start 1-Click Auto-Retopo. Handles both GUI async WM_jobs and headless sync modes."""
    if source_obj is None or source_obj.type != "MESH":
        raise ValueError("Hãy chọn một Mesh object trước.")

    _ensure_object_mode(context)

    if config.keep_original:
        retopo_obj = _create_working_copy(context, source_obj)
    else:
        retopo_obj = source_obj
        _select_only(context, retopo_obj)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    def _invoke_qf() -> set:
        if MARKER_ATTR not in retopo_obj.data.attributes:
            retopo_obj.data.attributes.new(MARKER_ATTR, "INT", "POINT")
        _select_only(context, retopo_obj)
        context.view_layer.update()
        return bpy.ops.object.quadriflow_remesh(
            "EXEC_DEFAULT",
            use_mesh_symmetry=bool(config.symmetry_x),
            use_preserve_sharp=False,
            use_preserve_boundary=False,
            preserve_attributes=False,
            smooth_normals=False,
            mode="FACES",
            target_faces=target_faces,
            seed=0,
        )

    target_faces = max(64, int(config.target_faces))

    # Ensure manifold input with consistent normals before first try
    used_voxel = False
    if not _clean_and_check_manifold(retopo_obj):
        _voxel_make_manifold(context, retopo_obj, resolution=128.0)
        _clean_and_check_manifold(retopo_obj)
        used_voxel = True

    ret = _invoke_qf()

    # Automatic fallback ladder if QuadriFlow still cancels (e.g. thin/self-intersecting sculpt)
    if "CANCELLED" in ret and not used_voxel:
        _voxel_make_manifold(context, retopo_obj, resolution=128.0)
        _clean_and_check_manifold(retopo_obj)
        ret = _invoke_qf()

    if "CANCELLED" in ret:
        _voxel_make_manifold(context, retopo_obj, resolution=72.0)
        _clean_and_check_manifold(retopo_obj)
        ret = _invoke_qf()

    if "CANCELLED" in ret:
        raise RuntimeError("QuadriFlow vẫn bị huỷ trên mesh này (hình quá mỏng hoặc rỗng).")

    job = PendingRetopoJob(
        retopo_obj_name=retopo_obj.name,
        source_obj_name=source_obj.name,
        config=config,
        started_time=time.monotonic(),
    )

    # In Blender GUI mode, quadriflow_remesh returns {'FINISHED'} immediately while its
    # background WM_jobs thread is still running (marker attribute is still present!).
    if not is_quadriflow_done(retopo_obj):
        return "RUNNING_ASYNC", None, job

    # In headless/background mode, QuadriFlow already finished synchronously.
    res = finalize_auto_retopo(context, job)
    return "FINISHED", res, None


def finalize_auto_retopo(
    context: bpy.types.Context,
    job: PendingRetopoJob,
) -> RetopoResult:
    """Finish up once QuadriFlow has written the new quad mesh."""
    retopo_obj = bpy.data.objects.get(job.retopo_obj_name)
    source_obj = bpy.data.objects.get(job.source_obj_name)
    if retopo_obj is None:
        raise RuntimeError("Retopo object không còn tồn tại.")

    if job.config.project_surface and source_obj is not None and source_obj != retopo_obj:
        _project_to_source(context, retopo_obj, source_obj)

    # Smooth shading & wireframe overlay so user immediately sees clean quads
    for p in retopo_obj.data.polygons:
        p.use_smooth = True
    retopo_obj.show_wire = True
    retopo_obj.show_all_edges = True

    if job.config.keep_original and source_obj is not None and source_obj != retopo_obj:
        source_obj.hide_set(True)

    _select_only(context, retopo_obj)

    quads = sum(1 for p in retopo_obj.data.polygons if len(p.vertices) == 4)
    tris = sum(1 for p in retopo_obj.data.polygons if len(p.vertices) == 3)
    ngons = sum(1 for p in retopo_obj.data.polygons if len(p.vertices) > 4)

    return RetopoResult(
        retopo_obj=retopo_obj,
        source_obj=source_obj if source_obj is not None else retopo_obj,
        quads=quads,
        tris=tris,
        ngons=ngons,
    )


def _bake_single_map(
    context: bpy.types.Context,
    source_obj: bpy.types.Object,
    retopo_obj: bpy.types.Object,
    nodes: bpy.types.Nodes,
    img_name: str,
    bake_type: str,
    resolution: int,
    colorspace: str,
    cage_extrusion: float,
) -> bpy.types.Image:
    """Bake one texture pass from `source_obj` to `retopo_obj`."""
    old_img = bpy.data.images.get(img_name)
    if old_img is not None:
        bpy.data.images.remove(old_img)

    img = bpy.data.images.new(name=img_name, width=resolution, height=resolution, alpha=False)
    img.colorspace_settings.name = colorspace

    tex = nodes.new("ShaderNodeTexImage")
    tex.image = img
    for n in nodes:
        n.select = False
    tex.select = True
    nodes.active = tex

    scene = context.scene
    scene.render.bake.use_selected_to_active = True
    scene.render.bake.cage_extrusion = cage_extrusion
    scene.render.bake.margin = 8

    if bake_type == "DIFFUSE":
        scene.render.bake.use_pass_direct = False
        scene.render.bake.use_pass_indirect = False
        scene.render.bake.use_pass_color = True
    elif bake_type == "NORMAL":
        scene.render.bake.normal_space = "TANGENT"

    for o in list(context.selected_objects):
        o.select_set(False)
    source_obj.select_set(True)
    retopo_obj.select_set(True)
    context.view_layer.objects.active = retopo_obj

    bpy.ops.object.bake(type=bake_type)
    return img


def bake_textures_from_source(
    context: bpy.types.Context,
    source_obj: bpy.types.Object,
    retopo_obj: bpy.types.Object,
    resolution: int = 2048,
) -> str:
    """Auto-UV `retopo_obj` and bake Color + Normal + Emission from `source_obj`."""
    import math
    import numpy as np

    if source_obj is None or retopo_obj is None:
        raise ValueError("Cần cả mesh gốc và mesh sau retopo.")

    _ensure_object_mode(context)

    # 1. Auto-UV if missing
    if not retopo_obj.data.uv_layers:
        retopo_obj.data.uv_layers.new(name="UVMap")
    _select_only(context, retopo_obj)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.01)
    bpy.ops.object.mode_set(mode="OBJECT")

    # 2. Compute adaptive cage extrusion from object size
    bbox = [Vector(c) for c in retopo_obj.bound_box]
    min_co = Vector((min(p.x for p in bbox), min(p.y for p in bbox), min(p.z for p in bbox)))
    max_co = Vector((max(p.x for p in bbox), max(p.y for p in bbox), max(p.z for p in bbox)))
    diag = (max_co - min_co).length
    cage = max(diag * 0.02, 0.01)

    # 3. Create fresh Principled BSDF material on retopo_obj
    mat_name = f"{retopo_obj.name}_BakedMat"
    mat = bpy.data.materials.get(mat_name)
    if mat is None:
        mat = bpy.data.materials.new(name=mat_name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    nodes.clear()

    out_node = nodes.new("ShaderNodeOutputMaterial")
    out_node.location = (400, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (100, 0)
    links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])

    retopo_obj.data.materials.clear()
    retopo_obj.data.materials.append(mat)

    # 4. Temporarily align retopo_obj onto source_obj & make both visible for baking
    saved_retopo_mat = retopo_obj.matrix_world.copy()
    src_was_hidden = source_obj.hide_get()
    src_vp_hidden = source_obj.hide_viewport
    retopo_was_hidden = retopo_obj.hide_get()

    retopo_obj.matrix_world = source_obj.matrix_world.copy()
    # Keep scale (1,1,1) since retopo_obj already had scale applied
    loc, rot, _scale = source_obj.matrix_world.decompose()
    from mathutils import Matrix

    retopo_obj.matrix_world = Matrix.Translation(loc) @ rot.to_matrix().to_4x4()

    source_obj.hide_viewport = False
    source_obj.hide_set(False)
    retopo_obj.hide_viewport = False
    retopo_obj.hide_set(False)

    scene = context.scene
    prev_engine = scene.render.engine
    prev_samples = scene.cycles.samples if hasattr(scene, "cycles") else 16
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 8

    try:
        # Bake Color (Diffuse)
        color_img = _bake_single_map(
            context, source_obj, retopo_obj, nodes,
            f"{retopo_obj.name}_Color", "DIFFUSE", resolution, "sRGB", cage,
        )
        color_node = nodes.active
        color_node.location = (-350, 260)

        # Bake Normal
        norm_img = _bake_single_map(
            context, source_obj, retopo_obj, nodes,
            f"{retopo_obj.name}_Normal", "NORMAL", resolution, "Non-Color", cage,
        )
        norm_tex = nodes.active
        norm_tex.location = (-550, -40)

        # Bake Emission (for glowing eyes/lava/runes)
        emit_img = _bake_single_map(
            context, source_obj, retopo_obj, nodes,
            f"{retopo_obj.name}_Emit", "EMIT", resolution, "sRGB", cage,
        )
        emit_node = nodes.active
        emit_node.location = (-350, -340)
    finally:
        scene.render.engine = prev_engine
        if hasattr(scene, "cycles"):
            scene.cycles.samples = prev_samples
        retopo_obj.matrix_world = saved_retopo_mat
        source_obj.hide_viewport = src_vp_hidden
        source_obj.hide_set(src_was_hidden)
        retopo_obj.hide_set(retopo_was_hidden)

    # 5. Wire Color + Normal + Emission (only if emission actually has glow)
    links.new(color_node.outputs["Color"], bsdf.inputs["Base Color"])

    norm_map = nodes.new("ShaderNodeNormalMap")
    norm_map.location = (-220, -40)
    links.new(norm_tex.outputs["Color"], norm_map.inputs["Color"])
    links.new(norm_map.outputs["Normal"], bsdf.inputs["Normal"])

    # Check if emission has non-zero pixels
    px = np.empty(len(emit_img.pixels), dtype=np.float32)
    emit_img.pixels.foreach_get(px)
    has_emit = float(px.reshape(-1, 4)[:, :3].max()) > 0.02
    if has_emit and "Emission Color" in bsdf.inputs:
        links.new(emit_node.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 2.0
    else:
        nodes.remove(emit_node)
        bpy.data.images.remove(emit_img)

    # Pack images into .blend so textures are never lost on save
    color_img.pack()
    norm_img.pack()
    if has_emit:
        emit_img.pack()

    _select_only(context, retopo_obj)
    maps_label = "Color + Normal + Glow" if has_emit else "Color + Normal"
    return f"Đã bake {maps_label} ({resolution}px)"
