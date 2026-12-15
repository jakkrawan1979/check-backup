#!/usr/bin/env bash
# Automatic deploy: the VM installs every new commit of the GitHub branch by itself.
#
#   bash auto-deploy.sh setup    (as root, once) installs the timer; asks for a GitHub token only if needed
#   bash auto-deploy.sh status   deployed version, next look, recent log
#   bash auto-deploy.sh now      look for a new version right away
#   bash auto-deploy.sh pause    stop deploying automatically (resume turns it back on)
#   bash auto-deploy.sh resume
#   bash auto-deploy.sh remove   remove the timer, the token file and this script's state
#   bash auto-deploy.sh run      what the timer runs, as the app owner
#
# How it works
#   Every 5 minutes (at :02, :07, ...) a systemd user timer of the app owner (e.g. deploy) asks GitHub for the
#   newest commit of $BRANCH. If it is not the one already installed, it downloads exactly that commit and runs
#   its deploy/install.sh from the download (SOURCE_DIR): tests first, backup, install, restart, health
#   check, automatic rollback. The result goes to the Discord / e-mail channels set in auto_check.json.
#   A commit that failed is not tried again; the next commit is. Nothing happens while the backup check runs.
#   Only the 15 newest backups/<timestamp> folders are kept (KEEP_BACKUPS).
#
# The token (only while the repository is private; a public repository needs none): a fine-grained GitHub
# token for this repository only, Contents: Read-only, with an expiry date. It is stored in
# ~OWNER/.config/cloud-check/github-token (mode 600) and is only ever sent to api.github.com.
# Anyone who can push to $BRANCH can change what runs on the VM: protect the branch on GitHub
# (block force pushes and deletions) and keep the push rights to people you trust.
#
# Settings: APP_DIR (default $HOME/cloud-check, else /home/deploy/cloud-check), BRANCH, KEEP_BACKUPS (15),
#           GITHUB_TOKEN (setup only: use this token instead of asking; NO_TOKEN=1: public repository, no token).
set -euo pipefail

REPO=jakkrawan1979/check-backup
BRANCH=${BRANCH:-main}
UNIT=cloud-check-deploy
KEEP_BACKUPS=${KEEP_BACKUPS:-15}
if [ -z "${APP_DIR:-}" ]; then
  APP_DIR=$HOME/cloud-check
  [ -d "$APP_DIR" ] || APP_DIR=/home/deploy/cloud-check
fi

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

[ -d "$APP_DIR" ] || die "APP_DIR $APP_DIR does not exist"
[[ $KEEP_BACKUPS =~ ^[0-9]+$ ]] && [ "$KEEP_BACKUPS" -ge 3 ] || die "KEEP_BACKUPS must be a number, at least 3"
OWNER=$(stat -c %U "$APP_DIR"); GROUP=$(stat -c %G "$APP_DIR")
IS_ROOT=0; [ "$(id -u)" = 0 ] && IS_ROOT=1
[ "$IS_ROOT" = 1 ] || [ "$OWNER" = "$(id -un)" ] || die "$APP_DIR belongs to $OWNER; run as $OWNER or root"
HOME_DIR=$(getent passwd "$OWNER" | cut -d: -f6)
OWNER_UID=$(id -u "$OWNER")
as_owner() { if [ "$IS_ROOT" = 1 ] && [ "$OWNER" != root ]; then runuser -u "$OWNER" -- "$@"; else "$@"; fi; }
user_systemctl() {
  as_owner env XDG_RUNTIME_DIR="/run/user/$OWNER_UID" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$OWNER_UID/bus" \
    systemctl --user "$@"
}

TOKEN_FILE=$HOME_DIR/.config/cloud-check/github-token
SELF=$APP_DIR/auto-deploy.sh
DEPLOYED=$APP_DIR/.deployed-commit
FAILED=$APP_DIR/.deploy-failed-commit
LAST_ERROR=$APP_DIR/.deploy-last-error
UNIT_DIR=$HOME_DIR/.config/systemd/user

valid_token() { [[ $1 =~ ^[A-Za-z0-9_]{20,255}$ ]]; }

