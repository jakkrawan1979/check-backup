#!/usr/bin/env bash
# Install or update the cloud-check web app on the VM. Run as root or as the app user (e.g. deploy).
#
#   bash install.sh
#
# What it does
#   1. Finds how the app is started (systemd --user service of the folder's owner, or a system
#      service) BEFORE touching anything; stops with a diagnosis if it cannot tell.
#   2. Downloads the code from GitHub into a temporary folder and runs the tests there.
#   3. Backs up the current .py files and jobs.sqlite3 into $APP_DIR/backups/<timestamp>/.
#   4. Copies the new .py files into $APP_DIR, owned by the folder's owner
#      (jobs.sqlite3 and history/ are never touched).
#   5. Restarts the service and checks /health and the dashboard.
#   6. If anything after step 4 fails, puts the previous files back and restarts again.
#   7. Runs deploy/setup-auto-check.sh: asks for the AWS S3 and IDrive e2 bucket, Access Key and Token
#      (Enter keeps current values) and installs the daily check timer.
#
# Settings (environment variables)
#   APP_DIR     folder the app runs from    (default: $HOME/cloud-check, else /home/deploy/cloud-check)
#   SERVICE     systemd unit name           (default: cloud-check-web)
#   BRANCH      git branch to install       (default: main)
#   REF         exact commit id to install instead of the branch head (avoids any download cache)
#   PORT        port the app listens on     (default: 9187)
#   SOURCE_DIR  install from this local folder instead of downloading from GitHub
#   NO_RESTART  set to 1 to only copy files (no restart / health check)
#   SKIP_AUTO_CHECK  set to 1 to skip the automatic-check setup (AWS / IDrive e2 keys) at the end
#   GITHUB_TOKEN  only if the repository is private: read-only token (fine-grained, this repo only, Contents:
#               Read-only). Enter it with: read -rs GITHUB_TOKEN && export GITHUB_TOKEN (not echoed, not in history).
#               A refused token falls back to the public download.
set -euo pipefail

if [ -z "${APP_DIR:-}" ]; then
  APP_DIR=$HOME/cloud-check
  [ -d "$APP_DIR" ] || APP_DIR=/home/deploy/cloud-check
fi
SERVICE=${SERVICE:-cloud-check-web}
BRANCH=${BRANCH:-main}
PORT=${PORT:-9187}
REPO=jakkrawan1979/check-backup
FILES=(cloud_check_web.py cloud_check_style.py cloud_check_ui.py cloud_job_web.py cloud_job_import.py cloud_customer_import.py cloud_stats.py cloud_check_history.py cloud_auto_check.py cloud_notify.py cloud_settings.py cloud_settings_web.py cloud_alerts.py cloud_customer_web.py cloud_customer_detail.py cloud_file_report.py cloud_export.py cloud_followup.py cloud_providers.py cloud_providers_web.py cloud_backup.py cloud_version.py)

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v python3 >/dev/null || die "python3 not found"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || die "Python 3.8 or newer is required"
python3 -c 'import sys; sys.version_info < (3, 10) and print("WARNING: tested on Python 3.10+, this VM has", sys.version.split()[0])'
[ -d "$APP_DIR" ] || die "APP_DIR $APP_DIR does not exist (set APP_DIR=/path/to/cloud-check)"

OWNER=$(stat -c %U "$APP_DIR")
GROUP=$(stat -c %G "$APP_DIR")
IS_ROOT=0; [ "$(id -u)" = 0 ] && IS_ROOT=1
if [ "$IS_ROOT" = 0 ] && [ "$OWNER" != "$(id -un)" ]; then
  die "$APP_DIR belongs to $OWNER; run this as $OWNER or as root"
fi

# systemctl --user for the folder's owner, also when this script runs as root.
user_systemctl() {
  if [ "$IS_ROOT" = 1 ] && [ "$OWNER" != root ]; then
    local uid; uid=$(id -u "$OWNER")
    runuser -u "$OWNER" -- env XDG_RUNTIME_DIR="/run/user/$uid" \
      DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" systemctl --user "$@"
  else
    systemctl --user "$@"
  fi
}

diagnose() {
  echo
  echo "--- How is the app running now? ---"
  echo "Process using port $PORT:"
  (ss -ltnp 2>/dev/null || netstat -ltnp 2>/dev/null) | grep -E ":$PORT\b" || echo "  (nothing listening on $PORT)"
  echo "cloud_check_web processes:"
  ps -eo user,pid,ppid,cmd | grep '[c]loud_check_web' || echo "  (none)"
  echo "System units matching 'cloud':"
  systemctl list-units --all --no-legend 2>/dev/null | grep -i cloud || echo "  (none)"
  echo "User units of $OWNER matching 'cloud':"
  user_systemctl list-units --all --no-legend 2>/dev/null | grep -i cloud || echo "  (none, or $OWNER has no running user manager)"
  echo "-----------------------------------"
}

