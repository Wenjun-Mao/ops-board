# Ops Board

Self-hosted operations board for monitoring and managing projects across local machines, VPSs, countries, and cloud providers.

The repo is organized as independent Docker Compose stacks. Tailscale is the first access layer; public reverse proxy services are intentionally deferred.

## Stacks

| Stack | Purpose | Status |
|-------|---------|--------|
| SigNoz | Central observability for logs, traces, metrics, and telemetry ingestion | Active |
| Uptime Kuma | Uptime and endpoint monitoring | Active |
| Homepage | Private dashboard and service directory | Active |
| Plane | Project and kanban management | Active |
| Healthchecks | Scheduled job monitoring | Optional later |

The root `compose.yaml` is the normal full-board entrypoint. It uses Docker Compose `include` to pull in the per-stack Compose files, so `stacks/signoz/compose.yaml`, `stacks/uptime-kuma/compose.yaml`, `stacks/homepage/compose.yaml`, and `stacks/plane/compose.yaml` remain the source of truth for their services.

The live ARM64 deployment uses the root file **and** `compose.arm64.yaml` through the generated `COMPOSE_FILE`. Do not start it with just `-f compose.yaml`.

## Layout

```text
ops-board/
  README.md
  compose.yaml
  .env.example
  .gitignore

  access/
    tailscale.md

  scripts/
    README.md
    backup-kuma.sh
    bootstrap-uptime-kuma.sh
    init-local-config.sh
    smoke-day1.sh
    status.sh
    update-stack.sh
    lib/
      ops-board.sh
    tests/
      test-linux-operator-scripts.sh
    backup.ps1
    bootstrap-uptime-kuma.ps1
    init-local-config.ps1
    restore.ps1
    smoke-day1.ps1
    status.ps1
    update-stack.ps1

  secrets/
    .gitignore

  stacks/
    signoz/
      compose.yaml
      otel-collector-config.yaml
      common/
      docs/
      README.md

    uptime-kuma/
      compose.yaml
      docs/
      README.md

    homepage/
      compose.yaml
      config/
        bookmarks.yaml
        services.yaml
        settings.yaml
        widgets.yaml
      README.md

    plane/
      compose.yaml
      plane.env.example
      README.md
```

## Quick Start

