#!/usr/bin/env python3
"""Runtime model-convention checks for the django-models skill.

Bootstraps the host project's Django (no database access), walks the app
registry of the apps living under the project root, and verifies the
declarative invariants an AST scan cannot see:

- ``__str__`` defined on every model, not inherited from ``models.Model``;
- non-empty ``Meta.ordering``;
- ``Meta.verbose_name``/``verbose_name_plural`` translated (lazy);
- every constraint carries an explicit name prefixed with the app label;
- every field (concrete and m2m, except auto-created and primary keys)
  has a lazy ``verbose_name`` and a non-empty ``help_text``;
- the ``models`` package re-exports every registered model via ``__all__``.

Proxy and unmanaged (``managed=False``) models are skipped: proxies
duplicate their concrete model, unmanaged rows are read projections.

Genuine exceptions (third-party bases, read projections) belong in
``allowlist.toml`` next to this script or in ``--allow target:reason``
flags: every entry carries a reason, unmatched entries are reported as
stale.

Usage (inside the project's environment, e.g. its venv or container):

    python check_models.py --project /path/to/project

In a container without the skill mounted, pipe the script through
stdin (the allowlist then falls back to ``--allow`` flags only):

    python - --project /app < check_models.py

Exit code is 0 when clean, 1 when violations remain.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RULE_STR = "str"
RULE_ORDERING = "ordering"
RULE_VERBOSE = "verbose-name"
RULE_CONSTRAINT = "constraint-name"
RULE_HELP = "help-text"
RULE_REEXPORT = "reexport"

VENV_PATH_PARTS = frozenset({".venv", "venv", "site-packages", "dist-packages"})

MANAGE_PY_SETTINGS_RE = re.compile(
    r"""DJANGO_SETTINGS_MODULE["']\s*,\s*["'](?P<module>[\w.]+)"""
)


@dataclass(frozen=True)
class Violation:
    rule: str
    target: str
    message: str


@dataclass(frozen=True)
class AllowlistEntry:
    target: str
    reason: str
    rules: frozenset[str]


class Allowlist:
    """Motivated exceptions, matched by prefix against violation targets."""

    def __init__(self, entries: list[AllowlistEntry]) -> None:
        self._entries = entries
        self._used: set[int] = set()

    def matches(self, rule: str, target: str) -> AllowlistEntry | None:
        for index, entry in enumerate(self._entries):
            covered = "*" in entry.rules or rule in entry.rules
            prefix = f"{entry.target}."
            if covered and (target == entry.target or target.startswith(prefix)):
                self._used.add(index)
                return entry
        return None

    def unused(self) -> list[AllowlistEntry]:
        return [
            entry
            for index, entry in enumerate(self._entries)
            if index not in self._used
        ]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Runtime model-convention checks (Django introspection).",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=Path.cwd(),
        help="Host project root (default: current directory).",
    )
    parser.add_argument(
        "--settings",
        help="DJANGO_SETTINGS_MODULE (default: env, then manage.py).",
    )
    parser.add_argument(
        "--allowlist",
        type=Path,
        default=None,
        help="Allowlist file (default: allowlist.toml next to this script).",
    )
    parser.add_argument(
        "--allow",
        action="append",
        default=[],
        metavar="TARGET:REASON",
        help="One-off exception, repeatable.",
    )
    return parser.parse_args(argv)


def load_allowlist(
    path: Path | None,
    cli_allows: list[str],
) -> Allowlist:
    """Merge the file allowlist with one-off ``--allow`` entries."""
    entries: list[AllowlistEntry] = []
    if path is not None and path.exists():
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        for raw in data.get("exception", []):
            entries.append(
                AllowlistEntry(
                    target=raw["target"].strip(),
                    reason=raw["reason"].strip(),
                    rules=frozenset(raw.get("rules", ["*"])),
                ),
            )
    for raw in cli_allows:
        target, separator, reason = raw.partition(":")
        if not target.strip() or not separator or not reason.strip():
            sys.exit(f"--allow expects TARGET:REASON, got: {raw!r}")
        entries.append(
            AllowlistEntry(
                target=target.strip(),
                reason=reason.strip(),
                rules=frozenset({"*"}),
            ),
        )
    return Allowlist(entries)


def find_settings(project: Path) -> str | None:
    """Read the settings module from the env, then from ``manage.py``."""
    from_env = os.environ.get("DJANGO_SETTINGS_MODULE")
    if from_env:
        return from_env
    manage_py = project / "manage.py"
    if manage_py.exists():
        match = MANAGE_PY_SETTINGS_RE.search(manage_py.read_text(encoding="utf-8"))
        if match:
            return match.group("module")
    return None


def iter_project_models(project: Path) -> Iterator[tuple[Any, Any]]:
    """Yield (app_config, model) for models living under the project root.

    Apps resolved outside the root (site-packages, vendored code) are
    third-party by construction and stay out of the audit. Apps inside the
    project's virtualenv (``.venv``/``venv``/``site-packages``) are
    third-party by construction and skipped too.
    """
    from django.apps import apps

    root = project.resolve()
    for app_config in apps.get_app_configs():
        app_path = Path(app_config.path).resolve()
        if app_path != root and root not in app_path.parents:
            continue
        if VENV_PATH_PARTS.intersection(app_path.relative_to(root).parts):
            continue
        for model in app_config.get_models():
            if model._meta.proxy or not model._meta.managed:
                continue
            yield app_config, model


