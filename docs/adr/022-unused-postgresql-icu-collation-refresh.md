# 022. Unused PostgreSQL ICU Collation Metadata Refresh

## Status

Accepted October 12, 2026 as a guarded capability for the admitted PostgreSQL
15.19 target. Fresh copied-data qualification and live catalog proof are required.

## Context

An ICU binary update can change its reported version while a database retains
older `pg_collation.collversion` metadata. REFRESH VERSION does not establish
that dependent data or indexes have been rebuilt. The previous isolated finding
that the affected built-in collations were unused is not a waiver for live data.

## Decision

Allow one explicitly reviewed refresh transaction only for PostgreSQL 15.19's
freshly measured, unused built-in deterministic ICU collations. Inventory actual
catalogs, dependencies, shared dependencies, columns, index key collations,
types, database defaults and user relation fingerprints. Refuse consumers,
unknown edges, malformed evidence, default-database mismatches and invalid
indexes. Outgoing namespace/extension ownership edges are not consumers; all
other outgoing and incoming references require separate review.

Require the real maintenance lock and held database writers throughout review
and execution. Match the fresh snapshot and exact reviewed candidate rows before
any DDL. Create a durable exclusive attempt journal first. Precompute the whole
post-state: only each candidate's stored version may become its recorded actual
version. Verify that exact delta, including unchanged other catalogs, roles and
user fingerprints. Failures retain evidence and target state; no automatic retry.

Native heap catalogs are full row multisets, not deduplicated sets. The fresh
live-derived copy contained two repeated `pg_depend` rows. Preserve their
multiplicity in capture, classification and exact post-state comparison;
OID-keyed identity inventories remain unique. Never delete duplicate dependency
rows to satisfy the guard. PostgreSQL's [dependency catalog contract](https://www.postgresql.org/docs/15/catalog-pg-depend.html)
allows multiple dependency entries between objects.
Fingerprint every user relation through an anonymous record projection: native
PostgreSQL sequences do not expose a named composite row type. Include sequence
state rather than skipping these relations when a row-to-JSON query fails.

## Consequences and Guardrails

The normal database catalog gate remains strict. This is not a generic repair,
REINDEX policy, extension update, database refresh or compatibility flag. Used
collations need a separately proved rebuild path. The index vector follows
`indnkeyatts`, not total `indnatts`, including INCLUDE indexes, as defined by the
[PostgreSQL 15 catalog contract](https://www.postgresql.org/docs/15/catalog-pg-index.html).
Unit tests and native copied-state qualification precede live use. Repeat the
dependency review against each actual live checkpoint; never borrow old proof.
