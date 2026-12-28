# Cloud check web

แดชบอร์ดผลตรวจสำรองข้อมูล Cloud-Server และ Cloud-Backup รายวัน
Daily backup-check dashboard. Python standard library only — no Flask, no build step.

## What changed in this version (ปรับปรุงล่าสุด)
- **Bilingual menu**: the navigation menu, CSV menu and section headings show English first with Thai underneath.
- **Test a notification before saving**: Discord and e-mail each have a test button that sends with the typed values
  and stores nothing.
- **Open the existing customer**: the "already exists" page has a button that shows that row and opens its editor.
- **Restore deleted customers**: a visible button lists them and restores several at once. A search that shows nothing
  says whether a filter is hiding the customer or it was deleted.
- **Year folders**: a typed bucket may contain `{year}` (e.g. `pks-color/{year}`), which follows the calendar; just
  after new year both folders are searched. The bulk bar changes the year folder of many customers at once.
  A backslash typed as folder separator is read as `/`.
- **Stay in place after saving**: after a customer (or a bulk change) is saved, the list comes back with the same row
  at the same height on the screen.
- **Only the storage in use**: a customer row shows the bucket of the chosen storage; with none chosen, the bucket
  names that were typed. Empty boxes are no longer listed.
- **Storage and bucket in the customer list**: each row shows the chosen storage and any bucket name typed for it,
  and a filter next to the group filter narrows the list by storage (including "not set").
- **More bulk actions**: for ticked customers, change the group or the retention period, or delete them (they can be
  restored). Leaving the box empty clears the group or retention, after a confirmation.
- **Change the storage of several customers**: tick them, pick a storage in the bar above the list, press
  เปลี่ยนที่เก็บ. Bucket names typed per customer are kept; paused customers stay paused.
- **Cards follow the chosen storage**: a customer who did not pass is grouped under the storage chosen for them;
  "รอตรวจใหม่ N" counts those the last check had not looked for there.
- **Cards grouped by storage**: each service card shows one strip per storage (AWS S3, IDrive e2, Huawei OBS …) with its
  own pass count. A customer whose bucket was found nowhere, and who has no storage chosen, is under "ไม่พบที่เก็บ".
- **Customer filters are kept**: the chosen group, status and search text stay after saving a customer (per browser tab).
- **Move to any storage**: the customer dialog offers every storage, also those of the other customer group
  (e.g. a Cloud-Server customer to Huawei OBS set up for Cloud-Backup, or to IDrive e2). A storage borrowed this way is
  searched only for customers moved to it and keeps its own bucket list.
- **Main storages on the providers page**: AWS S3 and IDrive e2 are listed with a connection test and ปิดใช้ / เปิดใช้.
  A main storage cannot be switched off while no other enabled provider with keys covers that customer group.
- **Version on the page**: the `v…` button beside the title lists what each version changed. Add an entry at the top
  of `RELEASES` in `cloud_version.py` with every user-visible change.
- **Storages with their own XML namespace** (e.g. Huawei OBS) are now read; before, they showed as connected with
  0 buckets.
- **Move a customer to another cloud provider** (ผู้ให้บริการที่ใช้ in the edit dialog): the customer is then checked
  only there. A Cloud-Backup customer can also be moved to **AWS S3** (same keys as Cloud-Server).
  **ทดสอบการเชื่อมต่อ** in the same dialog tries the chosen storage and bucket before saving.
- **Bucket per storage in the customer dialog**: besides the main storage, each added provider (e.g. Huawei OBS) of
  that customer's service has its own bucket field, for buckets whose name does not contain the serial.
- **หยุดตรวจ / ตรวจต่อ**: tick customers in the customer list (or *เลือกทั้งหมด*, which takes the rows the search,
  status and group filters show), give an optional reason, and press the button. Paused customers stay in the list
  but are left out of the automatic check, its counts and notifications from the next run.
- **Customer groups (กลุ่ม)**: CS-L, CS-M, CS-S, CS-MN or your own name, set in the edit dialog. A Cloud-Server
  customer without one gets `CS-<size>` from the master list. The result table and the customer list can be
  filtered by group.
- **ลบถาวร**: in *ลูกค้าที่ลบแล้ว*. Removes the name, address, group, notes and bucket mapping; past results and ledger
  rows stay. It cannot be undone on the page (daily backups keep a copy for 30 days), and importing an old SQL dump
  that still lists the customer adds them again.
