#!/usr/bin/env bash
# Set up the daily automatic backup check (AWS S3 + IDrive e2) on the VM. Run as root or as the app user,
# after install.sh has copied cloud_auto_check.py into the app folder.
#
#   bash setup-auto-check.sh
#
# What it does (safe to run again; never overwrites your config or keys)
#   1. Creates $APP_DIR/auto_check.json from the example if it does not exist (edit buckets/endpoints).
#   2. Creates $APP_DIR/auto-check.env (mode 600) with empty key variables if it does not exist.
#   3. Installs a systemd user timer for the folder's owner that runs the check daily at
#      $AT Asia/Bangkok (and catches up after downtime), plus `loginctl enable-linger` so it runs
#      without anyone logged in.
#   4. If keys are filled in, runs one dry run (prints results, writes nothing).
#
# Settings: APP_DIR (default $HOME/cloud-check, else /home/deploy/cloud-check), AT (default 06:15),
#           BRANCH (where to fetch the example config from, if not next to this script).
set -euo pipefail

if [ -z "${APP_DIR:-}" ]; then
  APP_DIR=$HOME/cloud-check
  [ -d "$APP_DIR" ] || APP_DIR=/home/deploy/cloud-check
fi
AT=${AT:-06:15}
BRANCH=${BRANCH:-claude/sweet-maxwell-ut8jh4}
UNIT=cloud-check-auto

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

[ -d "$APP_DIR" ] || die "APP_DIR $APP_DIR does not exist"
[ -f "$APP_DIR/cloud_auto_check.py" ] || die "$APP_DIR/cloud_auto_check.py missing; run install.sh first"
[[ $AT =~ ^[0-2][0-9]:[0-5][0-9]$ ]] || die "AT must look like 06:15"
OWNER=$(stat -c %U "$APP_DIR"); GROUP=$(stat -c %G "$APP_DIR")
IS_ROOT=0; [ "$(id -u)" = 0 ] && IS_ROOT=1
[ "$IS_ROOT" = 1 ] || [ "$OWNER" = "$(id -un)" ] || die "$APP_DIR belongs to $OWNER; run as $OWNER or root"
HOME_DIR=$(getent passwd "$OWNER" | cut -d: -f6)
as_owner() { if [ "$IS_ROOT" = 1 ] && [ "$OWNER" != root ]; then runuser -u "$OWNER" -- "$@"; else "$@"; fi; }
user_systemctl() {
  local uid; uid=$(id -u "$OWNER")
  as_owner env XDG_RUNTIME_DIR="/run/user/$uid" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" systemctl --user "$@"
}

# Use the same history folder as the running web service, so the dashboard sees the results.
DATA_DIR=$(user_systemctl show cloud-check-web -p Environment 2>/dev/null | tr ' ' '\n' | sed -n 's/^\(Environment=\)\{0,1\}CLOUD_CHECK_DATA_DIR=//p' | head -1)
[ -n "$DATA_DIR" ] || DATA_DIR=$(systemctl show cloud-check-web -p Environment 2>/dev/null | tr ' ' '\n' | sed -n 's/^\(Environment=\)\{0,1\}CLOUD_CHECK_DATA_DIR=//p' | head -1)
DATA_DIR=${DATA_DIR:-$APP_DIR/history}
say "History folder: $DATA_DIR"

# Older Cron jobs that write the same daily history files would overwrite these results.
OLD_CRON=$( (crontab -u "$OWNER" -l 2>/dev/null || true; cat /etc/crontab /etc/cron.d/* 2>/dev/null || true) | grep -iE 'cloud|backup' | grep -v '^#' || true)
if [ -n "$OLD_CRON" ]; then
  echo "NOTE: existing Cron lines that may also write the daily check (disable them once the automatic check works):"
  echo "$OLD_CRON" | sed 's/^/  /'
fi

# 1. config
if [ ! -f "$APP_DIR/auto_check.json" ]; then
  HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
  if [ -f "$HERE/auto_check.example.json" ]; then
    as_owner cp "$HERE/auto_check.example.json" "$APP_DIR/auto_check.json"
  else
    as_owner curl -fsSL "https://raw.githubusercontent.com/jakkrawan1979/check-backup/$BRANCH/deploy/auto_check.example.json" \
      -o "$APP_DIR/auto_check.json"
  fi
  say "Created $APP_DIR/auto_check.json — edit the bucket names and the IDrive e2 endpoint"
else
  say "Keeping existing $APP_DIR/auto_check.json"
fi

# 2. keys file (only variable names; you type the values on the VM)
ENV_FILE=$APP_DIR/auto-check.env
if [ ! -f "$ENV_FILE" ]; then
  as_owner sh -c "umask 077; cat > '$ENV_FILE'" <<'EOF'
# Read-only keys for the automatic backup check. Keep this file private (mode 600).
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
IDRIVE_E2_ACCESS_KEY_ID=
IDRIVE_E2_SECRET_ACCESS_KEY=
EOF
  say "Created $ENV_FILE (mode 600) — fill in the keys with: nano $ENV_FILE"
else
  chmod 600 "$ENV_FILE"
  say "Keeping existing $ENV_FILE"
fi

# 3. systemd user timer
UNIT_DIR=$HOME_DIR/.config/systemd/user
as_owner mkdir -p "$UNIT_DIR"
as_owner sh -c "cat > '$UNIT_DIR/$UNIT.service'" <<EOF
[Unit]
Description=Cloud Check: daily automatic backup check (AWS S3 / IDrive e2)

[Service]
Type=oneshot
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
Environment=CLOUD_CHECK_DATA_DIR=$DATA_DIR
ExecStart=/usr/bin/env python3 $APP_DIR/cloud_auto_check.py --config $APP_DIR/auto_check.json $APP_DIR/jobs.sqlite3
SuccessExitStatus=1
EOF
as_owner sh -c "cat > '$UNIT_DIR/$UNIT.timer'" <<EOF
[Unit]
Description=Run the Cloud Check automatic backup check daily

[Timer]
OnCalendar=*-*-* $AT:00 Asia/Bangkok
Persistent=true
RandomizedDelaySec=120

[Install]
WantedBy=timers.target
EOF
if [ "$IS_ROOT" = 1 ]; then loginctl enable-linger "$OWNER" || true; fi
user_systemctl daemon-reload
user_systemctl enable --now "$UNIT.timer"
say "Timer installed:"
user_systemctl list-timers "$UNIT.timer" --no-pager || true

# 4. dry run when keys are present
if grep -Eq '^(AWS_SECRET_ACCESS_KEY|IDRIVE_E2_SECRET_ACCESS_KEY)=.+' "$ENV_FILE"; then
  say "Dry run (nothing is written):"
  as_owner sh -c "cd '$APP_DIR' && set -a && . '$ENV_FILE' && set +a && \
    CLOUD_CHECK_DATA_DIR='$DATA_DIR' python3 cloud_auto_check.py --config auto_check.json jobs.sqlite3 --dry-run" || true
else
  say "Keys are still empty. After filling them in, test with:"
  echo "  cd $APP_DIR && set -a && . ./auto-check.env && set +a && python3 cloud_auto_check.py --config auto_check.json jobs.sqlite3 --dry-run"
fi
echo
echo "Run a real check now:   systemctl --user start $UNIT   (as $OWNER)"
echo "See the last run:       journalctl --user -u $UNIT -n 50   (as $OWNER)"
