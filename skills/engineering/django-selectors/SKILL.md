---
name: django-selectors
description: Write Django selectors the house way (read-side modules returning annotated querysets or structures ready for the serializer, get_*/list_* functions or <Model>Selector classes, one module per domain area, complex filtering never in views) and verify them with the skill's self-contained checks. Use when creating or editing selectors.py or a selectors/ package, moving complex reads out of views, or reviewing selector style. For writes use the django-services skill; for the viewsets that call them, django-views; for the FilterSets they may reuse, django-filters.
---

# Django selectors

Selectors are the read side: queries shaped for the API. The mechanical
rules are enforced by this skill's checks (`checks/`, run in Step 5);
this file carries the judgement calls the checks cannot see.

## Step 1 — Read the environment first

- Open the closest existing selectors module (`users/selectors.py` is
  the reference): free functions named for what they return
  (`get_user_info`, `list_sys_admins`, `has_full_visibility`),
  type-hinted returns (`models.QuerySet[User]`).
- Open `core/filters.py`: the `custom_filter_queryset` /
  `custom_search_queryset` helpers apply the API's FilterSets outside
  the standard view flow — a selector composing request-driven filters
  reuses them instead of re-parsing query params.
- Note how the project runs tools (venv, uv, mise, docker) — Step 5
  needs it.

Completion: you can name the reference selector module, the core filter
helpers, and the tool command.

## Step 2 — Place the file

    <app>/
      selectors.py     # one module per app
      selectors/       # package once the single file stops being reviewable
        __init__.py    # re-exports the public read entry points
        <domain>.py    # one file per read area

## Step 3 — Write the selector (the judgement calls)

- Selectors **read**: they return annotated querysets or plain
  structures ready for the serializer. Filters, ordering and
  aggregations that are more than a one-liner live here — never in
  views, never duplicated across viewsets.
- Name functions for what they return: `get_*` (single row/derived
  value), `list_*` (queryset), `has_*`/`<predicate>` (boolean). Class
  style (`<Model>Selector` with static methods, kobak lineage) is
  accepted; keep one style per module.
- Type-hint the return: `models.QuerySet[User]` or the value type.
- Annotate at the boundary (`select_related`/`prefetch_related`,
  `Subquery`/`OuterRef` compositions) so callers never trigger N+1.
- A `get_or_create`/`update_or_create` upsert convenience is allowed
  (house: `get_user_info` provisions the profile row) — real writes and
  workflows are not selector material.
- Visibility scoping (which rows a user may see) is selector material:
  the viewset's `get_queryset()` extends `super()` with it.

## Step 4 — Respect the boundary

- Selectors never import from `serializers` or `services` modules:
  serializers and services call selectors, never the reverse (the
  checks flag the import cycles this prevents).
- No HTTP concerns, no template rendering, no side effects (email,
  tasks, pusher) — a selector that writes is a service in disguise.

## Step 5 — Run the checks

From the directory holding `manage.py`, with the project's python
available:

    python3 <skill-dir>/checks/run_checks.py --project .

`<skill-dir>` is this skill's base directory. Three groups: static (AST:
no writes in selectors, no serializers/services imports), ruff
(docstring style, unused imports), runtime (`check_selectors.py`: every
selectors module imports under the project's Django — the read/write
cycle risk surfaces here).

- Fix every violation. Genuine exceptions go through
  `--allow "app.selectors: reason"` or an entry in
  `checks/allowlist.toml`; unmatched entries are reported as stale.
- The runner bootstrap (settings detection from `manage.py`, allowlist
  and violation machinery) is duplicated across the house skills by
  design (each must run standalone, also piped through stdin in docker):
  when fixing it in one skill, apply the same fix to `django-views`,
  `django-models`, `django-app`, `django-serializers`,
  `django-services`, `django-filters`, `django-permissions`, and
  `django-testing`.
- Docker-only projects: run the runtime group inside the container —
  `docker compose exec -T web python - --project /app <
  <skill-dir>/checks/check_selectors.py` (adjust the service and path);
  the static and ruff groups run locally.
