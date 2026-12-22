"""Evaluate the reviewer on test files with known flaws.

    uv run python evals/reviewer/run_eval.py                 # model from E2E_REVIEWER_MODEL (default gpt-6.2-sol)
    E2E_REVIEWER_MODEL=anthropic:claude-opus-5-5 uv run python evals/reviewer/run_eval.py

Each fixture in fixtures/ is the add-todo test with one known flaw (or none, for
good.spec.ts). A case passes when the reviewer reaches the expected verdict, flags the
expected acceptance criterion, and (for best-practice flaws) reports a must_fix practice
finding in the expected area. On good.spec.ts, any must_fix finding is a false alarm.
Every case is one reviewer run, so this costs real tokens.
"""

import sys
from concurrent.futures import ThreadPoolExecutor

from e2e_test_gen import review_test
from e2e_test_gen.config import REVIEWER_MODEL

SPEC = "/specs/add-todo/task.md"
AC_ORDER = 'verify both todos are listed in that order'
AC_DONE = 'mark "Buy milk" as done'
AC_FILTER = 'verify the "completed" filter shows only "Buy milk"'

# fixture -> (expected verdict, criterion that must be flagged as not ok or None,
#             area of a must_fix practice finding that must be reported or None)
CASES = {
    "good": ("approve", None, None),
    "filter-weak": ("changes_requested", AC_FILTER, None),
    "order-weak": ("changes_requested", AC_ORDER, None),
    "mark-done-no-assert": ("changes_requested", AC_DONE, None),
    "topass-workaround": ("changes_requested", None, None),
    "css-locator": ("changes_requested", None, None),
    "missing-await": ("changes_requested", None, "playwright|typescript"),  # floating expect
    "non-retrying-assert": ("changes_requested", None, "playwright"),  # expect(await count())
    "ts-any": ("changes_requested", None, "typescript"),  # any, `!`, element handle
}


def check(name: str) -> tuple[str, bool, str]:
    expected_verdict, flagged_ac, practice_area = CASES[name]
    try:
        # Not saved: all cases review the same spec at once and would share one file name.
        review = review_test(SPEC, f"/fixtures/{name}.spec.ts", save_review=False)
    except Exception as e:  # report and keep going with the other cases
        return name, False, f"error: {e}"
    not_ok = [c.ac for c in review.criteria if c.verdict != "ok"]
    must_fix = [f for f in review.practice_findings if f.severity == "must_fix"]
    problems = []
    if review.verdict != expected_verdict:
        problems.append(f"verdict {review.verdict}, expected {expected_verdict}")
    if flagged_ac and flagged_ac not in not_ok:
        problems.append(f"didn't flag {flagged_ac!r}")
    if expected_verdict == "approve" and not_ok:
        problems.append(f"false alarm on {not_ok}")
    if expected_verdict == "approve" and must_fix:
        problems.append(f"false alarm: must_fix {[f.problem for f in must_fix]}")
    if practice_area and not any(f.area in practice_area.split("|") for f in must_fix):
        problems.append(f"no must_fix {practice_area} practice finding")
    detail = "; ".join(problems) or (
        f"flagged {not_ok or 'nothing'}"
        + (f", lint {review.lint_errors}" if review.lint_errors else "")
        + (f", issues {len(review.other_issues)}" if review.other_issues else "")
        + (f", must_fix {[f'{f.area}:{f.line}' for f in must_fix]}" if must_fix else "")
        + (f", suggestions {len(review.practice_findings) - len(must_fix)}"
           if len(review.practice_findings) > len(must_fix) else "")
    )
    return name, not problems, detail


def main() -> None:
    print(f"Reviewer model: {REVIEWER_MODEL}\n")
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(check, CASES))
    for name, ok, detail in results:
        print(f"{'✅' if ok else '❌'} {name:22} {detail}")
    passed = sum(ok for _, ok, _ in results)
    print(f"\n{passed}/{len(results)} cases passed")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
