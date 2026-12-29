---
name: django-app
description: Scaffold a new Django app following the house convention (bounded context, models/ package, choices.py, services/, apps.py pattern, INSTALLED_APPS and api_router registration) and verify it with self-contained checks. Use when creating a new Django app, deciding whether a domain deserves its own app, or auditing app-level structure. For the rules inside models/, use the django-models skill.
---

# Django app

Scaffold apps that stay **one bounded context each**: an app is a unit of
domain ownership, not a namespace for tables. Model-level rules (fields,
Meta, docstrings) are owned by the `django-models` skill — this file covers
the app-level judgement calls and the scaffold mechanics. The mechanical
rules enforced by this skill's checks (`checks/`, run in Step 5) are not
restated here.

## Step 1 — Read the environment first

- List the existing apps and how they register: the local section of
  `INSTALLED_APPS` in `config/settings/base.py`, each with its AppConfig.
- Open the closest existing `apps.py` and imitate it: `name = "backend.<app>"`,
  `verbose_name` wrapped in `gettext_lazy`, `ready()` importing `signals`
  inside `contextlib.suppress(ImportError)`.
- Check `config/api_router.py`: how existing apps expose their routers.
- Note how the project runs commands (mise tasks, uv venv, docker compose)
  and where `manage.py` lives — the checks run from there.

Completion: you can name the AppConfig pattern, the INSTALLED_APPS section,
the router convention, and the command for migrations/tests.

## Step 2 — Decide the boundary (the judgement call)

- One app = one bounded context you can describe in **one sentence**
  ("gestione bandi e pratiche"). If the sentence needs an "e" listing
  unrelated things, it is two apps.
- **Dense relations keep an app together**: if nearly every new entity
  foreign-keys to the others, splitting produces cross-app imports without
  reuse. Split only along seams that are truly independent (auth, shared
  utilities, a subdomain with its own lifecycle and no back-references).
- Do **not** create an app for a single model that belongs to an existing
  context; do not force shared code into `core` unless it serves more than
  one app — domain-specific logic stays in the app, transversal pieces
  (abstract bases, fields, base services) belong in `core`.
- App name: lowercase plural domain noun in the project's domain language
  (`users`, `bandi`); no generic names (`common`, `misc`, `data`).

## Step 3 — Scaffold

    <app>/
      __init__.py
      apps.py
      admin.py
      choices.py          # TextChoices/IntegerChoices, empty until needed
      models/
        __init__.py       # re-exports every model, with __all__
        <model>.py        # one file per model — follow the django-models skill
      services/
        __init__.py
      migrations/
        __init__.py

- `apps.py` mirrors the house AppConfig; the signals hook stays wrapped in
  `contextlib.suppress(ImportError)` until the module exists.
- `models/__init__.py` re-exports all models with `__all__`; sibling models
  import through their module (`from backend.<app>.models.<model> import X`),
  never through the package, to keep import cycles out of `__init__`.
- `admin.py`: register every concrete model in one call at scaffold stage.
- `services/`: service classes with a `run()` entry point, one file per
  domain area; no free functions (the `core` kit app is the exception: its
  `services/` may host free helpers shared by the domain apps). Starts empty
  until behaviour exists.
- Generate migrations with `makemigrations` (file-only, no DB access);
  never edit applied migrations.

## Step 4 — Register

- Add `"backend.<app>"` to the local section of `INSTALLED_APPS`, after the
  existing local apps.
- Expose API routes through a dedicated router registered in
  `config/api_router.py` (only once views exist; do not scaffold empty urls).

## Step 5 — Run the checks

From the directory holding `manage.py`, with the project's python available:

    python3 <skill-dir>/checks/run_checks.py --project .

Two runners cover the ground: this skill's runner reports three groups —
static (apps.py AppConfig pattern, `models/__init__.py` `__all__` mirroring
the concrete models, no free functions in services/ with `core` excepted,
app dotted path in a settings module), ruff (skill lint config over apps.py,
admin.py, choices.py, services/*.py), runtime (admin registration, lazy
AppConfig verbose_name, no missing migrations); the `django-models` runner
audits everything inside the models. Run both:

    python3 <skills-dir>/django-models/checks/run_checks.py --project .

- The checks assume settings modules under `config/` (the house layout);
  projects laying settings out elsewhere get an INSTALLED_APPS "not
  registered" result.
- Fix every violation, or add a motivated exception (`--allow
  "app_label: reason"`, or an entry in `checks/allowlist.toml`) for
  third-party-owned surfaces. Unmatched allowlist entries are reported as
  stale.
- Docker-only projects: run the runtime group inside the container —
  `docker compose exec -T web python - --project /app <
  <skill-dir>/checks/check_apps.py` (adjust the service and path); the
  static and ruff groups run locally.
- A missing `models/` package on a pre-existing app is reported as a note
  (imports-only move, no migration needed), not a violation.