def check_model(app_config: Any, model: Any) -> list[Violation]:
    """Verify the per-model declarative invariants."""
    from django.db.models import Model
    from django.utils.functional import Promise

    target = f"{app_config.label}.{model.__name__}"
    violations: list[Violation] = []

    # ``model`` is a class: attribute access resolves through its own MRO
    # (mixins providing __str__ count as defined; metaclass excluded).
    if model.__str__ is Model.__str__:
        violations.append(
            Violation(RULE_STR, target, "__str__ inherited from models.Model"),
        )

    if not model._meta.ordering:
        violations.append(Violation(RULE_ORDERING, target, "Meta.ordering is empty"))

    for meta_attr in ("verbose_name", "verbose_name_plural"):
        value = getattr(model._meta, meta_attr)
        if not isinstance(value, Promise):
            violations.append(
                Violation(
                    RULE_VERBOSE,
                    f"{target}.{meta_attr}",
                    f"{meta_attr} is auto-generated, wrap it in gettext_lazy",
                ),
            )

    prefix = f"{app_config.label}_"
    for constraint in model._meta.constraints:
        if not constraint.name:
            violations.append(
                Violation(
                    RULE_CONSTRAINT,
                    f"{target}.{type(constraint).__name__}",
                    "constraint without an explicit name",
                ),
            )
        elif not constraint.name.startswith(prefix):
            violations.append(
                Violation(
                    RULE_CONSTRAINT,
                    f"{target}.{constraint.name}",
                    f"constraint name should start with {prefix!r}",
                ),
            )

    for field_obj in (*model._meta.fields, *model._meta.many_to_many):
        if field_obj.auto_created or field_obj.primary_key:
            continue
        field_target = f"{target}.{field_obj.name}"
        if not isinstance(field_obj.verbose_name, Promise):
            violations.append(
                Violation(
                    RULE_VERBOSE,
                    field_target,
                    "verbose_name is auto-generated, wrap it in gettext_lazy",
                ),
            )
        if not field_obj.help_text:
            violations.append(
                Violation(RULE_HELP, field_target, "help_text is empty"),
            )

    return violations


def check_reexport(app_config: Any) -> list[Violation]:
    """Verify the models package re-exports every registered model."""
    models_module = app_config.models_module
    if models_module is None or not hasattr(models_module, "__path__"):
        return []  # plain models.py: the static layout check owns it

    exported = set(getattr(models_module, "__all__", ()))
    registered = {model.__name__ for model in app_config.get_models()}
    if exported == registered:
        return []

    parts = []
    if missing := sorted(registered - exported):
        parts.append(f"missing from __all__: {', '.join(missing)}")
    if extra := sorted(exported - registered):
        parts.append(f"in __all__ but not registered: {', '.join(extra)}")
    return [Violation(RULE_REEXPORT, app_config.label, "; ".join(parts))]


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    project = args.project.resolve()
    if not project.is_dir():
        sys.exit(f"project path does not exist: {project}")

    settings = args.settings or find_settings(project)
    if not settings:
        sys.exit(
            "no DJANGO_SETTINGS_MODULE: pass --settings or run with the "
            "project environment loaded",
        )

    sys.path.insert(0, str(project))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", settings)

    try:
        import django

        django.setup()
    except Exception as exc:  # noqa: BLE001 — report, no traceback dump
        sys.exit(
            f"django.setup() failed with {settings}:\n{exc}\n"
            "(run inside the project's environment with its env loaded)"
        )

    allowlist_flag = args.allowlist
    if allowlist_flag is None and "__file__" in globals():
        # stdin execution (python - < check_models.py, e.g. docker exec)
        # has no __file__: the allowlist falls back to --allow flags only.
        allowlist_flag = Path(__file__).with_name("allowlist.toml")
    allowlist = load_allowlist(allowlist_flag, args.allow)

    from django.apps import apps as django_apps

    violations: list[Violation] = []
    model_count = 0
    app_labels: set[str] = set()
    for app_config, model in iter_project_models(project):
        model_count += 1
        app_labels.add(app_config.label)
        violations.extend(check_model(app_config, model))
    for label in sorted(app_labels):
        violations.extend(check_reexport(django_apps.get_app_config(label)))

    allowed: list[tuple[Violation, AllowlistEntry]] = []
    reported: list[Violation] = []
    for violation in violations:
        entry = allowlist.matches(violation.rule, violation.target)
        if entry is None:
            reported.append(violation)
        else:
            allowed.append((violation, entry))

    print(f"django-models runtime checks — {project} (settings: {settings})")
    for violation, entry in allowed:
        print(f"  allowed   {violation.target} [{violation.rule}] {entry.reason}")
    for violation in reported:
        print(f"  VIOLATION {violation.target} [{violation.rule}] {violation.message}")
    for entry in allowlist.unused():
        print(f"  STALE     {entry.target} ({entry.reason})")
    print(
        f"checked {model_count} model(s) in {len(app_labels)} app(s): "
        f"{len(reported)} violation(s), {len(allowed)} allowed, "
        f"{len(allowlist.unused())} stale allowlist entry(ies)"
    )
    return 1 if reported else 0


if __name__ == "__main__":
    sys.exit(main())
