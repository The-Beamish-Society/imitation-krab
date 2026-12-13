"""The check on a wheel must refuse each way a wheel can be wrong."""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_package  # noqa: E402

SCHEMAS = {path.name: path.read_bytes() for path in (ROOT / "schemas/v1").glob("*.json")}


def wheel(folder: Path, schemas: dict[str, bytes], version: str, said: str) -> None:
    """A small installable wheel whose two commands print `said`."""
    info = f"imitation_krab-{version}.dist-info"
    files = {
        "imitation_krab/__init__.py": f"def main():\n    print({said!r})\n".encode(),
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: imitation-krab\nVersion: {version}\n".encode(),
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/entry_points.txt": b"[console_scripts]\nkrab = imitation_krab:main\n"
        b"krabd = imitation_krab:main\n",
    }
    data = f"imitation_krab-{version}.data/data/share/imitation-krab/schemas/v1/"
    files |= {data + name: body for name, body in schemas.items()}
    record = "".join(f"{name},,\n" for name in [*files, f"{info}/RECORD"])
    with zipfile.ZipFile(
        folder / f"imitation_krab-{version}-py3-none-any.whl", "w"
    ) as archive:
        for name, body in files.items():
            archive.writestr(name, body)
        archive.writestr(f"{info}/RECORD", record)


class PackageCheckTests(unittest.TestCase):
    def check(self, schemas=SCHEMAS, version="1.2.3", said="1.2.3", extra=()) -> None:
        with tempfile.TemporaryDirectory() as name, redirect_stdout(io.StringIO()):
            folder = Path(name)
            wheel(folder, schemas, version, said)
            for other in extra:
                (folder / other).write_text("x", encoding="utf-8")
            with mock.patch.object(check_package, "source_version", return_value="1.2.3"):
                check_package.check(folder)

    def test_a_good_wheel_passes(self) -> None:
        self.check()

    def test_what_is_wrong_is_refused(self) -> None:
        first = sorted(SCHEMAS)[0]
        for name, changes in (
            ("no schemas", {"schemas": {}}),
            ("one missing", {"schemas": {k: v for k, v in SCHEMAS.items() if k != first}}),
            ("one changed", {"schemas": {**SCHEMAS, first: b"{}"}}),
            ("one added", {"schemas": {**SCHEMAS, "extra.schema.json": b"{}"}}),
            ("another version inside", {"said": "1.2.4"}),
            ("another version on the file", {"version": "9.9.9"}),
            ("a second file", {"extra": ("README.md",)}),
        ):
            with self.subTest(name), self.assertRaises(SystemExit) as refused:
                self.check(**changes)
            self.assertIsInstance(refused.exception.code, str)


if __name__ == "__main__":
    unittest.main()
