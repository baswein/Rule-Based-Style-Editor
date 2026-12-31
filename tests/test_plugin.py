"""Automated PyQGIS & Qt tests for Rule Based Style Editor.

Run via Makefile:
    make test       # QGIS 4
    make test-qgis3 # QGIS 3.44
"""

from __future__ import annotations

import atexit
import gc
import os
import sys
import unittest

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsExpression,
    QgsExpressionContext,
    QgsFeature,
    QgsField,
    QgsFields,
    QgsFillSymbol,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsProject,
    QgsProperty,
    QgsRuleBasedLabeling,
    QgsRuleBasedRenderer,
    QgsStyle,
    QgsSymbolLayer,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorTileBasicLabeling,
    QgsVectorTileBasicLabelingStyle,
    QgsVectorTileBasicRenderer,
    QgsVectorTileBasicRendererStyle,
    QgsVectorTileLayer,
)
from qgis.PyQt import QtCore, QtGui, QtWidgets

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from qgis.gui import QgsDockWidget, QgsMapCanvas, QgsMapMouseEvent

import rule_based_style_editor as plugin_pkg
from rule_based_style_editor.adapters import (
    InspectedFeature,
    RuleBasedVectorAdapter,
    RuleBasedVectorLabelingAdapter,
    VectorTileLabelingAdapter,
    VectorTileSymbologyAdapter,
)
from rule_based_style_editor.bulk_dialogs import (
    ApplyTextStyleDialog,
    BulkRenameDialog,
    FilterReplaceDialog,
    HslColorDialog,
    PresetDialog,
    ScaleRangeDialog,
    SymbolStyleDialog,
    ZoomRangeDialog,
)
from rule_based_style_editor.inspect_tool import RuleInspectMapTool
from rule_based_style_editor.panel import ROLE_IS_GROUP, RuleEditorDockWidget
from rule_based_style_editor.presets import PresetManager, UndoHistory
from rule_based_style_editor.qt_compat import (
    CheckState,
    style_label_settings_entity,
    style_text_format_entity,
)

_QGS_APP = None


def _shutdown_qgis():
    if _QGS_APP is not None:
        QgsProject.instance().clear()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        QtWidgets.QApplication.processEvents()
        gc.collect()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        QtWidgets.QApplication.processEvents()
        _QGS_APP.exitQgis()


def setUpModule():
    global _QGS_APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if QgsApplication.instance() is None:
        _QGS_APP = QgsApplication([], False)
        _QGS_APP.initQgis()
        atexit.register(_shutdown_qgis)


def tearDownModule():
    QgsProject.instance().clear()
    QtWidgets.QApplication.processEvents()
    gc.collect()
    QtWidgets.QApplication.processEvents()


def _make_vt_layer() -> QgsVectorTileLayer:
    layer = QgsVectorTileLayer("type=xyz&url=https://example.com/{z}/{x}/{y}.pbf", "OSM Tiles")

    s_water = QgsVectorTileBasicRendererStyle("Water", "water", Qgis.GeometryType.Polygon)
    s_water.setSymbol(QgsFillSymbol.createSimple({"color": "#3366cc"}))
    s_water.setMinZoomLevel(0)
    s_water.setMaxZoomLevel(20)
    s_water.setEnabled(True)

    s_motorway = QgsVectorTileBasicRendererStyle(
        "Motorway", "transportation", Qgis.GeometryType.Line
    )
    s_motorway.setFilterExpression("class = 'motorway'")
    s_motorway.setSymbol(QgsLineSymbol.createSimple({"color": "#ff4400", "width": "2.0"}))
    s_motorway.setMinZoomLevel(5)
    s_motorway.setMaxZoomLevel(22)
    s_motorway.setEnabled(True)

    s_minor = QgsVectorTileBasicRendererStyle(
        "Minor Road", "transportation", Qgis.GeometryType.Line
    )
    s_minor.setFilterExpression("class = 'minor'")
    s_minor.setSymbol(QgsLineSymbol.createSimple({"color": "#888888", "width": "0.5"}))
    s_minor.setMinZoomLevel(12)
    s_minor.setMaxZoomLevel(22)
    s_minor.setEnabled(False)

    s_poi = QgsVectorTileBasicRendererStyle("POI", "poi", Qgis.GeometryType.Point)
    s_poi.setSymbol(QgsMarkerSymbol.createSimple({"color": "#00aa44", "size": "3.0"}))
    s_poi.setMinZoomLevel(14)
    s_poi.setMaxZoomLevel(22)
    s_poi.setEnabled(True)

    renderer = QgsVectorTileBasicRenderer()
    renderer.setStyles([s_water, s_motorway, s_minor, s_poi])
    layer.setRenderer(renderer)

    # Labeling rules
    lbl_city = QgsVectorTileBasicLabelingStyle()
    lbl_city.setStyleName("City Labels")
    lbl_city.setLayerName("place")
    lbl_city.setGeometryType(Qgis.GeometryType.Point)
    lbl_city.setFilterExpression("class = 'city'")
    lbl_city.setMinZoomLevel(3)
    lbl_city.setMaxZoomLevel(14)
    lbl_city.setEnabled(True)
    pal = QgsPalLayerSettings()
    fmt = QgsTextFormat()
    fmt.setColor(QtGui.QColor("#224488"))
    pal.setFormat(fmt)
    lbl_city.setLabelSettings(pal)

    lbl_road = QgsVectorTileBasicLabelingStyle()
    lbl_road.setStyleName("Road Labels")
    lbl_road.setLayerName("transportation_name")
    lbl_road.setGeometryType(Qgis.GeometryType.Line)
    lbl_road.setMinZoomLevel(12)
    lbl_road.setMaxZoomLevel(22)
    lbl_road.setEnabled(False)
    lbl_road.setLabelSettings(QgsPalLayerSettings(pal))

    labeling = QgsVectorTileBasicLabeling()
    labeling.setStyles([lbl_city, lbl_road])
    layer.setLabeling(labeling)
    return layer


def _make_rule_based_vector_layer() -> QgsVectorLayer:
    vl = QgsVectorLayer("LineString?crs=EPSG:4326&field=kind:string", "OSM Roads", "memory")
    root = QgsRuleBasedRenderer.Rule(None)

    grp_major = QgsRuleBasedRenderer.Rule(None, label="Major Roads")
    grp_major.setActive(True)
    r_hw = QgsRuleBasedRenderer.Rule(
        QgsLineSymbol.createSimple({"color": "#ee2200", "width": "2.0"}),
        filterExp="kind = 'motorway'",
        label="Motorway",
    )
    r_hw.setMinimumScale(500000)
    r_hw.setMaximumScale(0)
    r_trunk = QgsRuleBasedRenderer.Rule(
        QgsLineSymbol.createSimple({"color": "#ff9900", "width": "1.2"}),
        filterExp="kind = 'trunk'",
        label="Trunk",
    )
    r_trunk.setActive(False)
    grp_major.appendChild(r_hw)
    grp_major.appendChild(r_trunk)

    r_local = QgsRuleBasedRenderer.Rule(
        QgsLineSymbol.createSimple({"color": "#555555", "width": "0.6"}),
        filterExp="kind = 'residential'",
        label="Residential",
    )
    root.appendChild(grp_major)
    root.appendChild(r_local)

    vl.setRenderer(QgsRuleBasedRenderer(root))
    return vl


