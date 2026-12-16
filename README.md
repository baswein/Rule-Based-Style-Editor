# Advanced Rule-Based Symbology Editor (QGIS Plugin)

A standalone dockable QGIS panel for **bulk visibility management** and **batch rule editing** on:
- **Vector Tile Symbology** (`QgsVectorTileBasicRenderer`)
- **Vector Tile Labeling** (`QgsVectorTileBasicLabeling`)
- **Rule-Based Vector Symbology** (`QgsRuleBasedRenderer`)

Compatible with both **QGIS 3.x (PyQt5)** and **QGIS 4.x (PyQt6)**.

## Features

- **Layers-Panel-Style Visibility Controls**:
  - Multi-select (`Shift` / `Ctrl` / `Cmd`) and click a checkbox to toggle **all selected rules** together
  - Toolbar & context-menu actions: **Show Selected**, **Hide Selected**, **Toggle Selected**, **Show Only Selected (Isolate)**, **Show All**, **Hide All**, **Invert Visibility**
  - **Group by Sub-layer** for vector tiles with tri-state parent checkboxes (`water`, `transportation`, `building`, etc.)
  - **Visibility Presets** saved on the layer (persisted in `.qgz` project files)
  - **Undo / Redo** stack for all bulk edits
- **Filtering & Selection Helpers**:
  - Live search by rule name, tile sub-layer, filter expression, or color summary
  - Filter by sub-layer, geometry type (`Point` / `Line` / `Polygon`), enabled/disabled state, or **Active at Current View** (canvas zoom/scale)
  - Quick selection helpers: *Same Sub-layer*, *Same Geometry*, *Enabled*, *Disabled*, *Invert Selection*
- **Bulk Editing**:
  - **Zoom / Scale Ranges**: batch-set or shift vector tile `minZoom` / `maxZoom`, or set rule-based scale denominators
  - **Symbol & Label Styling**: batch opacity, grayscale conversion, lighten/darken, explicit color, line width / marker size scaling, and label buffer toggle
  - **Filter Expressions & Naming**: literal or regex find-and-replace across filters, bulk rename (prefix/suffix/find-replace), assign sub-layer
  - **Rule Structure**: duplicate, reorder (Up/Down/Top/Bottom), and bulk delete

## Installation

Copy or symlink `advanced_rule_symbology_editor/` into your QGIS profile's `python/plugins/` directory, or run:

```bash
./scripts/install_plugin.sh
```

Then restart QGIS and enable **Advanced Rule-Based Symbology Editor** under **Plugins → Manage and Install Plugins...**.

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
