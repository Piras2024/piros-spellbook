---
name: django-views
description: Write DRF views the house way (BaseGenericViewSet with explicit mixins, per-action serializer and permission maps, behaviour in services, router in urls.py registered in api_router) and verify with self-contained checks. Use when creating or editing views.py or urls.py, exposing endpoints, or reviewing view style. For serializers use the django-serializers skill; for app scaffolding and INSTALLED_APPS use the django-app skill.
---

# Django views

Views orchestrate: validate input with a serializer, delegate behaviour to
a service, shape output with the read serializer. Business rules never
live here. The mechanical rules are enforced by this skill's checks
(`checks/`, run in Step 5); this file carries the judgement calls the
checks cannot see.

## Step 1 — Read the environment first

- Open `core/views.py`: `BaseGenericViewSet` carries per-action
  configuration, generated choices/dimension actions, export and timezone
  support, and `action_response`; every CRUD viewset extends it.
  `SingletonViewSet` serves solo models.
- Open `core/codes.py` and `core/utils/base.py`: non-object outcomes
  answer through `create_response(ResponseCodes...)`.
- `users/views.py` and `users/urls.py` are the reference pair;
  `config/api_router.py` aggregates the app routers.
- Note how the project runs tools (venv, uv, mise, docker) — Step 5
  needs it.

Completion: you can name the base class, the reference viewset, the
response helper, and the aggregator module.

## Step 2 — Shape the viewset (the judgement calls)

- List the mixins explicitly (`CreateModelMixin`, `UpdateModelMixin`,
  `RetrieveModelMixin`, `ListModelMixin`, `DestroyModelMixin`); the mixin
  list is the endpoint contract. Never a bare `ModelViewSet`.
- `queryset` ordered at class level; `get_queryset()` extends
  `super().get_queryset()` with `select_related`/`prefetch_related` and
  visibility scoping (a selector), never rebuilds the queryset from
  scratch.
- Per-action configuration through overrides: `get_serializer_class()`
  maps write serializers onto create/update/partial_update;
  `get_permission_classes()` maps permission classes from
  `<app>/permissions.py` (or the `users` permission hierarchy) onto
  actions. No class-level `permissions`/`serializers` dicts.
- List endpoints declare `filterset_class` (a `core` `BaseFilter`),
  `search_filter_class`, and `ordering_fields`.
- `@action` endpoints: validate with an input serializer, delegate to a
  service, return the read serializer or `create_response(ResponseCodes...)`.

## Step 3 — Keep behaviour in services

- `create`/`update` overrides: validate the write serializer, call the
  service, re-fetch through `self.get_queryset()`, answer with the read
  serializer (house pattern: `UserViewSet.create`).
- No manager writes in views (`objects.create/update/delete`): row
  lifecycle belongs to `<app>/services/`.
- Plain `APIView` is for non-CRUD flows only (auth-style endpoints), with
  the same orchestration rules.

## Step 4 — Wire the URLs

    <app>/urls.py:
      router = routers.DefaultRouter() if settings.DEBUG else routers.SimpleRouter()
      router.register("<models>", <Model>ViewSet)
      app_name = "<app>"

- Register the router in `config/api_router.py`
  (`router.registry.extend(<app>_router.registry)`); the `django-app`
  skill owns that step. The checks verify the wiring.

## Step 5 — Run the checks

From the directory holding `manage.py`, with the project's python
available:

    python3 <skill-dir>/checks/run_checks.py --project .

`<skill-dir>` is this skill's base directory. Three groups: static (AST:
no `ModelViewSet`, no class-level `permissions`/`serializers` dicts,
`get_queryset` extends super, no manager writes in views, router and
`app_name` present, aggregator registration), ruff (docstring style,
unused imports), runtime (`check_views.py`: every ViewSet configures
serializer and queryset and imports under the project's Django).

- Fix every violation. Genuine exceptions go through
  `--allow "app.ViewSet: reason"` or an entry in
  `checks/allowlist.toml`; unmatched entries are reported as stale.
- The runner bootstrap (settings detection from `manage.py`, allowlist
  and violation machinery) is duplicated across the house skills by
  design (each must run standalone, also piped through stdin in docker):
  when fixing it in one skill, apply the same fix to
  `django-serializers`, `django-models`, `django-app`,
  `django-services`, `django-selectors`, `django-filters`,
  `django-permissions`, and `django-testing`.
- Docker-only projects: run the runtime group inside the container —
  `docker compose exec -T web python - --project /app <
  <skill-dir>/checks/check_views.py` (adjust the service and path); the
  static and ruff groups run locally.
