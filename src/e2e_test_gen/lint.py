"""`lint_test` tool: fixed rules for generated Playwright tests. Plain code, no LLM.

Errors break the `playwright-conventions` skill and must be fixed. Warnings are usually
a workaround or a hidden problem; the reviewer decides whether they matter.
"""

import json
import re
from pathlib import Path

from langchain_core.tools import tool

from e2e_test_gen.config import EVAL_FIXTURES_DIR, TARGET_REPO
from e2e_test_gen.spec_file import acceptance_criteria, resolve_spec

# (rule id, severity, regex, message)
RULES: list[tuple[str, str, re.Pattern[str], str]] = [
    ("no-wait-for-timeout", "error", re.compile(r"\.waitForTimeout\s*\("),
     "fixed sleep; use a web-first assertion that waits for the state"),
    ("no-css-xpath-locator", "error", re.compile(r"\.(locator|\$\$?)\s*\("),
     "CSS/XPath locator; use getByRole / getByLabel / getByText / getByTestId"),
    ("no-snapshot-ref", "error", re.compile(r"aria-ref=|['\"`]e\d+['\"`]"),
     "playwright-cli snapshot ref; refs only exist inside one browser session"),
    ("no-hardcoded-url", "error", re.compile(r"https?://(localhost|127\.0\.0\.1)"),
     "hard-coded app URL; use page.goto('/') with baseURL"),
    ("no-only", "error", re.compile(r"\b(test|describe)(\.describe)?\.only\s*\("),
     ".only left in the test"),
    ("no-try-around-expect", "error", re.compile(r"\btry\s*\{[^}]*\bexpect\s*\(", re.S),
     "expect inside try/catch can swallow a failure"),
    ("to-pass", "warning", re.compile(r"\.toPass\s*\("),
     "toPass retries a block; often a workaround for not waiting on the right state"),
    ("custom-timeout", "warning", re.compile(r"\btimeout\s*:\s*\d+"),
     "custom timeout; often hides a timing problem"),
    ("first-nth-last", "warning", re.compile(r"\.(first|last)\s*\(\s*\)|\.nth\s*\("),
     "positional pick; may hide duplicate elements or depend on order"),
    ("force-action", "warning", re.compile(r"force\s*:\s*true"),
     "force: true skips actionability checks; the user couldn't do this"),
]

_STEP = re.compile(r"test\.step\(\s*(['\"`])((?:\\.|(?!\1).)*)\1", re.S)
_LINE_COMMENT = re.compile(r"(?<!:)//[^\n]*")


def resolve_test_file(path: str) -> Path:
    """'/e2e/x.spec.ts' -> target repo; '/fixtures/x.spec.ts' -> reviewer eval fixtures."""
    rel = path.lstrip("/")
    if rel.startswith("fixtures/"):
        root, rel = EVAL_FIXTURES_DIR, rel.removeprefix("fixtures/")
    else:
        root = TARGET_REPO
    full = (root / rel).resolve()
    if not full.is_relative_to(root.resolve()) or not full.name.endswith(".spec.ts"):
        raise ValueError(f"test must be a *.spec.ts under /e2e/ or /fixtures/, got {path!r}")
    if not full.is_file():
        raise ValueError(f"test file not found: {path}")
    return full


def step_titles(source: str) -> list[str]:
    return [re.sub(r"\\(.)", r"\1", m.group(2)) for m in _STEP.finditer(source)]


def lint_source(source: str, acs: list[str]) -> dict[str, list[dict[str, object]]]:
    errors: list[dict[str, object]] = []
    warnings: list[dict[str, object]] = []
    for lineno, raw in enumerate(source.splitlines(), start=1):
        line = _LINE_COMMENT.sub("", raw)
        for rule, severity, pattern, message in RULES:
            if rule == "no-try-around-expect":
                continue  # multi-line rule, checked below
            if pattern.search(line):
                item = {"rule": rule, "line": lineno, "code": raw.strip(), "message": message}
                (errors if severity == "error" else warnings).append(item)
    for m in RULES[5][2].finditer(source):
        lineno = source.count("\n", 0, m.start()) + 1
        errors.append({"rule": "no-try-around-expect", "line": lineno, "code": "try { … expect(…) }",
                       "message": RULES[5][3]})

    titles = step_titles(source)
    for ac in acs:
        if ac not in titles:
            errors.append({"rule": "step-per-criterion", "line": 0, "code": "",
                           "message": f"no test.step titled exactly {ac!r}"})
    for title in titles:
        if title not in acs:
            warnings.append({"rule": "step-not-a-criterion", "line": 0, "code": "",
                             "message": f"step {title!r} doesn't match any acceptance criterion"})
    return {"errors": errors, "warnings": warnings}


@tool
def lint_test(spec: str, test_file: str) -> str:
    """Check a Playwright test against fixed rules (no judgment involved).

    Args:
        spec: The spec path, e.g. "/specs/add-todo/task.md" (for the acceptance criteria).
        test_file: The test path, e.g. "/e2e/add-todo.spec.ts".

    Returns JSON with `errors` (break the conventions; must be fixed) and `warnings`
    (often a workaround or hidden problem; judge them), each with rule, line and code.
    """
    try:
        spec_path, _ = resolve_spec(spec)
        test_path = resolve_test_file(test_file)
    except ValueError as e:
        return json.dumps({"error": str(e)})
    result = lint_source(test_path.read_text(), acceptance_criteria(spec_path.read_text()))
    return json.dumps(result, indent=2, ensure_ascii=False)
