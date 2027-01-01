# Rule-Based Style-o-Rama (QGIS Plugin)

A standalone dockable QGIS panel for **bulk visibility management** and **batch rule editing** on:
- **Vector Tile Symbology** (`QgsVectorTileBasicRenderer`)
- **Vector Tile Labeling** (`QgsVectorTileBasicLabeling`)
- **Rule-Based Vector Symbology** (`QgsRuleBasedRenderer`)
- **Rule-Based Vector Labeling** (`QgsRuleBasedLabeling`)

Compatible with both **QGIS 3.28+ (PyQt5)** and **QGIS 4.x (PyQt6)**.

## Features

- **Layers-Panel-Style Visibility & Layer States**:
  - Multi-select (`Shift` / `Ctrl` / `Cmd`) and click a checkbox to toggle **all selected rules** together.
  - **Visibility** dropdown with **Show Selected**, **Hide Selected**, **Toggle Selected**, **Show Only Selected (Isolate)**, **Show All (Filtered)**, **Hide All (Filtered)**, **Invert Visibility (Filtered)**, and **Layer States** (save, apply, overwrite, rename, delete — persisted in `.qgz` project files).
  - **Group** toggle for vector tiles to group rules by sub-layer with tri-state parent checkboxes (`water`, `transportation`, `building`, etc.).
  - **Undo / Redo** stack for all edits.
- **Native Symbol & Label Editor Stack**:
  - Click a rule's symbol icon, double-click a rule, or right-click → **Edit Symbol / Label...** to open QGIS's built-in Symbol Selector or Text Format editor with `<` back-arrow navigation.
- **Canvas Inspect & Filtering**:
  - **Inspect** map tool: click features on the map canvas to identify and filter matching rules across sub-layers, geometry types, zoom/scale bounds, and filter expressions.
  - Live search plus filters for sub-layer, geometry type, enabled/disabled state, and **Active at View**.
- **Inline Bulk Editing** (collapsible **Bulk Edit** section below the rule tree):
  - **Style & Zoom**: batch-set or shift vector tile `minZoom`/`maxZoom`, set rule-based scale ranges, set opacity, pick explicit colors, scale stroke/marker width, toggle label buffers and **Allow HTML formatting**, set label font family, scale font sizes (`Size ×`), and copy/apply **Label / Text Styles** (from QGIS Style Manager Text Formats or Label Settings, or a copied rule) with selectable aspects (`Font`, `Size`, `Color`, `Buffer`, `Shadow/BG/Mask`, `Allow HTML formatting`, `Placement/Priority/Overlap`, `Label field/expression`) and automatic clearing of conflicting data-defined overrides.
  - **Color / HSL**: live-preview Hue, Saturation, and Lightness sliders (plus **Muted**, **Dark**, **Grayscale** presets) that transform both static/stroke colors and active data-defined color expressions.
  - **Rules & Filters**: literal or regex find-and-replace across filters, bulk rename, assign sub-layer, duplicate, reorder, and bulk delete.

## Installation

Install `dist/rule_based_style_o_rama-0.2.0.zip` via **Plugins → Manage and Install Plugins... → Install from ZIP**, or symlink `rule_based_style_o_rama/` into your QGIS profile's `python/plugins/` directory using:

```bash
./scripts/install_plugin.sh
```

Then restart QGIS and enable **Rule-Based Style-o-Rama** under **Plugins → Manage and Install Plugins...**.

## Development & Testing

```bash
make lint
make package
make test       # QGIS 4 (override QGIS4_PYTHON=/path/to/python if needed)
make test-qgis3 # QGIS 3.44 (override QGIS3_HOME / QGIS3_PYTHON if needed)
```

## License

GNU General Public License v2.0 or later — see [LICENSE](LICENSE).