**Live board on OCI (Tailscale required):** [Homepage](http://oci-arm:3002) |
[Uptime Kuma](http://oci-arm:3001/dashboard) |
[SigNoz](http://oci-arm:8080) | [Plane](http://oci-arm:8082/ops-board/).
Homepage uses **3002**; port 3000 belongs to Grafana. Use your existing
Kuma login. The [status page](http://oci-arm:3001/status/ops-board) shows
only the platform; open the dashboard for project monitors.

OCI is the only active monitor and Telegram sender since the
[December 18 transfer](docs/monitoring/maintenance-receipts/2026-12-18-kuma-cutover.md).
HP-15 is a rollback copy with all checks paused. **Do not resume monitors,
run bootstrap or run Day-1 smoke on HP-15.** For telemetry, configure
`http://oci-arm:4318` explicitly. Existing senders do not move automatically;
follow the [onboarding guide](docs/onboarding/human-guide.md).

For [routine checks](scripts/maintenance/arm64.md#check-the-running-oci-services),
SSH to OCI as the checkout owner and run:

```bash
cd /mnt/projects/ops-board
./scripts/smoke-day1.sh
./scripts/kuma-alerts.sh preview
```

Before editing monitors or alerts, run [a verified backup](scripts/maintenance/kuma-online.md)
with `./scripts/backup-kuma.sh create` on OCI.

**New Linux ARM64 host:** follow [ARM64 preparation](scripts/maintenance/arm64.md#prepare-a-separate-checkout).
This path requires a verified Kuma restore, not a new Kuma account.

**New Linux AMD64 deployment:** follow [First-Run Accounts](docs/monitoring/first-run-accounts.md)
from the repository root. It covers local config, the required Plane backend
image, one-time database initialization, Kuma bootstrap and the two manual
account setups. A plain Compose start skips Plane's initialization job.

**HP-15 fallback only:** for passive readiness, use
`./scripts/verify-stack.sh --stack ops-board --context root` there.
Readiness does not mean its monitors should be active.

## Access Model

Tailscale is the private network boundary for now.

- Do not add Caddy, Traefik, or nginx yet.
- Keep stack ports bound explicitly for local and tailnet access.
- Use Tailscale MagicDNS names in docs, `.env`, Plane URLs, Homepage links, and future dashboards.

See `access/tailscale.md` for endpoint conventions.

## Config And Secrets

Use `.env` for non-secret runtime knobs such as image tags, ports, hostnames, and backup paths. Use Docker secret files under `secrets/` for credentials and token material.

The SigNoz stack currently uses one Docker secret:

```text
secrets/signoz_jwt_secret
```

Uptime Kuma uses one local admin secret for its code-backed first-run bootstrap:

```text
secrets/uptime_kuma_admin_password
```

Plane uses ignored secret material to populate its stack-local `stacks/plane/plane.env` file:

```text
secrets/plane_secret_key
secrets/plane_postgres_password
secrets/plane_rabbitmq_password
secrets/plane_minio_password
```

Both `.env` and secret files are ignored by Git. Never use `--force` to regenerate the live or rollback configuration.

## Stack Commands

These examples are for **separate AMD64 deployments only**, not OCI or
HP-15. See [Scripts](scripts/README.md) for the full script reference.

Show Ops Board status:

```bash
./scripts/status.sh
```

Select a service group within the root `ops-board` project (the default context):

```bash
./scripts/status.sh --stack signoz
./scripts/status.sh --stack uptime-kuma
./scripts/status.sh --stack homepage
./scripts/status.sh --stack plane
```

For intentionally standalone installations, add `--context standalone` and a named
stack. Never use that context to maintain an aggregated deployment.

Generic pull/check (retains existing containers; not a release migration):

```bash
./scripts/update-stack.sh
```

Changed images or stopped writers are refused; `--remove-orphans` is unsupported.

For scoped cold backups, fresh isolated restores, passive readiness and reviewed
release stages, see [maintenance and recovery](scripts/maintenance/README.md).

Stop Ops Board while preserving volumes:

```bash
docker compose --env-file .env -f compose.yaml down
```

Do not use `down -v` to update or troubleshoot a deployment. It deletes persistent
data. The legacy PowerShell commands below cover allowlisted, non-secret
configuration and docs only, not running service data:

```powershell
.\scripts\backup.ps1
.\scripts\restore.ps1 -BackupPath <path>
```

The old `*.ps1` operator scripts remain for compatibility during the transition, but Linux `*.sh` scripts are the default operator path.

## Monitoring And Onboarding Docs

Use these docs when operating the board or connecting projects to it:

- `docs/monitoring/ops-board-user-manual.md` - how to use Ops Board day to day.
- `docs/monitoring/first-run-accounts.md` - SigNoz and Plane first admin/workspace setup checklist.
- `docs/onboarding/human-guide.md` - agentless health monitoring first, then optional telemetry.
- `docs/onboarding/onboarding-contract.md` - health-monitor registry and optional telemetry contract.
- `docs/onboarding/onboarding-design-playbook.md` - reusable lessons for designing future onboarding flows.
- `docs/onboarding/codex-guide.md` - machine-friendly onboarding instructions for Codex sessions.
- `examples/onboarding/README.md` - dummy API/job playground for testing the experience.

## Current Priorities

1. Operate the first Git-managed project health monitor, then add telemetry only where deeper evidence is useful.
2. Finish stack-specific backup and restore jobs.
3. Decide whether Healthchecks adds value beyond Uptime Kuma after a real scheduled-job pilot.
4. Revisit a reverse proxy only after Tailscale-first access feels limiting.
