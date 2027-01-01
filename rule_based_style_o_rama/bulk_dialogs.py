"""Modal dialogs for bulk-editing symbology and labeling rules."""

from __future__ import annotations

from qgis.core import QgsPalLayerSettings, QgsProject, QgsStyle, QgsTextFormat
from qgis.gui import (
    QgsColorButton,
    QgsDoubleSpinBox,
    QgsFilterLineEdit,
    QgsOpacityWidget,
    QgsScaleRangeWidget,
    QgsSpinBox,
    QgsStyleItemsListWidget,
)
from qgis.PyQt import QtCore, QtGui, QtWidgets

from .presets import PresetManager
from .qt_compat import (
    DialogCode,
    Orientation,
    exec_dialog,
    style_label_settings_entity,
    style_text_format_entity,
)


def _make_filter_line_edit() -> QgsFilterLineEdit:
    edit = QgsFilterLineEdit()
    edit.setShowSearchIcon(False)
    edit.setShowClearButton(True)
    return edit


class ZoomRangeDialog(QtWidgets.QDialog):
    """Dialog to set or offset min/max zoom levels for Vector Tile rules."""

    def __init__(self, parent=None, count: int = 0) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Bulk Edit Zoom Range ({count} rules)")
        layout = QtWidgets.QVBoxLayout(self)

        self.mode_set = QtWidgets.QRadioButton("Set explicit zoom bounds")
        self.mode_offset = QtWidgets.QRadioButton("Shift existing zoom bounds by offset")
        self.mode_set.setChecked(True)
        layout.addWidget(self.mode_set)
        layout.addWidget(self.mode_offset)

        form = QtWidgets.QFormLayout()
        self.chk_min = QtWidgets.QCheckBox("Min zoom (-1 = no limit):")
        self.chk_min.setChecked(True)
        self.spin_min = QgsSpinBox()
        self.spin_min.setShowClearButton(False)
        self.spin_min.setRange(-1, 24)
        self.spin_min.setValue(0)
        form.addRow(self.chk_min, self.spin_min)

        self.chk_max = QtWidgets.QCheckBox("Max zoom (-1 = no limit):")
        self.chk_max.setChecked(True)
        self.spin_max = QgsSpinBox()
        self.spin_max.setShowClearButton(False)
        self.spin_max.setRange(-1, 24)
        self.spin_max.setValue(22)
        form.addRow(self.chk_max, self.spin_max)

        self.spin_offset = QgsSpinBox()
        self.spin_offset.setShowClearButton(False)
        self.spin_offset.setRange(-24, 24)
        self.spin_offset.setValue(1)
        self.spin_offset.setEnabled(False)
        form.addRow("Zoom offset:", self.spin_offset)
        layout.addLayout(form)

        self.mode_set.toggled.connect(self._update_mode)
        self.chk_min.toggled.connect(self.spin_min.setEnabled)
        self.chk_max.toggled.connect(self.spin_max.setEnabled)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _update_mode(self, is_set: bool) -> None:
        self.chk_min.setEnabled(is_set)
        self.chk_max.setEnabled(is_set)
        self.spin_min.setEnabled(is_set and self.chk_min.isChecked())
        self.spin_max.setEnabled(is_set and self.chk_max.isChecked())
        self.spin_offset.setEnabled(not is_set)

    def values(self):
        """Return `(min_zoom, max_zoom, offset)` based on selected mode."""
        if self.mode_offset.isChecked():
            return None, None, self.spin_offset.value()
        min_z = self.spin_min.value() if self.chk_min.isChecked() else None
        max_z = self.spin_max.value() if self.chk_max.isChecked() else None
        return min_z, max_z, 0


class ScaleRangeDialog(QtWidgets.QDialog):
    """Dialog to set min/max scale denominators for Rule-Based vector layers."""

    def __init__(self, parent=None, count: int = 0) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Bulk Edit Scale Range ({count} rules)")
        layout = QtWidgets.QVBoxLayout(self)

        self.scale_range_widget = QgsScaleRangeWidget(self)
        self.scale_range_widget.setScaleRange(100000.0, 0.0)
        layout.addWidget(self.scale_range_widget)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return (
            self.scale_range_widget.minimumScale(),
            self.scale_range_widget.maximumScale(),
        )


