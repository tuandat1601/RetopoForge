# Sổ Tay Các Lỗi Thường Gặp & Cách Tránh (RetopoForge / Blender 5.0+)

Tài liệu ghi lại các bẫy kỹ thuật thực tế khi phát triển và sử dụng add-on Retopo & Bake PBR trên Blender 5.0+, kèm cách phòng tránh và cách đã fix trong RetopoForge.

---

## 1. Lỗi Bake PBR (Cycles)

### 1.1. Bake `DIFFUSE` (Color) bị **đen thui** trên vật liệu kim loại (`Metallic > 0`)
- **Nguyên nhân**: Trong Cycles Principled BSDF, thành phần Diffuse bị nhân với `(1 - Metallic)`. Khi `Metallic = 1.0`, pass `DIFFUSE` (kể cả khi chỉ bật `Color`) sẽ trả về màu đen `(0, 0, 0)`.
- **Cách fix đã áp dụng**: Dùng `_TemporarySourceMaterialOverride(source_obj, "ALBEDO")` tạm thời gỡ link và đặt `Metallic = 0.0` (và `Transmission Weight = 0.0`) trên vật liệu của `source_obj` khi bake `DIFFUSE`, rồi khôi phục nguyên trạng trong `__exit__`.

### 1.2. Cycles không có `bake(type='METALLIC')`
- **Nguyên nhân**: Blender Cycles chỉ có sẵn `DIFFUSE`, `ROUGHNESS`, `NORMAL`, `AO`, `EMIT`... chứ không có bake type riêng cho `Metallic`.
- **Cách fix đã áp dụng**: Dùng `_TemporarySourceMaterialOverride(source_obj, "METALLIC")` tạm nối socket `Metallic` (hoặc giá trị scalar) vào 1 node `ShaderNodeEmission` (Strength = 1.0) → `Material Output`, rồi bake bằng `type='EMIT'` vào ảnh `Non-Color`, sau đó xoá node tạm và nối lại `Surface` gốc trong `__exit__`.

### 1.3. Ghi đè mất UV thủ công của người dùng
- **Nguyên nhân**: Chạy `bpy.ops.uv.smart_project()` vô điều kiện trước khi bake sẽ xoá toàn bộ UV mà artist đã cắt seam thủ công.
- **Cách fix đã áp dụng**: Mặc định `Overwrite UV = False` — chỉ chạy Smart UV Project khi mesh **chưa có** UV layer nào; chỉ ghi đè khi người dùng chủ động bật `Overwrite UV`.

### 1.4. Bake ra ảnh đen hoặc lỗi do Object / Collection bị ẩn
- **Nguyên nhân**: Chỉ bật `hide_set(False)` và `hide_viewport = False` là chưa đủ — Cycles còn kiểm tra `hide_render` của object và trạng thái `exclude` / `hide_viewport` / `hide_render` của Collection & LayerCollection chứa nó.
- **Cách fix đã áp dụng**: Lưu toàn bộ trạng thái ẩn của cả `source_obj`, `retopo_obj`, `users_collection`, `layer_collection` và toàn bộ `scene.render.bake.*`, bật tạm khi bake, và khôi phục đầy đủ trong khối `finally`.

### 1.5. Đọc `obj.matrix_world` bị cũ sau khi đổi `obj.location`
- **Nguyên nhân**: Trong Blender Python API, thay đổi `obj.location` / `rotation_euler` / `scale` **không** tự cập nhật `obj.matrix_world` ngay lập tức cho đến khi gọi `context.view_layer.update()`.
- **Cách fix đã áp dụng**: Luôn gọi `context.view_layer.update()` trước khi lưu `saved_retopo_mat` và ngay sau khi khôi phục transform.

---

## 2. Lỗi QuadriFlow & Xử lý Mesh

### 2.1. QuadriFlow chạy ngầm trong GUI nhưng chạy đồng bộ ở Headless
- **Nguyên nhân**: Trong GUI, `bpy.ops.object.quadriflow_remesh("EXEC_DEFAULT", ...)` trả về `{'FINISHED'}` ngay lập tức trong khi vẫn đang chạy ở luồng `WM_jobs` nền. Nếu xử lý tiếp ngay lập tức sẽ thao tác lên mesh cũ!
- **Cách fix đã áp dụng**: Gắn attribute tạm `rf_qf_marker` trước khi chạy; dùng `bpy.app.timers` poll đến khi QuadriFlow ghi đè mesh (làm mất `rf_qf_marker`).
- **Lưu ý phòng tránh treo nút**: Luôn có nút **Cancel** (`retopoforge.cancel_retopo`) và `load_pre` handler (`_on_load_pre`) để tránh khoá nút 120 giây nếu QuadriFlow lỗi ngầm hoặc user mở file `.blend` khác giữa chừng.

