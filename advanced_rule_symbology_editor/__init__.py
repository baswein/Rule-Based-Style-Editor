"""Entry point for the Advanced Rule-Based Symbology Editor QGIS plugin."""


def classFactory(iface):
    """Instantiate and return the plugin controller for QGIS."""
    from .plugin import AdvancedRuleSymbologyEditorPlugin

    return AdvancedRuleSymbologyEditorPlugin(iface)
