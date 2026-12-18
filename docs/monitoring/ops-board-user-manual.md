# Ops Board User Manual

Ops Board is a private operations board for projects that run across local machines, VPSs, countries, and cloud providers.

Use it when you need to answer:

- What projects exist and where do I start?
- Is a project alive right now?
- What happened inside a job, API request, or service?
- Who owns the project and where does it run?
- What follow-up work should be tracked?

Tailscale is the access layer for v1. Do not expose dashboards publicly unless the access model is intentionally changed.

## Where To Start

Connect to Tailscale and open [Homepage](http://oci-arm:3002). It links
to [Kuma](http://oci-arm:3001/dashboard), [SigNoz](http://oci-arm:8080)
and [Plane](http://oci-arm:8082/ops-board/). Use your existing Kuma login.
The widget shows five platform checks. Project checks are in the private
Kuma dashboard, not the widget.

**Maintainer/admin:** OCI is the only active monitor and notifier.
[HP-15 is paused for rollback](maintenance-receipts/2026-12-18-kuma-cutover.md).
Do not resume checks or run bootstrap or Day-1 smoke on HP-15.

## Fresh Local Setup

For a separate empty AMD64 deployment, follow [First-Run Accounts](first-run-accounts.md).
It includes Plane's one-time initialization, automated Kuma setup and manual
SigNoz and Plane account creation. A fresh checkout alone does not mean the
database is empty. For a running board, use `./scripts/verify-stack.sh --stack ops-board --context root`
on the host instead.

## Which Tool To Use

| Need | Use | Why |
|------|-----|-----|
| Find services and dashboards | Homepage | It is the launch board. |
| Check whether something is up | Uptime Kuma | It tracks health endpoints and status pages. |
| Debug a slow API or failed job | SigNoz | It stores traces, logs, and metrics. |
| Track follow-up work | Plane | It turns operational findings into tasks. |
| Reach private hosts | Tailscale | It connects local machines and VPSs privately. |

## Maintainer/Admin Workflow: Onboard A Colleague Project

Start with an existing anonymous health endpoint. Do not ask a colleague to install a package or edit code merely to create the first useful signal.

When the colleague provides a display name, exact health URL, target reachability, and expected successful status:

1. SSH to OCI and run `cd /mnt/projects/ops-board`. Replace `<health-url>` below and check the status from the Kuma container itself:

   ```bash
   docker exec uptime-kuma node -e 'fetch("<health-url>", { signal: AbortSignal.timeout(20000) }).then((response) => { console.log(response.status); process.exit(response.ok ? 0 : 1); }).catch((error) => { console.error(error.message); process.exit(1); })'
   ```

2. Run `./scripts/backup-kuma.sh create` and confirm [verification succeeded](../../scripts/maintenance/kuma-online.md). Add a stable [registry entry](../../stacks/uptime-kuma/docs/monitors.md) and deploy the reviewed `stacks/uptime-kuma/bootstrap/monitors.yaml` to the OCI checkout.
3. On OCI only, run `./scripts/bootstrap-uptime-kuma.sh`, then `./scripts/kuma-alerts.sh preview`. Expect the existing Spark-only binding to be unchanged.
4. Open Uptime Kuma at `http://oci-arm:3001` and confirm the monitor is Up exactly once.
5. Confirm it is absent from `http://oci-arm:3001/status/ops-board`; that status page is for Ops Board infrastructure only.
6. Add a Homepage link only when the project itself should be a launch-board destination.

Use a Tailscale/private HTTP URL when Uptime Kuma can route to the service over the tailnet, or a public HTTPS URL when the health endpoint is intentionally public. Public target URLs do not make Ops Board public. Keep TLS verification enabled unless a future documented exception applies.

Only after this first tier should you offer optional `ops-board-observe` telemetry. For that tier, ask the target runtime host to run `curl -fsS --max-time 20 http://oci-arm:13133/` before package installation. A one-shot job with no health endpoint needs telemetry or a future heartbeat/push workflow; an HTTP check cannot prove it ran.

The colleague owns target code and endpoint availability. The Ops Board maintainer/admin owns registry changes, monitor placement, status-page isolation, and Ops Board-side links.

## Common Workflow: Service Looks Down

**Maintainer/admin:** A Telegram alert for **Media gateway** means
**Spark H3 Gateway**. Open [Uptime Kuma](http://oci-arm:3001/dashboard)
and select that monitor for the time and error. DOWN follows six
consecutive failures; RECOVERED means the next successful check.
There are no repeat reminders. Other monitors are dashboard-only.
Use [the alert runbook](../../stacks/uptime-kuma/README.md#telegram-alerts-maintainer-only)
for planned downtime, troubleshooting and rollback.

1. Open Homepage.
2. Open Uptime Kuma.
3. Check the monitor status and last failure time.
4. For a health-only project, check the endpoint from the OCI Kuma container and ask the service owner for logs.
5. If the project also sends telemetry, filter SigNoz by `service.name` around the failure time.
6. If work is needed, create or update a Plane issue.

## Common Workflow: Job Failed Or Did Not Run

1. Open SigNoz.
2. Search for the job service name, for example `dummy-job`.
3. Look for spans named after the job run.
4. Check span status, exception events, duration, and host attributes.
5. Confirm the expected host and environment match the project docs.

## Current Endpoints

| Tool | Tailscale address |
|------|-------------------|
| Homepage | `http://oci-arm:3002` |
| Uptime Kuma | `http://oci-arm:3001/dashboard` |
| SigNoz | `http://oci-arm:8080` |
| Plane | `http://oci-arm:8082/ops-board/` |
| OTLP HTTP | `http://oci-arm:4318` |
| OTLP gRPC | `oci-arm:4317` |
| Collector health | `http://oci-arm:13133/` |

Use these even on OCI. Only Kuma also publishes a loopback port for local
tools. A service sending telemetry to an old address must be reconfigured
by its owner; verify fresh data in SigNoz.

## Day-1 Acceptance Smoke

**Maintainer/admin:** SSH to OCI as the checkout owner and run:

```bash
cd /mnt/projects/ops-board
./scripts/smoke-day1.sh
./scripts/kuma-alerts.sh preview
```

The [ARM checks](../../scripts/maintenance/arm64.md#check-the-running-oci-services)
verify native inputs, storage and readiness without creating monitors or
demo projects. Confirm fresh checks in the dashboard and five sites on
the [status page](http://oci-arm:3001/status/ops-board). Alert preview
should show no changes. It does not send a test message.

## First Dashboards To Check

The committed screenshots are reference UI states. Do not recapture them solely because the runtime host changes; refresh them only when the UI state or documented workflow changes.

### Homepage

Use Homepage to confirm the board has links for the tools you expect.

![Homepage overview](images/homepage-overview.png)

If the status widget fails to load, check the `ops-board` status page and the widget connection before changing any monitors.

### Uptime Kuma

Use Uptime Kuma for health status and status page checks. It is the v1 status source for Ops Board.

![Uptime Kuma first-run setup](images/uptime-kuma-first-run.png)

For a separate fresh AMD64 installation only, run `./scripts/bootstrap-uptime-kuma.sh` after the container starts. The script selects embedded MariaDB through Compose settings, creates the first local admin user from `secrets/uptime_kuma_admin_password` when needed, applies core monitors, and reconciles Git-managed project monitors from `stacks/uptime-kuma/bootstrap/monitors.yaml`.

The `ops-board` status page and Homepage widget contain core Ops Board monitors only. Project monitors appear in the Uptime Kuma dashboard but do not change the platform-health widget.

### SigNoz

Use SigNoz for traces, logs, metrics, and service-level debugging.

![SigNoz first-run setup](images/signoz-first-run.png)

Sign in and check the expected service name and time range after a real
request or job. Only the separate AMD64 playground smoke emits and checks
`dummy-api` and `dummy-job` spans. Their absence on OCI is normal.

![SigNoz home after login](images/signoz-home.png)

### Plane

Use Plane after a monitoring finding becomes work that someone should track.

![Plane first-run setup](images/plane-first-run.png)

On a clean rebuild, Plane may show workspace setup or login. Create the Ops Board workspace manually when you are ready to track real operational follow-up; do not store Plane credentials in repo files.

After local workspace setup, the `Ops Board` workspace home is the normal starting point for follow-up work.

![Plane workspace after login](images/plane-workspace.png)

## Limits Of V1

Ops Board v1 is good enough for pilot onboarding. It is not yet a fully automated monitoring platform.

Current manual steps:

- Create SigNoz and Plane first admin/workspace accounts through their UIs, using `docs/monitoring/first-run-accounts.md`.
- Add real project entries to Homepage manually.
- Retire a project monitor explicitly in Uptime Kuma after removing its registry entry; bootstrap intentionally does not delete history.
- Use project docs to track ownership and runtime location.
