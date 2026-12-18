# First-Run Accounts

**On OCI / ARM64?** The first accounts and workspace already exist on
`oci-arm`. Sign in to [SigNoz](http://oci-arm:8080) or the
[Plane workspace](http://oci-arm:8082/ops-board/). Plane's
[instance admin](http://oci-arm:8082/god-mode/) has a separate sign-in.
Use the [ARM64 runbook](../../scripts/maintenance/arm64.md) instead of the
startup and smoke commands here. Use your existing login at
[Uptime Kuma](http://oci-arm:3001/dashboard). Do not create a new account.

Ops Board automates Uptime Kuma first-run setup, core monitor creation, and Git-managed project-monitor reconciliation. SigNoz and Plane first admin/workspace setup remain manual for v1 by decision in `docs/adr/003-first-run-account-boundary.md`.

## Fresh AMD64 Installation

**Not for OCI or the HP-15 rollback copy.** Replace `my-host` below with
an empty deployment's MagicDNS name. Use Bash from the repository root
with Docker Compose, Python 3.12 or newer, `uv` and the
[approved Plane backend image](../../stacks/plane/maintenance/backend-patch/README.md)
already available. The image is local, not supplied by a Git clone. The block
checks for it before starting services and stops on the first failed command.

```bash
(
  set -euo pipefail
  ./scripts/init-local-config.sh --host my-host
  dc=(docker compose --env-file .env -f compose.yaml)
  backend=$("${dc[@]}" --profile manual-jobs config --format json |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["services"]["migrator"]["image"])')
  docker image inspect --format '{{.Id}}' "$backend"
  "${dc[@]}" up -d --no-deps plane-db plane-redis plane-mq plane-minio
  "${dc[@]}" --profile manual-jobs up --no-deps --pull never --exit-code-from migrator migrator
  "${dc[@]}" up -d
  ./scripts/smoke-day1.sh --skip-onboarding
)
```

The attached `migrator` command must exit successfully; do not continue on an
error. It is required once for an empty database, not part of ordinary restarts.
The smoke script runs the locked Kuma bootstrap. If only the smoke fails,
retry `./scripts/smoke-day1.sh --skip-onboarding` after fixing the failure,
not the entire block.

After a **Plane-only reset**, skip the full-stack commands above and go directly
to [Plane Workspace Setup](#plane-workspace-setup). Existing secrets, SigNoz
accounts and Kuma monitors do not need to be regenerated or bootstrapped.

## Safety Rules

- Store SigNoz and Plane credentials in a password manager or other user-controlled secret store.
- Do not commit SigNoz, Plane, or Uptime Kuma passwords.
- Do not add SigNoz or Plane passwords to `.env`, docs, screenshots, or tracked config.
- Do not seed SigNoz or Plane databases directly.
- If future automation is needed, first add an ADR that names the supported application-level bootstrap contract and secret storage model.

## SigNoz Admin Setup

Open SigNoz from a tailnet device:

```text
http://my-host:8080
```

On a fresh volume, SigNoz should show its first admin setup. Create the local admin account using credentials stored outside the repo.

After login:

1. Run the full smoke:

   ```bash
   ./scripts/smoke-day1.sh
   ```

2. In SigNoz, look for services named `dummy-api` and `dummy-job`.
3. Confirm traces exist for `dummy-api.work` and `dummy-job.run`.
4. Confirm the UI is reachable from Uptime Kuma through the `SigNoz UI` monitor.

The Day-1 smoke does not require SigNoz UI credentials. It proves ingestion by sending dummy telemetry and querying ClickHouse directly.

## Plane Workspace Setup

On a fresh Plane instance, open its administrator setup from a tailnet device:

```text
http://my-host:8082/god-mode/
```

1. On **Setup your Plane Instance**, enter your first name, last name, email and
   company name, then set and confirm a password stored in your password manager.
2. Uncheck **Allow Plane to anonymously collect usage events**.
3. Select **Continue** to complete instance administrator setup.
4. In **Workspaces**, create the workspace named below with URL slug `ops-board`
   if it does not already exist.
5. Open `http://my-host:8082/ops-board/`. If you see **Welcome
   back to Plane**, sign in with the same email and password. Seeing the
   workspace listed in instance admin does not mean you are signed in to
   the workspace. Do not create a second account.

A reset removes the previous Plane account; its old session or login is not
preserved. SigNoz and Kuma accounts are separate and unaffected by a Plane-only reset.

```text
Ops Board
```

Use Plane for operational follow-up after a monitoring finding becomes work. Do not store Plane credentials in repo files.

After setup:

1. Confirm the `Ops Board` workspace home loads.
2. Create a small test issue only if you want to verify the workflow end to end.
3. Remove or close the test issue if it is not useful as a sample.
4. Confirm the UI is reachable from Uptime Kuma through the `Plane` monitor.

## Automation Boundary

Safe to automate now:

- Detect whether SigNoz and Plane URLs are reachable.
- Detect likely first-run/login/workspace states and print the next manual action.
- Verify Uptime Kuma monitors, SigNoz telemetry ingestion, and Plane HTTP reachability.
- Generate or update non-secret Homepage/project YAML entries.

Not safe to automate yet:

- Creating SigNoz or Plane admin users through private or undocumented endpoints.
- Seeding SigNoz or Plane databases directly.
- Writing SigNoz or Plane passwords into tracked files.
- Creating Plane workspaces without a documented application-level contract.
