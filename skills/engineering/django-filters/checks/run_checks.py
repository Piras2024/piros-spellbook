#!/usr/bin/env python3
"""Self-contained check runner for the django-filters skill.

Runs three groups against a host project and writes nothing into it
(ruff runs with ``--no-cache``):

- static: AST checks on the discovered app filters modules — FilterSets
  subclass the project's ``BaseFilter`` (not django-filter's bare
  ``FilterSet``), every ``method="filter_x"`` declaration has its
  ``filter_x`` method, no writes (any python3, no dependencies);
- ruff: the skill's lint config (docstring style, unused imports) on the
  filters files;
- runtime: ``check_filters.py`` (Django introspection) — needs the
  project's python environment (venv/uv auto-detected, ``--python`` to
  force).

Usage, from the directory holding manage.py:

    python3 <skill-dir>/checks/run_checks.py --project .

Exit code 1 when any group reports violations or a check run fails.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

CHECKS_DIR = Path(__file__).resolve().parent

SKIPPED_DIRNAMES = {
    ".venv",
    "venv",
    "node_modules",
    "staticfiles",
    "media",
    "__pycache__",
    ".git",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    ".tox",
    "build",
    "dist",
    "htmlcov",
}

WRITE_ATTRS = {"save", "create", "delete", "update", "bulk_create", "bulk_update"}


@dataclass
class AppSources:
    """The filters-related files of one Django app found in the project."""

    path: Path
    filter_files: list[Path] = field(default_factory=list)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the django-filters skill checks against a project.",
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
        "--ruff",
        help="ruff binary (default: project .venv, then PATH).",
    )
    parser.add_argument(
        "--settings",
        help="DJANGO_SETTINGS_MODULE (default: env, then manage.py).",
    )
    parser.add_argument(
        "--allow",
        action="append",
        default=[],
        metavar="TARGET:REASON",
        help="One-off runtime exception, repeatable.",
    )
    parser.add_argument(
        "--skip",
        action="append",
        default=[],
        choices=["static", "ruff", "runtime"],
        help="Skip a group, repeatable.",
    )
    return parser.parse_args(argv)


def discover_apps(project: Path) -> list[AppSources]:
    """Find Django app directories (``apps.py`` plus a filters module)."""
    found: list[AppSources] = []
    for dirpath, dirnames, filenames in os.walk(project):
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in SKIPPED_DIRNAMES and not name.startswith(".")
        )
        directory = Path(dirpath)
        if "apps.py" not in filenames:
            continue
        filters_package = directory / "filters"
        has_package = filters_package.is_dir() and (
            filters_package / "__init__.py"
        ).exists()
        has_module = "filters.py" in filenames
        if has_package:
            files = sorted(filters_package.glob("*.py"))
        elif has_module:
            files = [directory / "filters.py"]
        else:
            files = []
        found.append(
            AppSources(
                path=directory,
                filter_files=files,
            ),
        )
        dirnames[:] = []  # an app never nests another app
    return found


def _base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def scan_filter_module(path: Path) -> list[str]:
    violations: list[str] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as error:
        return [f"{path}:{error.lineno}: syntax error: {error.msg}"]

    defines_base = any(
        isinstance(node, ast.ClassDef) and node.name == "BaseFilter"
        for node in ast.walk(tree)
    )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr in WRITE_ATTRS:
            violations.append(
                f"{path}:{node.lineno}: '.{node.func.attr}()' in filters: "
                "filters shape querysets; writes belong in services",
            )

    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        if not defines_base and any(
            _base_name(base) == "FilterSet" for base in cls.bases
        ):
            violations.append(
                f"{path}:{cls.lineno}: {cls.name} subclasses FilterSet "
                "directly: subclass BaseFilter (the core kit owns the "
                "filter_overrides and the blank/null sentinels)",
            )

        method_names = {
            stmt.name for stmt in cls.body if isinstance(stmt, ast.FunctionDef)
        }
        for stmt in cls.body:
            if not isinstance(stmt, ast.Assign) or not isinstance(stmt.value, ast.Call):
                continue
            for keyword in stmt.value.keywords:
                if keyword.arg != "method" or not isinstance(
                    keyword.value,
                    ast.Constant,
                ):
                    continue
                handler = keyword.value.value
                if (
                    isinstance(handler, str)
                    and handler.startswith("filter_")
                    and handler not in method_names
                ):
                    violations.append(
                        f"{path}:{stmt.lineno}: {cls.name} declares "
                        f"method=\"{handler}\" without defining it: the "
                        "broken pair is a runtime 500",
                    )

    return violations


def check_static(apps: list[AppSources]) -> tuple[list[str], list[str]]:
    """AST checks; returns (violations, notes)."""
    violations: list[str] = []
    notes: list[str] = []
    for app in apps:
        if not app.filter_files:
            notes.append(
                f"{app.path}: no filters module yet — create "
                "filters.py when the first list endpoint lands",
            )
            continue
        for source in app.filter_files:
            violations.extend(scan_filter_module(source))
    return violations, notes


def resolve_ruff(project: Path, flag: str | None) -> str | None:
    if flag:
        return flag
    project_ruff = project / ".venv" / "bin" / "ruff"
    if project_ruff.exists():
        return str(project_ruff)
    return shutil.which("ruff")


def run_ruff(
    project: Path,
    ruff_bin: str | None,
    files: list[Path],
) -> tuple[list[str], list[str]]:
    """The skill's lint config over the filters files; (violations, notes)."""
    if not files:
        return [], ["ruff: no filters files discovered"]
    if ruff_bin is None:
        return [], ["ruff: skipped, binary not found (pass --ruff)"]
    command = [
        ruff_bin,
        "check",
        "--no-cache",
        "--output-format",
        "concise",
        "--config",
        str(CHECKS_DIR / "ruff.toml"),
        *[str(path) for path in files],
    ]
    result = subprocess.run(
        command,
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return [], []
    if result.returncode == 1:
        violations = [
            line
            for line in result.stdout.splitlines()
            if re.match(r"^\S+:\d+:\d+: ", line)
        ]
        return violations, []
    return [], [
        "ruff: failed to run — "
        f"{(result.stderr or result.stdout).strip().splitlines()[-1]}"
    ]


def resolve_runtime_command(
    project: Path,
    flag: str | None,
) -> tuple[list[str] | None, list[str]]:
    """Find a python able to import the project's Django; (command, notes).

    On success the notes are empty: earlier probe failures are noise.
    """
    candidates: list[list[str]] = []
    if flag:
        candidates.append([flag])
    venv_python = project / ".venv" / "bin" / "python"
    if venv_python.exists():
        candidates.append([str(venv_python)])
    uv = shutil.which("uv")
    if uv:
        candidates.append([uv, "run", "python"])
    candidates.append([sys.executable])

    probed: list[str] = []
    for candidate in candidates:
        probe = subprocess.run(
            [*candidate, "-c", "import django"],
            cwd=project,
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0:
            return candidate, []
        probed.append(" ".join(candidate))
    return None, [
        "runtime: skipped, no environment with Django found "
        f"(probed: {'; '.join(probed)}) — run check_filters.py inside "
        "the project's container/venv",
    ]


def run_runtime(
    project: Path,
    command: list[str] | None,
    settings: str | None,
    allows: list[str],
) -> tuple[list[str], list[str], bool]:
    """check_filters.py under the project's python; (violations, notes, failed)."""
    if command is None:
        return [], ["runtime: skipped"], False
    script = CHECKS_DIR / "check_filters.py"
    cmd = [
        *command,
        str(script),
        "--project",
        str(project),
    ]
    if settings:
        cmd.extend(["--settings", settings])
    for allow in allows:
        cmd.extend(["--allow", allow])
    result = subprocess.run(
        cmd,
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    )
    violations = [
        line
        for line in result.stdout.splitlines()
        if line.lstrip().startswith("VIOLATION")
    ]
    notes = [
        line
        for line in result.stdout.splitlines()
        if line.lstrip().startswith(("STALE", "checked"))
    ]
    failed = False
    if result.returncode not in {0, 1}:
        failed = True
        notes.append(
            f"runtime: failed — "
            f"{(result.stderr or result.stdout).strip().splitlines()[-1]}"
        )
    elif result.returncode == 1 and not notes:
        # Return code 1 without the summary line: the script crashed before
        # printing it (a traceback on stderr). Never fake a clean run.
        failed = True
        notes.append(
            f"runtime: failed — "
            f"{(result.stderr or result.stdout).strip().splitlines()[-1]}"
        )
    return violations, notes, failed


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    project = args.project.resolve()
    if not project.is_dir():
        sys.exit(f"project path does not exist: {project}")

    apps = discover_apps(project)
    skipped = set(args.skip)
    total_violations = 0
    failed = False

    print(f"django-filters checks — {project} ({len(apps)} app(s) discovered)")

    if "static" not in skipped:
        violations, notes = check_static(apps)
        total_violations += len(violations)
        print(f"\n[static] {len(violations)} violation(s)")
        for line in (*violations, *notes):
            print(f"  {line}")

    if "ruff" not in skipped:
        files = [path for app in apps for path in app.filter_files]
        violations, notes = run_ruff(project, resolve_ruff(project, args.ruff), files)
        total_violations += len(violations)
        print(f"\n[ruff] {len(violations)} violation(s)")
        for line in (*violations, *notes):
            print(f"  {line}")

    if "runtime" not in skipped:
        command, notes = resolve_runtime_command(project, args.python)
        violations, run_notes, failed = run_runtime(
            project,
            command,
            args.settings,
            args.allow,
        )
        total_violations += len(violations)
        print(f"\n[runtime] {len(violations)} violation(s)")
        for line in (*violations, *notes, *run_notes):
            print(f"  {line}")

    print(
        f"\nsummary: {total_violations} violation(s)"
        + (" (runtime failed)" if failed else "")
    )
    return 1 if total_violations or failed else 0


if __name__ == "__main__":
    sys.exit(main())
