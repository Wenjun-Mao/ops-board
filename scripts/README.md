# Scripts

These scripts are repo-level helpers for local operations. Run the examples from the repository root.

**Live: OCI, `/mnt/projects/ops-board`.** Use the [running-service checks](maintenance/arm64.md#check-the-running-oci-services),
root status/verify, [Kuma backup](maintenance/kuma-online.md) and alert
preview. The [Kuma transfer](../docs/monitoring/maintenance-receipts/2026-12-18-kuma-cutover.md)
is complete. HP-15 is paused for rollback. Use only passive status or verify
there; Day-1 smoke and bootstrap can reactivate its monitors.

Linux `*.sh` scripts are the default. Generic setup, update, cold backups
and standalone Compose examples below are for **other AMD64 installations**,
not OCI or the HP-15 fallback. Never omit the ARM overlay on OCI.

Maintenance scripts default to `--context root`: `--stack plane`, for example,
selects Plane services in the existing `ops-board` project, not another Compose
project. Intentionally standalone installations require `--context standalone`.
See [maintenance and recovery](maintenance/README.md) for identity guards, scoped
runtime backups, fresh isolated restores, and remaining live acceptance gates.

Use the [Tailscale addresses](../access/tailscale.md) for browser access.

## init-local-config.sh

Creates local runtime config that must not be committed:

- `.env`
- `secrets/signoz_jwt_secret`
- `secrets/plane_secret_key`
- `secrets/plane_postgres_password`
- `secrets/plane_rabbitmq_password`
- `secrets/plane_minio_password`
- `secrets/uptime_kuma_admin_password`
- `stacks/plane/plane.env`

On a fresh AMD64 host, replace `my-host` with its MagicDNS name:

```bash
./scripts/init-local-config.sh --host my-host
```

Use `--force` only when you intentionally want to overwrite `.env` from `.env.example` and rotate local stack secrets:

```bash
./scripts/init-local-config.sh --host my-host --force
```

Rotating `secrets/signoz_jwt_secret` can invalidate existing SigNoz tokens or sessions. Rotating Plane secrets with `--force` recreates `stacks/plane/plane.env`; recreate affected containers after rotation.

## bootstrap-uptime-kuma.sh

Both Kuma wrappers use `uv run --locked` and the committed
`stacks/uptime-kuma/bootstrap/uv.lock`. From the repo root, validate or install
the pinned dependencies without contacting Kuma:

```bash
uv lock --check --project stacks/uptime-kuma/bootstrap
uv sync --locked --project stacks/uptime-kuma/bootstrap
```

For an intentional dependency change, update the lock with `uv lock --project stacks/uptime-kuma/bootstrap`,
review its diff, run the bootstrap tests and commit the manifest and lock together.

For a new AMD64 instance, the bootstrap runs after the container is running:

- creates the first local admin user when setup is needed
- logs in through Uptime Kuma's Socket.IO app contract
- creates missing core monitors and reconciles Git-managed project monitors from `stacks/uptime-kuma/bootstrap/monitors.yaml`
- creates or updates the `ops-board` status page

Run:

```bash
./scripts/bootstrap-uptime-kuma.sh
```

The script reads the username from `.env` and the password from `secrets/uptime_kuma_admin_password`. It never prints the password.

Project monitors live under `project_monitors` in the registry. They stay in the private Uptime Kuma dashboard and are intentionally excluded from the core `ops-board` status page and Homepage widget. Re-running bootstrap updates registry-owned project monitors but never deletes removed entries or adopts manually created monitors.

For an existing installation, keep the configured account and volume. On OCI,
use this only after a [verified backup](maintenance/kuma-online.md) for reviewed
[registry changes](../stacks/uptime-kuma/docs/monitors.md), never for first-run
setup. The restored account, internal platform targets and alert binding are in place.

## kuma-alerts.sh

Run on OCI. The existing bot is paired. See [the alert opt-in](../stacks/uptime-kuma/README.md#telegram-alerts-maintainer-only).
This is independent of first-run bootstrap. It contacts only local Kuma.

```bash
./scripts/kuma-alerts.sh             # preview only
./scripts/kuma-alerts.sh apply       # after backup and approval
./scripts/kuma-alerts.sh preview     # expect no changes
```

The default is a live, read-only comparison. Neither preview nor apply
sends a test. Use the documented `preview-detach` and `detach` procedure
to undo the binding. Never pass a token or chat ID as an argument.

## smoke-day1.sh

On OCI, run `./scripts/smoke-day1.sh` without flags. It checks ARM inputs,
storage and passive stack readiness. It does not run the following steps.

On a separate AMD64 installation only (not HP-15), the Day-1 smoke:

- validates the root Compose config
- re-runs the idempotent Uptime Kuma bootstrap
- checks Homepage, Uptime Kuma, the `ops-board` status page, SigNoz, the collector, and Plane
- optionally starts the onboarding dummy API and dummy job
- optionally checks recent SigNoz telemetry in ClickHouse

Run the full smoke:

```bash
./scripts/smoke-day1.sh
```

Run only the board checks:

```bash
./scripts/smoke-day1.sh --skip-onboarding
```

Run the onboarding endpoints without querying ClickHouse:

```bash
./scripts/smoke-day1.sh --skip-telemetry-query
```

The script does not create SigNoz or Plane admin accounts. Those first-run account steps remain manual for v1; use `docs/monitoring/first-run-accounts.md` for the checklist.

## status.sh

Shows Docker Compose status for one stack. It includes completed one-shot services such as init and migration jobs, and defaults to the root Ops Board aggregator:

```bash
./scripts/status.sh
```

Use `--stack` for a service group in the root deployment:

```bash
./scripts/status.sh --stack uptime-kuma
```

Root Compose includes its own stack-local environment files. Only explicit
standalone context selects `stacks/<stack>/compose.yaml` and overlays:

- `stacks/<stack>/.env`
- `stacks/<stack>/<stack>.env`

Common stack names:

```bash
./scripts/status.sh --stack ops-board
./scripts/status.sh --stack signoz
./scripts/status.sh --stack uptime-kuma
./scripts/status.sh --stack homepage
./scripts/status.sh --stack plane
```

## update-stack.sh

Pulls scoped long-running images and retains existing containers with
`up --no-deps --no-recreate --pull never`. It refuses changed image IDs, stopped
writers, and active/failed migration jobs. It is not an upgrade/migration runner,
and applies no pending container configuration changes. Defaults to root context:

```bash
./scripts/update-stack.sh
```

`--remove-orphans` is no longer supported. For an actual release or schema
transition, use the reviewed maintenance plan and its checkpoint/migration gates.
No generic command is allowed to blindly resume writers after migration failure.

Update a specific stack:

```bash
./scripts/update-stack.sh --stack ops-board
./scripts/update-stack.sh --stack uptime-kuma
./scripts/update-stack.sh --stack homepage
./scripts/update-stack.sh --stack plane
```

## backup-kuma.sh

On OCI, from `/mnt/projects/ops-board`:

```bash
./scripts/backup-kuma.sh             # preflight only
./scripts/backup-kuma.sh create      # capture, test restore, retain the newest seven by default
./scripts/backup-kuma.sh verify      # repeat the test on the newest saved generation
```

See [online Kuma backups](maintenance/kuma-online.md) for recovery limits,
private storage, retention and interrupted-run cleanup. These are on-demand
commands. They never stop live Kuma or send test alerts.

## restore-kuma.sh

**Already completed. Do not repeat on OCI.** For the one-time move only:
from the prepared
checkout, `./scripts/restore-kuma.sh preview` checks the empty destination.
Follow the [guarded restore runbook](maintenance/kuma-restore.md) for the
synthetic test and the separately approved verification and staging steps.
It never resumes monitors, starts the production service or overwrites a volume.

## Other Backup Tools

For Linux secret-bearing **runtime state**, use `backup-stack.sh` and
`restore-stack.sh`, not these configuration-only PowerShell archives. See the
[cold checkpoint and isolated restore workflow](maintenance/README.md).
`verify-stack.sh` is the passive readiness alternative to `smoke-day1.sh`.

For an already-applied reviewed Plane/SigNoz stage in root context, pass every
current layer, in order, as repeatable `--compose-overlay FILE` to status,
verify, backup or generic update. Baseline checkpoints use no layers. Inputs
are restricted to that stack's `maintenance/` directory; other contexts and
restore refuse them. Overlay dry-runs render/validate source with Compose only,
not the daemon; raw-layer validation additionally requires PyYAML in the operator's
Python runtime and fails closed if missing. See the foundation workflow for protected scope/mount/resource
contracts and matched archived-layer restoration; update still cannot apply a stage.

## backup.ps1

Creates a timestamped zip containing non-secret Ops Board config and docs:

- `.env.example`
- root `compose.yaml`
- stack Compose files
- Homepage YAML config
- Uptime Kuma monitor docs and bootstrap config
- Plane env example
- repo docs
- repo scripts

```powershell
.\scripts\backup.ps1
```

Use a custom local backup root:

```powershell
.\scripts\backup.ps1 -BackupRoot D:\ops-board-backups
```

The backup intentionally excludes `.env`, `secrets/*`, `stacks/plane/plane.env`, Docker volumes, and generated runtime data.

Restore reads the backup manifest and restores only entries that are still in the current allowlist. This keeps older config backups usable while still rejecting unsupported archive contents.

## restore.ps1

Restores allowlisted non-secret config and docs from a zip created by `backup.ps1`.

Smoke-test a restore into `temp/restore-smoke` without touching the repo root:

```powershell
$latest = Get-ChildItem D:\ops-board-backups -Filter "ops-board-config-*.zip" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
.\scripts\restore.ps1 -BackupPath $latest.FullName -TargetRoot temp\restore-smoke -Force
```

Restore into the repo root only when you intentionally want to overwrite allowlisted files:

```powershell
.\scripts\restore.ps1 -BackupPath <path-to-ops-board-config.zip> -Force
```

The restore script does not restore local secret files or Docker volume data.

## Direct Docker Compose Commands

Start an already initialized Ops Board. For a new installation, follow
[First-Run Accounts](../docs/monitoring/first-run-accounts.md) first:

```bash
docker compose --env-file .env -f compose.yaml up -d
```

Start an individual stack outside the root aggregator:

```bash
docker compose --env-file .env -f stacks/signoz/compose.yaml up -d
```

Stop Ops Board while preserving volumes:

```bash
docker compose --env-file .env -f compose.yaml down
```

Do not add `-v` on a live or fallback deployment. For disposable environments use the
[project-scoped cleanup procedure](maintenance/README.md) instead.

## PowerShell Compatibility

The transition PowerShell scripts mirror the older Windows workflow:

```powershell
.\scripts\init-local-config.ps1
.\scripts\bootstrap-uptime-kuma.ps1
.\scripts\smoke-day1.ps1
.\scripts\status.ps1
.\scripts\update-stack.ps1
```

This compatibility path is local-only and does not support the Linux `--host` URL rewrite. Prefer the Linux scripts for new operator docs, examples, validation and deployment runs.
