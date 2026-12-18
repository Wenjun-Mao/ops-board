# Uptime Kuma Stack

Private uptime and endpoint monitoring for Ops Board.

## Quick Start

Open [the live dashboard](http://oci-arm:3001/dashboard) over Tailscale
with your existing login. The [December 18 transfer](../../docs/monitoring/maintenance-receipts/2026-12-18-kuma-cutover.md)
preserved the account, history and Telegram pairing. OCI is the only
poller and notifier. Do not resume, bootstrap or run Day-1 smoke on HP-15.

On OCI, run the [passive checks](../../scripts/maintenance/arm64.md#check-the-running-oci-services)
from `/mnt/projects/ops-board`. No first-run setup is needed. Bootstrap
and alerts use `uv` with the [committed lockfile](bootstrap/uv.lock).

For a **new standalone Kuma** on a separate AMD64 Linux host only, from the repo
root (replace `my-host` with the host's MagicDNS name):

```bash
./scripts/init-local-config.sh --host my-host
docker compose --env-file .env -f stacks/uptime-kuma/compose.yaml up -d
./scripts/bootstrap-uptime-kuma.sh
```

Open from the deployment host:

```text
http://localhost:3001
```

From another tailnet device, use the host's Tailscale/MagicDNS name:

```text
http://<tailscale-hostname>:3001
```

## First Run

Uptime Kuma first-run setup is code-backed for normal Ops Board development.

The Compose file selects embedded MariaDB, and `./scripts/bootstrap-uptime-kuma.sh` creates the first local admin user from `secrets/uptime_kuma_admin_password`, creates missing core monitors, reconciles Git-managed project monitors from `bootstrap/monitors.yaml`, and creates or updates the core status page with this slug:

```text
ops-board
```

Homepage uses that status page slug for its Uptime Kuma widget. Project monitors stay in the private Uptime Kuma dashboard and are excluded from this core status page.

## Telegram Pairing (Maintainer Only)

**Skip on the current board: already paired.** For a separately approved
replacement, substitute your OCI SSH alias for `YOUR_OCI_SSH_ALIAS`.
This optional step pairs a dedicated bot with one private chat. It does not
send a test, configure Kuma or switch on alerts. Skip it for normal bootstrap.

1. In [BotFather](https://t.me/BotFather), use `/newbot`. Choose a display
   name and an available username ending in `bot`. Open the new bot's link
   and tap **Start** in its private chat. No reply is expected.
2. From a trusted Mac terminal, run the command below. Wait for the hidden
   prompt **before** copying only the token from BotFather. Paste it, then
   press Enter. Never paste it at the shell prompt, in chat or in a URL.

   ```bash
   ssh -t YOUR_OCI_SSH_ALIAS 'python3 -IB /mnt/projects/ops-board/stacks/uptime-kuma/bootstrap/pair_telegram.py'
   ```

3. Verify the displayed username. If it is wrong, cancel with Ctrl-C.
   Within five minutes, send the one-time code by itself to **your bot**,
   not BotFather or a group. Press Enter in Terminal after sending.
4. Expect `Paired one private chat`. Clear the clipboard (on macOS:
   `pbcopy < /dev/null`). If the code expired or did not match, rerun the
   command for a new code. Do not share screenshots of either prompt.

The [pairing helper](bootstrap/pair_telegram.py) reads Telegram's [Bot API](https://core.telegram.org/bots/api#getupdates)
without acknowledging updates or changing a webhook. It refuses existing
webhooks and never overwrites a pairing. It saves the token and chat ID in
the ignored, owner-only `secrets/telegram_alerts.json` on the host. Enabling
alerts also stores them in Kuma's database. Protect both and
[backups that include them](../../scripts/maintenance/README.md).
If the token is exposed, revoke it through BotFather before re-pairing.

## Telegram Alerts (Maintainer Only)

The sole [opt-in](bootstrap/alerts.yaml) is **Spark H3 Gateway**, called
**Media gateway** on the phone. At one-minute intervals, the initial failure
plus five failed retries triggers one DOWN. The next successful check
triggers one RECOVERED. No repeat reminders. A short failure stays silent.
Open [the private dashboard](http://oci-arm:3001/dashboard) for the actual error.
The template excludes addresses, raw errors and monitor names.

Run on OCI from `/mnt/projects/ops-board` after pairing. Confirm an UP
heartbeat first. Do not edit Kuma in the UI during a change.

```bash
./scripts/kuma-alerts.sh
```

The default preview reads live state only. Review the monitor number, retry
delta and binding. Before a change, run
[`./scripts/backup-kuma.sh create`](../../scripts/maintenance/kuma-online.md)
on OCI and confirm a verified backup. If a cold
checkpoint fails, an incomplete bundle does not count. See the
[pilot receipt](../../docs/monitoring/maintenance-receipts/2026-12-14-kuma-telegram.md).
After approval:

```bash
./scripts/kuma-alerts.sh apply
./scripts/kuma-alerts.sh preview
```

Expect a non-default provider, only the selected monitor linked, then
`No changes`. Verify a new UP in the dashboard. Bootstrap preserves existing
links but never sets up alerts. No command sends a test; use a separate
approved delivery test for a new phone or bot. Do not break a real endpoint.

- **Planned downtime:** Use Kuma's Maintenance screen to schedule the
  affected monitor only. Check for a new UP when maintenance ends.
- **Missing alert:** Check the incident lasted to DOWN, maintenance was
  inactive, preview shows no changes, and the private bot chat is unmuted.
  Kuma cannot report loss of its own host. Never share raw notification logs.
- **Interrupted apply:** Preview again. The local file
  `secrets/kuma_telegram_owner.json` pins the random name, IDs and original
  retry count. Keep it private and with the matching database. If state
  doesn't match, inspect before proceeding. Do not adopt a similarly named
  provider or create a second one.
- **Offboard this pilot:** Restore Spark's original `max_retries: 0` in
  [monitors.yaml](bootstrap/monitors.yaml) first, without running bootstrap.
  Keep the opt-in during cleanup. Run `./scripts/kuma-alerts.sh preview-detach`,
  then `./scripts/kuma-alerts.sh detach`. Repeat the detach preview and verify
  no changes. Only the owned link and retry delta are reversed. Removing
  policy alone does not detach. Provider deletion is a separate decision.
- **Rotate:** Revoke a compromised token immediately. After detaching,
  confirm the exact owned provider is unused and obtain approval to remove
  it in Kuma. Retire the matching local ownership and pairing files only
  after verifying removal, then re-pair, test delivery, and review the
  desired retry setting before reapplying. No token appears in Git.

## Storage

Uptime Kuma stores embedded MariaDB data under `/app/data` in the Docker volume `uptime-kuma-data`.

Keep this data on local Docker-managed storage. Do not move it to NFS, cloud sync folders, or remote filesystems unless that storage model has been deliberately tested for this workload.

Use the [online backup runbook](../../scripts/maintenance/kuma-online.md)
for the root OCI deployment. The separate SQL, configuration and data
archives include private credentials. Do not copy a running MariaDB directory.

## Monitor Targets

See `docs/monitors.md`.

## Commands

Show status:

```bash
./scripts/status.sh --stack uptime-kuma
```

The following stop command is for a standalone installation only, not OCI or HP-15:

```bash
docker compose --env-file .env -f stacks/uptime-kuma/compose.yaml down
```

Do not use `down -v` as a recovery step. The named volume contains monitor
history, credentials and alert settings.
