#!/usr/bin/env python3
"""Runtime view-convention checks for the django-views skill.

Bootstraps the host project's Django (no database access), imports each
local app's ``views`` module, and verifies the invariants an AST scan
cannot see:

- every ViewSet class in a module that imports the project's
  ``BaseGenericViewSet`` configures ``serializer_class`` (or overrides
  ``get_serializer_class``) and ``queryset`` (or overrides
  ``get_queryset``).

Modules that define ``BaseGenericViewSet`` (the core kit) are exempt: the
base class itself cannot satisfy the contract it hands out. Plain
``APIView`` classes and third-party viewsets in modules that do not import
the house base stay out of scope.

Genuine exceptions belong in ``allowlist.toml`` next to this script or in
``--allow target:reason`` flags: every entry carries a reason, unmatched
entries are reported as stale.

Usage (inside the project's environment, e.g. its venv or container):

    python check_views.py --project /path/to/project

In a container without the skill mounted, pipe the script through stdin
(the allowlist then falls back to ``--allow`` flags only):

    python - --project /app < check_views.py

Exit code is 0 when clean, 1 when violations remain.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import os
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RULE_SERIALIZER = "serializer-config"
RULE_QUERYSET = "queryset-config"

VENV_PATH_PARTS = frozenset({".venv", "venv", "site-packages", "dist-packages"})

MANAGE_PY_SETTINGS_RE = re.compile(
    r"""DJANGO_SETTINGS_MODULE["']\s*,\s*["'](?P<module>[\w.]+)"""
)
# Variant: `settings_module = "config.settings.local"` picked up later by
# `os.environ.setdefault("DJANGO_SETTINGS_MODULE", settings_module)`.
MANAGE_PY_SETTINGS_VAR_RE = re.compile(
    r"""settings_module\s*=\s*["'](?P<module>[\w.]+)["']"""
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
        description="Runtime view-convention checks (Django introspection).",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=Path.cwd(),
        help="Host project root, the directory holding manage.py.",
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
        text = manage_py.read_text(encoding="utf-8")
        match = MANAGE_PY_SETTINGS_RE.search(text) or MANAGE_PY_SETTINGS_VAR_RE.search(
            text,
        )
        if match:
            return match.group("module")
    return None


def iter_project_apps(project: Path):
    """Yield app configs whose path lives under the project root.

    Apps resolved outside the root (site-packages, vendored code) are
    third-party by construction and stay out of the audit. Apps inside the
    project's virtualenv are third-party too and skipped as well.
    """
    from django.apps import apps

    root = project.resolve()
    for app_config in apps.get_app_configs():
        app_path = Path(app_config.path).resolve()
        if app_path != root and root not in app_path.parents:
            continue
        if VENV_PATH_PARTS.intersection(app_path.relative_to(root).parts):
            continue
        yield app_config


def iter_view_modules(app_config: Any):
    """Yield the app's views module or every submodule of its views package."""
    module_name = f"{app_config.name}.views"
    if importlib.util.find_spec(module_name) is None:
        return
    module = importlib.import_module(module_name)
    yield module
    paths = getattr(module, "__path__", None)
    if not paths:
        return
    import pkgutil

    for info in pkgutil.iter_modules(paths):
        sub_name = f"{module_name}.{info.name}"
        yield importlib.import_module(sub_name)


def iter_viewset_classes(module: Any):
    """Yield ViewSet classes defined in the module itself (not imported)."""
    from rest_framework import viewsets as drf_viewsets

    base = getattr(module, "BaseGenericViewSet", None)
    if base is None or getattr(base, "__module__", None) == module.__name__:
        # The module does not use the house base, or defines it (core kit):
        # both stay out of scope for the configuration checks.
        return
    for value in vars(module).values():
        if not isinstance(value, type):
            continue
        if value.__module__ != module.__name__:
            continue
        # ViewSet, GenericViewSet and ModelViewSet all derive from
        # ViewSetMixin; GenericViewSet does not derive from ViewSet.
        if not issubclass(value, drf_viewsets.ViewSetMixin):
            continue
        yield value


def check_viewset(app_label: str, cls: type) -> list[Violation]:
    """Verify a viewset configures its serializer and its queryset."""
    target = f"{app_label}.{cls.__name__}"
    violations: list[Violation] = []

    has_serializer = (
        getattr(cls, "serializer_class", None) is not None
        or "get_serializer_class" in vars(cls)
    )
    if not has_serializer:
        violations.append(
            Violation(
                RULE_SERIALIZER,
                target,
                "does not configure serializer_class or get_serializer_class",
            ),
        )

    has_queryset = (
        getattr(cls, "queryset", None) is not None
        or "get_queryset" in vars(cls)
    )
    if not has_queryset:
        violations.append(
            Violation(
                RULE_QUERYSET,
                target,
                "does not configure queryset or get_queryset",
            ),
        )

    return violations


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
        # stdin execution (python - < check_views.py, e.g. docker exec)
        # has no __file__: the allowlist falls back to --allow flags only.
        allowlist_flag = Path(__file__).with_name("allowlist.toml")
    allowlist = load_allowlist(allowlist_flag, args.allow)

    violations: list[Violation] = []
    viewset_count = 0
    app_labels: set[str] = set()
    for app_config in iter_project_apps(project):
        modules = list(iter_view_modules(app_config))
        if not modules:
            continue
        app_labels.add(app_config.label)
        for module in modules:
            for cls in iter_viewset_classes(module):
                viewset_count += 1
                violations.extend(check_viewset(app_config.label, cls))

    allowed: list[tuple[Violation, AllowlistEntry]] = []
    reported: list[Violation] = []
    for violation in violations:
        entry = allowlist.matches(violation.rule, violation.target)
        if entry is None:
            reported.append(violation)
        else:
            allowed.append((violation, entry))

    print(f"django-views runtime checks — {project} (settings: {settings})")
    for violation, entry in allowed:
        print(f"  allowed   {violation.target} [{violation.rule}] {entry.reason}")
    for violation in reported:
        print(f"  VIOLATION {violation.target} [{violation.rule}] {violation.message}")
    for entry in allowlist.unused():
        print(f"  STALE     {entry.target} ({entry.reason})")
    print(
        f"checked {viewset_count} viewset(s) in {len(app_labels)} app(s): "
        f"{len(reported)} violation(s), {len(allowed)} allowed, "
        f"{len(allowlist.unused())} stale allowlist entry(ies)"
    )
    return 1 if reported else 0


if __name__ == "__main__":
    sys.exit(main())
