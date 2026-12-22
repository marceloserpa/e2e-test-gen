"""Read and update spec files (`specs/<feature>/task.md`).

A spec has bold section headers on their own line, e.g.:

    **acceptance criteria**
    - create a todo-list with 5 elements
    **Verification Results:**
    -
    **Evidences:**
    -

We only ever rewrite the last two sections; everything above them is kept byte for byte.
"""

import re
from pathlib import Path, PurePosixPath

from e2e_test_gen.config import TARGET_REPO

_HEADER = re.compile(r"^\s*\*\*(?P<name>[^*]+?)\s*:?\s*\*\*\s*$")
AC_HEADER = "acceptance criteria"
RESULTS_HEADER = "Verification Results:"
EVIDENCES_HEADER = "Evidences:"


def resolve_spec(spec: str) -> tuple[Path, str]:
    """'specs/add-todo/task.md' or '/specs/add-todo/task.md' -> (absolute path, 'add-todo')."""
    rel = PurePosixPath(spec.lstrip("/"))
    if len(rel.parts) != 3 or rel.parts[0] != "specs" or rel.name != "task.md":
        raise ValueError(f"spec must look like specs/<feature>/task.md, got {spec!r}")
    path = (TARGET_REPO / rel).resolve()
    if not path.is_relative_to((TARGET_REPO / "specs").resolve()) or not path.is_file():
        raise ValueError(f"spec file not found: {rel}")
    return path, rel.parts[1]


def _header_name(line: str) -> str | None:
    m = _HEADER.match(line)
    return m.group("name").strip().rstrip(":").strip().lower() if m else None


def acceptance_criteria(text: str) -> list[str]:
    """The bullet items under the 'acceptance criteria' header, word for word."""
    items, inside = [], False
    for line in text.splitlines():
        name = _header_name(line)
        if name is not None:
            inside = name == AC_HEADER
            continue
        if inside:
            m = re.match(r"^\s*[-*]\s+(.*\S)\s*$", line)
            if m:
                items.append(m.group(1))
    return items


def section(text: str, header: str) -> str:
    """The text under a header (given in lower case, without the colon), up to the next one."""
    lines, inside = [], False
    for line in text.splitlines():
        name = _header_name(line)
        if name is not None:
            inside = name == header
        elif inside:
            lines.append(line)
    return "\n".join(lines).strip()


def replace_result_sections(text: str, verification_results: str, evidences: str) -> str:
    """Return `text` with everything from the Verification Results header on replaced."""
    lines = text.splitlines()
    cut = next(
        (i for i, line in enumerate(lines) if _header_name(line) == RESULTS_HEADER.rstrip(":").lower()),
        None,
    )
    head = lines if cut is None else lines[:cut]
    while head and not head[-1].strip():
        head.pop()
    return "\n".join([
        *head,
        "",
        f"**{RESULTS_HEADER}**",
        "",
        verification_results.strip(),
        "",
        f"**{EVIDENCES_HEADER}**",
        "",
        evidences.strip(),
        "",
    ])
