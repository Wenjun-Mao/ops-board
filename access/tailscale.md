# Tailscale Access

Ops Board uses Tailscale as the first private access layer for operator-facing services.

Reverse proxy services are intentionally not part of the current architecture. Do not add a public reverse proxy or auth boundary until that design is chosen deliberately.

## Current board

Connect to the tailnet and use [Homepage](http://oci-arm:3002),
[Uptime Kuma](http://oci-arm:3001/dashboard), [SigNoz](http://oci-arm:8080)
and [Plane](http://oci-arm:8082/ops-board/). The board name is `oci-arm`,
not the SSH alias. The old HP-15 monitors are paused for rollback.

Use these addresses even on the OCI host. Only Kuma also publishes a
loopback port for local tools. A container's own `localhost` is not the host.

## Host Naming

Use the machine's Tailscale hostname when sharing private service URLs:

```text
<tailscale-hostname>
```

Set the shared hostname in `.env`:

```dotenv
OPS_BOARD_TAILSCALE_HOSTNAME=<tailscale-hostname>
```

## SigNoz Endpoints

| Service | Endpoint |
| --- | --- |
| UI | `http://oci-arm:8080` |
| OTLP HTTP logs | `http://oci-arm:4318/v1/logs` |
| OTLP HTTP traces | `http://oci-arm:4318/v1/traces` |
| OTLP HTTP metrics | `http://oci-arm:4318/v1/metrics` |
| OTLP gRPC | `oci-arm:4317` |
| Collector health | `http://oci-arm:13133` |

## Project Agents

Use `http://oci-arm:4318` for an OTLP/HTTP base URL. For an existing sender, update its configuration and verify fresh telemetry in SigNoz.

Vector example:

```dotenv
VECTOR_SIGNOZ_OTLP_HTTP_URI=http://oci-arm:4318/v1/logs
VECTOR_PROJECT_NAME=<project-name>
VECTOR_DEPLOYMENT_ENV=prod
```

## Security Notes

- Allow access only from trusted machines on the tailnet.
- After the initial SigNoz admin account is created, verify the current account-registration setting before broader rollout and document the chosen state.
- Do not expose SigNoz or telemetry ports publicly until a reverse proxy and authentication boundary are intentionally added.
