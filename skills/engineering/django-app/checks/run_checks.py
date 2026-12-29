#!/usr/bin/env python3
"""Self-contained check runner for the django-app skill.

Runs three groups against a host project and writes nothing into it
(ruff runs with ``--no-cache``):

- static: AST + filesystem checks on the discovered apps — scaffold
  layout (models/ package, services/ when present), apps.py pattern,
  models/__init__ ``__all__``, no free functions in services/,
  INSTALLED_APPS registration (any python3, no dependencies);
- ruff: the skill's lint config over the app-level files (apps.py,
  admin.py, choices.py, services/*.py);
- runtime: ``check_apps.py`` (Django introspection: admin registration,
  lazy verbose_name, missing migrations) — needs the project's python
  environment (venv/uv auto-detected, ``--python`` to force).

Model-internal style is owned by the django-models skill's runner; this
runner stops at the app boundary.

Usage, from the directory holding ``manage.py``:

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


@dataclass
class AppSources:
    """The app-level files of one Django app found in the project."""

    path: Path
    dotted_path: str
    model_files: list[Path] = field(default_factory=list)
    app_files: list[Path] = field(default_factory=list)
    has_models_package: bool = False


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the django-app skill checks against a project.",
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
    """Find Django app directories (``apps.py`` plus a models module)."""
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
        models_package = directory / "models"
        has_models_package = models_package.is_dir() and (
            models_package / "__init__.py"
        ).exists()
        has_models_py = "models.py" in filenames
        if not (has_models_package or has_models_py):
            continue

        model_files = (
            sorted(models_package.glob("*.py"))
            if has_models_package
            else [directory / "models.py"]
        )
        app_files = [directory / "apps.py"]
        for extra in ("admin.py", "choices.py"):
            candidate = directory / extra
            if candidate.exists():
                app_files.append(candidate)
        services_dir = directory / "services"
        if services_dir.is_dir():
            app_files.extend(sorted(services_dir.glob("*.py")))

        relative = directory.relative_to(project)
        dotted = ".".join(relative.parts)
        found.append(
            AppSources(
                path=directory,
                dotted_path=dotted,
                model_files=model_files,
                app_files=app_files,
                has_models_package=has_models_package,
            ),
        )
        dirnames[:] = []  # an app never nests another app
    return found


def find_settings_files(project: Path) -> list[Path]:
    """Locate the project's settings modules (settings/ dir or file)."""
    candidates: list[Path] = []
    settings_dir = project / "config" / "settings"
    if settings_dir.is_dir():
        candidates.extend(sorted(settings_dir.glob("*.py")))
    for name in ("settings.py", "settings_test.py"):
        candidate = project / "config" / name
        if candidate.exists():
            candidates.append(candidate)
    return candidates


def parse_init_all(init: Path) -> tuple[set[str] | None, list[str]]:
    """Read the ``__all__`` list from a package __init__; (names, errors)."""
    try:
        tree = ast.parse(init.read_text(encoding="utf-8"), filename=str(init))
    except SyntaxError as error:
        return None, [f"{init}:{error.lineno}: syntax error: {error.msg}"]

    names: set[str] | None = None
    for node in tree.body:
        if not (
            isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "__all__"
                for target in node.targets
            )
        ):
            continue
        value = node.value
        if isinstance(value, (ast.List | ast.Tuple | ast.Set)):
            names = {
                element.value
                for element in value.elts
                if isinstance(element, ast.Constant) and isinstance(element.value, str)
            }
    if names is None:
        return None, [
            f"{init}: models/__init__.py lacks __all__ "
            "(Django registers only the models the package imports)",
        ]
    return names, []


def defined_model_classes(app: AppSources) -> dict[str, bool]:
    """Model classes defined in the app's model files; name -> abstract."""
    concrete: dict[str, bool] = {}
    for source in app.model_files:
        if source.name == "__init__.py":
            continue
        try:
            tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        except SyntaxError:
            continue
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            abstract = False
            for stmt in node.body:
                if isinstance(stmt, ast.ClassDef) and stmt.name == "Meta":
                    for meta_stmt in stmt.body:
                        if not isinstance(meta_stmt, (ast.Assign, ast.AnnAssign)):
                            continue
                        targets = (
                            meta_stmt.targets
                            if isinstance(meta_stmt, ast.Assign)
                            else [meta_stmt.target]
                        )
                        if (
                            any(
                                isinstance(t, ast.Name) and t.id == "abstract"
                                for t in targets
                            )
                            and isinstance(meta_stmt.value, ast.Constant)
                            and meta_stmt.value.value is True
                        ):
                            abstract = True
            concrete[node.name] = abstract
    return concrete


