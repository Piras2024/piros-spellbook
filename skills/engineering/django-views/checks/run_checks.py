#!/usr/bin/env python3
"""Self-contained check runner for the django-views skill.

Runs three groups against a host project and writes nothing into it
(ruff runs with ``--no-cache``):

- static: AST checks on the discovered app view files and app ``urls.py``
  modules — no ``ModelViewSet`` bases, no class-level
  ``permissions``/``serializers`` dicts, ``get_queryset`` extends
  ``super()``, no manager writes in views, router with ``app_name``,
  aggregator registration (any python3, no dependencies);
- ruff: the skill's lint config (docstring style, unused imports) on the
  view files;
- runtime: ``check_views.py`` (Django introspection) — needs the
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

MANAGER_WRITE_METHODS = {
    "create",
    "get_or_create",
    "update",
    "bulk_create",
    "bulk_update",
    "delete",
}


@dataclass
class AppSources:
    """The view-related files of one Django app found in the project."""

    path: Path
    view_files: list[Path] = field(default_factory=list)
    urls_file: Path | None = None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the django-views skill checks against a project.",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=Path.cwd(),
        help="Host project root, the directory holding manage.py.",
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
        "--python",
        help="Python interpreter with the project's Django installed "
        "(default: project .venv, then uv, then this interpreter).",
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
    """Find Django app directories (``apps.py`` plus a views module)."""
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
        views_package = directory / "views"
        if views_package.is_dir() and (views_package / "__init__.py").exists():
            view_files = sorted(views_package.glob("*.py"))
        elif "views.py" in filenames:
            view_files = [directory / "views.py"]
        else:
            view_files = []
        urls = directory / "urls.py"
        found.append(
            AppSources(
                path=directory,
                view_files=view_files,
                urls_file=urls if urls.exists() else None,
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


def _roots_in_manager(node: ast.expr) -> bool:
    """Whether the expression evaluates from ``<something>.objects``."""
    if isinstance(node, ast.Attribute):
        if node.attr == "objects":
            return True
        return _roots_in_manager(node.value)
    if isinstance(node, ast.Call):
        return _roots_in_manager(node.func.value)
    return False


def _classdef_named(tree: ast.Module, name: str) -> bool:
    return any(
        isinstance(node, ast.ClassDef) and node.name == name
        for node in ast.walk(tree)
    )


def _is_zero_arg_super(node: ast.expr) -> bool:
    """Whether the expression is a ``super()`` (or ``super(Cls, self)``) call."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
        return False
    return node.func.id == "super"


def scan_view_module(path: Path) -> tuple[list[str], bool]:
    """Scan one view module; returns (violations, defines_base_class)."""
    violations: list[str] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as error:
        return [f"{path}:{error.lineno}: syntax error: {error.msg}"], False

    defines_base = _classdef_named(tree, "BaseGenericViewSet")

    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        bases = [_base_name(base) for base in cls.bases]
        if "ModelViewSet" in bases:
            violations.append(
                f"{path}:{cls.lineno}: {cls.name} subclasses ModelViewSet: "
                "list the mixins explicitly on BaseGenericViewSet, the mixin "
                "list is the endpoint contract",
            )
        if not defines_base and (
            "GenericViewSet" in bases or "ViewSet" in bases
        ):
            violations.append(
                f"{path}:{cls.lineno}: {cls.name} subclasses a raw DRF viewset: "
                "extend BaseGenericViewSet (backend.core.views) with explicit "
                "mixins",
            )
        for stmt in cls.body:
            if not isinstance(stmt, ast.Assign):
                continue
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id in {
                    "permissions",
                    "serializers",
                }:
                    violations.append(
                        f"{path}:{stmt.lineno}: {cls.name}.{target.id}: class-level "
                        f"{target.id} dict is not the house style, configure "
                        "per-action maps through get_permission_classes()/"
                        "get_serializer_class()",
                    )

        for stmt in cls.body:
            if not (
                isinstance(stmt, ast.FunctionDef) and stmt.name == "get_queryset"
            ):
                continue
            calls_super = any(
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get_queryset"
                and _is_zero_arg_super(node.func.value)
                for node in ast.walk(stmt)
            )
            if not calls_super:
                violations.append(
                    f"{path}:{stmt.lineno}: {cls.name}.get_queryset rebuilds the "
                    "queryset: extend super().get_queryset() with scoping and "
                    "select_related/prefetch_related",
                )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (
            isinstance(func, ast.Attribute) and func.attr in MANAGER_WRITE_METHODS
        ):
            continue
        if _roots_in_manager(func.value):
            violations.append(
                f"{path}:{node.lineno}: manager write "
                f"(.{func.attr}) in a view: row lifecycle belongs to "
                "<app>/services/",
            )

    return violations, defines_base


