"""Collapsible inline Bulk Edit section displayed below the rule tree."""

from __future__ import annotations

from typing import Iterable, List, Optional

from qgis.PyQt import QtCore, QtGui, QtWidgets
from qgis.gui import (
    QgsCollapsibleGroupBox,
    QgsColorButton,
    QgsFilterLineEdit,
    QgsOpacityWidget,
    QgsScaleRangeWidget,
)

from .adapters import VectorTileLabelingAdapter
from .qt_compat import Orientation, is_layer_alive, theme_icon


class BulkEditSection(QtWidgets.QWidget):
    """Collapsible, tabbed inline bulk-edit controls for selected or filtered rules."""

    def __init__(self, panel, parent=None) -> None:
        super().__init__(parent)
        self._panel = panel
        self._preview_snapshot = None
        self._preview_layer = None
        self._preview_adapter = None

        self._hsl_timer = QtCore.QTimer(self)
        self._hsl_timer.setSingleShot(True)
        self._hsl_timer.setInterval(45)
        self._hsl_timer.timeout.connect(self._apply_hsl_preview)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 2, 0, 0)
        root.setSpacing(2)

        self.group_box = QgsCollapsibleGroupBox("Bulk Edit", self)
        group_layout = QtWidgets.QVBoxLayout(self.group_box)
        group_layout.setContentsMargins(4, 4, 4, 4)
        group_layout.setSpacing(3)

        # Body Tabs
        self.tabs = QtWidgets.QTabWidget(self.group_box)
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(
            self._build_style_zoom_tab(),
            theme_icon("propertyicons/symbology.svg"),
            "Style && Zoom",
        )
        self.tabs.addTab(
            self._build_hsl_tab(),
            theme_icon("mIconColorWheel.svg"),
            "Color / HSL",
        )
        self.tabs.addTab(
            self._build_rules_tab(),
            theme_icon("mActionFilter2.svg"),
            "Rules && Filters",
        )
        group_layout.addWidget(self.tabs)
        root.addWidget(self.group_box)

    # ------------------------------------------------------------ Tab Builders
    def _build_style_zoom_tab(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(4, 6, 4, 4)
        layout.setSpacing(5)

        # Zoom row (Vector Tiles)
        self.zoom_widget = QtWidgets.QWidget()
        z_row = QtWidgets.QHBoxLayout(self.zoom_widget)
        z_row.setContentsMargins(0, 0, 0, 0)
        z_row.setSpacing(4)
        self.spin_min_zoom = QtWidgets.QSpinBox()
        self.spin_min_zoom.setRange(-1, 24)
        self.spin_min_zoom.setValue(0)
        self.spin_min_zoom.setPrefix("Min z")
        self.spin_max_zoom = QtWidgets.QSpinBox()
        self.spin_max_zoom.setRange(-1, 24)
        self.spin_max_zoom.setValue(22)
        self.spin_max_zoom.setPrefix("Max z")
        self.btn_apply_zoom = QtWidgets.QPushButton("Set Zoom")
        self.btn_apply_zoom.clicked.connect(self._apply_zoom)

        self.spin_zoom_shift = QtWidgets.QSpinBox()
        self.spin_zoom_shift.setRange(-24, 24)
        self.spin_zoom_shift.setValue(1)
        self.spin_zoom_shift.setPrefix("Shift ")
        self.btn_shift_zoom = QtWidgets.QPushButton("Shift")
        self.btn_shift_zoom.clicked.connect(self._shift_zoom)

        for w in (
            self.spin_min_zoom,
            self.spin_max_zoom,
            self.btn_apply_zoom,
            self.spin_zoom_shift,
            self.btn_shift_zoom,
        ):
            z_row.addWidget(w)
        z_row.addStretch(1)
        layout.addWidget(self.zoom_widget)

        # Scale row (Rule-Based Vector, native QGIS scale range widget)
        self.scale_container = QtWidgets.QWidget()
        s_row = QtWidgets.QHBoxLayout(self.scale_container)
        s_row.setContentsMargins(0, 0, 0, 0)
        s_row.setSpacing(4)
        self.scale_range_widget = QgsScaleRangeWidget()
        self.scale_range_widget.setScaleRange(100000.0, 0.0)
        self.btn_apply_scale = QtWidgets.QPushButton("Set Scale")
        self.btn_apply_scale.clicked.connect(self._apply_scale)
        s_row.addWidget(self.scale_range_widget, 1)
        s_row.addWidget(self.btn_apply_scale)
        layout.addWidget(self.scale_container)

        # Opacity row (native QgsOpacityWidget)
        op_row = QtWidgets.QHBoxLayout()
        op_row.setSpacing(4)
        op_row.addWidget(QtWidgets.QLabel("Opacity:"))
        self.opacity_widget = QgsOpacityWidget()
        self.opacity_widget.setOpacity(0.75)
        self.btn_apply_opacity = QtWidgets.QPushButton("Apply Opacity")
        self.btn_apply_opacity.clicked.connect(self._apply_opacity)
        op_row.addWidget(self.opacity_widget, 1)
        op_row.addWidget(self.btn_apply_opacity)
        layout.addLayout(op_row)

        # Color (native QgsColorButton), Width, and Label Buffer row
        style_row = QtWidgets.QHBoxLayout()
        style_row.setSpacing(4)
        self.btn_color_picker = QgsColorButton()
        self.btn_color_picker.setAllowOpacity(True)
        self.btn_color_picker.setColorDialogTitle("Set Symbol / Label Color")
        self.btn_color_picker.setColor(QtGui.QColor("#3366cc"))
        self.btn_color_picker.colorChanged.connect(self._apply_picked_color)
        self.btn_apply_color = QtWidgets.QPushButton("Set Color")
        self.btn_apply_color.clicked.connect(
            lambda: self._apply_picked_color(self.btn_color_picker.color())
        )
        self.spin_width_factor = QtWidgets.QDoubleSpinBox()
        self.spin_width_factor.setRange(0.05, 20.0)
        self.spin_width_factor.setSingleStep(0.1)
        self.spin_width_factor.setValue(1.0)
        self.spin_width_factor.setPrefix("Width ×")
        self.btn_scale_width = QtWidgets.QPushButton("Scale Width")
        self.btn_scale_width.clicked.connect(self._apply_width_scale)

        self.btn_buffer_on = QtWidgets.QPushButton("Buffer On")
        self.btn_buffer_on.clicked.connect(lambda: self._apply_label_buffer(True))
        self.btn_buffer_off = QtWidgets.QPushButton("Buffer Off")
        self.btn_buffer_off.clicked.connect(lambda: self._apply_label_buffer(False))

        style_row.addWidget(self.btn_color_picker)
        style_row.addWidget(self.btn_apply_color)
        style_row.addWidget(self.spin_width_factor)
        style_row.addWidget(self.btn_scale_width)
        style_row.addWidget(self.btn_buffer_on)
        style_row.addWidget(self.btn_buffer_off)
        style_row.addStretch(1)
        layout.addLayout(style_row)
        return page

    def _build_hsl_tab(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(4, 6, 4, 4)
        layout.setSpacing(4)

        form = QtWidgets.QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(3)
        self.slider_hue, self.lbl_hue = self._make_hsl_slider(-180, 180, "°")
        self.slider_sat, self.lbl_sat = self._make_hsl_slider(-100, 100, "%")
        self.slider_light, self.lbl_light = self._make_hsl_slider(-100, 100, "%")
        form.addRow("Hue:", self._slider_pair(self.slider_hue, self.lbl_hue))
        form.addRow("Sat:", self._slider_pair(self.slider_sat, self.lbl_sat))
        form.addRow("Light:", self._slider_pair(self.slider_light, self.lbl_light))
        layout.addLayout(form)

        presets_row = QtWidgets.QHBoxLayout()
        presets_row.setSpacing(4)
        for label, h, s, l in (
            ("Muted", 0, -65, 18),
            ("Dark", 0, -35, -45),
            ("Grayscale", 0, -100, 0),
        ):
            btn = QtWidgets.QPushButton(label)
            btn.clicked.connect(
                lambda _=False, hv=h, sv=s, lv=l: self.set_hsl_values(hv, sv, lv)
            )
            presets_row.addWidget(btn)
        self.chk_hsl_preview = QtWidgets.QCheckBox("Live preview")
        self.chk_hsl_preview.setChecked(True)
        self.chk_hsl_preview.toggled.connect(self._on_hsl_preview_toggled)
        self.btn_hsl_apply = QtWidgets.QPushButton("Apply HSL")
        self.btn_hsl_apply.clicked.connect(self.commit_hsl)
        self.btn_hsl_reset = QtWidgets.QPushButton("Reset")
        self.btn_hsl_reset.clicked.connect(self.revert_hsl_preview)
        presets_row.addWidget(self.chk_hsl_preview)
        presets_row.addStretch(1)
        presets_row.addWidget(self.btn_hsl_apply)
        presets_row.addWidget(self.btn_hsl_reset)
        layout.addLayout(presets_row)
        return page

    def _build_rules_tab(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(4, 6, 4, 4)
        layout.setSpacing(4)

        # Filter replace row
        f_row = QtWidgets.QHBoxLayout()
        f_row.setSpacing(4)
        self.edit_filter_find = QgsFilterLineEdit()
        self.edit_filter_find.setShowSearchIcon(False)
        self.edit_filter_find.setPlaceholderText("Filter find...")
        self.edit_filter_replace = QgsFilterLineEdit()
        self.edit_filter_replace.setShowSearchIcon(False)
        self.edit_filter_replace.setPlaceholderText("Replace with...")
        self.chk_filter_regex = QtWidgets.QCheckBox("Regex")
        self.btn_apply_filter = QtWidgets.QPushButton("Replace Filter")
        self.btn_apply_filter.clicked.connect(self._apply_filter_replace)
        f_row.addWidget(self.edit_filter_find, 1)
        f_row.addWidget(self.edit_filter_replace, 1)
        f_row.addWidget(self.chk_filter_regex)
        f_row.addWidget(self.btn_apply_filter)
        layout.addLayout(f_row)

        # Rename row
        r_row = QtWidgets.QHBoxLayout()
        r_row.setSpacing(4)
        self.edit_rename_prefix = QtWidgets.QLineEdit()
        self.edit_rename_prefix.setPlaceholderText("Prefix")
        self.edit_rename_suffix = QtWidgets.QLineEdit()
        self.edit_rename_suffix.setPlaceholderText("Suffix")
        self.edit_rename_find = QtWidgets.QLineEdit()
        self.edit_rename_find.setPlaceholderText("Name find")
        self.edit_rename_replace = QtWidgets.QLineEdit()
        self.edit_rename_replace.setPlaceholderText("Replace")
        self.btn_apply_rename = QtWidgets.QPushButton("Rename")
        self.btn_apply_rename.clicked.connect(self._apply_rename)
        r_row.addWidget(self.edit_rename_prefix, 1)
        r_row.addWidget(self.edit_rename_suffix, 1)
        r_row.addWidget(self.edit_rename_find, 1)
        r_row.addWidget(self.edit_rename_replace, 1)
        r_row.addWidget(self.btn_apply_rename)
        layout.addLayout(r_row)

        # Sublayer & structure row
        s_row = QtWidgets.QHBoxLayout()
        s_row.setSpacing(4)
        self.combo_assign_sublayer = QtWidgets.QComboBox()
        self.combo_assign_sublayer.setEditable(True)
        self.combo_assign_sublayer.setMinimumWidth(110)
        self.btn_assign_sublayer = QtWidgets.QPushButton("Set Sub-layer")
        self.btn_assign_sublayer.clicked.connect(self._apply_sublayer)

        self.btn_duplicate = QtWidgets.QToolButton()
        self.btn_duplicate.setAutoRaise(True)
        self.btn_duplicate.setIcon(theme_icon("mActionDuplicateLayer.svg"))
        self.btn_duplicate.setToolTip("Duplicate selected rules")
        self.btn_duplicate.clicked.connect(self._panel.duplicate_selected)

        self.btn_move_up = self._struct_btn(
            "mActionArrowUp.svg", "Move selected up", lambda: self._panel.move_selected("up")
        )
        self.btn_move_down = self._struct_btn(
            "mActionArrowDown.svg", "Move selected down", lambda: self._panel.move_selected("down")
        )
        self.btn_move_top = self._struct_btn(
            "mActionMoveItemsToTop.svg", "Move selected to top", lambda: self._panel.move_selected("top")
        )
        self.btn_move_bottom = self._struct_btn(
            "mActionMoveItemsToBottom.svg", "Move selected to bottom", lambda: self._panel.move_selected("bottom")
        )
        self.btn_delete = self._struct_btn(
            "mActionDeleteSelected.svg", "Delete selected rules", self._panel.delete_selected
        )

        s_row.addWidget(self.combo_assign_sublayer, 1)
        s_row.addWidget(self.btn_assign_sublayer)
        s_row.addStretch(1)
        for btn in (
            self.btn_duplicate,
            self.btn_move_up,
            self.btn_move_down,
            self.btn_move_top,
            self.btn_move_bottom,
            self.btn_delete,
        ):
            s_row.addWidget(btn)
        layout.addLayout(s_row)
        return page

    def _struct_btn(self, icon_name: str, tooltip: str, slot) -> QtWidgets.QToolButton:
        btn = QtWidgets.QToolButton(self)
        btn.setAutoRaise(True)
        btn.setIcon(theme_icon(icon_name))
        btn.setToolTip(tooltip)
        btn.clicked.connect(slot)
        return btn

    def _make_hsl_slider(self, minimum: int, maximum: int, suffix: str):
        slider = QtWidgets.QSlider(Orientation.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setValue(0)
        lbl = QtWidgets.QLabel(f"0{suffix}")
        lbl.setMinimumWidth(40)
        slider.valueChanged.connect(
            lambda v, lw=lbl, sfx=suffix: lw.setText(f"{'+' if v > 0 else ''}{v}{sfx}")
        )
        slider.valueChanged.connect(self._on_hsl_slider_changed)
        return slider, lbl

    @staticmethod
    def _slider_pair(slider: QtWidgets.QSlider, lbl: QtWidgets.QLabel) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(slider, 1)
        row.addWidget(lbl)
        return w

    def sync_context(
        self,
        adapter,
        has_layer: bool,
        sel_count: int,
        filtered_count: int,
        sublayers: Iterable[str],
    ) -> None:
        """Update enabled/visible controls to match active layer, mode, and selection."""
        self.tabs.setEnabled(has_layer)
        if not has_layer or adapter is None:
            self.group_box.setTitle("Bulk Edit")
            return

        if sel_count > 0:
            self.group_box.setTitle(f"Bulk Edit ({sel_count} selected)")
        else:
            self.group_box.setTitle(f"Bulk Edit (all {filtered_count} filtered)")

        self.zoom_widget.setVisible(adapter.uses_zoom_levels)
        self.scale_container.setVisible(not adapter.uses_zoom_levels)
        self.spin_width_factor.setVisible(adapter.supports_width_edit)
        self.btn_scale_width.setVisible(adapter.supports_width_edit)
        self.btn_buffer_on.setVisible(adapter.supports_label_buffer)
        self.btn_buffer_off.setVisible(adapter.supports_label_buffer)

        style_icon = (
            "propertyicons/labels.svg"
            if isinstance(adapter, VectorTileLabelingAdapter)
            else "propertyicons/symbology.svg"
        )
        self.tabs.setTabIcon(0, theme_icon(style_icon))

        has_sub = adapter.supports_sublayers
        self.combo_assign_sublayer.setVisible(has_sub)
        self.btn_assign_sublayer.setVisible(has_sub)
        if has_sub:
            current_txt = self.combo_assign_sublayer.currentText()
            self.combo_assign_sublayer.blockSignals(True)
            self.combo_assign_sublayer.clear()
            self.combo_assign_sublayer.addItem("")
            for sub in sorted({s for s in sublayers if s}):
                self.combo_assign_sublayer.addItem(sub)
            self.combo_assign_sublayer.setEditText(current_txt)
            self.combo_assign_sublayer.blockSignals(False)

        for btn in (
            self.btn_duplicate,
            self.btn_move_up,
            self.btn_move_down,
            self.btn_move_top,
            self.btn_move_bottom,
            self.btn_delete,
        ):
            btn.setEnabled(sel_count > 0)

    def cleanup(self) -> None:
        self._hsl_timer.stop()
        self.discard_preview_state()

    def discard_preview_state(self) -> None:
        self._hsl_timer.stop()
        self._preview_snapshot = None
        self._preview_layer = None
        self._preview_adapter = None

    # ----------------------------------------------------------- Style & Zoom
    def _apply_zoom(self) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        if not adp or lyr is None or not uids:
            return
        min_z = self.spin_min_zoom.value()
        max_z = self.spin_max_zoom.value()
        self._panel._run_mutation(
            lambda: adp.bulk_set_zoom_range(
                lyr, uids, min_z, max_z, iface=self._panel._iface
            )
        )

    def _shift_zoom(self) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        if not adp or lyr is None or not uids:
            return
        offset = self.spin_zoom_shift.value()
        if offset == 0:
            return
        self._panel._run_mutation(
            lambda: adp.bulk_set_zoom_range(
                lyr, uids, None, None, offset=offset, iface=self._panel._iface
            )
        )

    def _apply_scale(self) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        if not adp or lyr is None or not uids:
            return
        min_s = self.scale_range_widget.minimumScale()
        max_s = self.scale_range_widget.maximumScale()
        self._panel._run_mutation(
            lambda: adp.bulk_set_scale_range(
                lyr, uids, min_s, max_s, iface=self._panel._iface
            )
        )

    def _apply_opacity(self) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        if not adp or lyr is None or not uids:
            return
        op = self.opacity_widget.opacity()
        self._panel._run_mutation(
            lambda: adp.bulk_set_opacity(lyr, uids, op, iface=self._panel._iface)
        )

    def _apply_picked_color(self, color: QtGui.QColor) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        if not adp or lyr is None or not uids or not color.isValid():
            return
        self._panel._run_mutation(
            lambda: adp.bulk_transform_color(
                lyr, uids, "set", target_color=color, iface=self._panel._iface
            )
        )

    def _apply_width_scale(self) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        if not adp or lyr is None or not uids:
            return
        factor = self.spin_width_factor.value()
        self._panel._run_mutation(
            lambda: adp.bulk_scale_width(lyr, uids, factor=factor, iface=self._panel._iface)
        )

    def _apply_label_buffer(self, enabled: bool) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        if not isinstance(adp, VectorTileLabelingAdapter) or lyr is None or not uids:
            return
        self._panel._run_mutation(
            lambda: adp.bulk_set_label_buffer(lyr, uids, enabled, iface=self._panel._iface)
        )

    # --------------------------------------------------------------- HSL Live
    def set_hsl_values(self, hue_deg: int, sat_pct: int, light_pct: int) -> None:
        self.slider_hue.setValue(hue_deg)
        self.slider_sat.setValue(sat_pct)
        self.slider_light.setValue(light_pct)

    def _hsl_values(self):
        return (
            float(self.slider_hue.value()),
            self.slider_sat.value() / 100.0,
            self.slider_light.value() / 100.0,
        )

    def _has_hsl_delta(self) -> bool:
        h, s, l = self._hsl_values()
        return h != 0.0 or s != 0.0 or l != 0.0

    def _on_hsl_slider_changed(self, *_args) -> None:
        if self.chk_hsl_preview.isChecked():
            self._hsl_timer.start()

    def _on_hsl_preview_toggled(self, checked: bool) -> None:
        if checked:
            self._apply_hsl_preview()
        else:
            self._restore_hsl_snapshot_only()

    def _ensure_preview_snapshot(self) -> None:
        lyr = self._panel._current_layer
        adp = self._panel._adapter
        if lyr is None or adp is None:
            return
        if (
            self._preview_snapshot is None
            or self._preview_layer is not lyr
            or self._preview_adapter is not adp
        ):
            self._preview_snapshot = adp.capture_snapshot(lyr)
            self._preview_layer = lyr
            self._preview_adapter = adp

    def _restore_hsl_snapshot_only(self) -> None:
        if (
            self._preview_snapshot is not None
            and is_layer_alive(self._preview_layer)
            and self._preview_adapter is not None
        ):
            self._panel._populating = True
            try:
                self._preview_adapter.restore_snapshot(
                    self._preview_layer, self._preview_snapshot, iface=self._panel._iface
                )
            finally:
                self._panel._populating = False
            self.discard_preview_state()
            self._panel.reload_rules()
        else:
            self.discard_preview_state()

    def _apply_hsl_preview(self) -> None:
        lyr = self._panel._current_layer
        adp = self._panel._adapter
        uids = self._panel._target_uids_or_filtered()
        if not is_layer_alive(lyr) or adp is None or not uids:
            return
        self._ensure_preview_snapshot()
        h, s, l = self._hsl_values()
        self._panel._populating = True
        try:
            adp.restore_snapshot(lyr, self._preview_snapshot, iface=self._panel._iface)
            if self._has_hsl_delta():
                adp.bulk_adjust_hsl(
                    lyr, uids, hue_deg=h, sat_delta=s, light_delta=l, iface=self._panel._iface
                )
        finally:
            self._panel._populating = False

    def commit_hsl(self) -> None:
        """Commit current HSL slider adjustments as a single undoable step."""
        self._hsl_timer.stop()
        lyr = self._panel._current_layer
        adp = self._panel._adapter
        uids = self._panel._target_uids_or_filtered()
        if lyr is None or adp is None or not uids or not self._has_hsl_delta():
            return
        self._ensure_preview_snapshot()
        base_snap = self._preview_snapshot
        h, s, l = self._hsl_values()
        self._panel._populating = True
        try:
            adp.restore_snapshot(lyr, base_snap, iface=self._panel._iface)
            changed = adp.bulk_adjust_hsl(
                lyr, uids, hue_deg=h, sat_delta=s, light_delta=l, iface=self._panel._iface
            )
        finally:
            self._panel._populating = False
        if changed:
            self._panel._history.push(lyr.id(), adp.mode_id, base_snap)
        self.discard_preview_state()
        self._reset_sliders_silently()
        self._panel.reload_rules()

    def revert_hsl_preview(self) -> None:
        """Reset HSL sliders to 0 and restore any live preview changes."""
        self._hsl_timer.stop()
        self._reset_sliders_silently()
        self._restore_hsl_snapshot_only()

    def _reset_sliders_silently(self) -> None:
        for slider in (self.slider_hue, self.slider_sat, self.slider_light):
            slider.blockSignals(True)
            slider.setValue(0)
            slider.blockSignals(False)
        self.lbl_hue.setText("0°")
        self.lbl_sat.setText("0%")
        self.lbl_light.setText("0%")

    # -------------------------------------------------------- Rules & Filters
    def _apply_filter_replace(self) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        find_text = self.edit_filter_find.text()
        if not adp or lyr is None or not uids or not find_text:
            return
        replace_text = self.edit_filter_replace.text()
        use_regex = self.chk_filter_regex.isChecked()
        self._panel._run_mutation(
            lambda: adp.bulk_replace_filter(
                lyr, uids, find_text, replace_text, use_regex=use_regex, iface=self._panel._iface
            )
        )

    def _apply_rename(self) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        if not adp or lyr is None or not uids:
            return
        prefix = self.edit_rename_prefix.text()
        suffix = self.edit_rename_suffix.text()
        find_text = self.edit_rename_find.text()
        replace_text = self.edit_rename_replace.text()
        self._panel._run_mutation(
            lambda: adp.bulk_rename(
                lyr,
                uids,
                prefix=prefix,
                suffix=suffix,
                find_text=find_text,
                replace_text=replace_text,
                iface=self._panel._iface,
            )
        )

    def _apply_sublayer(self) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        if not adp or not adp.supports_sublayers or lyr is None or not uids:
            return
        name = self.combo_assign_sublayer.currentText()
        self._panel._run_mutation(
            lambda: adp.bulk_set_sublayer(lyr, uids, name, iface=self._panel._iface)
        )
