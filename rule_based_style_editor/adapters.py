"""Renderer and labeling adapters for Vector Tile and Rule-Based Vector layers."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Callable

from qgis.core import (
    NULL,
    QgsExpression,
    QgsExpressionContext,
    QgsExpressionContextUtils,
    QgsFeature,
    QgsField,
    QgsFields,
    QgsFillSymbol,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsProperty,
    QgsPropertyCollection,
    QgsReadWriteContext,
    QgsRuleBasedLabeling,
    QgsRuleBasedRenderer,
    QgsSymbol,
    QgsSymbolLayer,
    QgsSymbolLayerUtils,
    QgsTextFormat,
    QgsVectorTileBasicLabeling,
    QgsVectorTileBasicRenderer,
    QgsVectorTileUtils,
)
from qgis.PyQt import QtCore, QtGui, QtXml

from .qt_compat import (
    font_styles,
    geometry_type_label,
    is_vector_layer,
    is_vector_tile_layer,
    normalize_geometry_type,
)

ICON_SIZE = QtCore.QSize(18, 18)

_COLOR_SL_PROPERTIES = (
    QgsSymbolLayer.Property.FillColor,
    QgsSymbolLayer.Property.StrokeColor,
    QgsSymbolLayer.Property.SecondaryColor,
    QgsSymbolLayer.Property.LineStartColorValue,
    QgsSymbolLayer.Property.LineEndColorValue,
)

_PAL_COLOR_PROPERTIES = (
    QgsPalLayerSettings.Property.Color,
    QgsPalLayerSettings.Property.BufferColor,
    QgsPalLayerSettings.Property.ShadowColor,
    QgsPalLayerSettings.Property.ShapeFillColor,
    QgsPalLayerSettings.Property.ShapeStrokeColor,
)


def _pal_props(*names: str) -> tuple[Any, ...]:
    """Return QgsPalLayerSettings.Property members available in the running QGIS version."""
    prop_enum = QgsPalLayerSettings.Property
    return tuple(getattr(prop_enum, n) for n in names if hasattr(prop_enum, n))


_TEXT_FORMAT_ASPECT_PROPERTIES: dict[str, tuple[Any, ...]] = {
    "font": _pal_props(
        "Family",
        "FontStyle",
        "Bold",
        "Italic",
        "Strikeout",
        "Underline",
        "FontCase",
        "FontLetterSpacing",
        "FontWordSpacing",
        "FontStretchFactor",
        "MultiLineHeight",
        "TextOrientation",
        "TabStopDistance",
    ),
    "size": _pal_props(
        "Size",
        "FontSizeUnit",
        "FontMinPixel",
        "FontMaxPixel",
        "FontLimitPixel",
    ),
    "color": _pal_props("Color", "FontOpacity", "FontTransp", "FontBlendMode"),
    "buffer": _pal_props(
        "BufferDraw",
        "BufferSize",
        "BufferUnit",
        "BufferColor",
        "BufferOpacity",
        "BufferTransp",
        "BufferJoinStyle",
        "BufferBlendMode",
    ),
    "effects": _pal_props(
        "ShadowDraw",
        "ShadowUnder",
        "ShadowOffsetAngle",
        "ShadowOffsetDist",
        "ShadowOffsetUnits",
        "ShadowRadius",
        "ShadowRadiusUnits",
        "ShadowOpacity",
        "ShadowTransparency",
        "ShadowScale",
        "ShadowColor",
        "ShadowBlendMode",
        "ShapeDraw",
        "ShapeKind",
        "ShapeSizeType",
        "ShapeSizeX",
        "ShapeSizeY",
        "ShapeSizeUnits",
        "ShapeRotationType",
        "ShapeRotation",
        "ShapeOffset",
        "ShapeOffsetUnits",
        "ShapeRadii",
        "ShapeRadiiUnits",
        "ShapeOpacity",
        "ShapeTransparency",
        "ShapeBlendMode",
        "ShapeFillColor",
        "ShapeStrokeColor",
        "ShapeStrokeWidth",
        "ShapeStrokeWidthUnits",
        "ShapeJoinStyle",
        "ShapeSVGFile",
        "MaskEnabled",
        "MaskBufferSize",
        "MaskBufferUnit",
        "MaskOpacity",
        "MaskJoinStyle",
    ),
    "placement": _pal_props(
        "LabelDistance",
        "DistanceUnits",
        "OffsetXY",
        "OffsetUnits",
        "OffsetQuad",
        "OffsetRotation",
        "PositionX",
        "PositionY",
        "PositionPoint",
        "LabelRotation",
        "PredefinedPositionOrder",
        "Priority",
        "ZIndex",
        "AlwaysShow",
        "Show",
        "RepeatDistance",
        "RepeatDistanceUnit",
        "OverrunDistance",
        "AutoWrapLength",
        "MultiLineWrapChar",
        "MultiLineAlignment",
        "IsObstacle",
        "ObstacleFactor",
        "CentroidWhole",
        "PolygonLabelOutside",
        "LabelAllParts",
        "CurvedCharAngleInOut",
        "LinePlacementOptions",
        "AllowDegradedPlacement",
        "OverlapHandling",
        "WhitespaceCollisionHandling",
        "LabelMarginDistance",
        "LineAnchorPercent",
        "LineAnchorType",
        "LineAnchorClipping",
        "LineAnchorTextPoint",
        "CalloutDraw",
        "DirSymbDraw",
        "DirSymbLeft",
        "DirSymbRight",
        "DirSymbPlacement",
        "DirSymbReverse",
        "RemoveDuplicateLabels",
        "RemoveDuplicateLabelDistance",
        "MaximumDistance",
    ),
    "field": _pal_props("NumFormat", "NumDecimals", "NumPlusSign"),
    "html": (),
}


@dataclass
class RuleRecord:
    """Normalized rule/style entry displayed in the editor panel."""

    uid: str
    parent_uid: str | None
    index: int
    name: str
    sublayer: str
    geometry_type: int
    geometry_label: str
    filter_expr: str
    enabled: bool
    min_zoom: int = -1
    max_zoom: int = -1
    min_scale: float = 0.0
    max_scale: float = 0.0
    is_else: bool = False
    depth: int = 0
    has_children: bool = False
    is_active_at_view: bool | None = None
    symbol_summary: str = ""
    preview_icon: QtGui.QIcon | None = None
    preset_signature: str = ""


@dataclass
class InspectedFeature:
    """Normalized feature clicked on the map canvas for matching styling rules."""

    sublayer: str = ""
    geometry_type: int = -1
    feature: QgsFeature | None = None
    attributes: dict[str, Any] = field(default_factory=dict)


def _apply_hsl_transform(
    color: QtGui.QColor,
    hue_deg: float = 0.0,
    sat_delta: float = 0.0,
    light_delta: float = 0.0,
) -> QtGui.QColor:
    """Adjust *color* in HSL space while preserving its alpha channel."""
    h, s, light, a = color.getHslF()
    if h >= 0.0 and hue_deg:
        h = (h + (hue_deg / 360.0)) % 1.0

    if sat_delta < 0.0:
        s = s * max(0.0, 1.0 + sat_delta)
    elif sat_delta > 0.0 and h >= 0.0:
        s = s + (1.0 - s) * min(1.0, sat_delta)

    if light_delta < 0.0:
        light = light * max(0.0, 1.0 + light_delta)
    elif light_delta > 0.0:
        light = light + (1.0 - light) * min(1.0, light_delta)

    s = max(0.0, min(1.0, s))
    light = max(0.0, min(1.0, light))
    return QtGui.QColor.fromHslF(h if h >= 0.0 else -1.0, s, light, max(0.0, min(1.0, a)))


def _color_spec_from_mode(
    mode: str,
    target_color: QtGui.QColor | None = None,
    factor: int = 125,
) -> dict[str, Any]:
    """Build a normalized color transform descriptor for static and expression colors."""
    if mode == "grayscale":
        return {"kind": "hsl", "hue_deg": 0.0, "sat_delta": -1.0, "light_delta": 0.0}
    if mode in ("lighten", "darken"):
        return {"kind": mode, "factor": int(factor)}
    if mode == "set":
        return {"kind": "set", "color": target_color}
    return {"kind": "identity"}


def _color_fn_from_spec(spec: dict[str, Any]) -> Callable[[QtGui.QColor], QtGui.QColor] | None:
    """Return a QColor -> QColor callable matching *spec*, or None for identity."""
    kind = spec.get("kind")
    if kind == "hsl":
        h = float(spec.get("hue_deg", 0.0))
        s = float(spec.get("sat_delta", 0.0))
        light = float(spec.get("light_delta", 0.0))
        if h == 0.0 and s == 0.0 and light == 0.0:
            return None
        return lambda c: _apply_hsl_transform(c, h, s, light)
    if kind == "lighten":
        return lambda c: _apply_color_transform(c, "lighten", factor=int(spec.get("factor", 125)))
    if kind == "darken":
        return lambda c: _apply_color_transform(c, "darken", factor=int(spec.get("factor", 125)))
    if kind == "set" and spec.get("color") is not None:
        target = spec["color"]
        return lambda c: _apply_color_transform(c, "set", target_color=target)
    return None


def _wrap_color_expression(orig_expr: str, spec: dict[str, Any]) -> str:
    """Wrap a QGIS color expression so HSL/lighten/darken edits apply dynamically."""
    kind = spec.get("kind")
    if kind == "lighten":
        factor = int(spec.get("factor", 125))
        return f"with_variable('_c', ({orig_expr}), if(@_c is null, null, lighter(@_c, {factor})))"
    if kind == "darken":
        factor = int(spec.get("factor", 125))
        return f"with_variable('_c', ({orig_expr}), if(@_c is null, null, darker(@_c, {factor})))"

    hue_int = int(round(float(spec.get("hue_deg", 0.0)))) % 360
    sat_delta = float(spec.get("sat_delta", 0.0))
    light_delta = float(spec.get("light_delta", 0.0))

    if hue_int != 0:
        hue_expr = (
            "if(color_part(@_c, 'hsl_hue') < 0, 0, "
            f"(to_int(color_part(@_c, 'hsl_hue')) + {hue_int}) % 360)"
        )
    else:
        hue_expr = "if(color_part(@_c, 'hsl_hue') < 0, 0, to_int(color_part(@_c, 'hsl_hue')))"

    if sat_delta < 0.0:
        scale = max(0.0, 1.0 + sat_delta)
        sat_expr = f"clamp(0, to_int(round(color_part(@_c, 'hsl_saturation') * {scale:.4f})), 100)"
    elif sat_delta > 0.0:
        s_amt = min(1.0, sat_delta)
        sat_expr = (
            "if(color_part(@_c, 'hsl_hue') < 0, 0, "
            "clamp(0, to_int(round(color_part(@_c, 'hsl_saturation') + "
            f"(100 - color_part(@_c, 'hsl_saturation')) * {s_amt:.4f})), 100))"
        )
    else:
        sat_expr = "to_int(color_part(@_c, 'hsl_saturation'))"

    if light_delta < 0.0:
        scale = max(0.0, 1.0 + light_delta)
        light_expr = f"clamp(0, to_int(round(color_part(@_c, 'lightness') * {scale:.4f})), 100)"
    elif light_delta > 0.0:
        l_amt = min(1.0, light_delta)
        light_expr = (
            "clamp(0, to_int(round(color_part(@_c, 'lightness') + "
            f"(100 - color_part(@_c, 'lightness')) * {l_amt:.4f})), 100)"
        )
    else:
        light_expr = "to_int(color_part(@_c, 'lightness'))"

    return (
        f"with_variable('_c', ({orig_expr}), "
        "if(@_c is null, null, "
        f"color_hsla({hue_expr}, {sat_expr}, {light_expr}, to_int(color_part(@_c, 'alpha')))))"
    )


def _transform_property_collection(
    ddp: QgsPropertyCollection,
    keys: Sequence[Any],
    spec: dict[str, Any],
) -> bool:
    """Update active Expression/Field color properties in *ddp* according to *spec*."""
    changed = False
    kind = spec.get("kind")
    for key in keys:
        if not ddp.isActive(key):
            continue
        prop = ddp.property(key)
        if prop.propertyType() not in (QgsProperty.Type.Expression, QgsProperty.Type.Field):
            continue
        if kind == "set":
            prop.setActive(False)
            ddp.setProperty(key, prop)
            changed = True
        else:
            orig_expr = prop.asExpression()
            if not orig_expr:
                continue
            wrapped = _wrap_color_expression(orig_expr, spec)
            ddp.setProperty(key, QgsProperty.fromExpression(wrapped))
            changed = True
    return changed


def _mutate_symbol_colors(symbol: QgsSymbol, spec: dict[str, Any]) -> bool:
    """Apply *spec* to static colors, stroke colors, sub-symbols, and data-defined overrides."""
    color_fn = _color_fn_from_spec(spec)
    if color_fn is None:
        return False
    is_set = spec.get("kind") == "set"
    transform_stroke = (not is_set) and isinstance(symbol, (QgsFillSymbol, QgsMarkerSymbol))

    for sl in symbol.symbolLayers():
        if not sl.isLocked():
            sl.setColor(color_fn(sl.color()))
            if transform_stroke and hasattr(sl, "strokeColor") and hasattr(sl, "setStrokeColor"):
                sl.setStrokeColor(color_fn(sl.strokeColor()))

        ddp = sl.dataDefinedProperties()
        if _transform_property_collection(ddp, _COLOR_SL_PROPERTIES, spec):
            sl.setDataDefinedProperties(ddp)

        sub = sl.subSymbol()
        if sub is not None:
            _mutate_symbol_colors(sub, spec)

    return True


def _feature_for_eval(inspected: InspectedFeature) -> QgsFeature | None:
    """Return a QgsFeature with fields populated for QgsExpression evaluation."""
    if inspected.feature is not None and inspected.feature.fields().count() > 0:
        return inspected.feature
    if not inspected.attributes:
        return inspected.feature
    fields = QgsFields()
    values = []
    for k, v in inspected.attributes.items():
        fields.append(QgsField(str(k)))
        values.append(v)
    feat = QgsFeature(fields)
    feat.setAttributes(values)
    return feat


def _evaluate_filter(filter_expr: str, inspected: InspectedFeature, layer) -> bool:
    """Evaluate a QGIS filter expression against an inspected feature."""
    expr_str = (filter_expr or "").strip()
    if not expr_str:
        return True
    feat = _feature_for_eval(inspected)
    if feat is None:
        return False
    expr = QgsExpression(expr_str)
    if expr.hasParserError():
        return False
    ctx = QgsExpressionContext()
    if layer is not None:
        ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    ctx.setFeature(feat)
    result = expr.evaluate(ctx)
    if expr.hasEvalError() or result is None or result == NULL:
        return False
    return bool(result)


def _symbol_summary(symbol: QgsSymbol | None) -> str:
    """Return a concise color/opacity summary string for a QgsSymbol."""
    if symbol is None:
        return "No symbol"
    color = symbol.color()
    opacity_pct = round(symbol.opacity() * 100)
    return f"{color.name()} · {opacity_pct}%"


def _symbol_icon(symbol: QgsSymbol | None) -> QtGui.QIcon | None:
    """Build a small preview QIcon for a QgsSymbol."""
    if symbol is None:
        return None
    try:
        return QgsSymbolLayerUtils.symbolPreviewIcon(symbol, ICON_SIZE)
    except Exception:
        return None


def _label_icon(settings) -> QtGui.QIcon | None:
    """Build a tiny 'Aa' preview icon tinted with the label text color."""
    try:
        fmt = settings.format()
        color = fmt.color()
        pixmap = QtGui.QPixmap(ICON_SIZE)
        pixmap.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(pixmap)
        painter.setPen(color)
        font = QtGui.QFont(fmt.font())
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(pixmap.rect(), QtCore.Qt.AlignmentFlag.AlignCenter, "Aa")
        painter.end()
        return QtGui.QIcon(pixmap)
    except Exception:
        return None


def _label_summary(settings) -> str:
    """Return a concise font/size/color/opacity/buffer/HTML summary for QgsPalLayerSettings."""
    try:
        fmt = settings.format()
        family = fmt.font().family() or "Default"
        size = fmt.size()
        color = fmt.color()
        opacity_pct = round(fmt.opacity() * 100)
        buf_suffix = " · buf" if fmt.buffer().enabled() else ""
        html_suffix = " · html" if fmt.allowHtmlFormatting() else ""
        return f"{family} · {size:g} · {color.name()} · {opacity_pct}%{buf_suffix}{html_suffix}"
    except Exception:
        return "Label"


def _apply_color_transform(
    color: QtGui.QColor,
    mode: str,
    target_color: QtGui.QColor | None = None,
    factor: int = 125,
) -> QtGui.QColor:
    """Transform a QColor while preserving its alpha channel."""
    alpha = color.alpha()
    if mode == "set" and target_color is not None:
        out = QtGui.QColor(target_color)
        out.setAlpha(alpha)
        return out
    if mode == "grayscale":
        luma = round(0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue())
        return QtGui.QColor(luma, luma, luma, alpha)
    if mode == "lighten":
        out = color.lighter(factor)
        out.setAlpha(alpha)
        return out
    if mode == "darken":
        out = color.darker(factor)
        out.setAlpha(alpha)
        return out
    return QtGui.QColor(color)


def _mutate_symbol_width(symbol: QgsSymbol, factor: float | None, delta: float | None) -> None:
    """Scale or offset stroke width / marker size on a QgsSymbol."""
    if isinstance(symbol, QgsLineSymbol):
        current = symbol.width()
        new_val = current * factor if factor is not None else current + (delta or 0.0)
        symbol.setWidth(max(0.0, new_val))
    elif isinstance(symbol, QgsMarkerSymbol):
        current = symbol.size()
        new_val = current * factor if factor is not None else current + (delta or 0.0)
        symbol.setSize(max(0.0, new_val))
    elif isinstance(symbol, QgsFillSymbol):
        for sl in symbol.symbolLayers():
            if hasattr(sl, "strokeWidth") and hasattr(sl, "setStrokeWidth"):
                current = sl.strokeWidth()
                new_val = current * factor if factor is not None else current + (delta or 0.0)
                sl.setStrokeWidth(max(0.0, new_val))


def _replace_text(text: str, find_text: str, replace_text: str, use_regex: bool) -> str:
    """Replace *find_text* with *replace_text* using literal or regex matching."""
    if not find_text:
        return text
    if use_regex:
        try:
            return re.sub(find_text, replace_text, text)
        except re.error:
            return text
    return text.replace(find_text, replace_text)


def _rename_text(
    text: str,
    prefix: str = "",
    suffix: str = "",
    find_text: str = "",
    replace_text: str = "",
) -> str:
    """Apply find/replace and optional prefix/suffix to a rule name."""
    updated = text.replace(find_text, replace_text) if find_text else text
    return f"{prefix}{updated}{suffix}"


def _reorder_indices(
    total: int, selected_indices: Sequence[int], direction: str
) -> tuple[list[int], list[int]]:
    """Compute new order permutation and updated selected indices for move operations."""
    sel_set = set(i for i in selected_indices if 0 <= i < total)
    order = list(range(total))
    if not sel_set or total <= 1:
        return order, sorted(sel_set)

    if direction == "up":
        for i in range(1, total):
            if order[i] in sel_set and order[i - 1] not in sel_set:
                order[i - 1], order[i] = order[i], order[i - 1]
    elif direction == "down":
        for i in range(total - 2, -1, -1):
            if order[i] in sel_set and order[i + 1] not in sel_set:
                order[i + 1], order[i] = order[i], order[i + 1]
    elif direction == "top":
        selected_part = [i for i in order if i in sel_set]
        other_part = [i for i in order if i not in sel_set]
        order = selected_part + other_part
    elif direction == "bottom":
        selected_part = [i for i in order if i in sel_set]
        other_part = [i for i in order if i not in sel_set]
        order = other_part + selected_part

    new_selected = [pos for pos, orig in enumerate(order) if orig in sel_set]
    return order, new_selected


def compute_canvas_zoom(layer, map_scale: float | None) -> int | None:
    """Estimate current vector tile zoom level from map scale denominator."""
    if layer is None or map_scale is None or map_scale <= 0:
        return None
    if not is_vector_tile_layer(layer):
        return None
    try:
        min_z = layer.sourceMinZoom() if hasattr(layer, "sourceMinZoom") else 0
        max_z = layer.sourceMaxZoom() if hasattr(layer, "sourceMaxZoom") else 22
        if max_z < min_z:
            min_z, max_z = 0, 22
        return int(QgsVectorTileUtils.scaleToZoomLevel(float(map_scale), int(min_z), int(max_z)))
    except Exception:
        return None


def refresh_layer_ui(layer, iface=None) -> None:
    """Emit style changed signals, trigger canvas repaint, and refresh Layers legend."""
    if layer is None:
        return
    if hasattr(layer, "emitStyleChanged"):
        try:
            layer.emitStyleChanged()
        except (AttributeError, RuntimeError):
            pass
    if hasattr(layer, "triggerRepaint"):
        layer.triggerRepaint()
    if iface is not None:
        try:
            ltv = iface.layerTreeView()
            if ltv is not None:
                ltv.refreshLayerSymbology(layer.id())
        except (AttributeError, RuntimeError):
            pass


class BaseRuleAdapter:
    """Abstract base interface for editing layer symbology or labeling rules."""

    mode_id: str = ""
    mode_label: str = ""
    supports_hierarchy: bool = False
    supports_sublayers: bool = False
    uses_zoom_levels: bool = False
    supports_width_edit: bool = True
    supports_label_buffer: bool = False
    is_labeling: bool = False

    def is_supported(self, layer) -> bool:
        raise NotImplementedError

    def load_rules(
        self,
        layer,
        current_zoom: int | None = None,
        current_scale: float | None = None,
    ) -> list[RuleRecord]:
        raise NotImplementedError

    def capture_snapshot(self, layer):
        raise NotImplementedError

    def restore_snapshot(self, layer, snapshot, iface=None) -> None:
        raise NotImplementedError

    def set_enabled(self, layer, uids: Iterable[str], enabled: bool, iface=None) -> bool:
        raise NotImplementedError

    def isolate(self, layer, uids: Iterable[str], iface=None) -> bool:
        raise NotImplementedError

    def invert_visibility(
        self, layer, scoped_uids: Iterable[str] | None = None, iface=None
    ) -> bool:
        raise NotImplementedError

    def set_all_enabled(
        self, layer, enabled: bool, scoped_uids: Iterable[str] | None = None, iface=None
    ) -> bool:
        raise NotImplementedError

    def bulk_set_zoom_range(
        self,
        layer,
        uids: Iterable[str],
        min_zoom: int | None,
        max_zoom: int | None,
        offset: int = 0,
        iface=None,
    ) -> bool:
        return False

    def bulk_set_scale_range(
        self,
        layer,
        uids: Iterable[str],
        min_scale: float | None,
        max_scale: float | None,
        iface=None,
    ) -> bool:
        return False

    def bulk_set_opacity(self, layer, uids: Iterable[str], opacity: float, iface=None) -> bool:
        raise NotImplementedError

    def bulk_transform_color(
        self,
        layer,
        uids: Iterable[str],
        mode: str,
        target_color: QtGui.QColor | None = None,
        factor: int = 125,
        iface=None,
    ) -> bool:
        raise NotImplementedError

    def bulk_adjust_hsl(
        self,
        layer,
        uids: Iterable[str],
        hue_deg: float = 0.0,
        sat_delta: float = 0.0,
        light_delta: float = 0.0,
        opacity: float | None = None,
        iface=None,
    ) -> bool:
        raise NotImplementedError

    def match_inspected(
        self,
        layer,
        inspected_features: Sequence[InspectedFeature],
        current_zoom: int | None = None,
        current_scale: float | None = None,
    ) -> set[str]:
        return set()

    def bulk_scale_width(
        self,
        layer,
        uids: Iterable[str],
        factor: float | None = None,
        delta: float | None = None,
        iface=None,
    ) -> bool:
        return False

    def bulk_set_label_font(
        self,
        layer,
        uids: Iterable[str],
        family: str,
        named_style: str | None = None,
        clear_data_defined: bool = True,
        iface=None,
    ) -> bool:
        return False

    def bulk_scale_label_size(
        self,
        layer,
        uids: Iterable[str],
        factor: float,
        iface=None,
    ) -> bool:
        return False

    def bulk_apply_text_format(
        self,
        layer,
        uids: Iterable[str],
        source_format: QgsTextFormat | QgsPalLayerSettings,
        aspects: Iterable[str],
        clear_data_defined: bool = True,
        iface=None,
    ) -> bool:
        return False

    def bulk_set_label_html(self, layer, uids: Iterable[str], enabled: bool, iface=None) -> bool:
        return False

    def bulk_replace_filter(
        self,
        layer,
        uids: Iterable[str],
        find_text: str,
        replace_text: str,
        use_regex: bool = False,
        iface=None,
    ) -> bool:
        raise NotImplementedError

    def bulk_rename(
        self,
        layer,
        uids: Iterable[str],
        prefix: str = "",
        suffix: str = "",
        find_text: str = "",
        replace_text: str = "",
        iface=None,
    ) -> bool:
        raise NotImplementedError

    def bulk_set_sublayer(self, layer, uids: Iterable[str], sublayer_name: str, iface=None) -> bool:
        return False

    def bulk_duplicate(self, layer, uids: Iterable[str], iface=None) -> list[str]:
        raise NotImplementedError

    def bulk_delete(self, layer, uids: Iterable[str], iface=None) -> bool:
        raise NotImplementedError

    def move_rules(self, layer, uids: Iterable[str], direction: str, iface=None) -> list[str]:
        raise NotImplementedError

    def get_rule_symbol(self, layer, uid: str) -> QgsSymbol | None:
        return None

    def set_rule_symbol(self, layer, uid: str, symbol: QgsSymbol, iface=None) -> bool:
        return False

    def get_rule_text_format(self, layer, uid: str):
        return None

    def set_rule_text_format(self, layer, uid: str, text_format, iface=None) -> bool:
        return False

    def get_rule_label_settings(self, layer, uid: str) -> QgsPalLayerSettings | None:
        return None


class _BaseVectorTileAdapter(BaseRuleAdapter):
    """Shared implementation for QgsVectorTileBasicRenderer and QgsVectorTileBasicLabeling."""

    supports_hierarchy = False
    supports_sublayers = True
    uses_zoom_levels = True

    def _get_container(self, layer):
        raise NotImplementedError

    def _set_container(self, layer, container) -> None:
        raise NotImplementedError

    def _clone_style(self, style):
        raise NotImplementedError

    def _style_summary_and_icon(self, style) -> tuple[str, QtGui.QIcon | None]:
        raise NotImplementedError

    def _mutate_style_opacity(self, style, opacity: float) -> bool:
        raise NotImplementedError

    def _mutate_style_color(self, style, spec: dict[str, Any]) -> bool:
        raise NotImplementedError

    def _mutate_style_width(self, style, factor: float | None, delta: float | None) -> bool:
        return False

    @staticmethod
    def _preset_sig(style) -> str:
        geom = normalize_geometry_type(style.geometryType())
        return f"vt|{style.layerName()}|{geom}|{style.styleName()}|{style.filterExpression()}"

    def _parse_indices(self, uids: Iterable[str], total: int) -> list[int]:
        indices = []
        for u in uids:
            try:
                idx = int(u)
            except (TypeError, ValueError):
                continue
            if 0 <= idx < total:
                indices.append(idx)
        return sorted(set(indices))

    def _mutate_styles(
        self,
        layer,
        uids: Iterable[str] | None,
        mutator: Callable[[int, object], bool],
        iface=None,
    ) -> bool:
        container = self._get_container(layer)
        if container is None:
            return False
        cloned = container.clone()
        styles = list(cloned.styles())
        total = len(styles)
        target_indices = range(total) if uids is None else self._parse_indices(uids, total)
        changed = False
        for idx in target_indices:
            if mutator(idx, styles[idx]):
                cloned.setStyle(idx, styles[idx])
                changed = True
        if changed:
            self._set_container(layer, cloned)
            refresh_layer_ui(layer, iface)
        return changed

    def load_rules(
        self,
        layer,
        current_zoom: int | None = None,
        current_scale: float | None = None,
    ) -> list[RuleRecord]:
        container = self._get_container(layer)
        if container is None:
            return []
        records: list[RuleRecord] = []
        for idx, style in enumerate(container.styles()):
            geom_code = normalize_geometry_type(style.geometryType())
            summary, icon = self._style_summary_and_icon(style)
            active_view = None
            if current_zoom is not None:
                active_view = bool(style.isActive(int(current_zoom)))
            records.append(
                RuleRecord(
                    uid=str(idx),
                    parent_uid=None,
                    index=idx,
                    name=style.styleName() or f"Rule {idx + 1}",
                    sublayer=style.layerName() or "",
                    geometry_type=geom_code,
                    geometry_label=geometry_type_label(geom_code),
                    filter_expr=style.filterExpression() or "",
                    enabled=bool(style.isEnabled()),
                    min_zoom=int(style.minZoomLevel()),
                    max_zoom=int(style.maxZoomLevel()),
                    depth=0,
                    has_children=False,
                    is_active_at_view=active_view,
                    symbol_summary=summary,
                    preview_icon=icon,
                    preset_signature=self._preset_sig(style),
                )
            )
        return records

    def capture_snapshot(self, layer):
        container = self._get_container(layer)
        if container is None:
            return None
        return container.clone()

    def restore_snapshot(self, layer, snapshot, iface=None) -> None:
        if layer is None or snapshot is None:
            return
        self._set_container(layer, snapshot.clone())
        refresh_layer_ui(layer, iface)

    def set_enabled(self, layer, uids: Iterable[str], enabled: bool, iface=None) -> bool:
        def _mut(_idx, style):
            if bool(style.isEnabled()) == bool(enabled):
                return False
            style.setEnabled(bool(enabled))
            return True

        return self._mutate_styles(layer, uids, _mut, iface=iface)

    def isolate(self, layer, uids: Iterable[str], iface=None) -> bool:
        container = self._get_container(layer)
        if container is None:
            return False
        total = len(container.styles())
        keep = set(self._parse_indices(uids, total))

        def _mut(idx, style):
            want = idx in keep
            if bool(style.isEnabled()) == want:
                return False
            style.setEnabled(want)
            return True

        return self._mutate_styles(layer, None, _mut, iface=iface)

    def invert_visibility(
        self, layer, scoped_uids: Iterable[str] | None = None, iface=None
    ) -> bool:
        def _mut(_idx, style):
            style.setEnabled(not bool(style.isEnabled()))
            return True

        return self._mutate_styles(layer, scoped_uids, _mut, iface=iface)

    def set_all_enabled(
        self, layer, enabled: bool, scoped_uids: Iterable[str] | None = None, iface=None
    ) -> bool:
        def _mut(_idx, style):
            if bool(style.isEnabled()) == bool(enabled):
                return False
            style.setEnabled(bool(enabled))
            return True

        return self._mutate_styles(layer, scoped_uids, _mut, iface=iface)

    def bulk_set_zoom_range(
        self,
        layer,
        uids: Iterable[str],
        min_zoom: int | None,
        max_zoom: int | None,
        offset: int = 0,
        iface=None,
    ) -> bool:
        def _mut(_idx, style):
            changed = False
            if min_zoom is not None:
                val = int(min_zoom)
                if style.minZoomLevel() != val:
                    style.setMinZoomLevel(val)
                    changed = True
            elif offset != 0 and style.minZoomLevel() >= 0:
                val = max(0, min(24, style.minZoomLevel() + int(offset)))
                if val != style.minZoomLevel():
                    style.setMinZoomLevel(val)
                    changed = True

            if max_zoom is not None:
                val = int(max_zoom)
                if style.maxZoomLevel() != val:
                    style.setMaxZoomLevel(val)
                    changed = True
            elif offset != 0 and style.maxZoomLevel() >= 0:
                val = max(0, min(24, style.maxZoomLevel() + int(offset)))
                if val != style.maxZoomLevel():
                    style.setMaxZoomLevel(val)
                    changed = True
            return changed

        return self._mutate_styles(layer, uids, _mut, iface=iface)

    def bulk_set_opacity(self, layer, uids: Iterable[str], opacity: float, iface=None) -> bool:
        clamped = max(0.0, min(1.0, float(opacity)))
        return self._mutate_styles(
            layer, uids, lambda _idx, st: self._mutate_style_opacity(st, clamped), iface=iface
        )

    def bulk_transform_color(
        self,
        layer,
        uids: Iterable[str],
        mode: str,
        target_color: QtGui.QColor | None = None,
        factor: int = 125,
        iface=None,
    ) -> bool:
        spec = _color_spec_from_mode(mode, target_color=target_color, factor=factor)
        return self._mutate_styles(
            layer,
            uids,
            lambda _idx, st: self._mutate_style_color(st, spec),
            iface=iface,
        )

    def bulk_adjust_hsl(
        self,
        layer,
        uids: Iterable[str],
        hue_deg: float = 0.0,
        sat_delta: float = 0.0,
        light_delta: float = 0.0,
        opacity: float | None = None,
        iface=None,
    ) -> bool:
        clamped_op = max(0.0, min(1.0, float(opacity))) if opacity is not None else None
        spec = {
            "kind": "hsl",
            "hue_deg": float(hue_deg),
            "sat_delta": float(sat_delta),
            "light_delta": float(light_delta),
        }

        def _mut(_idx, st):
            changed = False
            if hue_deg != 0.0 or sat_delta != 0.0 or light_delta != 0.0:
                changed |= self._mutate_style_color(st, spec)
            if clamped_op is not None:
                changed |= self._mutate_style_opacity(st, clamped_op)
            return changed

        return self._mutate_styles(layer, uids, _mut, iface=iface)

    def match_inspected(
        self,
        layer,
        inspected_features: Sequence[InspectedFeature],
        current_zoom: int | None = None,
        current_scale: float | None = None,
    ) -> set[str]:
        container = self._get_container(layer)
        if container is None or not inspected_features:
            return set()
        matched: set[str] = set()
        known_geoms = {0, 1, 2}
        for idx, style in enumerate(container.styles()):
            st_layer = style.layerName() or ""
            st_geom = normalize_geometry_type(style.geometryType())
            min_z = int(style.minZoomLevel())
            max_z = int(style.maxZoomLevel())
            if current_zoom is not None:
                if min_z >= 0 and current_zoom < min_z:
                    continue
                if max_z >= 0 and current_zoom > max_z:
                    continue
            for feat in inspected_features:
                if st_layer and feat.sublayer and st_layer != feat.sublayer:
                    continue
                if st_layer and not feat.sublayer:
                    continue
                if st_geom in known_geoms and feat.geometry_type in known_geoms:
                    if st_geom != feat.geometry_type:
                        continue
                if _evaluate_filter(style.filterExpression(), feat, layer):
                    matched.add(str(idx))
                    break
        return matched

    def bulk_scale_width(
        self,
        layer,
        uids: Iterable[str],
        factor: float | None = None,
        delta: float | None = None,
        iface=None,
    ) -> bool:
        return self._mutate_styles(
            layer,
            uids,
            lambda _idx, st: self._mutate_style_width(st, factor, delta),
            iface=iface,
        )

    def bulk_replace_filter(
        self,
        layer,
        uids: Iterable[str],
        find_text: str,
        replace_text: str,
        use_regex: bool = False,
        iface=None,
    ) -> bool:
        if not find_text:
            return False

        def _mut(_idx, style):
            old = style.filterExpression() or ""
            new = _replace_text(old, find_text, replace_text, use_regex)
            if new == old:
                return False
            style.setFilterExpression(new)
            return True

        return self._mutate_styles(layer, uids, _mut, iface=iface)

    def bulk_rename(
        self,
        layer,
        uids: Iterable[str],
        prefix: str = "",
        suffix: str = "",
        find_text: str = "",
        replace_text: str = "",
        iface=None,
    ) -> bool:
        def _mut(_idx, style):
            old = style.styleName() or ""
            new = _rename_text(old, prefix, suffix, find_text, replace_text)
            if new == old:
                return False
            style.setStyleName(new)
            return True

        return self._mutate_styles(layer, uids, _mut, iface=iface)

    def bulk_set_sublayer(self, layer, uids: Iterable[str], sublayer_name: str, iface=None) -> bool:
        def _mut(_idx, style):
            if (style.layerName() or "") == sublayer_name:
                return False
            style.setLayerName(sublayer_name)
            return True

        return self._mutate_styles(layer, uids, _mut, iface=iface)

    def bulk_duplicate(self, layer, uids: Iterable[str], iface=None) -> list[str]:
        container = self._get_container(layer)
        if container is None:
            return []
        cloned = container.clone()
        styles = list(cloned.styles())
        sel = set(self._parse_indices(uids, len(styles)))
        if not sel:
            return []
        new_styles = []
        new_uids: list[str] = []
        for idx, st in enumerate(styles):
            new_styles.append(st)
            if idx in sel:
                dup = self._clone_style(st)
                base_name = dup.styleName() or f"Rule {idx + 1}"
                dup.setStyleName(f"{base_name} (copy)")
                new_styles.append(dup)
                new_uids.append(str(len(new_styles) - 1))
        cloned.setStyles(new_styles)
        self._set_container(layer, cloned)
        refresh_layer_ui(layer, iface)
        return new_uids

    def bulk_delete(self, layer, uids: Iterable[str], iface=None) -> bool:
        container = self._get_container(layer)
        if container is None:
            return False
        cloned = container.clone()
        styles = list(cloned.styles())
        sel = set(self._parse_indices(uids, len(styles)))
        if not sel:
            return False
        remaining = [st for idx, st in enumerate(styles) if idx not in sel]
        cloned.setStyles(remaining)
        self._set_container(layer, cloned)
        refresh_layer_ui(layer, iface)
        return True

    def move_rules(self, layer, uids: Iterable[str], direction: str, iface=None) -> list[str]:
        container = self._get_container(layer)
        if container is None:
            return []
        cloned = container.clone()
        styles = list(cloned.styles())
        sel = self._parse_indices(uids, len(styles))
        order, new_sel = _reorder_indices(len(styles), sel, direction)
        if order == list(range(len(styles))):
            return [str(i) for i in sel]
        cloned.setStyles([styles[i] for i in order])
        self._set_container(layer, cloned)
        refresh_layer_ui(layer, iface)
        return [str(i) for i in new_sel]


class VectorTileSymbologyAdapter(_BaseVectorTileAdapter):
    """Adapter for QgsVectorTileBasicRenderer symbology rules."""

    mode_id = "vt_symbology"
    mode_label = "Tile Symbology"
    supports_width_edit = True

    def is_supported(self, layer) -> bool:
        return is_vector_tile_layer(layer) and isinstance(
            layer.renderer(), QgsVectorTileBasicRenderer
        )

    def _get_container(self, layer):
        if not self.is_supported(layer):
            return None
        return layer.renderer()

    def _set_container(self, layer, container) -> None:
        layer.setRenderer(container)

    def _clone_style(self, style):
        # Style class is copied by value in PyQGIS; clone symbol explicitly to isolate ownership.
        from qgis.core import QgsVectorTileBasicRendererStyle

        copy = QgsVectorTileBasicRendererStyle(style)
        if style.symbol() is not None:
            copy.setSymbol(style.symbol().clone())
        return copy

    def _style_summary_and_icon(self, style) -> tuple[str, QtGui.QIcon | None]:
        sym = style.symbol()
        return _symbol_summary(sym), _symbol_icon(sym)

    def _mutate_style_opacity(self, style, opacity: float) -> bool:
        sym = style.symbol()
        if sym is None:
            return False
        cloned_sym = sym.clone()
        cloned_sym.setOpacity(opacity)
        style.setSymbol(cloned_sym)
        return True

    def _mutate_style_color(self, style, spec: dict[str, Any]) -> bool:
        sym = style.symbol()
        if sym is None:
            return False
        cloned_sym = sym.clone()
        if not _mutate_symbol_colors(cloned_sym, spec):
            return False
        style.setSymbol(cloned_sym)
        return True

    def _mutate_style_width(self, style, factor: float | None, delta: float | None) -> bool:
        sym = style.symbol()
        if sym is None:
            return False
        cloned_sym = sym.clone()
        _mutate_symbol_width(cloned_sym, factor, delta)
        style.setSymbol(cloned_sym)
        return True

    def get_rule_symbol(self, layer, uid: str) -> QgsSymbol | None:
        container = self._get_container(layer)
        if container is None:
            return None
        styles = list(container.styles())
        indices = self._parse_indices([uid], len(styles))
        if not indices:
            return None
        sym = styles[indices[0]].symbol()
        return sym.clone() if sym is not None else None

    def set_rule_symbol(self, layer, uid: str, symbol: QgsSymbol, iface=None) -> bool:
        if symbol is None:
            return False

        def _mut(_idx, style):
            style.setSymbol(symbol.clone())
            return True

        return self._mutate_styles(layer, [uid], _mut, iface=iface)


def _mutate_label_opacity(settings: QgsPalLayerSettings, opacity: float) -> QgsPalLayerSettings:
    """Return a copy of *settings* with text format opacity set to *opacity*."""
    out = QgsPalLayerSettings(settings)
    fmt = out.format()
    fmt.setOpacity(opacity)
    out.setFormat(fmt)
    return out


def _mutate_label_color(
    settings: QgsPalLayerSettings, spec: dict[str, Any]
) -> QgsPalLayerSettings | None:
    """Return a copy of *settings* with text/buffer colors and overrides transformed."""
    color_fn = _color_fn_from_spec(spec)
    if color_fn is None:
        return None
    out = QgsPalLayerSettings(settings)
    fmt = out.format()
    fmt.setColor(color_fn(fmt.color()))
    if spec.get("kind") != "set":
        buf = fmt.buffer()
        if buf.enabled():
            buf.setColor(color_fn(buf.color()))
            fmt.setBuffer(buf)

    color_props = (
        (QgsPalLayerSettings.Property.Color,)
        if spec.get("kind") == "set"
        else _PAL_COLOR_PROPERTIES
    )
    fddp = fmt.dataDefinedProperties()
    if _transform_property_collection(fddp, color_props, spec):
        fmt.setDataDefinedProperties(fddp)
    out.setFormat(fmt)

    sddp = out.dataDefinedProperties()
    if _transform_property_collection(sddp, color_props, spec):
        out.setDataDefinedProperties(sddp)
    return out


def _mutate_label_buffer(
    settings: QgsPalLayerSettings, enabled: bool
) -> tuple[QgsPalLayerSettings, bool]:
    """Return (updated_settings, changed) after toggling text buffer visibility."""
    out = QgsPalLayerSettings(settings)
    fmt = out.format()
    buf = fmt.buffer()
    if bool(buf.enabled()) == bool(enabled):
        return out, False
    buf.setEnabled(bool(enabled))
    fmt.setBuffer(buf)
    out.setFormat(fmt)
    return out, True


def _mutate_label_html(
    settings: QgsPalLayerSettings, enabled: bool
) -> tuple[QgsPalLayerSettings, bool]:
    """Return (updated_settings, changed) after toggling Allow HTML formatting."""
    out = QgsPalLayerSettings(settings)
    fmt = out.format()
    if bool(fmt.allowHtmlFormatting()) == bool(enabled):
        return out, False
    fmt.setAllowHtmlFormatting(bool(enabled))
    out.setFormat(fmt)
    return out, True


def _clear_ddp_keys(ddp: QgsPropertyCollection, keys: Iterable[Any]) -> bool:
    """Clear active properties matching *keys* in *ddp*."""
    changed = False
    for key in keys:
        if ddp.isActive(key):
            ddp.setProperty(key, QgsProperty())
            changed = True
    return changed


def _mutate_label_font(
    settings: QgsPalLayerSettings,
    family: str,
    named_style: str | None = None,
    clear_data_defined: bool = True,
) -> tuple[QgsPalLayerSettings, bool]:
    """Return (updated_settings, changed) after setting label font family/style."""
    target_family = (family or "").strip()
    out = QgsPalLayerSettings(settings)
    if not target_family:
        return out, False

    fmt = out.format()
    old_font = fmt.font()
    old_family = old_font.family()
    old_families = list(fmt.families()) if hasattr(fmt, "families") else [old_family]
    old_style = fmt.namedStyle()

    new_font = QtGui.QFont(old_font)
    new_font.setFamily(target_family)
    if named_style is not None:
        new_style = named_style
        new_font.setStyleName(named_style)
    elif old_style and old_style not in font_styles(target_family):
        new_style = ""
        new_font.setStyleName("")
    else:
        new_style = old_style

    fmt.setFont(new_font)
    if hasattr(fmt, "setFamilies"):
        fmt.setFamilies([target_family])
    fmt.setNamedStyle(new_style)

    ddp_changed = False
    if clear_data_defined:
        keys = (
            (QgsPalLayerSettings.Property.Family, QgsPalLayerSettings.Property.FontStyle)
            if named_style is not None
            else (QgsPalLayerSettings.Property.Family,)
        )
        fddp = fmt.dataDefinedProperties()
        if _clear_ddp_keys(fddp, keys):
            fmt.setDataDefinedProperties(fddp)
            ddp_changed = True
        sddp = out.dataDefinedProperties()
        if _clear_ddp_keys(sddp, keys):
            out.setDataDefinedProperties(sddp)
            ddp_changed = True

    out.setFormat(fmt)
    changed = (
        old_family != target_family
        or old_families != [target_family]
        or old_style != new_style
        or ddp_changed
    )
    return out, changed


def _scale_ddp_numeric_property(ddp: QgsPropertyCollection, key: Any, factor: float) -> bool:
    """Scale an active numeric Expression/Field property in *ddp* by *factor*."""
    if not ddp.isActive(key):
        return False
    prop = ddp.property(key)
    if prop.propertyType() not in (QgsProperty.Type.Expression, QgsProperty.Type.Field):
        return False
    orig_expr = prop.asExpression()
    if not orig_expr:
        return False
    ddp.setProperty(
        key,
        QgsProperty.fromExpression(
            f"if(({orig_expr}) is null, null, ({orig_expr}) * {factor:.4f})"
        ),
    )
    return True


def _mutate_label_size(
    settings: QgsPalLayerSettings, factor: float
) -> tuple[QgsPalLayerSettings, bool]:
    """Return (updated_settings, changed) after scaling label font size by *factor*."""
    scale = float(factor)
    out = QgsPalLayerSettings(settings)
    if scale <= 0.0 or scale == 1.0:
        return out, False

    fmt = out.format()
    old_size = float(fmt.size())
    new_size = max(0.1, round(old_size * scale, 3))
    fmt.setSize(new_size)
    changed = abs(new_size - old_size) > 1e-6

    size_key = QgsPalLayerSettings.Property.Size
    fddp = fmt.dataDefinedProperties()
    if _scale_ddp_numeric_property(fddp, size_key, scale):
        fmt.setDataDefinedProperties(fddp)
        changed = True
    sddp = out.dataDefinedProperties()
    if _scale_ddp_numeric_property(sddp, size_key, scale):
        out.setDataDefinedProperties(sddp)
        changed = True

    out.setFormat(fmt)
    return out, changed


def _pal_settings_xml(settings: QgsPalLayerSettings) -> str:
    """Serialize *settings* to XML for accurate no-op equality detection."""
    doc = QtXml.QDomDocument()
    elem = settings.writeXml(doc, QgsReadWriteContext())
    doc.appendChild(elem)
    return doc.toString()


def _mutate_label_text_format(
    settings: QgsPalLayerSettings,
    source: QgsTextFormat | QgsPalLayerSettings,
    aspects: Iterable[str],
    clear_data_defined: bool = True,
) -> tuple[QgsPalLayerSettings, bool]:
    """Copy selected aspects (text format and/or label placement/field) from *source*."""
    chosen = [a for a in _TEXT_FORMAT_ASPECT_PROPERTIES if a in set(aspects)]
    if not chosen:
        return QgsPalLayerSettings(settings), False

    if isinstance(source, QgsPalLayerSettings):
        src_settings: QgsPalLayerSettings | None = source
        source_format = src_settings.format()
        src_sddp = src_settings.dataDefinedProperties()
    else:
        src_settings = None
        source_format = source
        src_sddp = None

    if "placement" in chosen and src_settings is not None:
        out = QgsPalLayerSettings(src_settings)
        out.layerType = settings.layerType
        out.scaleVisibility = settings.scaleVisibility
        out.minimumScale = settings.minimumScale
        out.maximumScale = settings.maximumScale
        out.setFormat(QgsTextFormat(settings.format()))
        out.setDataDefinedProperties(QgsPropertyCollection(settings.dataDefinedProperties()))
        if "field" not in chosen:
            out.fieldName = settings.fieldName
            out.isExpression = settings.isExpression
            out.drawLabels = settings.drawLabels
            out.formatNumbers = settings.formatNumbers
            out.decimals = settings.decimals
            out.plusSign = settings.plusSign
            out.substitutions = settings.substitutions
            out.useSubstitutions = settings.useSubstitutions
    else:
        out = QgsPalLayerSettings(settings)
        if "field" in chosen and src_settings is not None:
            out.fieldName = src_settings.fieldName
            out.isExpression = src_settings.isExpression
            out.formatNumbers = src_settings.formatNumbers
            out.decimals = src_settings.decimals
            out.plusSign = src_settings.plusSign
            out.substitutions = src_settings.substitutions
            out.useSubstitutions = src_settings.useSubstitutions

    fmt = QgsTextFormat(out.format())
    apply_size = "size" in chosen

    if "font" in chosen:
        dst_font_prev = fmt.font()
        new_font = QtGui.QFont(source_format.font())
        if not apply_size:
            if dst_font_prev.pointSizeF() > 0:
                new_font.setPointSizeF(dst_font_prev.pointSizeF())
            elif dst_font_prev.pixelSize() > 0:
                new_font.setPixelSize(dst_font_prev.pixelSize())
        fmt.setFont(new_font)
        if hasattr(fmt, "setFamilies") and hasattr(source_format, "families"):
            fmt.setFamilies(source_format.families())
        fmt.setNamedStyle(source_format.namedStyle())
        fmt.setForcedBold(source_format.forcedBold())
        fmt.setForcedItalic(source_format.forcedItalic())
        fmt.setCapitalization(source_format.capitalization())
        fmt.setStretchFactor(source_format.stretchFactor())
        fmt.setOrientation(source_format.orientation())
        fmt.setLineHeight(source_format.lineHeight())
        fmt.setLineHeightUnit(source_format.lineHeightUnit())
        fmt.setTabStopDistance(source_format.tabStopDistance())
        fmt.setTabStopDistanceUnit(source_format.tabStopDistanceUnit())
        fmt.setTabStopDistanceMapUnitScale(source_format.tabStopDistanceMapUnitScale())
        fmt.setTabPositions(source_format.tabPositions())

    if apply_size:
        fmt.setSize(source_format.size())
        fmt.setSizeUnit(source_format.sizeUnit())
        fmt.setSizeMapUnitScale(source_format.sizeMapUnitScale())
        src_font = source_format.font()
        cur_font = QtGui.QFont(fmt.font())
        if src_font.pointSizeF() > 0:
            cur_font.setPointSizeF(src_font.pointSizeF())
            fmt.setFont(cur_font)
        elif src_font.pixelSize() > 0:
            cur_font.setPixelSize(src_font.pixelSize())
            fmt.setFont(cur_font)

    if "color" in chosen:
        fmt.setColor(source_format.color())
        fmt.setOpacity(source_format.opacity())
        fmt.setBlendMode(source_format.blendMode())

    if "buffer" in chosen:
        fmt.setBuffer(source_format.buffer())

    if "effects" in chosen:
        fmt.setShadow(source_format.shadow())
        fmt.setBackground(source_format.background())
        fmt.setMask(source_format.mask())

    if "html" in chosen:
        fmt.setAllowHtmlFormatting(source_format.allowHtmlFormatting())

    src_fddp = source_format.dataDefinedProperties()
    fddp = fmt.dataDefinedProperties()
    sddp = out.dataDefinedProperties()
    for aspect in chosen:
        keys = _TEXT_FORMAT_ASPECT_PROPERTIES[aspect]
        for key in keys:
            if src_fddp.isActive(key):
                fddp.setProperty(key, QgsProperty(src_fddp.property(key)))
            elif clear_data_defined and fddp.isActive(key):
                fddp.setProperty(key, QgsProperty())

            if src_sddp is not None and src_sddp.isActive(key):
                sddp.setProperty(key, QgsProperty(src_sddp.property(key)))
            elif clear_data_defined and sddp.isActive(key):
                sddp.setProperty(key, QgsProperty())
    fmt.setDataDefinedProperties(fddp)
    out.setDataDefinedProperties(sddp)
    out.setFormat(fmt)

    changed = _pal_settings_xml(out) != _pal_settings_xml(settings)
    return out, changed


class _LabelingBulkMixin:
    """Shared bulk-edit operations for adapters managing QgsPalLayerSettings rules."""

    def _mutate_label_settings(self, layer, uids: Iterable[str], mutator, iface=None) -> bool:
        raise NotImplementedError

    def bulk_set_label_buffer(self, layer, uids: Iterable[str], enabled: bool, iface=None) -> bool:
        """Toggle text buffer on selected labeling rules."""
        return self._mutate_label_settings(
            layer, uids, lambda s: _mutate_label_buffer(s, enabled), iface=iface
        )

    def bulk_set_label_html(self, layer, uids: Iterable[str], enabled: bool, iface=None) -> bool:
        """Toggle Allow HTML formatting on selected labeling rules."""
        return self._mutate_label_settings(
            layer, uids, lambda s: _mutate_label_html(s, enabled), iface=iface
        )

    def bulk_set_label_font(
        self,
        layer,
        uids: Iterable[str],
        family: str,
        named_style: str | None = None,
        clear_data_defined: bool = True,
        iface=None,
    ) -> bool:
        """Apply *family* (and optional style) while keeping each rule's size and color."""
        return self._mutate_label_settings(
            layer,
            uids,
            lambda s: _mutate_label_font(
                s, family, named_style=named_style, clear_data_defined=clear_data_defined
            ),
            iface=iface,
        )

    def bulk_scale_label_size(
        self,
        layer,
        uids: Iterable[str],
        factor: float,
        iface=None,
    ) -> bool:
        """Scale label font size by *factor* across selected rules."""
        return self._mutate_label_settings(
            layer, uids, lambda s: _mutate_label_size(s, factor), iface=iface
        )

    def bulk_apply_text_format(
        self,
        layer,
        uids: Iterable[str],
        source_format: QgsTextFormat | QgsPalLayerSettings,
        aspects: Iterable[str],
        clear_data_defined: bool = True,
        iface=None,
    ) -> bool:
        """Apply selected style/label aspects from *source_format* across rules."""
        if source_format is None:
            return False
        aspect_tuple = tuple(aspects)
        return self._mutate_label_settings(
            layer,
            uids,
            lambda s: _mutate_label_text_format(
                s, source_format, aspect_tuple, clear_data_defined=clear_data_defined
            ),
            iface=iface,
        )


