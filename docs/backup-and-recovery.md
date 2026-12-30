# Host-scheduled backup and paired recovery

Krab provides the consistency primitive: `krab admin backup` creates a new,
private SQLite snapshot with rollback-journal portability, then verifies SQLite
structural and foreign-key integrity. The host owns scheduling, encryption,
retention, monitoring, and recovery. The daemon does not contain a scheduler or
retention thread.

This runbook is deliberately separate from the container's normal data and
pepper volumes. A database snapshot contains plaintext communication content,
and its token digests are usable only with the matching 32-byte pepper. Treat
the encrypted database and encrypted pepper as one recovery pair, but protect
them with different recipients and locations.

## Recovery set and trust boundary

One complete run has the same run ID in three files:

- `krab-RUN_ID.db.age` in the database-backup directory;
- `krab-RUN_ID.pepper.age` in a separately protected pepper-backup directory;
- `krab-RUN_ID.complete` in the database-backup directory.

The completion marker is published only after both encrypted files exist.
Restore only a run with all three files. The marker is inventory, not a
cryptographic signature; `age` authenticates each encrypted file during
decryption.

The supplied [reference wrapper](examples/krab-host-backup.sh) is example
operator code. It is not installed, imported, or invoked by Krab. Review and
copy it to an operator-controlled absolute path before scheduling it. It:

1. asks the existing network-disabled `krab-admin` container for a verified
   SQLite snapshot;
2. copies the matching pepper through a second one-shot admin container;
3. uses bind-mounted staging directories outside Docker-managed volumes;
4. encrypts each artifact to a separate public `age` recipient;
5. removes plaintext staging on success or failure;
6. publishes a completion marker; and
7. retains a configured number of complete pairs, logging every deletion.

The wrapper never mounts the Docker socket inside a container and never gives
an agent access to a volume. It uses the host's Docker authority, so only the
human operator or a dedicated host scheduler account should run it.

## One-time preparation

Requirements:

- the repository checkout containing `compose.yaml` and the already-built
  `imitation-krab:local` image;
