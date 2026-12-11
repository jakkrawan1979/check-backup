#!/usr/bin/env bash
# Set up the daily automatic backup check (AWS S3 + IDrive e2) on the VM. Run as root or as the app user,
# after install.sh has copied cloud_auto_check.py into the app folder.
#
#   bash setup-auto-check.sh
#
# What it does (safe to run again; Enter keeps every current value)
#   1. Creates $APP_DIR/auto_check.json from the example if it does not exist.
#   2. Asks for the AWS S3 region and the IDrive e2 endpoint/region (no bucket names: all buckets the key
#      can see are matched to customers by serial automatically), and for each of them
#      the Access Key ID, Secret Access Key and (optional) session Token. Keys are typed hidden and saved
#      only to $APP_DIR/auto-check.env (mode 600). For a non-interactive install, export the variables
#      AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_SESSION_TOKEN, IDRIVE_E2_ACCESS_KEY_ID,
#      IDRIVE_E2_SECRET_ACCESS_KEY, IDRIVE_E2_SESSION_TOKEN before running, with ASK=0.
#   3. Installs a systemd user timer for the folder's owner that runs the check daily at
#      $AT Asia/Bangkok (and catches up after downtime), plus `loginctl enable-linger` so it runs
#      without anyone logged in.
#   4. If keys are filled in, runs one dry run (prints results, writes nothing).
#
# Settings: ASK (0 = no questions), APP_DIR (default $HOME/cloud-check, else /home/deploy/cloud-check), AT (default 06:15),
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
DATA_DIR=$(user_systemctl show cloud-check-web -p Environment 2>/dev/null | tr ' ' '\n' | sed -n 's/^\(Environment=\)\{0,1\}CLOUD_CHECK_DATA_DIR=//p' | head -1 || true)
[ -n "$DATA_DIR" ] || DATA_DIR=$(systemctl show cloud-check-web -p Environment 2>/dev/null | tr ' ' '\n' | sed -n 's/^\(Environment=\)\{0,1\}CLOUD_CHECK_DATA_DIR=//p' | head -1 || true)
DATA_DIR=${DATA_DIR:-$APP_DIR/history}
say "History folder: $DATA_DIR"

