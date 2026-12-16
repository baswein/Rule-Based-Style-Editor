#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PLUGIN_SRC="${REPO_DIR}/advanced_rule_symbology_editor"

install_for_profile() {
  local base_dir="$1"
  local plugins_dir="${base_dir}/profiles/default/python/plugins"
  local target="${plugins_dir}/advanced_rule_symbology_editor"
  mkdir -p "${plugins_dir}"
  ln -sfn "${PLUGIN_SRC}" "${target}"
  echo "Linked plugin -> ${target}"
}

if [[ "$(uname)" == "Darwin" ]]; then
  QGIS3_DIR="${HOME}/Library/Application Support/QGIS/QGIS3"
  QGIS4_DIR="${HOME}/Library/Application Support/QGIS/QGIS4"
  install_for_profile "${QGIS3_DIR}"
  if [[ -d "${QGIS4_DIR}" || -d "/Applications/QGIS.app" ]]; then
    install_for_profile "${QGIS4_DIR}"
  fi
else
  install_for_profile "${HOME}/.local/share/QGIS/QGIS3"
fi