class VectorTileLabelingAdapter(_LabelingBulkMixin, _BaseVectorTileAdapter):
    """Adapter for QgsVectorTileBasicLabeling rules."""

    mode_id = "vt_labeling"
    mode_label = "Tile Labels"
    supports_width_edit = False
    supports_label_buffer = True
    is_labeling = True

    def is_supported(self, layer) -> bool:
        return is_vector_tile_layer(layer) and isinstance(
            layer.labeling(), QgsVectorTileBasicLabeling
        )

    def _get_container(self, layer):
        if not self.is_supported(layer):
            return None
        return layer.labeling()

    def _set_container(self, layer, container) -> None:
        layer.setLabeling(container)

    def _clone_style(self, style):
        from qgis.core import QgsVectorTileBasicLabelingStyle

        return QgsVectorTileBasicLabelingStyle(style)

    def _style_summary_and_icon(self, style) -> tuple[str, QtGui.QIcon | None]:
        settings = style.labelSettings()
        return _label_summary(settings), _label_icon(settings)

    def _mutate_style_opacity(self, style, opacity: float) -> bool:
        style.setLabelSettings(_mutate_label_opacity(style.labelSettings(), opacity))
        return True

    def _mutate_style_color(self, style, spec: dict[str, Any]) -> bool:
        updated = _mutate_label_color(style.labelSettings(), spec)
        if updated is None:
            return False
        style.setLabelSettings(updated)
        return True

    def _mutate_label_settings(self, layer, uids: Iterable[str], mutator, iface=None) -> bool:
        def _mut(_idx, style):
            updated, changed = mutator(style.labelSettings())
            if not changed:
                return False
            style.setLabelSettings(updated)
            return True

        return self._mutate_styles(layer, uids, _mut, iface=iface)

    def get_rule_label_settings(self, layer, uid: str) -> QgsPalLayerSettings | None:
        container = self._get_container(layer)
        if container is None:
            return None
        styles = list(container.styles())
        indices = self._parse_indices([uid], len(styles))
        if not indices:
            return None
        return QgsPalLayerSettings(styles[indices[0]].labelSettings())

    def get_rule_text_format(self, layer, uid: str):
        container = self._get_container(layer)
        if container is None:
            return None
        styles = list(container.styles())
        indices = self._parse_indices([uid], len(styles))
        if not indices:
            return None
        return QgsTextFormat(styles[indices[0]].labelSettings().format())

    def set_rule_text_format(self, layer, uid: str, text_format, iface=None) -> bool:
        if text_format is None:
            return False

        def _mut(_idx, style):
            settings = style.labelSettings()
            settings.setFormat(text_format)
            style.setLabelSettings(settings)
            return True

        return self._mutate_styles(layer, [uid], _mut, iface=iface)