- **Huawei OBS preset** (`https://obs.<region>.myhuaweicloud.com`, virtual-hosted). Add it on the settings page, then
  store the AK / SK on the VM with `cloud_providers.py --keys <id>` (leave Session Token empty; use a permanent,
  read-only key). Use one entry per region. File listings from storages without ListObjectsV2 are now paged too.
  Not yet tested against a real OBS account.
- **Warning when less arrived than usual (ได้น้อยกว่าปกติ)**: a customer that still passes but sent under 70 % of its
  usual number of files or bytes (median of up to 7 earlier days, at least 3 needed) is marked `⚠` in the result,
  the daily alert and the Discord / e-mail message, which is then sent even with "problems only". History written
  before this version is not used, so the first warnings can appear after 3 days.
- **Unreadable buckets are named**: a bucket whose folders cannot be listed is printed by the check, and a customer
  that is not found says so instead of only "ไม่พบ".
- **SMTP password stays with its server**: changing the SMTP server, port or encryption needs the password typed again.
- **A check that breaks is reported**: an unexpected error (for example a locked database) is sent to Discord / e-mail,
  and the other service is still checked. The slot is not retried; run the check by hand after fixing the cause.
- **Daily backup**: the check timer copies `jobs.sqlite3` and the check history into `backups/daily/` once a day
  (mode 600, last 30 days; a failure is reported once a day). The copies are on the **same machine**: copy them
  elsewhere to survive a lost disk. To restore: stop `cloud-check-web`, copy `jobs-YYYYMMDD.sqlite3` over
  `jobs.sqlite3`, start it again.
- **Other cloud providers (ผู้ให้บริการ cloud อื่น)**: settings page → ผู้ให้บริการ cloud อื่น. Add any S3-compatible
  storage (Huawei OBS, Wasabi, Backblaze B2, Cloudflare R2, DigitalOcean Spaces, Akamai/Linode, another AWS or IDrive e2
  account, MinIO): pick a preset (fills the endpoint and region), the customer group it holds (Cloud-Server or
  Cloud-Backup), enable it, and test the connection. Buckets are matched to customers by serial as before; a
  customer passes when a fresh backup is found in any of its group's storages, and buckets of other providers are
  shown as `Label:bucket`. Keys are never entered on the web: set them on the VM with
  `sudo -u deploy python3 /home/deploy/cloud-check/cloud_providers.py --keys <id>` (read-only keys; stored in
  `auto-check.env`, mode 600). Changing a provider's endpoint or deleting it removes its keys. A provider without
  keys is skipped; one that cannot be read marks the day incomplete.
  Step-by-step guide (Thai, PDF): [docs/guide-cloud-providers.pdf](docs/guide-cloud-providers.pdf).
- **IDrive e2 checks the `$BACKUP` folder where there is one**: if a Cloud-Backup customer's bucket (or customer
  folder) has a `$BACKUP/` folder, only the files inside it are checked (newest file, age, size, files of the
  day) and the result ends with `· $BACKUP`; buckets without it are checked as before. Change the folder name, or
  leave it empty to always check the whole bucket, on the settings page: โฟลเดอร์ที่ตรวจ.
- **Automatic deploy**: push to GitHub and the VM installs the new version by itself within 5 minutes,
  with tests, backup, rollback and a Discord / e-mail notice (`deploy/auto-deploy.sh`, see Install below).
- **Component-sheet look**: navbar with logo, dropdown and outline button; deep-teal hero with orange CTA and a
  date-picker card; icon cards with status badges; pill tabs; navy tooltips; teal-header confirm modal;
  white pill toast; navy footer. Long tables scroll inside their frame with a sticky header.
- **Customer master list** (see below).
- **Settings on the web page (ตั้งค่าเวลาและแจ้งเตือน)**: menu รายงาน → ตั้งค่าเวลาและแจ้งเตือน. Set up to 4 daily
  check times, when to notify, the Discord webhook and the SMTP e-mail settings, then บันทึก or บันทึกและส่งข้อความทดสอบ.
  **บันทึกผลตรวจลงรายการทุกวัน**: tick Cloud-Server / Cloud-Backup to write the automatic results into the daily
  ledger (`record_ledger`, default on); untick to only check, keep the history and notify.
  New times apply within 5 minutes. The webhook and SMTP password are write-only: the page never shows them again
  (leave blank to keep, tick เลิกใช้ Discord to remove). AWS / IDrive e2 keys cannot be seen or changed on the web.
