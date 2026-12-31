---
name: django-serializers
description: Write DRF serializers the house way (BaseModelSerializer, read/write split, validation only, automatic choice labels) and verify them with the skill's self-contained checks. Use when creating or editing serializers.py, exposing model fields over the API, or reviewing serializer style. For the views that consume them, use the django-views skill.
---

# Django serializers

Serializers are the API contract: they translate models into representations
and validate incoming payloads. Validation lives here; behaviour lives in
services. The mechanical rules are enforced by this skill's checks
(`checks/`, run in Step 5); this file carries the judgement calls the
checks cannot see.

## Step 1 — Read the environment first

- Open `core/serializers.py`: `BaseModelSerializer` automatically adds a
  `<field>_label` read-only field for every choices field and nests
  `ReferenceUserSerializer` for `CurrentUserField` fields. Never restate
  what the base class already does.
- Open the closest existing serializer (`users/serializers.py` is the
  reference) and imitate its shape: import paths, naming, docstring style.
- Open the app's `choices.py`: the labels come free through the base
  class.
- Note how the project runs tools (venv, uv, mise, docker) — Step 5
  needs it.

Completion: you can name the base class, the reference module, and the
tool command.

## Step 2 — Place the file

    <app>/
      serializers.py     # one module per app

- One module per app; split into a `serializers/` package (one file per
  domain area) only when the single file stops being reviewable.
- Order classes read-first: `<Model>Serializer`, then
  `Create<Model>Serializer` and `Update<Model>Serializer`, then small
  helpers (`Reference...Serializer` near its first use).

## Step 3 — Write the serializer (the judgement calls)

- Read serializer: an explicit `Meta.fields` list. The list IS the API
  contract: a model change reaches the API only through a deliberate edit
  here. `exclude` is reserved for profile-style serializers where the
  model owns the surface. Never `fields = "__all__"`.
- Choice labels are automatic: `BaseModelSerializer` adds
  `<field>_label`; hand-writing a `source="get_<field>_display"` field
  duplicates it and drifts.
- Write serializers are separate classes (`Create<Model>Serializer`,
  `Update<Model>Serializer`); `id`, timestamps, and backend-managed state
  stay out of their `Meta.fields`. Keep the write surface minimal: every
  accepted field is an API promise.
- Nested writes use write_only nested serializers (house:
  `user_info = UserInfoSerializer(write_only=True)`); the service decides
  what to do with them.
- FKs to User serialize through `ReferenceUserSerializer` (or the
  project's equivalent), not raw PKs, unless the endpoint deliberately
  wants ids.
- A `SerializerMethodField` returning another serializer's `.data`
  carries `@extend_schema_field(...)` so the OpenAPI schema stays honest.
- `validate_<field>` and `validate` do input shaping and cross-field
  checks only: no object creation, no service calls, no notifications, no
  state changes.
- Plain `serializers.Serializer` is fine for non-model payloads (query
  params, command-style inputs).

## Step 4 — Respect the boundary

- Serializers never import from `services/`: if a validation rule depends
  on business state, the service owns the operation and the serializer
  checks shape.
- Selectors may be imported for read-time computed fields (house:
  `get_user_info`).

## Step 5 — Run the checks

From the directory holding `manage.py`, with the project's python
available:

    python3 <skill-dir>/checks/run_checks.py --project .

`<skill-dir>` is this skill's base directory. Three groups: static (AST:
explicit fields, no `__all__`, no hand-written display labels, no service
imports, write serializers without auto-managed fields, method-field
schema decorators), ruff (docstring style, unused imports), runtime
(`check_serializers.py`: every model serializer instantiates cleanly under
the project's Django and does not duplicate an auto-added label).

- Fix every violation. Genuine exceptions (third-party serializer bases,
  deliberate raw surfaces) go through `--allow "app.Serializer: reason"`
  or an entry in `checks/allowlist.toml`; unmatched entries are reported
  as stale.
- The runner bootstrap (settings detection from `manage.py`, allowlist
  and violation machinery) is duplicated across the house skills by
  design (each must run standalone, also piped through stdin in docker):
  when fixing it in one skill, apply the same fix to `django-views`,
  `django-models`, `django-app`, `django-services`,
  `django-selectors`, `django-filters`, `django-permissions`, and
  `django-testing`.
- Docker-only projects: run the runtime group inside the container —
  `docker compose exec -T web python - --project /app <
  <skill-dir>/checks/check_serializers.py` (adjust the service and path);
  the static and ruff groups run locally.
