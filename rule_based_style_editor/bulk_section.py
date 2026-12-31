"""Collapsible inline Bulk Edit section displayed below the rule tree."""

from __future__ import annotations

from collections.abc import Iterable

from qgis.gui import (
    QgsCollapsibleGroupBox,
    QgsColorButton,
    QgsDoubleSpinBox,
    QgsFilterLineEdit,
    QgsOpacityWidget,
    QgsScaleRangeWidget,
    QgsSpinBox,
)
from qgis.PyQt import QtCore, QtGui, QtWidgets

from .qt_compat import Orientation, is_layer_alive, is_qt_deleted, theme_icon


class BulkEditSection(QtWidgets.QWidget):
    """Collapsible, tabbed inline bulk-edit controls for selected or filtered rules."""

    def __init__(self, panel, parent=None) -> None:
        super().__init__(parent)
        self._panel = panel
        self._preview_snapshot = None
        self._preview_layer = None
        self._preview_adapter = None
        self._font_sync_key: tuple[str, str] | None = None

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

        # Zoom rows (Vector Tiles, split into two compact rows for narrow docks)
        self.zoom_widget = QtWidgets.QWidget()
        z_vbox = QtWidgets.QVBoxLayout(self.zoom_widget)
        z_vbox.setContentsMargins(0, 0, 0, 0)
        z_vbox.setSpacing(4)

        z_row1 = QtWidgets.QHBoxLayout()
        z_row1.setContentsMargins(0, 0, 0, 0)
        z_row1.setSpacing(4)
        self.spin_min_zoom = self._make_spin_box(-1, 24, 0, "Min z")
        self.spin_max_zoom = self._make_spin_box(-1, 24, 22, "Max z")
        self.btn_apply_zoom = QtWidgets.QPushButton("Set Zoom")
        self.btn_apply_zoom.clicked.connect(self._apply_zoom)
        z_row1.addWidget(self.spin_min_zoom, 1)
        z_row1.addWidget(self.spin_max_zoom, 1)
        z_row1.addWidget(self.btn_apply_zoom)

        z_row2 = QtWidgets.QHBoxLayout()
        z_row2.setContentsMargins(0, 0, 0, 0)
        z_row2.setSpacing(4)
        self.spin_zoom_shift = self._make_spin_box(-24, 24, 1, "Shift ")
        self.btn_shift_zoom = QtWidgets.QPushButton("Shift")
        self.btn_shift_zoom.clicked.connect(self._shift_zoom)
        z_row2.addWidget(self.spin_zoom_shift)
        z_row2.addWidget(self.btn_shift_zoom)
        z_row2.addStretch(1)

        z_vbox.addLayout(z_row1)
        z_vbox.addLayout(z_row2)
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

        # Color (native QgsColorButton), Width, and Label toggle rows
        color_row = QtWidgets.QHBoxLayout()
        color_row.setSpacing(4)
        self.btn_color_picker = QgsColorButton()
        self.btn_color_picker.setAllowOpacity(True)
        self.btn_color_picker.setColorDialogTitle("Set Symbol / Label Color")
        self.btn_color_picker.setColor(QtGui.QColor("#3366cc"))
        self.btn_color_picker.colorChanged.connect(self._apply_picked_color)
        self.btn_apply_color = QtWidgets.QPushButton("Set Color")
        self.btn_apply_color.clicked.connect(
            lambda: self._apply_picked_color(self.btn_color_picker.color())
        )
        color_row.addWidget(self.btn_color_picker)
        color_row.addWidget(self.btn_apply_color)
        color_row.addStretch(1)
        layout.addLayout(color_row)

        label_toggles_row = QtWidgets.QHBoxLayout()
        label_toggles_row.setSpacing(4)
        self.btn_buffer_on = QtWidgets.QPushButton("Buffer On")
        self.btn_buffer_on.clicked.connect(lambda: self._apply_label_buffer(True))
        self.btn_buffer_off = QtWidgets.QPushButton("Buffer Off")
        self.btn_buffer_off.clicked.connect(lambda: self._apply_label_buffer(False))
        self.btn_html_on = QtWidgets.QPushButton("HTML On")
        self.btn_html_on.setToolTip("Enable Allow HTML formatting on selected label rules")
        self.btn_html_on.clicked.connect(lambda: self._apply_label_html(True))
        self.btn_html_off = QtWidgets.QPushButton("HTML Off")
        self.btn_html_off.setToolTip("Disable Allow HTML formatting on selected label rules")
        self.btn_html_off.clicked.connect(lambda: self._apply_label_html(False))
        label_toggles_row.addWidget(self.btn_buffer_on)
        label_toggles_row.addWidget(self.btn_buffer_off)
        label_toggles_row.addWidget(self.btn_html_on)
        label_toggles_row.addWidget(self.btn_html_off)
        label_toggles_row.addStretch(1)
        layout.addLayout(label_toggles_row)

        width_row = QtWidgets.QHBoxLayout()
        width_row.setSpacing(4)
        self.spin_width_factor = QgsDoubleSpinBox()
        self.spin_width_factor.setShowClearButton(False)
        self.spin_width_factor.setRange(0.05, 20.0)
        self.spin_width_factor.setSingleStep(0.1)
        self.spin_width_factor.setValue(1.0)
        self.spin_width_factor.setPrefix("Width ×")
        self.btn_scale_width = QtWidgets.QPushButton("Scale Width")
        self.btn_scale_width.clicked.connect(self._apply_width_scale)
        width_row.addWidget(self.spin_width_factor)
        width_row.addWidget(self.btn_scale_width)
        width_row.addStretch(1)
        layout.addLayout(width_row)

        # Quick Font, Size scaling, and Copy / Apply Text Style rows (Labeling modes)
        self.label_style_container = QtWidgets.QWidget()
        ls_vbox = QtWidgets.QVBoxLayout(self.label_style_container)
        ls_vbox.setContentsMargins(0, 0, 0, 0)
        ls_vbox.setSpacing(4)

        font_row = QtWidgets.QHBoxLayout()
        font_row.setContentsMargins(0, 0, 0, 0)
        font_row.setSpacing(4)
        self.combo_font_family = QtWidgets.QFontComboBox()
        self.combo_font_family.setCurrentFont(QtWidgets.QApplication.font())
        self.combo_font_family.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.combo_font_family.setMinimumContentsLength(10)
        self.btn_apply_font = QtWidgets.QPushButton("Set Font")
        self.btn_apply_font.clicked.connect(self._apply_font_family)
        font_row.addWidget(self.combo_font_family, 1)
        font_row.addWidget(self.btn_apply_font)
        ls_vbox.addLayout(font_row)

        size_row = QtWidgets.QHBoxLayout()
        size_row.setContentsMargins(0, 0, 0, 0)
        size_row.setSpacing(4)
        self.spin_font_size_factor = QgsDoubleSpinBox()
        self.spin_font_size_factor.setShowClearButton(False)
        self.spin_font_size_factor.setRange(0.1, 10.0)
        self.spin_font_size_factor.setSingleStep(0.1)
        self.spin_font_size_factor.setValue(1.0)
        self.spin_font_size_factor.setPrefix("Size ×")
        self.btn_scale_font_size = QtWidgets.QPushButton("Scale Size")
        self.btn_scale_font_size.clicked.connect(self._apply_font_size_scale)
        size_row.addWidget(self.spin_font_size_factor)
        size_row.addWidget(self.btn_scale_font_size)
        size_row.addStretch(1)
        ls_vbox.addLayout(size_row)

        style_row = QtWidgets.QHBoxLayout()
        style_row.setContentsMargins(0, 0, 0, 0)
        style_row.setSpacing(4)
        self.btn_copy_text_style = QtWidgets.QPushButton("Copy Style")
        self.btn_copy_text_style.setToolTip("Copy label & text style from the first selected rule")
        self.btn_copy_text_style.clicked.connect(self._panel.copy_selected_text_style)
        self.btn_apply_text_style = QtWidgets.QPushButton("Apply Label / Text Style...")
        self.btn_apply_text_style.clicked.connect(self._panel.open_text_style_dialog)
        style_row.addWidget(self.btn_copy_text_style)
        style_row.addWidget(self.btn_apply_text_style)
        style_row.addStretch(1)
        ls_vbox.addLayout(style_row)

        layout.addWidget(self.label_style_container)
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
        for label, h, s, light in (
            ("Muted", 0, -65, 18),
            ("Dark", 0, -35, -45),
            ("Grayscale", 0, -100, 0),
        ):
            btn = QtWidgets.QPushButton(label)
            btn.clicked.connect(
                lambda _=False, hv=h, sv=s, lv=light: self.set_hsl_values(hv, sv, lv)
            )
            presets_row.addWidget(btn)
        presets_row.addStretch(1)
        layout.addLayout(presets_row)

        actions_row = QtWidgets.QHBoxLayout()
        actions_row.setSpacing(4)
        self.chk_hsl_preview = QtWidgets.QCheckBox("Live preview")
        self.chk_hsl_preview.setChecked(True)
        self.chk_hsl_preview.toggled.connect(self._on_hsl_preview_toggled)
        self.btn_hsl_apply = QtWidgets.QPushButton("Apply HSL")
        self.btn_hsl_apply.clicked.connect(self.commit_hsl)
        self.btn_hsl_reset = QtWidgets.QPushButton("Reset")
        self.btn_hsl_reset.clicked.connect(self.revert_hsl_preview)
        actions_row.addWidget(self.chk_hsl_preview)
        actions_row.addStretch(1)
        actions_row.addWidget(self.btn_hsl_apply)
        actions_row.addWidget(self.btn_hsl_reset)
        layout.addLayout(actions_row)
        return page

    def _build_rules_tab(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(4, 6, 4, 4)
        layout.setSpacing(4)

        # Filter replace row
        f_row = QtWidgets.QHBoxLayout()
        f_row.setSpacing(4)
        self.edit_filter_find = self._make_filter_input("Filter find...")
        self.edit_filter_replace = self._make_filter_input("Replace with...")
        self.chk_filter_regex = QtWidgets.QCheckBox("Regex")
        self.btn_apply_filter = QtWidgets.QPushButton("Replace Filter")
        self.btn_apply_filter.clicked.connect(self._apply_filter_replace)
        f_row.addWidget(self.edit_filter_find, 1)
        f_row.addWidget(self.edit_filter_replace, 1)
        f_row.addWidget(self.chk_filter_regex)
        f_row.addWidget(self.btn_apply_filter)
        layout.addLayout(f_row)

        # Rename rows (split into two compact rows)
        r_row1 = QtWidgets.QHBoxLayout()
        r_row1.setSpacing(4)
        self.edit_rename_prefix = self._make_filter_input("Prefix")
        self.edit_rename_suffix = self._make_filter_input("Suffix")
        r_row1.addWidget(self.edit_rename_prefix, 1)
        r_row1.addWidget(self.edit_rename_suffix, 1)
        layout.addLayout(r_row1)

        r_row2 = QtWidgets.QHBoxLayout()
        r_row2.setSpacing(4)
        self.edit_rename_find = self._make_filter_input("Name find")
        self.edit_rename_replace = self._make_filter_input("Replace")
        self.btn_apply_rename = QtWidgets.QPushButton("Rename")
        self.btn_apply_rename.clicked.connect(self._apply_rename)
        r_row2.addWidget(self.edit_rename_find, 1)
        r_row2.addWidget(self.edit_rename_replace, 1)
        r_row2.addWidget(self.btn_apply_rename)
        layout.addLayout(r_row2)

        sub_row = QtWidgets.QHBoxLayout()
        sub_row.setSpacing(4)
        self.combo_assign_sublayer = QtWidgets.QComboBox()
        self.combo_assign_sublayer.setEditable(True)
        self.combo_assign_sublayer.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.combo_assign_sublayer.setMinimumContentsLength(7)
        self.btn_assign_sublayer = QtWidgets.QPushButton("Set Sub-layer")
        self.btn_assign_sublayer.clicked.connect(self._apply_sublayer)
        sub_row.addWidget(self.combo_assign_sublayer, 1)
        sub_row.addWidget(self.btn_assign_sublayer)
        layout.addLayout(sub_row)

        struct_bar = QtWidgets.QToolBar(self)
        struct_bar.setMovable(False)
        struct_bar.setFloatable(False)
        struct_bar.setIconSize(QtCore.QSize(16, 16))
        struct_bar.setStyleSheet("QToolBar { border: 0px; spacing: 2px; padding: 0px; }")

        self.btn_duplicate = self._struct_btn(
            "mActionDuplicateLayer.svg", "Duplicate selected rules", self._panel.duplicate_selected
        )

        self.btn_move_up = self._struct_btn(
            "mActionArrowUp.svg", "Move selected up", lambda: self._panel.move_selected("up")
        )
        self.btn_move_down = self._struct_btn(
            "mActionArrowDown.svg", "Move selected down", lambda: self._panel.move_selected("down")
        )
        self.btn_move_top = self._struct_btn(
            "mActionMoveItemsToTop.svg",
            "Move selected to top",
            lambda: self._panel.move_selected("top"),
        )
        self.btn_move_bottom = self._struct_btn(
            "mActionMoveItemsToBottom.svg",
            "Move selected to bottom",
            lambda: self._panel.move_selected("bottom"),
        )
        self.btn_delete = self._struct_btn(
            "mActionDeleteSelected.svg", "Delete selected rules", self._panel.delete_selected
        )

        for btn in (
            self.btn_duplicate,
            self.btn_move_up,
            self.btn_move_down,
            self.btn_move_top,
            self.btn_move_bottom,
            self.btn_delete,
        ):
            struct_bar.addWidget(btn)
        layout.addWidget(struct_bar)
        return page

    @staticmethod
    def _make_spin_box(min_val: int, max_val: int, value: int, prefix: str) -> QgsSpinBox:
        spin = QgsSpinBox()
        spin.setShowClearButton(False)
        spin.setRange(min_val, max_val)
        spin.setValue(value)
        spin.setPrefix(prefix)
        return spin

    @staticmethod
    def _make_filter_input(placeholder: str) -> QgsFilterLineEdit:
        edit = QgsFilterLineEdit()
        edit.setShowSearchIcon(False)
        edit.setShowClearButton(True)
        edit.setPlaceholderText(placeholder)
        return edit

    def _struct_btn(self, icon_name: str, tooltip: str, slot) -> QtWidgets.QToolButton:
        btn = QtWidgets.QToolButton(self)
        btn.setAutoRaise(True)
        btn.setIconSize(QtCore.QSize(16, 16))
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
        self.tabs.setEnabled(has_layer and (sel_count > 0 or filtered_count > 0))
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
        self.btn_html_on.setVisible(adapter.is_labeling)
        self.btn_html_off.setVisible(adapter.is_labeling)
        self.label_style_container.setVisible(adapter.is_labeling)
        self.btn_copy_text_style.setEnabled(adapter.is_labeling and sel_count > 0)
        if adapter.is_labeling and is_layer_alive(self._panel._current_layer):
            sync_key = (self._panel._current_layer.id(), adapter.mode_id)
            if self._font_sync_key != sync_key:
                self._font_sync_key = sync_key
                for rec in self._panel._all_records:
                    fmt = adapter.get_rule_text_format(self._panel._current_layer, rec.uid)
                    if fmt is not None and fmt.font().family():
                        self.combo_font_family.blockSignals(True)
                        self.combo_font_family.setCurrentFont(fmt.font())
                        self.combo_font_family.blockSignals(False)
                        break

        style_icon = (
            "propertyicons/labels.svg" if adapter.is_labeling else "propertyicons/symbology.svg"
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
        self._font_sync_key: tuple[str, str] | None = None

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
            lambda: adp.bulk_set_zoom_range(lyr, uids, min_z, max_z, iface=self._panel._iface)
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
            lambda: adp.bulk_set_scale_range(lyr, uids, min_s, max_s, iface=self._panel._iface)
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
        if adp is None or not adp.supports_label_buffer or not is_layer_alive(lyr) or not uids:
            return
        self._panel._run_mutation(
            lambda: adp.bulk_set_label_buffer(lyr, uids, enabled, iface=self._panel._iface)
        )

    def _apply_label_html(self, enabled: bool) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        if adp is None or not adp.is_labeling or not is_layer_alive(lyr) or not uids:
            return
        self._panel._run_mutation(
            lambda: adp.bulk_set_label_html(lyr, uids, enabled, iface=self._panel._iface)
        )

    def _apply_font_family(self) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        family = self.combo_font_family.currentFont().family()
        if adp is None or not adp.is_labeling or not is_layer_alive(lyr) or not uids or not family:
            return
        self._panel._run_mutation(
            lambda: adp.bulk_set_label_font(
                lyr, uids, family, clear_data_defined=True, iface=self._panel._iface
            )
        )

    def _apply_font_size_scale(self) -> None:
        adp = self._panel._adapter
        lyr = self._panel._current_layer
        uids = self._panel._target_uids_or_filtered()
        factor = self.spin_font_size_factor.value()
        if adp is None or not adp.is_labeling or not is_layer_alive(lyr) or not uids:
            return
        self._panel._run_mutation(
            lambda: adp.bulk_scale_label_size(lyr, uids, factor, iface=self._panel._iface)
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
        h, s, light = self._hsl_values()
        return h != 0.0 or s != 0.0 or light != 0.0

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
        if self._panel._cleaned_up or is_qt_deleted(self):
            return
        lyr = self._panel._current_layer
        adp = self._panel._adapter
        uids = self._panel._target_uids_or_filtered()
        if not is_layer_alive(lyr) or adp is None or not uids:
            return
        self._ensure_preview_snapshot()
        h, s, light = self._hsl_values()
        self._panel._populating = True
        try:
            adp.restore_snapshot(lyr, self._preview_snapshot, iface=self._panel._iface)
            if self._has_hsl_delta():
                adp.bulk_adjust_hsl(
                    lyr, uids, hue_deg=h, sat_delta=s, light_delta=light, iface=self._panel._iface
                )
        finally:
            self._panel._populating = False

    def commit_hsl(self) -> None:
        """Commit current HSL slider adjustments as a single undoable step."""
        self._hsl_timer.stop()
        if self._panel._cleaned_up or is_qt_deleted(self):
            return
        lyr = self._panel._current_layer
        adp = self._panel._adapter
        uids = self._panel._target_uids_or_filtered()
        if not is_layer_alive(lyr) or adp is None or not uids or not self._has_hsl_delta():
            return
        self._ensure_preview_snapshot()
        base_snap = self._preview_snapshot
        h, s, light = self._hsl_values()
        self._panel._populating = True
        try:
            adp.restore_snapshot(lyr, base_snap, iface=self._panel._iface)
            changed = adp.bulk_adjust_hsl(
                lyr, uids, hue_deg=h, sat_delta=s, light_delta=light, iface=self._panel._iface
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