- **Daily in-page notifications (แจ้งเตือนหน้าเว็บรายวัน)**: a bell in the top bar lists one alert per day for the
  last 14 days from the automatic-check history: red = customers failed or a service could not be checked,
  amber = a service has no result that day, green = all passed. A red badge counts unread problem days, and a pop-up
  shows the newest unread problem once per browser session. Unread state is kept in the browser (localStorage).
- **Day / month / year charts (กราฟ วัน เดือน ปี)**: stacked pass/fail columns per service for the last 30 days,
  12 months or up to 10 years, from the ledger or the automatic checks; pass rate per range, hover/keyboard
  tooltips, and a table view under each chart. Drawn in plain SVG by the page itself (no chart library).
  Four views: **จำนวน** (stacked counts), **อัตราผ่าน %** (pass-rate line with crosshair),
  **ปฏิทิน** (one-year daily heatmap of the fail share) and **ไม่ผ่านบ่อย** (top 10 failing customers).
- **Printable report (พิมพ์รายงาน)**: the พิมพ์ button in the top bar or hero opens a dialog to choose sections
  (overview, follow-ups, charts, automatic results, customer master, ledger summary). The printout is A4 portrait
  with a report header (data date, printed-at time); filters chosen on screen print as labels, charts redraw at
  paper width with their data tables, and the entry form, navigation and history links are left out.
  Choose "Save as PDF" in the browser's print window for a file.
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

## Customer master list (แฟ้มหลักลูกค้า)
Import the HeidiSQL dumps of `cloud_server` and `cloud_backup` (e.g. `CLOUD-SERVER.sql`, `CLOUD-BACKUP.sql`)
into the `customers` table of `jobs.sqlite3`:
```bash
python3 cloud_customer_import.py jobs.sqlite3 CLOUD-SERVER.sql CLOUD-BACKUP.sql
```
- Validates every file first (row count in the dump comment, unique SERIAL, expected columns); if any file is bad nothing is written.
- Writes a backup `jobs.sqlite3.before-customer-import-<time>` before changing anything.
- Only touches `customers`; job entries and manual entries are never modified. Re-running with a newer dump
  updates names/addresses and marks customers no longer in the dump as inactive.
- The dashboard then shows: the master list with today's status per customer (ผ่าน / ไม่ผ่าน / ยังไม่ตรวจ),
  the count of customers not yet checked, and Serial suggestions with automatic customer names in the entry form.
- The dumps contain customer names and addresses: keep them on the VM only, never commit them here.
- **Edit on the web page** (section แฟ้มหลักลูกค้า): **+ เพิ่มลูกค้า** adds one; **แก้ไข** on a row opens the same
  dialog to change the name, account, size, address, serial or service, or **ลบลูกค้า**. Deleting only hides the
  customer: ledger rows and history stay, and **ลูกค้าที่ลบแล้ว → กู้คืน** brings it back. The automatic check
  uses the active list from its next run.
  The optional **Bucket** field (e.g. `cs.wak`, or `bucket/folder`) is saved to `auto_check.json`
  (`targets.<service>.buckets`) for customers whose bucket name does not contain the serial; leave it empty to find
  the bucket automatically.
- **Customer page (รายละเอียดข้อมูลที่สำรอง)**: the serial or **รายละเอียด** in the master list opens
  `/customer?service=…&serial=…` with:
  - **ข้อมูลที่สำรอง**: what is backed up (databases, programs, folders; one per line), retention and a note,
    typed in with **แก้ไขข้อมูล** (stored in the `customer_details` table);
  - **สำรองล่าสุด**: from the automatic check — bucket, newest file name, its size and time, number of files and
    total size;
  - **ประวัติ 30 วัน**: result, newest file time and size, file count and total size per day (with a size bar);
  - **รายการที่บันทึก**: the last 30 ledger rows (manual and automatic) for the customer.
  The page has its own พิมพ์ button. File names, counts and totals appear from the first automatic run after this
  version (older history only has the summary text).
- **Files backed up each day (ไฟล์เข้า)**: the automatic check lists every object modified in the 24 hours before the
  check (`ARRIVAL_WINDOW`) for each customer: name, bucket, size and time; 0-byte files are flagged. Stored per day in
  the history JSON (up to 100 names per customer; counts and sizes cover every file) and written to the ledger:
  file names with sizes in **ชื่อฐาน** (numbered "1. … 2. …" for IDrive e2 / Cloud-Backup), the day's total in **Size** (Cloud-Server) or "N ไฟล์ · size" in
  **Size / ฐาน** (Cloud-Backup). The customer page shows the list per day (click the count in ประวัติ 30 วัน).
