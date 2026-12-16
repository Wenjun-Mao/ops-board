# 015. Recovery Network Admission

## Status

Accepted for shared source preflight and explicit allocation. Native staged
recovery remains a separate runtime gate; no existing network is changed.

## Context

Retained HP-15 rehearsal networks exhausted Docker's automatic address pools.
Creation failed only after a fresh cache volume had been imported. Docker info
returns null for this host's configured pools, so capacity cannot be derived
from that field. Guessing upstream defaults or pruning retained evidence would
hide the admission failure rather than fix recovery's resource contract.

## Decision

Isolated restore validates address admission before target/data creation, including
dry-run. It reads all Docker IPAM ranges and all Linux IPv4 routing tables from
structured APIs. Host-route evidence must belong to the host-local Unix-socket
daemon, not a remote context or Docker Desktop VM.

`--recovery-subnet` admits only a canonical unused RFC1918 IPv4 `/24`. It rejects
CGNAT, public/link-local/loopback addresses, overlap and reuse. Without the option,
use only actually exposed configured Docker pools with adequate capacity; unknown
or exhausted pools fail closed with an explicit allocation instruction. No daemon
configuration, live topology, public ports or isolation setting changes.

The isolated Compose network retains internal and IPv4/IPv6 isolated gateway
modes. Its selected IPAM and inventory fingerprint are recorded privately in
`recovery-network.json`. Recheck after image loading before data import. Staging
does not reserve a network or start containers: revalidate the range before the
first scoped Compose startup, and retain Docker's atomic overlap refusal.

## Alternatives and Consequences

- Pruning stopped resources loses retained recovery/evidence; excluded.
- Using shared/live networks or host networking defeats recovery isolation.
- Guessing unexposed daemon defaults can miss custom pools and host routes.
- A `/24` explicit allocation is conservative for the existing service groups;
  larger or non-IPv4 manual ranges require a separately reviewed contract.

## Guardrails

Tests cover unknown/exhausted/small pools, configured-pool selection, every observed
route/range, malformed inventory, remote-context refusal, dry-run, restore-only
CLI scope and refusal before imports. Existing cold-archive tests mock this separate
admission boundary; they do not replace its native HP-15 validation.
