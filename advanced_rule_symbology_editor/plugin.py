"""Main QGIS plugin lifecycle controller."""

from __future__ import annotations

import os
from typing import Optional

from qgis.PyQt import QtGui

from .panel import RuleEditorDockWidget
from .qt_compat import DockWidgetArea, QAction


class AdvancedRuleSymbologyEditorPlugin:
    """QGIS plugin managing the Advanced Rule-Based Symbology Editor dock panel."""

    MENU_NAME = "&Advanced Rule Symbology Editor"

    def __init__(self, iface) -> None:
        self.iface = iface
        self.action: Optional[QAction] = None
        self.dock_widget: Optional[RuleEditorDockWidget] = None

    def initGui(self) -> None:
        icon_path = os.path.join(os.path.dirname(__file__), "icons", "plugin_icon.svg")
        icon = QtGui.QIcon(icon_path) if os.path.exists(icon_path) else QtGui.QIcon()

        self.dock_widget = RuleEditorDockWidget(
            iface=self.iface, parent=self.iface.mainWindow()
        )
        self.iface.addDockWidget(DockWidgetArea.RightDockWidgetArea, self.dock_widget)
        self.dock_widget.hide()

        self.action = QAction(icon, "Advanced Rule Symbology Editor", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.setToolTip("Open Advanced Rule-Based Symbology Editor panel")
        self.action.toggled.connect(self._toggle_panel)
        self.dock_widget.visibilityChanged.connect(self._sync_action_state)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(self.MENU_NAME, self.action)

    def _toggle_panel(self, visible: bool) -> None:
        if self.dock_widget is None:
            return
        if visible:
            self.dock_widget.show()
            self.dock_widget.raise_()
            self.dock_widget.refresh_layer_list(select_active=True)
        else:
            self.dock_widget.hide()

    def _sync_action_state(self, visible: bool) -> None:
        if self.action is not None and self.action.isChecked() != visible:
            self.action.blockSignals(True)
            self.action.setChecked(visible)
            self.action.blockSignals(False)

    def unload(self) -> None:
        if self.action is not None:
            self.iface.removePluginMenu(self.MENU_NAME, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action = None
        if self.dock_widget is not None:
            self.dock_widget.cleanup()
            self.iface.removeDockWidget(self.dock_widget)
            self.dock_widget.deleteLater()
            self.dock_widget = None
