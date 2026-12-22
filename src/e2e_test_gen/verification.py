"""Final verification: run the test on every browser, save evidence, write results into the spec.

This is deliberately plain code, used by the orchestrator through two tools:

- `final_verification(spec)`: runs `e2e/<feature>.spec.ts` on chromium, firefox and webkit,
  maps each `test.step` (titled with the AC text) back to the spec's acceptance criteria,
  saves the screenshots to `specs/<feature>/evidence/<browser>/`, and returns the results
  plus a draft of both spec sections.
- `update_spec_results(spec, verification_results, evidences)`: rewrites only the
  "Verification Results" and "Evidences" sections of the spec.

The agent decides *what to say* (e.g. "app bug" vs "test bug"); the code guarantees the
facts (which AC passed where) and that nothing else in the spec is touched.
"""

import base64
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

from e2e_test_gen.config import PLAYWRIGHT_PROJECTS
from e2e_test_gen.playwright_runner import _clean, iter_tests, run_playwright
from e2e_test_gen.records import clear_record, file_hash, write_record
from e2e_test_gen.spec_file import acceptance_criteria, replace_result_sections, resolve_spec

ICON = {"passed": "✅", "failed": "❌", "not run": "⏭️", "missing": "⚠️"}


def _slug(text: str, limit: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:limit].rstrip("-") or "step"


def _ac_status(ac: str, steps: dict[str, dict[str, Any]], test_failed: bool) -> tuple[str, str | None]:
    step = steps.get(ac)
    if step is None:
        # Steps after a failing one never run. If the test passed, the AC has no step at all.
        return ("not run", None) if test_failed else ("missing", None)
    if step.get("error"):
        return "failed", _clean(step["error"].get("message"), 400)
    return "passed", None


