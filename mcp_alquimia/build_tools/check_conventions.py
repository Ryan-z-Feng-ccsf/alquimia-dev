"""Check the mcp_alquimia conventions that a tool can decide.

ruff covers naming and docstring layout; this script covers the rest of
`.claude/rules/mcp-python.md`, `mcp-tests.md` and `mcp-c-engine.md`:

- E001: an engine or case name written as a string literal outside
  `cases/registry.py`, `tests/shared_test_data.py` and `test_registry.py`. `Literal[...]` type
  arguments are exempt; so is a line marked `# convention: allow-literal`.
- T001: a test module without a docstring.
- T002: a test function without a docstring.
- T003: a test function not named `test_<subject>_<does_something>`.
- T004: an `assert` without a message. With `--diff`, only asserts on lines
  added or changed since `HEAD`.
- C001: trailing whitespace in engine process C code.

Usage, from `mcp_alquimia/`:
    .venv/bin/python build_tools/check_conventions.py            # whole package
    .venv/bin/python build_tools/check_conventions.py --diff FILE ...
"""

import argparse
import ast
from pathlib import Path
import re
import subprocess
import sys

from mcp_alquimia.cases.registry import CASES, CRUNCHFLOW, ONNX, PFLOTRAN

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
PYTHON_DIRS = ("src", "scripts", "build_tools", "tests")
C_DIRS = ("engine_process",)
LITERAL_HOMES = (
    "src/mcp_alquimia/cases/registry.py",
    "tests/shared_test_data.py",
    # Its CFG table checks the registry against independently written names
    "tests/mcp_alquimia/cases/test_registry.py",
)
ALLOW_LITERAL = "# convention: allow-literal"
TEST_NAME = re.compile(r"test_[a-z0-9]+(_[a-z0-9]+)+")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


def changed_lines(path: Path) -> set[int] | None:
    """Return the line numbers of path added or changed since HEAD.

    Returns:
        The 1-based line numbers, or None when the file is not tracked, in which
        case every line counts as new.
    """
    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", str(path)],
        cwd=path.parent, capture_output=True,
    )
    if tracked.returncode != 0:
        return None
    diff = subprocess.run(
        ["git", "diff", "--unified=0", "HEAD", "--", str(path)],
        cwd=path.parent, capture_output=True, text=True, check=True,
    ).stdout
    lines = set()
    for match in HUNK.finditer(diff):
        start, count = int(match.group(1)), int(match.group(2) or 1)
        lines.update(range(start, start + count))
    return lines


def literal_type_arguments(tree: ast.AST) -> set[int]:
    """Return the ids of constants that are arguments of a `Literal[...]` type."""
    exempt = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and getattr(node.value, "id", None) == "Literal":
            exempt.update(id(child) for child in ast.walk(node.slice))
    return exempt


def check_python(path: Path, relative: str, only_lines: set[int] | None) -> list[str]:
    """Return the E001 and T00x findings for one Python file.

    Args:
        path: The file to check.
        relative: Its path relative to `mcp_alquimia/`, used to pick the checks.
        only_lines: Lines on which to report T004, or None for every line.
    """
    text = path.read_text()
    tree = ast.parse(text, str(path))
    source_lines = text.splitlines()
    findings = []

    if relative not in LITERAL_HOMES:
        reserved = {PFLOTRAN, CRUNCHFLOW, ONNX, *CASES}
        exempt = literal_type_arguments(tree)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and node.value in reserved
                    and id(node) not in exempt
                    and ALLOW_LITERAL not in source_lines[node.lineno - 1]):
                findings.append(
                    f"{relative}:{node.lineno}: E001 use the constant for {node.value!r} "
                    "(cases/registry.py or tests/shared_test_data.py)"
                )

    if not (relative.startswith("tests/") and path.name.startswith("test_")):
        return findings
    if not ast.get_docstring(tree):
        findings.append(f"{relative}:1: T001 test module has no docstring")
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            if not ast.get_docstring(node):
                findings.append(f"{relative}:{node.lineno}: T002 {node.name} has no docstring")
            if not TEST_NAME.fullmatch(node.name):
                findings.append(
                    f"{relative}:{node.lineno}: T003 {node.name} is not "
                    "test_<subject>_<does_something>"
                )
        if (isinstance(node, ast.Assert) and node.msg is None
                and (only_lines is None or node.lineno in only_lines)):
            findings.append(f"{relative}:{node.lineno}: T004 assert has no message")
    return findings


def check_c(path: Path, relative: str) -> list[str]:
    """Return the C001 findings for one C source or header."""
    return [
        f"{relative}:{number}: C001 trailing whitespace"
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if line != line.rstrip()
    ]


def check(path: Path, diff: bool) -> list[str]:
    """Return the findings for one file; files outside the checked folders give none."""
    path = path.resolve()
    try:
        relative = path.relative_to(PACKAGE_ROOT).as_posix()
    except ValueError:
        return []
    top = relative.split("/", 1)[0]
    if path.suffix == ".py" and top in PYTHON_DIRS:
        only_lines = changed_lines(path) if diff else None
        return check_python(path, relative, only_lines)
    if path.suffix in (".c", ".h") and top in C_DIRS:
        return check_c(path, relative)
    return []


def main():
    """Check the given files, or the whole package, and exit 1 on any finding."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*", type=Path, help="files to check; default: all")
    parser.add_argument(
        "--diff", action="store_true",
        help="report T004 only on lines added or changed since HEAD",
    )
    arguments = parser.parse_args()
    files = arguments.files or [
        path
        for folder in (*PYTHON_DIRS, *C_DIRS)
        for pattern in ("*.py", "*.c", "*.h")
        for path in sorted((PACKAGE_ROOT / folder).rglob(pattern))
    ]
    findings = [
        finding
        for path in files if path.is_file()
        for finding in check(path, arguments.diff)
    ]
    for finding in findings:
        print(finding)
    sys.exit(1 if findings else 0)


if __name__ == "__main__":
    main()
