"""Rock-solid 1-Click Auto-Retopology & PBR Bake Engine for Blender 5.0+."""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree


OUTPUT_COLLECTION_NAME = "RetopoForge_Output"
MARKER_ATTR = "rf_qf_marker"
SOURCE_PROP = "rf_source_name"
SOURCE_FACES_PROP = "rf_source_faces"


@dataclass
class RetopoConfig:
    target_faces: int = 1500
    symmetry_x: bool = False
    keep_original: bool = True
    project_surface: bool = True
    preserve_sharp: bool = False
    preserve_boundary: bool = False


@dataclass
class BakeConfig:
    resolution: int = 2048
    auto_uv: bool = False  # If False, only unwrap when UV map is missing
    bake_color: bool = True
    bake_normal: bool = True
    bake_roughness: bool = True
    bake_metallic: bool = True
    bake_ao: bool = False
    bake_emit: bool = True
    samples: int = 8
    margin: int = 8
    pack_images: bool = True
    export_dir: str = ""


@dataclass
class PendingRetopoJob:
    retopo_obj_name: str
    source_obj_name: str
    config: RetopoConfig
    source_faces: int = 0
    started_time: float = 0.0


@dataclass
class RetopoResult:
    retopo_obj: bpy.types.Object
    source_obj: bpy.types.Object
    source_faces: int
    quads: int
    tris: int
    ngons: int

    @property
    def total_faces(self) -> int:
        return self.quads + self.tris + self.ngons

    @property
    def reduction_pct(self) -> float:
        if self.source_faces <= 0:
            return 0.0
        return (1.0 - (self.total_faces / float(self.source_faces))) * 100.0


@dataclass
class BakeResult:
    maps_baked: List[str]
    exported_files: List[str]
    resolution: int

    def summary(self) -> str:
        maps_label = " + ".join(self.maps_baked) if self.maps_baked else "None"
        extra = f", exported {len(self.exported_files)} PNGs" if self.exported_files else ""
        return f"Baked {maps_label} ({self.resolution}px{extra})"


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


def _world_bbox_diag(obj: bpy.types.Object) -> float:
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    if not corners:
        return 1.0
    min_co = Vector((min(p.x for p in corners), min(p.y for p in corners), min(p.z for p in corners)))
    max_co = Vector((max(p.x for p in corners), max(p.y for p in corners), max(p.z for p in corners)))
    return max((max_co - min_co).length, 1e-4)


def _local_bbox_diag(obj: bpy.types.Object) -> float:
    corners = [Vector(c) for c in obj.bound_box]
    if not corners:
        return 1.0
    min_co = Vector((min(p.x for p in corners), min(p.y for p in corners), min(p.z for p in corners)))
    max_co = Vector((max(p.x for p in corners), max(p.y for p in corners), max(p.z for p in corners)))
    return max((max_co - min_co).length, 1e-4)


def get_source_object(obj: Optional[bpy.types.Object]) -> Optional[bpy.types.Object]:
    """Resolve the original high-poly source object linked to a retopologized mesh."""
    if obj is None:
        return None
    src_name = obj.get(SOURCE_PROP)
    if isinstance(src_name, str) and src_name:
        src = bpy.data.objects.get(src_name)
        if src is not None and src != obj and src.type == "MESH":
            return src
    if obj.name.endswith("_Retopo"):
        guess = bpy.data.objects.get(obj.name[:-7])
        if guess is not None and guess != obj and guess.type == "MESH":
            return guess
    return None


def is_quadriflow_done(retopo_obj: Optional[bpy.types.Object]) -> bool:
    """True once QuadriFlow has replaced the mesh (wiping our temporary marker attribute)."""
    if retopo_obj is None or retopo_obj.data is None:
        return True
    return MARKER_ATTR not in retopo_obj.data.attributes


def clear_marker_attribute(retopo_obj: Optional[bpy.types.Object]) -> None:
    """Remove temporary QuadriFlow marker attribute if still present (e.g. on cancel)."""
    if retopo_obj is None or retopo_obj.data is None:
        return
    attr = retopo_obj.data.attributes.get(MARKER_ATTR)
    if attr is not None:
        retopo_obj.data.attributes.remove(attr)


