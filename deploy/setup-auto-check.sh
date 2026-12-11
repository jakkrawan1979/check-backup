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
#   3. Asks for the check time(s) (default 06:15; several allowed, e.g. 06:15,18:00) and the notifications:
#      Discord webhook and/or e-mail (SMTP), sent on problems only or on every run. Installs a systemd user
#      timer for the folder's owner at those times Asia/Bangkok (catches up after downtime), plus
#      `loginctl enable-linger` so it runs without anyone logged in. Run this script again to change them.
#   4. If keys are filled in, runs one dry run (prints results, writes nothing, notifies nobody).
#   5. Offers to send a test message to the notification channels.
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

# 2. ask for region/endpoint, keys, schedule and notifications (Enter keeps the current value)
ENV_FILE=$APP_DIR/auto-check.env
KEYS=(AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
      IDRIVE_E2_ACCESS_KEY_ID IDRIVE_E2_SECRET_ACCESS_KEY IDRIVE_E2_SESSION_TOKEN
      DISCORD_WEBHOOK_URL SMTP_USER SMTP_PASSWORD)
declare -A VAL
for k in "${KEYS[@]}"; do
  VAL[$k]=$( [ -f "$ENV_FILE" ] && sed -n "s/^$k=//p" "$ENV_FILE" | tail -1 | sed "s/^'\(.*\)'\$/\1/" || true)
  if [ "${ASK:-1}" = 0 ] && [ -n "${!k:-}" ]; then VAL[$k]=${!k}; fi   # ASK=0: take exported variables
done
# jget a.b.c [default]: read a value from auto_check.json (lists are joined with ",")
jget() { python3 -c 'import json,sys
v = json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."):
    v = v.get(k, {}) if isinstance(v, dict) else {}
print(",".join(map(str, v)) if isinstance(v, list) else (v if v not in ({}, None, "") else sys.argv[3]))' "$CONFIG" "$1" "${2:-}"; }
mask() { local v=$1; if [ -z "$v" ]; then echo "ยังไม่มี"; elif [ ${#v} -le 8 ]; then echo "****"; else echo "${v:0:4}****${v: -4}"; fi; }
valid() {          # valid TYPE VALUE
  case $1 in
    key) [[ $2 =~ ^[A-Za-z0-9/+=._-]+$ ]] ;;
    url) [[ $2 =~ ^https://(discord\.com|discordapp\.com|ptb\.discord\.com|canary\.discord\.com)/api/webhooks/[A-Za-z0-9/_-]+$ ]] ;;
    pw) [[ $2 != *"'"* && $2 != *$'\n'* ]] ;;
    times) [[ $2 =~ ^([01][0-9]|2[0-3]):[0-5][0-9](,([01][0-9]|2[0-3]):[0-5][0-9])*$ ]] ;;
    when) [[ $2 = problems || $2 = always ]] ;;
    sec) [[ $2 = starttls || $2 = ssl || $2 = none ]] ;;
    port) [[ $2 =~ ^[0-9]{1,5}$ ]] ;;
    *) [[ $2 != *$'\n'* ]] ;;
  esac
}
TTY=0; if [ "${ASK:-1}" = 1 ] && { exec 3</dev/tty; } 2>/dev/null; then TTY=1; fi
ask() {            # ask VAR "label" current [type] [secret]
  local __var=$1 label=$2 cur=$3 type=${4:-text} secret=${5:-} ans shown
  if [ "$TTY" = 0 ]; then printf -v "$__var" '%s' "$cur"; return; fi
  if [ -n "$secret" ]; then shown=$(mask "$cur"); else shown=${cur:-ยังไม่มี}; fi
  while :; do
    if [ -n "$secret" ]; then read -r -s -u 3 -p "  $label [$shown]: " ans; echo; else read -r -u 3 -p "  $label [$shown]: " ans; fi
    [ -z "$ans" ] && ans=$cur
    [ "$ans" = "-" ] && ans=
    case $type in text|pw) ;; *) ans=${ans// /} ;; esac   # keys, times, URLs never contain spaces
    if [ -n "$ans" ] && ! valid "$type" "$ans"; then echo "    รูปแบบไม่ถูกต้อง ลองใหม่"; continue; fi
    printf -v "$__var" '%s' "$ans"; return
  done
}