class SymbolStyleDialog(QtWidgets.QDialog):
    """Dialog for bulk opacity, color transforms, stroke width, or label buffer."""

    def __init__(
        self,
        parent=None,
        count: int = 0,
        supports_width: bool = True,
        supports_buffer: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Bulk Edit Style ({count} rules)")
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()

        # Opacity (native QgsOpacityWidget)
        self.chk_opacity = QtWidgets.QCheckBox("Set opacity:")
        self.opacity_widget = QgsOpacityWidget()
        self.opacity_widget.setOpacity(0.75)
        self.opacity_widget.setEnabled(False)
        self.chk_opacity.toggled.connect(self.opacity_widget.setEnabled)
        form.addRow(self.chk_opacity, self.opacity_widget)

        # Color transform (native QgsColorButton)
        self.chk_color = QtWidgets.QCheckBox("Color transform:")
        color_row = QtWidgets.QHBoxLayout()
        self.combo_color_mode = QtWidgets.QComboBox()
        self.combo_color_mode.addItem("Grayscale (desaturate)", "grayscale")
        self.combo_color_mode.addItem("Lighten", "lighten")
        self.combo_color_mode.addItem("Darken", "darken")
        self.combo_color_mode.addItem("Set explicit color", "set")
        self.btn_pick_color = QgsColorButton()
        self.btn_pick_color.setAllowOpacity(True)
        self.btn_pick_color.setColorDialogTitle("Choose Symbol Color")
        self.btn_pick_color.setColor(QtGui.QColor("#666666"))
        color_row.addWidget(self.combo_color_mode)
        color_row.addWidget(self.btn_pick_color)
        color_widget = QtWidgets.QWidget()
        color_widget.setLayout(color_row)
        color_widget.setEnabled(False)
        self.chk_color.toggled.connect(color_widget.setEnabled)
        self.combo_color_mode.currentIndexChanged.connect(self._sync_color_picker)
        form.addRow(self.chk_color, color_widget)

        # Width / size scaling
        self.chk_width = QtWidgets.QCheckBox("Scale line width / marker size (x):")
        self.spin_width_factor = QgsDoubleSpinBox()
        self.spin_width_factor.setShowClearButton(False)
        self.spin_width_factor.setRange(0.05, 20.0)
        self.spin_width_factor.setSingleStep(0.1)
        self.spin_width_factor.setValue(1.0)
        self.spin_width_factor.setEnabled(False)
        self.chk_width.setEnabled(supports_width)
        self.chk_width.toggled.connect(self.spin_width_factor.setEnabled)
        if supports_width:
            form.addRow(self.chk_width, self.spin_width_factor)

        # Label buffer & HTML formatting toggles
        self.chk_buffer = QtWidgets.QCheckBox("Set label text buffer:")
        self.combo_buffer = QtWidgets.QComboBox()
        self.combo_buffer.addItem("Enable buffer", True)
        self.combo_buffer.addItem("Disable buffer", False)
        self.combo_buffer.setEnabled(False)
        self.chk_buffer.setEnabled(supports_buffer)
        self.chk_buffer.toggled.connect(self.combo_buffer.setEnabled)
        if supports_buffer:
            form.addRow(self.chk_buffer, self.combo_buffer)

        self.chk_html = QtWidgets.QCheckBox("Set Allow HTML formatting:")
        self.combo_html = QtWidgets.QComboBox()
        self.combo_html.addItem("Enable HTML formatting", True)
        self.combo_html.addItem("Disable HTML formatting", False)
        self.combo_html.setEnabled(False)
        self.chk_html.setEnabled(supports_buffer)
        self.chk_html.toggled.connect(self.combo_html.setEnabled)
        if supports_buffer:
            form.addRow(self.chk_html, self.combo_html)

        layout.addLayout(form)
        self._sync_color_picker()

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _sync_color_picker(self) -> None:
        self.btn_pick_color.setEnabled(self.combo_color_mode.currentData() == "set")

    def values(self) -> dict:
        return {
            "opacity": self.opacity_widget.opacity() if self.chk_opacity.isChecked() else None,
            "color_mode": (
                self.combo_color_mode.currentData() if self.chk_color.isChecked() else None
            ),
            "color": self.btn_pick_color.color(),
            "width_factor": self.spin_width_factor.value() if self.chk_width.isChecked() else None,
            "buffer_enabled": (
                self.combo_buffer.currentData() if self.chk_buffer.isChecked() else None
            ),
            "html_enabled": self.combo_html.currentData() if self.chk_html.isChecked() else None,
        }


class FilterReplaceDialog(QtWidgets.QDialog):
    """Dialog for find-and-replace across rule filter expressions."""

    def __init__(self, parent=None, count: int = 0) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Find & Replace Filter Expressions ({count} rules)")
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()

        self.edit_find = _make_filter_line_edit()
        self.edit_replace = _make_filter_line_edit()
        self.chk_regex = QtWidgets.QCheckBox("Use regular expression")

        form.addRow("Find:", self.edit_find)
        form.addRow("Replace with:", self.edit_replace)
        form.addRow("", self.chk_regex)
        layout.addLayout(form)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return (
            self.edit_find.text(),
            self.edit_replace.text(),
            self.chk_regex.isChecked(),
        )


class BulkRenameDialog(QtWidgets.QDialog):
    """Dialog to add prefix/suffix or find/replace in rule names."""

    def __init__(self, parent=None, count: int = 0) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Bulk Rename Rules ({count} rules)")
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()

        self.edit_find = _make_filter_line_edit()
        self.edit_replace = _make_filter_line_edit()
        self.edit_prefix = _make_filter_line_edit()
        self.edit_suffix = _make_filter_line_edit()

        form.addRow("Find in name:", self.edit_find)
        form.addRow("Replace with:", self.edit_replace)
        form.addRow("Add prefix:", self.edit_prefix)
        form.addRow("Add suffix:", self.edit_suffix)
        layout.addLayout(form)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return (
            self.edit_prefix.text(),
            self.edit_suffix.text(),
            self.edit_find.text(),
            self.edit_replace.text(),
        )


class PresetDialog(QtWidgets.QDialog):
    """Manage saved rule-visibility layer states stored on the current layer."""

    def __init__(self, layer, adapter, records, iface=None, parent=None) -> None:
        super().__init__(parent)
        self._layer = layer
        self._adapter = adapter
        self._records = records
        self._iface = iface
        self.applied = False
        self.setWindowTitle("Layer States")
        self.resize(400, 300)

        layout = QtWidgets.QVBoxLayout(self)
        save_row = QtWidgets.QHBoxLayout()
        self.edit_name = _make_filter_line_edit()
        self.edit_name.setPlaceholderText("New layer state name (e.g. Roads Only)")
        self.btn_save = QtWidgets.QPushButton("Save New")
        self.btn_save.clicked.connect(self._save_preset)
        save_row.addWidget(self.edit_name)
        save_row.addWidget(self.btn_save)
        layout.addLayout(save_row)

        self.list_presets = QtWidgets.QListWidget()
        self.list_presets.itemDoubleClicked.connect(self._apply_selected)
        layout.addWidget(self.list_presets)

        btn_row = QtWidgets.QHBoxLayout()
        self.btn_apply = QtWidgets.QPushButton("Apply")
        self.btn_overwrite = QtWidgets.QPushButton("Overwrite")
        self.btn_rename = QtWidgets.QPushButton("Rename...")
        self.btn_delete = QtWidgets.QPushButton("Delete")
        self.btn_close = QtWidgets.QPushButton("Close")
        self.btn_apply.clicked.connect(self._apply_selected)
        self.btn_overwrite.clicked.connect(self._overwrite_selected)
        self.btn_rename.clicked.connect(self._rename_selected)
        self.btn_delete.clicked.connect(self._delete_selected)
        self.btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_apply)
        btn_row.addWidget(self.btn_overwrite)
        btn_row.addWidget(self.btn_rename)
        btn_row.addWidget(self.btn_delete)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

        self._reload_list()

    def _reload_list(self) -> None:
        self.list_presets.clear()
        presets = PresetManager.list_presets(self._layer, self._adapter.mode_id)
        for name in sorted(presets.keys()):
            self.list_presets.addItem(name)

    def _save_preset(self) -> None:
        name = self.edit_name.text().strip()
        if not name:
            return
        PresetManager.save_preset(self._layer, self._adapter.mode_id, name, self._records)
        self.edit_name.clear()
        self._reload_list()

    def _apply_selected(self) -> None:
        item = self.list_presets.currentItem()
        if item is None:
            return
        PresetManager.apply_preset(self._layer, self._adapter, item.text(), iface=self._iface)
        self.applied = True
        self.accept()

    def _overwrite_selected(self) -> None:
        item = self.list_presets.currentItem()
        if item is None:
            return
        PresetManager.save_preset(self._layer, self._adapter.mode_id, item.text(), self._records)
        self._reload_list()

    def _rename_selected(self) -> None:
        item = self.list_presets.currentItem()
        if item is None:
            return
        old_name = item.text()
        new_name, ok = QtWidgets.QInputDialog.getText(
            self, "Rename Layer State", "New layer state name:", text=old_name
        )
        if ok and new_name.strip():
            PresetManager.rename_preset(
                self._layer, self._adapter.mode_id, old_name, new_name.strip()
            )
            self._reload_list()

    def _delete_selected(self) -> None:
        item = self.list_presets.currentItem()
        if item is None:
            return
        PresetManager.delete_preset(self._layer, self._adapter.mode_id, item.text())
        self._reload_list()


