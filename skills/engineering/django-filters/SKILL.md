---
name: django-filters
description: Write django-filter FilterSets the house way (BaseFilter subclasses reusing the core filter_overrides and sentinels, explicit Meta.fields, method filters paired with filter_* methods, BaseSearchFilter for search, DefaultOrderingFilter for derived ordering) and verify them with the skill's self-contained checks. Use when creating or editing filters.py or a filters/ package, building list-endpoint filtering, or reviewing filter style. For the viewsets consuming them use the django-views skill; for the complex reads behind them, django-selectors.
---

# Django filters

Filters shape list endpoints' query params into querysets. The
mechanical rules are enforced by this skill's checks (`checks/`, run in
Step 5); this file carries the judgement calls the checks cannot see.

## Step 1 — Read the environment first

- Open `core/filters.py`: `BaseFilter` carries the project-wide
  `filter_overrides` (``icontains`` on texts, ranges on dates,
  ``overlap`` on arrays) and the ``__BLANK__``/``__NULL__`` sentinels;
  `custom_filter_queryset` / `custom_search_queryset` apply FilterSets
  outside the standard view flow (custom actions, selectors).
  `BaseSearchFilter` and `DefaultOrderingFilter` (in
  `core/ordering.py`) complete the trio.
- Open the closest existing filters module (`users/filters.py` is the
  reference) and imitate its shape.
- Note how the project runs tools (venv, uv, mise, docker) — Step 5
  needs it.

Completion: you can name the base classes, the sentinel values, the
reference filters module, and the tool command.

## Step 2 — Place the file

    <app>/
      filters.py      # one module per app
      filters/        # package once the single file stops being reviewable
        __init__.py
        <resource>.py # one file per resource

## Step 3 — Write the FilterSet (the judgement calls)

- FilterSets extend the project's `BaseFilter` — never django-filter's
  `FilterSet` directly: the base carries the `filter_overrides`
  (correct lookups per field type), the blank/null sentinels and the
  defensive cleaning (malformed params yield empty querysets, not 500s).
- `Meta` extends `BaseFilter.Meta`; list `fields` explicitly when the
  resource needs a curated surface. The base's `filter_overrides` make
  even a broad `fields` safe — the choice is per resource, but a
  FilterSet the docs expose should read like the list page it serves.
- Method filters come in pairs: `method="filter_x"` requires a
  `filter_x(self, queryset, name, value)` method on the same class —
  the checks flag broken pairs (they are runtime 500s otherwise).
  Return the queryset untouched when the value is empty.
- Cross-relation filters (`sales_office__address__city`) and composed
  lookups (`Q | Q`, `Exists`) are fine; keep the label translated
  (`label=_("...")`) for non-obvious params — the OpenAPI schema shows it.
- Search endpoints: a `BaseSearchFilter` subclass declaring the
  `fields` to trawl (`UserSearchFilter`); derived display columns get
  ordering via a `DefaultOrderingFilter` subclass that annotates the
  requested terms (`UserOrderingFilter`).
- No business logic and no writes: a filter shapes querysets. The
  moment it needs a service or saves a row, it is a selector/service
  problem wearing a filter's clothes.

## Step 4 — Respect the boundary

- Filters import models, other filters and the core kit; never
  `serializers`, never `services`, never views.
- `custom_filter_queryset` is how custom actions and selectors reuse a
  FilterSet — not a hand-rolled param parse.

## Step 5 — Run the checks

From the directory holding `manage.py`, with the project's python
available:

    python3 <skill-dir>/checks/run_checks.py --project .

`<skill-dir>` is this skill's base directory. Three groups: static (AST:
FilterSets subclass `BaseFilter`, every `method="filter_x"` has its
`filter_x` method, no writes), ruff (docstring style, unused imports),
runtime (`check_filters.py`: every model-backed FilterSet resolves its
filters against the model — unknown `Meta.fields` and broken
declarations surface here).

- Fix every violation. Genuine exceptions (third-party bases,
  request-bound FilterSets) go through `--allow "app.DealerFilter:
  reason"` or an entry in `checks/allowlist.toml`; unmatched entries
  are reported as stale.
- The runner bootstrap (settings detection from `manage.py`, allowlist
  and violation machinery) is duplicated across the house skills by
  design (each must run standalone, also piped through stdin in docker):
  when fixing it in one skill, apply the same fix to `django-views`,
  `django-models`, `django-app`, `django-serializers`,
  `django-services`, `django-selectors`, `django-permissions`, and
  `django-testing`.
- Docker-only projects: run the runtime group inside the container —
  `docker compose exec -T web python - --project /app <
  <skill-dir>/checks/check_filters.py` (adjust the service and path);
  the static and ruff groups run locally.