if [ "$TTY" = 1 ]; then
  say "ตั้งค่า (กด Enter = ใช้ค่าเดิม, พิมพ์ - = ล้างค่า, คีย์ลับจะไม่แสดงขณะพิมพ์)"
fi
[ "$TTY" = 1 ] && echo && echo "--- AWS S3 (Cloud-Server) ---"
ask S_REGION "Region" "$(jget targets.cloud-server.region)"
ask K1 "AWS Access Key ID" "${VAL[AWS_ACCESS_KEY_ID]}" key s
ask K2 "AWS Secret Access Key" "${VAL[AWS_SECRET_ACCESS_KEY]}" key s
ask K3 "AWS Session Token (ถ้าไม่มีกด Enter)" "${VAL[AWS_SESSION_TOKEN]}" key s
[ "$TTY" = 1 ] && echo && echo "--- IDrive e2 (Cloud-Backup) ---"
ask B_ENDPOINT "IDrive e2 endpoint (เช่น https://xxxx.idrivee2-12.com)" "$(jget targets.cloud-backup.endpoint | sed 's/.*CHANGE-ME.*//')"
ask B_REGION "Region" "$(jget targets.cloud-backup.region)"
ask K4 "IDrive e2 Access Key ID" "${VAL[IDRIVE_E2_ACCESS_KEY_ID]}" key s
ask K5 "IDrive e2 Secret Access Key" "${VAL[IDRIVE_E2_SECRET_ACCESS_KEY]}" key s
ask K6 "IDrive e2 Token (ถ้าไม่มีกด Enter)" "${VAL[IDRIVE_E2_SESSION_TOKEN]}" key s
[ "$TTY" = 1 ] && echo && echo "--- เวลาตรวจ ---"
ask SCHEDULE "เวลาตรวจทุกวัน (HH:MM, หลายเวลาคั่นด้วย , เช่น 06:15,18:00)" "$(jget schedule "${SCHEDULE:-$AT}")" times
[ -n "$SCHEDULE" ] || SCHEDULE=$AT
[ "$TTY" = 1 ] && echo && echo "--- แจ้งเตือน (เว้นว่าง = ไม่ใช้ช่องทางนั้น) ---"
ask WHEN "แจ้งเมื่อไร: problems = มีรายการไม่ผ่าน/ตรวจไม่ครบ, always = ทุกครั้ง" "$(jget notify.when problems)" when
ask N_HOOK "Discord webhook URL" "${VAL[DISCORD_WEBHOOK_URL]}" url s
ask M_HOST "SMTP server สำหรับอีเมล (เช่น smtp.gmail.com)" "$(jget notify.email.host)"
if [ -n "$M_HOST" ]; then
  ask M_PORT "SMTP port" "$(jget notify.email.port 587)" port
  ask M_SEC "การเข้ารหัส: starttls (port 587), ssl (port 465), none" "$(jget notify.email.security starttls)" sec
  ask M_USER "SMTP user (มักเป็นอีเมลผู้ส่ง)" "${VAL[SMTP_USER]}" pw
  ask M_PASS "SMTP password / app password" "${VAL[SMTP_PASSWORD]}" pw s
  ask M_FROM "อีเมลผู้ส่ง (From)" "$(jget notify.email.from "$M_USER")"
  ask M_TO "ส่งถึง (คั่นหลายอีเมลด้วย ,)" "$(jget notify.email.to)"
else
  M_PORT=; M_SEC=; M_USER=${VAL[SMTP_USER]}; M_PASS=${VAL[SMTP_PASSWORD]}; M_FROM=; M_TO=
fi
[ "$TTY" = 1 ] && exec 3<&-
for v in "$K1" "$K2" "$K3" "$K4" "$K5" "$K6"; do [ -z "$v" ] || valid key "$v" || die "a key contains characters that are not allowed"; done
[ -z "$N_HOOK" ] || valid url "$N_HOOK" || die "DISCORD_WEBHOOK_URL is not a Discord webhook URL"
valid pw "$M_USER" && valid pw "$M_PASS" || die "SMTP user/password must not contain a single quote"

# Non-secret settings into auto_check.json (values passed on stdin, not on the command line)
printf '%s\n' "$S_REGION" "$B_ENDPOINT" "$B_REGION" "$SCHEDULE" "${WHEN:-problems}" "$M_HOST" "$M_PORT" "$M_SEC" "$M_FROM" "$M_TO" \
  | as_owner python3 -c '