def _verify(spec: str) -> dict[str, Any]:
    spec_path, feature = resolve_spec(spec)
    acs = acceptance_criteria(spec_path.read_text())
    if not acs:
        return {"error": f"no acceptance criteria found in {spec}"}

    test_file = f"e2e/{feature}.spec.ts"
    clear_record(feature, "results")  # a failed run must not leave older results behind
    # One retry: a test that fails and then passes is reported as "flaky", not hidden.
    report, info = run_playwright(test_file, list(PLAYWRIGHT_PROJECTS), retries=1)
    if report is None:
        return {"error": info.get("error"), "details": info}

    evidence_dir = spec_path.parent / "evidence"
    shutil.rmtree(evidence_dir, ignore_errors=True)  # evidence always matches the latest run

    results = {ac: {} for ac in acs}
    errors: dict[str, dict[str, str]] = {ac: {} for ac in acs}
    test_errors: dict[str, list[str]] = {}
    flaky: dict[str, str] = {}  # browser -> error of the failed first attempt
    evidence: list[dict[str, str]] = []
    extra_steps: set[str] = set()

    for _, test in iter_tests(report):
        project = test.get("projectName")
        attempts = test.get("results") or [{}]
        last = attempts[-1]
        if test.get("status") == "flaky":
            first_errors = attempts[0].get("errors") or [{}]
            flaky[project] = _clean(first_errors[0].get("message"), 400).splitlines()[0] if first_errors[0] else ""
        test_failed = test.get("status") not in ("expected", "flaky")
        steps = {s.get("title"): s for s in last.get("steps", [])}
        extra_steps |= set(steps) - set(acs)

        for ac in acs:
            status, error = _ac_status(ac, steps, test_failed)
            results[ac][project] = status
            if error:
                errors[ac][project] = error
        if test_failed and last.get("errors"):
            test_errors[project] = [_clean(e.get("message"), 400) for e in last["errors"]]

        # Step screenshots come inline (base64 `body`); failure screenshots from
        # `screenshot: 'only-on-failure'` come as files (`path`).
        images = [
            a for a in last.get("attachments", [])
            if a.get("contentType", "").startswith("image/") and (a.get("body") or a.get("path"))
        ]
        for n, att in enumerate(images, start=1):
            ext = att["contentType"].split("/")[-1]
            name = att.get("name", "screenshot")
            if name == "screenshot" and att.get("path"):
                name = "failure screenshot"
            out = evidence_dir / project / f"{n:02d}-{_slug(name)}.{ext}"
            out.parent.mkdir(parents=True, exist_ok=True)
            if att.get("body"):
                out.write_bytes(base64.b64decode(att["body"]))
            elif Path(att["path"]).is_file():
                shutil.copyfile(att["path"], out)
            else:
                continue
            evidence.append({"browser": project, "name": name, "path": str(out.relative_to(spec_path.parent))})

    write_record(feature, "results", {
        "test_hash": file_hash(spec_path.parents[2] / test_file),
        "results": results,
        "flaky": flaky,
        "evidence": evidence,
    })

    run_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = []
    for ac in acs:
        per_browser = results[ac]
        overall = "passed" if per_browser and all(s == "passed" for s in per_browser.values()) else "failed"
        cells = " ".join(f"{b} {ICON.get(s, s)}" for b, s in per_browser.items())
        lines.append(f"- {ICON[overall]} {ac} — {cells}")
        for b, err in errors[ac].items():
            lines.append(f"  - {b}: {err.splitlines()[0] if err else ''}")
    for b, err in flaky.items():
        lines.append(f"- ⚠️ {b}: flaky (failed, then passed on retry): {err}")
    lines.append(f"- Test: `{test_file}` · run {run_at} · each browser retried once on failure")
    draft_results = "\n".join(lines)
    draft_evidences = "\n".join(
        [f"- [{e['browser']}: {e['name']}]({e['path']})" for e in evidence]
        + ["- HTML report: run `npx playwright show-report` in the app repo"]
    )

    out: dict[str, Any] = {
        "test_file": test_file,
        "run_at": run_at,
        "results": results,  # {ac: {browser: passed|failed|not run|missing}}
        "step_errors": {ac: e for ac, e in errors.items() if e},
        "evidence": evidence,
        "draft_verification_results": draft_results,
        "draft_evidences": draft_evidences,
    }
    if test_errors:
        out["test_errors"] = test_errors
    if flaky:
        out["flaky_browsers"] = flaky
    if extra_steps:
        out["steps_not_matching_any_ac"] = sorted(extra_steps)
    return out


@tool
def final_verification(spec: str) -> str:
    """Run the feature's test on chromium, firefox and webkit and collect the evidence.

    Args:
        spec: The spec path, e.g. "/specs/add-todo/task.md". The test must be at
            /e2e/<feature>.spec.ts, with one test.step per acceptance criterion.

    Each browser gets one retry on failure. Saves screenshots to
    /specs/<feature>/evidence/<browser>/ and returns JSON with the status of each
    acceptance criterion per browser ("passed", "failed", "not run" = an earlier step
    failed, "missing" = no step with that exact title), step errors, `flaky_browsers`
    (failed first, passed on retry), evidence paths, and draft text for the spec's
    "Verification Results" and "Evidences" sections.
    """
    try:
        return json.dumps(_verify(spec), indent=2, ensure_ascii=False)
    except ValueError as e:
        return json.dumps({"error": str(e)})


@tool
def update_spec_results(spec: str, verification_results: str, evidences: str) -> str:
    """Write the "Verification Results" and "Evidences" sections of a spec file.

    Args:
        spec: The spec path, e.g. "/specs/add-todo/task.md".
        verification_results: Markdown bullet list for the "Verification Results" section.
        evidences: Markdown bullet list for the "Evidences" section. Links are relative to
            the spec's folder, e.g. "evidence/chromium/01-add-two-todos.png".

    Only these two sections are replaced; the rest of the spec is kept unchanged.
    """
    try:
        path, _ = resolve_spec(spec)
    except ValueError as e:
        return f"Error: {e}"
    path.write_text(replace_result_sections(path.read_text(), verification_results, evidences))
    return f"Updated the Verification Results and Evidences sections of {spec}"
