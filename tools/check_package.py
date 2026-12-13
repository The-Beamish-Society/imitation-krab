"""Build Krab, install the wheel where nothing else is, and check what arrived."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import venv
from filecmp import cmp
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*argv: object, cwd: Path) -> str:
    done = subprocess.run(
        [str(part) for part in argv], cwd=cwd, check=False, capture_output=True, text=True
    )
    if done.returncode != 0:
        raise SystemExit(f"{argv[0]} failed:\n{done.stdout}{done.stderr}")
    return done.stdout.strip()


def main() -> None:
    version = run("make", "--silent", "--no-print-directory", "version", cwd=ROOT)
    with tempfile.TemporaryDirectory() as name:
        # Everything after the build runs here, away from the source tree.
        away = Path(name)
        run(sys.executable, "-m", "build", "--outdir", away / "dist", ROOT, cwd=away)
        wheels = list((away / "dist").glob("*.whl"))
        if len(wheels) != 1 or len(list((away / "dist").glob("*.tar.gz"))) != 1:
            raise SystemExit("expected exactly one wheel and one source archive")

        venv.create(away / "clean", with_pip=True)
        python = away / "clean" / "bin" / "python"
        run(python, "-m", "pip", "install", "--no-deps", wheels[0], cwd=away)
        for command in ("krab", "krabd"):
            installed = run(python.with_name(command), "--version", cwd=away)
            if installed != version:
                raise SystemExit(f"{command} says {installed}, and the source says {version}")

        arrived = away / "clean" / "share" / "imitation-krab" / "schemas" / "v1"
        expected = {path.name: path for path in (ROOT / "schemas/v1").glob("*.schema.json")}
        if not expected or {path.name for path in arrived.glob("*")} != set(expected):
            raise SystemExit("the wheel does not carry exactly the published schemas")
        for schema, source in expected.items():
            if not cmp(source, arrived / schema, shallow=False):
                raise SystemExit(f"{schema} changed on its way into the wheel")
    print(f"The {version} wheel installs, starts and carries {len(expected)} schemas.")


if __name__ == "__main__":
    main()