class _BaseRuleBasedVectorAdapter(BaseRuleAdapter):
    """Shared hierarchical rule tree adapter for vector symbology and labeling."""

    supports_hierarchy = True
    supports_sublayers = False
    uses_zoom_levels = False

    def _get_container(self, layer):
        raise NotImplementedError

    def _set_container(self, layer, container) -> None:
        raise NotImplementedError

    @staticmethod
    def _rule_name(rule) -> str:
        raise NotImplementedError

    @staticmethod
    def _set_rule_name(rule, name: str) -> None:
        raise NotImplementedError

    @staticmethod
    def _is_scale_ok(rule, scale: float) -> bool:
        if hasattr(rule, "isScaleOK"):
            return bool(rule.isScaleOK(scale))
        min_s = float(rule.minimumScale())
        max_s = float(rule.maximumScale())
        return (min_s <= 0.0 or scale <= min_s) and (max_s <= 0.0 or scale >= max_s)

    @classmethod
    def _ensure_rule_keys(cls, root) -> None:
        """Ensure every rule node in *root* has a non-empty ruleKey."""
        import uuid

        for child in root.children():
            if not child.ruleKey():
                child.setRuleKey(f"{{{uuid.uuid4()}}}")
            cls._ensure_rule_keys(child)

    @classmethod
    def _assign_fresh_keys(cls, rule) -> None:
        """Assign fresh UUID keys to *rule* and all of its descendants."""
        import uuid

        rule.setRuleKey(f"{{{uuid.uuid4()}}}")
        for child in rule.children():
            cls._assign_fresh_keys(child)

    @classmethod
    def _clone_rule_preserving_keys(cls, rule):
        """Clone *rule* and preserve ruleKey() values recursively on the subtree."""
        orig_keys = [rule.ruleKey()] + [d.ruleKey() for d in cls._iter_descendants(rule)]
        cloned = rule.clone()
        cloned_nodes = [cloned] + list(cls._iter_descendants(cloned))
        for node, key in zip(cloned_nodes, orig_keys):
            if key:
                node.setRuleKey(key)
        return cloned

    @classmethod
    def _iter_descendants(cls, rule):
        for child in rule.children():
            yield child
            yield from cls._iter_descendants(child)

    @classmethod
    def _iter_rules(cls, root, parent_uid=None, depth=0):
        for idx, child in enumerate(root.children()):
            key = child.ruleKey()
            yield child, key, parent_uid, idx, depth
            yield from cls._iter_rules(child, key, depth + 1)

    def _build_record(
        self,
        layer,
        rule,
        key: str,
        parent_uid: str | None,
        idx: int,
        depth: int,
        current_scale: float | None,
    ) -> RuleRecord:
        raise NotImplementedError

    def load_rules(
        self,
        layer,
        current_zoom: int | None = None,
        current_scale: float | None = None,
    ) -> list[RuleRecord]:
        container = self._get_container(layer)
        if container is None:
            return []
        root = container.rootRule()
        self._ensure_rule_keys(root)
        return [
            self._build_record(layer, rule, key, parent_uid, idx, depth, current_scale)
            for rule, key, parent_uid, idx, depth in self._iter_rules(root)
        ]

    def capture_snapshot(self, layer):
        container = self._get_container(layer)
        if container is None:
            return None
        return container.clone()

    def restore_snapshot(self, layer, snapshot, iface=None) -> None:
        if layer is None or snapshot is None:
            return
        self._set_container(layer, snapshot.clone())
        refresh_layer_ui(layer, iface)

    def _mutate_container(
        self,
        layer,
        mutator: Callable[[Any], bool],
        iface=None,
    ) -> bool:
        container = self._get_container(layer)
        if container is None:
            return False
        cloned = container.clone()
        root = cloned.rootRule()
        self._ensure_rule_keys(root)
        if not mutator(root):
            return False
        self._set_container(layer, cloned)
        refresh_layer_ui(layer, iface)
        return True

    def set_enabled(self, layer, uids: Iterable[str], enabled: bool, iface=None) -> bool:
        target = set(uids)

        def _mut(root):
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                if key not in target:
                    continue
                if bool(rule.active()) != bool(enabled):
                    rule.setActive(bool(enabled))
                    changed = True
                if enabled:
                    parent = rule.parent()
                    while parent is not None and parent.parent() is not None:
                        if not parent.active():
                            parent.setActive(True)
                            changed = True
                        parent = parent.parent()
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def isolate(self, layer, uids: Iterable[str], iface=None) -> bool:
        target = set(uids)

        def _mut(root):
            keep_active = set()
            rule_map: dict[str, Any] = {}
            for rule, key, *_ in self._iter_rules(root):
                rule_map[key] = rule
            for key in target:
                rule = rule_map.get(key)
                if rule is None:
                    continue
                keep_active.add(key)
                parent = rule.parent()
                while parent is not None and parent.parent() is not None:
                    keep_active.add(parent.ruleKey())
                    parent = parent.parent()

            changed = False
            for key, rule in rule_map.items():
                want = key in keep_active
                if bool(rule.active()) != want:
                    rule.setActive(want)
                    changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def invert_visibility(
        self, layer, scoped_uids: Iterable[str] | None = None, iface=None
    ) -> bool:
        scope = set(scoped_uids) if scoped_uids is not None else None

        def _mut(root):
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                if scope is None or key in scope:
                    rule.setActive(not bool(rule.active()))
                    changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def set_all_enabled(
        self, layer, enabled: bool, scoped_uids: Iterable[str] | None = None, iface=None
    ) -> bool:
        scope = set(scoped_uids) if scoped_uids is not None else None

        def _mut(root):
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                if (scope is None or key in scope) and bool(rule.active()) != bool(enabled):
                    rule.setActive(bool(enabled))
                    changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def bulk_set_scale_range(
        self,
        layer,
        uids: Iterable[str],
        min_scale: float | None,
        max_scale: float | None,
        iface=None,
    ) -> bool:
        target = set(uids)

        def _mut(root):
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                if key not in target:
                    continue
                if min_scale is not None and rule.minimumScale() != float(min_scale):
                    rule.setMinimumScale(float(min_scale))
                    changed = True
                if max_scale is not None and rule.maximumScale() != float(max_scale):
                    rule.setMaximumScale(float(max_scale))
                    changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def match_inspected(
        self,
        layer,
        inspected_features: Sequence[InspectedFeature],
        current_zoom: int | None = None,
        current_scale: float | None = None,
    ) -> set[str]:
        container = self._get_container(layer)
        if container is None or not inspected_features:
            return set()
        root = container.rootRule()
        self._ensure_rule_keys(root)
        matched: set[str] = set()

        def _walk_for_feature(parent_rule, feat: InspectedFeature) -> bool:
            any_sibling_matched = False
            for child in parent_rule.children():
                if current_scale is not None and current_scale > 0:
                    if not self._is_scale_ok(child, float(current_scale)):
                        continue
                if child.isElse():
                    if any_sibling_matched:
                        continue
                    ok = True
                else:
                    ok = _evaluate_filter(child.filterExpression(), feat, layer)
                if ok:
                    any_sibling_matched = True
                    matched.add(child.ruleKey())
                    _walk_for_feature(child, feat)
            return any_sibling_matched

        for feat in inspected_features:
            _walk_for_feature(root, feat)
        return matched

    def bulk_replace_filter(
        self,
        layer,
        uids: Iterable[str],
        find_text: str,
        replace_text: str,
        use_regex: bool = False,
        iface=None,
    ) -> bool:
        if not find_text:
            return False
        target = set(uids)

        def _mut(root):
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                if key not in target or rule.isElse():
                    continue
                old = rule.filterExpression() or ""
                new = _replace_text(old, find_text, replace_text, use_regex)
                if new != old:
                    rule.setFilterExpression(new)
                    changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def bulk_rename(
        self,
        layer,
        uids: Iterable[str],
        prefix: str = "",
        suffix: str = "",
        find_text: str = "",
        replace_text: str = "",
        iface=None,
    ) -> bool:
        target = set(uids)

        def _mut(root):
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                if key not in target:
                    continue
                old = (
                    self._rule_name(rule)
                    if hasattr(rule, "label") and not rule.label()
                    else (rule.label() if hasattr(rule, "label") else (rule.description() or ""))
                )
                new = _rename_text(old, prefix, suffix, find_text, replace_text)
                if new != old:
                    self._set_rule_name(rule, new)
                    changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def bulk_duplicate(self, layer, uids: Iterable[str], iface=None) -> list[str]:
        target = set(uids)
        new_keys: list[str] = []

        def _mut(root):
            changed = False

            def _walk(parent_rule):
                nonlocal changed
                children = list(parent_rule.children())
                offset = 0
                for idx, child in enumerate(children):
                    _walk(child)
                    if child.ruleKey() in target:
                        dup = child.clone()
                        self._assign_fresh_keys(dup)
                        dup_key = dup.ruleKey()
                        self._set_rule_name(dup, f"{self._rule_name(child)} (copy)")
                        parent_rule.insertChild(idx + 1 + offset, dup)
                        offset += 1
                        new_keys.append(dup_key)
                        changed = True

            _walk(root)
            return changed

        self._mutate_container(layer, _mut, iface=iface)
        return new_keys

    def bulk_delete(self, layer, uids: Iterable[str], iface=None) -> bool:
        target = set(uids)

        def _mut(root):
            changed = False

            def _walk(parent_rule):
                nonlocal changed
                for idx in range(len(parent_rule.children()) - 1, -1, -1):
                    child = parent_rule.children()[idx]
                    if child.ruleKey() in target:
                        parent_rule.removeChildAt(idx)
                        changed = True
                    else:
                        _walk(child)

            _walk(root)
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def move_rules(self, layer, uids: Iterable[str], direction: str, iface=None) -> list[str]:
        target = set(uids)

        def _mut(root):
            changed = False

            def _walk(parent_rule):
                nonlocal changed
                children = list(parent_rule.children())
                for child in children:
                    _walk(child)
                sel_indices = [i for i, c in enumerate(children) if c.ruleKey() in target]
                if not sel_indices:
                    return
                order, _ = _reorder_indices(len(children), sel_indices, direction)
                if order == list(range(len(children))):
                    return
                if hasattr(parent_rule, "takeChildAt"):
                    taken = []
                    while parent_rule.children():
                        taken.append(parent_rule.takeChildAt(0))
                else:
                    taken = [self._clone_rule_preserving_keys(c) for c in children]
                    while parent_rule.children():
                        parent_rule.removeChildAt(0)
                for pos in order:
                    parent_rule.appendChild(taken[pos])
                changed = True

            _walk(root)
            return changed

        ok = self._mutate_container(layer, _mut, iface=iface)
        return list(target) if ok else []


