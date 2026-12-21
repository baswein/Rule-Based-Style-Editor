"""Entry point for the Rule Based Style Editor QGIS plugin."""


def classFactory(iface):
    """Instantiate and return the plugin controller for QGIS."""
    from .plugin import RuleBasedStyleEditorPlugin

    return RuleBasedStyleEditorPlugin(iface)
