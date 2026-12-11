# Cloud check web — source code

Source snapshot from the deployed application on 10.0.0.241. Standard-library Python; no Flask required.

## Files
- `cloud_check_web.py`: HTTP routes, dashboard, filters, automatic-check result cards.
- `cloud_check_style.py`: CSS and responsive/print styling.
- `cloud_check_ui.py`: tabs, dropdown interactions, confirmation dialog, success toast.
- `cloud_job_web.py`: historical/manual ledger rendering, validation, POST handler.
- `cloud_job_import.py`: import the original HeidiSQL Cloud-Server/Cloud-Backup dumps into SQLite.
- `cloud_check_history.py`: automatic daily JSON history storage/reader.
- `cloud-check-web.service`: example user-level systemd service for account `deploy` on 10.0.0.241.

## Run locally
1. Put the six Python files in one directory.
2. From that directory run `python3 cloud_check_web.py`.
3. Browse `http://127.0.0.1:9187/` on the same machine. The server binds localhost only.
4. The historical ledger reads `jobs.sqlite3` beside the source files. This ZIP does **not** include the live DB or customer data. Without it the historical ledger shows an empty-state; the automatic-check history looks for JSON files under the default `../data/cloud-check-history/` or `CLOUD_CHECK_DATA_DIR`.
5. To rebuild the ledger, use both original SQL dumps (not included here): `python3 cloud_job_import.py CLOUD-SERVER-JOB.sql CLOUD-BACKUP-JOB.sql jobs.sqlite3`. The importer validates the original dumps' fixed row counts. Back up existing DB before rebuilding; do not overwrite a DB containing later manual entries.
6. Install the example service only after adapting its absolute paths and user. The original Cron scripts are separate and publish sanitized JSON to the app's history folder; they are not bundled here.

## Security
The app currently has **no user login**. The form token and confirmation dialog are not authentication. Never publish its customer records or write form directly to the internet. Protect `check-backup.allinonesoft.work` with Cloudflare Access or equivalent, or remove the public Tunnel hostname and use an SSH tunnel. Keep `jobs.sqlite3` and original SQL dumps private; never place them in a public source repository.

## Source identity
This archive contains code/config only; no credentials, SSH keys, real database, original SQL exports, or customer records. Compare the included SHA256SUMS file for integrity.
