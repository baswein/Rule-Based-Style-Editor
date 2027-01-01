PLUGIN_NAME := rule_based_style_o_rama
VERSION := $(shell sed -n 's/^version=//p' $(PLUGIN_NAME)/metadata.txt | head -n 1)

QGIS4_PYTHON ?= $(firstword $(wildcard /Applications/QGIS-final-*.app/Contents/MacOS/python /Applications/QGIS.app/Contents/MacOS/python))
QGIS3_HOME ?= /Applications/QGIS 3-44.app/Contents/Frameworks
QGIS3_PYTHON ?= /Applications/QGIS 3-44.app/Contents/MacOS/python3.12

TEST_ENV_COMMON = QT_QPA_PLATFORM=offscreen PYTHONNOUSERSITE=1 HOME=/tmp

.PHONY: lint format test test-qgis3 test-all package clean

lint:
	ruff check $(PLUGIN_NAME) tests
	ruff format --check $(PLUGIN_NAME) tests

format:
	ruff check --fix $(PLUGIN_NAME) tests
	ruff format $(PLUGIN_NAME) tests

test:
	@test -n "$(QGIS4_PYTHON)" || { echo "Set QGIS4_PYTHON to your QGIS 4 python executable"; exit 1; }
	$(TEST_ENV_COMMON) QGIS_CUSTOM_CONFIG_PATH=/tmp/qgis_cfg_rbse_4 \
		"$(QGIS4_PYTHON)" -s -m unittest discover -s tests -v; \
	rc=$$?; rm -f symbology-style.db; exit $$rc

test-qgis3:
	$(TEST_ENV_COMMON) QGIS_CUSTOM_CONFIG_PATH=/tmp/qgis_cfg_rbse_3 \
		PYTHONHOME="$(QGIS3_HOME)" "$(QGIS3_PYTHON)" -s -m unittest discover -s tests -v; \
	rc=$$?; rm -f symbology-style.db; exit $$rc

test-all: test test-qgis3

package:
	mkdir -p dist
	rm -f "dist/$(PLUGIN_NAME)-$(VERSION).zip"
	cp LICENSE "$(PLUGIN_NAME)/LICENSE" && \
	( zip -r "dist/$(PLUGIN_NAME)-$(VERSION).zip" "$(PLUGIN_NAME)" \
		-x "*/__pycache__/*" "*.pyc" "*.pyo" "*/.DS_Store" "*.DS_Store"; \
	  rc=$$?; rm -f "$(PLUGIN_NAME)/LICENSE"; exit $$rc )

clean:
	rm -rf dist build .pytest_cache symbology-style.db
	find . -type d -name "__pycache__" -prune -exec rm -rf {} +