# Older Cron jobs that write the same daily history files would overwrite these results.
OLD_CRON=$( (crontab -u "$OWNER" -l 2>/dev/null || true; cat /etc/crontab /etc/cron.d/* 2>/dev/null || true) | grep -iE 'cloud|backup' | grep -v '^#' || true)
if [ -n "$OLD_CRON" ]; then
  echo "NOTE: existing Cron lines that may also write the daily check (disable them once the automatic check works):"
  echo "$OLD_CRON" | sed 's/^/  /'
fi

# 1. config file (non-secret settings) from the example if missing
CONFIG=$APP_DIR/auto_check.json
if [ ! -f "$CONFIG" ]; then
  HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
  # Read as the current user (the installer's temporary folder is private to root), write as the owner.
  if [ -f "$HERE/auto_check.example.json" ]; then
    EXAMPLE=$(cat "$HERE/auto_check.example.json")
  else
    EXAMPLE=$(curl -fsSL "https://raw.githubusercontent.com/jakkrawan1979/check-backup/$BRANCH/deploy/auto_check.example.json")
  fi
  printf '%s\n' "$EXAMPLE" | as_owner sh -c "cat > '$CONFIG'"
fi
python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); c["targets"]["cloud-server"]; c["targets"]["cloud-backup"]' "$CONFIG" 2>/dev/null \
  || die "$CONFIG is not valid (JSON error or missing targets). Fix it, or delete it and run this script again to recreate it."
if [ "$IS_ROOT" = 1 ]; then chown "$OWNER:$GROUP" "$CONFIG"; fi

# 2. ask for region/endpoint, Access Key and Token of AWS and IDrive e2 (Enter keeps the current value)
ENV_FILE=$APP_DIR/auto-check.env
KEYS=(AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
      IDRIVE_E2_ACCESS_KEY_ID IDRIVE_E2_SECRET_ACCESS_KEY IDRIVE_E2_SESSION_TOKEN)
declare -A VAL
for k in "${KEYS[@]}"; do
  VAL[$k]=$( [ -f "$ENV_FILE" ] && sed -n "s/^$k=//p" "$ENV_FILE" | tail -1 || true)
  if [ "${ASK:-1}" = 0 ] && [ -n "${!k:-}" ]; then VAL[$k]=${!k}; fi   # ASK=0: take exported variables
done
cfg() { python3 -c 'import json,sys; t=json.load(open(sys.argv[1]))["targets"][sys.argv[2]]; print(t.get(sys.argv[3], ""))' "$CONFIG" "$1" "$2"; }
mask() { local v=$1; if [ -z "$v" ]; then echo "ยังไม่มี"; elif [ ${#v} -le 8 ]; then echo "****"; else echo "${v:0:4}****${v: -4}"; fi; }
ok_key() { [[ $1 =~ ^[A-Za-z0-9/+=._-]+$ ]]; }
TTY=0; if [ "${ASK:-1}" = 1 ] && { exec 3</dev/tty; } 2>/dev/null; then TTY=1; fi
ask() {            # ask VAR "label" current [secret]
  local __var=$1 label=$2 cur=$3 secret=${4:-} ans shown
  if [ "$TTY" = 0 ]; then printf -v "$__var" '%s' "$cur"; return; fi
  if [ -n "$secret" ]; then shown=$(mask "$cur"); else shown=${cur:-ยังไม่มี}; fi
  while :; do
    if [ -n "$secret" ]; then read -r -s -u 3 -p "  $label [$shown]: " ans; echo; else read -r -u 3 -p "  $label [$shown]: " ans; fi
    [ -z "$ans" ] && ans=$cur
    [ "$ans" = "-" ] && ans=
    if [ -n "$secret" ] && [ -n "$ans" ] && ! ok_key "$ans"; then echo "    มีตัวอักษรที่ไม่ใช่คีย์ ลองใหม่"; continue; fi
    printf -v "$__var" '%s' "$ans"; return
  done
}

if [ "$TTY" = 1 ]; then
  say "ตั้งค่าการเชื่อมต่อ (กด Enter = ใช้ค่าเดิม, พิมพ์ - = ล้างค่า, คีย์ลับจะไม่แสดงขณะพิมพ์)"
fi
[ "$TTY" = 1 ] && echo && echo "--- AWS S3 (Cloud-Server) ---"
ask S_REGION "Region" "$(cfg cloud-server region)"
ask K1 "AWS Access Key ID" "${VAL[AWS_ACCESS_KEY_ID]}" s
ask K2 "AWS Secret Access Key" "${VAL[AWS_SECRET_ACCESS_KEY]}" s
ask K3 "AWS Session Token (ถ้าไม่มีกด Enter)" "${VAL[AWS_SESSION_TOKEN]}" s
[ "$TTY" = 1 ] && echo && echo "--- IDrive e2 (Cloud-Backup) ---"
ask B_ENDPOINT "IDrive e2 endpoint (เช่น https://xxxx.idrivee2-12.com)" "$(cfg cloud-backup endpoint | sed 's/.*CHANGE-ME.*//')"
ask B_REGION "Region" "$(cfg cloud-backup region)"
ask K4 "IDrive e2 Access Key ID" "${VAL[IDRIVE_E2_ACCESS_KEY_ID]}" s
ask K5 "IDrive e2 Secret Access Key" "${VAL[IDRIVE_E2_SECRET_ACCESS_KEY]}" s
ask K6 "IDrive e2 Token (ถ้าไม่มีกด Enter)" "${VAL[IDRIVE_E2_SESSION_TOKEN]}" s
[ "$TTY" = 1 ] && exec 3<&-
for v in "$K1" "$K2" "$K3" "$K4" "$K5" "$K6"; do [ -z "$v" ] || ok_key "$v" || die "a key contains characters that are not allowed"; done

# Non-secret settings into auto_check.json (values passed on stdin, not on the command line)
printf '%s\n' "$S_REGION" "$B_ENDPOINT" "$B_REGION" | as_owner python3 -c '
import json, sys
path = sys.argv[1]
s_region, b_endpoint, b_region = [l.rstrip("\n") for l in sys.stdin.readlines()[:3]]
c = json.load(open(path))
s, b = c["targets"]["cloud-server"], c["targets"]["cloud-backup"]
for t, k, v in ((s, "region", s_region), (b, "endpoint", b_endpoint), (b, "region", b_region)):
    if v:
        t[k] = v
for t in (s, b):              # buckets are discovered automatically; keep only the exceptions map
    for k in ("bucket", "prefix", "prefixes"):
        t.pop(k, None)
    t.setdefault("buckets", {})
if s_region and "amazonaws.com" in s.get("endpoint", ""):
    s["endpoint"] = f"https://s3.{s_region}.amazonaws.com"
for t, n in ((s, "AWS_SESSION_TOKEN"), (b, "IDRIVE_E2_SESSION_TOKEN")):
    t.setdefault("session_token_env", n)
tmp = path + ".tmp"
with open(tmp, "w") as f:
    json.dump(c, f, ensure_ascii=False, indent=2); f.write("\n")
import os; os.replace(tmp, path)
' "$CONFIG"

# Keys into auto-check.env (mode 600); printf is a shell builtin, so keys never appear in `ps`
{
  echo "# Keys for the automatic backup check (written by setup-auto-check.sh). Keep private (mode 600)."
  printf 'AWS_ACCESS_KEY_ID=%s\nAWS_SECRET_ACCESS_KEY=%s\nAWS_SESSION_TOKEN=%s\n' "$K1" "$K2" "$K3"
  printf 'IDRIVE_E2_ACCESS_KEY_ID=%s\nIDRIVE_E2_SECRET_ACCESS_KEY=%s\nIDRIVE_E2_SESSION_TOKEN=%s\n' "$K4" "$K5" "$K6"
} | as_owner sh -c "umask 077; cat > '$ENV_FILE.tmp' && mv '$ENV_FILE.tmp' '$ENV_FILE'"
chmod 600 "$ENV_FILE"
say "Saved settings to $CONFIG and keys to $ENV_FILE (mode 600)"
[ -z "$K3$K6" ] || echo "NOTE: a session token is temporary (usually hours). When it expires the daily check fails until you run this script again with a new one."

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
  say "Keys are still empty. Run this script again to enter them: bash setup-auto-check.sh"
fi
echo
echo "Run a real check now:   systemctl --user start $UNIT   (as $OWNER)"
echo "See the last run:       journalctl --user -u $UNIT -n 50   (as $OWNER)"