def _create_working_copy(
    context: bpy.types.Context,
    source_obj: bpy.types.Object,
) -> Tuple[bpy.types.Object, int]:
    """Duplicate evaluated `source_obj` with applied scale into RetopoForge_Output."""
    depsgraph = context.evaluated_depsgraph_get()
    eval_obj = source_obj.evaluated_get(depsgraph)
    temp_mesh = bpy.data.meshes.new_from_object(eval_obj)
    source_faces = len(temp_mesh.polygons)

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
    return new_obj, source_faces


def _clean_and_check_manifold(mesh_obj: bpy.types.Object) -> bool:
    """Clean loose/degenerate geometry & recalc normals. Returns True if manifold."""
    diag = _local_bbox_diag(mesh_obj)
    eps = min(max(diag * 1e-6, 1e-6), 1e-4)

    bm = bmesh.new()
    bm.from_mesh(mesh_obj.data)

    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")

    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=eps)
    bmesh.ops.dissolve_degenerate(bm, dist=eps, edges=bm.edges[:])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])

    is_ok = (
        len(bm.faces) > 0
        and all((e.is_manifold and e.is_contiguous) or e.is_boundary for e in bm.edges)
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
    diag = _local_bbox_diag(mesh_obj)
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
    """Snap retopologized vertices onto the original sculpt surface safely.

    Limits search radius and rejects opposite-facing hits to avoid snapping
    across thin walls (ears, fingers, cloth).
    """
    depsgraph = context.evaluated_depsgraph_get()
    eval_src = source_obj.evaluated_get(depsgraph)
    src_mesh = bpy.data.meshes.new_from_object(eval_src)

    bm_src = bmesh.new()
    bm_src.from_mesh(src_mesh)
    xform = retopo_obj.matrix_world.inverted() @ source_obj.matrix_world
    bmesh.ops.transform(bm_src, matrix=xform, verts=bm_src.verts[:])
    bm_src.normal_update()
    bvh = BVHTree.FromBMesh(bm_src)
    bm_src.free()
    bpy.data.meshes.remove(src_mesh)

    diag = _local_bbox_diag(retopo_obj)
    max_dist = max(diag * 0.05, 0.01)

    bm = bmesh.new()
    bm.from_mesh(retopo_obj.data)
    bm.normal_update()
    for v in bm.verts:
        loc, hit_norm, _idx, _dist = bvh.find_nearest(v.co, max_dist)
        if loc is None:
            continue
        if hit_norm is not None and v.normal.length > 1e-6 and hit_norm.length > 1e-6:
            if v.normal.dot(hit_norm) < -0.25:
                continue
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
        raise ValueError("Please select a Mesh object first.")
    if len(source_obj.data.polygons) == 0:
        raise ValueError("Selected mesh has no polygons.")

    _ensure_object_mode(context)

    if config.keep_original:
        retopo_obj, source_faces = _create_working_copy(context, source_obj)
    else:
        retopo_obj = source_obj
        source_faces = len(source_obj.data.polygons)
        _select_only(context, retopo_obj)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    target_faces = max(64, int(config.target_faces))

    def _invoke_qf() -> set:
        if MARKER_ATTR not in retopo_obj.data.attributes:
            retopo_obj.data.attributes.new(MARKER_ATTR, "INT", "POINT")
        _select_only(context, retopo_obj)
        context.view_layer.update()
        return bpy.ops.object.quadriflow_remesh(
            "EXEC_DEFAULT",
            use_mesh_symmetry=bool(config.symmetry_x),
            use_preserve_sharp=bool(config.preserve_sharp),
            use_preserve_boundary=bool(config.preserve_boundary),
            preserve_attributes=False,
            smooth_normals=False,
            mode="FACES",
            target_faces=target_faces,
            seed=0,
        )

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
        clear_marker_attribute(retopo_obj)
        raise RuntimeError("QuadriFlow cancelled on this mesh (geometry may be too thin or empty).")

    job = PendingRetopoJob(
        retopo_obj_name=retopo_obj.name,
        source_obj_name=source_obj.name,
        config=config,
        source_faces=source_faces,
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
        raise RuntimeError("Retopo object no longer exists.")

    if job.config.project_surface and source_obj is not None and source_obj != retopo_obj:
        _project_to_source(context, retopo_obj, source_obj)

    # Smooth shading & wireframe overlay so user immediately sees clean quads
    for p in retopo_obj.data.polygons:
        p.use_smooth = True
    retopo_obj.show_wire = True
    retopo_obj.show_all_edges = True

    # Persist source link & stats directly on the object so state survives save/reload
    if source_obj is not None and source_obj != retopo_obj:
        retopo_obj[SOURCE_PROP] = source_obj.name
    retopo_obj[SOURCE_FACES_PROP] = int(job.source_faces)

    if job.config.keep_original and source_obj is not None and source_obj != retopo_obj:
        source_obj.hide_set(True)

    _select_only(context, retopo_obj)

    quads = sum(1 for p in retopo_obj.data.polygons if len(p.vertices) == 4)
    tris = sum(1 for p in retopo_obj.data.polygons if len(p.vertices) == 3)
    ngons = sum(1 for p in retopo_obj.data.polygons if len(p.vertices) > 4)

    return RetopoResult(
        retopo_obj=retopo_obj,
        source_obj=source_obj if source_obj is not None else retopo_obj,
        source_faces=job.source_faces,
        quads=quads,
        tris=tris,
        ngons=ngons,
    )


# ---------------------------------------------------------------------------
# PBR Texture Baking Helpers
# ---------------------------------------------------------------------------


def _ensure_material_nodes(mat: bpy.types.Material) -> bpy.types.NodeTree:
    """Ensure material has a valid node tree without deprecated warnings on Blender 5.0+."""
    if mat.node_tree is None:
        mat.use_nodes = True
    return mat.node_tree


def _find_principled_and_output(
    nt: bpy.types.NodeTree,
) -> Tuple[Optional[bpy.types.Node], Optional[bpy.types.Node]]:
    bsdf = None
    out_node = None
    for n in nt.nodes:
        if n.type == "OUTPUT_MATERIAL" and (out_node is None or getattr(n, "is_active_output", False)):
            out_node = n
        elif n.type == "BSDF_PRINCIPLED" and bsdf is None:
            bsdf = n
    return bsdf, out_node


class _TemporarySourceMaterialOverride:
    """Context manager to temporarily adjust source_obj materials for accurate Cycles baking.

    Modes:
    - "ALBEDO": Temporarily zeroes Metallic (and Transmission Weight) on Principled BSDF
      nodes so Cycles DIFFUSE color bake does NOT turn metallic surfaces black.
    - "METALLIC": Temporarily routes Principled BSDF Metallic input into an Emission shader
      so Cycles EMIT bake outputs the exact Metallic map.
    """

    def __init__(self, source_obj: bpy.types.Object, mode: str) -> None:
        self.source_obj = source_obj
        self.mode = mode
        self._saved_inputs: List[Tuple[bpy.types.NodeTree, bpy.types.NodeSocket, float, List[bpy.types.NodeSocket]]] = []
        self._temp_nodes: List[Tuple[bpy.types.NodeTree, bpy.types.Node]] = []
        self._saved_outputs: List[Tuple[bpy.types.NodeTree, bpy.types.NodeSocket, List[bpy.types.NodeSocket]]] = []

    def __enter__(self) -> "_TemporarySourceMaterialOverride":
        seen_mats = set()
        for slot in self.source_obj.material_slots:
            mat = slot.material
            if mat is None or mat in seen_mats or mat.node_tree is None:
                continue
            seen_mats.add(mat)
            nt = mat.node_tree
            bsdf, out_node = _find_principled_and_output(nt)

            if self.mode == "ALBEDO" and bsdf is not None:
                for sock_name in ("Metallic", "Transmission Weight"):
                    sock = bsdf.inputs.get(sock_name)
                    if sock is None:
                        continue
                    from_socks = [lk.from_socket for lk in list(sock.links)]
                    self._saved_inputs.append((nt, sock, float(sock.default_value), from_socks))
                    for lk in list(sock.links):
                        nt.links.remove(lk)
                    sock.default_value = 0.0

            elif self.mode == "METALLIC" and out_node is not None:
                surf_in = out_node.inputs.get("Surface")
                if surf_in is None:
                    continue
                from_socks = [lk.from_socket for lk in list(surf_in.links)]
                self._saved_outputs.append((nt, surf_in, from_socks))
                for lk in list(surf_in.links):
                    nt.links.remove(lk)

                emit = nt.nodes.new("ShaderNodeEmission")
                emit.inputs["Strength"].default_value = 1.0
                self._temp_nodes.append((nt, emit))

                if bsdf is not None and "Metallic" in bsdf.inputs:
                    m_sock = bsdf.inputs["Metallic"]
                    if m_sock.is_linked:
                        nt.links.new(m_sock.links[0].from_socket, emit.inputs["Color"])
                    else:
                        val = float(m_sock.default_value)
                        emit.inputs["Color"].default_value = (val, val, val, 1.0)
                else:
                    emit.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)

                nt.links.new(emit.outputs["Emission"], surf_in)

        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        # Remove temporary emission nodes first
        for nt, node in self._temp_nodes:
            try:
                nt.nodes.remove(node)
            except Exception:
                pass

        # Restore output surface links
        for nt, surf_in, from_socks in self._saved_outputs:
            for lk in list(surf_in.links):
                nt.links.remove(lk)
            for fs in from_socks:
                nt.links.new(fs, surf_in)

        # Restore Principled inputs
        for nt, sock, default_val, from_socks in self._saved_inputs:
            sock.default_value = default_val
            for fs in from_socks:
                nt.links.new(fs, sock)


def _image_channel_stats(img: bpy.types.Image) -> Tuple[float, float, float]:
    """Return (min, max, mean) across RGB channels of an image."""
    px = np.empty(len(img.pixels), dtype=np.float32)
    img.pixels.foreach_get(px)
    rgb = px.reshape(-1, 4)[:, :3]
    return float(rgb.min()), float(rgb.max()), float(rgb.mean())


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
    margin: int,
) -> Tuple[bpy.types.Image, bpy.types.Node]:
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
    scene.render.bake.margin = margin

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
    return img, tex


