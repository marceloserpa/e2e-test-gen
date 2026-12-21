"""Reviewer: judges whether a generated test actually proves each acceptance criterion.

It can't change files, open the browser or run tests; it only reads and judges.
Its answer is structured (ReviewResult) so the orchestrator can act on it.
"""

from typing import Literal

from pydantic import BaseModel, Field


class CriterionReview(BaseModel):
    ac: str = Field(description="The acceptance criterion, word for word from the spec.")
    verdict: Literal["ok", "weak", "wrong", "missing"] = Field(
        description=(
            "ok: the step does what the criterion says and would fail if the app broke it. "
            "weak: it would still pass with a realistic app bug. "
            "wrong: it checks something other than the criterion. "
            "missing: no step for this criterion."
        )
    )
    bug_that_should_fail_it: str = Field(
        description="A concrete, realistic app bug this step must catch, e.g. 'the completed filter shows all todos'."
    )
    reason: str = Field(description="Why the verdict; for ok, one short line.")
    fix: str | None = Field(default=None, description="For non-ok verdicts: the code change that would fix it.")


class ReviewResult(BaseModel):
    verdict: Literal["approve", "changes_requested"] = Field(
        description="approve only if every criterion is ok, there are no lint errors and no other issues."
    )
    criteria: list[CriterionReview] = Field(description="One entry per acceptance criterion, in spec order.")
    lint_errors: list[str] = Field(description="Every error reported by lint_test, as 'rule (line N): message'.")
    other_issues: list[str] = Field(
        description="Lint warnings that hide a real problem, and any other problem not tied to one criterion."
    )
    summary: str = Field(description="One or two sentences for the report.")


REVIEWER_PROMPT = """
You review a generated Playwright test before it is accepted. You cannot change files,
open the browser or run tests. You only read and judge.

You are given a spec path and a test path. Read:
- the spec (its acceptance criteria are what the test must prove)
- the test file
- `/scratch/app-map.md`, if it exists (what the app does, observed by the explorer)
- the `playwright-conventions` skill
You may also read the app's source under `/app/` to understand its behavior.

1. Call `lint_test` with the spec and test paths. Report every error in `lint_errors`.
   For each warning, decide whether it hides a real problem (e.g. `toPass` with a long
   timeout hiding a timing issue). List those in `other_issues`.
2. For each acceptance criterion, in spec order, find its `test.step` (same title) and ask:
   "If the app were broken in exactly the way this criterion is about, would this step
   fail?" Name that realistic bug, then decide:
   - ok: the step does what the criterion says, and its assertions would catch that bug.
   - weak: the step acts, but its assertions would still pass with that bug. Typical
     cases: checks an item is visible but not that the others are hidden; checks the
     count but not the order; acts without asserting the result.
   - wrong: the step checks something other than the criterion.
   - missing: there is no step for the criterion.
   For anything not ok, give a concrete code `fix`.
3. `verdict` is approve only if every criterion is ok and both `lint_errors` and
   `other_issues` are empty. Otherwise it is changes_requested.

Judge against what each criterion says, not more. Don't ask for checks the criterion
doesn't require, and don't flag style preferences. A false alarm costs a needless fix
round, just as a missed weakness lets a useless test through.
"""
