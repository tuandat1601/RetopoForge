<div align="center">

# RetopoForge

**1-Click Auto-Retopology & PBR Texture Baking Extension for Blender 5.0+**

[![Blender](https://img.shields.io/badge/Blender-5.0%2B-E87D0D?logo=blender&logoColor=white)](https://www.blender.org/)
[![Python](https://img.shields.io/badge/Python-Blender%205.0%2B-3776AB?logo=python&logoColor=white)](#architecture)
[![Version](https://img.shields.io/badge/version-0.1.0-blue)](#roadmap)
[![License](https://img.shields.io/badge/license-MIT-green)](#license)

*Part of the **Forge Suite** for Blender 5.0+: [MeshForge](https://github.com/tuandat1601/MeshForge) → **RetopoForge** → [TexForge](https://github.com/tuandat1601/TexForge) → [AnimForge](https://github.com/tuandat1601/AnimForge).*

*English • [Tiếng Việt](README.vi.md)*

</div>

---

## Why RetopoForge?

Heavy sculpts and AI-generated 3D meshes (Tripo, Hunyuan3D, Meshy) often ship with 100k–500k messy triangles that deform poorly when rigged and hurt game performance.

**RetopoForge** turns high-poly meshes into clean, animation-ready quad assets in two clicks inside Blender 5.0+:
- **1-Click Auto Retopo**: Pick your mesh → choose `Target Faces` (`500`, `1.5K`, `3K`, `6K`, or custom) → click **Auto Retopo** to generate clean 100% quad topology (auto-handles non-manifold geometry & unapplied scale).
- **1-Click PBR Texture Bake**: Automatically unwraps UVs and bakes **Color + Normal + Emission (Glow)** at 2K from the original high-poly mesh onto the retopologized mesh — even if you moved the mesh aside to compare.
- **Instant Side-by-Side Inspection**: Toggle original mesh visibility and wireframe overlay directly from the N-Panel.

---

## Quick Start

### 1. Clone the repository
```bash
git clone https://github.com/tuandat1601/RetopoForge.git
cd RetopoForge
```

### 2. Link the Extension into Blender 5.0+
**macOS (Blender 5.1):**
```bash
mkdir -p "$HOME/Library/Application Support/Blender/5.1/extensions/user_default"
ln -s "$(pwd)/addon" \
      "$HOME/Library/Application Support/Blender/5.1/extensions/user_default/retopoforge"
```

**Linux (Blender 5.1):**
```bash
mkdir -p "$HOME/.config/blender/5.1/extensions/user_default"
ln -s "$(pwd)/addon" \
      "$HOME/.config/blender/5.1/extensions/user_default/retopoforge"
```

**Windows (PowerShell — Admin or Developer Mode):**
```powershell
New-Item -ItemType Directory -Force "$env:APPDATA\Blender Foundation\Blender\5.1\extensions\user_default"
New-Item -ItemType SymbolicLink -Path "$env:APPDATA\Blender Foundation\Blender\5.1\extensions\user_default\retopoforge" -Target "$PWD\addon"
```

### 3. Enable & Run in Blender
1. Open Blender → **Edit → Preferences → Add-ons** → enable **RetopoForge**.
2. Open the 3D Viewport sidebar (`N`) → **RetopoForge** tab.
3. Select your high-poly mesh → pick target face count → click **Auto Retopo** → click **Bake Texture**.

---

## Architecture

```text
RetopoForge/
├── addon/                        # Standalone Blender 5.0+ Extension
│   ├── blender_manifest.toml     # Extension manifest (v0.1.0)
│   ├── __init__.py               # Add-on entrypoint
│   ├── ui_panel.py               # N-Panel UI & Operators
│   └── retopo_engine.py          # Auto-retopo, UV unwrap & Cycles PBR bake engine
└── docs/
    └── RETOPO_AND_PBR_GUIDE.md   # Complete Retopo, Decimate, UV & PBR Shading handbook
```

---

## Documentation

- [docs/RETOPO_AND_PBR_GUIDE.md](docs/RETOPO_AND_PBR_GUIDE.md) — Practical handbook covering Retopo vs Decimate decision rules, triangle budgets, UV guidelines, and standard PBR node wiring (`Base Color`, `Normal`, `Roughness`, `Metallic`, `Emission`).

---

## Roadmap

- [x] **v0.1** — 1-click Auto Retopo (`QuadriFlow`/cleanup), automatic UV + 2K Color/Normal/Emission baking, original/wire comparison toggles.
- [ ] **v0.2** — Guide-curve edge flow hints for facial & joint loops, Roughness/AO map baking presets.

---

## License

Distributed under the **MIT License**. See [blender_manifest.toml](addon/blender_manifest.toml) for details.
