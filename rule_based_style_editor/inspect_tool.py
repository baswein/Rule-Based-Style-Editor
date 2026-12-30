"""Map canvas Inspect tool to identify features and match styling rules."""

from __future__ import annotations

from typing import Dict, List

from qgis.PyQt import QtCore
from qgis.gui import QgsMapToolIdentify

from .adapters import InspectedFeature, normalize_geometry_type
from .qt_compat import event_pos, is_layer_alive, is_unknown_geometry_type


def _result_to_inspected_feature(result) -> InspectedFeature:
    """Convert a QgsMapToolIdentify.IdentifyResult to an InspectedFeature."""
    attrs: Dict[str, object] = {}
    if getattr(result, "mAttributes", None):
        attrs.update(result.mAttributes)

    feat = getattr(result, "mFeature", None)
    geom_type = -1
    if feat is not None and feat.isValid():
        if feat.fields().count() > 0:
            for idx, field in enumerate(feat.fields()):
                attrs.setdefault(field.name(), feat.attribute(idx))
        if feat.hasGeometry():
            geom_type = normalize_geometry_type(feat.geometry().type())
            if is_unknown_geometry_type(geom_type):
                geom_type = -1

    derived = getattr(result, "mDerivedAttributes", None) or {}
    sublayer = (
        getattr(result, "mLabel", "")
        or derived.get("Layer")
        or derived.get("layer")
        or ""
    )
    return InspectedFeature(
        sublayer=str(sublayer),
        geometry_type=geom_type,
        feature=feat if (feat is not None and feat.isValid()) else None,
        attributes=attrs,
    )


def summarize_inspected(features: List[InspectedFeature]) -> str:
    """Create a concise status summary string for inspected features."""
    if not features:
        return "No features found at clicked point"
    sublayers = []
    for f in features:
        if f.sublayer and f.sublayer not in sublayers:
            sublayers.append(f.sublayer)
    first = features[0]
    sample_attrs = ", ".join(
        f"{k}={v}" for k, v in list(first.attributes.items())[:3]
    )
    head = ", ".join(sublayers[:2]) if sublayers else f"{len(features)} feature(s)"
    if len(sublayers) > 2:
        head += f" (+{len(sublayers) - 2})"
    return f"{head} ({sample_attrs})" if sample_attrs else head


class RuleInspectMapTool(QgsMapToolIdentify):
    """Canvas click tool that identifies features on the active layer."""

    featuresInspected = QtCore.pyqtSignal(list, str)
    toolDeactivated = QtCore.pyqtSignal()

    def __init__(self, canvas, target_layer=None) -> None:
        super().__init__(canvas)
        self._target_layer = target_layer
        self.setCursor(QtCore.Qt.CursorShape.CrossCursor)

    def set_target_layer(self, layer) -> None:
        self._target_layer = layer

    def deactivate(self) -> None:
        super().deactivate()
        self.toolDeactivated.emit()

    def canvasReleaseEvent(self, event) -> None:
        canvas = self.canvas()
        if canvas is None or not is_layer_alive(self._target_layer):
            return
        pt = event_pos(event)
        results = self.identify(
            pt.x(),
            pt.y(),
            [self._target_layer],
            QgsMapToolIdentify.IdentifyMode.TopDownAll,
        )
        inspected = [_result_to_inspected_feature(r) for r in results]
        summary = summarize_inspected(inspected)
        self.featuresInspected.emit(inspected, summary)
