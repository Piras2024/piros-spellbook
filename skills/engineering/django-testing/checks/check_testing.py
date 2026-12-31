#!/usr/bin/env python3
"""Runtime testing-environment checks for the django-testing skill.

Verifies the host project can actually run its suite, without running
it (the suite belongs to the project's tooling):

- ``pyproject.toml`` carries a ``[tool.pytest.ini_options]`` section
  with a Django settings module (``--ds``/``DJANGO_SETTINGS_MODULE``);
- ``pytest`` (and ``pytest-django``) are importable in the detected
  environment (venv/uv auto-detected, ``--python`` to force).

Projects running the suite only inside a container: run this script
there (``docker compose exec -T web python - --project /app <
check_testing.py``) — the check needs no database.

Genuine exceptions belong in ``allowlist.toml`` next to this script or
in ``--allow target:reason`` flags: every entry carries a reason,
unmatched entries are reported as stale.

Usage (inside the project's environment, e.g. its venv or container):

    python check_testing.py --project /path/to/project

Exit code is 0 when clean, 1 when violations remain.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

RULE_PYTEST_CONFIG = "pytest-config"
RULE_PYTEST_INSTALLED = "pytest-installed"

VENV_PATH_PARTS = frozenset({".venv", "venv", "site-packages", "dist-packages"})

MANAGE_PY_SETTINGS_RE = re.compile(
    r"""DJANGO_SETTINGS_MODULE["']\s*,\s*["'](?P<module>[\w.]+)"""
)
MANAGE_PY_SETTINGS_VAR_RE = re.compile(
    r"""settings_module\s*=\s*["'](?P<module>[\w.]+)["']"""
)
PYTEST_SETTINGS_RE = re.compile(r"--ds[=\s]+([\w.]+)|DJANGO_SETTINGS_MODULE=([\w.]+)")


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
        description="Runtime testing-environment checks (pytest configuration).",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=Path.cwd(),
        help="Host project root, the directory holding manage.py.",
    )
    parser.add_argument(
        "--python",
        help="Python interpreter with the project's Django installed "
        "(default: project .venv, then uv, then this interpreter).",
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


def pytest_configured(project: Path) -> tuple[bool, str]:
    """True when pyproject configures pytest with a settings module."""
    pyproject = project / "pyproject.toml"
    if not pyproject.exists():
        return False, "no pyproject.toml at the project root"
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        return False, f"pyproject.toml does not parse: {exc}"
    options = data.get("tool", {}).get("pytest", {}).get("ini_options")
    if not options:
        return False, "pyproject.toml has no [tool.pytest.ini_options] section"
    flattened = " ".join(str(value) for value in options.values())
    if not PYTEST_SETTINGS_RE.search(flattened) and not find_settings(project):
        return False, (
            "pytest options carry no --ds/DJANGO_SETTINGS_MODULE and the "
            "environment sets none"
        )
    return True, ""


def module_available(environment: list[str], module: str) -> bool:
    probe = subprocess.run(
        [*environment, "-c", f"import {module}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return probe.returncode == 0


def resolve_environment(project: Path, flag: str | None) -> list[str] | None:
    """Find a python able to import the project's Django."""
    candidates: list[list[str]] = []
    if flag:
        candidates.append([flag])
    venv_python = project / ".venv" / "bin" / "python"
    if venv_python.exists():
        candidates.append([str(venv_python)])
    from shutil import which

    uv = which("uv")
    if uv:
        candidates.append([uv, "run", "python"])
    candidates.append([sys.executable])
    for candidate in candidates:
        probe = subprocess.run(
            [*candidate, "-c", "import django"],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0:
            return candidate
    return None


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    project = args.project.resolve()
    if not project.is_dir():
        sys.exit(f"project path does not exist: {project}")

    settings = args.settings or find_settings(project)

    violations: list[Violation] = []
    configured, why = pytest_configured(project)
    if not configured:
        violations.append(
            Violation(
                RULE_PYTEST_CONFIG,
                "pyproject.toml",
                why,
            ),
        )

    environment = resolve_environment(project, args.python)
    if environment is None:
        violations.append(
            Violation(
                RULE_PYTEST_INSTALLED,
                "environment",
                "no python environment with Django found — run inside the "
                "project's container/venv",
            ),
        )
    else:
        for module in ("pytest", "pytest_django"):
            if not module_available(environment, module):
                violations.append(
                    Violation(
                        RULE_PYTEST_INSTALLED,
                        module,
                        f"{module} is not importable in the detected environment",
                    ),
                )

    allowlist_flag = args.allowlist
    if allowlist_flag is None and "__file__" in globals():
        allowlist_flag = Path(__file__).with_name("allowlist.toml")
    allowlist = load_allowlist(allowlist_flag, args.allow)

    allowed: list[tuple[Violation, AllowlistEntry]] = []
    reported: list[Violation] = []
    for violation in violations:
        entry = allowlist.matches(violation.rule, violation.target)
        if entry is None:
            reported.append(violation)
        else:
            allowed.append((violation, entry))

    resolved = settings or "(none found)"
    print(f"django-testing runtime checks — {project} (settings: {resolved})")
    for violation, entry in allowed:
        print(f"  allowed   {violation.target} [{violation.rule}] {entry.reason}")
    for violation in reported:
        print(f"  VIOLATION {violation.target} [{violation.rule}] {violation.message}")
    for entry in allowlist.unused():
        print(f"  STALE     {entry.target} ({entry.reason})")
    print(
        "checked pytest configuration and environment: "
        f"{len(reported)} violation(s), {len(allowed)} allowed, "
        f"{len(allowlist.unused())} stale allowlist entry(ies)"
    )
    print(
        "note: the runner never executes the suite — run it with the "
        "project's tooling (pytest, or docker compose run django pytest)"
    )
    return 1 if reported else 0


if __name__ == "__main__":
    sys.exit(main())
