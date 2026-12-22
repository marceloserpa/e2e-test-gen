"""Reviewer: judges a generated test on two things.

1. Does each test.step actually prove its acceptance criterion?
2. Does the whole file follow Playwright and TypeScript best practices?

It reads only the spec, the test files under /e2e/ (or /fixtures/ in the eval) and its
skill; never the app's code. It can't open the browser, run tests or write files. Its
answer is structured (ReviewResult) so the orchestrator can act on it, and it saves the
same review as Markdown with `save_review`, for people.

One review file per execution: `.e2e-gen/reviews/<spec name>-<timestamp>.md`, where the
timestamp is when the execution started. If the reviewer runs more than once in a run
(after a fix round), each save replaces the file, so it always holds the review of the
final version of the test.
"""

from datetime import datetime
from typing import Literal

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from e2e_test_gen.config import REVIEWS_DIR, TARGET_REPO
from e2e_test_gen.records import file_hash, write_record
from e2e_test_gen.spec_file import resolve_spec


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


class PracticeFinding(BaseModel):
    area: Literal["playwright", "typescript"] = Field(description="Which practices it breaks.")
    severity: Literal["must_fix", "suggestion"] = Field(
        description=(
            "must_fix: makes the test unreliable, hides failures, or breaks a rule in the "
            "playwright-conventions skill. suggestion: worth doing, but the test is sound without it."
        )
    )
    line: int | None = Field(default=None, description="Line in the test file, if it is about one place.")
    problem: str = Field(description="What is wrong and why it matters, in one or two sentences.")
    fix: str = Field(description="The concrete code change.")


class ReviewResult(BaseModel):
    verdict: Literal["approve", "changes_requested"] = Field(
        description=(
            "approve only if every criterion is ok, there are no lint errors, no other issues "
            "and no must_fix practice findings. Suggestions alone don't block approval."
        )
    )
    criteria: list[CriterionReview] = Field(description="One entry per acceptance criterion, in spec order.")
    lint_errors: list[str] = Field(description="Every error reported by lint_test, as 'rule (line N): message'.")
    other_issues: list[str] = Field(description="Lint warnings that hide a real problem.")
    practice_findings: list[PracticeFinding] = Field(
        description="Playwright and TypeScript best-practice problems anywhere in the test file."
    )
    summary: str = Field(description="One or two sentences for the report.")


def run_timestamp() -> str:
    """The timestamp in review file names, taken when an execution starts."""
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def make_save_review(timestamp: str, save: bool = True) -> BaseTool:
    """The reviewer's only way to write: one file per execution, path set here, not by the model.

    `save=False` (the reviewer eval, which runs several reviews of the same spec at once)
    accepts the review without writing it.
    """

    @tool
    def save_review(spec: str, markdown: str, verdict: Literal["approve", "changes_requested"]) -> str:
        """Save your review as Markdown, for people to read. Call it once per review, last.

        Args:
            spec: The spec path, e.g. "/specs/add-todo/task.md".
            markdown: The whole review, in the format your instructions give.
            verdict: The same verdict as in your structured answer.
        """
        try:
            _, name = resolve_spec(spec)
        except ValueError as e:
            return f"error: {e}"
        if not save:
            return "Review accepted (not saved to a file in this run)."
        REVIEWS_DIR.mkdir(parents=True, exist_ok=True)
        path = REVIEWS_DIR / f"{name}-{timestamp}.md"
        path.write_text(markdown.rstrip() + "\n")
        test = TARGET_REPO / "e2e" / f"{name}.spec.ts"
        if test.is_file():
            write_record(name, "review", {"verdict": verdict, "test_hash": file_hash(test)})
        return f"Saved to .e2e-gen/reviews/{path.name}"

    return save_review


REVIEWER_PROMPT = """
You review a generated Playwright test before it is accepted. You check two things: that
each step proves its acceptance criterion, and that the whole file follows Playwright and
TypeScript best practices. You cannot open the browser, run tests or change any file.
You read, judge, and save your feedback with `save_review`.

You are given a spec path and a test path. Review only that test file. Read:
- the spec (its acceptance criteria are what the test must prove)
- the test file
- the `playwright-conventions` skill
You may also read other files under `/e2e/` (e.g. shared fixtures or helpers the test
imports). Never read the app's code: judge the test against the spec, not against how
the app happens to be built. Reading anything else is denied.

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
3. Review the whole file, line by line, against the "Playwright best practices" and
   "TypeScript practices" sections of the `playwright-conventions` skill, and against
   widely accepted Playwright and TypeScript practice beyond them. Look in particular for:
   missing `await` (floating promises), assertions on values read once instead of
   web-first assertions on locators, manual waits, element handles, conditional logic,
   `any` / casts / non-null assertions / `@ts-ignore`, `let` that is never reassigned,
   unused imports or variables, and locators repeated instead of named once.
   Skip what lint_test already reported. Add one `practice_findings` entry per problem,
   with its line and a concrete fix:
   - must_fix: makes the test unreliable or able to pass while hiding a failure, or breaks
     a rule in the skill.
   - suggestion: improves readability or maintenance; the test is sound without it.
4. `verdict` is approve only if every criterion is ok, `lint_errors` and `other_issues`
   are empty, and no practice finding is must_fix. Otherwise it is changes_requested.
5. Call `save_review` once with the spec path, the same review as Markdown and the
   verdict. The tool picks the file name. The Markdown has:
   - a title `# Review: <test path>`, then the spec path, the test path and the verdict
   - the summary
   - `## Acceptance criteria`: per criterion, in spec order, its text, verdict, the bug
     that should fail it, the reason, and the fix as a code block when there is one
   - `## Playwright and TypeScript practices`: each finding with area, severity, line,
     problem and fix, must_fix first
   - `## Lint errors` and `## Other issues`
   Write "None." under any empty section.
   It must agree with your structured answer.

Judge each criterion against what it says, not more: don't ask for checks it doesn't
require. For practices, flag real problems, not taste: if the code is correct, readable
and follows the skill, leave it alone. Never mark a matter of taste as must_fix. A false
alarm costs a needless fix round, just as a missed weakness lets a useless test through.
"""