def _make_rule_based_label_vector_layer() -> QgsVectorLayer:
    layer = QgsVectorLayer(
        "LineString?crs=EPSG:4326&field=kind:string&field=name:string", "Labeled Roads", "memory"
    )
    root = QgsRuleBasedLabeling.Rule(None)

    group = QgsRuleBasedLabeling.Rule(None)
    group.setDescription("Major Labels")

    pal_mw = QgsPalLayerSettings()
    pal_mw.fieldName = "name"
    fmt_mw = QgsTextFormat()
    fmt_mw.setColor(QtGui.QColor("#2244aa"))
    fmt_mw.setOpacity(0.9)
    pal_mw.setFormat(fmt_mw)
    r_mw = QgsRuleBasedLabeling.Rule(pal_mw)
    r_mw.setDescription("Motorway Label")
    r_mw.setFilterExpression("kind = 'motorway'")
    r_mw.setMinimumScale(100000.0)
    r_mw.setMaximumScale(1000.0)
    group.appendChild(r_mw)

    pal_tr = QgsPalLayerSettings()
    pal_tr.fieldName = "name"
    fmt_tr = QgsTextFormat()
    fmt_tr.setColor(QtGui.QColor("#118844"))
    ddp = fmt_tr.dataDefinedProperties()
    ddp.setProperty(
        QgsPalLayerSettings.Property.Color,
        QgsProperty.fromExpression("if(\"kind\" = 'trunk', '#118844', '#666666')"),
    )
    fmt_tr.setDataDefinedProperties(ddp)
    pal_tr.setFormat(fmt_tr)
    r_tr = QgsRuleBasedLabeling.Rule(pal_tr)
    r_tr.setDescription("Trunk Label")
    r_tr.setFilterExpression("kind = 'trunk'")
    group.appendChild(r_tr)
    root.appendChild(group)

    pal_res = QgsPalLayerSettings()
    pal_res.fieldName = "name"
    fmt_res = QgsTextFormat()
    fmt_res.setColor(QtGui.QColor("#555555"))
    pal_res.setFormat(fmt_res)
    r_res = QgsRuleBasedLabeling.Rule(pal_res)
    r_res.setDescription("Residential Label")
    r_res.setFilterExpression("kind = 'residential'")
    r_res.setActive(False)
    root.appendChild(r_res)

    layer.setLabeling(QgsRuleBasedLabeling(root))
    layer.setLabelsEnabled(True)
    return layer


class TestVectorTileAdapters(unittest.TestCase):
    def setUp(self) -> None:
        self.layer = _make_vt_layer()
        self.sym_adp = VectorTileSymbologyAdapter()
        self.lbl_adp = VectorTileLabelingAdapter()

    def test_visibility_actions(self):
        rules = self.sym_adp.load_rules(self.layer, current_zoom=10)
        self.assertEqual(len(rules), 4)
        self.assertEqual([r.enabled for r in rules], [True, True, False, True])
        self.assertEqual([r.is_active_at_view for r in rules], [True, True, False, False])

        # Isolate rule 2 (Minor Road)
        self.assertTrue(self.sym_adp.isolate(self.layer, ["2"]))
        rules = self.sym_adp.load_rules(self.layer)
        self.assertEqual([r.enabled for r in rules], [False, False, True, False])

        # Invert visibility
        self.assertTrue(self.sym_adp.invert_visibility(self.layer))
        rules = self.sym_adp.load_rules(self.layer)
        self.assertEqual([r.enabled for r in rules], [True, True, False, True])

        # Scoped show/hide
        self.assertTrue(self.sym_adp.set_all_enabled(self.layer, False, scoped_uids=["0", "1"]))
        rules = self.sym_adp.load_rules(self.layer)
        self.assertEqual([r.enabled for r in rules], [False, False, False, True])

    def test_bulk_edits_and_structure(self):
        # Zoom range explicit + offset
        self.sym_adp.bulk_set_zoom_range(self.layer, ["0", "1"], 4, 18)
        self.sym_adp.bulk_set_zoom_range(self.layer, ["1"], None, None, offset=2)
        styles = self.layer.renderer().styles()
        self.assertEqual((styles[0].minZoomLevel(), styles[0].maxZoomLevel()), (4, 18))
        self.assertEqual((styles[1].minZoomLevel(), styles[1].maxZoomLevel()), (6, 20))

        # Opacity, grayscale, width
        self.sym_adp.bulk_set_opacity(self.layer, ["1"], 0.5)
        self.sym_adp.bulk_transform_color(self.layer, ["1"], "grayscale")
        self.sym_adp.bulk_scale_width(self.layer, ["1"], factor=0.5)
        styles_after = self.layer.renderer().styles()
        sym1 = styles_after[1].symbol()
        self.assertAlmostEqual(sym1.opacity(), 0.5, places=2)
        col = sym1.color()
        self.assertEqual(col.red(), col.green())
        self.assertEqual(col.green(), col.blue())
        self.assertAlmostEqual(sym1.width(), 1.0, places=2)

        # Filter replace (regex), rename, sublayer
        self.sym_adp.bulk_replace_filter(
            self.layer, ["1", "2"], r"class\s*=\s*'(\w+)'", r"subclass = '\1'", use_regex=True
        )
        self.sym_adp.bulk_rename(self.layer, ["1"], prefix="OSM ")
        self.sym_adp.bulk_set_sublayer(self.layer, ["3"], "places_poi")
        styles = self.layer.renderer().styles()
        self.assertEqual(styles[1].filterExpression(), "subclass = 'motorway'")
        self.assertEqual(styles[1].styleName(), "OSM Motorway")
        self.assertEqual(styles[3].layerName(), "places_poi")

        # Duplicate, move, delete
        new_uids = self.sym_adp.bulk_duplicate(self.layer, ["0"])
        self.assertEqual(new_uids, ["1"])
        self.assertEqual(len(self.layer.renderer().styles()), 5)
        self.assertEqual(self.layer.renderer().styles()[1].styleName(), "Water (copy)")

        moved = self.sym_adp.move_rules(self.layer, ["1"], "bottom")
        self.assertEqual(moved, ["4"])
        self.assertEqual(self.layer.renderer().styles()[4].styleName(), "Water (copy)")

        self.assertTrue(self.sym_adp.bulk_delete(self.layer, ["4"]))
        self.assertEqual(len(self.layer.renderer().styles()), 4)

    def test_labeling_adapter(self):
        rules = self.lbl_adp.load_rules(self.layer)
        self.assertEqual(len(rules), 2)
        self.assertTrue(self.lbl_adp.bulk_set_label_buffer(self.layer, ["0"], True))
        self.assertTrue(self.lbl_adp.bulk_set_opacity(self.layer, ["0"], 0.4))
        self.assertTrue(self.lbl_adp.bulk_transform_color(self.layer, ["0"], "grayscale"))
        st = self.layer.labeling().styles()[0]
        fmt = st.labelSettings().format()
        self.assertTrue(fmt.buffer().enabled())
        self.assertAlmostEqual(fmt.opacity(), 0.4, places=2)
        self.assertEqual(fmt.color().red(), fmt.color().blue())

    def test_data_defined_color_wrapping_and_stroke(self):
        # 1. Fill symbol with distinct stroke color and data-defined FillColor CASE WHEN
        styles = self.layer.renderer().styles()
        water_st = styles[0]
        sym = QgsFillSymbol.createSimple({"color": "#3366cc", "outline_color": "#ff0000"})
        sl = sym.symbolLayer(0)
        dd_expr = "CASE WHEN \"class\" = 'ocean' THEN '#ff0000' ELSE '#ffffff' END"
        sl.setDataDefinedProperty(
            QgsSymbolLayer.Property.FillColor, QgsProperty.fromExpression(dd_expr)
        )
        water_st.setSymbol(sym)
        rend = self.layer.renderer().clone()
        rend.setStyle(0, water_st)
        self.layer.setRenderer(rend)

        # Negative hue shift (-60) and saturation scaling on both stroke and data-defined FillColor
        self.assertTrue(
            self.sym_adp.bulk_adjust_hsl(self.layer, ["0"], hue_deg=-60, sat_delta=-0.5)
        )
        updated_styles = self.layer.renderer().styles()
        updated_sl = updated_styles[0].symbol().symbolLayer(0)
        # Static outline color (#ff0000 -> -60 deg = magenta-ish, sat 50%) should have changed
        self.assertNotEqual(updated_sl.strokeColor().name(), "#ff0000")

        wrapped_prop = updated_sl.dataDefinedProperties().property(
            QgsSymbolLayer.Property.FillColor
        )
        self.assertEqual(wrapped_prop.propertyType(), QgsProperty.Type.Expression)

        fields = QgsFields()
        fields.append(QgsField("class"))
        ocean_feat = QgsFeature(fields)
        ocean_feat.setAttributes(["ocean"])
        ctx = QgsExpressionContext()
        ctx.setFeature(ocean_feat)
        expr = QgsExpression(wrapped_prop.asExpression())
        self.assertFalse(expr.hasParserError(), expr.parserErrorString())
        val = expr.evaluate(ctx)
        self.assertFalse(expr.hasEvalError(), expr.evalErrorString())
        # Red (hue 0) shifted -60 deg -> hue 300 (magenta), sat 50% -> R == B > G
        parts = [int(x) for x in str(val).split(",")]
        self.assertEqual(len(parts), 4)
        self.assertEqual(parts[0], parts[2])
        self.assertGreater(parts[0], parts[1])

        # Neutral white branch remains neutral gray/white
        lake_feat = QgsFeature(fields)
        lake_feat.setAttributes(["lake"])
        ctx.setFeature(lake_feat)
        lake_parts = [int(x) for x in str(expr.evaluate(ctx)).split(",")]
        self.assertEqual((lake_parts[0], lake_parts[1]), (lake_parts[1], lake_parts[2]))

        # Explicit Set Color deactivates the data-defined color override cleanly
        self.assertTrue(
            self.sym_adp.bulk_transform_color(
                self.layer, ["0"], "set", target_color=QtGui.QColor("#112233")
            )
        )
        after_set = self.layer.renderer().styles()
        after_sym = after_set[0].symbol()
        after_sl = after_sym.symbolLayer(0)
        after_ddp = after_sl.dataDefinedProperties()
        self.assertFalse(after_ddp.isActive(QgsSymbolLayer.Property.FillColor))
        self.assertEqual(after_sl.color().name(), "#112233")

        # 2. Data-defined label color expression wrapping
        lbl_styles = self.layer.labeling().styles()
        lbl_st = lbl_styles[0]
        pal = lbl_st.labelSettings()
        ddp = pal.dataDefinedProperties()
        ddp.setProperty(
            QgsPalLayerSettings.Property.Color,
            QgsProperty.fromExpression(
                "CASE WHEN \"class\" = 'ocean' THEN '#00ff00' ELSE '#222222' END"
            ),
        )
        pal.setDataDefinedProperties(ddp)
        lbl_st.setLabelSettings(pal)
        lbl = self.layer.labeling().clone()
        lbl.setStyle(0, lbl_st)
        self.layer.setLabeling(lbl)

        self.assertTrue(self.lbl_adp.bulk_adjust_hsl(self.layer, ["0"], hue_deg=120))
        lbl_after = self.layer.labeling().styles()
        pal_after = lbl_after[0].labelSettings()
        ddp_after = pal_after.dataDefinedProperties()
        prop_after = ddp_after.property(QgsPalLayerSettings.Property.Color)
        lbl_expr_str = prop_after.asExpression()
        lbl_expr = QgsExpression(lbl_expr_str)
        ctx.setFeature(ocean_feat)
        lbl_val = lbl_expr.evaluate(ctx)
        self.assertFalse(lbl_expr.hasParserError(), lbl_expr.parserErrorString())
        # Green (#00ff00, hue 120) + 120 deg -> hue 240 (blue)
        lbl_parts = [int(x) for x in str(lbl_val).split(",")]
        self.assertEqual(lbl_parts[:3], [0, 0, 255])

        # 3. Bulk font family & size scaling on Vector Tile labeling
        self.assertTrue(
            self.lbl_adp.bulk_set_label_font(self.layer, ["0"], "Courier", clear_data_defined=True)
        )
        self.assertTrue(self.lbl_adp.bulk_scale_label_size(self.layer, ["0"], 1.5))
        self.assertTrue(self.lbl_adp.bulk_set_label_html(self.layer, ["0"], True))
        self.assertFalse(self.lbl_adp.bulk_set_label_html(self.layer, ["0"], True))
        vt_fmt = self.lbl_adp.get_rule_text_format(self.layer, "0")
        self.assertEqual(vt_fmt.font().family(), "Courier")
        self.assertGreater(vt_fmt.size(), 10.0)
        self.assertTrue(vt_fmt.allowHtmlFormatting())


