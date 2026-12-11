# Cloud check web

แดชบอร์ดผลตรวจสำรองข้อมูล Cloud-Server และ Cloud-Backup รายวัน
Daily backup-check dashboard. Python standard library only — no Flask, no build step.

## What changed in this version (ปรับปรุงล่าสุด)
- **New layout**: sticky top bar with previous/next day buttons, Thai Buddhist-era dates,
  one panel per service with a per-customer "tape" (one cell per customer, red = failed) so failures show at a glance.
- **ต้องตามต่อ** block lists every failed customer with the reason before the full tables.
- Client-side search plus **ทั้งหมด / ไม่ผ่าน / ผ่าน** filters on the automatic results and the ledger; failed rows sort first.
- Period summaries (day / month / year) with pass-rate bars; monthly table links each day.
- Manual entry form: Cloud-Backup-only fields hide for Cloud-Server, and the confirm dialog lists exactly what will be saved.
- Clear Thai error pages (e.g. stale form after a restart, missing field) instead of bare `400`.
- Dark mode, mobile layout, print stylesheet, keyboard focus, skip link, reduced-motion support.
- Security: CSP with per-request script nonce, `X-Frame-Options: DENY`, `noindex`, `Cache-Control: no-store`,
  LIKE wildcards escaped in search, read-only DB connection for page views.
- `CLOUD_CHECK_HOST`, `CLOUD_CHECK_PORT`, `CLOUD_CHECK_DB` environment variables (defaults: `127.0.0.1`, `9187`, `./jobs.sqlite3`).
- Automated tests (`tests/`) and GitHub Actions CI; fictional demo data generator (`tools/make_demo_data.py`).

## Files
- `cloud_check_web.py` — HTTP server, routes, dashboard page, error pages, security headers.
- `cloud_check_style.py` — CSS (light/dark, responsive, print).
- `cloud_check_ui.py` — tabs, table filters, confirm dialog, toast (inline, nonce-tagged).
- `cloud_job_web.py` — ledger summaries, manual entry form, POST validation.
- `cloud_job_import.py` — import the original HeidiSQL Cloud-Server/Cloud-Backup dumps into SQLite.
- `cloud_check_history.py` — automatic daily JSON history writer/reader (used by the Cron scripts).
- `cloud-check-web.service` — example user-level systemd unit.

## Run locally with demo data
```bash
python3 tools/make_demo_data.py /tmp/cloud-demo
CLOUD_CHECK_DATA_DIR=/tmp/cloud-demo/history CLOUD_CHECK_DB=/tmp/cloud-demo/jobs.sqlite3 python3 cloud_check_web.py
```
Open http://127.0.0.1:9187/ . Demo customers are invented.

## Run with real data
1. Copy the Python files to one directory (e.g. `/home/deploy/cloud-check`).
2. The ledger reads `jobs.sqlite3` beside the code (or `CLOUD_CHECK_DB`). Rebuild from the original dumps with
   `python3 cloud_job_import.py CLOUD-SERVER-JOB.sql CLOUD-BACKUP-JOB.sql jobs.sqlite3`.
   Back up first; never overwrite a DB that holds later manual entries.
3. Automatic-check history is read from `CLOUD_CHECK_DATA_DIR` (default `../data/cloud-check-history/`).
4. Adapt paths/user in `cloud-check-web.service`, then
   `systemctl --user daemon-reload && systemctl --user restart cloud-check-web`.

## Install / update on the VM
Run on the VM as root or as the app user (e.g. `deploy`). It first finds the service (a `systemd --user` service of the folder owner, or a system service) and stops without changing anything if it cannot; then it downloads this branch, runs the tests, backs up the
current `.py` files and `jobs.sqlite3` to `~/cloud-check/backups/<time>/`, installs, restarts the
`cloud-check-web` user service, checks `/health`, and rolls back automatically if the check fails.
`jobs.sqlite3` and the history folder are never modified.
```bash
curl -fsSL https://raw.githubusercontent.com/jakkrawan1979/check-backup/claude/sweet-maxwell-ut8jh4/deploy/install.sh -o install.sh
bash install.sh
```
Override with `APP_DIR=... SERVICE=... PORT=... bash install.sh`. If the VM has no internet, copy the repo
folder over with `scp` and run `SOURCE_DIR=/path/to/check-backup bash install.sh`.

## Tests
```bash
python3 -m unittest discover -s tests -v
```

## Security
The app has **no user login**; the form token and confirm dialog are not authentication. It binds to localhost by default.
Protect any public hostname with Cloudflare Access (or equivalent), or use an SSH tunnel only.
This repository is public: never commit `jobs.sqlite3`, the original SQL dumps, history JSON or any customer data
(`.gitignore` blocks the usual file names).
