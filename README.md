# Rule Based Style Editor (QGIS Plugin)

A standalone dockable QGIS panel for **bulk visibility management** and **batch rule editing** on:
- **Vector Tile Symbology** (`QgsVectorTileBasicRenderer`)
- **Vector Tile Labeling** (`QgsVectorTileBasicLabeling`)
- **Rule-Based Vector Symbology** (`QgsRuleBasedRenderer`)

Compatible with both **QGIS 3.x (PyQt5)** and **QGIS 4.x (PyQt6)**.

## Features

- **Layers-Panel-Style Visibility & Layer States**:
  - Multi-select (`Shift` / `Ctrl` / `Cmd`) and click a checkbox to toggle **all selected rules** together
  - Unified **Visibility** dropdown containing **Show Selected**, **Hide Selected**, **Toggle Selected**, **Show Only Selected (Isolate)**, **Show All**, **Hide All**, **Invert Visibility**, and **Layer States** (save, apply, overwrite, rename, delete — persisted in `.qgz` project files)
  - **Group by Sub-layer** for vector tiles with tri-state parent checkboxes (`water`, `transportation`, `building`, etc.)
  - **Undo / Redo** stack for all edits
- **Native Symbol & Label Editor Stack**:
  - Click a rule's symbol icon, double-click a rule, or choose **Edit Symbol / Label...** to open QGIS's built-in Symbol Selector or Text Format editor with `<` back-arrow navigation
- **Canvas Inspect & Filtering**:
  - **Inspect** map tool: click features on the map canvas to identify matching rules across sub-layers, geometry types, zoom/scale bounds, and filter expressions
  - Live search (`QgsFilterLineEdit`) plus filters for sub-layer, geometry type, enabled/disabled state, and **Active at View**
- **Inline Bulk Editing** (collapsible section below the rule tree):
  - **Style & Zoom**: batch-set or shift vector tile `minZoom`/`maxZoom`, set rule-based scale ranges (`QgsScaleRangeWidget`), set opacity (`QgsOpacityWidget`), pick explicit colors (`QgsColorButton`), scale stroke/marker width, or toggle label buffers
  - **Color / HSL**: live-preview Hue, Saturation, and Lightness sliders (plus **Muted**, **Dark**, **Grayscale** presets) that transform both static/stroke colors and active data-defined color expressions
  - **Rules & Filters**: literal or regex find-and-replace across filters, bulk rename, assign sub-layer, duplicate, reorder, and bulk delete

## Installation

Install `dist/rule_based_style_editor-0.1.0.zip` via **Plugins → Manage and Install Plugins... → Install from ZIP**, or symlink `rule_based_style_editor/` into your QGIS profile's `python/plugins/` directory using:

```bash
./scripts/install_plugin.sh
```

Then restart QGIS and enable **Rule Based Style Editor** under **Plugins → Manage and Install Plugins...**.

## Running Tests

Against **QGIS 4**:

```bash
/Applications/QGIS.app/Contents/MacOS/python -s -m unittest discover -s tests -v
```

Against **QGIS 3.44**:

```bash
PYTHONHOME="/Applications/QGIS 3-44.app/Contents/Frameworks" \
  "/Applications/QGIS 3-44.app/Contents/MacOS/python3.12" -s -m unittest discover -s tests -v
```
