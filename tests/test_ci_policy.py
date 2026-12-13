from __future__ import annotations

import json
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHARED = r"The-Beamish-Society/\.github/\.github/workflows/%s\.yml@[0-9a-f]{40}"
CHECKS = ["lint", "test", "package", "image"]


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def target(name: str) -> str:
    """A Makefile target's own line and the lines it runs."""
    found = re.search(rf"^{name}:.*\n(?:\t.*\n)*", read("Makefile"), re.MULTILINE)
    assert found, f"the Makefile has no target {name}"
    return found.group(0)


class CIPolicyTests(unittest.TestCase):
    def test_ci_calls_the_pinned_shared_workflow_with_every_check(self) -> None:
        workflow = read(".github/workflows/ci.yml")
        self.assertEqual(
            re.findall(r"^\s*uses:\s*(\S+)", workflow, re.MULTILINE),
            re.findall(SHARED % "check", workflow),
        )
        self.assertEqual(len(re.findall(SHARED % "check", workflow)), 1)
        lists = dict(re.findall(r"^\s*(checks|python): '(\[.*\])'$", workflow, re.MULTILINE))
        self.assertEqual(json.loads(lists["checks"]), CHECKS)
        self.assertEqual(json.loads(lists["python"]), ["3.11", "3.14"])
        self.assertIn("permissions:\n  contents: read\n", workflow)
        self.assertFalse((ROOT / ".github/workflows/check.yml").exists())

    def test_make_check_runs_what_ci_runs(self) -> None:
        line = target("check").splitlines()[0]
        self.assertEqual(line.split("##")[0].split(":")[1].split(), CHECKS)
        phony = re.search(r"^\.PHONY: (.*)$", read("Makefile"), re.MULTILINE)
        assert phony
        for name in [*CHECKS, "help", "setup", "check", "version", "dist"]:
            with self.subTest(name=name):
                self.assertIn(name, phony.group(1).split())

    def test_the_tests_measure_branch_coverage_against_the_floor(self) -> None:
        recipe = target("test")
        self.assertIn("-m coverage run --branch -m unittest discover -s tests -v", recipe)
        self.assertIn("-m coverage report", recipe)
        report = tomllib.loads(read("pyproject.toml"))["tool"]["coverage"]["report"]
        self.assertEqual(report["fail_under"], 85)

    def test_the_package_check_keeps_every_proof_of_the_old_release(self) -> None:
        check = read("tools/check_package.py")
        for expected in ("--no-deps", "--version", "schemas", "cmp("):
            with self.subTest(expected=expected):
                self.assertIn(expected, check)

    def test_the_image_check_never_touches_the_running_servers_tag(self) -> None:
        check = read("tools/check_image.sh")
        self.assertIn("imitation-krab:check", check)
        self.assertNotIn("imitation-krab:local", check)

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

    def test_a_tag_calls_the_pinned_shared_release_and_nothing_else(self) -> None:
        workflow = read(".github/workflows/publish.yml")
        self.assertIn('tags: ["v*"]', workflow)
        self.assertEqual(
            re.findall(r"^\s*uses:\s*(\S+)", workflow, re.MULTILINE),
            re.findall(SHARED % "release", workflow),
        )
        self.assertEqual(len(re.findall(SHARED % "release", workflow)), 1)
        self.assertFalse((ROOT / ".github/workflows/release.yml").exists())
        for path in (ROOT / ".github/workflows").glob("*.y*ml"):
            lowered = path.read_text(encoding="utf-8").lower()
            for word in ("pypi", "twine", "--clobber", "workflow_dispatch"):
                with self.subTest(path=path.name, word=word):
                    self.assertNotIn(word, lowered)
        self.assertIn("build --wheel", target("dist"))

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