def check_apps_py(app: AppSources) -> list[str]:
    """Verify the house AppConfig pattern in ``apps.py``."""
    apps_py = app.path / "apps.py"
    try:
        tree = ast.parse(apps_py.read_text(encoding="utf-8"), filename=str(apps_py))
    except SyntaxError as error:
        return [f"{apps_py}:{error.lineno}: syntax error: {error.msg}"]

    violations: list[str] = []
    config_classes = [
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and any(
            (isinstance(base, ast.Name) and base.id == "AppConfig")
            or (isinstance(base, ast.Attribute) and base.attr == "AppConfig")
            for base in node.bases
        )
    ]
    if not config_classes:
        return [f"{apps_py}: no AppConfig subclass found"]

    for node in config_classes:
        name_value: str | None = None
        verbose_lazy = False
        for stmt in node.body:
            if not (isinstance(stmt, ast.Assign) or isinstance(stmt, ast.AnnAssign)):
                continue
            target = (
                stmt.target if isinstance(stmt, ast.AnnAssign) else stmt.targets[0]
            )
            if not (isinstance(target, ast.Name)):
                continue
            if target.id == "name":
                if isinstance(stmt.value, ast.Constant) and isinstance(
                    stmt.value.value,
                    str,
                ):
                    name_value = stmt.value.value
            elif target.id == "verbose_name" and isinstance(stmt.value, ast.Call):
                verbose_lazy = True
        if name_value is None:
            violations.append(
                f"{apps_py}:{node.lineno}: AppConfig lacks a string `name` attribute",
            )
        elif name_value != app.dotted_path:
            violations.append(
                f"{apps_py}:{node.lineno}: AppConfig name {name_value!r} does not "
                f"match the app location {app.dotted_path!r}",
            )
        if not verbose_lazy:
            violations.append(
                f"{apps_py}:{node.lineno}: AppConfig verbose_name is not wrapped "
                "in gettext_lazy",
            )
        ready = next(
            (stmt for stmt in node.body if isinstance(stmt, ast.FunctionDef) and stmt.name == "ready"),
            None,
        )
        if ready is not None:
            violations.extend(check_ready_suppress(ready, apps_py))
    return violations


def check_ready_suppress(ready: ast.FunctionDef, apps_py: Path) -> list[str]:
    """Keep imports in ``ready()`` inside suppress(ImportError)/try."""
    violations: list[str] = []

    def scan(body: list[ast.stmt], protected: bool) -> None:
        for stmt in body:
            if isinstance(stmt, (ast.Import | ast.ImportFrom)):
                if not protected:
                    violations.append(
                        f"{apps_py}:{stmt.lineno}: import in ready() is not wrapped "
                        "in contextlib.suppress(ImportError) (or try/except ImportError)",
                    )
            elif isinstance(stmt, ast.With):
                suppresses = any(
                    isinstance(item.context_expr, ast.Call)
                    and isinstance(item.context_expr.func, ast.Attribute)
                    and item.context_expr.func.attr == "suppress"
                    for item in stmt.items
                )
                scan(stmt.body, protected or suppresses)
            elif isinstance(stmt, ast.Try):
                catches_import_error = any(
                    isinstance(handler.type, ast.Name)
                    and handler.type.id == "ImportError"
                    for handler in stmt.handlers
                )
                scan(stmt.body, protected or catches_import_error)
            else:
                scan(getattr(stmt, "body", []), protected)

    scan(ready.body, False)
    return violations


def check_services(app: AppSources) -> tuple[list[str], list[str]]:
    """Services are classes with run(); free functions are a violation.

    The ``core`` app is the shared toolkit: its ``services/`` may host free
    helper functions consumed by the domain apps' service classes. A missing
    ``services/`` package is a note, not a violation: an app legitimately
    has no services until behaviour exists.
    """
    services_dir = app.path / "services"
    if not services_dir.is_dir():
        return [], [
            f"{services_dir}: no services/ package — add it when behaviour "
            "exists (service classes with a run() entry point)",
        ]
    if app.path.name == "core":
        return [], [f"{services_dir}: core toolkit — free helpers are allowed"]
    violations: list[str] = []
    for source in sorted(services_dir.glob("*.py")):
        if source.name == "__init__.py":
            continue
        try:
            tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        except SyntaxError as error:
            violations.append(f"{source}:{error.lineno}: syntax error: {error.msg}")
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef | ast.AsyncFunctionDef)):
                violations.append(
                    f"{source}:{node.lineno}: free function in services/: "
                    "use a service class with a run() entry point",
                )
    return violations, []