# api PATH ACCEPT: GitHub API of this repository; the token (if any) goes to curl on stdin, never on the
# command line. Without a token file the repository must be public (60 requests an hour is plenty).
api() {
  local token=
  if [ -e "$TOKEN_FILE" ]; then
    token=$(cat "$TOKEN_FILE")
    valid_token "$token" || { echo "token file $TOKEN_FILE is empty or damaged" >&2; return 1; }
  fi
  { [ -z "$token" ] || printf 'header = "Authorization: Bearer %s"\n' "$token"; } |
    curl -fsSL -K - --max-time 300 -H "Accept: $2" -H 'X-GitHub-Api-Version: 2022-11-28' \
      "https://api.github.com/repos/$REPO$1"
}

# tell SUBJECT < text: Discord / e-mail as set in auto_check.json; never fails the deploy.
tell() {
  [ -f "$APP_DIR/cloud_notify.py" ] && [ -f "$APP_DIR/auto_check.json" ] || { cat >/dev/null; return 0; }
  ( cd "$APP_DIR" && if [ -f auto-check.env ]; then set -a && . ./auto-check.env && set +a; fi
    python3 cloud_notify.py --config auto_check.json --subject "$1" ) || true
}

# report_error MESSAGE: print it, and notify only when it differs from the last one (no message every 5 minutes).
report_error() {
  echo "$1" >&2
  if [ "$1" != "$(cat "$LAST_ERROR" 2>/dev/null)" ]; then
    printf '%s\n' "$1" >"$LAST_ERROR"
    printf 'อัปเดตเว็บอัตโนมัติมีปัญหา: %s\nเว็บยังใช้เวอร์ชันเดิม (%s)\n' "$1" "$(cut -c1-7 "$DEPLOYED" 2>/dev/null || echo '?')" |
      tell "Cloud Check: อัปเดตอัตโนมัติมีปัญหา"
  fi
}

prune_backups() {
  local old
  old=$(find "$APP_DIR/backups" -mindepth 1 -maxdepth 1 -type d -regextype posix-extended \
          -regex '.*/[0-9]{8}-[0-9]{6}' 2>/dev/null | sort | head -n -"$KEEP_BACKUPS")
  [ -z "$old" ] || { echo "Removing old backups:"; echo "$old" | sed 's/^/  /'; echo "$old" | xargs -r rm -rf --; }
}

