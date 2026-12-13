"""Install a Krab wheel where nothing else is, and check what arrived.

With a folder, it checks the one wheel there: `make dist` does that to the files a
release is about to publish. Without one, it checks a wheel built through the source
archive, and then has `make dist` build and check one the way a release does.
"""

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


def source_version() -> str:
    return run("make", "--silent", "--no-print-directory", "version", cwd=ROOT)


def check(folder: Path) -> None:
    """`folder` must hold one wheel of this version and nothing else, and it must work."""
    version = source_version()
    wheel = folder.resolve() / f"imitation_krab-{version}-py3-none-any.whl"
    found = sorted(path.name for path in folder.iterdir())
    if found != [wheel.name]:
        raise SystemExit(f"expected only {wheel.name}, and found {', '.join(found) or 'nothing'}")

    with tempfile.TemporaryDirectory() as name:
        # Everything runs here, away from the source tree.
        away = Path(name)
        venv.create(away / "clean", with_pip=True)
        python = away / "clean" / "bin" / "python"
        run(python, "-m", "pip", "install", "--no-deps", "--no-index", wheel, cwd=away)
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


def main() -> None:
    if len(sys.argv) == 2:
        check(Path(sys.argv[1]))
        return
    with tempfile.TemporaryDirectory() as name:
        built = Path(name) / "built"
        run(sys.executable, "-m", "build", "--outdir", built, ROOT, cwd=Path(name))
        archives = list(built.glob("*.tar.gz"))
        if len(archives) != 1:
            raise SystemExit("expected exactly one source archive")
        archives[0].unlink()
        check(built)
        run("make", "--silent", "dist", f"DIST={Path(name) / 'dist'}", cwd=ROOT)
        print("A release would build and check it the same way.")


if __name__ == "__main__":
    main()