import json, os, sys
path = sys.argv[1]
(s_region, b_endpoint, b_region, schedule, when,
 m_host, m_port, m_sec, m_from, m_to) = [l.rstrip("\n") for l in sys.stdin.readlines()[:10]]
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
c["schedule"] = schedule.split(",")
n = c.setdefault("notify", {})
n["when"] = when
n["discord"] = {"webhook_env": "DISCORD_WEBHOOK_URL"}
if m_host:
    n["email"] = {"host": m_host, "port": int(m_port or 587), "security": m_sec or "starttls", "from": m_from,
                  "to": [a.strip() for a in m_to.split(",") if a.strip()],
                  "user_env": "SMTP_USER", "password_env": "SMTP_PASSWORD"}
else:
    n.pop("email", None)
tmp = path + ".tmp"
with open(tmp, "w") as f:
    json.dump(c, f, ensure_ascii=False, indent=2); f.write("\n")
os.replace(tmp, path)
' "$CONFIG"

# Secrets into auto-check.env (mode 600), single-quoted so both systemd and sh read them literally;
# printf is a shell builtin, so nothing appears in `ps`
{
  echo "# Keys for the automatic backup check (written by setup-auto-check.sh). Keep private (mode 600)."
  printf "AWS_ACCESS_KEY_ID='%s'\nAWS_SECRET_ACCESS_KEY='%s'\nAWS_SESSION_TOKEN='%s'\n" "$K1" "$K2" "$K3"
  printf "IDRIVE_E2_ACCESS_KEY_ID='%s'\nIDRIVE_E2_SECRET_ACCESS_KEY='%s'\nIDRIVE_E2_SESSION_TOKEN='%s'\n" "$K4" "$K5" "$K6"
  printf "DISCORD_WEBHOOK_URL='%s'\nSMTP_USER='%s'\nSMTP_PASSWORD='%s'\n" "$N_HOOK" "$M_USER" "$M_PASS"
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
ExecStart=/usr/bin/env python3 $APP_DIR/cloud_auto_check.py --config $APP_DIR/auto_check.json $APP_DIR/jobs.sqlite3 --scheduled
SuccessExitStatus=1
EOF
as_owner sh -c "cat > '$UNIT_DIR/$UNIT.timer'" <<EOF
[Unit]
Description=Cloud Check: look every 5 minutes whether a scheduled check time (auto_check.json "schedule") has come

[Timer]
OnCalendar=*:0/5
Persistent=true
AccuracySec=30s

[Install]
WantedBy=timers.target
EOF
if [ "$IS_ROOT" = 1 ]; then loginctl enable-linger "$OWNER" || true; fi
user_systemctl daemon-reload
user_systemctl enable --now "$UNIT.timer"
user_systemctl restart "$UNIT.timer"   # pick up a changed OnCalendar on re-runs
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

# 5. test message when a notification channel is set
if [ -n "$N_HOOK" ] || [ -n "$M_HOST" ]; then
  SEND=y
  if [ "$TTY" = 1 ] && { exec 3</dev/tty; } 2>/dev/null; then
    read -r -u 3 -p "  ส่งข้อความทดสอบไปยังช่องทางแจ้งเตือนตอนนี้เลยไหม? [Y/n]: " SEND || true; exec 3<&-
  elif [ "${ASK:-1}" = 0 ]; then SEND=n; fi
  if [[ ${SEND:-y} =~ ^[Yy]?$ ]]; then
    say "Test notification:"
    as_owner sh -c "cd '$APP_DIR' && set -a && . '$ENV_FILE' && set +a && \
      python3 cloud_auto_check.py --config auto_check.json jobs.sqlite3 --test-notify" || true
  fi
fi
echo
echo "Check times ($SCHEDULE) can be changed later on the web page: menu → ตั้งค่าเวลาและแจ้งเตือน"
echo "Run a real check now:   cd $APP_DIR && set -a && . ./auto-check.env && set +a && python3 cloud_auto_check.py --config auto_check.json jobs.sqlite3   (as $OWNER)"
echo "See the last run:       journalctl --user -u $UNIT -n 50   (as $OWNER)"