run() {
  [ "$(id -un)" = "$OWNER" ] || die "'run' is for $OWNER (the timer); as root use: bash auto-deploy.sh now"
  exec 9>"$APP_DIR/.deploy.lock"
  flock -n 9 || { echo "another deploy is running"; exit 0; }
  if systemctl --user is-active --quiet cloud-check-auto.service 2>/dev/null; then
    echo "the backup check is running; trying again next round"; exit 0
  fi

  local sha short subject top work
  sha=$(api "/commits/$BRANCH" application/vnd.github.sha) ||
    { report_error "ถาม GitHub ไม่ได้ (เน็ตขัดข้อง / repo เป็น private แต่ token หมดอายุหรือไม่มีสิทธิ์)"; exit 1; }
  [[ $sha =~ ^[0-9a-f]{40}$ ]] || { report_error "GitHub ตอบเลข commit ไม่ถูกต้อง"; exit 1; }
  if [ "$sha" = "$(cat "$DEPLOYED" 2>/dev/null)" ]; then rm -f "$LAST_ERROR"; echo "up to date (${sha:0:7})"; exit 0; fi
  if [ "$sha" = "$(cat "$FAILED" 2>/dev/null)" ]; then echo "${sha:0:7} failed before; waiting for a newer commit"; exit 0; fi
  short=${sha:0:7}
  subject=$(api "/commits/$sha" application/vnd.github+json |
            python3 -c 'import json,sys; print(json.load(sys.stdin)["commit"]["message"].splitlines()[0][:150])' 2>/dev/null || true)
  say "New version $short: $subject"

  work=$(mktemp -d); WORK_DIR=$work; trap 'rm -rf "${WORK_DIR:-}"' EXIT
  if ! api "/tarball/$sha" application/vnd.github+json >"$work/src.tgz"; then
    report_error "ดาวน์โหลดเวอร์ชัน $short ไม่ได้"; exit 1
  fi
  top=$(tar -tzf "$work/src.tgz" 2>/dev/null | head -1 || true)
  top=${top%/}; top=${top##*-}            # GitHub names the folder <owner>-<repo>-<full or short commit id>/
  [ "${#top}" -ge 7 ] && [[ $sha == "$top"* ]] || { report_error "ไฟล์ที่ดาวน์โหลดไม่ใช่เวอร์ชัน $short"; exit 1; }
  mkdir "$work/src" && tar -xzf "$work/src.tgz" -C "$work/src" --strip-components=1

  if APP_DIR="$APP_DIR" BRANCH="$BRANCH" SOURCE_DIR="$work/src" SKIP_AUTO_CHECK=1 \
       bash "$work/src/deploy/install.sh" >"$work/install.log" 2>&1; then
    cat "$work/install.log"
    printf '%s\n' "$sha" >"$DEPLOYED"; rm -f "$FAILED" "$LAST_ERROR"
    if [ -f "$work/src/deploy/auto-deploy.sh" ]; then   # update this script too (rename: safe while running)
      cp "$work/src/deploy/auto-deploy.sh" "$SELF.new" && chmod 755 "$SELF.new" && mv -f "$SELF.new" "$SELF"
    fi
    prune_backups
    printf 'อัปเดตเว็บ Cloud Check เป็นเวอร์ชัน %s แล้ว\n%s\n%s\n' "$short" "$subject" \
      "$(grep -E '^(Ran|OK|Done)|^==> Done' "$work/install.log" | tail -2)" | tell "Cloud Check: อัปเดตเป็น $short แล้ว"
    say "Deployed $short"
  else
    cat "$work/install.log"
    printf '%s\n' "$sha" >"$FAILED"
    printf 'อัปเดตเป็นเวอร์ชัน %s ไม่สำเร็จ เว็บยังใช้เวอร์ชันเดิม (%s)\n%s\n\nบรรทัดท้ายของ log:\n%s\n' \
      "$short" "$(cut -c1-7 "$DEPLOYED" 2>/dev/null || echo '?')" "$subject" "$(tail -8 "$work/install.log")" |
      tell "Cloud Check: อัปเดตเป็น $short ไม่สำเร็จ"
    die "deploy of $short failed; the previous version is still running"
  fi
}

# The service's output is tagged with SyslogIdentifier (unit filters miss lines of short-lived processes).
show_log() {
  if [ "$IS_ROOT" = 1 ]; then journalctl _UID="$OWNER_UID" -t "$UNIT" -n "${1:-30}" --no-pager || true
  else journalctl --user -t "$UNIT" -n "${1:-30}" --no-pager || true; fi
}

status() {
  echo "Branch:    $BRANCH"
  echo "Installed: $(cat "$DEPLOYED" 2>/dev/null || echo 'not yet by auto-deploy')"
  [ -f "$FAILED" ] && echo "Failed:    $(cat "$FAILED") (skipped until a newer commit)"
  [ -f "$LAST_ERROR" ] && echo "Problem:   $(cat "$LAST_ERROR")"
  user_systemctl list-timers "$UNIT.timer" --no-pager || true
  show_log 30
}

now() {
  say "Looking for a new version now"
  user_systemctl start "$UNIT.service" || true   # waits until it has finished
  show_log 40
}

setup() {
  [ "$IS_ROOT" = 1 ] || die "run setup as root"
  for c in curl flock python3 runuser; do command -v "$c" >/dev/null || die "$c is required"; done
  [ -f "$APP_DIR/cloud_notify.py" ] || die "install the app first with install.sh"
  user_systemctl cat cloud-check-web >/dev/null 2>&1 ||
    die "cloud-check-web is not a systemd user service of $OWNER; automatic deploy needs it to be"

  local token=${GITHUB_TOKEN:-} old= public=0
  [ -r "$TOKEN_FILE" ] && old=$(cat "$TOKEN_FILE")
  # A public repository needs no token: ask only when GitHub refuses an anonymous request.
  if [ "${NO_TOKEN:-0}" = 1 ] ||
     { [ -z "$token" ] && curl -fsS -o /dev/null --max-time 30 "https://api.github.com/repos/$REPO/commits/$BRANCH"; }; then
    public=1; token=
  elif [ -z "$token" ]; then
    { exec 3</dev/tty; } 2>/dev/null || die "the repository is private and there is no terminal: export GITHUB_TOKEN first"
    echo "The repository is private. GitHub token: fine-grained, repository check-backup only, Contents: Read-only (ไม่แสดงขณะพิมพ์)"
    [ -n "$old" ] && echo "(กด Enter = ใช้ token เดิม)"
    read -r -s -u 3 -p "  token: " token; echo; exec 3<&-
    [ -n "$token" ] || token=$old
  fi

  if [ "$public" = 1 ]; then
    rm -f "$TOKEN_FILE"
    say "Public repository: no token needed (any stored token was removed)"
  else
    valid_token "$token" || die "that does not look like a GitHub token"
    as_owner mkdir -p "$(dirname "$TOKEN_FILE")"
    chmod 700 "$(dirname "$TOKEN_FILE")"
    printf '%s\n' "$token" | as_owner sh -c "umask 077; cat > '$TOKEN_FILE.tmp' && mv '$TOKEN_FILE.tmp' '$TOKEN_FILE'"
  fi
  unset token GITHUB_TOKEN
  local head
  head=$(api "/commits/$BRANCH" application/vnd.github.sha) ||
    die "cannot read $REPO branch $BRANCH (private repository: check the token's repository access, Contents: Read-only, expiry)"
  say "GitHub works; newest commit on $BRANCH is ${head:0:7}"

  cat "${BASH_SOURCE[0]}" | as_owner sh -c "cat > '$SELF.new' && chmod 755 '$SELF.new' && mv -f '$SELF.new' '$SELF'"
  as_owner mkdir -p "$UNIT_DIR"
  as_owner sh -c "cat > '$UNIT_DIR/$UNIT.service'" <<EOF
[Unit]
Description=Cloud Check: install the newest version from GitHub ($BRANCH)

[Service]
Type=oneshot
Environment=APP_DIR=$APP_DIR BRANCH=$BRANCH KEEP_BACKUPS=$KEEP_BACKUPS
ExecStart=/bin/bash $SELF run
TimeoutStartSec=20min
Nice=10
SyslogIdentifier=$UNIT
EOF
  as_owner sh -c "cat > '$UNIT_DIR/$UNIT.timer'" <<EOF
[Unit]
Description=Cloud Check: look for a new version on GitHub every 5 minutes

[Timer]
OnCalendar=*:2/5
AccuracySec=30s

[Install]
WantedBy=timers.target
EOF
  loginctl enable-linger "$OWNER" || true
  user_systemctl daemon-reload
  user_systemctl enable --now "$UNIT.timer"
  say "Timer installed:"
  user_systemctl list-timers "$UNIT.timer" --no-pager || true
  now
  echo
  echo "Status:  bash $SELF status      Pause: bash $SELF pause      Resume: bash $SELF resume"
}

pause()  { user_systemctl disable --now "$UNIT.timer"; say "Automatic deploy paused (resume: bash $SELF resume)"; }
resume() { user_systemctl enable --now "$UNIT.timer"; say "Automatic deploy resumed"; user_systemctl list-timers "$UNIT.timer" --no-pager || true; }

remove() {
  user_systemctl disable --now "$UNIT.timer" 2>/dev/null || true
  rm -f "$UNIT_DIR/$UNIT.timer" "$UNIT_DIR/$UNIT.service" "$TOKEN_FILE" "$FAILED" "$LAST_ERROR" "$APP_DIR/.deploy.lock"
  user_systemctl daemon-reload || true
  say "Automatic deploy removed (token file deleted, if any; revoke that token on GitHub). The app keeps running."
}

case ${1:-} in
  setup) setup ;; run) run ;; status) status ;; now) now ;;
  pause) pause ;; resume) resume ;; remove) remove ;;
  *) sed -n '2,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
