# Restore Kuma onto OCI, paused

**Completed December 18. Do not rerun on the live board.** OCI now polls
and sends alerts; HP-15 is paused. See the [transfer receipt](../../docs/monitoring/maintenance-receipts/2026-12-18-kuma-cutover.md)
and [routine checks](arm64.md#check-the-running-oci-services). The following
procedure describes the pre-transfer state: empty OCI destination and HP-15
as sole notifier. For rollback after even one OCI check, see the last section.

This is a one-way, guarded restore from the reviewed HP-15 build to the
prepared ARM64 checkout. It is **not** a command to switch traffic or
send a Telegram message. See the [qualification record](../../docs/monitoring/maintenance-receipts/2026-12-18-kuma-restore.md).

## Safe before the window

On OCI as the existing checkout owner, with no application or Docker
environment overrides:

```bash
cd /mnt/projects/ops-board
./scripts/restore-kuma.sh preview
```

The default is also preview. Expect native ARM image and host checks,
unoccupied port 3001, no Kuma container or data volume, a blank target
admin, no Kuma secrets, and sufficient storage. The check uses the normal
maintenance lock. It reads no incoming bundle and starts no service.

To repeat the qualification from the Mac checkout, use the same SSH aliases
as the [synthetic rollback drill](arm64.md#rehearse-kuma-without-live-data).
Replace `YOUR_OCI_SSH_ALIAS` with the actual SSH alias.

```bash
target=YOUR_OCI_SSH_ALIAS
uv run --locked --project stacks/uptime-kuma/bootstrap python -B scripts/maintenance/kuma_rehearsal.py --source hp-15 --target "$target" --qualify-restore
uv run --locked --project stacks/uptime-kuma/bootstrap python -B scripts/maintenance/kuma_rehearsal.py --source hp-15 --target "$target" --qualify-restore --run
```

The second command creates temporary projects. It tests the staging
operation with a private checkout substitute, generated credentials, one
upload, a loopback recorder, non-contiguous IDs and 20,160 extra history
rows. Require a zero exit, an occupied-volume refusal, matching history,
the unchanged inventory on **both** hosts and no temporary resources.
The synthetic mode cannot select a live backup. The production command
does not accept synthetic generations, a host override or a volume name.

## Stop for approval

Agree on the window and the monitoring gap. Obtain explicit approval to
pause the source, transfer a private Kuma generation, and stage it. Obtain
a separate go-ahead to switch before starting new polling. A calendar hold
does not authorize any of these operations. Arrange both decisions before
pausing so the source is not left idle waiting for a response.

Allow 30 minutes for checks and recovery. Aim for a 2-5 minute polling gap,
not a guaranteed duration. At five minutes, **if OCI has not polled**, abort
the switch unless already agreed otherwise. Confirm no OCI app can poll,
resume HP-15's original monitor IDs and verify new UP checks and the alert
preview. Never start a second notifier just to reduce the gap.

## Inputs at the approved window

1. Before Kuma exists on the destination, run `./scripts/init-local-config.sh --arm64 check`
   and `./scripts/verify-stack.sh --context root --stack NAME` for `homepage`,
   `plane` and `signoz` separately. Repeat restore preview and HP-15 full
   passive verification. On HP-15 run
   `./scripts/kuma-alerts.sh preview` and `./scripts/backup-kuma.sh preview`.
   Expect nine healthy monitors, one admin, platform IDs 1-5, Spark #7 with
   five retries and no resends, three manual IDs 8-10. Review differences;
   don't force the old assumptions through a changed inventory.
2. Freeze operator edits. Preserve the existing volume and known-good
   fallback. Pause the nine checks through Kuma, without detaching the
   provider or editing the database. Wait for in-flight checks to finish.
   Record the maximum heartbeat **ID**, row count, saved active IDs and
   time of the last source check. Confirm every monitor is paused and that
   count and maximum ID are stable. Do not rely on a cold Docker stop.
3. Take a [new logical backup](kuma-online.md#take-a-backup) with
   `./scripts/backup-kuma.sh create` on HP-15. Record the exact generation
   name, the SHA-256 of its `manifest.json` and the paused source's last
   heartbeat ID independently on HP-15. Require unchanged pauses, last ID
   and count after capture and again before activation. An earlier online
   backup of running monitors will not work.
4. Transfer only that generation's five files over authenticated SSH with
   verified host keys into a new private directory under
   `/mnt/projects/ops-board-arm64-state/kuma-incoming/` on OCI. Preserve
   the generation name. Use directories 0700, regular files 0600, no
   symlinks. Never send root environments, whole checkouts, raw database
   volumes or passwords in command arguments, output or chat. Do not
   source the archived environment or execute any archived code.

## Verify, then stage

In Bash on OCI, in `/mnt/projects/ops-board`, enter the three non-secret
values recorded at the source, not values calculated only at the receiver:

```bash
read -r -p 'Exact generation name: ' generation
read -r -p 'Source manifest SHA-256: ' checksum
read -r -p 'Last paused source heartbeat ID: ' last
selection=(--generation "$generation" --manifest-sha256 "$checksum" --last-heartbeat "$last")
./scripts/restore-kuma.sh verify "${selection[@]}"
```

Stop unless verification passes. The source must be the pinned AMD64
release at `e8254b6`, verified within one hour. Each artifact is limited
to 128 MiB. The isolated MariaDB import checks all 28 tables, re-exports
the exact SQL and checks the paused monitor set, page and single owned
provider. No app or permanent volume is created. A private receipt binds
this generation, engine, history and target configuration for 15 minutes.
Verification may be repeated within the generation's lifetime.

**Only after reviewing that result and confirming staging is approved:**

```bash
./scripts/restore-kuma.sh stage "${selection[@]}" --confirm RESTORE-PAUSED-OCI
```

Expected: repeat verification, a **new** labelled external
`uptime-kuma-data` volume, a networkless loader followed by a networkless
app, and two logins with the recovered credentials. Only the five matching
platform URLs change via Kuma's API. The post-restart check compares all
monitor fields, the page, provider, history and data files. Both temporary
containers are removed. The volume stays **detached**, with all nine
monitors paused. Three private files are created with no overwrite:
the admin password, Telegram pairing and provider ownership record.
Only the empty admin username is filled in OCI's existing `.env`. The
success receipt is `kuma-staged.json` in the private ARM state directory.

## Stop conditions

- An error or interruption is not success. Do not bootstrap, start the
  Compose profile, overwrite or delete an occupied volume or replace a
  private file. Inspect the exact worker and volume named in the output.
  The restore keeps even partial destination data for operator review.
  Generic cleanup refuses a borrowed production volume. Do not remove
  its labels or enter it as an orphan. Check both hosts and confirm the
  sole notifier. Filesystem archives have a separate retention decision.
- The command cannot establish that the source is **still** paused.
  Check that directly on HP-15 immediately before the separate switch.
  Require the private success receipt, the same volume marker, no other
  consumers and the preflight checks. Never attach an empty store.
- At the separately approved switch, check the still-paused OCI app first,
  then resume only the original active IDs. Confirm multiple new UP checks,
  the login, platform page, Homepage widget, Spark alert preview, disk
  estimate and a new verified OCI backup. Do not send a real alert test
  without approval. Record the actual gap and keep HP-15 fenced.
- **If OCI has polled**, fence it first. Preserve its new checks in a fresh
  verified snapshot and reconcile the history before reactivating HP-15.
  The [reverse rehearsal](../../docs/monitoring/maintenance-receipts/2026-12-18-kuma-rehearsal.md)
  tested fresh-volume recovery, not automatic failback. This restore command
  never writes to HP-15. Retiring the old data is a separate decision.
