<div align="center">

# RetopoForge

**Extension Auto-Retopology & Bake Texture PBR 1-Click cho Blender 5.0+**

[![Blender](https://img.shields.io/badge/Blender-5.0%2B-E87D0D?logo=blender&logoColor=white)](https://www.blender.org/)
[![Python](https://img.shields.io/badge/Python-Blender%205.0%2B-3776AB?logo=python&logoColor=white)](#kiến-trúc)
[![Version](https://img.shields.io/badge/version-0.1.0-blue)](#lộ-trình)
[![License](https://img.shields.io/badge/license-MIT-green)](#giấy-phép)

*Thuộc bộ công cụ **Forge Suite** cho Blender 5.0+: [MeshForge](https://github.com/tuandat1601/MeshForge) → **RetopoForge** → [TexForge](https://github.com/tuandat1601/TexForge) → [AnimForge](https://github.com/tuandat1601/AnimForge).*

*[English](README.md) • Tiếng Việt*

</div>

---

## Tại sao dùng RetopoForge?

Các model sculpt hoặc model sinh từ AI 3D (Tripo, Hunyuan3D, Meshy) thường có hàng trăm nghìn tam giác lộn xộn — nặng game và gãy bóng khi gập khớp.

**RetopoForge** rút gọn quy trình đưa model nặng thành lưới game chuẩn Quad chỉ trong 2 nút bấm ngay trong Blender 5.0+:
- **Auto Retopo 1-Click**: Chọn mesh → chọn số mặt `Target Faces` (`500`, `1.5K`, `3K`, `6K` hoặc nhập tùy ý) → bấm **Auto Retopo** để tạo lưới 100% Quad sạch (tự xử lý non-manifold & unapplied scale).
- **Bake Texture PBR 1-Click**: Tự tạo UV và bake **Color + Normal + Glow (Emission)** ở độ phân giải 2K từ bản gốc sang bản retopo — tự dóng lại vị trí kể cả khi bạn đã kéo mesh sang bên để so sánh.
- **So sánh nhanh**: Nút ẩn/hiện bản gốc (**Gốc**) và bật/tắt lưới (**Wire**) ngay trên N-Panel.

---

## Cài đặt & Sử dụng nhanh

### 1. Clone repo
```bash
git clone https://github.com/tuandat1601/RetopoForge.git
cd RetopoForge
```

### 2. Liên kết Extension vào Blender 5.0+
**macOS (Blender 5.1):**
```bash
mkdir -p "$HOME/Library/Application Support/Blender/5.1/extensions/user_default"
ln -s "$(pwd)/addon" \
      "$HOME/Library/Application Support/Blender/5.1/extensions/user_default/retopoforge"
```

### 3. Bật & chạy trong Blender
1. Mở Blender → **Edit → Preferences → Add-ons** → bật **RetopoForge**.
2. Mở Sidebar (`N`) → tab **RetopoForge**.
3. Chọn mesh high-poly → chọn số mặt mong muốn → bấm **Auto Retopo** → bấm **Bake Texture**.

---

## Kiến trúc

```text
RetopoForge/
├── addon/                        # Extension độc lập cho Blender 5.0+
│   ├── blender_manifest.toml     # Manifest extension (v0.1.0)
│   ├── __init__.py               # Điểm khởi chạy add-on
│   ├── ui_panel.py               # Giao diện N-Panel & Operators
│   └── retopo_engine.py          # Engine Auto-Retopo, UV & Bake PBR
└── docs/
    └── RETOPO_AND_PBR_GUIDE.md   # Sổ tay đầy đủ về Retopo, Decimate, UV & PBR Shading
```

---

## Tài liệu hướng dẫn

- [docs/RETOPO_AND_PBR_GUIDE.md](docs/RETOPO_AND_PBR_GUIDE.md) — Sổ tay đầy đủ về quy trình chọn Retopo vs Decimate, định mức số mặt, quy tắc UV và **cách nối bộ ảnh PBR Shading chuẩn** (`Base Color`, `Normal`, `Roughness`, `Metallic`, `Emission`).

---

## Lộ trình

- [x] **v0.1** — Auto Retopo 1-click, tự unwrap UV + bake 2K Color/Normal/Emission, nút so sánh Gốc/Wire.
- [ ] **v0.2** — Hỗ trợ Guide Curves định hướng vòng lưới cho mặt/khớp, preset bake Roughness & AO.

---

## Giấy phép

Phân phối theo giấy phép **MIT License**. Xem chi tiết tại [blender_manifest.toml](addon/blender_manifest.toml).
