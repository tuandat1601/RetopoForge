# Sổ Tay Retopo, UV & Làm Bộ Ảnh PBR Shading (Blender 5.0+)

Tài liệu tóm gọn quy trình làm model game từ Sculpt / Model tải về → Retopo → UV → **Tạo & nối bộ ảnh PBR Shading**.

---

## 1. Quy trình chuẩn (Chọn đúng nhánh cho đỡ mất công)

```mermaid
flowchart LR
    A["Tự Sculpt từ đầu"] --> B["Auto Retopo (Quad sạch)"]
    B --> C["UV Unwrap"]
    C --> D["Bake Normal / AO (High → Low)"]
    D --> E["Vẽ Texture PBR"]
    E --> F["Rig & Animation"]

    G["Tải Model / AI 3D (chưa có Anim)"] --> H["Auto Retopo (RetopoForge)"]
    H --> I["Bake Texture (Color + Normal + Glow)"]
    I --> J["Rig & Animation"]

    K["Tải Model ĐÃ CÓ Animation"] --> L["Decimate (Collapse)"]
    L --> M["Apply / Export (Giữ nguyên UV + Rig + Anim)"]
```

---

## 2. Khi nào dùng RetopoForge vs Decimate?

| Tình huống | Công cụ nên dùng | Lý do |
| :--- | :--- | :--- |
| **Nhân vật chính / thú / boss cần tự Rig & Animation** | **RetopoForge (Auto Retopo)** | Lưới 100% Quad sạch, gập khớp (tay, chân, miệng) không bị nhăn rách bóng. |
| **Tải model / AI 3D quá nặng (chưa có Animation)** | **RetopoForge → Bake Texture** | Giảm mặt mạnh mà vẫn giữ màu, mắt, sẹo, dung nham phát sáng. |
| **Model tải về ĐÃ CÓ sẵn Rig & Animation** | **Modifier `Decimate` (`Collapse`)** | Gộp đỉnh tại chỗ, tự nội suy UV & Weight Paint → **không hỏng Animation**. |
| **Đồ tĩnh (đá, tường, tượng, vũ khí) / quái phụ** | **Decimate** hoặc **RetopoForge** | Không uốn khớp nên dùng Decimate cực nhanh. |

### Mức số mặt tham khảo (Nhớ: `1 Quad = 2 Triangles`)
- **Low-poly / Mobile / Quái đông**: `500 – 3,000` Quads (`1K – 6K` Tris)
- **Game PC / Nhân vật & thú chính**: `5,000 – 15,000` Quads (`10K – 30K` Tris)
- **Quái cận cảnh game kinh dị**: `10,000 – 30,000` Quads (`20K – 60K` Tris)
- **Lưu ý**: Không đặt `Target Faces` lớn hơn `Triangles gốc / 2` (sẽ bị chia nặng hơn bản gốc mà không thêm chi tiết).

---

## 3. TRỌNG TÂM: Bộ ảnh PBR Shading & Cách tạo từng ảnh

Hầu hết game engine (Unity, Unreal, Godot, glTF 2.0) đều dùng chung **5 loại ảnh PBR** sau:

| Loại ảnh | Màu ảnh | Color Space (Blender) | Tác dụng | Lấy / Tạo từ đâu? |
| :--- | :--- | :--- | :--- | :--- |
| **Base Color (Albedo)** | Ảnh màu | **`sRGB`** | Màu gốc bề mặt (không bóng đổ) | Tự vẽ (Blender Texture Paint / Photoshop / Substance) hoặc tải ảnh vật liệu. |
| **Normal Map** | Tím xanh | **`Non-Color`** | Giả lập chi tiết lồi lõm (sẹo, nếp da, vết nứt) | **Cách 1 (chuẩn)**: Bake từ Sculpt High-Poly.<br>**Cách 2 (nhanh từ 2D)**: Chuyển từ Base Color bằng **Materialize** / **NormalMap-Online**. |
| **Roughness Map** | Đen – Trắng | **`Non-Color`** | **Đen = bóng loáng** (mắt, sắt, nước)<br>**Trắng = lì/nhám** (da khô, đá, vải) | Chuyển Base Color sang đen trắng + chỉnh `ColorRamp`, hoặc vẽ trực tiếp / xuất từ Substance Painter. |
| **Metallic Map** | Đen – Trắng | **`Non-Color`** | **Trắng = kim loại** (sắt, vàng, giáp)<br>**Đen = phi kim** (da, gỗ, vải, đá) | Tô 2 màu trắng/đen. **Nếu model không có kim loại → bỏ qua ảnh này, để `Metallic = 0`**. |
| **Emission (Glow)** | Nền đen + vùng sáng | **`sRGB`** | Vùng tự phát sáng (mắt đỏ, dung nham, rune) | Nền tô đen tuyệt đối, chỉ tô màu ở chỗ cần phát sáng. |

