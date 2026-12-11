#!/usr/bin/env bash
# Install or update the cloud-check web app on the VM (run as the app user, e.g. deploy).
#
#   bash install.sh
#
# What it does
#   1. Downloads the code from GitHub into a temporary folder and runs the tests there.
#   2. Backs up the current .py files and jobs.sqlite3 into $APP_DIR/backups/<timestamp>/.
#   3. Copies the new .py files into $APP_DIR (jobs.sqlite3 and history/ are never touched).
#   4. Restarts the user-level systemd service and checks /health and the dashboard.
#   5. If the check fails, puts the previous files back and restarts again.
#
# Settings (environment variables)
#   APP_DIR     folder the service runs from          (default: $HOME/cloud-check)
#   SERVICE     systemd --user service name            (default: cloud-check-web)
#   BRANCH      git branch to install                  (default: claude/sweet-maxwell-ut8jh4)
#   PORT        port the app listens on                (default: 9187)
#   SOURCE_DIR  install from this local folder instead of downloading from GitHub
#   NO_RESTART  set to 1 to only copy files (no restart / health check)
set -euo pipefail

APP_DIR=${APP_DIR:-$HOME/cloud-check}
SERVICE=${SERVICE:-cloud-check-web}
BRANCH=${BRANCH:-claude/sweet-maxwell-ut8jh4}
PORT=${PORT:-9187}
REPO=jakkrawan1979/check-backup
FILES=(cloud_check_web.py cloud_check_style.py cloud_check_ui.py cloud_job_web.py cloud_job_import.py cloud_check_history.py)

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v python3 >/dev/null || die "python3 not found"
python3 - <<'PY' || die "Python 3.8 or newer is required"
import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)
PY
python3 -c 'import sys; sys.version_info < (3, 10) and print("WARNING: tested on Python 3.10+, this VM has", sys.version.split()[0])'
[ -d "$APP_DIR" ] || die "APP_DIR $APP_DIR does not exist (set APP_DIR=/path/to/cloud-check)"

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

if [ -n "${SOURCE_DIR:-}" ]; then
  say "Using local source $SOURCE_DIR"
  SRC=$SOURCE_DIR
else
  say "Downloading $REPO ($BRANCH)"
  url="https://codeload.github.com/$REPO/tar.gz/refs/heads/$BRANCH"
  if command -v curl >/dev/null; then curl -fsSL "$url" -o "$WORK/src.tgz"
  else wget -qO "$WORK/src.tgz" "$url"; fi
  mkdir "$WORK/src" && tar -xzf "$WORK/src.tgz" -C "$WORK/src" --strip-components=1
  SRC=$WORK/src
fi
for f in "${FILES[@]}"; do [ -f "$SRC/$f" ] || die "missing $f in source"; done

say "Running tests on the new code"
(cd "$SRC" && python3 -m unittest discover -s tests >"$WORK/test.log" 2>&1) \
  || { tail -30 "$WORK/test.log"; die "tests failed, nothing installed"; }
tail -1 "$WORK/test.log"

STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP=$APP_DIR/backups/$STAMP
say "Backing up current files to $BACKUP"
mkdir -p "$BACKUP" && chmod 700 "$APP_DIR/backups"
for f in "${FILES[@]}"; do [ -f "$APP_DIR/$f" ] && cp -p "$APP_DIR/$f" "$BACKUP/"; done
if [ -f "$APP_DIR/jobs.sqlite3" ]; then
  # Online-safe copy of the ledger (manual entries live here).
  python3 - "$APP_DIR/jobs.sqlite3" "$BACKUP/jobs.sqlite3" <<'PY'
import sqlite3, sys
src = sqlite3.connect(f'file:{sys.argv[1]}?mode=ro', uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst); dst.close(); src.close()
PY
  chmod 600 "$BACKUP/jobs.sqlite3"
fi

restore() {
  say "Rolling back to $BACKUP"
  for f in "${FILES[@]}"; do [ -f "$BACKUP/$f" ] && cp -p "$BACKUP/$f" "$APP_DIR/$f"; done
  systemctl --user restart "$SERVICE" || true
}

say "Installing new files into $APP_DIR"
for f in "${FILES[@]}"; do install -m 0644 "$SRC/$f" "$APP_DIR/$f"; done
rm -rf "$APP_DIR/__pycache__"
install -m 0644 "$SRC/cloud-check-web.service" "$APP_DIR/cloud-check-web.service.example"

if [ "${NO_RESTART:-0}" = 1 ]; then
  say "Files installed (NO_RESTART=1, service not restarted)"; exit 0
fi

say "Restarting $SERVICE"
systemctl --user restart "$SERVICE" || { restore; die "could not restart $SERVICE (check: systemctl --user status $SERVICE)"; }

check() {
  python3 - "$PORT" <<'PY'
import sys, urllib.request
base = f'http://127.0.0.1:{sys.argv[1]}'
assert urllib.request.urlopen(base + '/health', timeout=5).read() == b'ok'
page = urllib.request.urlopen(base + '/', timeout=10).read().decode()
assert 'id="daily"' in page and 'id="records"' in page
PY
}
for i in $(seq 1 15); do
  if check 2>/dev/null; then
    say "Done. New version is running on 127.0.0.1:$PORT (backup: $BACKUP)"
    exit 0
  fi
  sleep 1
done
journalctl --user -u "$SERVICE" -n 30 --no-pager 2>/dev/null || true
restore
die "health check failed after restart; previous version restored"
