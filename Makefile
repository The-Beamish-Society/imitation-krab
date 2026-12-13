PYTHON := .venv/bin/python
DIST := dist

.DEFAULT_GOAL := help
.PHONY: help setup lint test package image check version dist

help: ## What you can run here
	@awk -F ':.*## ' '/^[a-z-]+:.*## / { printf "make %-8s %s\n", $$1, $$2 }' Makefile

setup: ## Get ready from a clean checkout
	python3 -m venv .venv
	$(PYTHON) -m pip install --quiet --disable-pip-version-check -e '.[test]'

lint: ## Obvious mistakes
	$(PYTHON) -m ruff check .

test: ## The complete suite, with its branch-coverage floor
	$(PYTHON) -m coverage run --branch -m unittest discover -s tests -v
	$(PYTHON) -m coverage report

package: ## The wheel builds, installs cleanly, starts and carries its schemas
	$(PYTHON) tools/check_package.py

image: ## The Docker image builds, starts and answers
	sh tools/check_image.sh

check: lint test package image ## Everything CI runs through make

version: ## This version, and nothing else
	@PYTHONPATH=src python3 -c 'from imitation_krab import __version__; print(__version__)'

dist: ## The wheel a release publishes, checked, in a new dist/
	mkdir "$(DIST)"
	$(PYTHON) -m build --wheel --outdir "$(DIST)"
	$(PYTHON) tools/check_package.py "$(DIST)"
