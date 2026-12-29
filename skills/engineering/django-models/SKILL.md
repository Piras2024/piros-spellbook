---
name: django-models
description: Write, edit, or scaffold Django models following the house convention (models/ package, one file per model, declarative thin models, logic in services), and verify them with the skill's self-contained checks. Use when creating a model or app, adding fields or constraints, folding a models.py into a models/ package, or reviewing model style.
---

# Django models

Write models that stay **thin**: fields, state, and invariants live on the
model; behaviour lives in service classes. The mechanical rules are
enforced by this skill's checks (`checks/`, run in Step 5); this file
carries the judgement calls the checks cannot see.

## Step 1 — Read the environment first

- Find the project's shared abstract bases (`TimeStampedModel`,
  `UserStampedModel` or the project's equivalents) and extend them; never
  redeclare timestamps.
- Open the closest existing model and imitate its shape: import paths,
  docstring style, how `verbose_name` and `help_text` are written.
- Put choices in `choices.py` as `TextChoices`/`IntegerChoices`; create
  the module when the project lacks one.
- Note how the project runs tools (justfile, README, uv/poetry/docker)
  and which python has Django installed — Step 5 needs it.

Completion: you can name the base class, the choices module, the
reference model, and the tool command.

## Step 2 — Place the file

    <app>/
      models/
        __init__.py     # re-exports every model, with __all__
        <model>.py      # one file per model
      choices.py
      services/

- Folding an existing `models.py` into `models/` is imports-only: same
  app label, same model names, no migration.
- One model per file; tightly coupled small models (through tables) may
  share the owner's file.
- Sibling models import each other through their module
  (`from <proj>.<app>.models.<model> import ...`), keeping the package
  `__init__` free of import cycles.

## Step 3 — Write the model (the judgement calls)

Fields:

- `verbose_name` first positional argument, wrapped in
  `gettext_lazy as _`.
- `help_text` on every field: what the field is for the operator, in
  operator language. The check only sees presence — you own the quality.
- `editable=False` for backend-managed state (counters, ordering
  positions, sync refs): the services write it, the admin shows it
  read-only. Which state is backend-managed is a domain decision.
- `db_index` only where a real query path needs it (list ordering,
  filters).

Meta:

- `ordering` matches the primary list order.
- `UniqueConstraint`/`CheckConstraint` with explicit name
  `<app>_<model>_<rule>`.
- Conditional uniqueness via `condition=`; fold NULL keys with `Coalesce`
  when the uniqueness domain requires it (PostgreSQL treats NULLs as
  distinct).

Class:

- Module docstring: one line naming the model and its role.
- Class docstring: the domain story — what the row represents, its
  lifecycle, which service writes it, what deleting a related row does.
  Google style, first line imperative.
- Type hints on `__str__` and every method.

## Step 4 — Respect the boundary

- Behaviour goes in service classes (`run()`) in `<app>/services/`; the
  model keeps simple properties and `clean()` at most.
- Override `save()` only for mechanical invariants (deriving a display
  name, keeping `updated_at` inside `update_fields`).
- Append-only rows (audit, logs) expose creation through their service
  only.

## Step 5 — Run the checks

From the project root, with the project's python available:

    python3 <skill-dir>/checks/run_checks.py --project .

`<skill-dir>` is this skill's base directory. The runner is
self-contained and writes nothing into the project (ruff runs with
`--no-cache`): static AST checks, ruff with this skill's config (DJ012
body order, DJ001 nullable strings, DJ008 missing `__str__`), and Django
introspection (ordering, named constraints, lazy `verbose_name`,
`help_text`, `__all__` re-exports). It auto-detects venv/uv and the
settings module; genuine exceptions go through the allowlist, never
inline suppressions.

- Fix every violation, or add a motivated allowlist entry
  (`--allow "app.Model: reason"`) for third-party-owned surfaces.
- Docker-only projects: run the runtime group inside the container —
  `docker compose exec -T web python - --project /app < <skill-dir>/checks/check_models.py`
  (adjust the service and path); the static and ruff groups run locally.
