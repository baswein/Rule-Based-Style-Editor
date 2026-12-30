"""Main QGIS plugin lifecycle controller."""

from __future__ import annotations

import os

from qgis.PyQt import QtGui

from .panel import RuleEditorDockWidget
from .qt_compat import DockWidgetArea, QAction, is_qt_deleted


class RuleBasedStyleEditorPlugin:
    """QGIS plugin managing the Rule Based Style Editor dock panel."""

    MENU_NAME = "&Rule Based Style Editor"

    def __init__(self, iface) -> None:
        self.iface = iface
        self.action: QAction | None = None
        self.dock_widget: RuleEditorDockWidget | None = None
        self._disposed = False

    def initGui(self) -> None:
        icon_path = os.path.join(os.path.dirname(__file__), "icons", "plugin_icon.svg")
        icon = QtGui.QIcon(icon_path) if os.path.exists(icon_path) else QtGui.QIcon()

        self.dock_widget = RuleEditorDockWidget(iface=self.iface, parent=self.iface.mainWindow())
        self.iface.addDockWidget(DockWidgetArea.RightDockWidgetArea, self.dock_widget)
        self.dock_widget.hide()

        self.action = QAction(icon, "Rule Based Style Editor", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.setToolTip("Open Rule Based Style Editor panel")
        self.action.toggled.connect(self._toggle_panel)
        self.dock_widget.visibilityChanged.connect(self._sync_action_state)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(self.MENU_NAME, self.action)

    def _toggle_panel(self, visible: bool) -> None:
        if self._disposed or is_qt_deleted(self.dock_widget):
            return
        if visible:
            self.dock_widget.show()
            self.dock_widget.raise_()
            self.dock_widget.refresh_layer_list(select_active=True)
        else:
            self.dock_widget.hide()

    def _sync_action_state(self, visible: bool) -> None:
        if self._disposed or is_qt_deleted(self.action):
            return
        if self.action.isChecked() != visible:
            self.action.blockSignals(True)
            self.action.setChecked(visible)
            self.action.blockSignals(False)

    def unload(self) -> None:
        self._disposed = True
        if self.action is not None and not is_qt_deleted(self.action):
            try:
                self.action.toggled.disconnect(self._toggle_panel)
            except (TypeError, RuntimeError):
                pass
            if not is_qt_deleted(self.iface):
                try:
                    self.iface.removePluginMenu(self.MENU_NAME, self.action)
                except RuntimeError:
                    pass
                try:
                    self.iface.removeToolBarIcon(self.action)
                except RuntimeError:
                    pass
            try:
                self.action.deleteLater()
            except RuntimeError:
                pass
        self.action = None
        if self.dock_widget is not None and not is_qt_deleted(self.dock_widget):
            try:
                self.dock_widget.visibilityChanged.disconnect(self._sync_action_state)
            except (TypeError, RuntimeError):
                pass
            self.dock_widget.cleanup()
            try:
                self.dock_widget.hide()
                self.dock_widget.setWidget(None)
            except RuntimeError:
                pass
            if not is_qt_deleted(self.iface):
                try:
                    self.iface.removeDockWidget(self.dock_widget)
                except RuntimeError:
                    pass
            try:
                self.dock_widget.deleteLater()
            except RuntimeError:
                pass
        self.dock_widget = None
