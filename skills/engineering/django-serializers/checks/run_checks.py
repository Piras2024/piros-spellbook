#!/usr/bin/env python3
"""Self-contained check runner for the django-serializers skill.

Runs three groups against a host project and writes nothing into it
(ruff runs with ``--no-cache``):

- static: AST checks on the discovered app serializer files — explicit
  fields (no ``__all__``), no hand-written choice labels, no service
  imports, write-serializer surfaces without auto-managed fields,
  ``@extend_schema_field`` on data-returning method fields (any python3,
  no dependencies);
- ruff: the skill's lint config (docstring style, unused imports) on the
  serializer files;
- runtime: ``check_serializers.py`` (Django introspection) — needs the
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

WRITE_SERIALIZER_RE = re.compile(r"^(?:Create|Update)[A-Z]\w*Serializer$|WriteSerializer$")
AUTO_MANAGED_FIELDS = {"id", "created_at", "updated_at"}


@dataclass
class AppSources:
    """The serializer-related files of one Django app found in the project."""

    path: Path
    serializer_files: list[Path] = field(default_factory=list)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the django-serializers skill checks against a project.",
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
    """Find Django app directories (``apps.py`` plus a serializers module)."""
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
        serializers_package = directory / "serializers"
        has_package = serializers_package.is_dir() and (
            serializers_package / "__init__.py"
        ).exists()
        has_module = "serializers.py" in filenames
        if has_package:
            files = sorted(serializers_package.glob("*.py"))
        elif has_module:
            files = [directory / "serializers.py"]
        else:
            files = []
        found.append(
            AppSources(
                path=directory,
                serializer_files=files,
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


def _decorator_name(node: ast.expr) -> str:
    if isinstance(node, ast.Call):
        return _decorator_name(node.func)
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def _meta_node(cls: ast.ClassDef) -> ast.ClassDef | None:
    for stmt in cls.body:
        if isinstance(stmt, ast.ClassDef) and stmt.name == "Meta":
            return stmt
    return None


def _meta_string_values(meta: ast.ClassDef, name: str) -> list[str] | None:
    for stmt in meta.body:
        if not isinstance(stmt, ast.Assign):
            continue
        if not any(
            isinstance(target, ast.Name) and target.id == name
            for target in stmt.targets
        ):
            continue
        if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
            return [stmt.value.value]
        if isinstance(stmt.value, ast.List | ast.Tuple):
            return [
                element.value
                for element in stmt.value.elts
                if isinstance(element, ast.Constant) and isinstance(element.value, str)
            ]
    return None


def _returns_serialized_data(func: ast.FunctionDef) -> bool:
    """Detect ``return SomeSerializer(...).data`` (attribute access on a call)."""
    for node in ast.walk(func):
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "data"
            and isinstance(node.value, ast.Call)
        ):
            return True
    return False


def scan_serializer_module(path: Path) -> list[str]:
    violations: list[str] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as error:
        return [f"{path}:{error.lineno}: syntax error: {error.msg}"]

    defines_base = any(
        isinstance(node, ast.ClassDef) and node.name == "BaseModelSerializer"
        for node in ast.walk(tree)
    )

    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom | ast.Import):
            continue
        names = [alias.name for alias in node.names]
        module = getattr(node, "module", None) or ""
        is_services_import = (
            # from x.y.services import thing
            module.split(".")[-1] == "services"
            # from x import services / from . import services / import services
            or any(name == "services" for name in names)
            # import x.y.services
            or (
                isinstance(node, ast.Import)
                and any(name.split(".")[-1] == "services" for name in names)
            )
        )
        if is_services_import:
            violations.append(
                f"{path}:{node.lineno}: serializers import from a services "
                "module: validation only, behaviour belongs in services",
            )

    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        if not defines_base:
            for base in cls.bases:
                if _base_name(base) == "ModelSerializer":
                    violations.append(
                        f"{path}:{cls.lineno}: {cls.name} subclasses ModelSerializer "
                        "directly: subclass BaseModelSerializer "
                        "(backend.core.serializers)",
                    )

        meta = _meta_node(cls)
        if meta is not None:
            has_model = any(
                isinstance(stmt, ast.Assign)
                and any(
                    isinstance(target, ast.Name) and target.id == "model"
                    for target in stmt.targets
                )
                for stmt in meta.body
            )
            fields = _meta_string_values(meta, "fields")
            exclude = _meta_string_values(meta, "exclude")
            if has_model and fields is None and exclude is None:
                violations.append(
                    f"{path}:{meta.lineno}: {cls.name}.Meta declares model without "
                    "fields/exclude: declare the API contract explicitly",
                )
            if fields is not None and "__all__" in fields:
                violations.append(
                    f"{path}:{meta.lineno}: {cls.name}.Meta.fields = '__all__': "
                    "list the fields explicitly, the contract must survive "
                    "model changes deliberately",
                )
            if fields is not None and WRITE_SERIALIZER_RE.match(cls.name):
                leaked = [name for name in fields if name in AUTO_MANAGED_FIELDS]
                if leaked:
                    violations.append(
                        f"{path}:{meta.lineno}: write serializer {cls.name} exposes "
                        f"auto-managed fields: {', '.join(leaked)}",
                    )

        for stmt in cls.body:
            if not isinstance(stmt, ast.Assign) or not isinstance(stmt.value, ast.Call):
                continue
            for target in stmt.targets:
                if not (
                    isinstance(target, ast.Name) and target.id.endswith("_label")
                ):
                    continue
                for keyword in stmt.value.keywords:
                    if (
                        keyword.arg == "source"
                        and isinstance(keyword.value, ast.Constant)
                        and keyword.value.value
                        == f"get_{target.id[: -len('_label')]}_display"
                    ):
                        violations.append(
                            f"{path}:{stmt.lineno}: {cls.name}.{target.id}: "
                            "BaseModelSerializer adds '<field>_label' for choices "
                            "fields automatically, remove the hand-written display "
                            "field",
                        )

        method_fields: dict[str, int] = {}
        for stmt in cls.body:
            if not isinstance(stmt, ast.Assign) or not isinstance(stmt.value, ast.Call):
                continue
            func = stmt.value.func
            attr = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if attr != "SerializerMethodField":
                continue
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    method_fields[target.id] = stmt.lineno
        methods = {
            stmt.name: stmt
            for stmt in cls.body
            if isinstance(stmt, ast.FunctionDef)
        }
        for field_name, lineno in method_fields.items():
            getter = methods.get(f"get_{field_name}")
            if getter is None:
                continue
            has_extend = any(
                "extend_schema" in _decorator_name(decorator)
                for decorator in getter.decorator_list
            )
            if _returns_serialized_data(getter) and not has_extend:
                violations.append(
                    f"{path}:{lineno}: {cls.name}.{field_name} returns serialized "
                    "data without @extend_schema_field on get_"
                    f"{field_name}: the OpenAPI schema stays honest through it",
                )

    return violations


def check_static(apps: list[AppSources]) -> tuple[list[str], list[str]]:
    """AST checks; returns (violations, notes)."""
    violations: list[str] = []
    notes: list[str] = []
    for app in apps:
        if not app.serializer_files:
            notes.append(
                f"{app.path}: no serializers module yet — create "
                "serializers.py when the first API contract lands",
            )
            continue
        for source in app.serializer_files:
            violations.extend(scan_serializer_module(source))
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
    """The skill's lint config over the serializer files; (violations, notes)."""
    if not files:
        return [], ["ruff: no serializer files discovered"]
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
        f"(probed: {'; '.join(probed)}) — run check_serializers.py inside "
        "the project's container/venv",
    ]


def run_runtime(
    project: Path,
    command: list[str] | None,
    settings: str | None,
    allows: list[str],
) -> tuple[list[str], list[str], bool]:
    """check_serializers.py under the project's python; (violations, notes, failed)."""
    if command is None:
        return [], ["runtime: skipped"], False
    script = CHECKS_DIR / "check_serializers.py"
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

    print(f"django-serializers checks — {project} ({len(apps)} app(s) discovered)")

    if "static" not in skipped:
        violations, notes = check_static(apps)
        total_violations += len(violations)
        print(f"\n[static] {len(violations)} violation(s)")
        for line in (*violations, *notes):
            print(f"  {line}")

    if "ruff" not in skipped:
        files = [path for app in apps for path in app.serializer_files]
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
