# HP-15 Temporary Environment Cleanup: 2026-10-22

## Scope And Result

The owner approved removing obsolete Ops Board rehearsal/probe Docker resources,
not live services or filesystem archives. Explicit native project labels and
Compose configuration paths under `~/ops-board-maintenance` and
`~/ops-board-rehearsals` established the initial scope. All selected containers
were stopped or never started. No stop, restart, bootstrap or account action was
performed on a protected service.

Removed:

- 48 temporary projects: 342 containers (332 exited, 10 created).
- 328 unshared local volumes: 259 mounted by those containers, plus 69 already
  orphaned volumes with matching `ops-board.recovery` ownership labels.
- 46 project-owned networks, excluding Docker's builtin `none` network.
- 18 obsolete exclusively used images, with their retired tags explicitly reviewed.

The final inventory has 28 containers (25 running, three completed live jobs),
17 volumes (all in use), and no rehearsal/probe containers or owned orphan volumes.
The protected projects are `ops-board`, `ops-board-onboarding`, `comment-snapshot`,
`sports-feed-nocodb`, and unlabelled Portainer. All 28 protected container IDs,
images, mounts, network membership, start timestamps and restart counts matched
the pre-cleanup snapshot. Disk availability increased by approximately 70.9 GiB;
filesystem usage fell from 78% to 62%.

Filesystem maintenance/backup/rehearsal directories, bind-mounted files, shared
images, two retained maintenance helper images, unrelated unused images and build
cache were not deleted. No global prune or forced Docker removal was used.
The large filesystem archives still have a separate retention decision; this
cleanup does not claim to reclaim that archived space.

## Verification And Evidence

`./scripts/verify-stack.sh --stack ops-board --context root` passed after cleanup:
18 root services running, three successfully completed jobs, all restart counts
zero, and passive protocol/HTTP readiness passed. This is a readiness check, not
new application/data acceptance.

Local maintenance regression tests passed: 152 tests, including 16 cleanup tests.
The 16 cleanup tests also passed using HP-15's native Python runtime.

Private mode-600 native receipts on HP-15:

- `~/.local/state/ops-board/cleanup-20261022T221659Z.json`
- `~/.local/state/ops-board/cleanup-orphans-20261022T221939Z.json`

The orphan-volume follow-up initially refused the saved receipt comparison before
deletion: JSON changed network-pair tuples into lists. The signature contract now
uses JSON-native lists; a save/read round-trip regression test covers it. Native
protected state then matched without relaxing the comparison.

Future closeout uses the preview-first
[cleanup command](../../../scripts/maintenance/README.md#close-temporary-environments)
and [ADR 027](../../adr/027-temporary-environment-closeout.md). Successful temporary
environments must be removed before handoff; retained failures require an explicit
project, diagnostic reason and cleanup condition.
