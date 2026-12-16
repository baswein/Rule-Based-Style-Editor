"""Visibility presets and per-layer undo/redo history management."""

from __future__ import annotations

import json
from typing import Dict, List, Optional, Tuple

from .adapters import BaseRuleAdapter, RuleRecord

PRESET_PROPERTY_PREFIX = "arse_visibility_presets/"


class PresetManager:
    """Persist and apply named rule-visibility presets on QGIS layers."""

    @staticmethod
    def _prop_key(mode_id: str) -> str:
        return f"{PRESET_PROPERTY_PREFIX}{mode_id}"

    @classmethod
    def list_presets(cls, layer, mode_id: str) -> Dict[str, Dict[str, bool]]:
        """Return `{preset_name: {preset_signature: enabled_bool}}` stored on *layer*."""
        if layer is None:
            return {}
        raw = layer.customProperty(cls._prop_key(mode_id), "")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except (TypeError, ValueError):
            return {}

    @classmethod
    def save_preset(
        cls, layer, mode_id: str, name: str, records: List[RuleRecord]
    ) -> None:
        """Save current rule enabled states under *name* on *layer*."""
        if layer is None or not name.strip():
            return
        presets = cls.list_presets(layer, mode_id)
        presets[name.strip()] = {rec.preset_signature: rec.enabled for rec in records}
        layer.setCustomProperty(cls._prop_key(mode_id), json.dumps(presets))

    @classmethod
    def delete_preset(cls, layer, mode_id: str, name: str) -> bool:
        """Delete a named layer state from *layer*."""
        if layer is None:
            return False
        presets = cls.list_presets(layer, mode_id)
        if name not in presets:
            return False
        del presets[name]
        layer.setCustomProperty(cls._prop_key(mode_id), json.dumps(presets))
        return True

    @classmethod
    def rename_preset(
        cls, layer, mode_id: str, old_name: str, new_name: str, overwrite: bool = False
    ) -> bool:
        """Rename a saved layer state from *old_name* to *new_name*."""
        if layer is None:
            return False
        clean_new = new_name.strip()
        if not clean_new or clean_new == old_name:
            return False
        presets = cls.list_presets(layer, mode_id)
        if old_name not in presets:
            return False
        if clean_new in presets and not overwrite:
            return False
        presets[clean_new] = presets.pop(old_name)
        layer.setCustomProperty(cls._prop_key(mode_id), json.dumps(presets))
        return True

    @classmethod
    def apply_preset(
        cls,
        layer,
        adapter: BaseRuleAdapter,
        name: str,
        iface=None,
    ) -> Tuple[int, int]:
        """Apply a named preset via *adapter*, returning `(enabled_count, disabled_count)`."""
        presets = cls.list_presets(layer, adapter.mode_id)
        mapping = presets.get(name)
        if not mapping:
            return 0, 0
        records = adapter.load_rules(layer)
        to_enable: List[str] = []
        to_disable: List[str] = []
        for rec in records:
            if rec.preset_signature in mapping:
                want = bool(mapping[rec.preset_signature])
                if want and not rec.enabled:
                    to_enable.append(rec.uid)
                elif not want and rec.enabled:
                    to_disable.append(rec.uid)
        if to_enable:
            adapter.set_enabled(layer, to_enable, True, iface=iface)
        if to_disable:
            adapter.set_enabled(layer, to_disable, False, iface=iface)
        return len(to_enable), len(to_disable)


LayerStateManager = PresetManager


class UndoHistory:
    """In-memory per-(layer_id, mode_id) undo/redo stack for renderer snapshots."""

    def __init__(self, max_entries: int = 30) -> None:
        self._max_entries = max_entries
        self._undo: Dict[Tuple[str, str], List[object]] = {}
        self._redo: Dict[Tuple[str, str], List[object]] = {}

    def push(self, layer_id: str, mode_id: str, snapshot) -> None:
        """Record a pre-mutation snapshot and clear redo history."""
        if snapshot is None:
            return
        key = (layer_id, mode_id)
        stack = self._undo.setdefault(key, [])
        stack.append(snapshot)
        if len(stack) > self._max_entries:
            stack.pop(0)
        self._redo[key] = []

    def can_undo(self, layer_id: str, mode_id: str) -> bool:
        return bool(self._undo.get((layer_id, mode_id)))

    def can_redo(self, layer_id: str, mode_id: str) -> bool:
        return bool(self._redo.get((layer_id, mode_id)))

    def undo(self, layer, adapter: BaseRuleAdapter, iface=None) -> bool:
        if layer is None:
            return False
        key = (layer.id(), adapter.mode_id)
        stack = self._undo.get(key)
        if not stack:
            return False
        current = adapter.capture_snapshot(layer)
        previous = stack.pop()
        if current is not None:
            self._redo.setdefault(key, []).append(current)
        adapter.restore_snapshot(layer, previous, iface=iface)
        return True

    def redo(self, layer, adapter: BaseRuleAdapter, iface=None) -> bool:
        if layer is None:
            return False
        key = (layer.id(), adapter.mode_id)
        stack = self._redo.get(key)
        if not stack:
            return False
        current = adapter.capture_snapshot(layer)
        nxt = stack.pop()
        if current is not None:
            self._undo.setdefault(key, []).append(current)
        adapter.restore_snapshot(layer, nxt, iface=iface)
        return True