- **Report: files per bucket (ไฟล์ที่สำรองเข้าต่อ bucket)**, section `#files` on the dashboard and in the print
  dialog: per service, each bucket with its customers, files that came in, total size, 0-byte files, and the
  count for each of the last 7 days. Buckets with no new file or with 0-byte files are listed first.
- **Follow-up notes on failures (หมายเหตุรายการที่ไม่ผ่าน)**: in **ต้องตามต่อ**, each failed customer has
  **ลงหมายเหตุ**: status (default **แก้ไขแล้ว รอตรวจสอบวันถัดไป**; also กำลังตรวจสอบ, รอลูกค้าดำเนินการ, อื่น ๆ),
  what was done and who. One button notes every failed item that has no note yet. The note shows next to the
  result with the next day's outcome (ผ่านแล้ว / ยังไม่ผ่าน / รอผลตรวจวันถัดไป), and if a customer noted yesterday fails
  again today it is flagged. Notes are kept in the `followups` table and appear on the customer page and in the
  daily CSV.
- **CSV export (ดาวน์โหลด CSV)**: the **CSV** button in the top bar downloads, for the selected day: automatic results
  per customer, the list of files that came in (numbered, with sizes), files per bucket (with the 7-day counts), the
  customer master list (with what is backed up), and the ledger for the day, month or year. The customer page has
  its own **CSV** (30-day history with file names). URL: `/export.csv?report=daily|files|buckets|customers|ledger|customer`
  `&date=YYYY-MM-DD[&period=day|month|year][&service=…&serial=…]`. Files are UTF-8 with BOM (Thai opens correctly in
  Excel); cells starting with `= + - @` get a leading `'` so they are never run as formulas.
- Changes made on the web win over a later re-import: the importer leaves rows added, edited or deleted on the web
  as they are (their `imported_at` starts with `web `).

## Automatic check (ตรวจอัตโนมัติ: AWS S3 + IDrive e2)
`cloud_auto_check.py` checks every active customer in the master list once a day and records the result itself.

- **Where it looks (no bucket names to configure)**: Cloud-Server customers on AWS S3, Cloud-Backup customers on
  IDrive e2. Every bucket the key can see is listed and matched to customers by serial:
  1. a bucket whose name contains the serial (`12-3456` matches `12-3456-backup`, `cloud123456`, `bk.12.3456`,
     but not `112-3456` or `12-34567`);
  2. otherwise a top-level folder named after the serial in a bucket that matched nobody by name
     (shared bucket with `<SERIAL>/` or `<SERIAL>_name/` folders);
  3. exceptions in `buckets` in `auto_check.json`: `{"12-3456": "bucket-name"}` or `{"12-3456": "bucket/folder/"}`.

  AWS buckets in other regions are followed automatically. Each run prints customers with no bucket and buckets
  that matched no customer, so the exceptions are easy to fill in.
- **Pass rule**: the newest file found for the customer is less than `max_age_hours` (26) old and larger than 0 bytes.
  Otherwise ไม่ผ่าน, with the reason (ไม่พบไฟล์สำรอง / ไฟล์ล่าสุดเก่ากว่า … / ไฟล์มีขนาด 0 ไบต์ / ตรวจไม่ได้).
- **Where results go**: the daily auto-check history (same files the dashboard already shows) **and** the ledger,
  as rows with ผู้ตรวจ `ระบบอัตโนมัติ` and ที่มา `อัตโนมัติ`. Re-running on the same day replaces that day's automatic
  rows; manual rows are never touched. If no customer could be checked (wrong key or endpoint) the day is
  marked "ข้อมูลไม่ครบ" with the error and no ledger rows are written.
