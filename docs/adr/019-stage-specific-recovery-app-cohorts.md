# 019. Stage-Specific Recovery App Cohorts

## Status

Accepted October 12, 2026 for bounded source lookup only. Root execution and
native recovery, schema, application and live acceptance remain separate gates.

## Context

Application image guards, cache probes and migrator attempt evidence read one
global `app_targets` tuple. It remains the frozen modern authority for existing
actors, but cannot also identify a future legacy live-baseline/PG/cache-copy
actor. Replacing it globally would silently change unrelated actors' authority;
inferring images from current Compose config or tags would weaken the fence.

## Decision

Allow an optional frozen `app_cohorts` dictionary in the Family registry, mapping
each actor string to its complete nine-role `APPS` role-to-image dictionary.
When present, require the requested actor, exactly all nine roles, lowercase
`sha256:` image IDs and one shared image across all four backend roles. Validate
the complete selected cohort even for a backend-only or single-role lookup.
Malformed mappings, missing actors, foreign roles and invalid images refuse;
none fall back to global targets. Return only the caller's required roles.

Only absence of `app_cohorts` retains existing global `app_targets` lookup and
caller-owned image guards, including backend-only cache test registries. Do not
mutate either registry dictionary or derive a legacy cohort from current config,
tags or role/version naming. Exact config-image equality and Family runtime
ownership/image checks stay unchanged. Migrator attempt evidence uses the same
actor-specific authority as application and cache guards.

## Consequences and Guardrails

A future registry producer must freeze and explicitly supply every intended
actor cohort once it opts in; this change does not populate registries or execute
Root. Existing actors keep their modern tuple. Unit tests cover complete-cohort
validation on subset requests, explicit actors, malformed/missing mappings,
bad images, mixed backends, foreign roles, unchanged global targets, migration
attempt lookup and exact config equality. Mocks prove lookup/refusal contracts,
not schema-job success, native recovery or live deployment readiness.
