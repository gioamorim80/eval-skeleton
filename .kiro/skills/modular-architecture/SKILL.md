---
name: "modular-architecture"
description: "Use for every software build or code change: sizes the project, then applies modular boundaries, module-owned state, explicit contracts, and evidence-based deploy splits."
---

# Modular architecture

Based on "Arquiteturas Modulares: 10 Principios para Construir Sistemas Evolutivos", Waldemar Neto and William Calderipe (TechLeads.club, v1.0, Oct 2025), CC BY 4.0. https://modular-architectures.com/whitepaper-pt.html

Core idea: logical boundaries (modules) are decided in code. Physical boundaries (apps, deploys) are an operational choice made later and reversibly. Start as a modular monolith and split only on evidence.

## 1. Size the build first

| Tier | Looks like | What applies |
|---|---|---|
| Script | single file, notebook, one-off analysis, single HTML page, small scheduled job | None of the structure. Keep I/O and external calls at the edges, config in env. Stop here. |
| Modular monolith (default) | 2+ distinct responsibilities, a database, or expected growth | Principles 1-6 and 9-10. One app. |
| Dedicated app | one module has its own scale profile, runtime shape, or release cadence | Also 7-8 for that app |
| Separate service | compliance/regulatory isolation or extreme heterogeneous scale | Network-only contracts |

State the tier in the plan. Moving up a tier is a decision for the user, presented with the evidence.

## 2. Existing repos

- Repo conventions win over this skill. Map the principles onto the existing structure; do not restructure unasked.
- Before editing, identify which module the change belongs to. If it spans modules, it goes through each module's public contract.
- Boundary violations found along the way are reported (file, what crosses what), not fixed in the same change. One logical change at a time.

## 3. New projects: module map before code

The plan includes:

- Modules = bounded contexts, named by business capability (billing, ingestion, scoring), never by layer (utils, services, helpers).
- For each module: its public contract (functions, types, events), the state it owns (tables/schema, cache keys, queues, buckets, files), its external dependencies.
- Apps: which entry points exist and which modules each one composes.
- Allowed dependency directions.

Wait for OK before writing code.

## 4. Layout

```
apps/
  <app>/              # entry point: wiring, config loading, startup. No business logic.
packages/             # or src/<project>/modules/ in a single-package repo
  <domain>/
    <public entry>    # the only file other modules import
    core/             # entities, use cases
    persistence/      # repositories, migrations
    api/              # HTTP controllers, DTOs, CLI handlers
    tests/
  shared/
    logger/ config/ db/   # technical capability only, never business rules
```

Stack mapping:

- Python: single package uses `src/<proj>/modules/<domain>/__init__.py` with `__all__` as the public API. Multiple deployables: uv workspace with `apps/` and `packages/`. Enforce with import-linter (independence contract across domain modules, forbidden imports of other modules' internals).
- TypeScript/Node: Nx or pnpm workspaces + Turborepo for multiple apps. Inside a single Next.js app, `src/modules/<domain>/index.ts` is the public entry. Enforce with `@nx/enforce-module-boundaries`, eslint-plugin-boundaries, or dependency-cruiser.
- Go: `internal/<domain>`, exposing a `Setup(...)` function or an interface.
- Postgres/Supabase: one schema per module (table prefix is acceptable to start). Grants/RLS per schema where practical.

## 5. The ten principles as rules

Structural

1. Well-defined boundaries: a module exports only its public entry point (functions, interfaces, DTOs, event types). Never export repositories, ORM models, or internal entities.
2. Composability: apps compose modules. The same module mounts in the monolith or in a dedicated app without code changes.
3. Independence: module A never imports B's internals. If A needs B's data, it calls B's public API or consumes B's event. Each module's tests run without the others (fake the contracts). Config/env vars are module-scoped with a prefix.

Operational

4. State isolation: each module owns its tables/schema, cache keys, queues, buckets. No cross-module SQL joins or reads of another module's tables.
5. Explicit communication: every cross-module interaction is a typed contract: a local interface (Python Protocol, TS interface), an HTTP endpoint, or an event with a schema. Event names: `<module>.<entity>.<past-tense-verb>`.
6. Replaceability: external dependencies (DB client, LLM provider, payment API, email) sit behind module-owned interfaces. Swapping an implementation never changes the public contract.

Deploy

7. Deployment independence: with multiple apps, CI builds, tests and deploys only affected apps.
8. Individual scale: each app has its own scaling settings. Needing to scale the whole monolith for one hot module is the evidence to promote that module.

Resilience

9. Observability: every log line carries the module name, metrics are tagged by module, trace IDs propagate across module calls.
10. Fail independence: every call that crosses a process or hits an external API (LLM APIs included) has a timeout, bounded retries with exponential backoff and jitter, and a defined fallback or degraded result. Add a circuit breaker once a dependency is called at volume.

## 6. Shared code and submodules

- `shared` holds technical capability only. If two domains need the same business logic, the boundary is wrong: one module owns it and exposes it, or it becomes its own domain module.
- Domains depend on shared. Shared depends on no domain. Domains reach each other only through contracts. No cycles.
- When a domain grows, split it into submodules. Submodules may share entities and repositories within the parent domain, never services or application logic. A submodule may run as its own worker.

## 7. Promoting a module to its own app

Evidence, at least one: a different scale profile; a different runtime shape (long-running worker, GPU, batch vs request/response); a different release cadence or risk profile; an isolation requirement. Not evidence: "cleaner", "microservices are best practice", a team of one.

Steps: new app under `apps/` that imports the module; the monolith stops mounting it; local calls become a remote client behind the same interface; per-app deploy in CI. Reversible by re-mounting it in the monolith.

## 8. Feature flags

When a new feature spans modules that ship together, gate the new flow behind a flag with the old path as fallback. Flags only for new features that make sense to switch on or off; fixes ship without one. Flag names describe the behaviour, never a release or round.

## 9. Checks before calling it done

- Boundary linter passes; no import cycles.
- Each touched module's tests pass in isolation.
- No new cross-module table access, no newly exported internals.
- New external calls have timeout, retry and fallback.
- Logs from touched code carry the module tag.
- If the change weakens a boundary, the PR Risks section says which one.

## Anti-patterns

- Exporting repositories or ORM models.
- Business logic in `apps/` or `shared/`.
- Layer-named folders (services/, models/, utils/) as the top-level split.
- Cross-module DB joins.
- Splitting into separate deployables before there is evidence.
- Circular dependencies between modules.
- Distributed monolith: separate services that must deploy together.