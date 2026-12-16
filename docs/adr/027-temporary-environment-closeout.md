# ADR 027: Temporary Environment Closeout

## Status

Accepted.

## Context

Maintenance rehearsals were repeatedly retained after their useful work ended.
The workflow guarded restoration and preservation, but had no completion rule
or reusable command for disposing of temporary Docker resources. This left
hundreds of stopped containers and their volumes for the owner to discover.

## Decision

Closing a successful maintenance task includes removing its temporary Docker
environments. Retain necessary verification evidence separately; an archive is
not a reason to keep a disposable database or application container indefinitely.
Do not remove a restore immediately after creation: its verification must finish
first. Failed environments may remain only with an explicitly reported project,
diagnostic reason and cleanup condition. Revisit these on resumption and closeout.

Use an explicit project list, stopped-container check, Compose provenance under
approved temporary roots, unshared local-volume checks and owned-network checks.
Include already orphaned volumes with matching ownership labels; checking only
container mounts misses resources left by previous container removal. If no
container provenance remains, restrict removal to explicitly named labelled
orphans. A mount alone does not establish ownership: an otherwise unowned
volume needs both Docker's anonymous marker and its native anonymous name.
Remove only exclusive obsolete images, keeping shared, tooling and rollback
images. Preview first, use the existing maintenance lock, never force removal or
globally prune, and verify protected workloads afterward. Filesystem archives and
bind-mounted files are not cleanup targets and require a separate retention decision.

## Alternatives And Guardrails

Reject indefinite silent retention and global or age-based prune: age alone does
not establish ownership or obsolescence. Do not add a background janitor that can
erase active investigations. The project completion instructions and tested
`scripts/maintenance/cleanup.py` entrypoint make closeout part of the normal work,
not a separate chore for the owner. Tests cover live-project refusal, running
containers, provenance, shared storage, foreign networks and image protection.
