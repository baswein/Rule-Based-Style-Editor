"""Dockable standalone panel for bulk rule visibility and symbology editing."""

from __future__ import annotations

from collections import defaultdict

from qgis.core import QgsProject, QgsStyle
from qgis.gui import (
    QgsDockWidget,
    QgsFilterLineEdit,
    QgsPanelWidget,
    QgsPanelWidgetStack,
    QgsSymbolSelectorWidget,
    QgsSymbolWidgetContext,
    QgsTextFormatPanelWidget,
)
from qgis.PyQt import QtCore, QtGui, QtWidgets

from .adapters import (
    BaseRuleAdapter,
    RuleRecord,
    adapters_for_layer,
    compute_canvas_zoom,
)
from .bulk_dialogs import (
    ApplyTextStyleDialog,
    BulkRenameDialog,
    FilterReplaceDialog,
    HslColorDialog,
    PresetDialog,
    ScaleRangeDialog,
    SymbolStyleDialog,
    ZoomRangeDialog,
    prompt_sublayer_name,
)
from .bulk_section import BulkEditSection
from .inspect_tool import RuleInspectMapTool, summarize_inspected
from .presets import LayerStateManager, UndoHistory
from .qt_compat import (
    CheckState,
    ContextMenuPolicy,
    DialogCode,
    ItemDataRole,
    ItemFlag,
    KeyboardModifier,
    ResizeMode,
    SelectionBehavior,
    SelectionMode,
    event_pos,
    exec_dialog,
    is_layer_alive,
    is_qt_deleted,
    is_vector_layer,
    is_vector_tile_layer,
    theme_icon,
)

ROLE_UID = int(ItemDataRole.UserRole) + 1
ROLE_IS_GROUP = int(ItemDataRole.UserRole) + 2
ROLE_GROUP_UIDS = int(ItemDataRole.UserRole) + 3


def _format_zoom_scale(rec: RuleRecord, uses_zoom: bool) -> str:
    """Format zoom level bounds or scale denominators concisely."""
    if uses_zoom:
        lo = "any" if rec.min_zoom < 0 else str(rec.min_zoom)
        hi = "any" if rec.max_zoom < 0 else str(rec.max_zoom)
        return f"z{lo}–{hi}" if (rec.min_zoom >= 0 or rec.max_zoom >= 0) else "all zooms"
    if rec.min_scale <= 0 and rec.max_scale <= 0:
        return "all scales"
    lo = "∞" if rec.min_scale <= 0 else f"1:{int(round(rec.min_scale)):,}"
    hi = "0" if rec.max_scale <= 0 else f"1:{int(round(rec.max_scale)):,}"
    return f"{lo} – {hi}"