class TestRuleBasedVectorAdapter(unittest.TestCase):
    def setUp(self) -> None:
        self.layer = _make_rule_based_vector_layer()
        self.adp = RuleBasedVectorAdapter()

    def test_tree_visibility_and_isolate_preserves_ancestors(self):
        records = self.adp.load_rules(self.layer, current_scale=250000)
        self.assertEqual(len(records), 4)
        by_name = {r.name: r for r in records}
        self.assertEqual(by_name["Motorway"].depth, 1)
        self.assertEqual(by_name["Motorway"].parent_uid, by_name["Major Roads"].uid)
        self.assertTrue(by_name["Motorway"].is_active_at_view)

        # Isolating child 'Trunk' must keep parent 'Major Roads' active and disable siblings.
        self.assertTrue(self.adp.isolate(self.layer, [by_name["Trunk"].uid]))
        after = {r.name: r for r in self.adp.load_rules(self.layer)}
        self.assertTrue(after["Major Roads"].enabled)
        self.assertTrue(after["Trunk"].enabled)
        self.assertFalse(after["Motorway"].enabled)
        self.assertFalse(after["Residential"].enabled)

    def test_bulk_edits_and_undo_presets(self):
        history = UndoHistory()
        records = self.adp.load_rules(self.layer)
        by_name = {r.name: r for r in records}

        # Save initial preset
        PresetManager.save_preset(self.layer, self.adp.mode_id, "Default", records)

        snap = self.adp.capture_snapshot(self.layer)
        self.adp.bulk_set_scale_range(self.layer, [by_name["Residential"].uid], 25000, 500)
        self.adp.bulk_set_opacity(self.layer, [by_name["Residential"].uid], 0.3)
        self.adp.bulk_replace_filter(
            self.layer, [by_name["Residential"].uid], "residential", "living_street"
        )
        history.push(self.layer.id(), self.adp.mode_id, snap)

        updated = {r.name: r for r in self.adp.load_rules(self.layer)}
        self.assertEqual(updated["Residential"].min_scale, 25000)
        self.assertEqual(updated["Residential"].max_scale, 500)
        self.assertEqual(updated["Residential"].filter_expr, "kind = 'living_street'")

        # Undo restores previous renderer
        self.assertTrue(history.undo(self.layer, self.adp))
        restored = {r.name: r for r in self.adp.load_rules(self.layer)}
        self.assertEqual(restored["Residential"].filter_expr, "kind = 'residential'")

        # Redo reapplies
        self.assertTrue(history.redo(self.layer, self.adp))
        redone = {r.name: r for r in self.adp.load_rules(self.layer)}
        self.assertEqual(redone["Residential"].filter_expr, "kind = 'living_street'")

        # Apply saved visibility preset after toggling all off
        self.adp.set_all_enabled(self.layer, False)
        PresetManager.apply_preset(self.layer, self.adp, "Default")
        final = {r.name: r for r in self.adp.load_rules(self.layer)}
        self.assertTrue(final["Motorway"].enabled)
        self.assertFalse(final["Trunk"].enabled)

    def test_rule_based_structure_and_dialogs(self):
        records = self.adp.load_rules(self.layer)
        by_name = {r.name: r for r in records}
        dups = self.adp.bulk_duplicate(self.layer, [by_name["Residential"].uid])
        self.assertEqual(len(dups), 1)
        self.assertEqual(len(self.adp.load_rules(self.layer)), 5)

        self.adp.move_rules(self.layer, dups, "top")
        top_records = self.adp.load_rules(self.layer)
        self.assertEqual(top_records[0].uid, dups[0])

        self.assertTrue(self.adp.bulk_delete(self.layer, dups))
        self.assertEqual(len(self.adp.load_rules(self.layer)), 4)

        # Verify all bulk dialogs construct and extract values cleanly in Qt5 & Qt6
        z_dlg = ZoomRangeDialog(count=2)
        self.assertEqual(z_dlg.values(), (0, 22, 0))
        s_dlg = ScaleRangeDialog(count=2)
        self.assertEqual(s_dlg.values(), (100000.0, 0.0))
        st_dlg = SymbolStyleDialog(count=2, supports_width=True, supports_buffer=True)
        self.assertIsNone(st_dlg.values()["opacity"])
        f_dlg = FilterReplaceDialog(count=2)
        self.assertEqual(f_dlg.values(), ("", "", False))
        r_dlg = BulkRenameDialog(count=2)
        self.assertEqual(r_dlg.values(), ("", "", "", ""))
        p_dlg = PresetDialog(self.layer, self.adp, records)
        p_dlg.edit_name.setText("QuickTest")
        p_dlg._save_preset()
        self.assertIn("QuickTest", PresetManager.list_presets(self.layer, self.adp.mode_id))
        self.assertTrue(
            PresetManager.rename_preset(self.layer, self.adp.mode_id, "QuickTest", "RenamedState")
        )
        self.assertIn("RenamedState", PresetManager.list_presets(self.layer, self.adp.mode_id))
        self.assertNotIn("QuickTest", PresetManager.list_presets(self.layer, self.adp.mode_id))
        for d in (z_dlg, s_dlg, st_dlg, f_dlg, r_dlg, p_dlg):
            d.deleteLater()
        QtWidgets.QApplication.processEvents()

    def test_hsl_live_preview_cancel_and_commit(self):
        adp = VectorTileSymbologyAdapter()
        vt = _make_vt_layer()
        orig_styles = vt.renderer().styles()
        orig_water_hex = orig_styles[0].symbol().color().name()

        # Saturation -100% turns chromatic colors grayscale
        snap = adp.capture_snapshot(vt)
        dlg = HslColorDialog(vt, adp, ["0", "1"], snap)
        try:
            dlg.set_values(0, -100, 0)
            dlg._apply_preview_now()
            preview_styles = vt.renderer().styles()
            c0 = preview_styles[0].symbol().color()
            self.assertEqual((c0.red(), c0.green()), (c0.green(), c0.blue()))

            # Cancel restores snapshot cleanly
            dlg.reject()
            restored_styles = vt.renderer().styles()
            self.assertEqual(restored_styles[0].symbol().color().name(), orig_water_hex)
        finally:
            dlg.deleteLater()
            QtWidgets.QApplication.processEvents()

        # Hue shift + opacity commit
        dlg2 = HslColorDialog(vt, adp, ["0"], adp.capture_snapshot(vt))
        try:
            dlg2.set_values(120, 0, -20)
            dlg2.chk_opacity.setChecked(True)
            dlg2.opacity_widget.setOpacity(0.6)
            dlg2.accept()
            self.assertTrue(dlg2.committed)
            final_styles = vt.renderer().styles()
            final_sym = final_styles[0].symbol()
            self.assertNotEqual(final_sym.color().name(), orig_water_hex)
            self.assertAlmostEqual(final_sym.opacity(), 0.6, places=2)
        finally:
            dlg2.deleteLater()
            QtWidgets.QApplication.processEvents()

        # Also verify HSL on rule-based vector layer
        rb_adp = RuleBasedVectorAdapter()
        rb_recs = rb_adp.load_rules(self.layer)
        hw_uid = next(r.uid for r in rb_recs if r.name == "Motorway")
        self.assertTrue(
            rb_adp.bulk_adjust_hsl(self.layer, [hw_uid], sat_delta=-1.0, light_delta=-0.2)
        )
        rb_rules = self.layer.renderer().rootRule().children()[0].children()
        hw_col = rb_rules[0].symbol().color()
        self.assertEqual((hw_col.red(), hw_col.green()), (hw_col.green(), hw_col.blue()))

    def test_inspect_matching_and_panel_filter(self):
        vt_layer = _make_vt_layer()
        dock = RuleEditorDockWidget(iface=None)
        try:
            dock.set_layer(vt_layer)
            clicked = InspectedFeature(
                sublayer="transportation",
                geometry_type=int(Qgis.GeometryType.Line),
                attributes={"class": "motorway"},
            )
            matched = dock.apply_inspected_features([clicked])
            # Only Motorway (uid "1") matches sublayer=transportation & class='motorway'
            self.assertEqual(matched, {"1"})
            self.assertFalse(dock.inspect_banner.isHidden())
            self.assertEqual([r.uid for r in dock._visible_records], ["1"])
            self.assertEqual(dock.selected_uids(), ["1"])

            # Clear inspect restores all 4 rules
            dock.clear_inspect_filter()
            self.assertTrue(dock.inspect_banner.isHidden())
            self.assertEqual(len(dock._visible_records), 4)

            # Test rule-based vector inspect matching
            dock.set_layer(self.layer)
            rb_clicked = InspectedFeature(
                geometry_type=int(Qgis.GeometryType.Line),
                attributes={"kind": "trunk"},
            )
            rb_matched = dock.apply_inspected_features([rb_clicked])
            matched_names = {r.name for r in dock._all_records if r.uid in rb_matched}
            self.assertEqual(matched_names, {"Major Roads", "Trunk"})

            # Verify RuleInspectMapTool constructs cleanly with QgsMapCanvas
            # and guards deleted layers in canvasReleaseEvent
            canvas = QgsMapCanvas()
            canvas.resize(200, 200)
            tool = RuleInspectMapTool(canvas, vt_layer)
            canvas.setMapTool(tool)

            orphan_vt = _make_vt_layer()
            tool.set_target_layer(orphan_vt)
            from qgis.PyQt import sip

            sip.delete(orphan_vt)
            ev = QgsMapMouseEvent(
                canvas,
                QtCore.QEvent.Type.MouseButtonRelease,
                QtCore.QPoint(50, 50),
                QtCore.Qt.MouseButton.LeftButton,
            )
            tool.canvasReleaseEvent(ev)
            canvas.unsetMapTool(tool)
            tool.deleteLater()
            canvas.deleteLater()
            QtWidgets.QApplication.processEvents()
        finally:
            dock.cleanup()
            dock.deleteLater()
            QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            QtWidgets.QApplication.processEvents()


