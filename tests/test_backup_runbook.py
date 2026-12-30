from __future__ import annotations

import os
import re
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from imitation_krab.cli import build_parser


class BackupRunbookTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.fake_bin = self.root / "bin"
        self.fake_bin.mkdir()
        self.compose_dir = self.root / "repository"
        self.compose_dir.mkdir()
        (self.compose_dir / "compose.yaml").write_text(
            "name: imitation-krab\nservices: {}\n", encoding="utf-8"
        )
        self.database_backups = self.root / "database-backups"
        self.pepper_backups = self.root / "pepper-backups"
        self.database_backups.mkdir(mode=0o700)
        self.pepper_backups.mkdir(mode=0o700)
        self.database_recipient = self.root / "database-recipient.txt"
        self.pepper_recipient = self.root / "pepper-recipient.txt"
        self.database_recipient.write_text("age1database\n", encoding="utf-8")
        self.pepper_recipient.write_text("age1pepper\n", encoding="utf-8")
        self.script = (
            Path(__file__).resolve().parents[1]
            / "docs"
            / "examples"
            / "krab-host-backup.sh"
        )
        self._write_fake_tools()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _write_executable(self, name: str, body: str) -> None:
        path = self.fake_bin / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o700)

    def _write_fake_tools(self) -> None:
        self._write_executable(
            "uname",
            "#!/bin/sh\nprintf '%s\\n' Darwin\n",
        )
        self._write_executable(
            "logger",
            "#!/bin/sh\nexit 0\n",
        )
        self._write_executable(
            "docker",
            """#!/bin/sh
case " $* " in
    *" config --quiet "*) exit 0 ;;
esac
volume=
run_id=
last=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --volume)
            volume=$2
            shift 2
            ;;
        --env)
            case "$2" in
                KRAB_BACKUP_RUN_ID=*) run_id=${2#KRAB_BACKUP_RUN_ID=} ;;
            esac
            shift 2
            ;;
        *)
            last=$1
            shift
            ;;
    esac
done
host_dir=${volume%%:*}
case "$last" in
    /var/lib/imitation-krab/export/krab-*.db)
        printf '%s' database >"$host_dir/${last##*/}"
        ;;
    *)
        if [ -n "$run_id" ]; then
            printf '%s' pepper >"$host_dir/pepper-$run_id.key"
        else
            printf '%s\n' "fake docker received an unknown invocation" >&2
            exit 2
        fi
        ;;
esac
""",
        )
        self._write_executable(
            "age",
            """#!/bin/sh
output=
input=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --encrypt) shift ;;
        --recipients-file) shift 2 ;;
        --output)
            output=$2
            shift 2
            ;;
        *)
            input=$1
            shift
            ;;
    esac
done
if [ "${FAKE_AGE_FAIL:-0}" = 1 ]; then
    printf '%s\n' "simulated encryption failure" >&2
    exit 1
fi
cp "$input" "$output"
""",
        )

    def _environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        environment.update(
            {
                "PATH": f"{self.fake_bin}:/usr/bin:/bin",
                "KRAB_COMPOSE_DIR": str(self.compose_dir),
                "KRAB_DB_BACKUP_DIR": str(self.database_backups),
                "KRAB_PEPPER_BACKUP_DIR": str(self.pepper_backups),
                "KRAB_DB_AGE_RECIPIENT_FILE": str(self.database_recipient),
                "KRAB_PEPPER_AGE_RECIPIENT_FILE": str(self.pepper_recipient),
                "KRAB_BACKUP_KEEP": "2",
            }
        )
        return environment

    def _run_wrapper(self, **overrides: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/bin/sh", str(self.script)],
            check=False,
            capture_output=True,
            text=True,
            env={**self._environment(), **overrides},
            timeout=15,
        )

    def test_restore_drill_uses_supported_commands_after_startup(self) -> None:
        guide = self.script.parents[1] / "backup-and-recovery.md"
        drill = guide.read_text(encoding="utf-8").split("## Quarterly isolated restore drill")[1]
        parser = build_parser()
        commands = []
        for block in re.findall(r"```console\n(.*?)```", drill, re.DOTALL):
            for line in block.replace("\\\n", " ").splitlines():
                if not line.strip().startswith("krab "):
                    continue
                argv = shlex.split(line.split(">")[0].replace("$port", "18765"))
                args = parser.parse_args(argv[1:])
                commands.append(getattr(args, "admin_command", args.command))
        self.assertEqual(commands, ["serve", "health", "user-list", "project-list", "projects"])

    def test_reference_wrapper_publishes_one_encrypted_pair(self) -> None:
        completed = self._run_wrapper()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        database_files = list(self.database_backups.glob("krab-*.db.age"))
        pepper_files = list(self.pepper_backups.glob("krab-*.pepper.age"))
        markers = list(self.database_backups.glob("krab-*.complete"))
        self.assertEqual(len(database_files), 1)
        self.assertEqual(len(pepper_files), 1)
        self.assertEqual(len(markers), 1)
        self.assertEqual(database_files[0].read_bytes(), b"database")
        self.assertEqual(pepper_files[0].read_bytes(), b"pepper")
        run_id = database_files[0].name.removeprefix("krab-").removesuffix(
            ".db.age"
        )
        self.assertIn(f"run_id={run_id}\n", markers[0].read_text(encoding="utf-8"))
        self.assertIn("published complete encrypted pair", completed.stdout)
        self.assertFalse(list(self.database_backups.glob("*.partial")))
        self.assertFalse(list(self.pepper_backups.glob("*.partial")))
        self.assertFalse(list(self.database_backups.glob(".krab-staging-*")))
        self.assertFalse(list(self.pepper_backups.glob(".krab-staging-*")))

    def test_reference_wrapper_reports_failure_and_removes_plaintext(self) -> None:
        completed = self._run_wrapper(FAKE_AGE_FAIL="1")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("FAILED run", completed.stderr)
        self.assertIn("removing plaintext staging directory", completed.stderr)
        self.assertFalse(list(self.database_backups.glob("krab-*.db.age")))
        self.assertFalse(list(self.pepper_backups.glob("krab-*.pepper.age")))
        self.assertFalse(list(self.database_backups.glob("krab-*.complete")))
        self.assertFalse(list(self.database_backups.glob(".krab-staging-*")))
        self.assertFalse(list(self.pepper_backups.glob(".krab-staging-*")))

    def test_retention_checks_newer_pairs_before_deleting_an_older_pair(self) -> None:
        for missing in ("db", "pepper"):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as tmp:
                db = Path(tmp) / "database"
                pepper = Path(tmp) / "pepper"
                db.mkdir()
                pepper.mkdir()
                for name in ("krab-20000101T000000Z-1", "krab-20000102T000000Z-2"):
                    (db / f"{name}.complete").touch()
                    (db / f"{name}.db.age").touch()
                    (pepper / f"{name}.pepper.age").touch()
                newer = "krab-20000102T000000Z-2"
                directory = db if missing == "db" else pepper
                (directory / f"{newer}.{missing}.age").unlink()
                prior = {*db.iterdir(), *pepper.iterdir()}
                completed = self._run_wrapper(
                    KRAB_DB_BACKUP_DIR=str(db), KRAB_PEPPER_BACKUP_DIR=str(pepper),
                    KRAB_BACKUP_KEEP="2",
                )
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn("incomplete pair: 20000102T000000Z-2", completed.stderr)
                self.assertNotIn("retention deleting", completed.stdout)
                self.assertTrue(all(path.is_file() for path in prior))
                self.assertEqual(len(list(db.glob("*.complete"))), 3)

    def test_incomplete_pair_is_reported_even_within_retention_limit(self) -> None:
        marker = self.database_backups / "krab-20000101T000000Z-1.complete"
        marker.touch()
        completed = self._run_wrapper(KRAB_BACKUP_KEEP="5")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("incomplete pair", completed.stderr)
        self.assertTrue(marker.exists())
        self.assertFalse((self.database_backups / ".krab-backup.lock").exists())

    def test_reference_wrapper_logs_and_prunes_only_complete_pairs(self) -> None:
        old_run_id = "20000101T000000Z-1"
        old_database = self.database_backups / f"krab-{old_run_id}.db.age"
        old_pepper = self.pepper_backups / f"krab-{old_run_id}.pepper.age"
        old_marker = self.database_backups / f"krab-{old_run_id}.complete"
        old_database.write_bytes(b"old database")
        old_pepper.write_bytes(b"old pepper")
        old_marker.write_text(f"run_id={old_run_id}\n", encoding="utf-8")
        completed = self._run_wrapper(KRAB_BACKUP_KEEP="1")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertFalse(old_database.exists())
        self.assertFalse(old_pepper.exists())
        self.assertFalse(old_marker.exists())
        self.assertEqual(len(list(self.database_backups.glob("krab-*.complete"))), 1)
        self.assertIn(f"retention deleting pepper artifact {old_pepper}", completed.stdout)
        self.assertIn(
            f"retention deleting database artifact {old_database}", completed.stdout
        )
        self.assertIn(
            f"retention deleting completion marker {old_marker}", completed.stdout
        )


if __name__ == "__main__":
    unittest.main()