MODE=
if [ "${NO_RESTART:-0}" = 1 ]; then
  MODE=none
elif user_systemctl cat "$SERVICE" >/dev/null 2>&1; then
  MODE=user
elif systemctl cat "$SERVICE" >/dev/null 2>&1; then
  MODE=system
  if [ "$IS_ROOT" = 0 ] && ! sudo -n true 2>/dev/null; then
    die "$SERVICE is a system service; run this script as root (sudo bash install.sh)"
  fi
else
  diagnose
  die "no systemd service named '$SERVICE' found (user service of $OWNER or system service). Nothing was changed.
Re-run with SERVICE=<name> using a unit listed above, or send this output for help."
fi
say "App folder $APP_DIR (owner $OWNER), service $SERVICE ($MODE)"

restart_service() {
  case $MODE in
    user) user_systemctl restart "$SERVICE" ;;
    system) if [ "$IS_ROOT" = 1 ]; then systemctl restart "$SERVICE"; else sudo -n systemctl restart "$SERVICE"; fi ;;
    none) return 0 ;;
  esac
}
service_logs() {
  case $MODE in
    user) user_systemctl status "$SERVICE" --no-pager -n 20 2>/dev/null || true ;;
    system) journalctl -u "$SERVICE" -n 30 --no-pager 2>/dev/null || true ;;
  esac
}

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

if [ -n "${SOURCE_DIR:-}" ]; then
  say "Using local source $SOURCE_DIR"
  SRC=$SOURCE_DIR
else
  say "Downloading $REPO (${REF:-$BRANCH})"
  got=0
  if [ -n "${GITHUB_TOKEN:-}" ]; then
    # private repository: GitHub API tarball; the token goes to curl on stdin, never on the command line
    command -v curl >/dev/null || die "curl is required with GITHUB_TOKEN"
    if printf 'header = "Authorization: Bearer %s"\n' "$GITHUB_TOKEN" |
         curl -fsSL -K - -H 'Accept: application/vnd.github+json' \
           "https://api.github.com/repos/$REPO/tarball/${REF:-$BRANCH}" -o "$WORK/src.tgz"; then
      got=1
    else
      echo "WARNING: GITHUB_TOKEN was refused (expired, wrong repository or mistyped); trying without it"
    fi
  fi
  if [ "$got" = 0 ]; then
    url="https://codeload.github.com/$REPO/tar.gz/${REF:-refs/heads/$BRANCH}"
    if command -v curl >/dev/null; then curl -fsSL "$url" -o "$WORK/src.tgz" ||
      die "download failed (if the repository is private, set a GITHUB_TOKEN that can read it, see the top of this file)"
    else wget -qO "$WORK/src.tgz" "$url" || die "download failed"; fi
  fi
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
[ "$IS_ROOT" = 1 ] && chown -R "$OWNER:$GROUP" "$APP_DIR/backups"

restore() {
  say "Rolling back to $BACKUP"
  for f in "${FILES[@]}"; do [ -f "$BACKUP/$f" ] && cp -p "$BACKUP/$f" "$APP_DIR/$f"; done
  restart_service || true
}

say "Installing new files into $APP_DIR"
OWN=(); [ "$IS_ROOT" = 1 ] && OWN=(-o "$OWNER" -g "$GROUP")
for f in "${FILES[@]}"; do install -m 0644 "${OWN[@]}" "$SRC/$f" "$APP_DIR/$f"; done
rm -rf "$APP_DIR/__pycache__"
install -m 0644 "${OWN[@]}" "$SRC/cloud-check-web.service" "$APP_DIR/cloud-check-web.service.example"

auto_check_setup() {
  [ "${SKIP_AUTO_CHECK:-0}" = 1 ] && return 0
  say "Automatic check setup (AWS S3 / IDrive e2)"
  APP_DIR="$APP_DIR" BRANCH="$BRANCH" bash "$SRC/deploy/setup-auto-check.sh" \
    || echo "WARNING: automatic-check setup did not finish; run deploy/setup-auto-check.sh again later"
}

if [ "$MODE" = none ]; then
  say "Files installed (NO_RESTART=1, service not restarted)"; auto_check_setup; exit 0
fi

say "Restarting $SERVICE"
if ! restart_service; then
  service_logs; restore; die "could not restart $SERVICE; previous version restored"
fi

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
    auto_check_setup
    exit 0
  fi
  sleep 1
done
service_logs
restore
die "health check failed after restart; previous version restored"
