---
name: django-testing
description: Write Django tests the house way (pytest with <app>/tests/ modules named for the behaviour, factory_boy factories and conftest fixtures, integration-first pyramid, mocked external infrastructure, behaviour assertions never API-surface snapshots) and verify them with the skill's self-contained checks. Use when writing or reviewing tests, adding coverage for a feature, or auditing a test suite. For the conventions of the code under test use the django-services, django-serializers, django-views, and django-models skills.
---

# Django testing

Tests pin behaviour, not implementation. The mechanical rules are
enforced by this skill's checks (`checks/`, run in Step 5); this file
carries the judgement calls the checks cannot see.

## Step 1 — Read the environment first

- Open the pytest config (`pyproject.toml`:
  `[tool.pytest.ini_options]` — `--ds=<settings.test> --reuse-db
  --import-mode=importlib`) and the `conftest.py` chain (project root,
  app level).
- Open the closest existing tests (`users/tests/` in st-orchestrator,
  `documents/tests/` in genesys-STILO) and imitate their shape: module
  naming, client fixtures, assertion style.
- Find the factories (factory_boy) and the fixtures they replace.
- Note how the project runs tools (venv, uv, mise, docker compose) —
  Step 5 needs it.

Completion: you can name the pytest settings module, the reference test
module, the factories module, and the tool command.

## Step 2 — Place the file

    <app>/
      tests/
        __init__.py
        conftest.py        # fixtures shared by the app's tests
        factories.py       # one factory per model under test
        base.py            # shared test-case bases, when they earn it
        test_<behaviour>.py  # test_services, test_<resource>_api, ...

- One module per area under test; module names describe the behaviour
  (`test_documents_renewal.py`), not the class they poke
  (`test_models.py` only for genuine model-level tests: constraints,
  `__str__`, properties).
- Project-root `tests/` is for tooling and settings, not domain logic.

## Step 3 — Write the test (the judgement calls)

- Assert **behaviour and invariants**: the observable outcome (status
  codes, state changes, returned representations). The API surface
  (routes, serializer field lists, exported names) is the code's own
  contract — never snapshot it in a test: a test that repeats the
  advertised surface makes every legitimate addition a test edit.
- Pyramid, integration-first: start from integration tests on services
  and API (`pytest.mark.django_db`, DRF `APIClient`) — the fastest
  meaningful coverage — then unit tests for intricate logic, and only
  the critical user journeys as functional tests. Roughly 60% unit,
  30% integration, 10% functional; never a single-flavour suite.
- Objects come from **factories** (`factory_boy`, one factory per
  model, reusable) and `conftest.py` fixtures with the right scope —
  not hand-built dicts repeated per test.
- External infrastructure is mocked or stubbed: third-party APIs
  (`responses`/`respx`), email (locmem/`mocker`), celery (eager or
  `mocker`), clock (`freezegun`). No real network, no waiting.
- Every test is independent: no ordering, no shared mutable state.
- Cover the edges of domain logic: happy path, blank/null, unexpected
  formats, the error paths with their expected codes; permission rules
  get a matrix parametrized over the role choices (`user_type`), not a
  copy-paste per role.
- Deterministic dates: `freezegun`/`timezone.now` overrides, never
  relative-to-midnight arithmetic in assertions.

## Step 4 — Respect the boundary

- Tests import the public entry points (services, selectors, urls) —
  not private helpers; a test reaching into `_private` is a design
  smell to raise, not to suppress.
- A new feature without its tests is incomplete; a bug fix lands with
  the regression test that pins it.
- Coverage chases meaningful execution, not a percentage: an untested
  service is a gap, a trivial `__str__` test is noise.

## Step 5 — Run the checks

From the directory holding `manage.py`, with the project's python
available:

    python3 <skill-dir>/checks/run_checks.py --project .

`<skill-dir>` is this skill's base directory. Three groups: static (AST
over the test files: no `time.sleep`, no real HTTP calls, no empty test
modules), ruff (docstring style, unused imports), runtime
(`check_testing.py`: pytest configured in `pyproject.toml` and
importable in the project environment).

Then run the suite itself (the runner never executes tests):

    pytest
    docker compose -f docker-compose.local.yml run --rm django pytest

- Fix every violation. Genuine exceptions (a vendored test harness)
  go through `--allow "app.tests.test_x: reason"` or an entry in
  `checks/allowlist.toml`; unmatched entries are reported as stale.
- The runner bootstrap (settings detection from `manage.py`, allowlist
  and violation machinery) is duplicated across the house skills by
  design (each must run standalone, also piped through stdin in docker):
  when fixing it in one skill, apply the same fix to `django-views`,
  `django-models`, `django-app`, `django-serializers`,
  `django-services`, `django-selectors`, `django-filters`, and
  `django-permissions`.
- Docker-only projects: run the runtime group and the suite inside the
  container; the static and ruff groups run locally.