def check_reexport(app: AppSources) -> list[str]:
    """models/__init__.py __all__ must mirror the defined model classes.

    Apps that define no model classes are exempt: an empty models package
    has nothing to re-export.
    """
    if not app.has_models_package:
        return []
    defined = {
        name
        for name, abstract in defined_model_classes(app).items()
        if not abstract
    }
    if not defined:
        return []
    init = app.path / "models" / "__init__.py"
    exported, violations = parse_init_all(init)
    if exported is None:
        return violations
    if missing := sorted(defined - exported):
        violations.append(
            f"{init}: model classes missing from __all__: {', '.join(missing)}",
        )
    return violations


def check_installed(app: AppSources, project: Path) -> list[str]:
    """Require the app's dotted path in the project's settings modules."""
    if not (project / "manage.py").exists():
        return [
            f"{app.dotted_path}: cannot verify INSTALLED_APPS — run from the "
            "directory holding manage.py",
        ]
    settings_files = find_settings_files(project)
    if not settings_files:
        return [f"{app.dotted_path}: no settings module found under config/"]
    for settings_file in settings_files:
        if app.dotted_path in settings_file.read_text(encoding="utf-8"):
            return []
    return [
        f"{app.dotted_path}: not registered in any settings module under "
        f"{settings_files[0].parent}",
    ]


def check_static(apps: list[AppSources], project: Path) -> tuple[list[str], list[str]]:
    """AST + filesystem checks; returns (violations, notes)."""
    violations: list[str] = []
    notes: list[str] = []
    for app in apps:
        if not app.has_models_package:
            notes.append(
                f"{app.path / 'models.py'}: module layout — the package "
                "layout is the target (imports-only move, no migration)",
            )
        else:
            violations.extend(check_reexport(app))
        violations.extend(check_apps_py(app))
        service_violations, service_notes = check_services(app)
        violations.extend(service_violations)
        notes.extend(service_notes)
        violations.extend(check_installed(app, project))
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
    """Run the skill's lint config over the app files; (violations, notes)."""
    if not files:
        return [], ["ruff: no app files discovered"]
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
        f"(probed: {'; '.join(probed)}) — run check_apps.py inside "
        "the project's container/venv",
    ]


def run_runtime(
    project: Path,
    command: list[str] | None,
    settings: str | None,
    allows: list[str],
) -> tuple[list[str], list[str], bool]:
    """check_apps.py under the project's python; (violations, notes, failed)."""
    if command is None:
        return [], ["runtime: skipped"], False
    script = CHECKS_DIR / "check_apps.py"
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
        if line.lstrip().startswith(("STALE", "checked", "NOTE"))
    ]
    if result.returncode not in {0, 1}:
        notes.append(
            f"runtime: failed — "
            f"{(result.stderr or result.stdout).strip().splitlines()[-1]}"
        )
        return violations, notes, True
    if not notes:
        # Return code 1 without the summary line: the script crashed before
        # printing it (a traceback on stderr). Never fake a clean run.
        notes.append(
            f"runtime: failed — "
            f"{(result.stderr or result.stdout).strip().splitlines()[-1]}"
        )
        return violations, notes, True
    return violations, notes, False


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    project = args.project.resolve()
    if not project.is_dir():
        sys.exit(f"project path does not exist: {project}")

    apps = discover_apps(project)
    skipped = set(args.skip)
    total_violations = 0
    failed = False

    print(f"django-app checks — {project} ({len(apps)} app(s) discovered)")

    if "static" not in skipped:
        violations, notes = check_static(apps, project)
        total_violations += len(violations)
        print(f"\n[static] {len(violations)} violation(s)")
        for line in (*violations, *notes):
            print(f"  {line}")

    if "ruff" not in skipped:
        files = [
            path
            for app in apps
            for path in app.app_files
            if path.name != "__init__.py"
        ]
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
