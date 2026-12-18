# Uptime Kuma Monitors

Uptime Kuma is Ops Board's v1 source for endpoint health. The Git-backed monitor registry is `stacks/uptime-kuma/bootstrap/monitors.yaml`.

**Maintainer/admin:** for a reviewed registry change on the live board, SSH
to OCI, run `cd /mnt/projects/ops-board` and take a [verified backup](../../../scripts/maintenance/kuma-online.md).
Deploy the reviewed registry there. Do not run bootstrap on HP-15: it
can reactivate checks on the paused rollback copy. On OCI run:

```bash
./scripts/bootstrap-uptime-kuma.sh
./scripts/kuma-alerts.sh preview
```

Expect the restored admin login, one entry for the project on the [dashboard](http://oci-arm:3001/dashboard) and no alert changes. First-admin creation is only for separate fresh AMD64 deployments.

## Core Status Page

On OCI, `monitors` uses `frontend_url` for Homepage, Uptime Kuma, SigNoz UI, SigNoz Collector and Plane. Only these five appear on the [status page](http://oci-arm:3001/status/ops-board) and Homepage widget. The optional playground API is excluded. Bootstrap creates missing core monitors; it does not rewrite old core URLs.

Do not add ordinary project monitors to that page. A project outage must not make the monitoring platform itself appear down.

## Project Monitor Registry

`project_monitors` is the source of truth for real project health checks. Add one entry per anonymous HTTP health endpoint:

```yaml
project_monitors:
  - id: spark-h3-gateway
    name: Spark H3 Gateway
    url: http://100.64.35.71:8090/health
    accepted_statuscodes: ["200-299"]
    max_retries: 5
```

`id` is a unique, stable lowercase kebab-case key. It is not a display label; do not change it just because the service name changes. `name` is the label shown in Uptime Kuma and may be renamed safely. `url` must begin with `http://` or `https://` and must be reachable from the Uptime Kuma container on the Ops Board host.

Optional settings are all Git-managed:

| Field | Default | Use |
|-------|---------|-----|
| `accepted_statuscodes` | `["200-299"]` | Successful response ranges. |
| `enabled` | `true` | Set `false` to keep the monitor without checking it. |
| `interval_seconds` | `60` | Time between checks. |
| `retry_interval_seconds` | `60` | Delay between retries. |
| `max_retries` | `0` | Retry count before reporting failure. |
| `max_redirects` | `10` | Redirect limit for HTTP checks. |
| `verify_tls` | `true` | Keep TLS certificate verification enabled for HTTPS monitors. |

The current registry supports anonymous `GET` health checks. Do not put credentials, authorization headers, or notification-provider secrets in this file. Add an authenticated check only through a later secrets-backed design.

Spark explicitly overrides the zero-retry default. The initial failure and
four further failures stay pending. The fifth retry (sixth consecutive
failure) marks it DOWN, roughly five minutes after the first failure.
Timing affects the dashboard as well as notifications. Recovery before
DOWN stays silent. Only the [separate Telegram opt-in](../README.md#telegram-alerts-maintainer-only)
enables phone alerts; copying the retry count does not.

## Reconciliation Rules

- A new registry entry creates a Uptime Kuma monitor.
- A changed owned entry updates its URL, label, enabled state, and registry-managed HTTP settings.
- A removed entry is not deleted; pause, archive, or delete it deliberately in Uptime Kuma when retiring the service.
- A manual monitor with the same name is never adopted. Bootstrap stops with a clear error so the maintainer can resolve the collision.
- Existing notification bindings and other unmanaged Uptime Kuma fields are preserved during an owned-monitor update.

Manual monitor creation remains a fallback only when bootstrap cannot run. Do not manually recreate a registry-owned monitor: fix the registry or the bootstrap error instead.
