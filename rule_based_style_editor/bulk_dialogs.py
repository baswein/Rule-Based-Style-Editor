"""Modal dialogs for bulk-editing symbology and labeling rules."""

from __future__ import annotations

from typing import Optional

from qgis.PyQt import QtCore, QtGui, QtWidgets
from qgis.gui import (
    QgsColorButton,
    QgsDoubleSpinBox,
    QgsFilterLineEdit,
    QgsOpacityWidget,
    QgsScaleRangeWidget,
    QgsSpinBox,
)

from .presets import PresetManager
from .qt_compat import DialogCode, Orientation, exec_dialog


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

        # Label buffer toggle
        self.chk_buffer = QtWidgets.QCheckBox("Set label text buffer:")
        self.combo_buffer = QtWidgets.QComboBox()
        self.combo_buffer.addItem("Enable buffer", True)
        self.combo_buffer.addItem("Disable buffer", False)
        self.combo_buffer.setEnabled(False)
        self.chk_buffer.setEnabled(supports_buffer)
        self.chk_buffer.toggled.connect(self.combo_buffer.setEnabled)
        if supports_buffer:
            form.addRow(self.chk_buffer, self.combo_buffer)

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
            "color_mode": self.combo_color_mode.currentData() if self.chk_color.isChecked() else None,
            "color": self.btn_pick_color.color(),
            "width_factor": self.spin_width_factor.value() if self.chk_width.isChecked() else None,
            "buffer_enabled": self.combo_buffer.currentData() if self.chk_buffer.isChecked() else None,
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
        PresetManager.save_preset(
            self._layer, self._adapter.mode_id, item.text(), self._records
        )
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
        for label, h, s, l in (
            ("Muted Basemap", 0, -65, 18),
            ("Dark Mode", 0, -35, -45),
            ("Grayscale", 0, -100, 0),
            ("Reset", 0, 0, 0),
        ):
            btn = QtWidgets.QPushButton(label)
            btn.clicked.connect(
                lambda _=False, hv=h, sv=s, lv=l: self.set_values(hv, sv, lv)
            )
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
            lambda v, l_widget=lbl, sfx=suffix: l_widget.setText(
                f"{'+' if v > 0 else ''}{v}{sfx}"
            )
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
        opacity = (
            self.opacity_widget.opacity() if self.chk_opacity.isChecked() else None
        )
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
            self._adapter.restore_snapshot(
                self._layer, self._base_snapshot, iface=self._iface
            )
            self._preview_applied = False

    def _apply_preview_now(self) -> None:
        if self._layer is None or self._adapter is None or self._base_snapshot is None:
            return
        self._adapter.restore_snapshot(
            self._layer, self._base_snapshot, iface=self._iface
        )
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
            self._adapter.restore_snapshot(
                self._layer, self._base_snapshot, iface=self._iface
            )
            self._preview_applied = False
        super().accept()

    def reject(self) -> None:
        self._preview_timer.stop()
        if self._preview_applied and self._base_snapshot is not None:
            self._adapter.restore_snapshot(
                self._layer, self._base_snapshot, iface=self._iface
            )
            self._preview_applied = False
        super().reject()


def prompt_sublayer_name(parent, existing_sublayers) -> Optional[str]:
    """Prompt for a vector tile sub-layer name."""
    dlg = QtWidgets.QInputDialog(parent)
    dlg.setWindowTitle("Assign Tile Sub-layer")
    dlg.setLabelText("Sub-layer name (empty = all layers):")
    dlg.setComboBoxEditable(True)
    dlg.setComboBoxItems([""] + sorted(s for s in existing_sublayers if s))
    if exec_dialog(dlg) == DialogCode.Accepted:
        return dlg.textValue()
    return None