def scan_urls_module(path: Path) -> tuple[bool, bool]:
    """(has router registrations, has app_name string)."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        return False, False
    has_register = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "register"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "router"
        for node in ast.walk(tree)
    )
    has_app_name = any(
        isinstance(stmt, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "app_name"
            for target in stmt.targets
        )
        and isinstance(stmt.value, ast.Constant)
        and isinstance(stmt.value.value, str)
        for stmt in ast.walk(tree)
    )
    return has_register, has_app_name


def find_aggregator(project: Path) -> Path | None:
    """Locate the router aggregator module (``api_router.py``)."""
    for dirpath, dirnames, filenames in os.walk(project):
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in SKIPPED_DIRNAMES and not name.startswith(".")
        )
        if "api_router.py" in filenames:
            return Path(dirpath) / "api_router.py"
    return None


def check_static(apps: list[AppSources], project: Path) -> tuple[list[str], list[str]]:
    """AST checks; returns (violations, notes)."""
    violations: list[str] = []
    notes: list[str] = []
    aggregator = find_aggregator(project)
    aggregator_text = aggregator.read_text(encoding="utf-8") if aggregator else None

    for app in apps:
        defines_base = False
        for source in app.view_files:
            module_violations, module_defines_base = scan_view_module(source)
            violations.extend(module_violations)
            defines_base = defines_base or module_defines_base
        if defines_base:
            # The core kit app: it hands the base class out, it does not
            # expose routes of its own.
            continue

        if app.urls_file is None:
            if app.view_files:
                notes.append(
                    f"{app.path}: no urls.py yet — create it when the first "
                    "viewset lands (django-app Step 4 owns the registration)",
                )
            continue

        has_register, has_app_name = scan_urls_module(app.urls_file)
        if has_register and not has_app_name:
            violations.append(
                f"{app.urls_file}: router registrations without app_name: "
                "namespaced routes keep reverse() and the schema sane",
            )
        if has_register:
            router_tag = f"{app.path.name}_router"
            if aggregator_text is None:
                notes.append(
                    "config/api_router.py not found — register the router "
                    "manually in the project's aggregator",
                )
            elif router_tag not in aggregator_text:
                violations.append(
                    f"{app.urls_file}: {router_tag} is not registered in "
                    f"{aggregator.name} (import the router and extend the "
                    "registry)",
                )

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
    """The skill's lint config over the view files; (violations, notes)."""
    if not files:
        return [], ["ruff: no view files discovered"]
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
        f"(probed: {'; '.join(probed)}) — run check_views.py inside "
        "the project's container/venv",
    ]


def run_runtime(
    project: Path,
    command: list[str] | None,
    settings: str | None,
    allows: list[str],
) -> tuple[list[str], list[str], bool]:
    """check_views.py under the project's python; (violations, notes, failed)."""
    if command is None:
        return [], ["runtime: skipped"], False
    script = CHECKS_DIR / "check_views.py"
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

    print(f"django-views checks — {project} ({len(apps)} app(s) discovered)")

    if "static" not in skipped:
        violations, notes = check_static(apps, project)
        total_violations += len(violations)
        print(f"\n[static] {len(violations)} violation(s)")
        for line in (*violations, *notes):
            print(f"  {line}")

    if "ruff" not in skipped:
        files = [path for app in apps for path in app.view_files]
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
