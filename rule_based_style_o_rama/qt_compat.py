"""PyQt5 / PyQt6 and QGIS 3 / QGIS 4 compatibility helpers."""

from qgis.core import Qgis, QgsApplication, QgsMapLayer, QgsStyle, QgsWkbTypes
from qgis.PyQt import QtCore, QtGui, QtWidgets, sip


def is_qt_deleted(obj) -> bool:
    """Return True if *obj* is None or its underlying C++ QObject has been deleted."""
    if obj is None:
        return True
    try:
        return bool(sip.isdeleted(obj))
    except RuntimeError:
        return True
    except TypeError:
        return False


def is_layer_alive(layer) -> bool:
    """Return True if *layer* is a live (non-deleted) QGIS map layer."""
    return not is_qt_deleted(layer)


def theme_icon(name: str) -> QtGui.QIcon:
    """Return a built-in QGIS theme icon by filename (e.g. 'mActionInvertSelection.svg')."""
    return QgsApplication.getThemeIcon(name)


# Scoped Qt enums that work identically in PyQt5 (via qgis.PyQt) and PyQt6.
CheckState = QtCore.Qt.CheckState
ItemDataRole = QtCore.Qt.ItemDataRole
ItemFlag = QtCore.Qt.ItemFlag
DockWidgetArea = QtCore.Qt.DockWidgetArea
ContextMenuPolicy = QtCore.Qt.ContextMenuPolicy
KeyboardModifier = QtCore.Qt.KeyboardModifier
Orientation = QtCore.Qt.Orientation

SelectionMode = QtWidgets.QAbstractItemView.SelectionMode
SelectionBehavior = QtWidgets.QAbstractItemView.SelectionBehavior
ResizeMode = QtWidgets.QHeaderView.ResizeMode
DialogCode = QtWidgets.QDialog.DialogCode


def get_qaction_class():
    """Return QAction compatible with both Qt5 and Qt6."""
    return getattr(QtGui, "QAction", None) or QtWidgets.QAction


QAction = get_qaction_class()


def exec_dialog(widget, *args):
    """Execute a QDialog or QMenu safely in both Qt5 and Qt6."""
    if hasattr(widget, "exec"):
        return widget.exec(*args)
    return widget.exec_(*args)


def event_pos(event) -> QtCore.QPoint:
    """Return a QPoint position from a mouse event in both Qt5 and Qt6."""
    if hasattr(event, "position"):
        return event.position().toPoint()
    return event.pos()


def is_vector_tile_layer(layer) -> bool:
    """Return True if *layer* is a QgsVectorTileLayer."""
    if layer is None:
        return False
    if hasattr(Qgis, "LayerType"):
        return layer.type() == Qgis.LayerType.VectorTile
    return layer.type() == QgsMapLayer.VectorTileLayer


def is_vector_layer(layer) -> bool:
    """Return True if *layer* is a QgsVectorLayer."""
    if layer is None:
        return False
    if hasattr(Qgis, "LayerType"):
        return layer.type() == Qgis.LayerType.Vector
    return layer.type() == QgsMapLayer.VectorLayer


def normalize_geometry_type(geom_type) -> int:
    """Normalize Qgis.GeometryType / QgsWkbTypes.GeometryType to an int code."""
    try:
        return int(geom_type)
    except (TypeError, ValueError):
        return -1


def is_unknown_geometry_type(geom_type) -> bool:
    """Return True if *geom_type* represents an unknown geometry type."""
    code = normalize_geometry_type(geom_type)
    unknown_codes = {int(QgsWkbTypes.UnknownGeometry)}
    if hasattr(Qgis, "GeometryType"):
        unknown_codes.add(int(Qgis.GeometryType.Unknown))
    return code in unknown_codes


def geometry_type_label(geom_type) -> str:
    """Return a concise human-readable geometry label (Point/Line/Polygon/Unknown)."""
    code = normalize_geometry_type(geom_type)
    point_codes = {int(QgsWkbTypes.PointGeometry)}
    line_codes = {int(QgsWkbTypes.LineGeometry)}
    poly_codes = {int(QgsWkbTypes.PolygonGeometry)}
    null_codes = {int(QgsWkbTypes.NullGeometry)}
    if hasattr(Qgis, "GeometryType"):
        point_codes.add(int(Qgis.GeometryType.Point))
        line_codes.add(int(Qgis.GeometryType.Line))
        poly_codes.add(int(Qgis.GeometryType.Polygon))
        null_codes.add(int(Qgis.GeometryType.Null))
    if code in point_codes:
        return "Point"
    if code in line_codes:
        return "Line"
    if code in poly_codes:
        return "Polygon"
    if code in null_codes:
        return "No Geometry"
    return "Any / Unknown"


def _style_entity(attr_name: str):
    """Return a QgsStyle entity enum member across QGIS 3 and 4."""
    style_entity = getattr(QgsStyle, "StyleEntity", None)
    if style_entity is not None and hasattr(style_entity, attr_name):
        return getattr(style_entity, attr_name)
    return getattr(QgsStyle, attr_name)


def style_text_format_entity():
    """Return the QgsStyle entity enum for Text Formats across QGIS 3 and 4."""
    return _style_entity("TextFormatEntity")


def style_label_settings_entity():
    """Return the QgsStyle entity enum for Label Settings across QGIS 3 and 4."""
    return _style_entity("LabelSettingsEntity")


def font_styles(family: str) -> list[str]:
    """Return available Qt style names for *family* across PyQt5 and PyQt6."""
    try:
        return list(QtGui.QFontDatabase.styles(family))
    except TypeError:
        return list(QtGui.QFontDatabase().styles(family))
