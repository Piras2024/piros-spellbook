#!/usr/bin/env python3
"""Runtime app-convention checks for the django-app skill.

Bootstraps the host project's Django (no database access), walks the app
registry of the apps living under the project root, and verifies the
invariants an AST scan cannot see:

- every concrete model is registered in the admin;
- the AppConfig ``verbose_name`` is translated (lazy proxy);
- no model changes are missing from migrations (``makemigrations --check``).

Proxy and unmanaged (``managed=False``) models are skipped: proxies
duplicate their concrete model, unmanaged rows are read projections.

Genuine exceptions (API-only apps, plugin-owned admins) belong in
``allowlist.toml`` next to this script or in ``--allow target:reason``
flags: every entry carries a reason, unmatched entries are reported as
stale.

Usage (inside the project's environment, e.g. its venv or container):

    python check_apps.py --project /path/to/project

In a container without the skill mounted, pipe the script through stdin
(the allowlist then falls back to ``--allow`` flags only):

    python - --project /app < check_apps.py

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

RULE_ADMIN = "admin"
RULE_APP_VERBOSE = "app-verbose"
RULE_MIGRATIONS = "migrations"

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
        description="Runtime app-convention checks (Django introspection).",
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
        match = MANAGE_PY_SETTINGS_RE.search(manage_py.read_text(encoding="utf-8"))
        if match:
            return match.group("module")
    return None


def iter_project_apps(project: Path) -> Iterator[Any]:
    """Yield app configs whose path lives under the project root.

    Apps resolved outside the root (site-packages, vendored code) are
    third-party by construction and stay out of the audit. Apps inside the
    project's virtualenv (``.venv``/``venv``/``site-packages``) are
    third-party too and skipped as well.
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


def iter_concrete_models(app_config: Any) -> Iterator[Any]:
    """Yield the app's concrete models (proxies and unmanaged excluded)."""
    for model in app_config.get_models():
        if model._meta.proxy or not model._meta.managed:
            continue
        yield model


def check_admin(app_config: Any) -> list[Violation]:
    """Require every concrete model to be registered in the admin.

    Skipped by the caller when ``django.contrib.admin`` is not installed:
    once installed, ``admin.site.is_registered`` is a plain registry check.
    """
    from django.contrib import admin

    violations: list[Violation] = []
    for model in iter_concrete_models(app_config):
        if not admin.site.is_registered(model):
            violations.append(
                Violation(
                    RULE_ADMIN,
                    f"{app_config.label}.{model.__name__}",
                    "model is not registered in the admin",
                ),
            )
    return violations


def check_app_verbose(app_config: Any) -> list[Violation]:
    """Require the AppConfig verbose_name to be a lazy (translated) proxy."""
    from django.utils.functional import Promise

    if not isinstance(app_config.verbose_name, Promise):
        return [
            Violation(
                RULE_APP_VERBOSE,
                app_config.label,
                "verbose_name is a plain string, wrap it in gettext_lazy",
            ),
        ]
    return []


def check_migrations(app_config: Any) -> list[Violation]:
    """No pending model changes: ``makemigrations --check`` must pass."""
    from django.core.management import call_command

    try:
        call_command(
            "makemigrations",
            app_config.label,
            "--check",
            "--dry-run",
            "--verbosity",
            "0",
        )
    except SystemExit as exc:  # --check exits 1 when changes are pending
        if exc.code in (0, None):
            return []
        return [
            Violation(
                RULE_MIGRATIONS,
                app_config.label,
                "model changes are not reflected in migrations "
                "(run makemigrations and commit the files)",
            ),
        ]
    except Exception as exc:  # noqa: BLE001 — report, no traceback dump
        return [
            Violation(
                RULE_MIGRATIONS,
                app_config.label,
                f"makemigrations --check failed: {exc}",
            ),
        ]
    return []


def _admin_installed() -> bool:
    from django.apps import apps as django_apps

    return django_apps.is_installed("django.contrib.admin")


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
        # stdin execution (python - < check_apps.py, e.g. docker exec)
        # has no __file__: the allowlist falls back to --allow flags only.
        allowlist_flag = Path(__file__).with_name("allowlist.toml")
    allowlist = load_allowlist(allowlist_flag, args.allow)

    violations: list[Violation] = []
    app_labels: set[str] = set()
    model_count = 0
    admin_installed = _admin_installed()
    for app_config in iter_project_apps(project):
        app_labels.add(app_config.label)
        model_count += sum(1 for _ in iter_concrete_models(app_config))
        if admin_installed:
            violations.extend(check_admin(app_config))
        violations.extend(check_app_verbose(app_config))
        violations.extend(check_migrations(app_config))

    allowed: list[tuple[Violation, AllowlistEntry]] = []
    reported: list[Violation] = []
    for violation in violations:
        entry = allowlist.matches(violation.rule, violation.target)
        if entry is None:
            reported.append(violation)
        else:
            allowed.append((violation, entry))

    print(f"django-app runtime checks — {project} (settings: {settings})")
    if not admin_installed:
        print("  NOTE      admin skipped: django.contrib.admin is not installed")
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