class TestDockPanelAndPluginLifecycle(unittest.TestCase):
    def setUp(self) -> None:
        QgsProject.instance().clear()
        self.vt_layer = _make_vt_layer()
        self.rb_layer = _make_rule_based_vector_layer()
        QgsProject.instance().addMapLayers([self.vt_layer, self.rb_layer])

    def tearDown(self) -> None:
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        QtWidgets.QApplication.processEvents()
        QgsProject.instance().clear()
        QtWidgets.QApplication.processEvents()

    def test_panel_multi_select_checkbox_and_group_toggle(self):
        dock = RuleEditorDockWidget(iface=None)
        try:
            self.assertIsInstance(dock, QgsDockWidget)
            self.assertFalse(dock._initial_loaded)
            self.assertEqual(dock.tree.topLevelItemCount(), 0)
            dock.show()
            QtWidgets.QApplication.processEvents()
            self.assertTrue(dock._initial_loaded)

            dock.set_layer(self.vt_layer)
            dock.chk_group_sublayer.setChecked(True)
            self.assertFalse(dock.btn_visibility.icon().isNull())
            self.assertFalse(hasattr(dock, "btn_layer_states"))
            self.assertFalse(dock.bulk_section.tabs.tabIcon(0).isNull())
            self.assertFalse(dock.bulk_section.tabs.tabIcon(1).isNull())
            self.assertFalse(dock.bulk_section.tabs.tabIcon(2).isNull())
            self.assertFalse(hasattr(dock, "btn_grayscale"))
            self.assertEqual(dock.bulk_section.group_box.title(), "Bulk Edit (all 4 filtered)")

            # Verify visibility dropdown enables selection actions & includes Layer States
            dock._populate_visibility_menu()
            self.assertFalse(dock.act_show_sel.isEnabled())

            # Verify Layer States inside visibility dropdown: save, apply, overwrite, delete
            dock.overwrite_layer_state("Initial")
            dock._populate_visibility_menu()
            labels = [a.text() for a in dock.menu_visibility.actions()]
            self.assertIn("Initial", labels)
            self.assertIn("Save Layer State...", labels)
            dock.set_all_filtered_enabled(False)
            dock.apply_layer_state("Initial")
            self.assertTrue(self.vt_layer.renderer().styles()[0].isEnabled())
            dock.delete_layer_state("Initial")
            dock._populate_visibility_menu()
            labels_after = [a.text() for a in dock.menu_visibility.actions()]
            self.assertNotIn("Initial", labels_after)

            # Should have 3 sub-layer groups: water, transportation, poi
            self.assertEqual(dock.tree.topLevelItemCount(), 3)
            trans_group = dock.tree.topLevelItem(1)
            self.assertTrue(trans_group.data(0, ROLE_IS_GROUP))
            self.assertEqual(trans_group.checkState(0), CheckState.PartiallyChecked)

            # Select both children in 'transportation' and toggle one checkbox -> toggles both!
            c0 = trans_group.child(0)
            c1 = trans_group.child(1)
            dock.tree.clearSelection()
            c0.setSelected(True)
            c1.setSelected(True)
            c1.setCheckState(0, CheckState.Checked)
            # Item pointer must stay valid while setData returns; flush happens on next event tick.
            self.assertEqual(c1.checkState(0), CheckState.Checked)
            QtWidgets.QApplication.processEvents()

            styles = self.vt_layer.renderer().styles()
            self.assertTrue(styles[1].isEnabled())
            self.assertTrue(styles[2].isEnabled())

            # Toggle group checkbox off -> disables all rules in transportation
            trans_group = dock.tree.topLevelItem(1)
            trans_group.setCheckState(0, CheckState.Unchecked)
            QtWidgets.QApplication.processEvents()
            styles = self.vt_layer.renderer().styles()
            self.assertFalse(styles[1].isEnabled())
            self.assertFalse(styles[2].isEnabled())

            # Search filter + filtered Show All
            dock.edit_search.setText("Motorway")
            dock.set_all_filtered_enabled(True)
            styles = self.vt_layer.renderer().styles()
            self.assertTrue(styles[1].isEnabled())
            self.assertFalse(styles[2].isEnabled())

            # Undo restores previous state
            dock.undo()
            styles = self.vt_layer.renderer().styles()
            self.assertFalse(styles[1].isEnabled())

            # Inline BulkEditSection: zoom, opacity, QgsColorButton, HSL preview/commit
            dock.edit_search.clear()
            dock.select_uids({"0"})
            self.assertEqual(dock.bulk_section.group_box.title(), "Bulk Edit (1 selected)")
            dock.bulk_section.spin_min_zoom.setValue(3)
            dock.bulk_section.spin_max_zoom.setValue(19)
            dock.bulk_section._apply_zoom()
            self.assertEqual(self.vt_layer.renderer().styles()[0].minZoomLevel(), 3)

            dock.bulk_section.btn_color_picker.setColor(QtGui.QColor("#224466"))
            col_styles = self.vt_layer.renderer().styles()
            self.assertEqual(col_styles[0].symbol().color().name(), "#224466")

            dock.bulk_section.set_hsl_values(0, -100, 0)
            dock.bulk_section._apply_hsl_preview()
            prev_styles = self.vt_layer.renderer().styles()
            c_prev = prev_styles[0].symbol().color()
            self.assertEqual((c_prev.red(), c_prev.green()), (c_prev.green(), c_prev.blue()))
            dock.bulk_section.commit_hsl()
            self.assertEqual(dock.bulk_section.slider_sat.value(), 0)
            dock.undo()

            dock.bulk_section.group_box.setCollapsed(True)
            self.assertTrue(dock.bulk_section.group_box.isCollapsed())
            dock.bulk_section.group_box.setCollapsed(False)
            self.assertFalse(dock.bulk_section.group_box.isCollapsed())

            # Native QgsSymbolSelectorWidget inside QgsPanelWidgetStack with < Back arrow
            self.assertTrue(dock.open_rule_editor("0"))
            self.assertIsNot(dock.panel_stack.currentPanel(), dock.main_panel)
            dock._active_editor_state["symbol"].setColor(QtGui.QColor("#aa5500"))
            dock._active_editor_state["widget"].symbolModified.emit()
            dock.panel_stack.acceptCurrentPanel()
            self.assertIs(dock.panel_stack.currentPanel(), dock.main_panel)
            edited_styles = self.vt_layer.renderer().styles()
            self.assertEqual(edited_styles[0].symbol().color().name(), "#aa5500")
            self.assertTrue(dock.btn_undo.isEnabled())

            # Switch to labeling mode tab and test QgsTextFormatPanelWidget stack
            self.assertEqual(dock.mode_tabs.count(), 2)
            self.assertEqual(dock.current_mode_id(), "vt_symbology")
            self.assertTrue(dock.set_mode("vt_labeling"))
            self.assertEqual(dock.current_mode_id(), "vt_labeling")
            self.assertEqual(len(dock._all_records), 2)
            self.assertFalse(dock.bulk_section.btn_buffer_on.isHidden())
            self.assertTrue(dock.bulk_section.btn_scale_width.isHidden())

            self.assertTrue(dock.open_rule_editor("0"))
            self.assertIsNot(dock.panel_stack.currentPanel(), dock.main_panel)
            tf_widget = dock._active_editor_state["widget"]
            tf = tf_widget.format()
            tf.setColor(QtGui.QColor("#007799"))
            tf_widget.setFormat(tf)
            tf_widget.widgetChanged.emit()
            dock.panel_stack.acceptCurrentPanel()
            self.assertIs(dock.panel_stack.currentPanel(), dock.main_panel)
            lbl_after = self.vt_layer.labeling().styles()
            self.assertEqual(lbl_after[0].labelSettings().format().color().name(), "#007799")

            # Switch to rule-based vector layer & verify QgsScaleRangeWidget + symbol editor
            dock.set_layer(self.rb_layer)
            self.assertEqual(dock.mode_tabs.count(), 1)
            self.assertEqual(dock.current_mode_id(), "vector_rules")
            self.assertEqual(len(dock._all_records), 4)
            self.assertTrue(dock.bulk_section.zoom_widget.isHidden())
            self.assertFalse(dock.bulk_section.scale_container.isHidden())
            rb_uid = next(r.uid for r in dock._all_records if r.name == "Residential")
            self.assertTrue(dock.open_rule_editor(rb_uid))
            self.assertIsNot(dock.panel_stack.currentPanel(), dock.main_panel)
            dock.panel_stack.acceptCurrentPanel()
            self.assertIs(dock.panel_stack.currentPanel(), dock.main_panel)
        finally:
            dock.cleanup()
            dock.deleteLater()
            QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            QtWidgets.QApplication.processEvents()

    def test_layer_removal_after_selection_and_scheduled_refresh(self):
        dock = RuleEditorDockWidget(iface=None)
        try:
            self.assertIsInstance(dock, QgsDockWidget)
            self.assertFalse(dock._initial_loaded)
            self.assertEqual(dock.tree.topLevelItemCount(), 0)
            dock.show()
            QtWidgets.QApplication.processEvents()
            self.assertTrue(dock._initial_loaded)

            dock.set_layer(self.vt_layer)
            self.assertIs(dock._current_layer, self.vt_layer)

            # Remove active vector tile layer from project (deletes C++ QgsVectorTileLayer)
            vt_id = self.vt_layer.id()
            QgsProject.instance().removeMapLayer(vt_id)
            QtWidgets.QApplication.processEvents()
            dock._on_scheduled_layer_refresh()
            self.assertIs(dock._current_layer, self.rb_layer)

            # Also verify sip.isdeleted guard if a C++ layer is deleted directly
            orphan_vt = _make_vt_layer()
            dock._connected_layer = orphan_vt
            dock._current_layer = orphan_vt
            from qgis.PyQt import sip

            sip.delete(orphan_vt)
            dock._on_scheduled_layer_refresh()
            self.assertIs(dock._current_layer, self.rb_layer)
        finally:
            dock.cleanup()
            dock.deleteLater()
            QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            QtWidgets.QApplication.processEvents()

    def test_class_factory_init_and_unload(self):
        class _DummySignal:
            def connect(self, _slot):
                pass

            def disconnect(self, _slot):
                pass

        class _DummyIface:
            def __init__(self):
                self._win = QtWidgets.QMainWindow()
                self.currentLayerChanged = _DummySignal()
                self.actions = []
                self.docks = []

            def mainWindow(self):
                return self._win

            def mapCanvas(self):
                return None

            def activeLayer(self):
                return None

            def layerTreeView(self):
                return None

            def addDockWidget(self, area, dock):
                self.docks.append((area, dock))
                self._win.addDockWidget(area, dock)

            def removeDockWidget(self, dock):
                self._win.removeDockWidget(dock)
                self.docks = [(a, d) for a, d in self.docks if d is not dock]

            def addToolBarIcon(self, action):
                self.actions.append(action)

            def removeToolBarIcon(self, action):
                if action in self.actions:
                    self.actions.remove(action)

            def addPluginToMenu(self, _menu, _action):
                pass

            def removePluginMenu(self, _menu, _action):
                pass

        iface = _DummyIface()
        plugin = plugin_pkg.classFactory(iface)
        plugin.initGui()
        self.assertIsNotNone(plugin.dock_widget)
        self.assertFalse(plugin.dock_widget._initial_loaded)
        self.assertEqual(len(iface.actions), 1)
        plugin.unload()
        self.assertIsNone(plugin.dock_widget)
        self.assertEqual(len(iface.actions), 0)
        iface._win.deleteLater()
        QtWidgets.QApplication.processEvents()

    def test_tree_preserves_scroll_position_on_rebuild(self):
        vt_many = QgsVectorTileLayer(
            "type=xyz&url=https://example.com/{z}/{x}/{y}.pbf", "Many Rules"
        )
        styles = []
        for idx in range(40):
            st = QgsVectorTileBasicRendererStyle(
                f"Rule {idx}", f"sub_{idx % 3}", Qgis.GeometryType.Line
            )
            st.setSymbol(QgsLineSymbol.createSimple({"color": "#3366cc", "width": "1.0"}))
            st.setEnabled(True)
            styles.append(st)
        rend = QgsVectorTileBasicRenderer()
        rend.setStyles(styles)
        vt_many.setRenderer(rend)
        QgsProject.instance().addMapLayer(vt_many)

        dock = RuleEditorDockWidget(iface=None)
        try:
            dock.resize(320, 260)
            dock.show()
            dock.set_layer(vt_many)
            dock.chk_group_sublayer.setChecked(False)
            QtWidgets.QApplication.processEvents()

            sb = dock.tree.verticalScrollBar()
            self.assertGreater(sb.maximum(), 0)
            sb.setValue(sb.maximum() // 2)
            saved = sb.value()
            self.assertGreater(saved, 0)

            dock.select_uids({"15"})
            dock.hide_selected()
            QtWidgets.QApplication.processEvents()
            self.assertEqual(dock.tree.verticalScrollBar().value(), saved)
        finally:
            dock.cleanup()
            dock.deleteLater()
            QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            QtWidgets.QApplication.processEvents()

    def test_nested_selection_regex_guard_and_hsl_snapshot_reset(self):
        from rule_based_style_editor.adapters import _replace_text
        from rule_based_style_editor.qt_compat import is_qt_deleted

        # Invalid regex returns original text cleanly
        self.assertEqual(_replace_text("class = 'road'", "[unclosed", "x", True), "class = 'road'")
        # is_qt_deleted treats Python mock as alive and deleted C++ layer as deleted
        self.assertFalse(is_qt_deleted(object()))

        dock = RuleEditorDockWidget(iface=None)
        try:
            dock.show()
            dock.set_layer(self.rb_layer)
            child_uid = next(r.uid for r in dock._all_records if r.name == "Motorway")
            dock.select_uids({child_uid})
            self.assertEqual(dock.selected_uids(), [child_uid])

            # Boundary move at top should not push no-op undo
            top_uid = next(r.uid for r in dock._all_records if r.name == "Major Roads")
            dock.select_uids({top_uid})
            dock.move_selected("up")
            self.assertFalse(dock.btn_undo.isEnabled())

            # Non-HSL mutation clears stale HSL preview snapshot
            dock.set_layer(self.vt_layer)
            dock.select_uids({"0"})
            dock.bulk_section.set_hsl_values(30, 0, 0)
            dock.bulk_section._apply_hsl_preview()
            self.assertIsNotNone(dock.bulk_section._preview_snapshot)
            dock.hide_selected()
            self.assertIsNone(dock.bulk_section._preview_snapshot)
        finally:
            dock.cleanup()
            dock.deleteLater()
            QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            QtWidgets.QApplication.processEvents()


class TestRuleBasedVectorLabelingAdapter(unittest.TestCase):
    def setUp(self) -> None:
        QgsProject.instance().clear()
        self.layer = _make_rule_based_label_vector_layer()
        self.adp = RuleBasedVectorLabelingAdapter()

    def tearDown(self) -> None:
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        QtWidgets.QApplication.processEvents()
        QgsProject.instance().clear()
        QtWidgets.QApplication.processEvents()

    def test_load_visibility_bulk_edits_and_dock_text_format(self):
        self.assertTrue(self.adp.is_supported(self.layer))
        records = self.adp.load_rules(self.layer, current_scale=50000.0)
        self.assertEqual(len(records), 4)
        by_name = {r.name: r for r in records}
        self.assertTrue(by_name["Motorway Label"].is_active_at_view)
        self.assertFalse(by_name["Residential Label"].enabled)
        self.assertEqual(by_name["Major Labels"].geometry_label, "Group")

        # Hierarchical visibility & isolate preserve ancestor
        mw_uid = by_name["Motorway Label"].uid
        self.assertTrue(self.adp.isolate(self.layer, [mw_uid]))
        iso = {r.name: r for r in self.adp.load_rules(self.layer)}
        self.assertTrue(iso["Major Labels"].enabled)
        self.assertTrue(iso["Motorway Label"].enabled)
        self.assertFalse(iso["Trunk Label"].enabled)

        # Scale, opacity, buffer, HSL + data-defined wrapping, filter, rename, structure edits
        self.assertTrue(self.adp.bulk_set_scale_range(self.layer, [mw_uid], 80000.0, 2000.0))
        self.assertTrue(self.adp.bulk_set_opacity(self.layer, [mw_uid], 0.5))
        self.assertTrue(self.adp.bulk_set_label_buffer(self.layer, [mw_uid], True))
        tr_uid = by_name["Trunk Label"].uid
        self.assertTrue(
            self.adp.bulk_adjust_hsl(self.layer, [mw_uid, tr_uid], sat_delta=-1.0, light_delta=-0.2)
        )
        self.assertTrue(self.adp.bulk_replace_filter(self.layer, [mw_uid], "motorway", "highway"))
        self.assertTrue(self.adp.bulk_rename(self.layer, [mw_uid], prefix="[M] "))
        edited = {r.uid: r for r in self.adp.load_rules(self.layer)}
        self.assertEqual(edited[mw_uid].name, "[M] Motorway Label")
        self.assertEqual(edited[mw_uid].filter_expr, "kind = 'highway'")
        self.assertEqual(edited[mw_uid].min_scale, 80000.0)
        self.assertEqual(edited[mw_uid].max_scale, 2000.0)
        mw_fmt = self.adp.get_rule_text_format(self.layer, mw_uid)
        self.assertAlmostEqual(mw_fmt.opacity(), 0.5, places=2)
        self.assertTrue(mw_fmt.buffer().enabled())
        tr_fmt = self.adp.get_rule_text_format(self.layer, tr_uid)
        self.assertIsNotNone(tr_fmt)
        tr_ddp = tr_fmt.dataDefinedProperties()
        tr_expr = tr_ddp.property(QgsPalLayerSettings.Property.Color).expressionString()
        self.assertIn("with_variable", tr_expr)

        dups = self.adp.bulk_duplicate(self.layer, [by_name["Residential Label"].uid])
        self.assertEqual(len(dups), 1)
        moved = self.adp.move_rules(self.layer, dups, "top")
        self.assertEqual(moved, dups)
        self.assertEqual(self.adp.load_rules(self.layer)[0].uid, dups[0])
        self.assertTrue(self.adp.bulk_delete(self.layer, dups))

        # Inspect matching respects scale & filter expression
        feat = InspectedFeature(
            geometry_type=int(Qgis.GeometryType.Line),
            attributes={"kind": "trunk"},
        )
        matched = self.adp.match_inspected(self.layer, [feat], current_scale=50000.0)
        self.assertEqual(matched, {by_name["Major Labels"].uid, tr_uid})

        # Dock UI shows both Symbology & Labels tabs and opens QgsTextFormatPanelWidget
        root_sym = QgsRuleBasedRenderer.Rule(QgsLineSymbol.createSimple({"color": "#333333"}))
        self.layer.setRenderer(QgsRuleBasedRenderer(root_sym))
        QgsProject.instance().addMapLayer(self.layer)

        dock = RuleEditorDockWidget(iface=None)
        try:
            dock.show()
            dock.set_layer(self.layer)
            self.assertEqual(dock.mode_tabs.count(), 2)
            self.assertTrue(dock.set_mode("vector_labels"))
            self.assertEqual(dock.current_mode_id(), "vector_labels")
            self.assertFalse(dock.bulk_section.btn_buffer_on.isHidden())
            self.assertTrue(dock.bulk_section.btn_scale_width.isHidden())

            self.assertTrue(dock.open_rule_editor(mw_uid))
            tf_widget = dock._active_editor_state["widget"]
            tf = tf_widget.format()
            tf.setColor(QtGui.QColor("#cc3300"))
            tf_widget.setFormat(tf)
            tf_widget.widgetChanged.emit()
            dock.panel_stack.acceptCurrentPanel()
            self.assertEqual(
                self.adp.get_rule_text_format(self.layer, mw_uid).color().name(),
                "#cc3300",
            )
            self.assertTrue(dock.btn_undo.isEnabled())
            dock.undo()
            self.assertNotEqual(
                self.adp.get_rule_text_format(self.layer, mw_uid).color().name(),
                "#cc3300",
            )
        finally:
            dock.cleanup()
            dock.deleteLater()
            QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            QtWidgets.QApplication.processEvents()

    def test_bulk_font_size_text_format_and_clear_overrides(self):
        by_name = {r.name: r for r in self.adp.load_rules(self.layer)}
        mw_uid = by_name["Motorway Label"].uid
        tr_uid = by_name["Trunk Label"].uid

        # Seed Motorway Label with data-defined Family, Size, and BufferColor overrides
        lbl_tree = self.layer.labeling().clone()
        root = lbl_tree.rootRule()
        mw_rule = next(r for r, k, *_ in self.adp._iter_rules(root) if k == mw_uid)
        pal = QgsPalLayerSettings(mw_rule.settings())
        fmt = pal.format()
        fmt.setSize(12.0)
        fmt.setColor(QtGui.QColor("#aa1122"))
        fddp = fmt.dataDefinedProperties()
        fddp.setProperty(QgsPalLayerSettings.Property.Family, QgsProperty.fromExpression("'Times'"))
        fddp.setProperty(QgsPalLayerSettings.Property.Size, QgsProperty.fromExpression("14"))
        fmt.setDataDefinedProperties(fddp)
        pal.setFormat(fmt)
        sddp = pal.dataDefinedProperties()
        sddp.setProperty(
            QgsPalLayerSettings.Property.BufferColor, QgsProperty.fromExpression("'#ffffff'")
        )
        pal.setDataDefinedProperties(sddp)
        mw_rule.setSettings(pal)
        self.layer.setLabeling(lbl_tree)

        # 1. Bulk font swap clears Family override while keeping existing Size/Color
        self.assertTrue(self.adp.bulk_set_label_font(self.layer, [mw_uid], "Helvetica"))
        after_font_fmt = self.adp.get_rule_text_format(self.layer, mw_uid)
        self.assertEqual(after_font_fmt.font().family(), "Helvetica")
        self.assertAlmostEqual(after_font_fmt.size(), 12.0, places=2)
        self.assertEqual(after_font_fmt.color().name(), "#aa1122")
        self.assertFalse(
            after_font_fmt.dataDefinedProperties().isActive(QgsPalLayerSettings.Property.Family)
        )
        # Untouched Size override stays intact when changing only font
        self.assertTrue(
            after_font_fmt.dataDefinedProperties().isActive(QgsPalLayerSettings.Property.Size)
        )

        # 2. Bulk scale size scales static size and wraps Size expression
        self.assertTrue(self.adp.bulk_scale_label_size(self.layer, [mw_uid], 1.5))
        after_size_fmt = self.adp.get_rule_text_format(self.layer, mw_uid)
        self.assertAlmostEqual(after_size_fmt.size(), 18.0, places=2)
        size_prop = after_size_fmt.dataDefinedProperties().property(
            QgsPalLayerSettings.Property.Size
        )
        self.assertTrue(size_prop.isActive())
        self.assertIn("1.5000", size_prop.asExpression())

        # 3. Selective ApplyTextStyle: Font + Buffer with clear_data_defined=True
        src = QgsTextFormat()
        src_font = QtGui.QFont("Courier", 16)
        src_font.setBold(True)
        src.setFont(src_font)
        src.setFamilies(["Courier"])
        src.setSize(22.0)
        src.setColor(QtGui.QColor("#00ff00"))
        buf = src.buffer()
        buf.setEnabled(True)
        buf.setSize(2.5)
        buf.setColor(QtGui.QColor("#102030"))
        src.setBuffer(buf)

        self.assertTrue(
            self.adp.bulk_apply_text_format(
                self.layer,
                [mw_uid, tr_uid],
                src,
                ("font", "buffer"),
                clear_data_defined=True,
            )
        )
        updated_mw = self.adp.get_rule_text_format(self.layer, mw_uid)
        self.assertEqual(updated_mw.font().family(), "Courier")
        self.assertTrue(updated_mw.buffer().enabled())
        self.assertAlmostEqual(updated_mw.buffer().size(), 2.5, places=2)
        # Size & color were NOT selected so mw keeps 18.0 and #aa1122
        self.assertAlmostEqual(updated_mw.size(), 18.0, places=2)
        self.assertEqual(updated_mw.color().name(), "#aa1122")
        # BufferColor override in settings was cleared; untouched Size override stayed
        mw_after_rule = next(
            r for r, k, *_ in self.adp._iter_rules(self.layer.labeling().rootRule()) if k == mw_uid
        )
        mw_after_pal = mw_after_rule.settings()
        self.assertFalse(
            mw_after_pal.dataDefinedProperties().isActive(QgsPalLayerSettings.Property.BufferColor)
        )
        self.assertTrue(
            updated_mw.dataDefinedProperties().isActive(QgsPalLayerSettings.Property.Size)
        )

        # Re-applying identical style aspects is a clean no-op (does not push Undo history)
        self.assertFalse(
            self.adp.bulk_apply_text_format(
                self.layer,
                [mw_uid, tr_uid],
                src,
                ("font", "buffer"),
                clear_data_defined=True,
            )
        )

        # Group rule expansion: targeting Major Labels group updates both child label rules
        grp_uid = by_name["Major Labels"].uid
        self.assertTrue(self.adp.bulk_set_label_font(self.layer, [grp_uid], "Times"))
        self.assertEqual(self.adp.get_rule_text_format(self.layer, mw_uid).font().family(), "Times")
        self.assertEqual(self.adp.get_rule_text_format(self.layer, tr_uid).font().family(), "Times")

        # 4. Dock copy_selected_text_style + Label Settings placement/field + Style Manager sync
        QgsProject.instance().addMapLayer(self.layer)
        dock = RuleEditorDockWidget(iface=None)
        try:
            dock.show()
            dock.set_layer(self.layer)
            self.assertFalse(dock.bulk_section.label_style_container.isHidden())
            dock.select_uids({mw_uid})
            self.assertTrue(dock.copy_selected_text_style())
            self.assertIsInstance(dock._copied_text_format, QgsPalLayerSettings)

            dock.bulk_section.combo_font_family.setCurrentFont(QtGui.QFont("Arial"))
            dock.bulk_section.btn_apply_font.click()
            self.assertEqual(
                self.adp.get_rule_text_format(self.layer, mw_uid).font().family(), "Arial"
            )
            dock.bulk_section.spin_font_size_factor.setValue(0.5)
            dock.bulk_section.btn_scale_font_size.click()
            self.assertAlmostEqual(
                self.adp.get_rule_text_format(self.layer, mw_uid).size(), 9.0, places=2
            )
            dock.undo()
            self.assertAlmostEqual(
                self.adp.get_rule_text_format(self.layer, mw_uid).size(), 18.0, places=2
            )

            # HTML On/Off buttons and Font aspect preserving existing allowHtmlFormatting
            self.assertFalse(dock.bulk_section.btn_html_on.isHidden())
            dock.bulk_section.btn_html_on.click()
            self.assertTrue(self.adp.get_rule_text_format(self.layer, mw_uid).allowHtmlFormatting())
            self.assertTrue(
                self.adp.bulk_apply_text_format(
                    self.layer, [mw_uid], src, ("font",), clear_data_defined=True
                )
            )
            # Applying Font must NOT overwrite allowHtmlFormatting when html aspect is unchecked
            self.assertTrue(self.adp.get_rule_text_format(self.layer, mw_uid).allowHtmlFormatting())
            # Explicitly applying html aspect DOES copy allowHtmlFormatting from src (False)
            self.assertTrue(
                dock._run_mutation(
                    lambda: self.adp.bulk_apply_text_format(
                        self.layer, [mw_uid], src, ("html",), clear_data_defined=True
                    )
                )
            )
            self.assertFalse(
                self.adp.get_rule_text_format(self.layer, mw_uid).allowHtmlFormatting()
            )
            dock.undo()
            self.assertTrue(self.adp.get_rule_text_format(self.layer, mw_uid).allowHtmlFormatting())
            dock.bulk_section.btn_html_off.click()
            self.assertFalse(
                self.adp.get_rule_text_format(self.layer, mw_uid).allowHtmlFormatting()
            )

            # Configure a Label Settings source with distinct placement, priority & fieldName
            src_ls = QgsPalLayerSettings()
            src_ls.setFormat(src)
            src_ls.fieldName = "route_ref"
            src_ls.isExpression = False
            src_ls.priority = 9
            src_ls.dist = 4.5

            # Copied rule supports both text format & label behavior checkboxes
            dlg = ApplyTextStyleDialog(
                dock,
                count=2,
                copied_format=dock._copied_text_format,
                copied_label=dock._copied_text_style_label,
                prefer_copied=True,
            )
            self.assertTrue(dlg.radio_copied.isChecked())
            self.assertTrue(dlg.chk_clear_ddp.isChecked())
            self.assertTrue(dlg.chk_placement.isEnabled())
            dlg.chk_size.setChecked(True)
            dlg.chk_placement.setChecked(False)
            dlg.chk_field.setChecked(False)
            self.assertEqual(dlg.selected_aspects(), ("font", "size"))
            dlg_fmt = dlg.selected_format()
            self.assertIsNotNone(dlg_fmt)
            self.assertEqual(dlg_fmt.format().font().family(), "Times")

            # Applying placement ONLY updates priority/dist without touching fieldName or color
            res_uid = by_name["Residential Label"].uid
            res_before = self.adp.get_rule_label_settings(self.layer, res_uid)
            self.assertTrue(
                self.adp.bulk_apply_text_format(
                    self.layer, [res_uid], src_ls, ("placement",), clear_data_defined=True
                )
            )
            res_after = self.adp.get_rule_label_settings(self.layer, res_uid)
            self.assertEqual(res_after.priority, 9)
            self.assertAlmostEqual(res_after.dist, 4.5, places=2)
            self.assertEqual(res_after.fieldName, res_before.fieldName)
            self.assertEqual(res_after.format().color().name(), res_before.format().color().name())

            # Applying field updates fieldName cleanly
            self.assertTrue(
                self.adp.bulk_apply_text_format(
                    self.layer, [res_uid], src_ls, ("field",), clear_data_defined=True
                )
            )
            self.assertEqual(
                self.adp.get_rule_label_settings(self.layer, res_uid).fieldName, "route_ref"
            )

            # Verify Style Manager Text Format + Label Settings modes & OK state
            style = QgsStyle.defaultStyle()
            custom_tf = "__rbse_test_fmt__"
            custom_ls = "__rbse_test_ls__"
            if custom_tf in style.textFormatNames():
                style.removeEntityByName(style_text_format_entity(), custom_tf)
            if custom_ls in style.labelSettingsNames():
                style.removeEntityByName(style_label_settings_entity(), custom_ls)
            self.assertTrue(style.addTextFormat(custom_tf, src))
            self.assertTrue(style.addLabelSettings(custom_ls, src_ls))
            try:
                dlg2 = ApplyTextStyleDialog(dock, count=1)
                self.assertTrue(dlg2.radio_text_fmt.isChecked())
                self.assertFalse(dlg2.chk_placement.isEnabled())
                self.assertIsNotNone(dlg2.selected_format())
                dlg2.radio_label_settings.setChecked(True)
                self.assertTrue(dlg2.chk_placement.isEnabled())
                self.assertIsInstance(dlg2.selected_format(), QgsPalLayerSettings)
                dlg2.deleteLater()
            finally:
                style.removeEntityByName(style_text_format_entity(), custom_tf)
                style.removeEntityByName(style_label_settings_entity(), custom_ls)
            dlg.deleteLater()
        finally:
            dock.cleanup()
            dock.deleteLater()
            QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            QtWidgets.QApplication.processEvents()


if __name__ == "__main__":
    unittest.main()
