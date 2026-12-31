---
name: django-services
description: Write Django services the house way (BaseService subclasses with action methods or keyword-only run() classes, free functions for standalone operations, @transaction.atomic as decorator only, model_create/model_update from core) and verify them with the skill's self-contained checks. Use when creating or editing services.py or a services/ package, moving business logic out of views or models, or reviewing service style. For the views that call them, use the django-views skill; for models, django-models; for the read side, django-selectors.
---

# Django services

Services own behaviour: writes, workflows, external side effects. The
mechanical rules are enforced by this skill's checks (`checks/`, run in
Step 5); this file carries the judgement calls the checks cannot see.

## Step 1 — Read the environment first

- Open `core/services/base.py` (or the project's `common/services/base.py`):
  `BaseService` carries the request/tenant context;
  `model_create`/`model_update`/`model_copy` are the generic persistence
  helpers (HackSoft styleguide lineage: keyword-only `data`, m2m handled
  after the row write, `update_fields` minimised, `full_clean` enforced).
  Never re-implement them in an app.
- Open the closest existing service (`users/services.py` is the reference)
  and imitate its shape: import paths, error raising through
  `create_validation_error(ValidationErrorCodes...)`, docstring style.
- Note how the project runs tools (venv, uv, mise, docker) — Step 5
  needs it.

Completion: you can name the base module, the generic helpers, the
reference service, and the tool command.

## Step 2 — Place the file

    <app>/
      services.py     # one module per app
      services/       # package once the single file stops being reviewable
        __init__.py   # re-exports the public service entry points
        <domain>.py   # one file per domain area

- One module per app at first; split into a package (one file per domain
  area) when the file stops being reviewable.
- Expose the public entry points from the package `__init__.py`.

## Step 3 — Write the service (the judgement calls)

Two legitimate shapes; pick per operation:

- **Domain service group** (request/tenant-scoped): a `BaseService`
  subclass with verb-prefixed action methods (`create_user`,
  `update_user`, `remove_user`), each decorated with
  `@transaction.atomic` when it writes. The base wires `request` and
  derived context in `__init__`.
- **Single-operation class** (pure domain, no request): keyword-only
  `__init__` (`*,`) plus one `run(self)` method, `@transaction.atomic`
  on `run`. This is the documented canon for standalone domain
  operations (genesys-STILO `architettura-apps.md`).
- **Free function** for stateless standalone operations
  (`send_user_invite`, `request_password_reset_code`): module-level,
  verb name, `@transaction.atomic` decorator when it writes. Private
  helpers (`_password_reset_code_key`) stay private.

Mechanics:

- Persistence goes through `model_create`/`model_update` — a hand-written
  `setattr` loop duplicates them and drifts (they own `full_clean`,
  `update_fields`, m2m handling).
- Services accept validated data (the view's `serializer.validated_data`)
  or keyword-only domain arguments; a service may take a serializer as
  input contract, never a `Response`, never a template.
- Errors: raise through `create_validation_error(ValidationErrorCodes...)`
  (or a domain exception the view translates). Messages reach users only
  through `core/codes.py` codes — never hardcoded strings here.
- Side effects (emails, pusher, celery tasks, cache invalidation) are
  triggered here, by the service — never in views or serializers.
- Services compose: a service may call another service or a selector.

## Step 4 — Respect the boundary

- Services never import from `views` modules (the dependency points the
  other way); importing `serializers` for the input contract is fine,
  rendering a response is not.
- `with transaction.atomic():` is forbidden — decorator only. A partial
  transaction means the operation is two services; extract it.
- No HTTP concerns (no `Response`, no status codes), no template
  rendering. celery/email/pusher helpers are called, not inlined.

## Step 5 — Run the checks

From the directory holding `manage.py`, with the project's python
available:

    python3 <skill-dir>/checks/run_checks.py --project .

`<skill-dir>` is this skill's base directory. Three groups: static (AST:
no `with transaction.atomic`, no views imports, `run()` classes take
keyword-only dependencies), ruff (docstring style, unused imports),
runtime (`check_services.py`: every services module imports under the
project's Django, `run()` classes take keyword-only dependencies).

- Fix every violation. Genuine exceptions (third-party bases, generated
  services) go through `--allow "app.ServiceClass: reason"` or an entry
  in `checks/allowlist.toml`; unmatched entries are reported as stale.
- The runner bootstrap (settings detection from `manage.py`, allowlist
  and violation machinery) is duplicated across the house skills by
  design (each must run standalone, also piped through stdin in docker):
  when fixing it in one skill, apply the same fix to `django-views`,
  `django-models`, `django-app`, `django-serializers`,
  `django-selectors`, `django-filters`, `django-permissions`, and
  `django-testing`.
- Docker-only projects: run the runtime group inside the container —
  `docker compose exec -T web python - --project /app <
  <skill-dir>/checks/check_services.py` (adjust the service and path);
  the static and ruff groups run locally.
