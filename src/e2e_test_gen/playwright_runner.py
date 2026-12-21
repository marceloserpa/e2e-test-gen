"""`run_playwright_tests` tool: runs one spec file in the target repo and returns a compact summary.

The tool builds the command itself, so the agent can only choose *which* spec and
*which* browsers. It can't run anything else. That's why it needs no human approval.
"""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

from e2e_test_gen.config import PLAYWRIGHT_PROJECTS, TARGET_REPO, TEST_RUN_TIMEOUT_SECONDS

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_MAX_ERROR_CHARS = 1500


def _clean(text: str | None, limit: int = _MAX_ERROR_CHARS) -> str:
    text = _ANSI.sub("", text or "").strip()
    return text if len(text) <= limit else text[:limit] + " …[truncated]"


def _resolve_spec(spec: str) -> Path:
    """Accept 'e2e/x.spec.ts' or '/e2e/x.spec.ts'; refuse anything outside <repo>/e2e."""
    rel = spec.lstrip("/")
    path = (TARGET_REPO / rel).resolve()
    e2e_dir = (TARGET_REPO / "e2e").resolve()
    if not path.is_relative_to(e2e_dir) or not path.name.endswith(".spec.ts"):
        raise ValueError(f"spec must be a *.spec.ts file under e2e/, got {spec!r}")
    if not path.is_file():
        raise ValueError(f"spec file not found: {rel}")
    return path


def _summarize_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for step in steps:
        item: dict[str, Any] = {"title": step.get("title"), "status": "failed" if step.get("error") else "passed"}
        if step.get("error"):
            item["error"] = _clean(step["error"].get("message"))
        if step.get("steps"):
            item["steps"] = _summarize_steps(step["steps"])
        out.append(item)
    return out


def _collect_tests(suite: dict[str, Any], parents: list[str], out: list[dict[str, Any]]) -> None:
    titles = parents + ([suite["title"]] if suite.get("title") else [])
    for spec in suite.get("specs", []):
        for test in spec.get("tests", []):
            results = test.get("results") or [{}]
            last = results[-1]  # the final retry decides the outcome
            item: dict[str, Any] = {
                "title": " > ".join(titles[1:] + [spec["title"]]),  # titles[0] is the file name
                "project": test.get("projectName"),
                # expected | unexpected | flaky | skipped
                "status": test.get("status"),
                "duration_ms": last.get("duration"),
                "retries": len(results) - 1,
            }
            if last.get("errors"):
                item["errors"] = [_clean(e.get("message")) for e in last["errors"]]
            if last.get("steps"):
                item["steps"] = _summarize_steps(last["steps"])
            attachments = [
                {"name": a.get("name"), "path": a.get("path")} for a in last.get("attachments", []) if a.get("path")
            ]
            if attachments:
                item["attachments"] = attachments
            out.append(item)
    for child in suite.get("suites", []):
        _collect_tests(child, titles, out)


def summarize_report(report: dict[str, Any]) -> dict[str, Any]:
    tests: list[dict[str, Any]] = []
    for suite in report.get("suites", []):
        _collect_tests(suite, [], tests)
    stats = report.get("stats", {})
    summary: dict[str, Any] = {
        "stats": {k: stats.get(k) for k in ("expected", "unexpected", "flaky", "skipped", "duration")},
        "tests": tests,
    }
    if report.get("errors"):  # e.g. syntax errors, config errors: no test ran
        summary["global_errors"] = [_clean(e.get("message")) for e in report["errors"]]
    return summary


def run_playwright(
    spec: str, projects: list[str], retries: int = 0
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Run a spec file. Returns (raw JSON report or None, info dict with command/exit_code/error)."""
    try:
        spec_path = _resolve_spec(spec)
    except ValueError as e:
        return None, {"error": str(e)}

    unknown = [p for p in projects if p not in PLAYWRIGHT_PROJECTS]
    if unknown:
        return None, {"error": f"unknown projects {unknown}; allowed: {list(PLAYWRIGHT_PROJECTS)}"}

    cmd = [
        "npx", "playwright", "test",
        str(spec_path.relative_to(TARGET_REPO)),
        *[f"--project={p}" for p in projects],
        f"--retries={retries}",
        "--reporter=json",
    ]
    try:
        proc = subprocess.run(
            cmd,
            cwd=TARGET_REPO,
            capture_output=True,
            text=True,
            timeout=TEST_RUN_TIMEOUT_SECONDS,
            env={**os.environ, "FORCE_COLOR": "0"},
        )
    except subprocess.TimeoutExpired:
        return None, {"error": f"test run exceeded {TEST_RUN_TIMEOUT_SECONDS}s and was stopped"}

    info: dict[str, Any] = {"command": " ".join(cmd), "exit_code": proc.returncode}
    # Exit code 1 just means some test failed; the JSON report is still on stdout.
    try:
        return json.loads(proc.stdout), info
    except json.JSONDecodeError:
        info.update({
            "error": "Playwright did not produce a JSON report",
            "stdout_tail": _clean(proc.stdout[-2000:]),
            "stderr_tail": _clean(proc.stderr[-2000:]),
        })
        return None, info


def iter_tests(report: dict[str, Any]):
    """Yield (spec title, test dict) for every test in a raw JSON report."""
    def walk(suite: dict[str, Any]):
        for spec in suite.get("specs", []):
            for test in spec.get("tests", []):
                yield spec["title"], test
        for child in suite.get("suites", []):
            yield from walk(child)
    for suite in report.get("suites", []):
        yield from walk(suite)


@tool
def run_playwright_tests(spec: str, projects: list[str] | None = None) -> str:
    """Run one Playwright spec file in the target repo and return a JSON summary of the results.

    Args:
        spec: Path of the spec file, relative to the repo root, e.g. "e2e/example.spec.ts".
        projects: Browsers to run: any of "chromium", "firefox", "webkit". Defaults to ["chromium"].

    The summary has overall stats and, per test and browser: status ("expected" = passed,
    "unexpected" = failed, "flaky", "skipped"), error messages, test.step results and
    attachment paths (screenshots, traces).
    """
    report, info = run_playwright(spec, projects or ["chromium"])
    if report is None:
        return json.dumps(info)
    summary = summarize_report(report)
    summary.update(info)
    return json.dumps(summary, indent=2)