LayerStateDialog = PresetDialog


class HslColorDialog(QtWidgets.QDialog):
    """MapTiler-style Quick Edits dialog for Hue, Saturation, Lightness, and Opacity."""

    def __init__(
        self,
        layer,
        adapter,
        uids,
        base_snapshot,
        iface=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._layer = layer
        self._adapter = adapter
        self._uids = list(uids)
        self._base_snapshot = base_snapshot
        self._iface = iface
        self._preview_applied = False
        self.committed = False

        self.setWindowTitle(f"Quick Color / HSL Adjust ({len(self._uids)} rules)")
        self.resize(400, 260)

        self._preview_timer = QtCore.QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(45)
        self._preview_timer.timeout.connect(self._apply_preview_now)

        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()

        self.slider_hue, self.lbl_hue = self._make_slider(-180, 180, 0, "°")
        self.slider_sat, self.lbl_sat = self._make_slider(-100, 100, 0, "%")
        self.slider_light, self.lbl_light = self._make_slider(-100, 100, 0, "%")

        form.addRow("Hue shift:", self._slider_row(self.slider_hue, self.lbl_hue))
        form.addRow("Saturation:", self._slider_row(self.slider_sat, self.lbl_sat))
        form.addRow("Lightness:", self._slider_row(self.slider_light, self.lbl_light))

        self.chk_opacity = QtWidgets.QCheckBox("Opacity:")
        self.opacity_widget = QgsOpacityWidget()
        self.opacity_widget.setOpacity(0.8)
        self.opacity_widget.setEnabled(False)
        self.chk_opacity.toggled.connect(self.opacity_widget.setEnabled)
        self.chk_opacity.toggled.connect(self._schedule_preview)
        self.opacity_widget.opacityChanged.connect(self._schedule_preview)
        form.addRow(self.chk_opacity, self.opacity_widget)
        layout.addLayout(form)

        # Quick theme presets row
        presets_row = QtWidgets.QHBoxLayout()
        for label, h, s, light in (
            ("Muted Basemap", 0, -65, 18),
            ("Dark Mode", 0, -35, -45),
            ("Grayscale", 0, -100, 0),
            ("Reset", 0, 0, 0),
        ):
            btn = QtWidgets.QPushButton(label)
            btn.clicked.connect(lambda _=False, hv=h, sv=s, lv=light: self.set_values(hv, sv, lv))
            presets_row.addWidget(btn)
        layout.addLayout(presets_row)

        self.chk_preview = QtWidgets.QCheckBox("Live preview on map canvas")
        self.chk_preview.setChecked(True)
        self.chk_preview.toggled.connect(self._on_preview_toggled)
        layout.addWidget(self.chk_preview)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _make_slider(self, minimum: int, maximum: int, value: int, suffix: str):
        slider = QtWidgets.QSlider(Orientation.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setValue(value)
        lbl = QtWidgets.QLabel(f"{value}{suffix}")
        lbl.setMinimumWidth(42)
        slider.valueChanged.connect(
            lambda v, l_widget=lbl, sfx=suffix: l_widget.setText(f"{'+' if v > 0 else ''}{v}{sfx}")
        )
        slider.valueChanged.connect(self._schedule_preview)
        return slider, lbl

    @staticmethod
    def _slider_row(slider: QtWidgets.QSlider, lbl: QtWidgets.QLabel) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(slider, 1)
        row.addWidget(lbl)
        return w

    def set_values(self, hue_deg: int, sat_pct: int, light_pct: int) -> None:
        self.slider_hue.setValue(hue_deg)
        self.slider_sat.setValue(sat_pct)
        self.slider_light.setValue(light_pct)

    def values(self):
        opacity = self.opacity_widget.opacity() if self.chk_opacity.isChecked() else None
        return (
            float(self.slider_hue.value()),
            self.slider_sat.value() / 100.0,
            self.slider_light.value() / 100.0,
            opacity,
        )

    def _has_changes(self) -> bool:
        hue, sat, light, op = self.values()
        return hue != 0.0 or sat != 0.0 or light != 0.0 or op is not None

    def _schedule_preview(self, *_args) -> None:
        if self.chk_preview.isChecked():
            self._preview_timer.start()

    def _on_preview_toggled(self, checked: bool) -> None:
        if checked:
            self._apply_preview_now()
        elif self._preview_applied and self._base_snapshot is not None:
            self._adapter.restore_snapshot(self._layer, self._base_snapshot, iface=self._iface)
            self._preview_applied = False

    def _apply_preview_now(self) -> None:
        if self._layer is None or self._adapter is None or self._base_snapshot is None:
            return
        self._adapter.restore_snapshot(self._layer, self._base_snapshot, iface=self._iface)
        hue, sat, light, op = self.values()
        if self._has_changes():
            self._adapter.bulk_adjust_hsl(
                self._layer,
                self._uids,
                hue_deg=hue,
                sat_delta=sat,
                light_delta=light,
                opacity=op,
                iface=self._iface,
            )
            self._preview_applied = True
        else:
            self._preview_applied = False

    def accept(self) -> None:
        self._preview_timer.stop()
        if self._has_changes():
            self._apply_preview_now()
            self.committed = True
        elif self._preview_applied and self._base_snapshot is not None:
            self._adapter.restore_snapshot(self._layer, self._base_snapshot, iface=self._iface)
            self._preview_applied = False
        super().accept()

    def reject(self) -> None:
        self._preview_timer.stop()
        if self._preview_applied and self._base_snapshot is not None:
            self._adapter.restore_snapshot(self._layer, self._base_snapshot, iface=self._iface)
            self._preview_applied = False
        super().reject()


_TEXT_STYLE_PREFS: dict[str, bool] = {
    "font": True,
    "size": True,
    "color": False,
    "buffer": False,
    "effects": False,
    "html": False,
    "placement": False,
    "field": False,
    "clear_ddp": True,
}


def _collect_text_styles() -> list[QgsStyle]:
    """Return available QGIS Style Manager and project style databases."""
    styles: list[QgsStyle] = []
    seen_ids: set[int] = set()

    def _add(style) -> None:
        if style is None:
            return
        sid = id(style)
        if sid not in seen_ids:
            seen_ids.add(sid)
            styles.append(style)

    default_style = QgsStyle.defaultStyle()
    _add(default_style)
    project = QgsProject.instance()
    if project is not None and hasattr(project, "styleSettings"):
        settings = project.styleSettings()
        if settings is not None:
            for st in settings.styles():
                _add(st)
    return styles


def format_text_summary(src: QgsTextFormat | QgsPalLayerSettings | None) -> str:
    """Return a concise description of a Text Format or Label Settings for UI summaries."""
    if src is None:
        return "None"
    if isinstance(src, QgsPalLayerSettings):
        fmt_txt = format_text_summary(src.format())
        field_txt = src.fieldName or "(no field)"
        return f"{fmt_txt} · field: {field_txt}"
    family = src.font().family() or "Default"
    size = src.size()
    color_name = src.color().name()
    buf_txt = " · buffer" if src.buffer().enabled() else ""
    return f"{family}, {size:g} · {color_name}{buf_txt}"


class ApplyTextStyleDialog(QtWidgets.QDialog):
    """Select a Style Manager Text Format, Label Settings, or copied rule and apply aspects."""

    def __init__(
        self,
        parent=None,
        count: int = 0,
        copied_format: QgsTextFormat | QgsPalLayerSettings | None = None,
        copied_label: str = "",
        prefer_copied: bool = False,
    ) -> None:
        super().__init__(parent)
        if isinstance(copied_format, QgsPalLayerSettings):
            self._copied_format: QgsTextFormat | QgsPalLayerSettings | None = QgsPalLayerSettings(
                copied_format
            )
        elif copied_format is not None:
            self._copied_format = QgsTextFormat(copied_format)
        else:
            self._copied_format = None

        self._styles = _collect_text_styles()
        self.setWindowTitle(f"Apply Label / Text Style ({count} rules)")
        self.resize(440, 500)

        layout = QtWidgets.QVBoxLayout(self)

        # Source choice
        source_box = QtWidgets.QGroupBox("Source Style")
        source_layout = QtWidgets.QVBoxLayout(source_box)

        src_row = QtWidgets.QHBoxLayout()
        self.radio_text_fmt = QtWidgets.QRadioButton("Text Format")
        self.radio_label_settings = QtWidgets.QRadioButton("Label Settings")
        self.radio_copied = QtWidgets.QRadioButton("Copied rule")
        self.radio_copied.setEnabled(self._copied_format is not None)
        if self._copied_format is not None:
            lbl_prefix = f"{copied_label}: " if copied_label else ""
            self.radio_copied.setToolTip(f"{lbl_prefix}{format_text_summary(self._copied_format)}")
        else:
            self.radio_copied.setToolTip("Use Copy Style on a labeling rule first")

        if prefer_copied and self._copied_format is not None:
            self.radio_copied.setChecked(True)
        else:
            self.radio_text_fmt.setChecked(True)

        src_row.addWidget(self.radio_text_fmt)
        src_row.addWidget(self.radio_label_settings)
        src_row.addWidget(self.radio_copied)
        src_row.addStretch(1)
        source_layout.addLayout(src_row)

        db_row = QtWidgets.QHBoxLayout()
        self.lbl_style_db = QtWidgets.QLabel("Style DB:")
        self.combo_style_db = QtWidgets.QComboBox()
        for idx, st in enumerate(self._styles):
            label = st.name() or ("Default Style" if idx == 0 else f"Style {idx + 1}")
            self.combo_style_db.addItem(label, idx)
        db_row.addWidget(self.lbl_style_db)
        db_row.addWidget(self.combo_style_db, 1)
        show_db_picker = len(self._styles) > 1
        self.lbl_style_db.setVisible(show_db_picker)
        self.combo_style_db.setVisible(show_db_picker)
        source_layout.addLayout(db_row)

        self.style_list = QgsStyleItemsListWidget(self)
        if self._styles:
            self.style_list.setStyle(self._styles[0])
        self.style_list.setEntityType(style_text_format_entity())
        source_layout.addWidget(self.style_list, 1)

        self.lbl_source_summary = QtWidgets.QLabel()
        self.lbl_source_summary.setWordWrap(True)
        source_layout.addWidget(self.lbl_source_summary)
        layout.addWidget(source_box, 1)

        # Aspects to copy/apply (Pattern 2)
        aspect_box = QtWidgets.QGroupBox("Aspects to Apply")
        aspect_layout = QtWidgets.QGridLayout(aspect_box)
        self.chk_font = QtWidgets.QCheckBox("Font (family, style, spacing)")
        self.chk_size = QtWidgets.QCheckBox("Size && units")
        self.chk_color = QtWidgets.QCheckBox("Color && opacity")
        self.chk_buffer = QtWidgets.QCheckBox("Buffer")
        self.chk_effects = QtWidgets.QCheckBox("Shadow, background && mask")
        self.chk_html = QtWidgets.QCheckBox("Allow HTML formatting")
        self.chk_placement = QtWidgets.QCheckBox("Placement, priority && overlap")
        self.chk_field = QtWidgets.QCheckBox("Label field / expression")
        self.chk_clear_ddp = QtWidgets.QCheckBox("Clear conflicting data-defined overrides")

        self.chk_font.setChecked(_TEXT_STYLE_PREFS["font"])
        self.chk_size.setChecked(_TEXT_STYLE_PREFS["size"])
        self.chk_color.setChecked(_TEXT_STYLE_PREFS["color"])
        self.chk_buffer.setChecked(_TEXT_STYLE_PREFS["buffer"])
        self.chk_effects.setChecked(_TEXT_STYLE_PREFS["effects"])
        self.chk_html.setChecked(_TEXT_STYLE_PREFS["html"])
        self.chk_placement.setChecked(_TEXT_STYLE_PREFS["placement"])
        self.chk_field.setChecked(_TEXT_STYLE_PREFS["field"])
        self.chk_clear_ddp.setChecked(_TEXT_STYLE_PREFS["clear_ddp"])

        aspect_layout.addWidget(self.chk_font, 0, 0)
        aspect_layout.addWidget(self.chk_size, 0, 1)
        aspect_layout.addWidget(self.chk_color, 1, 0)
        aspect_layout.addWidget(self.chk_buffer, 1, 1)
        aspect_layout.addWidget(self.chk_effects, 2, 0)
        aspect_layout.addWidget(self.chk_html, 2, 1)
        aspect_layout.addWidget(self.chk_placement, 3, 0)
        aspect_layout.addWidget(self.chk_field, 3, 1)
        aspect_layout.addWidget(self.chk_clear_ddp, 4, 0, 1, 2)
        layout.addWidget(aspect_box)

        self.buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.combo_style_db.currentIndexChanged.connect(self._on_style_db_changed)
        self.radio_text_fmt.toggled.connect(self._on_source_kind_changed)
        self.radio_label_settings.toggled.connect(self._on_source_kind_changed)
        self.radio_copied.toggled.connect(self._sync_state)
        self.style_list.selectionChanged.connect(self._sync_state)
        for chk in (
            self.chk_font,
            self.chk_size,
            self.chk_color,
            self.chk_buffer,
            self.chk_effects,
            self.chk_html,
            self.chk_placement,
            self.chk_field,
        ):
            chk.toggled.connect(self._sync_state)
        self._on_source_kind_changed()

    def _current_style(self) -> QgsStyle | None:
        if not self._styles:
            return None
        idx = self.combo_style_db.currentData()
        if idx is None or not (0 <= int(idx) < len(self._styles)):
            return self._styles[0]
        return self._styles[int(idx)]

    def _auto_select_first_style(self) -> None:
        if self.style_list.currentItemName():
            return
        view = self.style_list.findChild(QtWidgets.QListView, "viewSymbols")
        if view is None:
            view = self.style_list.findChild(QtWidgets.QAbstractItemView)
        if view is not None and view.model() is not None and view.model().rowCount() > 0:
            sm = view.selectionModel()
            if sm is not None:
                flags = (
                    QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect
                    | QtCore.QItemSelectionModel.SelectionFlag.Current
                )
                sm.setCurrentIndex(view.model().index(0, 0), flags)

    def _on_style_db_changed(self) -> None:
        style = self._current_style()
        if style is not None:
            self.style_list.setStyle(style)
        self._auto_select_first_style()
        self._sync_state()

    def _on_source_kind_changed(self) -> None:
        if self.radio_text_fmt.isChecked():
            self.style_list.setEntityType(style_text_format_entity())
            self._auto_select_first_style()
        elif self.radio_label_settings.isChecked():
            self.style_list.setEntityType(style_label_settings_entity())
            self._auto_select_first_style()
        self._sync_state()

    def _supports_label_behavior(self) -> bool:
        if self.radio_label_settings.isChecked():
            return True
        if self.radio_copied.isChecked():
            return isinstance(self._copied_format, QgsPalLayerSettings)
        return False

    def _sync_state(self) -> None:
        use_mgr = self.radio_text_fmt.isChecked() or self.radio_label_settings.isChecked()
        self.style_list.setEnabled(use_mgr)
        self.combo_style_db.setEnabled(use_mgr)

        can_label_behavior = self._supports_label_behavior()
        self.chk_placement.setEnabled(can_label_behavior)
        self.chk_field.setEnabled(can_label_behavior)
        tip = "" if can_label_behavior else "Available when using Label Settings or a Copied Rule"
        self.chk_placement.setToolTip(tip)
        self.chk_field.setToolTip(tip)

        src = self.selected_format()
        if src is not None:
            self.lbl_source_summary.setText(f"Selected: {format_text_summary(src)}")
        elif use_mgr:
            self.lbl_source_summary.setText("Select a Style Manager item above.")
        else:
            self.lbl_source_summary.setText("No copied rule style available.")

        has_aspects = bool(self.selected_aspects())
        ok_btn = self.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setEnabled(src is not None and has_aspects)

    def selected_aspects(self) -> tuple[str, ...]:
        aspects: list[str] = []
        if self.chk_font.isChecked():
            aspects.append("font")
        if self.chk_size.isChecked():
            aspects.append("size")
        if self.chk_color.isChecked():
            aspects.append("color")
        if self.chk_buffer.isChecked():
            aspects.append("buffer")
        if self.chk_effects.isChecked():
            aspects.append("effects")
        if self.chk_html.isChecked():
            aspects.append("html")
        if self._supports_label_behavior():
            if self.chk_placement.isChecked():
                aspects.append("placement")
            if self.chk_field.isChecked():
                aspects.append("field")
        return tuple(aspects)

    def clear_data_defined(self) -> bool:
        return self.chk_clear_ddp.isChecked()

    def selected_format(self) -> QgsTextFormat | QgsPalLayerSettings | None:
        if self.radio_copied.isChecked():
            if isinstance(self._copied_format, QgsPalLayerSettings):
                return QgsPalLayerSettings(self._copied_format)
            if self._copied_format is not None:
                return QgsTextFormat(self._copied_format)
            return None
        style = self._current_style()
        name = self.style_list.currentItemName()
        if style is None or not name:
            return None
        if self.radio_label_settings.isChecked():
            return style.labelSettings(name)
        return style.textFormat(name)

    def accept(self) -> None:
        _TEXT_STYLE_PREFS["font"] = self.chk_font.isChecked()
        _TEXT_STYLE_PREFS["size"] = self.chk_size.isChecked()
        _TEXT_STYLE_PREFS["color"] = self.chk_color.isChecked()
        _TEXT_STYLE_PREFS["buffer"] = self.chk_buffer.isChecked()
        _TEXT_STYLE_PREFS["effects"] = self.chk_effects.isChecked()
        _TEXT_STYLE_PREFS["html"] = self.chk_html.isChecked()
        _TEXT_STYLE_PREFS["placement"] = self.chk_placement.isChecked()
        _TEXT_STYLE_PREFS["field"] = self.chk_field.isChecked()
        _TEXT_STYLE_PREFS["clear_ddp"] = self.chk_clear_ddp.isChecked()
        super().accept()


def prompt_sublayer_name(parent, existing_sublayers) -> str | None:
    """Prompt for a vector tile sub-layer name."""
    dlg = QtWidgets.QInputDialog(parent)
    dlg.setWindowTitle("Assign Tile Sub-layer")
    dlg.setLabelText("Sub-layer name (empty = all layers):")
    dlg.setComboBoxEditable(True)
    dlg.setComboBoxItems([""] + sorted(s for s in existing_sublayers if s))
    if exec_dialog(dlg) == DialogCode.Accepted:
        return dlg.textValue()
    return None
