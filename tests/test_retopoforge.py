"""Automated headless smoke & regression tests for RetopoForge (Blender 5.0+).

Run with:
    /Applications/Blender.app/Contents/MacOS/Blender --background --python tests/test_retopoforge.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback

import bmesh
import bpy
import numpy as np
from mathutils import Vector

# Make repo root importable so `import addon` works as a package
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import addon
from addon import retopo_engine, ui_panel


def _reset_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _img_painted_mean_rgb(img_name: str) -> tuple[float, float, float]:
    """Mean RGB across non-empty (UV island) pixels."""
    img = bpy.data.images.get(img_name)
    assert img is not None, f"Image {img_name} not found"
    px = np.empty(len(img.pixels), dtype=np.float32)
    img.pixels.foreach_get(px)
    rgb = px.reshape(-1, 4)[:, :3]
    mask = rgb.max(axis=1) > 0.01
    assert mask.any(), f"Image {img_name} is completely black!"
    painted = rgb[mask]
    return float(painted[:, 0].mean()), float(painted[:, 1].mean()), float(painted[:, 2].mean())


def test_1_register_and_basic_retopo() -> None:
    _reset_scene()
    addon.register()
    assert ui_panel._on_load_pre in bpy.app.handlers.load_pre

    # Create high-poly Monkey with unapplied non-uniform scale & transform
    bpy.ops.mesh.primitive_monkey_add(location=(1.0, -2.0, 0.5), rotation=(0.3, 0.2, 0.1))
    src = bpy.context.active_object
    src.name = "HeroHead"
    src.scale = (2.0, 1.5, 0.8)
    mod = src.modifiers.new("Subsurf", "SUBSURF")
    mod.levels = 2
    mod.render_levels = 2
    bpy.ops.object.modifier_apply(modifier=mod.name)
    src_faces = len(src.data.polygons)
    assert src_faces > 5000, f"Expected high-poly monkey, got {src_faces}"

    settings = bpy.context.scene.retopoforge
    settings.target_faces = 400
    settings.keep_original = True
    settings.preserve_sharp = True
    settings.preserve_boundary = False

    ret = bpy.ops.retopoforge.run_retopo()
    assert "FINISHED" in ret, f"run_retopo returned {ret}"

    retopo = bpy.data.objects.get("HeroHead_Retopo")
    assert retopo is not None, "Retopo object not created"
    assert (retopo.scale - Vector((1.0, 1.0, 1.0))).length < 1e-4, f"Scale not applied: {retopo.scale}"
    assert len(retopo.data.polygons) > 100
    assert all(len(p.vertices) == 4 for p in retopo.data.polygons), "Expected 100% quads"
    assert retopo.get(retopo_engine.SOURCE_PROP) == "HeroHead"
    assert retopo.get(retopo_engine.SOURCE_FACES_PROP) == src_faces
    assert src.hide_get() is True

    # Simulate file reload losing module globals; persistent custom prop must still resolve source!
    ui_panel._reset_runtime_state()
    assert retopo_engine.get_source_object(retopo) == src
    bpy.context.view_layer.objects.active = retopo
    ret_toggle = bpy.ops.retopoforge.toggle_original()
    assert "FINISHED" in ret_toggle
    assert src.hide_get() is False
    print("[PASS] test_1_register_and_basic_retopo")


def test_2_non_manifold_fallback() -> None:
    _reset_scene()

    # Build a non-manifold mesh: cube with an internal shared-edge fin + loose vertex + duplicate vert
    mesh = bpy.data.meshes.new("BrokenMesh")
    obj = bpy.data.objects.new("BrokenObj", mesh)
    bpy.context.scene.collection.objects.link(obj)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1.0)
    bm.edges.ensure_lookup_table()
    # Add non-manifold internal triangle sharing an existing edge
    e0 = bm.edges[0]
    v_mid = bm.verts.new((0.0, 0.0, 0.0))
    bm.faces.new((e0.verts[0], e0.verts[1], v_mid))
    # Add loose vertex
    bm.verts.new((5.0, 5.0, 5.0))
    bm.to_mesh(mesh)
    bm.free()

    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    cfg = retopo_engine.RetopoConfig(target_faces=300, keep_original=True)
    status, res, job = retopo_engine.start_auto_retopo(bpy.context, obj, cfg)
    assert status == "FINISHED" and res is not None and job is None
    assert res.quads > 50 and res.ngons == 0
    print(f"[PASS] test_2_non_manifold_fallback ({res.quads} quads)")


def test_3_metallic_pbr_bake_and_state_restore() -> None:
    _reset_scene()

    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1.0, location=(0.0, 0.0, 1.0))
    src = bpy.context.active_object
    src.name = "GoldArmor"

    # Golden metallic material with roughness & emission
    mat = bpy.data.materials.new("GoldMat")
    nt = retopo_engine._ensure_material_nodes(mat)
    bsdf, out_node = retopo_engine._find_principled_and_output(nt)
    assert bsdf is not None and out_node is not None
    bsdf.inputs["Base Color"].default_value = (0.9, 0.7, 0.1, 1.0)
    bsdf.inputs["Metallic"].default_value = 1.0
    bsdf.inputs["Roughness"].default_value = 0.25
    bsdf.inputs["Emission Color"].default_value = (0.8, 0.1, 0.0, 1.0)
    bsdf.inputs["Emission Strength"].default_value = 1.0
    src.data.materials.append(mat)

    # Retopo
    cfg = retopo_engine.RetopoConfig(target_faces=250, keep_original=True)
    status, res, _ = retopo_engine.start_auto_retopo(bpy.context, src, cfg)
    assert status == "FINISHED" and res is not None
    retopo = res.retopo_obj

    # Move retopo aside, hide source in viewport & render, tweak bake settings
    moved_loc = Vector((5.0, 0.0, 1.0))
    retopo.location = moved_loc
    bpy.context.view_layer.update()
    saved_mat_before = retopo.matrix_world.copy()
    src.hide_viewport = True
    src.hide_render = True
    src.hide_set(True)

    scene = bpy.context.scene
    orig_engine = scene.render.engine
    scene.render.bake.margin = 16

    with tempfile.TemporaryDirectory() as tmpdir:
        bake_cfg = retopo_engine.BakeConfig(
            resolution=128,
            auto_uv=False,
            bake_color=True,
            bake_normal=True,
            bake_roughness=True,
            bake_metallic=True,
            bake_ao=True,
            bake_emit=True,
            samples=4,
            export_dir=tmpdir,
        )
        bake_res = retopo_engine.bake_textures_from_source(bpy.context, src, retopo, config=bake_cfg)

        # Verify all maps baked
        for expected in ("Color", "Normal", "Roughness", "Metallic", "AO", "Glow"):
            assert expected in bake_res.maps_baked, f"Missing {expected} in {bake_res.maps_baked}"

        # Critical check: Metallic Base Color must NOT be black!
        r, g, b = _img_painted_mean_rgb("GoldArmor_Retopo_Color")
        assert r > 0.8 and g > 0.6, f"Metallic Base Color baked too dark: {(r, g, b)}"

        # Critical check: Metallic map must be ~1.0 on UV islands!
        mr, mg, mb = _img_painted_mean_rgb("GoldArmor_Retopo_Metallic")
        assert mr > 0.95, f"Metallic map too low: {(mr, mg, mb)}"

        # Critical check: Roughness map must be ~0.25 on UV islands!
        rr, _, _ = _img_painted_mean_rgb("GoldArmor_Retopo_Roughness")
        assert 0.20 < rr < 0.30, f"Roughness map out of range: {rr}"

        # Check exported PNGs exist
        assert len(bake_res.exported_files) == 6
        for fpath in bake_res.exported_files:
            assert os.path.isfile(fpath) and os.path.getsize(fpath) > 0, f"Bad export file: {fpath}"

    # Verify source material was completely restored
    assert abs(bsdf.inputs["Metallic"].default_value - 1.0) < 1e-4
    assert len([n for n in nt.nodes if n.type == "EMISSION"]) == 0, "Temp emission node leaked!"
    assert out_node.inputs["Surface"].is_linked

    # Verify transform, visibility, and scene bake settings were restored
    assert (retopo.matrix_world.translation - saved_mat_before.translation).length < 1e-4
    assert src.hide_viewport is True
    assert src.hide_render is True
    assert src.hide_get() is True
    assert scene.render.engine == orig_engine
    assert scene.render.bake.margin == 16
    print(f"[PASS] test_3_metallic_pbr_bake_and_state_restore (Color R={r:.2f}, Metal={mr:.2f}, Rough={rr:.2f})")


def test_4_preserve_custom_uv_and_skip_empty_maps() -> None:
    _reset_scene()

    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=1.0)
    src = bpy.context.active_object
    src.name = "MatteBall"
    mat = bpy.data.materials.new("MatteMat")
    nt = retopo_engine._ensure_material_nodes(mat)
    bsdf, _ = retopo_engine._find_principled_and_output(nt)
    bsdf.inputs["Base Color"].default_value = (0.2, 0.6, 0.8, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = 0.7
    src.data.materials.append(mat)

    cfg = retopo_engine.RetopoConfig(target_faces=200, keep_original=True)
    _, res, _ = retopo_engine.start_auto_retopo(bpy.context, src, cfg)
    retopo = res.retopo_obj

    # Create a custom UV map confined to [0.0, 0.2]
    uv_layer = retopo.data.uv_layers.new(name="CustomUV")
    for loop_uv in uv_layer.data:
        loop_uv.uv = (0.1, 0.15)

    # Bake with auto_uv=False -> custom UV MUST be preserved, and empty Metallic/Glow skipped
    bake_cfg = retopo_engine.BakeConfig(
        resolution=64,
        auto_uv=False,
        bake_metallic=True,
        bake_emit=True,
        bake_roughness=True,
        samples=2,
    )
    bake_res = retopo_engine.bake_textures_from_source(bpy.context, src, retopo, config=bake_cfg)
    max_u = max(d.uv.x for d in retopo.data.uv_layers.active.data)
    assert max_u < 0.25, f"Custom UV was overwritten! max_u={max_u}"
    assert "Metallic" not in bake_res.maps_baked, "Non-metallic mesh should auto-skip Metallic map"
    assert "Glow" not in bake_res.maps_baked, "Non-emissive mesh should auto-skip Glow map"

    # Now bake with auto_uv=True -> Smart UV Project MUST regenerate UVs
    bake_cfg.auto_uv = True
    retopo_engine.bake_textures_from_source(bpy.context, src, retopo, config=bake_cfg)
    max_u_after = max(d.uv.x for d in retopo.data.uv_layers.active.data)
    assert max_u_after > 0.5, f"auto_uv=True did not regenerate UVs! max_u={max_u_after}"
    print("[PASS] test_4_preserve_custom_uv_and_skip_empty_maps")


def test_5_cancel_operator_and_unregister() -> None:
    _reset_scene()
    bpy.ops.mesh.primitive_cube_add()
    cube = bpy.context.active_object
    cube.data.attributes.new(retopo_engine.MARKER_ATTR, "INT", "POINT")

    ui_panel._pending_job = retopo_engine.PendingRetopoJob(
        retopo_obj_name=cube.name,
        source_obj_name=cube.name,
        config=retopo_engine.RetopoConfig(),
    )
    ret = bpy.ops.retopoforge.cancel_retopo()
    assert "FINISHED" in ret
    assert ui_panel._pending_job is None
    assert retopo_engine.MARKER_ATTR not in cube.data.attributes

    addon.unregister()
    assert ui_panel._on_load_pre not in bpy.app.handlers.load_pre
    assert not hasattr(bpy.types.Scene, "retopoforge")
    print("[PASS] test_5_cancel_operator_and_unregister")


def main() -> int:
    tests = [
        test_1_register_and_basic_retopo,
        test_2_non_manifold_fallback,
        test_3_metallic_pbr_bake_and_state_restore,
        test_4_preserve_custom_uv_and_skip_empty_maps,
        test_5_cancel_operator_and_unregister,
    ]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception:
            failed += 1
            print(f"[FAIL] {fn.__name__}")
            traceback.print_exc()
    print(f"\nSummary: {len(tests) - failed}/{len(tests)} tests passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
