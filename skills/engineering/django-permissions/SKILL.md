---
name: django-permissions
description: Write DRF permission classes the house way (BaseUserPermission subclasses on user_type with parent_permissions chains, check_permission not has_permission, user-facing translated messages, object-level scoping in has_object_permission) and verify them with the skill's self-contained checks. Use when creating or editing permissions.py or a permissions/ package, exposing role-scoped endpoints, or reviewing permission style. For the viewsets wiring them per action use the django-views skill.
---

# Django permissions

Permissions answer "who may call this" — read-only decisions taken on
every request. The mechanical rules are enforced by this skill's checks
(`checks/`, run in Step 5); this file carries the judgement calls the
checks cannot see.

## Step 1 — Read the environment first

- Open `users/permissions.py` (the reference): `BaseUserPermission`
  extends `permissions.IsAuthenticated` and runs a
  `parent_permissions` chain plus the subclass's `check_permission`;
  `HasModuleGroupPermission` scopes by module group (`self.group`).
- Open the app's `choices.py`: roles are `UserType`/`UserGroup` enum
  members — never bare strings.
- Note how viewsets consume permissions (`get_permission_classes()`
  per action — see the django-views skill).
- Note how the project runs tools (venv, uv, mise, docker) — Step 5
  needs it.

Completion: you can name the base class, the chain mechanism, the
reference permission module, and the tool command.

## Step 2 — Place the file

    <app>/
      permissions.py     # one module per app
      permissions/       # package once the single file stops being reviewable
        __init__.py
        <domain>.py

## Step 3 — Write the permission (the judgement calls)

- Role permissions subclass the project's `BaseUserPermission` and
  implement `check_permission(self, request, view) -> bool` — never
  override `has_permission` without calling `super()`: the base runs
  the authentication and the `parent_permissions` chain, and a blind
  override silently drops both (the checks flag it).
- Every concrete class sets a user-facing `message` (translated,
  `_("...")`): the 403 the API answers with.
- Composition, not explosion: an OR-chain is `parent_permissions`;
  a group check is a `HasModuleGroupPermission` subclass declaring
  `group = UserGroup.OPERATOR`. Do not spawn a class per role/phase
  combination — scope by object (below) or by action map in the view.
- Object-level scoping lives in `has_object_permission(self, request,
  view, obj)` (kobak lineage: `CanEditClientRelatedObjectIfNoOrders`)
  or in the visibility selector the viewset's `get_queryset()` uses.
  Category/phase rules ("RdG only on ADMISSIBILITY rules") are object
  scoping, not new permission classes.
- Pure decisions: permissions read `request.user` and `obj`, compare
  with the choices enums, and answer. No writes, no service calls (they
  run on every request), no queries that cannot afford an index.

## Step 4 — Respect the boundary

- No imports from `services`/`serializers`; model imports at the top of
  the module are fine in this house (keep them few — most checks need
  only the choices enums and the user fields).
- Third-party permission bases (`HasAPIKey`, dj-rest-auth) wrap into a
  house-named subclass instead of being referenced from viewsets.

## Step 5 — Run the checks

From the directory holding `manage.py`, with the project's python
available:

    python3 <skill-dir>/checks/run_checks.py --project .

`<skill-dir>` is this skill's base directory. Three groups: static (AST:
`has_permission` overrides call `super()`, no writes inside permission
modules), ruff (docstring style, unused imports), runtime
(`check_permissions.py`: every permissions module imports under the
project's Django, every permission class instantiates without
arguments — the way DRF builds them for a request). A user-facing
translated `message` is a prose requirement: the checks do not
guess whether a base sets it dynamically.

- Fix every violation. Genuine exceptions (third-party bases) go
  through `--allow "users.IsOperator: reason"` or an entry in
  `checks/allowlist.toml`; unmatched entries are reported as stale.
- The runner bootstrap (settings detection from `manage.py`, allowlist
  and violation machinery) is duplicated across the house skills by
  design (each must run standalone, also piped through stdin in docker):
  when fixing it in one skill, apply the same fix to `django-views`,
  `django-models`, `django-app`, `django-serializers`,
  `django-services`, `django-selectors`, `django-filters`, and
  `django-testing`.
- Docker-only projects: run the runtime group inside the container —
  `docker compose exec -T web python - --project /app <
  <skill-dir>/checks/check_permissions.py` (adjust the service and
  path); the static and ruff groups run locally.
