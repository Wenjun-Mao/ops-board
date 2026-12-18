# Plane Stack

Project and kanban management for Ops Board.

**Live:** [Ops Board workspace](http://oci-arm:8082/ops-board/) on OCI.
The [instance admin](http://oci-arm:8082/god-mode/) uses a separate login
screen. Follow the [ARM checks](../../scripts/maintenance/arm64.md#check-the-running-oci-services).
Do not run setup or standalone commands on OCI or HP-15.

## Edition

This repo starts with Plane Community Edition.

Community Edition is AGPL v3 and is the best fit for this repo's first Plane pass because it is auditable and self-contained. Commercial Edition can be evaluated after the Community stack is working.

## Install Model

Do not hand-write Plane's compose file from memory.

Use Plane's official setup flow, or the equivalent official release assets, to acquire the current Community Edition `docker-compose.yaml` and `plane.env`, then adapt the generated files into this folder with the smallest possible changes:

- rename `docker-compose.yaml` to `compose.yaml`
- add top-level `name: plane`
- avoid port `8080` because SigNoz already uses it
- keep `plane.env` ignored
- keep `plane.env.example` sanitized and committed

This compose file originated from Plane Community Edition `v1.3.1` and is now
adapted to the pinned `v1.4.2` release and approved dependency versions.
The local `plane.env` uses ignored secret files created by `scripts/init-local-config.sh` for database, RabbitMQ, MinIO, and app secret values.

Current defaults are Plane `v1.4.2` with its shared text-MIME patched backend,
PostgreSQL `15.19`, Valkey `7.2.14`, Silo `RELEASE.2026-09-16T00-00-00Z` and
RabbitMQ `4.2.9`. The [maintenance guide](maintenance/README.md) distinguishes
current defaults from historical preservation evidence. The approved local
[backend image](maintenance/backend-patch/README.md) must already be available;
it is not a public registry image that Compose can pull automatically.

Worker/beat use the [read-only exec launcher](lifecycle/README.md) for ordinary
Docker TERM delivery. API/migrator retain official scripts.

## Fresh Root Startup

For a separate empty AMD64 deployment, with existing ignored configuration and
the pinned images already available locally:

```bash
cd ~/projects/ops-board
dc=(docker compose --env-file .env -f compose.yaml)
"${dc[@]}" up -d --no-deps --pull never --no-build plane-db plane-redis plane-mq plane-minio
"${dc[@]}" --profile manual-jobs up --no-deps --pull never --no-build --exit-code-from migrator migrator
"${dc[@]}" up -d --no-deps --pull never --no-build api live web space admin worker beat-worker proxy
./scripts/verify-stack.sh --stack plane --context root
```

The attached initialization command must exit successfully before starting the
application. This initializes an empty database; it does not migrate old owner
data. The migrator is deliberately excluded from ordinary startup and remains
as a completed job. Do not repeat it on an already initialized instance as part
of a routine restart.

Open `http://<tailscale-hostname>:8082/god-mode/` and follow the
[first-run account guide](../../docs/monitoring/first-run-accounts.md#plane-workspace-setup).
Do not regenerate secrets, bootstrap Kuma, or reset another stack for a Plane-only
reset. Deletion is a separate, explicitly scoped owner action, not part of these
startup commands. The October 12 reset is recorded in the
[Plane-only reset receipt](../../docs/monitoring/maintenance-receipts/2026-10-12-plane-dev-reset.md).

## Access

From a standalone AMD64 host:

```text
http://localhost:8082
```

From another tailnet device, use the host's Tailscale/MagicDNS name:

```text
http://<tailscale-hostname>:8082
```

## Commands

Show status:

```bash
./scripts/status.sh --stack plane
```

OCI and HP-15 use the root project `ops-board`. Intentionally standalone fresh deployments only:

```bash
dc=(docker compose --env-file stacks/plane/plane.env -f stacks/plane/compose.yaml)
"${dc[@]}" up -d --no-deps plane-db plane-redis plane-mq plane-minio
"${dc[@]}" --profile manual-jobs up --no-deps --exit-code-from migrator migrator
"${dc[@]}" up -d
```

Stop that standalone deployment:

```bash
docker compose --env-file stacks/plane/plane.env -f stacks/plane/compose.yaml down
```