- Standard library only (S3 Signature V4 implemented in the file, verified against AWS's published examples).

### Schedule and notifications (เวลาตรวจ / แจ้งเตือน)
- **Schedule**: `setup-auto-check.sh` asks for the check time(s), default `06:15`; several are allowed
  (`06:15,18:00`). They are stored in `auto_check.json` (`schedule`). A systemd user timer runs
  `cloud_auto_check.py --scheduled` every 5 minutes; it checks only when a scheduled time (Asia/Bangkok) has come and
  has not run yet, and catches up a time missed by up to 6 hours. Each time runs once (`.auto-check-state.json`).
  The first tick after installing only records the current time, so installing never triggers a surprise check.
- **Change the time, Discord or e-mail later** on the web page (ตั้งค่าเวลาและแจ้งเตือน), or run
  `setup-auto-check.sh` again.
- **Notifications** (`cloud_notify.py`): after each real run (never on `--dry-run`) a summary goes to
  - **Discord**: a channel webhook (Channel settings → Integrations → Webhooks → Copy URL), stored as
    `DISCORD_WEBHOOK_URL` in `auto-check.env`; mentions are disabled, long lists are split into several messages;
  - **e-mail**: any SMTP server (e.g. Gmail `smtp.gmail.com`, port 587, starttls, with an app password);
    password stored as `SMTP_PASSWORD` in `auto-check.env`.

  `when`: `problems` (default: only when a customer fails or a service could not be checked) or `always`.
  The message lists each failing customer (serial, name, reason), so send it only to private channels/inboxes.
  A failed notification never changes the results. Test any time:

```bash
cd /home/deploy/cloud-check && sudo -u deploy bash -c 'set -a; . ./auto-check.env; set +a; python3 cloud_auto_check.py --config auto_check.json jobs.sqlite3 --test-notify'
```

### Keys (read-only)
- **AWS**: an IAM user that can only list: `s3:ListAllMyBuckets` and `s3:ListBucket`, e.g.
  `{"Effect":"Allow","Action":["s3:ListAllMyBuckets","s3:ListBucket"],"Resource":"*"}` (no read of file contents).
- **IDrive e2**: a read-only access key for the customer buckets (or all buckets) of the region; the endpoint is
  shown next to the region in the e2 console (e.g. `https://xxxx.idrivee2-NN.com`). Buckets in another e2 region
  need that region's endpoint.
- Keys (Access Key ID, Secret Access Key, optional Token) live only on the VM in `auto-check.env` (mode 600).
  Never put them in `auto_check.json`, the repository or chat.

### Set up on the VM (keys are entered during installation)
`install.sh` now ends by running `deploy/setup-auto-check.sh`, which asks, for **AWS S3** and then **IDrive e2**:
region (and the e2 endpoint), **Access Key ID**, **Secret Access Key** and an optional **Token**
(session token for temporary credentials; press Enter if you have none). Secrets are typed hidden and saved only to
`auto-check.env` (mode 600); region/endpoint go to `auto_check.json`. No bucket names are asked. Pressing Enter keeps the current value and
`-` clears it, so running it again only changes what you type. It then installs a systemd user timer (daily
06:15 Asia/Bangkok, catches up after downtime) and does a dry run.

```bash
curl -fsSL https://raw.githubusercontent.com/jakkrawan1979/check-backup/main/deploy/install.sh -o install.sh
bash install.sh
```

To change keys later without reinstalling:

```bash
curl -fsSL https://raw.githubusercontent.com/jakkrawan1979/check-backup/main/deploy/setup-auto-check.sh -o setup-auto-check.sh
bash setup-auto-check.sh
```

Non-interactive: export `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `IDRIVE_E2_ACCESS_KEY_ID`,
`IDRIVE_E2_SECRET_ACCESS_KEY`, `IDRIVE_E2_SESSION_TOKEN` and run with `ASK=0` (`SKIP_AUTO_CHECK=1` skips this step
in `install.sh`). A session token is temporary (hours): when it expires the daily check shows "ข้อมูลไม่ครบ" with
`InvalidToken`/`ExpiredToken` until a new one is entered, so prefer long-lived read-only keys for the daily timer.
A service whose endpoint is still the `CHANGE-ME` placeholder is skipped.

Manual commands:

```bash
cd /home/deploy/cloud-check && set -a && . ./auto-check.env && set +a
python3 cloud_auto_check.py --config auto_check.json jobs.sqlite3 --dry-run     # print only
python3 cloud_auto_check.py --config auto_check.json jobs.sqlite3               # record results
```

If an older Cron job also writes the daily check files, the setup script lists it; disable it once the automatic
check works, otherwise the two overwrite each other.

## Files
- `cloud_check_web.py` — HTTP server, routes, dashboard page, error pages, security headers.
- `cloud_check_style.py` — CSS (light/dark, responsive, print).
- `cloud_check_ui.py` — tabs, table filters, confirm dialog, toast (inline, nonce-tagged).
- `cloud_job_web.py` — ledger summaries, manual entry form, POST validation.
- `cloud_stats.py` — day/month/year pass/fail counts for the charts.
- `cloud_customer_import.py` — import the customer master dumps into the `customers` table.
- `cloud_job_import.py` — import the original HeidiSQL Cloud-Server/Cloud-Backup dumps into SQLite.
- `cloud_check_history.py` — automatic daily JSON history writer/reader (used by the Cron scripts).
- `cloud_auto_check.py` — automatic check against AWS S3 / IDrive e2 (see above); `cloud_notify.py` — Discord / e-mail notifications; `cloud_settings.py` / `cloud_settings_web.py` — schedule, settings files and the web settings form; `cloud_alerts.py` — daily in-page alerts (bell); `cloud_customer_web.py` — add / edit / delete customers on the page; `cloud_customer_detail.py` — the per-customer backup page; `cloud_file_report.py` — files per bucket per day; `cloud_export.py` — CSV downloads; `cloud_followup.py` — follow-up notes on failures; `deploy/setup-auto-check.sh`, `deploy/auto_check.example.json`.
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
The repository is **public** and the deploy branch is **`main`**. Run on the VM as root or as the app user
(e.g. `deploy`). It first finds the service (a `systemd --user` service of the folder owner, or a system service)
and stops without changing anything if it cannot; then it downloads the commit, runs the tests, backs up the
current `.py` files and `jobs.sqlite3` to `~/cloud-check/backups/<time>/`, installs, restarts the
`cloud-check-web` user service, checks `/health`, and rolls back automatically if the check fails.
`jobs.sqlite3` and the history folder are never modified. Pin the exact commit (`<commit>` = full commit id) and
compare the SHA-256 of `install.sh` with `deploy/install.sh` in `SHA256SUMS` of that commit:
```bash
curl -fsSL https://raw.githubusercontent.com/jakkrawan1979/check-backup/<commit>/deploy/install.sh -o install.sh && sha256sum install.sh
REF=<commit> SKIP_AUTO_CHECK=1 APP_DIR=/home/deploy/cloud-check bash install.sh
```
If the repository is made private again: create a fine-grained token (only this repository, *Contents:
Read-only*, short expiry), enter it with `read -rs GITHUB_TOKEN && export GITHUB_TOKEN` (not echoed, passed to
curl on stdin, never stored by install.sh) and run `unset GITHUB_TOKEN` afterwards. A token that GitHub refuses
falls back to the public download.

### Automatic deploy (เขียนบน GitHub แล้ว deploy ลง server อัตโนมัติ)
`deploy/auto-deploy.sh` makes the VM install every new commit of `main` by itself, so the only step is
pushing to GitHub. Every 5 minutes a systemd user timer of the app owner asks GitHub for the newest commit;
if it is new it downloads exactly that commit and runs its `install.sh` (tests, backup, install, restart,
health check, automatic rollback). The result is sent to the Discord / e-mail channels of the settings page.
A commit that failed is not retried (the next one is), nothing runs during the backup check, and only the 15
newest backups are kept. The VM pulls from GitHub: no SSH key or inbound access is given to GitHub.

Set up once, as root. A public repository needs no token; for a private one `setup` asks for the read-only
token and stores it in `~deploy/.config/cloud-check/github-token` (mode 600):
```bash
curl -fsSL https://raw.githubusercontent.com/jakkrawan1979/check-backup/main/deploy/auto-deploy.sh -o auto-deploy.sh
APP_DIR=/home/deploy/cloud-check bash auto-deploy.sh setup
```
Then `bash /home/deploy/cloud-check/auto-deploy.sh status | now | pause | resume | remove`.
Anyone who can push to `main` changes what runs on the VM: protect it on GitHub (ruleset: block force
pushes and deletions). Changes to the automatic-check timer (`setup-auto-check.sh`) are not applied by
automatic deploy; run that script by hand when the release notes say so.

Override with `APP_DIR=... SERVICE=... PORT=... bash install.sh`. If the VM has no internet, copy the repo
folder over with `scp` and run `SOURCE_DIR=/path/to/check-backup bash install.sh`.

## Tests
```bash
python3 -m unittest discover -s tests -v
```

## Security
The app has **no user login**; the form token and confirm dialog are not authentication. It binds to localhost by default.
Protect any public hostname with Cloudflare Access (or equivalent), or use an SSH tunnel only.
This repository is **public**: never commit `jobs.sqlite3`, the original SQL dumps, history JSON or any customer data
(`.gitignore` blocks the usual file names).
The settings form can change where notifications (which list customer names) are sent, so anyone who can open the
page can redirect them: keep the page behind Cloudflare Access or an SSH tunnel.