class RuleBasedVectorAdapter(_BaseRuleBasedVectorAdapter):
    """Adapter for hierarchical QgsRuleBasedRenderer on vector layers."""

    mode_id = "vector_rules"
    mode_label = "Rule-Based Symbology"
    supports_width_edit = True

    def is_supported(self, layer) -> bool:
        return is_vector_layer(layer) and isinstance(layer.renderer(), QgsRuleBasedRenderer)

    def _get_container(self, layer):
        if not self.is_supported(layer):
            return None
        return layer.renderer()

    def _set_container(self, layer, container) -> None:
        layer.setRenderer(container)

    @staticmethod
    def _rule_name(rule: QgsRuleBasedRenderer.Rule) -> str:
        if rule.label():
            return rule.label()
        if rule.description():
            return rule.description()
        if rule.isElse():
            return "ELSE"
        return rule.filterExpression() or "Rule"

    @staticmethod
    def _set_rule_name(rule: QgsRuleBasedRenderer.Rule, name: str) -> None:
        rule.setLabel(name)

    def _build_record(
        self,
        _layer,
        rule: QgsRuleBasedRenderer.Rule,
        key: str,
        parent_uid: str | None,
        idx: int,
        depth: int,
        current_scale: float | None,
    ) -> RuleRecord:
        sym = rule.symbol()
        geom_code = normalize_geometry_type(sym.type()) if sym is not None else -1
        active_view = None
        if current_scale is not None and current_scale > 0:
            active_view = bool(rule.active() and self._is_scale_ok(rule, float(current_scale)))
        name = self._rule_name(rule)
        return RuleRecord(
            uid=key,
            parent_uid=parent_uid,
            index=idx,
            name=name,
            sublayer="",
            geometry_type=geom_code,
            geometry_label=(geometry_type_label(geom_code) if sym is not None else "Group"),
            filter_expr="ELSE" if rule.isElse() else (rule.filterExpression() or ""),
            enabled=bool(rule.active()),
            min_scale=float(rule.minimumScale()),
            max_scale=float(rule.maximumScale()),
            is_else=bool(rule.isElse()),
            depth=depth,
            has_children=len(rule.children()) > 0,
            is_active_at_view=active_view,
            symbol_summary=_symbol_summary(sym),
            preview_icon=_symbol_icon(sym),
            preset_signature=f"rb|{key}|{name}",
        )

    def bulk_set_opacity(self, layer, uids: Iterable[str], opacity: float, iface=None) -> bool:
        target = set(uids)
        clamped = max(0.0, min(1.0, float(opacity)))

        def _mut(root):
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                if key not in target or rule.symbol() is None:
                    continue
                sym = rule.symbol().clone()
                sym.setOpacity(clamped)
                rule.setSymbol(sym)
                changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def _apply_symbol_color(
        self,
        layer,
        uids: Iterable[str],
        spec: dict[str, Any] | None = None,
        opacity: float | None = None,
        iface=None,
    ) -> bool:
        target = set(uids)
        clamped_op = max(0.0, min(1.0, float(opacity))) if opacity is not None else None

        def _mut(root):
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                if key not in target or rule.symbol() is None:
                    continue
                sym = rule.symbol().clone()
                if spec is not None:
                    _mutate_symbol_colors(sym, spec)
                if clamped_op is not None:
                    sym.setOpacity(clamped_op)
                rule.setSymbol(sym)
                changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def bulk_transform_color(
        self,
        layer,
        uids: Iterable[str],
        mode: str,
        target_color: QtGui.QColor | None = None,
        factor: int = 125,
        iface=None,
    ) -> bool:
        spec = _color_spec_from_mode(mode, target_color=target_color, factor=factor)
        return self._apply_symbol_color(layer, uids, spec=spec, iface=iface)

    def bulk_adjust_hsl(
        self,
        layer,
        uids: Iterable[str],
        hue_deg: float = 0.0,
        sat_delta: float = 0.0,
        light_delta: float = 0.0,
        opacity: float | None = None,
        iface=None,
    ) -> bool:
        spec = (
            {
                "kind": "hsl",
                "hue_deg": float(hue_deg),
                "sat_delta": float(sat_delta),
                "light_delta": float(light_delta),
            }
            if (hue_deg != 0.0 or sat_delta != 0.0 or light_delta != 0.0)
            else None
        )
        if spec is None and opacity is None:
            return False
        return self._apply_symbol_color(layer, uids, spec=spec, opacity=opacity, iface=iface)

    def bulk_scale_width(
        self,
        layer,
        uids: Iterable[str],
        factor: float | None = None,
        delta: float | None = None,
        iface=None,
    ) -> bool:
        target = set(uids)

        def _mut(root):
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                if key not in target or rule.symbol() is None:
                    continue
                sym = rule.symbol().clone()
                _mutate_symbol_width(sym, factor, delta)
                rule.setSymbol(sym)
                changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def get_rule_symbol(self, layer, uid: str) -> QgsSymbol | None:
        if not self.is_supported(layer):
            return None
        root = layer.renderer().rootRule()
        self._ensure_rule_keys(root)
        for rule, key, *_ in self._iter_rules(root):
            if key == uid:
                sym = rule.symbol()
                return sym.clone() if sym is not None else None
        return None

    def set_rule_symbol(self, layer, uid: str, symbol: QgsSymbol, iface=None) -> bool:
        if symbol is None:
            return False

        def _mut(root):
            for rule, key, *_ in self._iter_rules(root):
                if key == uid:
                    rule.setSymbol(symbol.clone())
                    return True
            return False

        return self._mutate_container(layer, _mut, iface=iface)


