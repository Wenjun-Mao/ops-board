# Superpowers Working Notes

This folder contains implementation plans and design notes created while building Ops Board. Most are historical; any active plans are listed below.

## Active Planning

- [Phone alert pilot](../adr/028-opt-in-telegram-alerts.md): Telegram live for Spark H3 Gateway only, with five retries. [Rollout receipt](../monitoring/maintenance-receipts/2026-12-14-kuma-telegram.md).

## Historical Notes

These files are not current operator runbooks. They may include old Windows-first commands, stale screenshots, draft file paths, or planned steps that were later replaced by ADRs and reader-facing docs.

- [Full-stack maintenance on HP-15](plans/2026-10-07-stack-maintenance.md): the Plane-only reset superseded the remaining migration work. [Stage receipts](../monitoring/maintenance-receipts/2026-10-07.md) record the upgrade history.

Use these current docs instead:

- `README.md`
- `scripts/README.md`
- `docs/monitoring/ops-board-user-manual.md`
- `docs/monitoring/first-run-accounts.md`
- `docs/onboarding/human-guide.md`
- `docs/onboarding/onboarding-contract.md`
- `docs/onboarding/onboarding-design-playbook.md`
- `docs/onboarding/codex-guide.md`
- `stacks/*/README.md`

When a durable decision changes, update `docs/adr/` and the reader-facing docs rather than editing archived notes. Active plans may be updated as their scope and verification evolve.
