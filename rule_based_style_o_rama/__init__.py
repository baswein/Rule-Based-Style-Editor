"""Entry point for the Rule-Based Style-o-Rama QGIS plugin."""


def classFactory(iface):
    """Instantiate and return the plugin controller for QGIS."""
    from .plugin import RuleBasedStyleORamaPlugin

    return RuleBasedStyleORamaPlugin(iface)