### 2.2. Chiếu bề mặt (`BVHTree.find_nearest`) hút đỉnh sang mặt sau ở vùng mỏng
- **Nguyên nhân**: Với tai, ngón tay, vạt áo mỏng, `bvh.find_nearest(v.co)` không giới hạn khoảng cách và hướng pháp tuyến có thể kéo đỉnh xuyên sang mặt đối diện.
- **Cách fix đã áp dụng**: Giới hạn bán kính tìm kiếm theo kích thước mesh (`max_dist = max(diag * 0.05, 0.01)`) và bỏ qua điểm trúng có pháp tuyến ngược chiều (`v.normal.dot(hit_norm) < -0.25`).

### 2.3. `remove_doubles` với khoảng cách hardcode làm bẹp model nhỏ
- **Nguyên nhân**: Hardcode `dist=1e-5` có thể gộp mất chi tiết của model kích thước nhỏ (nhẫn, phụ kiện 1cm).
- **Cách fix đã áp dụng**: Tính `eps` tỷ lệ theo đường chéo bounding box (`min(max(diag * 1e-6, 1e-6), 1e-4)`).

---

## 3. Lỗi Quản lý State & Tương thích Blender 5.0+

### 3.1. Lưu tên object trong biến global cấp module
- **Nguyên nhân**: Khi lưu `.blend` rồi mở lại, đổi scene, hoặc retopo nhiều mesh, biến global `_last_source_name` sẽ mất hoặc trỏ sai object.
- **Cách fix đã áp dụng**: Lưu trực tiếp `retopo_obj["rf_source_name"]` và `retopo_obj["rf_source_faces"]` lên object kết quả + cho phép chọn tay `Source` trên UI Panel.

### 3.2. `mat.use_nodes = True` deprecated trên Blender 5.0+
- **Cách tránh**: Kiểm tra `if mat.node_tree is None: mat.use_nodes = True` thay vì gán thẳng `mat.use_nodes = True`.

### 3.3. BMesh `IndexError: outdated internal index table`
- **Nguyên nhân**: Truy cập `bm.verts[i]`, `bm.edges[i]`, `bm.faces[i]` sau khi tạo/xoá phần tử trong `bmesh` mà chưa gọi `ensure_lookup_table()`.
- **Cách tránh**: Luôn gọi `bm.edges.ensure_lookup_table()` (hoặc duyệt trực tiếp `for e in bm.edges:`) trước khi truy cập theo chỉ số.

### 3.4. `blender_manifest.toml` lỗi validation ở `tagline`
- **Nguyên nhân**: Blender 5.0+ Extension validator giới hạn chặt `tagline` tối đa **64 ký tự** và **không được kết thúc bằng dấu câu/ký tự đặc biệt** (như `+`, `.`, `!`).
- **Cách tránh**: Luôn chạy `Blender --command extension validate addon` trước khi release.

---

## 4. Cách chạy bộ Test tự động trước mỗi lần sửa code

```bash
/Applications/Blender.app/Contents/MacOS/Blender \
  --background --factory-startup --python-exit-code 1 \
  --python tests/test_retopoforge.py
```

Bộ test kiểm tra tự động:
1. Đăng ký/huỷ đăng ký add-on, `load_pre` handler, Retopo với unapplied scale, 100% quad, và persistent custom property.
2. Fallback tự làm sạch + Voxel Remesh trên mesh non-manifold.
3. Bake đủ 6 map PBR (`Color`, `Normal`, `Roughness`, `Metallic`, `AO`, `Glow`) trên vật liệu **Metallic = 1.0**, export PNG, và kiểm tra khôi phục 100% transform/visibility/bake settings/source material.
4. Giữ nguyên UV thủ công khi `Overwrite UV = False` và tự bỏ qua map `Metallic`/`Glow` trống.
5. Nút `Cancel` khi đang chờ async job.