class RuleBasedVectorLabelingAdapter(_LabelingBulkMixin, _BaseRuleBasedVectorAdapter):
    """Adapter for hierarchical QgsRuleBasedLabeling on vector layers."""

    mode_id = "vector_labels"
    mode_label = "Rule-Based Labels"
    supports_width_edit = False
    supports_label_buffer = True
    is_labeling = True

    def is_supported(self, layer) -> bool:
        return is_vector_layer(layer) and isinstance(layer.labeling(), QgsRuleBasedLabeling)

    def _get_container(self, layer):
        if not self.is_supported(layer):
            return None
        return layer.labeling()

    def _set_container(self, layer, container) -> None:
        layer.setLabeling(container)

    @staticmethod
    def _rule_name(rule: QgsRuleBasedLabeling.Rule) -> str:
        if rule.description():
            return rule.description()
        if rule.isElse():
            return "ELSE"
        return rule.filterExpression() or "Label Rule"

    @staticmethod
    def _set_rule_name(rule: QgsRuleBasedLabeling.Rule, name: str) -> None:
        rule.setDescription(name)

    def _build_record(
        self,
        layer,
        rule: QgsRuleBasedLabeling.Rule,
        key: str,
        parent_uid: str | None,
        idx: int,
        depth: int,
        current_scale: float | None,
    ) -> RuleRecord:
        settings = rule.settings()
        geom_code = normalize_geometry_type(layer.geometryType()) if settings is not None else -1
        active_view = None
        if current_scale is not None and current_scale > 0:
            active_view = bool(rule.active() and self._is_scale_ok(rule, float(current_scale)))
        name = self._rule_name(rule)
        return RuleRecord(
            uid=key,
            parent_uid=parent_uid,
            index=idx,
            name=name,
            sublayer="",
            geometry_type=geom_code,
            geometry_label=(geometry_type_label(geom_code) if settings is not None else "Group"),
            filter_expr="ELSE" if rule.isElse() else (rule.filterExpression() or ""),
            enabled=bool(rule.active()),
            min_scale=float(rule.minimumScale()),
            max_scale=float(rule.maximumScale()),
            is_else=bool(rule.isElse()),
            depth=depth,
            has_children=len(rule.children()) > 0,
            is_active_at_view=active_view,
            symbol_summary=_label_summary(settings) if settings is not None else "Group",
            preview_icon=_label_icon(settings) if settings is not None else None,
            preset_signature=f"rbl|{key}|{name}",
        )

    def _expand_group_uids(self, root, uids: Iterable[str]) -> set[str]:
        """Expand any selected Group rule (settings is None) to its child rule UIDs."""
        target = set(uids)
        expanded = set(target)

        def _collect_descendants(rule) -> None:
            for child in rule.children():
                expanded.add(child.ruleKey())
                _collect_descendants(child)

        for rule, key, *_ in self._iter_rules(root):
            if key in target and rule.settings() is None:
                _collect_descendants(rule)
        return expanded

    def bulk_set_opacity(self, layer, uids: Iterable[str], opacity: float, iface=None) -> bool:
        clamped = max(0.0, min(1.0, float(opacity)))

        def _mut(root):
            target = self._expand_group_uids(root, uids)
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                if key not in target or rule.settings() is None:
                    continue
                rule.setSettings(_mutate_label_opacity(rule.settings(), clamped))
                changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def _apply_label_color(
        self,
        layer,
        uids: Iterable[str],
        spec: dict[str, Any] | None = None,
        opacity: float | None = None,
        iface=None,
    ) -> bool:
        clamped_op = max(0.0, min(1.0, float(opacity))) if opacity is not None else None

        def _mut(root):
            target = self._expand_group_uids(root, uids)
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                if key not in target or rule.settings() is None:
                    continue
                settings = rule.settings()
                if spec is not None:
                    updated = _mutate_label_color(settings, spec)
                    if updated is None:
                        continue
                    settings = updated
                if clamped_op is not None:
                    settings = _mutate_label_opacity(settings, clamped_op)
                rule.setSettings(settings)
                changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def bulk_transform_color(
        self,
        layer,
        uids: Iterable[str],
        mode: str,
        target_color: QtGui.QColor | None = None,
        factor: int = 125,
        iface=None,
    ) -> bool:
        spec = _color_spec_from_mode(mode, target_color=target_color, factor=factor)
        return self._apply_label_color(layer, uids, spec=spec, iface=iface)

    def bulk_adjust_hsl(
        self,
        layer,
        uids: Iterable[str],
        hue_deg: float = 0.0,
        sat_delta: float = 0.0,
        light_delta: float = 0.0,
        opacity: float | None = None,
        iface=None,
    ) -> bool:
        spec = (
            {
                "kind": "hsl",
                "hue_deg": float(hue_deg),
                "sat_delta": float(sat_delta),
                "light_delta": float(light_delta),
            }
            if (hue_deg != 0.0 or sat_delta != 0.0 or light_delta != 0.0)
            else None
        )
        if spec is None and opacity is None:
            return False
        return self._apply_label_color(layer, uids, spec=spec, opacity=opacity, iface=iface)

    def _mutate_label_settings(self, layer, uids: Iterable[str], mutator, iface=None) -> bool:
        def _mut(root):
            target = self._expand_group_uids(root, uids)
            changed = False
            for rule, key, *_ in self._iter_rules(root):
                settings = rule.settings()
                if key not in target or settings is None:
                    continue
                updated, rule_changed = mutator(settings)
                if rule_changed:
                    rule.setSettings(updated)
                    changed = True
            return changed

        return self._mutate_container(layer, _mut, iface=iface)

    def get_rule_label_settings(self, layer, uid: str) -> QgsPalLayerSettings | None:
        container = self._get_container(layer)
        if container is None:
            return None
        root = container.rootRule()
        self._ensure_rule_keys(root)
        for rule, key, *_ in self._iter_rules(root):
            if key == uid:
                settings = rule.settings()
                if settings is not None:
                    return QgsPalLayerSettings(settings)
        return None

    def get_rule_text_format(self, layer, uid: str):
        container = self._get_container(layer)
        if container is None:
            return None
        root = container.rootRule()
        self._ensure_rule_keys(root)
        for rule, key, *_ in self._iter_rules(root):
            if key == uid:
                settings = rule.settings()
                if settings is not None:
                    return QgsTextFormat(settings.format())
        return None

    def set_rule_text_format(self, layer, uid: str, text_format, iface=None) -> bool:
        if text_format is None:
            return False

        def _mut(root):
            for rule, key, *_ in self._iter_rules(root):
                if key == uid and rule.settings() is not None:
                    settings = QgsPalLayerSettings(rule.settings())
                    settings.setFormat(text_format)
                    rule.setSettings(settings)
                    return True
            return False

        return self._mutate_container(layer, _mut, iface=iface)


ALL_ADAPTERS: tuple[BaseRuleAdapter, ...] = (
    VectorTileSymbologyAdapter(),
    VectorTileLabelingAdapter(),
    RuleBasedVectorAdapter(),
    RuleBasedVectorLabelingAdapter(),
)


def adapters_for_layer(layer) -> list[BaseRuleAdapter]:
    """Return all adapters that support the given QGIS layer."""
    if layer is None:
        return []
    return [adapter for adapter in ALL_ADAPTERS if adapter.is_supported(layer)]