> [!IMPORTANT]
> **Quy tắc bắt buộc khi nối Node trong Blender:**
> - **Base Color** & **Emission** → `Color Space = sRGB`
> - **Normal**, **Roughness**, **Metallic** (hoặc ảnh gộp `MetallicRoughness`) → **`Color Space = Non-Color`** (nếu để nhầm `sRGB` thì bóng và độ nổi sẽ bị sai hoàn toàn!).

---

### 3.1. Cách nối Shader Node chuẩn trong Blender

#### Cách A — Ảnh tách rời (dễ làm nhất khi tự vẽ)
```
[Image: Base Color (sRGB)]       ──► Base Color
[Image: Metallic (Non-Color)]    ──► Metallic        (không có thì để 0)
[Image: Roughness (Non-Color)]   ──► Roughness       (không có thì để 0.5–0.8)
[Image: Normal (Non-Color)]      ──► [Normal Map] ──► Normal
[Image: Emission (sRGB)]         ──► Emission Color  (chỉnh Emission Strength = 1–3)
```

#### Cách B — Ảnh gộp kênh chuẩn glTF 2.0 (hay gặp khi tải model / AI 3D)
Nhiều file `.glb`/`.gltf` gộp Roughness & Metallic vào chung 1 ảnh `MetallicRoughness`:
```
[Image: MetallicRoughness (Non-Color)] ──► [Separate Color]
                                              ├── Green ──► Roughness
                                              └── Blue  ──► Metallic
                                              (Red đôi khi là Ambient Occlusion)
```

---

### 3.2. Mẹo tự chế nhanh Roughness & Normal chỉ từ 1 ảnh Base Color (trong Blender)

Khi bạn chỉ mới vẽ được ảnh **Base Color** mà chưa có Substance Painter:

1. **Tạo Roughness giả lập ngay trong Shader Editor**:
   - Nối `Base Color` → **`ColorRamp`** → `Roughness`.
   - Kéo 2 nút đen/trắng trên `ColorRamp` (hoặc bấm `Flip Color Ramp`) để vùng nào muốn bóng cho tối (gần đen `0.1–0.3`), vùng nhám cho sáng (`0.6–0.9`).
2. **Tạo Bump/Normal nổi khối nhanh**:
   - Nối `Base Color` → **`Bump`** (cắm vào chân `Height`, chỉnh `Strength ~ 0.1–0.3`) → cắm `Normal` của Bump vào `Normal` của Principled BSDF.
3. **Muốn xuất ra file ảnh để đưa vào Game Engine (Unity/Unreal)**:
   - Dùng Bake trong Blender (Cycles): Bake `DIFFUSE` (chỉ tick `Color`), Bake `ROUGHNESS`, Bake `NORMAL`, Bake `EMIT` — hoặc dùng nút **`Bake Texture`** của RetopoForge.

### 3.3. Nguồn tài nguyên & Tool làm PBR nhanh
- **Tải đủ bộ 4 ảnh PBR miễn phí** (đá, gỗ, da, kim loại, vải): [Poly Haven](https://polyhaven.com/textures), [ambientCG](https://ambientcg.com/).
- **Chuyển 1 ảnh 2D → đủ bộ Normal / Roughness / AO miễn phí**: **Materialize** (app Windows/Mac) hoặc **NormalMap-Online** (web).
- **Vẽ 1 nét ra đủ 4 ảnh PBR cùng lúc**: **Substance 3D Painter** (chuẩn ngành), **ArmorPaint**, **Quixel Mixer**.

---

## 4. 4 Quy tắc UV nhanh cho nhân vật

1. **Cắt Seam ở chỗ khuất** (`Ctrl + E` → `Mark Seam`): quanh cổ, nách, cổ tay, cổ chân, dọc mặt trong tay/chân, dọc sống lưng.
2. **Ưu tiên mặt to hơn**: Scale mảnh UV khuôn mặt to hơn thân một chút để mắt/miệng sắc nét.
3. **Ô caro vuông đều**: Hạn chế kéo méo UV.
4. **Pack gọn + chừa Margin (`0.01`)**: Đạt ~75–85% diện tích ô UV để không lãng phí độ phân giải và tránh lem viền.

*(Với model tải về/quái phụ: dùng `Smart UV Project` + nút `Bake Texture` của RetopoForge là đủ đẹp.)*
