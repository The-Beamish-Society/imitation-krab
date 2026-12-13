"""What CI and a release run, word for word.

Weakening any of it has to be done here as well, on purpose. The shared workflow's own
wiring is tested where it lives, in The-Beamish-Society/.github.
"""

from __future__ import annotations

import json
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = re.compile(r"(@)[0-9a-f]{40}(  # v)\d+\.\d+\.\d+$", re.MULTILINE)

CI = """\
name: ci

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  check:
    uses: The-Beamish-Society/.github/.github/workflows/check.yml@COMMIT  # vVERSION
    with:
      checks: '["lint", "test", "package", "image"]'
      python: '["3.11", "3.14"]'
"""
PUBLISH = """\
name: publish

on:
  push:
    tags: ["v*"]

permissions:
  contents: read

jobs:
  release:
    permissions:
      contents: write
      checks: read
    uses: The-Beamish-Society/.github/.github/workflows/release.yml@COMMIT  # vVERSION
    with:
      python: "3.11"
"""
TARGETS = {
    "setup": [
        "python3 -m venv .venv",
        "$(PYTHON) -m pip install --quiet --disable-pip-version-check -e '.[test]'",
    ],
    "lint": ["$(PYTHON) -m ruff check ."],
    "test": [
        "$(PYTHON) -m coverage run --branch -m unittest discover -s tests -v",
        "$(PYTHON) -m coverage report",
    ],
    "package": ["$(PYTHON) tools/check_package.py"],
    "image": ["sh tools/check_image.sh"],
    "dist": [
        'mkdir "$(DIST)"',
        '$(PYTHON) -m build --wheel --outdir "$(DIST)"',
        '$(PYTHON) tools/check_package.py "$(DIST)"',
    ],
}


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


class CIPolicyTests(unittest.TestCase):
    def test_the_workflows_are_exactly_the_two_calls_at_a_full_commit(self) -> None:
        for name, expected in (("ci.yml", CI), ("publish.yml", PUBLISH)):
            with self.subTest(name=name):
                text = PIN.sub(r"\1COMMIT\2VERSION", read(f".github/workflows/{name}"))
                self.assertEqual(text, expected)
        self.assertEqual(
            sorted(path.name for path in (ROOT / ".github/workflows").iterdir()),
            ["ci.yml", "publish.yml"],
        )

    def test_every_target_runs_exactly_this(self) -> None:
        makefile = read("Makefile")
        self.assertTrue(makefile.startswith("PYTHON := .venv/bin/python\nDIST := dist\n"))
        for name, expected in TARGETS.items():
            with self.subTest(name=name):
                found = re.findall(
                    rf"^{name}:(.*)\n((?:\t.*\n?)*)", makefile, re.MULTILINE
                )
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0][0].split("##")[0].strip(), "")
                self.assertEqual(
                    [line.strip() for line in found[0][1].splitlines()], expected
                )
        self.assertRegex(makefile, r"(?m)^check: lint test package image ##")
        phony = re.search(r"^\.PHONY: (.*)$", makefile, re.MULTILINE)
        assert phony
        self.assertLessEqual({*TARGETS, "help", "check", "version"}, set(phony[1].split()))

    def test_the_coverage_floor_and_the_lint_rules(self) -> None:
        tools = tomllib.loads(read("pyproject.toml"))["tool"]
        self.assertEqual(tools["coverage"]["report"]["fail_under"], 85)
        for part in tools["coverage"].values():
            self.assertFalse({"omit", "exclude_lines", "exclude_also"} & set(part))
        self.assertEqual(tools["ruff"], {"lint": {"select": ["E4", "E7", "E9", "F"]}})

    def test_the_image_check_never_touches_the_running_servers_tag(self) -> None:
        check = read("tools/check_image.sh")
        self.assertIn("\nimage=imitation-krab:check\n", check)
        self.assertNotIn("imitation-krab:local", check)
        self.assertNotIn("compose", check)

    def test_complete_test_dependencies_are_explicit_and_runtime_stays_empty(
        self,
    ) -> None:
        project = tomllib.loads(read("pyproject.toml"))["project"]
        self.assertEqual(project["dependencies"], [])
        test_dependencies = project["optional-dependencies"]["test"]
        for name in ("build", "coverage", "jsonschema", "referencing", "ruff"):
            with self.subTest(name=name):
                self.assertTrue(
                    any(dependency.startswith(name) for dependency in test_dependencies)
                )

    def test_schema_identifiers_keep_the_name_they_were_published_under(self) -> None:
        schemas = sorted((ROOT / "schemas/v1").glob("*.schema.json"))
        self.assertTrue(schemas)
        for path in schemas:
            with self.subTest(schema=path.name):
                self.assertEqual(
                    json.loads(path.read_text(encoding="utf-8"))["$id"],
                    f"https://github.com/psyberone/imitation-krab/schemas/v1/{path.name}",
                )


if __name__ == "__main__":
    unittest.main()