def _find_layer_collections(
    layer_col: bpy.types.LayerCollection,
    target_cols: set,
    out: List[bpy.types.LayerCollection],
) -> None:
    if layer_col.collection in target_cols:
        out.append(layer_col)
    for child in layer_col.children:
        _find_layer_collections(child, target_cols, out)


def bake_textures_from_source(
    context: bpy.types.Context,
    source_obj: bpy.types.Object,
    retopo_obj: bpy.types.Object,
    config: Optional[BakeConfig] = None,
    resolution: Optional[int] = None,
) -> BakeResult:
    """Auto-UV (if missing or requested) and bake PBR maps from `source_obj` to `retopo_obj`."""
    if source_obj is None or retopo_obj is None:
        raise ValueError("Both source and retopo meshes are required.")
    if source_obj == retopo_obj:
        raise ValueError("Source and retopo meshes must be different objects.")

    if config is None:
        config = BakeConfig(resolution=resolution or 2048)
    elif resolution is not None:
        config.resolution = resolution

    _ensure_object_mode(context)

    # 1. Preserve existing UV unless missing or auto_uv explicitly requested
    has_uv = len(retopo_obj.data.uv_layers) > 0
    if not has_uv or config.auto_uv:
        if not has_uv:
            retopo_obj.data.uv_layers.new(name="UVMap")
        _select_only(context, retopo_obj)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.01)
        bpy.ops.object.mode_set(mode="OBJECT")

    # 2. Compute adaptive cage extrusion from world-space object size
    diag = _world_bbox_diag(source_obj)
    cage = max(diag * 0.02, 0.01)

    # 3. Create fresh Principled BSDF material on retopo_obj
    mat_name = f"{retopo_obj.name}_BakedMat"
    mat = bpy.data.materials.get(mat_name)
    if mat is None:
        mat = bpy.data.materials.new(name=mat_name)
    nt = _ensure_material_nodes(mat)
    nodes = nt.nodes
    links = nt.links
    nodes.clear()

    out_node = nodes.new("ShaderNodeOutputMaterial")
    out_node.location = (450, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (120, 0)
    links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])

    retopo_obj.data.materials.clear()
    retopo_obj.data.materials.append(mat)

    # 4. Save all scene, object, and collection states before baking
    context.view_layer.update()
    saved_retopo_mat = retopo_obj.matrix_world.copy()
    saved_obj_vis: Dict[bpy.types.Object, Tuple[bool, bool, bool]] = {}
    for obj in (source_obj, retopo_obj):
        saved_obj_vis[obj] = (obj.hide_get(), obj.hide_viewport, obj.hide_render)

    involved_cols = set(source_obj.users_collection) | set(retopo_obj.users_collection)
    saved_col_vis = [(c, c.hide_viewport, c.hide_render) for c in involved_cols]
    layer_cols: List[bpy.types.LayerCollection] = []
    _find_layer_collections(context.view_layer.layer_collection, involved_cols, layer_cols)
    saved_lc_vis = [(lc, lc.exclude, lc.hide_viewport) for lc in layer_cols]

    scene = context.scene
    bake_settings = scene.render.bake
    prev_engine = scene.render.engine
    prev_samples = scene.cycles.samples if hasattr(scene, "cycles") else 16
    prev_bake_state = (
        bake_settings.use_selected_to_active,
        bake_settings.cage_extrusion,
        bake_settings.margin,
        bake_settings.use_pass_direct,
        bake_settings.use_pass_indirect,
        bake_settings.use_pass_color,
        bake_settings.normal_space,
    )

    # Align retopo_obj onto source_obj (keep retopo's scale, match source's loc & rot)
    loc, rot, _src_scale = source_obj.matrix_world.decompose()
    _, _, retopo_scale = saved_retopo_mat.decompose()
    retopo_obj.matrix_world = (
        Matrix.Translation(loc)
        @ rot.to_matrix().to_4x4()
        @ Matrix.Diagonal((retopo_scale.x, retopo_scale.y, retopo_scale.z, 1.0))
    )

    for c in involved_cols:
        c.hide_viewport = False
        c.hide_render = False
    for lc in layer_cols:
        lc.exclude = False
        lc.hide_viewport = False
    for obj in (source_obj, retopo_obj):
        obj.hide_viewport = False
        obj.hide_render = False
        obj.hide_set(False)

    scene.render.engine = "CYCLES"
    scene.cycles.samples = max(1, int(config.samples))

    res = int(config.resolution)
    margin = int(config.margin)

    color_img = color_node = None
    norm_img = norm_tex = None
    rough_img = rough_node = None
    metal_img = metal_node = None
    ao_img = ao_node = None
    emit_img = emit_node = None

    try:
        if config.bake_color:
            with _TemporarySourceMaterialOverride(source_obj, "ALBEDO"):
                color_img, color_node = _bake_single_map(
                    context, source_obj, retopo_obj, nodes,
                    f"{retopo_obj.name}_Color", "DIFFUSE", res, "sRGB", cage, margin,
                )
            color_node.location = (-500, 360)

        if config.bake_normal:
            norm_img, norm_tex = _bake_single_map(
                context, source_obj, retopo_obj, nodes,
                f"{retopo_obj.name}_Normal", "NORMAL", res, "Non-Color", cage, margin,
            )
            norm_tex.location = (-550, -280)

        if config.bake_roughness:
            rough_img, rough_node = _bake_single_map(
                context, source_obj, retopo_obj, nodes,
                f"{retopo_obj.name}_Roughness", "ROUGHNESS", res, "Non-Color", cage, margin,
            )
            rough_node.location = (-500, 80)

        if config.bake_metallic:
            with _TemporarySourceMaterialOverride(source_obj, "METALLIC"):
                metal_img, metal_node = _bake_single_map(
                    context, source_obj, retopo_obj, nodes,
                    f"{retopo_obj.name}_Metallic", "EMIT", res, "Non-Color", cage, margin,
                )
            metal_node.location = (-500, -100)

        if config.bake_ao:
            ao_img, ao_node = _bake_single_map(
                context, source_obj, retopo_obj, nodes,
                f"{retopo_obj.name}_AO", "AO", res, "Non-Color", cage, margin,
            )
            ao_node.location = (-500, 560)

        if config.bake_emit:
            emit_img, emit_node = _bake_single_map(
                context, source_obj, retopo_obj, nodes,
                f"{retopo_obj.name}_Emit", "EMIT", res, "sRGB", cage, margin,
            )
            emit_node.location = (-500, -480)
    finally:
        scene.render.engine = prev_engine
        if hasattr(scene, "cycles"):
            scene.cycles.samples = prev_samples
        (
            bake_settings.use_selected_to_active,
            bake_settings.cage_extrusion,
            bake_settings.margin,
            bake_settings.use_pass_direct,
            bake_settings.use_pass_indirect,
            bake_settings.use_pass_color,
            bake_settings.normal_space,
        ) = prev_bake_state
        retopo_obj.matrix_world = saved_retopo_mat
        context.view_layer.update()
        for obj, (h_get, h_vp, h_ren) in saved_obj_vis.items():
            obj.hide_viewport = h_vp
            obj.hide_render = h_ren
            obj.hide_set(h_get)
        for c, h_vp, h_ren in saved_col_vis:
            c.hide_viewport = h_vp
            c.hide_render = h_ren
        for lc, excl, h_vp in saved_lc_vis:
            lc.exclude = excl
            lc.hide_viewport = h_vp

    # 5. Wire PBR maps cleanly & discard empty optional maps
    kept_images: List[bpy.types.Image] = []
    maps_baked: List[str] = []

    if color_img is not None and color_node is not None:
        kept_images.append(color_img)
        maps_baked.append("Color")
        if ao_img is not None and ao_node is not None:
            kept_images.append(ao_img)
            maps_baked.append("AO")
            mix_ao = nodes.new("ShaderNodeMix")
            mix_ao.data_type = "RGBA"
            mix_ao.blend_type = "MULTIPLY"
            mix_ao.inputs["Factor"].default_value = 0.35
            mix_ao.location = (-180, 360)
            links.new(color_node.outputs["Color"], mix_ao.inputs["A"])
            links.new(ao_node.outputs["Color"], mix_ao.inputs["B"])
            links.new(mix_ao.outputs["Result"], bsdf.inputs["Base Color"])
        else:
            links.new(color_node.outputs["Color"], bsdf.inputs["Base Color"])
    elif ao_img is not None and ao_node is not None:
        kept_images.append(ao_img)
        maps_baked.append("AO")

    if rough_img is not None and rough_node is not None:
        kept_images.append(rough_img)
        maps_baked.append("Roughness")
        links.new(rough_node.outputs["Color"], bsdf.inputs["Roughness"])

    if metal_img is not None and metal_node is not None:
        _mn, mx, _mean = _image_channel_stats(metal_img)
        if mx > 0.02 or config.export_dir:
            kept_images.append(metal_img)
            maps_baked.append("Metallic")
            links.new(metal_node.outputs["Color"], bsdf.inputs["Metallic"])
        else:
            nodes.remove(metal_node)
            bpy.data.images.remove(metal_img)

    if norm_img is not None and norm_tex is not None:
        kept_images.append(norm_img)
        maps_baked.append("Normal")
        norm_map = nodes.new("ShaderNodeNormalMap")
        norm_map.location = (-200, -280)
        links.new(norm_tex.outputs["Color"], norm_map.inputs["Color"])
        links.new(norm_map.outputs["Normal"], bsdf.inputs["Normal"])

    if emit_img is not None and emit_node is not None:
        _mn, mx, _mean = _image_channel_stats(emit_img)
        if mx > 0.02 and "Emission Color" in bsdf.inputs:
            kept_images.append(emit_img)
            maps_baked.append("Glow")
            links.new(emit_node.outputs["Color"], bsdf.inputs["Emission Color"])
            bsdf.inputs["Emission Strength"].default_value = 1.0
        else:
            nodes.remove(emit_node)
            bpy.data.images.remove(emit_img)

    # 6. Export PNGs if requested, and pack images into .blend
    exported_files: List[str] = []
    if config.export_dir:
        out_dir = bpy.path.abspath(config.export_dir)
        os.makedirs(out_dir, exist_ok=True)
        for img in kept_images:
            fpath = os.path.join(out_dir, f"{img.name}.png")
            img.filepath_raw = fpath
            img.file_format = "PNG"
            img.save()
            exported_files.append(fpath)

    if config.pack_images:
        for img in kept_images:
            try:
                img.pack()
            except Exception:
                pass

    _select_only(context, retopo_obj)
    return BakeResult(
        maps_baked=maps_baked,
        exported_files=exported_files,
        resolution=res,
    )
