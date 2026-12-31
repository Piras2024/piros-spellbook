#!/usr/bin/env python3
"""Self-contained check runner for the django-testing skill.

Runs three groups against a host project and writes nothing into it
(ruff runs with ``--no-cache``):

- static: AST checks over the discovered test files — no
  ``time.sleep`` (slow, nondeterministic), no direct real-HTTP calls
  (``requests``/``httpx``: mock with responses/respx), no empty test
  modules (any python3, no dependencies);
- ruff: the skill's lint config (docstring style, unused imports) on the
  test files;
- runtime: ``check_testing.py`` — pytest configured in the project's
  ``pyproject.toml`` and importable in the detected environment.

The runner never executes the test suite: run it with the project's
tooling (``pytest``, or inside the container for docker-only projects).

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

TEST_FILE_RE = re.compile(r"^(?:test_.*|.*_test)\.py$|^(?:tests|conftest)\.py$")

HTTP_CLIENT_MODULES = {"requests", "httpx"}
HTTP_VERBS = {"get", "post", "put", "patch", "delete", "head", "options", "request"}


@dataclass
class TestSources:
    """The test files of the project found by the scan."""

    root: Path
    test_files: list[Path] = field(default_factory=list)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the django-testing skill checks against a project.",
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


def discover_tests(project: Path) -> TestSources:
    """Walk the project and collect its test files."""
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(project):
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in SKIPPED_DIRNAMES and not name.startswith(".")
        )
        for filename in filenames:
            if not TEST_FILE_RE.match(filename):
                continue
            files.append(Path(dirpath) / filename)
    return TestSources(root=project, test_files=sorted(files))


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def scan_test_module(path: Path) -> tuple[list[str], list[str]]:
    """AST checks for one test file; (violations, notes)."""
    violations: list[str] = []
    notes: list[str] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as error:
        return [f"{path}:{error.lineno}: syntax error: {error.msg}"], notes

    imported_http_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_http_modules.update(
                alias.name.split(".")[0]
                for alias in node.names
                if alias.name.split(".")[0] in HTTP_CLIENT_MODULES
            )
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in HTTP_CLIENT_MODULES:
                imported_http_modules.add(node.module.split(".")[0])

    has_tests = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        if name == "sleep":
            violations.append(
                f"{path}:{node.lineno}: time.sleep in a test: slow and "
                "nondeterministic — freeze time or await a signal, never "
                "wait and hope",
            )
        if isinstance(node.func, ast.Attribute) and (
            node.func.attr in HTTP_VERBS
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in imported_http_modules
        ):
            violations.append(
                f"{path}:{node.lineno}: real HTTP call "
                f"({node.func.value.id}.{node.func.attr}) in a test: "
                "mock the external service (responses/respx/mocker)",
            )

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            has_tests = True
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            has_tests = True

    if path.name.startswith("test_") and not has_tests:
        notes.append(
            f"{path}: no test functions: an empty suite looks like coverage",
        )

    return violations, notes


def check_static(sources: TestSources) -> tuple[list[str], list[str]]:
    """AST checks; returns (violations, notes)."""
    violations: list[str] = []
    notes: list[str] = []
    if not sources.test_files:
        notes.append(
            f"{sources.root}: no test files discovered — new behaviour "
            "lands with the tests that pin it",
        )
    for source in sources.test_files:
        module_violations, module_notes = scan_test_module(source)
        violations.extend(module_violations)
        notes.extend(module_notes)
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
    """The skill's lint config over the test files; (violations, notes)."""
    if not files:
        return [], ["ruff: no test files discovered"]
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
        f"(probed: {'; '.join(probed)}) — run check_testing.py inside "
        "the project's container/venv",
    ]


def run_runtime(
    project: Path,
    command: list[str] | None,
    settings: str | None,
    allows: list[str],
) -> tuple[list[str], list[str], bool]:
    """check_testing.py under the project's python; (violations, notes, failed)."""
    if command is None:
        return [], ["runtime: skipped"], False
    script = CHECKS_DIR / "check_testing.py"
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

    sources = discover_tests(project)
    skipped = set(args.skip)
    total_violations = 0
    failed = False

    print(
        f"django-testing checks — {project} "
        f"({len(sources.test_files)} test file(s) discovered)",
    )

    if "static" not in skipped:
        violations, notes = check_static(sources)
        total_violations += len(violations)
        print(f"\n[static] {len(violations)} violation(s)")
        for line in (*violations, *notes):
            print(f"  {line}")

    if "ruff" not in skipped:
        violations, notes = run_ruff(
            project,
            resolve_ruff(project, args.ruff),
            sources.test_files,
        )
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
