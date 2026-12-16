# 017. Recovery Browser State Boundary

## Status

Accepted measurement contract. Native per-actor qualification remains required.

## Context

The fresh Plane v1.4.2 candidate preserved the complete PostgreSQL inventory.
Its page API returned the original canary HTML and its binary snapshot lacked
the later cold-copy edit. The browser editor at the reused localhost origin
showed that later edit. The upstream editor persists Yjs documents by document
ID in origin-scoped IndexedDB and can display cached content before server sync.
Two tabs can therefore agree without proving restored server contents.

## Decision

Give each isolated actor a distinct reviewed localhost port/origin, retaining
the same localhost cookie host for existing authorized sessions. Configure the
actor's exact WEB_URL and CORS origin accordingly, without widening CORS,
deleting browser stores or creating credentials. Live URLs remain unchanged.
Preserve failed measurement evidence and any named canary replay; never call
an offline cached view database preservation or reset user documents to a fixture.

Require actual WebSocket handshake/sync, native document HTML/binary persistence,
post-recovery new edits and the restored server's object hashes. Two visible
clients or a screenshot alone cannot certify recovery. Close owned clients before
held-writer checkpoints. A historical exited migrator stays unchanged and is
never rerun merely to change a rehearsal browser origin.

## Alternatives and Guardrails

Reusing an origin makes restore actors share persistent browser state. Clearing
all browser storage risks credentials and unsent edits; rewriting Origin headers
would weaken the access contract. Both are rejected. Origin configuration is
limited to two named noncredential fields with focused regression tests.

The [upstream editor](https://github.com/makeplane/plane/blob/v1.4.2/packages/editor/src/core/hooks/use-yjs-setup.ts)
separates IndexedDB readiness from server synchronization. This is an operator
measurement boundary, not a modification to Plane's collaboration behavior.