- Docker Compose v2;
- [`age`](https://github.com/FiloSottile/age), whose official CLI supports
  recipient files with `--recipients-file` and reports failure with a nonzero
  exit status;
- two encrypted/off-volume host destinations; and
- two separately held age identities. Keep the secret identity files off the
  scheduled host when practical; the host needs only their public recipients.

Generate identities in an operator-controlled environment. These commands use
traditional compact age keys; `age-keygen -pq` is also available in current age
releases if its larger keys fit the recovery process.

```console
umask 077
age-keygen -o krab-db-backup-identity.txt
age-keygen -y krab-db-backup-identity.txt > krab-db-backup-recipients.txt
age-keygen -o krab-pepper-backup-identity.txt
age-keygen -y krab-pepper-backup-identity.txt > krab-pepper-backup-recipients.txt
```

Move the two identity files to separate protected recovery storage. Copy only
the two recipient files to the scheduled host. Do not put identity files,
tokens, the pepper, decrypted snapshots, or scheduler configuration containing
private material in the repository.

Create two dedicated host directories on encrypted storage. They must already
exist, must not be symlinks, and must not be Docker named volumes. Paths must be
absolute and contain no colon because Compose uses colon-delimited bind syntax.

```console
install -d -m 0700 /absolute/encrypted-volume/krab-database-backups
install -d -m 0700 /another/protected-volume/krab-pepper-backups
install -d -m 0700 /absolute/private-path/krab-backup-logs
```

On macOS, share both backup roots with Docker Desktop and run the wrapper from
the same logged-in account that owns the Docker context. On a conventional
Linux Docker Engine, the reference wrapper requires a root-owned systemd job so
it can prepare bind-mounted staging paths for the image's non-root UID 10001.
Rootless Docker installations should adapt that staging ownership explicitly
rather than weakening directory permissions globally.

## Manual proof before scheduling

Set only absolute paths and public recipient files:

```console
export KRAB_COMPOSE_DIR=/absolute/path/to/imitation-krab
export KRAB_DB_BACKUP_DIR=/absolute/encrypted-volume/krab-database-backups
export KRAB_PEPPER_BACKUP_DIR=/another/protected-volume/krab-pepper-backups
export KRAB_DB_AGE_RECIPIENT_FILE=/absolute/private-path/krab-db-backup-recipients.txt
export KRAB_PEPPER_AGE_RECIPIENT_FILE=/absolute/private-path/krab-pepper-backup-recipients.txt
export KRAB_BACKUP_KEEP=14
/absolute/operator-path/krab-host-backup.sh
```

A successful run logs `published complete encrypted pair RUN_ID` and
`completed run RUN_ID`. Confirm that the run ID exists in both protected
directories and has a completion marker. No `.partial` or `.krab-staging-*`
path should remain.

A power loss or `SIGKILL` can bypass shell cleanup. The next run then refuses
to pass `.krab-backup.lock` rather than guessing that no writer remains. Verify
that no backup process is active, record the failed run, and remove only that
stale lock, its `.partial` files, and its run-specific staging directories.
Ordinary deletion is not secure erasure on modern storage; this is why
plaintext staging belongs on an encrypted volume in the first place.

The wrapper checks every completion marker for both artifacts before deleting
anything, even when the count is below the retention limit. A missing artifact
stops pruning and makes the run fail visibly. The newly published pair and all
older files remain in place. Investigate the reported run ID before retrying.
When all pairs are present, the wrapper logs each file it removes.

Test the failure path too. A manual invocation with a nonexistent recipient
file must exit nonzero before touching the live database, print the reason on
stderr, and leave no completion marker:

```console
KRAB_DB_AGE_RECIPIENT_FILE=/definitely/missing \
  /absolute/operator-path/krab-host-backup.sh
test "$?" -ne 0
```

Do not consider scheduling complete until both the successful and failed run
are visible in the chosen log/alert path.

## macOS launchd at 03:00

Docker Desktop is normally tied to a login session, so the macOS-first example
is a user LaunchAgent. It runs only while that user's launchd domain is loaded;
use a system Docker engine and a LaunchDaemon if backups must run with no user
session.

Save the following as
`~/Library/LaunchAgents/com.psyberone.imitation-krab.backup.plist`, replacing
every placeholder with an absolute path. Recipient files contain public keys,
not identities.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "https://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.psyberone.imitation-krab.backup</string>
  <key>ProgramArguments</key>
  <array>
    <string>/absolute/operator-path/krab-host-backup.sh</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    <key>KRAB_COMPOSE_DIR</key>
    <string>/absolute/path/to/imitation-krab</string>
    <key>KRAB_DB_BACKUP_DIR</key>
    <string>/absolute/encrypted-volume/krab-database-backups</string>
    <key>KRAB_PEPPER_BACKUP_DIR</key>
    <string>/another/protected-volume/krab-pepper-backups</string>
    <key>KRAB_DB_AGE_RECIPIENT_FILE</key>
    <string>/absolute/private-path/krab-db-backup-recipients.txt</string>
    <key>KRAB_PEPPER_AGE_RECIPIENT_FILE</key>
    <string>/absolute/private-path/krab-pepper-backup-recipients.txt</string>
    <key>KRAB_BACKUP_KEEP</key>
    <string>14</string>
  </dict>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>3</integer>
    <key>Minute</key>
    <integer>0</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>/absolute/private-path/krab-backup-logs/stdout.log</string>
  <key>StandardErrorPath</key>
  <string>/absolute/private-path/krab-backup-logs/stderr.log</string>
</dict>
</plist>
```

Validate, load, and force one observed run:

```console
plutil -lint ~/Library/LaunchAgents/com.psyberone.imitation-krab.backup.plist
launchctl bootstrap "gui/$(id -u)" \
  ~/Library/LaunchAgents/com.psyberone.imitation-krab.backup.plist
launchctl kickstart -k \
  "gui/$(id -u)/com.psyberone.imitation-krab.backup"
launchctl print \
  "gui/$(id -u)/com.psyberone.imitation-krab.backup"
```

Inspect both log files and the encrypted pair. `launchctl print` exposes the
job's last exit status; the wrapper also writes completion or failure through
`logger` when available. Log rotation is a host responsibility.

## systemd or cron

On a Linux Docker host, put the same public configuration in a root-readable
mode-`0600` environment file and use a oneshot service. A timer with
`OnCalendar=*-*-* 03:00:00` and `Persistent=true` catches up after a missed run;
see the official [`systemd.timer`](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)
documentation. Quote environment-file values that contain spaces. stdout,
stderr, and exit status remain visible in the journal.

```ini
# /etc/systemd/system/imitation-krab-backup.service
[Unit]
Description=Encrypted Imitation Krab backup
Requires=docker.service
After=docker.service

[Service]
Type=oneshot
EnvironmentFile=/etc/imitation-krab/backup.env
ExecStart=/usr/local/libexec/krab-host-backup.sh
```

```ini
# /etc/systemd/system/imitation-krab-backup.timer
[Unit]
Description=Daily encrypted Imitation Krab backup

[Timer]
OnCalendar=*-*-* 03:00:00
Persistent=true
Unit=imitation-krab-backup.service

[Install]
WantedBy=timers.target
```

```console
systemctl daemon-reload
systemctl enable --now imitation-krab-backup.timer
systemctl start imitation-krab-backup.service
systemctl status imitation-krab-backup.service
journalctl -u imitation-krab-backup.service
```

Cron may invoke the same wrapper with an absolute environment file and redirect
both streams, but it does not catch up a missed run by itself. Do not duplicate
the backup logic in a crontab, and do not put private age identities there.

## Legacy upgrade space

Upgrades from schema 6 or earlier rebuild the items table. Krab copies up to
eight items at a time and releases their old pages for reuse, all in one
transaction. The main database keeps its 256 MiB limit. The new indexes and
larger rows still need room, and SQLite can use additional disk space for
its write-ahead log and temporary files.

Before upgrading, keep a verified backup pair and run the isolated restore
drill below with the intended Krab version. On the decrypted copy, record
these values before startup and again after the drill daemon stops. Keep
the directory writable so SQLite can create its journal side files.

```console
test -f "${restore_root:?set the isolated restore directory}/krab.db" &&
  sqlite3 "$restore_root/krab.db" '
    PRAGMA query_only = ON;
    SELECT version FROM schema_meta;
    PRAGMA page_size;
    PRAGMA page_count;
    PRAGMA freelist_count;'
```

The results are the schema version, bytes per page, allocated pages and
reusable pages, in order. Require schema 11 after startup, clean SQLite
checks and the expected authenticated project access. File size alone
cannot predict whether a migration fits.

If SQLite reports `database or disk is full`, stop the rollout. Check free
space on the database and temporary filesystems. Retry on a fresh copy after
resolving any disk shortage. If the failure persists, retain the original
database, pepper and matching Krab version. Report the four measurements
and the error without attaching private data. Keep the page limit intact.

## Quarterly isolated restore drill

Run this drill periodically and after changing Docker, age, storage, or Krab
versions. It must not reuse the live database path, pepper path, port, Compose
project, or token output directory.

1. Select one completion marker and locate the database and pepper artifacts
   with the exact same run ID.
2. Retrieve the two age identities through their separate recovery controls.
3. Decrypt into a new mode-`0700` directory on encrypted operator storage:

   ```console
   restore_root=$(mktemp -d /absolute/encrypted-volume/krab-restore.XXXXXX)
   chmod 0700 "$restore_root"
   age --decrypt --identity /protected/db-identity.txt \
     --output "$restore_root/krab.db" \
     /backup/root/krab-RUN_ID.db.age
   age --decrypt --identity /protected/pepper-identity.txt \
     --output "$restore_root/pepper.key" \
     /pepper/root/krab-RUN_ID.pepper.age
   chmod 0600 "$restore_root/krab.db" "$restore_root/pepper.key"
   ```

4. Verify SQLite before starting anything. `quick_check` must print only `ok`,
   and `foreign_key_check` must print nothing:

   ```console
   sqlite3 "$restore_root/krab.db" 'PRAGMA quick_check;'
   sqlite3 "$restore_root/krab.db" 'PRAGMA foreign_key_check;'
   ```

5. Choose an unused loopback port for the drill (18765 below). Set
   `probe_token_file` to the absolute path of a separately held probe or owner
   token that was active at the time of this snapshot. Use an account with a
   known project and role. Never add its token to the recovery set.

   Start the isolated copy first. Startup migrates older schemas before the
   read-only inventory commands can inspect them. The subshell waits for this
   daemon's own startup log, checks liveness and inventory, then makes an
   authenticated read. It stops the drill daemon on exit, including failure.

   ```console
   (
     set -eu
     : "${restore_root:?set the isolated restore directory}"
     : "${probe_token_file:?set the path to the probe token file}"
     export KRAB_DB="$restore_root/krab.db"
     export KRAB_PEPPER_FILE="$restore_root/pepper.key"
     port=18765
     server="http://127.0.0.1:$port"
     log="$restore_root/server.log"
     : >"$log"
     krab serve --host 127.0.0.1 --port "$port" --verbose >"$log" 2>&1 &
     restore_pid=$!
     cleanup() {
       kill "$restore_pid" 2>/dev/null || true
       wait "$restore_pid" 2>/dev/null || true
     }
     trap cleanup EXIT
     trap 'exit 1' HUP INT TERM
     tries=0
     until grep -Fq "listening on $server" "$log"; do
       if ! kill -0 "$restore_pid" 2>/dev/null || [ "$tries" -ge 60 ]; then
         echo "Restore daemon did not start. Inspect $log" >&2
         exit 1
       fi
       tries=$((tries + 1))
       sleep 1
     done
     krab --server "$server" health
     krab --json admin user-list
     krab --json admin project-list
     krab --json --server "$server" --token-file "$probe_token_file" projects
   )
   ```

6. Require a successful exit. Check the restored inventory and confirm the
   expected project and role in the final `projects` output. Only that last
   call exercises authentication against the recovered database and pepper.
   A successful health response alone proves liveness.

7. Record the run ID, Krab version, integrity results, probe account and project,
   test date, and operator. Remove the decrypted directory after the drill and
   log that deletion.

Do not automatically replace live state. A real recovery is a separately
approved maintenance operation: stop writers, preserve the current live state,
select one proven database/pepper pair, restore both together, start on
loopback, authenticate, compare inventory, and only then reopen agent traffic.