class RuleEditorDockWidget(QgsDockWidget):
    """Standalone dockable editor for Vector Tile and Rule-Based Vector rules."""

    def __init__(self, iface=None, parent=None) -> None:
        super().__init__("Rule Based Style Editor", parent)
        self.setObjectName("RuleBasedStyleEditorDock")
        self._iface = iface
        self._history = UndoHistory()
        self._current_layer = None
        self._current_layer_id: str | None = None
        self._connected_layer = None
        self._adapters: list[BaseRuleAdapter] = []
        self._adapter: BaseRuleAdapter | None = None
        self._all_records: list[RuleRecord] = []
        self._visible_records: list[RuleRecord] = []
        self._populating = False
        self._cleaned_up = False
        self._initial_loaded = False
        self._group_expand_state: dict[str, bool] = {}
        self._pending_checks: list[tuple] = []
        self._inspected_uids: set[str] | None = None
        self._inspect_tool: RuleInspectMapTool | None = None
        self._prev_map_tool = None
        self._active_editor_state: dict | None = None
        self._copied_text_format = None
        self._copied_text_style_label: str = ""

        self._check_timer = QtCore.QTimer(self)
        self._check_timer.setSingleShot(True)
        self._check_timer.setInterval(0)
        self._check_timer.timeout.connect(self._flush_pending_checks)

        self._reload_timer = QtCore.QTimer(self)
        self._reload_timer.setSingleShot(True)
        self._reload_timer.setInterval(20)
        self._reload_timer.timeout.connect(self._on_scheduled_reload)

        self._layer_refresh_timer = QtCore.QTimer(self)
        self._layer_refresh_timer.setSingleShot(True)
        self._layer_refresh_timer.setInterval(20)
        self._layer_refresh_timer.timeout.connect(self._on_scheduled_layer_refresh)

        self._build_ui()
        self._connect_signals()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._initial_loaded and not self._cleaned_up:
            QtCore.QTimer.singleShot(0, self.ensure_loaded)

    def ensure_loaded(self) -> None:
        """Populate layers/rules lazily once the dock becomes visible."""
        if self._initial_loaded or self._cleaned_up or is_qt_deleted(self):
            return
        self.refresh_layer_list(select_active=True)

    # ------------------------------------------------------------------ UI setup
    def _build_ui(self) -> None:
        self.panel_stack = QgsPanelWidgetStack(self)
        self.main_panel = QgsPanelWidget(self.panel_stack)
        self.main_panel.setPanelTitle("Rules")
        root = QtWidgets.QVBoxLayout(self.main_panel)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(5)

        # 1. Layer Selection Row
        top_row = QtWidgets.QHBoxLayout()
        top_row.setSpacing(3)
        self.combo_layer = QtWidgets.QComboBox()
        self._configure_compact_combo(self.combo_layer, min_chars=8)

        self.btn_follow_active = self._make_icon_btn(
            "mIconSnappingActiveLayer.svg",
            "Follow",
            "Automatically follow the active layer in the Layers panel",
            checkable=True,
            checked=True,
        )
        self.btn_undo = self._make_icon_btn("mActionUndo.svg", "Undo", "Undo last bulk rule change")
        self.btn_redo = self._make_icon_btn("mActionRedo.svg", "Redo", "Redo rule change")
        self.btn_refresh = self._make_icon_btn(
            "mActionRefresh.svg", "Refresh", "Reload rules from layer"
        )

        top_row.addWidget(self.combo_layer, 1)
        top_row.addWidget(self.btn_follow_active)
        top_row.addWidget(self.btn_undo)
        top_row.addWidget(self.btn_redo)
        top_row.addWidget(self.btn_refresh)
        root.addLayout(top_row)

        # 1b. Mode Tabs (Symbology / Labels / Rule-Based)
        self.mode_tabs = QtWidgets.QTabBar()
        self.mode_tabs.setExpanding(False)
        self.mode_tabs.setDrawBase(True)
        self.mode_tabs.setIconSize(self._qgis_icon_size())
        self.mode_tabs.setVisible(False)
        root.addWidget(self.mode_tabs)

        # 2. Search & Filter Rows (split into two compact rows for narrow docks)
        search_row = QtWidgets.QHBoxLayout()
        search_row.setSpacing(3)
        self.edit_search = QgsFilterLineEdit()
        self.edit_search.setShowSearchIcon(True)
        self.edit_search.setShowClearButton(True)
        self.edit_search.setPlaceholderText("Filter by name, sub-layer, or expression...")

        self.chk_group_sublayer = self._make_icon_btn(
            "mActionGroupItems.svg",
            "Group",
            "Group vector tile rules by sub-layer",
            checkable=True,
            checked=True,
        )
        search_row.addWidget(self.edit_search, 1)
        search_row.addWidget(self.chk_group_sublayer)
        root.addLayout(search_row)

        filter_row = QtWidgets.QHBoxLayout()
        filter_row.setSpacing(3)

        self.combo_sublayer = QtWidgets.QComboBox()
        self._configure_compact_combo(self.combo_sublayer, min_chars=7)
        self.combo_sublayer.setToolTip("Filter by vector tile sub-layer")

        self.combo_geom = QtWidgets.QComboBox()
        self._configure_compact_combo(self.combo_geom, min_chars=6)
        self.combo_geom.addItem("All Geom", "all")
        self.combo_geom.addItem("Point", "Point")
        self.combo_geom.addItem("Line", "Line")
        self.combo_geom.addItem("Polygon", "Polygon")

        self.combo_state = QtWidgets.QComboBox()
        self._configure_compact_combo(self.combo_state, min_chars=6)
        self.combo_state.addItem("All States", "all")
        self.combo_state.addItem("Enabled Only", "enabled")
        self.combo_state.addItem("Disabled Only", "disabled")
        self.combo_state.addItem("Active at View", "view")

        filter_row.addWidget(self.combo_sublayer, 1)
        filter_row.addWidget(self.combo_geom)
        filter_row.addWidget(self.combo_state)
        root.addLayout(filter_row)

        # 3. Layers-Panel-Style Visibility & Themes/Layer States Toolbar
        vis_toolbar = self._make_qgis_toolbar()
        self.btn_visibility = self._make_icon_btn(
            "mActionShowAllLayers.svg",
            "Visibility",
            "Bulk visibility actions and saved Layer States",
            text_beside_icon=True,
        )
        self.btn_visibility.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_visibility = QtWidgets.QMenu(self.btn_visibility)
        self.menu_visibility.aboutToShow.connect(self._populate_visibility_menu)
        self.btn_visibility.setMenu(self.menu_visibility)

        self.btn_inspect = self._make_icon_btn(
            "mActionIdentify.svg",
            "Inspect",
            "Click features on the map canvas to highlight and filter matching rules",
            checkable=True,
            checked=False,
            text_beside_icon=True,
        )
        self.btn_inspect.toggled.connect(self._on_inspect_toggled)

        vis_toolbar.addWidget(self.btn_visibility)
        vis_toolbar.addSeparator()
        vis_toolbar.addWidget(self.btn_inspect)
        root.addWidget(vis_toolbar)

        # 3b. Inspect Result Banner (hidden until canvas inspect is used)
        self.inspect_banner = QtWidgets.QFrame()
        self.inspect_banner.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        banner_row = QtWidgets.QHBoxLayout(self.inspect_banner)
        banner_row.setContentsMargins(6, 3, 6, 3)
        banner_row.setSpacing(4)
        self.lbl_inspect = QtWidgets.QLabel()
        self.lbl_inspect.setWordWrap(False)
        self.lbl_inspect.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred
        )
        self.chk_filter_inspected = QtWidgets.QCheckBox("Filter to matches")
        self.chk_filter_inspected.setChecked(True)
        self.chk_filter_inspected.toggled.connect(self.apply_filters)
        self.btn_clear_inspect = QtWidgets.QToolButton()
        self.btn_clear_inspect.setText("Clear")
        self.btn_clear_inspect.setAutoRaise(True)
        self.btn_clear_inspect.clicked.connect(self.clear_inspect_filter)
        banner_row.addWidget(self.lbl_inspect, 1)
        banner_row.addWidget(self.chk_filter_inspected)
        banner_row.addWidget(self.btn_clear_inspect)
        self.inspect_banner.setVisible(False)
        root.addWidget(self.inspect_banner)

        # 4. Rules Tree
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setColumnCount(5)
        self.tree.setHeaderLabels(["Rule", "Sub-layer / Style", "Geom", "Zoom / Scale", "Filter"])
        self.tree.setSelectionMode(SelectionMode.ExtendedSelection)
        self.tree.setSelectionBehavior(SelectionBehavior.SelectRows)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setContextMenuPolicy(ContextMenuPolicy.CustomContextMenu)
        header = self.tree.header()
        header.setSectionResizeMode(0, ResizeMode.Interactive)
        header.setSectionResizeMode(1, ResizeMode.Interactive)
        header.setSectionResizeMode(2, ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, ResizeMode.Stretch)
        self.tree.setColumnWidth(0, 210)
        self.tree.setColumnWidth(1, 120)
        root.addWidget(self.tree, 1)

        # 5. Inline Bulk Edit Section + Status Bar
        self.bulk_section = BulkEditSection(self, parent=self.main_panel)
        root.addWidget(self.bulk_section)

        self.lbl_status = QtWidgets.QLabel("No supported layer selected")
        self.lbl_status.setAlignment(
            QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter
        )
        root.addWidget(self.lbl_status)

        self.panel_stack.setMainPanel(self.main_panel)
        self.setWidget(self.panel_stack)

    @staticmethod
    def _configure_compact_combo(combo: QtWidgets.QComboBox, min_chars: int = 7) -> None:
        combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        combo.setMinimumContentsLength(min_chars)

    def _qgis_icon_size(self) -> QtCore.QSize:
        # Keep dock/tab icons compact (16x16) instead of main-toolbar size.
        return QtCore.QSize(16, 16)

    def _make_qgis_toolbar(self) -> QtWidgets.QToolBar:
        bar = QtWidgets.QToolBar(self)
        bar.setMovable(False)
        bar.setFloatable(False)
        bar.setIconSize(self._qgis_icon_size())
        bar.setStyleSheet("QToolBar { border: 0px; spacing: 2px; padding: 0px; }")
        return bar

    def _make_icon_btn(
        self,
        icon_name: str,
        text: str,
        tooltip: str,
        checkable: bool = False,
        checked: bool = False,
        text_beside_icon: bool = False,
    ) -> QtWidgets.QToolButton:
        btn = QtWidgets.QToolButton(self)
        btn.setAutoRaise(True)
        btn.setIconSize(self._qgis_icon_size())
        icon = theme_icon(icon_name)
        if not icon.isNull():
            btn.setIcon(icon)
        btn.setText(text)
        btn.setToolTip(tooltip)
        if text_beside_icon or icon.isNull():
            btn.setToolButtonStyle(
                QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon
                if not icon.isNull()
                else QtCore.Qt.ToolButtonStyle.ToolButtonTextOnly
            )
        else:
            btn.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly)
        if checkable:
            btn.setCheckable(True)
            btn.setChecked(checked)
        return btn

    def _connect_signals(self) -> None:
        self.combo_layer.currentIndexChanged.connect(self._on_layer_combo_changed)
        self.mode_tabs.currentChanged.connect(self._on_mode_changed)
        self.btn_follow_active.toggled.connect(self._on_follow_toggled)
        self.btn_undo.clicked.connect(self.undo)
        self.btn_redo.clicked.connect(self.redo)
        self.btn_refresh.clicked.connect(self.reload_rules)

        self.edit_search.textChanged.connect(self.apply_filters)
        self.combo_sublayer.currentIndexChanged.connect(self.apply_filters)
        self.combo_geom.currentIndexChanged.connect(self.apply_filters)
        self.combo_state.currentIndexChanged.connect(self.apply_filters)
        self.chk_group_sublayer.toggled.connect(self.apply_filters)

        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemSelectionChanged.connect(self._update_status_and_buttons)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        self.tree.viewport().installEventFilter(self)

        project = QgsProject.instance()
        project.layersAdded.connect(self._on_project_layers_changed)
        project.layersWillBeRemoved.connect(self._on_layers_will_be_removed)
        project.layersRemoved.connect(self._on_project_layers_changed)

        if self._iface is not None:
            self._iface.currentLayerChanged.connect(self._on_iface_current_layer_changed)
            canvas = self._iface.mapCanvas()
            if canvas is not None:
                canvas.scaleChanged.connect(self._on_canvas_scale_changed)

    def cleanup(self) -> None:
        """Disconnect QGIS project/canvas/layer signals cleanly on plugin unload."""
        self._cleaned_up = True
        self._check_timer.stop()
        self._reload_timer.stop()
        self._layer_refresh_timer.stop()
        self._pending_checks.clear()
        if hasattr(self, "bulk_section"):
            self.bulk_section.cleanup()
        self._close_sub_panels(commit_history=False)
        self._deactivate_inspect_tool()
        if not is_qt_deleted(self._inspect_tool):
            for sig_name, slot in (
                ("featuresInspected", self.apply_inspected_features),
                ("toolDeactivated", self._on_inspect_tool_deactivated),
            ):
                sig = getattr(self._inspect_tool, sig_name, None)
                if sig is not None:
                    try:
                        sig.disconnect(slot)
                    except (TypeError, RuntimeError):
                        pass
            try:
                self._inspect_tool.deleteLater()
            except RuntimeError:
                pass
        self._inspect_tool = None
        self._disconnect_layer_signals()
        project = QgsProject.instance()
        if not is_qt_deleted(project):
            for sig, slot in (
                (project.layersAdded, self._on_project_layers_changed),
                (project.layersWillBeRemoved, self._on_layers_will_be_removed),
                (project.layersRemoved, self._on_project_layers_changed),
            ):
                try:
                    sig.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
        if not is_qt_deleted(self._iface):
            try:
                self._iface.currentLayerChanged.disconnect(self._on_iface_current_layer_changed)
            except (TypeError, RuntimeError):
                pass
            try:
                canvas = self._iface.mapCanvas()
            except (AttributeError, RuntimeError):
                canvas = None
            if not is_qt_deleted(canvas):
                try:
                    canvas.scaleChanged.disconnect(self._on_canvas_scale_changed)
                except (TypeError, RuntimeError):
                    pass
        if hasattr(self, "tree") and not is_qt_deleted(self.tree):
            try:
                self.tree.blockSignals(True)
                self.tree.clear()
            except RuntimeError:
                pass
            finally:
                try:
                    self.tree.blockSignals(False)
                except RuntimeError:
                    pass

    # ------------------------------------------------------------- Layer & Mode
    def _disconnect_layer_signals(self) -> None:
        layer = self._connected_layer
        self._connected_layer = None
        if is_qt_deleted(layer):
            return
        for sig_name in ("rendererChanged", "styleChanged"):
            try:
                sig = getattr(layer, sig_name, None)
                if sig is not None:
                    sig.disconnect(self._on_external_layer_style_changed)
            except (TypeError, RuntimeError):
                pass

    def _connect_layer_signals(self, layer) -> None:
        self._disconnect_layer_signals()
        if not is_layer_alive(layer):
            return
        for sig_name in ("rendererChanged", "styleChanged"):
            try:
                sig = getattr(layer, sig_name, None)
                if sig is not None:
                    sig.connect(self._on_external_layer_style_changed)
            except (TypeError, RuntimeError):
                pass
        self._connected_layer = layer

    def _on_external_layer_style_changed(self) -> None:
        if not self._populating and not self._cleaned_up and not is_qt_deleted(self):
            self._reload_timer.start()

    def _on_layers_will_be_removed(self, layer_ids: list[str]) -> None:
        if self._cleaned_up:
            return
        removed = set(layer_ids)
        if self._pending_checks:
            self._pending_checks = [
                entry
                for entry in self._pending_checks
                if is_layer_alive(entry[0]) and entry[0].id() not in removed
            ]
        if self._current_layer_id in removed or is_qt_deleted(self._current_layer):
            self._reload_timer.stop()
            self._close_sub_panels(commit_history=False)
            self._deactivate_inspect_tool()
            self._disconnect_layer_signals()
            if hasattr(self, "bulk_section"):
                self.bulk_section.discard_preview_state()
            if self._inspect_tool is not None and not is_qt_deleted(self._inspect_tool):
                self._inspect_tool.set_target_layer(None)
            self._current_layer = None
            self._current_layer_id = None
        self._layer_refresh_timer.start()

    def _on_project_layers_changed(self, *_args) -> None:
        if not self._cleaned_up:
            self._layer_refresh_timer.start()

    def _on_scheduled_reload(self) -> None:
        if not self._cleaned_up and not is_qt_deleted(self):
            self.reload_rules()

    def _on_scheduled_layer_refresh(self) -> None:
        if not self._cleaned_up and not is_qt_deleted(self):
            self.refresh_layer_list(select_active=False)

    def _on_iface_current_layer_changed(self, layer) -> None:
        if self._cleaned_up or is_qt_deleted(self):
            return
        if self.btn_follow_active.isChecked():
            self.set_layer(layer if is_layer_alive(layer) else None)

    def _on_follow_toggled(self, checked: bool) -> None:
        if checked and self._iface is not None:
            active = self._iface.activeLayer()
            self.set_layer(active if is_layer_alive(active) else None)

    def _on_canvas_scale_changed(self, _scale: float) -> None:
        if not self._cleaned_up and not is_qt_deleted(self) and is_layer_alive(self._current_layer):
            self._reload_timer.start()

    @staticmethod
    def _layer_icon(layer) -> QtGui.QIcon:
        if is_vector_tile_layer(layer):
            return theme_icon("mIconVectorTileLayer.svg")
        adps = adapters_for_layer(layer)
        if adps and all(a.is_labeling for a in adps):
            return theme_icon("propertyicons/labels.svg")
        return theme_icon("rendererRuleBasedSymbol.svg")

    @staticmethod
    def _mode_icon(mode_id: str) -> QtGui.QIcon:
        icons = {
            "vt_symbology": "propertyicons/symbology.svg",
            "vt_labeling": "propertyicons/labels.svg",
            "vector_rules": "rendererRuleBasedSymbol.svg",
            "vector_labels": "propertyicons/labels.svg",
        }
        return theme_icon(icons.get(mode_id, "propertyicons/symbology.svg"))

    @staticmethod
    def _mode_tab_label(adp: BaseRuleAdapter) -> str:
        labels = {
            "vt_symbology": "Symbology",
            "vt_labeling": "Labels",
            "vector_rules": "Rule-Based Symbology",
            "vector_labels": "Rule-Based Labels",
        }
        return labels.get(adp.mode_id, adp.mode_label)

    def current_mode_id(self) -> str | None:
        idx = self.mode_tabs.currentIndex()
        return self.mode_tabs.tabData(idx) if idx >= 0 else None

    def set_mode(self, mode_id: str) -> bool:
        for i in range(self.mode_tabs.count()):
            if self.mode_tabs.tabData(i) == mode_id:
                self.mode_tabs.setCurrentIndex(i)
                return True
        return False

    def refresh_layer_list(self, select_active: bool = False) -> None:
        """Populate the layer dropdown with all supported project layers."""
        if self._cleaned_up or is_qt_deleted(self):
            return
        self._initial_loaded = True
        prev_id = (
            self._current_layer.id()
            if is_layer_alive(self._current_layer)
            else self._current_layer_id
        )
        self.combo_layer.blockSignals(True)
        self.combo_layer.clear()

        supported_layers = []
        for layer in QgsProject.instance().mapLayers().values():
            if is_layer_alive(layer) and adapters_for_layer(layer):
                supported_layers.append(layer)
        supported_layers.sort(key=lambda lyr: lyr.name().lower())

        for layer in supported_layers:
            self.combo_layer.addItem(self._layer_icon(layer), layer.name(), layer.id())

        target_layer = None
        if select_active and self._iface is not None:
            active = self._iface.activeLayer()
            if is_layer_alive(active) and adapters_for_layer(active):
                target_layer = active
        if target_layer is None and prev_id:
            candidate = QgsProject.instance().mapLayer(prev_id)
            if is_layer_alive(candidate) and adapters_for_layer(candidate):
                target_layer = candidate
        if target_layer is None and supported_layers:
            target_layer = supported_layers[0]

        if target_layer is not None:
            idx = self.combo_layer.findData(target_layer.id())
            if idx >= 0:
                self.combo_layer.setCurrentIndex(idx)
        self.combo_layer.blockSignals(False)
        self.set_layer(target_layer)

    def set_layer(self, layer) -> None:
        """Switch the panel to inspect and edit *layer*."""
        if self._cleaned_up or is_qt_deleted(self):
            return
        self._initial_loaded = True
        self._check_timer.stop()
        self._pending_checks.clear()
        self._close_sub_panels()
        if not is_layer_alive(layer) or not adapters_for_layer(layer):
            layer = None

        self._current_layer = layer
        self._current_layer_id = layer.id() if layer is not None else None
        self._connect_layer_signals(layer)
        self.clear_inspect_filter(reapply=False)
        if hasattr(self, "bulk_section"):
            self.bulk_section.discard_preview_state()
        if self._inspect_tool is not None and not is_qt_deleted(self._inspect_tool):
            self._inspect_tool.set_target_layer(layer)
        if layer is None:
            self._deactivate_inspect_tool()

        if layer is not None:
            idx = self.combo_layer.findData(layer.id())
            if idx < 0:
                self.combo_layer.blockSignals(True)
                self.combo_layer.addItem(self._layer_icon(layer), layer.name(), layer.id())
                idx = self.combo_layer.findData(layer.id())
                self.combo_layer.blockSignals(False)
            if idx >= 0 and self.combo_layer.currentIndex() != idx:
                self.combo_layer.blockSignals(True)
                self.combo_layer.setCurrentIndex(idx)
                self.combo_layer.blockSignals(False)

        self._adapters = adapters_for_layer(layer)
        prev_mode = self._adapter.mode_id if self._adapter is not None else None
        self.mode_tabs.blockSignals(True)
        while self.mode_tabs.count() > 0:
            self.mode_tabs.removeTab(0)
        target_idx = 0
        for adp in self._adapters:
            idx = self.mode_tabs.addTab(self._mode_icon(adp.mode_id), self._mode_tab_label(adp))
            self.mode_tabs.setTabData(idx, adp.mode_id)
            if prev_mode and adp.mode_id == prev_mode:
                target_idx = idx
        self.mode_tabs.setVisible(bool(self._adapters))
        if self._adapters:
            self.mode_tabs.setCurrentIndex(target_idx)
        self.mode_tabs.blockSignals(False)
        self._on_mode_changed()

    def _on_layer_combo_changed(self) -> None:
        layer_id = self.combo_layer.currentData()
        layer = QgsProject.instance().mapLayer(layer_id) if layer_id else None
        self.set_layer(layer)

    def _on_mode_changed(self) -> None:
        self._check_timer.stop()
        self._pending_checks.clear()
        self._close_sub_panels()
        mode_id = self.current_mode_id()
        self._adapter = next(
            (a for a in self._adapters if a.mode_id == mode_id),
            self._adapters[0] if self._adapters else None,
        )
        self.clear_inspect_filter(reapply=False)
        if hasattr(self, "bulk_section"):
            self.bulk_section.discard_preview_state()
        has_sub = bool(self._adapter and self._adapter.supports_sublayers)
        self.combo_sublayer.setVisible(has_sub)
        self.chk_group_sublayer.setVisible(has_sub)
        self.reload_rules()

    # ------------------------------------------------------------ Data & Filter
    def _current_view_context(self):
        scale = None
        zoom = None
        if self._iface is not None and self._iface.mapCanvas() is not None:
            scale = self._iface.mapCanvas().scale()
            zoom = compute_canvas_zoom(self._current_layer, scale)
        return zoom, scale

    def reload_rules(self, preserve_selection: set[str] | None = None) -> None:
        """Reload all rules from the active layer and adapter, then reapply filters."""
        if preserve_selection is None:
            preserve_selection = set(self.selected_uids())

        if not is_layer_alive(self._current_layer) or self._adapter is None:
            self._current_layer = None
            self._current_layer_id = None
            self._all_records = []
            self._visible_records = []
            self._populate_sublayer_combo([])
            self._rebuild_tree(set())
            return

        zoom, scale = self._current_view_context()
        self._all_records = self._adapter.load_rules(
            self._current_layer, current_zoom=zoom, current_scale=scale
        )
        self._populate_sublayer_combo(self._all_records)
        self.apply_filters(preserve_selection=preserve_selection)

    def _populate_sublayer_combo(self, records: list[RuleRecord]) -> None:
        prev = self.combo_sublayer.currentData()
        self.combo_sublayer.blockSignals(True)
        self.combo_sublayer.clear()
        self.combo_sublayer.addItem("All Sub-layers", "__all__")
        sublayers = sorted({r.sublayer for r in records if r.sublayer})
        has_empty = any(not r.sublayer for r in records)
        if has_empty and sublayers:
            self.combo_sublayer.addItem("(No sub-layer)", "__empty__")
        for sub in sublayers:
            self.combo_sublayer.addItem(sub, sub)
        idx = self.combo_sublayer.findData(prev)
        if idx >= 0:
            self.combo_sublayer.setCurrentIndex(idx)
        self.combo_sublayer.blockSignals(False)

    def _matches_filter(self, rec: RuleRecord) -> bool:
        if (
            self._inspected_uids is not None
            and self.chk_filter_inspected.isChecked()
            and rec.uid not in self._inspected_uids
        ):
            return False

        query = self.edit_search.text().strip().lower()
        if query:
            hay = f"{rec.name}\n{rec.sublayer}\n{rec.filter_expr}\n{rec.symbol_summary}".lower()
            if query not in hay:
                return False

        if self._adapter and self._adapter.supports_sublayers:
            sub_filter = self.combo_sublayer.currentData()
            if sub_filter == "__empty__" and rec.sublayer:
                return False
            if sub_filter not in (None, "__all__", "__empty__") and rec.sublayer != sub_filter:
                return False

        geom_filter = self.combo_geom.currentData()
        if geom_filter not in (None, "all") and rec.geometry_label != geom_filter:
            return False

        state_filter = self.combo_state.currentData()
        if state_filter == "enabled" and not rec.enabled:
            return False
        if state_filter == "disabled" and rec.enabled:
            return False
        if state_filter == "view" and rec.is_active_at_view is False:
            return False
        return True

    def apply_filters(self, *_args, preserve_selection: set[str] | None = None) -> None:
        """Filter `_all_records` and rebuild the tree widget."""
        if preserve_selection is None:
            preserve_selection = set(self.selected_uids())

        if self._adapter and self._adapter.supports_hierarchy:
            by_uid = {r.uid: r for r in self._all_records}
            keep_uids: set[str] = set()
            for rec in self._all_records:
                if self._matches_filter(rec):
                    keep_uids.add(rec.uid)
                    parent_id = rec.parent_uid
                    while parent_id and parent_id in by_uid:
                        keep_uids.add(parent_id)
                        parent_id = by_uid[parent_id].parent_uid
            self._visible_records = [r for r in self._all_records if r.uid in keep_uids]
        else:
            self._visible_records = [r for r in self._all_records if self._matches_filter(r)]

        self._rebuild_tree(preserve_selection)

    def _capture_group_expand_state(self) -> None:
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.data(0, ROLE_IS_GROUP):
                self._group_expand_state[top.text(0)] = top.isExpanded()

    def _make_rule_item(self, rec: RuleRecord) -> QtWidgets.QTreeWidgetItem:
        uses_zoom = bool(self._adapter and self._adapter.uses_zoom_levels)
        col1 = rec.sublayer or rec.symbol_summary
        item = QtWidgets.QTreeWidgetItem(
            [
                rec.name,
                col1,
                rec.geometry_label,
                _format_zoom_scale(rec, uses_zoom),
                rec.filter_expr,
            ]
        )
        item.setFlags(
            item.flags()
            | ItemFlag.ItemIsUserCheckable
            | ItemFlag.ItemIsSelectable
            | ItemFlag.ItemIsEnabled
        )
        item.setCheckState(0, CheckState.Checked if rec.enabled else CheckState.Unchecked)
        if rec.preview_icon is not None:
            item.setIcon(0, rec.preview_icon)
        item.setData(0, ROLE_UID, rec.uid)
        item.setData(0, ROLE_IS_GROUP, False)
        item.setToolTip(
            0,
            f"{rec.name}\n{rec.symbol_summary}\nFilter: {rec.filter_expr or '(none)'}",
        )
        if not rec.enabled:
            muted = QtWidgets.QApplication.palette().color(
                QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.Text
            )
            for col in range(5):
                item.setForeground(col, QtGui.QBrush(muted))
        return item

    def _restore_tree_scroll(self, scroll_value: int) -> None:
        if not self._cleaned_up and hasattr(self, "tree") and not is_qt_deleted(self.tree):
            self.tree.verticalScrollBar().setValue(scroll_value)

    def _rebuild_tree(self, preserve_selection: set[str]) -> None:
        self._capture_group_expand_state()
        scroll_value = self.tree.verticalScrollBar().value()
        self._populating = True
        try:
            self.tree.clear()
            uses_sub = bool(self._adapter and self._adapter.supports_sublayers)
            grouped = uses_sub and self.chk_group_sublayer.isChecked()
            hierarchical = bool(self._adapter and self._adapter.supports_hierarchy)

            items_to_select: list[QtWidgets.QTreeWidgetItem] = []

            if grouped:
                groups: dict[str, list[RuleRecord]] = defaultdict(list)
                for rec in self._visible_records:
                    groups[rec.sublayer or "(All / Unassigned)"].append(rec)
                for group_name, recs in groups.items():
                    enabled_count = sum(1 for r in recs if r.enabled)
                    group_item = QtWidgets.QTreeWidgetItem(
                        [group_name, f"{enabled_count}/{len(recs)} enabled", "", "", ""]
                    )
                    group_item.setFlags(
                        group_item.flags() | ItemFlag.ItemIsUserCheckable | ItemFlag.ItemIsEnabled
                    )
                    if enabled_count == 0:
                        group_item.setCheckState(0, CheckState.Unchecked)
                    elif enabled_count == len(recs):
                        group_item.setCheckState(0, CheckState.Checked)
                    else:
                        group_item.setCheckState(0, CheckState.PartiallyChecked)
                    group_item.setData(0, ROLE_IS_GROUP, True)
                    group_item.setData(0, ROLE_GROUP_UIDS, [r.uid for r in recs])
                    font = group_item.font(0)
                    font.setBold(True)
                    group_item.setFont(0, font)
                    self.tree.addTopLevelItem(group_item)
                    for rec in recs:
                        child = self._make_rule_item(rec)
                        group_item.addChild(child)
                        if rec.uid in preserve_selection:
                            items_to_select.append(child)
                    group_item.setExpanded(self._group_expand_state.get(group_name, True))
            elif hierarchical:
                item_map: dict[str, QtWidgets.QTreeWidgetItem] = {}
                for rec in self._visible_records:
                    item = self._make_rule_item(rec)
                    item_map[rec.uid] = item
                    if rec.parent_uid and rec.parent_uid in item_map:
                        item_map[rec.parent_uid].addChild(item)
                    else:
                        self.tree.addTopLevelItem(item)
                    if rec.uid in preserve_selection:
                        items_to_select.append(item)
                self.tree.expandAll()
            else:
                for rec in self._visible_records:
                    item = self._make_rule_item(rec)
                    self.tree.addTopLevelItem(item)
                    if rec.uid in preserve_selection:
                        items_to_select.append(item)

            for item in items_to_select:
                item.setSelected(True)
        finally:
            self._populating = False

        self._restore_tree_scroll(scroll_value)
        QtCore.QTimer.singleShot(0, lambda v=scroll_value: self._restore_tree_scroll(v))
        self._update_status_and_buttons()

    # ------------------------------------------------------- Selection Helpers
    def selected_uids(self) -> list[str]:
        """Return UIDs of all currently selected rule items (expanding group selections)."""
        uids: list[str] = []
        seen: set[str] = set()
        for item in self.tree.selectedItems():
            if item.data(0, ROLE_IS_GROUP):
                for u in item.data(0, ROLE_GROUP_UIDS) or []:
                    if u not in seen:
                        seen.add(u)
                        uids.append(u)
            else:
                u = item.data(0, ROLE_UID)
                if u is not None and u not in seen:
                    seen.add(u)
                    uids.append(u)
        return uids

    def filtered_uids(self) -> list[str]:
        """Return UIDs of all currently filtered (visible in tree) rules."""
        return [r.uid for r in self._visible_records]

    def _iter_rule_items(self):
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            item = stack.pop(0)
            for j in range(item.childCount()):
                stack.append(item.child(j))
            if not item.data(0, ROLE_IS_GROUP):
                yield item

    def select_uids(self, target_uids: set[str]) -> None:
        """Select rule tree items matching *target_uids*."""
        self.tree.clearSelection()
        for item in self._iter_rule_items():
            if item.data(0, ROLE_UID) in target_uids:
                item.setSelected(True)
        self._update_status_and_buttons()

    def invert_selection(self) -> None:
        current = set(self.selected_uids())
        self.select_uids({r.uid for r in self._visible_records if r.uid not in current})

    # ------------------------------------------------------- Mutation Wrapper
    def _run_mutation(
        self,
        fn,
        preserve_selection: set[str] | None = None,
    ) -> bool:
        if not is_layer_alive(self._current_layer) or self._adapter is None:
            return False
        if hasattr(self, "bulk_section"):
            self.bulk_section.discard_preview_state()
        snapshot = self._adapter.capture_snapshot(self._current_layer)
        self._populating = True
        try:
            changed = bool(fn())
        finally:
            self._populating = False
        if changed:
            self._history.push(self._current_layer.id(), self._adapter.mode_id, snapshot)
            self.reload_rules(preserve_selection=preserve_selection)
        else:
            self._update_status_and_buttons()
        return changed

    def undo(self) -> None:
        if not is_layer_alive(self._current_layer) or self._adapter is None:
            return
        if hasattr(self, "bulk_section"):
            self.bulk_section.discard_preview_state()
        self._populating = True
        try:
            ok = self._history.undo(self._current_layer, self._adapter, iface=self._iface)
        finally:
            self._populating = False
        if ok:
            self.reload_rules()

    def redo(self) -> None:
        if not is_layer_alive(self._current_layer) or self._adapter is None:
            return
        if hasattr(self, "bulk_section"):
            self.bulk_section.discard_preview_state()
        self._populating = True
        try:
            ok = self._history.redo(self._current_layer, self._adapter, iface=self._iface)
        finally:
            self._populating = False
        if ok:
            self.reload_rules()

    # --------------------------------------------------- Visibility Operations
    def _on_item_changed(self, item: QtWidgets.QTreeWidgetItem, column: int) -> None:
        if (
            self._populating
            or self._cleaned_up
            or column != 0
            or self._adapter is None
            or self._current_layer is None
        ):
            return

        if item.data(0, ROLE_IS_GROUP):
            targets = list(item.data(0, ROLE_GROUP_UIDS) or [])
            want = item.checkState(0) != CheckState.Unchecked
        else:
            uid = item.data(0, ROLE_UID)
            if uid is None:
                return
            want = item.checkState(0) == CheckState.Checked
            sel = self.selected_uids()
            # If the toggled checkbox belongs to a multi-selection, apply to all selected rules.
            targets = sel if (len(sel) > 1 and uid in sel) else [uid]

        # Defer mutation & tree rebuild until QTreeWidgetItem::setData finishes unwinding.
        self._pending_checks.append((self._current_layer, self._adapter, targets, want))
        self._check_timer.start(0)

    def _flush_pending_checks(self) -> None:
        if self._cleaned_up or not self._pending_checks:
            self._pending_checks.clear()
            return
        pending = list(self._pending_checks)
        self._pending_checks.clear()

        for layer, adapter, targets, want in pending:
            if not is_layer_alive(layer) or adapter is None:
                continue
            if layer is self._current_layer and adapter is self._adapter:
                self._run_mutation(
                    lambda lyr=layer, adp=adapter, t=targets, w=want: adp.set_enabled(
                        lyr, t, w, iface=self._iface
                    )
                )
            else:
                adapter.set_enabled(layer, targets, want, iface=self._iface)

    def show_selected(self) -> None:
        uids = self.selected_uids()
        if uids and self._adapter:
            self._run_mutation(
                lambda: self._adapter.set_enabled(
                    self._current_layer, uids, True, iface=self._iface
                )
            )

    def hide_selected(self) -> None:
        uids = self.selected_uids()
        if uids and self._adapter:
            self._run_mutation(
                lambda: self._adapter.set_enabled(
                    self._current_layer, uids, False, iface=self._iface
                )
            )

    def toggle_selected(self) -> None:
        uids = set(self.selected_uids())
        if not uids or not self._adapter:
            return
        self._run_mutation(
            lambda: self._adapter.invert_visibility(
                self._current_layer, scoped_uids=uids, iface=self._iface
            )
        )

    def isolate_selected(self) -> None:
        uids = self.selected_uids()
        if uids and self._adapter:
            self._run_mutation(
                lambda: self._adapter.isolate(self._current_layer, uids, iface=self._iface)
            )

    def set_all_filtered_enabled(self, enabled: bool) -> None:
        if not self._adapter:
            return
        is_filtered = len(self._visible_records) < len(self._all_records)
        scope = self.filtered_uids() if is_filtered else None
        self._run_mutation(
            lambda: self._adapter.set_all_enabled(
                self._current_layer, enabled, scoped_uids=scope, iface=self._iface
            )
        )

    def invert_filtered(self) -> None:
        if not self._adapter:
            return
        is_filtered = len(self._visible_records) < len(self._all_records)
        scope = self.filtered_uids() if is_filtered else None
        self._run_mutation(
            lambda: self._adapter.invert_visibility(
                self._current_layer, scoped_uids=scope, iface=self._iface
            )
        )

    # ---------------------------------------------------- Bulk Edit Operations
    def _target_uids_or_filtered(self) -> list[str]:
        sel = self.selected_uids()
        return sel if sel else self.filtered_uids()

    def open_zoom_scale_dialog(self) -> None:
        if not self._adapter or self._current_layer is None:
            return
        uids = self._target_uids_or_filtered()
        if not uids:
            return
        if self._adapter.uses_zoom_levels:
            dlg = ZoomRangeDialog(self, count=len(uids))
            if exec_dialog(dlg) != DialogCode.Accepted:
                return
            min_z, max_z, offset = dlg.values()
            self._run_mutation(
                lambda: self._adapter.bulk_set_zoom_range(
                    self._current_layer, uids, min_z, max_z, offset=offset, iface=self._iface
                )
            )
        else:
            dlg = ScaleRangeDialog(self, count=len(uids))
            if exec_dialog(dlg) != DialogCode.Accepted:
                return
            min_s, max_s = dlg.values()
            self._run_mutation(
                lambda: self._adapter.bulk_set_scale_range(
                    self._current_layer, uids, min_s, max_s, iface=self._iface
                )
            )

    def open_style_dialog(self) -> None:
        if not self._adapter or self._current_layer is None:
            return
        uids = self._target_uids_or_filtered()
        if not uids:
            return
        dlg = SymbolStyleDialog(
            self,
            count=len(uids),
            supports_width=self._adapter.supports_width_edit,
            supports_buffer=self._adapter.supports_label_buffer,
        )
        if exec_dialog(dlg) != DialogCode.Accepted:
            return
        vals = dlg.values()

        def _apply():
            changed = False
            if vals["opacity"] is not None:
                changed |= self._adapter.bulk_set_opacity(
                    self._current_layer, uids, vals["opacity"], iface=self._iface
                )
            if vals["color_mode"] is not None:
                changed |= self._adapter.bulk_transform_color(
                    self._current_layer,
                    uids,
                    vals["color_mode"],
                    target_color=vals["color"],
                    iface=self._iface,
                )
            if vals["width_factor"] is not None:
                changed |= self._adapter.bulk_scale_width(
                    self._current_layer, uids, factor=vals["width_factor"], iface=self._iface
                )
            if vals["buffer_enabled"] is not None and self._adapter.supports_label_buffer:
                changed |= self._adapter.bulk_set_label_buffer(
                    self._current_layer, uids, vals["buffer_enabled"], iface=self._iface
                )
            if vals.get("html_enabled") is not None and self._adapter.is_labeling:
                changed |= self._adapter.bulk_set_label_html(
                    self._current_layer, uids, vals["html_enabled"], iface=self._iface
                )
            return changed

        self._run_mutation(_apply)

    def copy_selected_text_style(self) -> bool:
        """Copy label settings (or text format) from the first selected labeling rule."""
        if not self._adapter or not self._adapter.is_labeling or self._current_layer is None:
            return False
        for uid in self.selected_uids():
            copied = self._adapter.get_rule_label_settings(self._current_layer, uid)
            if copied is None:
                copied = self._adapter.get_rule_text_format(self._current_layer, uid)
            if copied is not None:
                rec = next((r for r in self._all_records if r.uid == uid), None)
                self._copied_text_format = copied
                self._copied_text_style_label = rec.name if rec is not None else "Rule"
                if hasattr(self, "bulk_section"):
                    self.bulk_section.btn_apply_text_style.setToolTip(
                        f"Copied style ready: {self._copied_text_style_label}"
                    )
                return True
        return False

    def open_text_style_dialog(self, prefer_copied: bool = False) -> bool:
        """Open selective Copy/Style-Manager Text Format application dialog."""
        if not self._adapter or not self._adapter.is_labeling or self._current_layer is None:
            return False
        uids = self._target_uids_or_filtered()
        if not uids:
            return False
        dlg = ApplyTextStyleDialog(
            self,
            count=len(uids),
            copied_format=self._copied_text_format,
            copied_label=self._copied_text_style_label,
            prefer_copied=prefer_copied,
        )
        if exec_dialog(dlg) != DialogCode.Accepted:
            return False
        source_fmt = dlg.selected_format()
        aspects = dlg.selected_aspects()
        if source_fmt is None or not aspects:
            return False
        clear_ddp = dlg.clear_data_defined()
        return self._run_mutation(
            lambda: self._adapter.bulk_apply_text_format(
                self._current_layer,
                uids,
                source_fmt,
                aspects,
                clear_data_defined=clear_ddp,
                iface=self._iface,
            )
        )

    def open_hsl_dialog(self) -> None:
        if not self._adapter or self._current_layer is None:
            return
        uids = self._target_uids_or_filtered()
        if not uids:
            return
        snapshot = self._adapter.capture_snapshot(self._current_layer)
        dlg = HslColorDialog(
            self._current_layer,
            self._adapter,
            uids,
            snapshot,
            iface=self._iface,
            parent=self,
        )
        self._populating = True
        try:
            res = exec_dialog(dlg)
        finally:
            self._populating = False
        if res == DialogCode.Accepted and dlg.committed:
            self._history.push(self._current_layer.id(), self._adapter.mode_id, snapshot)
        self.reload_rules()

    def apply_color_mode(self, mode: str) -> None:
        if not self._adapter or self._current_layer is None:
            return
        uids = self._target_uids_or_filtered()
        if not uids:
            return
        self._run_mutation(
            lambda: self._adapter.bulk_transform_color(
                self._current_layer, uids, mode, iface=self._iface
            )
        )

    def open_filter_dialog(self) -> None:
        if not self._adapter or self._current_layer is None:
            return
        uids = self._target_uids_or_filtered()
        if not uids:
            return
        dlg = FilterReplaceDialog(self, count=len(uids))
        if exec_dialog(dlg) != DialogCode.Accepted:
            return
        find_text, replace_text, use_regex = dlg.values()
        if not find_text:
            return
        self._run_mutation(
            lambda: self._adapter.bulk_replace_filter(
                self._current_layer,
                uids,
                find_text,
                replace_text,
                use_regex=use_regex,
                iface=self._iface,
            )
        )

    def open_rename_dialog(self) -> None:
        if not self._adapter or self._current_layer is None:
            return
        uids = self._target_uids_or_filtered()
        if not uids:
            return
        dlg = BulkRenameDialog(self, count=len(uids))
        if exec_dialog(dlg) != DialogCode.Accepted:
            return
        prefix, suffix, find_text, replace_text = dlg.values()
        self._run_mutation(
            lambda: self._adapter.bulk_rename(
                self._current_layer,
                uids,
                prefix=prefix,
                suffix=suffix,
                find_text=find_text,
                replace_text=replace_text,
                iface=self._iface,
            )
        )

    def open_sublayer_dialog(self) -> None:
        if not self._adapter or not self._adapter.supports_sublayers or self._current_layer is None:
            return
        uids = self._target_uids_or_filtered()
        if not uids:
            return
        sublayers = {r.sublayer for r in self._all_records if r.sublayer}
        name = prompt_sublayer_name(self, sublayers)
        if name is None:
            return
        self._run_mutation(
            lambda: self._adapter.bulk_set_sublayer(
                self._current_layer, uids, name, iface=self._iface
            )
        )

    def duplicate_selected(self) -> None:
        uids = self.selected_uids()
        if not uids or not self._adapter or self._current_layer is None:
            return
        new_uids: list[str] = []

        def _dup():
            nonlocal new_uids
            new_uids = self._adapter.bulk_duplicate(self._current_layer, uids, iface=self._iface)
            return bool(new_uids)

        self._run_mutation(_dup)
        if new_uids:
            self.select_uids(set(new_uids))

    def delete_selected(self) -> None:
        uids = self.selected_uids()
        if not uids or not self._adapter or self._current_layer is None:
            return
        self._run_mutation(
            lambda: self._adapter.bulk_delete(self._current_layer, uids, iface=self._iface),
            preserve_selection=set(),
        )

    def move_selected(self, direction: str) -> None:
        uids = self.selected_uids()
        if not uids or not self._adapter or self._current_layer is None:
            return
        moved_uids: list[str] = []

        def _move():
            nonlocal moved_uids
            moved_uids = self._adapter.move_rules(
                self._current_layer, uids, direction, iface=self._iface
            )
            return bool(moved_uids)

        self._run_mutation(_move)
        if moved_uids:
            self.select_uids(set(moved_uids))

    # ------------------------------------------------- Visibility & Layer States
    def _populate_visibility_menu(self) -> None:
        self.menu_visibility.clear()
        has_sel = bool(self.selected_uids())

        self.act_show_sel = self.menu_visibility.addAction(
            theme_icon("mActionShowSelectedLayers.svg"), "Show Selected", self.show_selected
        )
        self.act_hide_sel = self.menu_visibility.addAction(
            theme_icon("mActionHideSelectedLayers.svg"), "Hide Selected", self.hide_selected
        )
        self.act_toggle_sel = self.menu_visibility.addAction(
            theme_icon("mActionToggleSelectedLayers.svg"), "Toggle Selected", self.toggle_selected
        )
        self.act_isolate = self.menu_visibility.addAction(
            theme_icon("mActionHideDeselectedLayers.svg"),
            "Show Only Selected (Isolate)",
            self.isolate_selected,
        )
        for act in (
            self.act_show_sel,
            self.act_hide_sel,
            self.act_toggle_sel,
            self.act_isolate,
        ):
            act.setEnabled(has_sel)

        self.menu_visibility.addSeparator()
        self.menu_visibility.addAction(
            theme_icon("mActionShowAllLayers.svg"),
            "Show All (Filtered)",
            lambda: self.set_all_filtered_enabled(True),
        )
        self.menu_visibility.addAction(
            theme_icon("mActionHideAllLayers.svg"),
            "Hide All (Filtered)",
            lambda: self.set_all_filtered_enabled(False),
        )
        self.menu_visibility.addAction(
            theme_icon("mActionInvertSelection.svg"),
            "Invert Visibility (Filtered)",
            self.invert_filtered,
        )

        if self._current_layer is None or self._adapter is None:
            return

        self.menu_visibility.addSeparator()
        states = LayerStateManager.list_presets(self._current_layer, self._adapter.mode_id)
        names = sorted(states.keys())
        if names:
            for name in names:
                self.menu_visibility.addAction(
                    theme_icon("mActionShowAllLayers.svg"),
                    name,
                    lambda _=False, n=name: self.apply_layer_state(n),
                )
        else:
            empty_act = self.menu_visibility.addAction("(No saved layer states)")
            empty_act.setEnabled(False)

        self.menu_visibility.addSeparator()
        self.menu_visibility.addAction(
            theme_icon("mActionFileSave.svg"),
            "Save Layer State...",
            self.save_new_layer_state,
        )
        if names:
            overwrite_menu = self.menu_visibility.addMenu(
                theme_icon("mActionReplace.svg"), "Overwrite Layer State"
            )
            rename_menu = self.menu_visibility.addMenu(
                theme_icon("symbologyEdit.svg"), "Rename Layer State"
            )
            delete_menu = self.menu_visibility.addMenu(
                theme_icon("mActionDeleteSelected.svg"), "Delete Layer State"
            )
            for name in names:
                overwrite_menu.addAction(
                    name, lambda _=False, n=name: self.overwrite_layer_state(n)
                )
                rename_menu.addAction(name, lambda _=False, n=name: self.rename_layer_state(n))
                delete_menu.addAction(name, lambda _=False, n=name: self.delete_layer_state(n))
        self.menu_visibility.addAction(
            theme_icon("mActionStyleManager.svg"),
            "Manage Layer States...",
            self.open_presets_dialog,
        )

    def apply_layer_state(self, name: str) -> None:
        if self._current_layer is None or self._adapter is None:
            return
        self._run_mutation(
            lambda: any(
                LayerStateManager.apply_preset(
                    self._current_layer, self._adapter, name, iface=self._iface
                )
            )
        )

    def save_new_layer_state(self) -> None:
        if self._current_layer is None or self._adapter is None:
            return
        name, ok = QtWidgets.QInputDialog.getText(self, "Save Layer State", "Layer state name:")
        if ok and name.strip():
            LayerStateManager.save_preset(
                self._current_layer,
                self._adapter.mode_id,
                name.strip(),
                self._all_records,
            )

    def overwrite_layer_state(self, name: str) -> None:
        if self._current_layer is None or self._adapter is None:
            return
        LayerStateManager.save_preset(
            self._current_layer, self._adapter.mode_id, name, self._all_records
        )

    def rename_layer_state(self, old_name: str) -> None:
        if self._current_layer is None or self._adapter is None:
            return
        new_name, ok = QtWidgets.QInputDialog.getText(
            self, "Rename Layer State", "New layer state name:", text=old_name
        )
        if ok and new_name.strip():
            LayerStateManager.rename_preset(
                self._current_layer,
                self._adapter.mode_id,
                old_name,
                new_name.strip(),
            )

    def delete_layer_state(self, name: str) -> None:
        if self._current_layer is None or self._adapter is None:
            return
        LayerStateManager.delete_preset(self._current_layer, self._adapter.mode_id, name)

    def open_presets_dialog(self) -> None:
        if self._current_layer is None or self._adapter is None:
            return
        dlg = PresetDialog(
            self._current_layer,
            self._adapter,
            self._all_records,
            iface=self._iface,
            parent=self,
        )
        # Capture snapshot before dialog in case user applies a layer state.
        snapshot = self._adapter.capture_snapshot(self._current_layer)
        exec_dialog(dlg)
        if dlg.applied:
            self._history.push(self._current_layer.id(), self._adapter.mode_id, snapshot)
            self.reload_rules()

    # ------------------------------------------------------------ Canvas Inspect
    def _on_inspect_toggled(self, checked: bool) -> None:
        if self._iface is None or self._iface.mapCanvas() is None:
            self.btn_inspect.blockSignals(True)
            self.btn_inspect.setChecked(False)
            self.btn_inspect.blockSignals(False)
            return
        canvas = self._iface.mapCanvas()
        if checked:
            if self._inspect_tool is None:
                self._inspect_tool = RuleInspectMapTool(canvas, self._current_layer)
                self._inspect_tool.featuresInspected.connect(self.apply_inspected_features)
                self._inspect_tool.toolDeactivated.connect(self._on_inspect_tool_deactivated)
            else:
                self._inspect_tool.set_target_layer(self._current_layer)
            current_tool = canvas.mapTool()
            if current_tool is not self._inspect_tool:
                self._prev_map_tool = current_tool
                canvas.setMapTool(self._inspect_tool)
        else:
            self._deactivate_inspect_tool()

    def _deactivate_inspect_tool(self) -> None:
        if not is_qt_deleted(self._iface):
            try:
                canvas = self._iface.mapCanvas()
            except Exception:
                canvas = None
            if not is_qt_deleted(canvas) and not is_qt_deleted(self._inspect_tool):
                try:
                    if canvas.mapTool() is self._inspect_tool:
                        if not is_qt_deleted(self._prev_map_tool):
                            canvas.setMapTool(self._prev_map_tool)
                        else:
                            canvas.unsetMapTool(self._inspect_tool)
                except RuntimeError:
                    pass
        self._prev_map_tool = None
        if hasattr(self, "btn_inspect") and not is_qt_deleted(self.btn_inspect):
            if self.btn_inspect.isChecked():
                self.btn_inspect.blockSignals(True)
                self.btn_inspect.setChecked(False)
                self.btn_inspect.blockSignals(False)

    def _on_inspect_tool_deactivated(self) -> None:
        if self._cleaned_up or is_qt_deleted(self):
            return
        self._prev_map_tool = None
        if not is_qt_deleted(self.btn_inspect) and self.btn_inspect.isChecked():
            self.btn_inspect.blockSignals(True)
            self.btn_inspect.setChecked(False)
            self.btn_inspect.blockSignals(False)

    def apply_inspected_features(
        self, inspected_features: list, summary: str | None = None
    ) -> set[str]:
        """Match *inspected_features* against current rules and highlight/filter matches."""
        if self._current_layer is None or self._adapter is None:
            return set()
        zoom, scale = self._current_view_context()
        matched = self._adapter.match_inspected(
            self._current_layer,
            inspected_features,
            current_zoom=zoom,
            current_scale=scale,
        )
        self._inspected_uids = matched
        text = summary or summarize_inspected(inspected_features)
        self.lbl_inspect.setText(f"Inspected: {text} · {len(matched)} matching rule(s)")
        attr_lines = []
        for idx, feat in enumerate(inspected_features[:3]):
            pairs = ", ".join(f"{k}={v}" for k, v in feat.attributes.items())
            attr_lines.append(f"[{idx + 1}] {feat.sublayer or 'feature'}: {pairs}")
        self.lbl_inspect.setToolTip("\n".join(attr_lines))
        self.inspect_banner.setVisible(True)
        self.apply_filters(preserve_selection=matched)
        return matched

    def clear_inspect_filter(self, reapply: bool = True) -> None:
        """Clear any active canvas inspect filter and hide the banner."""
        had_inspect = self._inspected_uids is not None
        self._inspected_uids = None
        if hasattr(self, "inspect_banner"):
            self.inspect_banner.setVisible(False)
            self.lbl_inspect.clear()
        if reapply and had_inspect:
            self.apply_filters()

    # ------------------------------------------------- Native Symbol/Label Stack
    def eventFilter(self, obj, event) -> bool:
        if self._cleaned_up or is_qt_deleted(self):
            return False
        if (
            obj is self.tree.viewport()
            and event.type() == QtCore.QEvent.Type.MouseButtonRelease
            and event.button() == QtCore.Qt.MouseButton.LeftButton
            and event.modifiers() == KeyboardModifier.NoModifier
        ):
            pos = event_pos(event)
            item = self.tree.itemAt(pos)
            col = self.tree.columnAt(pos.x())
            if (
                item is not None
                and not item.data(0, ROLE_IS_GROUP)
                and col == 0
                and not item.icon(0).isNull()
            ):
                rect = self.tree.visualItemRect(item)
                cb_w = self.tree.style().pixelMetric(QtWidgets.QStyle.PixelMetric.PM_IndicatorWidth)
                raw_icon_w = self.tree.iconSize().width()
                icon_w = raw_icon_w if raw_icon_w > 0 else 16
                icon_left = rect.left() + cb_w + 4
                icon_right = icon_left + icon_w + 6
                if icon_left <= pos.x() <= icon_right:
                    uid = item.data(0, ROLE_UID)
                    if uid is not None:
                        QtCore.QTimer.singleShot(0, lambda u=uid: self._open_rule_editor_safe(u))
        return super().eventFilter(obj, event)

    def _open_rule_editor_safe(self, uid: str) -> None:
        if not self._cleaned_up and not is_qt_deleted(self):
            self.open_rule_editor(uid)

    def _on_item_double_clicked(self, item: QtWidgets.QTreeWidgetItem, _column: int) -> None:
        if item is None or item.data(0, ROLE_IS_GROUP):
            return
        uid = item.data(0, ROLE_UID)
        if uid is not None:
            self.open_rule_editor(uid)

    def open_rule_editor(self, uid: str) -> bool:
        """Open QGIS's native Symbol or Text Format editor in the panel stack."""
        if self._cleaned_up or self._current_layer is None or self._adapter is None:
            return False
        self._close_sub_panels()

        rec = next((r for r in self._all_records if r.uid == uid), None)
        title = rec.name if rec is not None else "Rule"
        snapshot = self._adapter.capture_snapshot(self._current_layer)
        canvas = self._iface.mapCanvas() if self._iface is not None else None

        if self._adapter.is_labeling:
            fmt = self._adapter.get_rule_text_format(self._current_layer, uid)
            if fmt is None:
                return False
            editor = QgsTextFormatPanelWidget(fmt, canvas, self.panel_stack, self._current_layer)
            editor.setDockMode(True)
            editor.setPanelTitle(title)
            self._active_editor_state = {
                "uid": uid,
                "layer": self._current_layer,
                "adapter": self._adapter,
                "snapshot": snapshot,
                "symbol": None,
                "widget": editor,
                "modified": False,
            }
            editor.widgetChanged.connect(self._on_label_editor_changed)
            editor.panelAccepted.connect(self._on_sub_panel_accepted)
            self.panel_stack.showPanel(editor)
            return True

        sym = self._adapter.get_rule_symbol(self._current_layer, uid)
        if sym is None:
            return False
        vl = self._current_layer if is_vector_layer(self._current_layer) else None
        editor = QgsSymbolSelectorWidget(sym, QgsStyle.defaultStyle(), vl, self.panel_stack)
        # Keep symbol alive for the full C++ lifetime of QgsSymbolSelectorWidget.
        editor._arse_symbol_ref = sym
        editor.setDockMode(True)
        editor.setPanelTitle(title)
        if canvas is not None:
            ctx = QgsSymbolWidgetContext()
            ctx.setMapCanvas(canvas)
            editor.setContext(ctx)
        self._active_editor_state = {
            "uid": uid,
            "layer": self._current_layer,
            "adapter": self._adapter,
            "snapshot": snapshot,
            "symbol": sym,
            "widget": editor,
            "modified": False,
        }
        editor.symbolModified.connect(self._on_symbol_editor_changed)
        editor.panelAccepted.connect(self._on_sub_panel_accepted)
        self.panel_stack.showPanel(editor)
        return True

    def _on_symbol_editor_changed(self) -> None:
        state = self._active_editor_state
        if not state or self._cleaned_up or is_qt_deleted(self):
            return
        if not is_layer_alive(state["layer"]):
            return
        widget = state["widget"]
        if is_qt_deleted(widget):
            return
        sym = widget.symbol() or state["symbol"]
        if sym is None:
            return
        self._populating = True
        try:
            state["adapter"].set_rule_symbol(state["layer"], state["uid"], sym, iface=self._iface)
            state["modified"] = True
        finally:
            self._populating = False

    def _on_label_editor_changed(self) -> None:
        state = self._active_editor_state
        if not state or self._cleaned_up or is_qt_deleted(self):
            return
        if not is_layer_alive(state["layer"]):
            return
        widget = state["widget"]
        if is_qt_deleted(widget):
            return
        fmt = widget.format()
        self._populating = True
        try:
            state["adapter"].set_rule_text_format(
                state["layer"], state["uid"], fmt, iface=self._iface
            )
            state["modified"] = True
        finally:
            self._populating = False

    def _on_sub_panel_accepted(self, panel) -> None:
        state = self._active_editor_state
        if not state or panel is not state["widget"]:
            return
        self._active_editor_state = None
        if not self._cleaned_up and not is_qt_deleted(self):
            if state["modified"] and is_layer_alive(state["layer"]):
                self._history.push(state["layer"].id(), state["adapter"].mode_id, state["snapshot"])
            if is_layer_alive(self._current_layer):
                self.reload_rules(preserve_selection={state["uid"]})

    def _close_sub_panels(self, commit_history: bool = True) -> None:
        if not commit_history:
            self._active_editor_state = None
        if not hasattr(self, "panel_stack") or is_qt_deleted(self.panel_stack):
            self._active_editor_state = None
            return
        try:
            if self.panel_stack.currentPanel() is not self.main_panel:
                self.panel_stack.acceptAllPanels()
        except RuntimeError:
            pass
        self._active_editor_state = None

    # ------------------------------------------------------------ Context Menu
    def _show_context_menu(self, pos: QtCore.QPoint) -> None:
        if self._adapter is None or self._current_layer is None:
            return
        menu = QtWidgets.QMenu(self)
        sel = self.selected_uids()
        has_sel = bool(sel)

        menu.addAction(
            theme_icon("symbologyEdit.svg"),
            "Edit Symbol / Label...",
            lambda: self.open_rule_editor(sel[0]),
        ).setEnabled(len(sel) == 1)
        menu.addSeparator()
        menu.addAction(
            theme_icon("mActionShowSelectedLayers.svg"), "Show Selected", self.show_selected
        ).setEnabled(has_sel)
        menu.addAction(
            theme_icon("mActionHideSelectedLayers.svg"), "Hide Selected", self.hide_selected
        ).setEnabled(has_sel)
        menu.addAction(
            theme_icon("mActionToggleSelectedLayers.svg"), "Toggle Selected", self.toggle_selected
        ).setEnabled(has_sel)
        menu.addAction(
            theme_icon("mActionHideDeselectedLayers.svg"),
            "Show Only Selected (Isolate)",
            self.isolate_selected,
        ).setEnabled(has_sel)
        menu.addSeparator()
        menu.addAction(
            theme_icon("mActionShowAllLayers.svg"),
            "Show All (Filtered)",
            lambda: self.set_all_filtered_enabled(True),
        )
        menu.addAction(
            theme_icon("mActionHideAllLayers.svg"),
            "Hide All (Filtered)",
            lambda: self.set_all_filtered_enabled(False),
        )
        menu.addAction(
            theme_icon("mActionInvertSelection.svg"),
            "Invert Visibility (Filtered)",
            self.invert_filtered,
        )
        menu.addSeparator()

        sel_menu = menu.addMenu("Select")
        sel_menu.addAction(
            "All Filtered Rules",
            lambda: self.select_uids({r.uid for r in self._visible_records}),
        )
        sel_menu.addAction(
            theme_icon("mActionInvertSelection.svg"), "Invert Selection", self.invert_selection
        )
        sel_menu.addAction(
            "Enabled Rules",
            lambda: self.select_uids({r.uid for r in self._visible_records if r.enabled}),
        )
        sel_menu.addAction(
            "Disabled Rules",
            lambda: self.select_uids({r.uid for r in self._visible_records if not r.enabled}),
        )
        if has_sel:
            rec_by_uid = {r.uid: r for r in self._visible_records}
            first_rec = rec_by_uid.get(sel[0])
            if first_rec is not None:
                if self._adapter.supports_sublayers:
                    sel_menu.addAction(
                        f"Same Sub-layer ({first_rec.sublayer or 'none'})",
                        lambda sub=first_rec.sublayer: self.select_uids(
                            {r.uid for r in self._visible_records if r.sublayer == sub}
                        ),
                    )
                sel_menu.addAction(
                    f"Same Geometry ({first_rec.geometry_label})",
                    lambda gm=first_rec.geometry_label: self.select_uids(
                        {r.uid for r in self._visible_records if r.geometry_label == gm}
                    ),
                )

        if self._adapter.is_labeling:
            menu.addAction(
                theme_icon("mActionEditCopy.svg"),
                "Copy Label / Text Style",
                self.copy_selected_text_style,
            ).setEnabled(has_sel)
            menu.addAction(
                theme_icon("mActionEditPaste.svg"),
                "Apply Label / Text Style...",
                lambda: self.open_text_style_dialog(
                    prefer_copied=self._copied_text_format is not None
                ),
            )
        menu.addSeparator()
        edit_menu = menu.addMenu(theme_icon("symbologyEdit.svg"), "Bulk Edit")
        edit_menu.addAction(
            theme_icon("mActionViewScaleInCanvas.svg"),
            "Zoom / Scale Range...",
            self.open_zoom_scale_dialog,
        )
        style_icon = (
            "propertyicons/labels.svg"
            if self._adapter.is_labeling
            else "propertyicons/symbology.svg"
        )
        edit_menu.addAction(
            theme_icon(style_icon), "Symbol / Label Style...", self.open_style_dialog
        )
        if self._adapter.is_labeling:
            edit_menu.addAction(
                theme_icon("propertyicons/labels.svg"),
                "Apply Label / Text Style (Style Manager / Copied)...",
                self.open_text_style_dialog,
            )
        edit_menu.addAction(
            theme_icon("mIconColorWheel.svg"),
            "Quick Color / HSL Adjust...",
            self.open_hsl_dialog,
        )
        edit_menu.addAction(
            theme_icon("mActionFilter2.svg"),
            "Find & Replace Filter...",
            self.open_filter_dialog,
        )
        edit_menu.addAction(
            theme_icon("symbologyEdit.svg"), "Bulk Rename...", self.open_rename_dialog
        )
        if self._adapter.supports_sublayers:
            edit_menu.addAction(
                theme_icon("mIconVectorTileLayer.svg"),
                "Assign Sub-layer...",
                self.open_sublayer_dialog,
            )

        menu.addSeparator()
        menu.addAction(
            theme_icon("mActionDuplicateLayer.svg"),
            "Duplicate Selected",
            self.duplicate_selected,
        ).setEnabled(has_sel)
        menu.addAction(
            theme_icon("mActionArrowUp.svg"),
            "Move Up",
            lambda: self.move_selected("up"),
        ).setEnabled(has_sel)
        menu.addAction(
            theme_icon("mActionArrowDown.svg"),
            "Move Down",
            lambda: self.move_selected("down"),
        ).setEnabled(has_sel)
        menu.addAction(
            theme_icon("mActionDeleteSelected.svg"),
            "Delete Selected",
            self.delete_selected,
        ).setEnabled(has_sel)

        exec_dialog(menu, self.tree.viewport().mapToGlobal(pos))

    # ---------------------------------------------------------- Status Updates
    def _update_status_and_buttons(self) -> None:
        has_layer = is_layer_alive(self._current_layer) and self._adapter is not None
        sel_count = len(self.selected_uids())
        total = len(self._all_records)
        shown = len(self._visible_records)
        enabled = sum(1 for r in self._all_records if r.enabled)

        for btn in (
            self.btn_visibility,
            self.btn_refresh,
        ):
            btn.setEnabled(has_layer)

        self.bulk_section.sync_context(
            self._adapter,
            has_layer=has_layer,
            sel_count=sel_count,
            filtered_count=shown,
            sublayers=(r.sublayer for r in self._all_records),
        )

        has_canvas = self._iface is not None and self._iface.mapCanvas() is not None
        self.btn_inspect.setEnabled(has_layer and has_canvas)
        if not (has_layer and has_canvas) and self.btn_inspect.isChecked():
            self._deactivate_inspect_tool()

        if has_layer:
            lid = self._current_layer.id()
            mid = self._adapter.mode_id
            self.btn_undo.setEnabled(self._history.can_undo(lid, mid))
            self.btn_redo.setEnabled(self._history.can_redo(lid, mid))

            zoom, scale = self._current_view_context()
            view_txt = ""
            if zoom is not None:
                view_txt = f" · z{zoom}"
            elif scale is not None and scale > 0:
                view_txt = f" · 1:{int(round(scale)):,}"
            filter_txt = f" ({shown} shown)" if shown != total else ""
            self.lbl_status.setText(
                f"{enabled}/{total} enabled{filter_txt} · {sel_count} sel{view_txt}"
            )
        else:
            self.btn_undo.setEnabled(False)
            self.btn_redo.setEnabled(False)
            self.lbl_status.setText("Select a Vector Tile or Rule-Based layer")
