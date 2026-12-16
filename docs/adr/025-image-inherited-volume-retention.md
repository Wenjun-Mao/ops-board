# ADR 025: Image-Inherited Volume Retention

## Status

Accepted for guarded Plane maintenance. A retention preflight is not release
acceptance or permission to start a replacement.

## Context

Plane's storage image declares `/data` in addition to the authored `/export`
mount. Docker assigned `/data` an anonymous physical volume. The current source
does not explicitly declare that mount. A normalized runtime capture therefore
cannot be compared literally with the authored source.

Image inspection also legitimately omits optional `Config.Volumes` for images
without built-in volumes. Requiring the field on every image stopped storage
preflight on unrelated application images before any live changes.

## Decision

Keep authored declarations and physical runtime captures separate. Permit the
original source to create a replacement only after a pure retention proof:

- Reference and immutable-ID metadata agree on image configuration and platform.
- Each omitted physical mount is a canonical, captured anonymous local volume
  declared by both the old and replacement images.
- Authored mounts, secrets, unrelated roles, and protected configuration remain
  unchanged. The frozen normalized graph retains the same physical identities.
- Native postcreation and initial-start readback must confirm the exact mount
  names, sources, targets, access modes, and options before writers resume.

Absent or null `Config.Volumes` means no built-in volume declarations; a missing
or malformed whole image configuration still fails. Absence cannot justify an
actual inherited mount, and a target lacking the relevant volume declaration
requires explicit authored retention before it can be admitted.

## Alternatives And Consequences

Compose 5.6.0 preserves the inherited `/data` physical identity but initializes
its mount mode annotation from empty to `z`. The native HP-15 engine has SELinux
disabled, so this introduces no relabeling or access change. An explicit private
engine/Compose review may admit only that named storage default; every other
mount field remains exact, and SELinux-enabled engines refuse it. Keep both raw
captures. Re-admit the same genuinely never-started container without repeating
creation. Subsequent checkpoints preserve the observed `z` annotation exactly.
Compose also records that same anonymous identity explicitly in `HostConfig.Mounts`;
admit only the exact singleton volume/source/target triple. New options, aliases,
access changes, foreign mounts or any other host/security change still refuse.

Reject silently rewriting source with generated volume aliases or weakening
physical-mount equality. Both would hide the distinction between intended source
and observed data ownership. Reject requiring an optional empty field, because
that tests JSON representation rather than storage authority.

Regression tests cover omitted empty metadata, absent required declarations,
malformed image configuration, source drift, alias collisions, and postcreation
physical-volume mismatches. All checkpoints, old images, and both storage volumes
remain retained through owner acceptance.
