# ADR 026: Root Storage Audits And Policy Sets

## Status

Accepted for the guarded live Silo rollout. Release and owner acceptance require
separate native application, restart and recovery proof.

## Context And Root Cause

The isolated storage readers cannot admit the live Root family. A separate reader
must use Root ownership, writer-held/running phases and its actual shared network.
Using a disguised rehearsal actor would bypass the live-state boundary.

During the live preupgrade hold, native IAM reads differed only in the ordering of
eight `diagnostics` actions. The pinned policy implementation stores actions and
resources as sets and marshals their Go map iteration into JSON arrays. Literal
array equality wrongly classified an unchanged policy as changed permissions.

## Decision

Use a separate Root reader with no lifecycle authority. Preserve existing provider
values through private stdin, not Docker argv, ambient aliases or helper data mounts.
Require exact helper image/platform/network/label ownership and tmpfs coverage of
image-inherited volumes. Remove each owned helper before checking outside state.

Retain raw policy records. Compare only `Action` and `Resource` arrays as unique
string sets inside each statement; every other field, statement ordering and
condition value stays exact. Added/removed actions or resources, duplicate members,
changed effects, conditions or policy identities refuse advancement.

This migration admits the observed one-bucket, unversioned, unencrypted deployment
without custom users/groups/service accounts or external identity/KMS/notifications.
Historical versions, multipart state, custom principals or encryption require a
complete feature-specific audit, not a pass from the current-object listing.
The original five policy bodies must remain equivalent except for Silo's exact
appended, unused `consoleAdmin` statement: Allow `s3tables:*` on
`arn:aws:s3tables:::*`. Admit this vendor extension only for replacement, after
proving zero custom users/groups/root service accounts; do not call the bodies
literally identical. All other fields stay exact. This unassigned built-in does
not grant access to a principal. The six explicitly named Silo built-ins are
also recorded additions, not new principal grants. Restarts/recovery compare
the complete target policy without an extension exception.

Bind storage/IAM evidence to the fresh cold foundation and Root-index hashes in
a separate storage sidecar; do not add unsealed payloads to the existing index.
Both physical storage volumes, including `.minio.sys`, remain in the complete
eleven-volume archive. A pre-checkpoint refusal may continue only after explicit
review of the same original IDs, clean writer hold, source hashes and absence of
any recreation/start attempt. Never rerun an existing creation automatically.

The stop log must record completion as well as pre-stop intent. The older writer
hold left its last worker ID pending on disk despite a settled native stop.
Preserve that historical intent and close it only with an additional record
binding all eight exact native stopped states, original IDs and zero retries.
New holds persist the cleared pending set immediately after the stopped proof.

## Alternatives And Guardrails

Reject sorting all JSON arrays, comparing policy names alone, broad IAM tolerance,
or restarting a migration just to obtain a new attempt. Focused tests cover set
ordering and all permission-changing cases, secret-free transport, foreign-helper
cleanup refusal, empty native service-account records and unsupported features.

Primary implementation: [pinned ActionSet](https://github.com/pgsty/silo-pkg/blob/v3.14.1/policy/actionset.go)
and [pinned ResourceSet](https://github.com/pgsty/silo-pkg/blob/v3.14.1/policy/resourceset.go).
