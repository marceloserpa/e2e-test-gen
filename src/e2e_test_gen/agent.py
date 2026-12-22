"""M2: an orchestrator that delegates to three subagents: explorer, author, runner.

Each subagent gets only the tools, skills and write access its job needs:

| subagent | tools              | skills                | can write   |
|----------|--------------------|-----------------------|-------------|
| explorer | browser            | playwright-cli        | /scratch/   |
| author   | (files only)       | playwright-conventions| /e2e/       |
| runner   | run_playwright_tests, browser | playwright-conventions | /e2e/ |
| reviewer | lint_test, save_review | playwright-conventions| nothing (save_review writes its one file) |

The reviewer can read only the specs, /e2e/ and its skill: never the app's code.

The orchestrator has the file tools, `task` (to call subagents), and the
final_verification / update_spec_results tools (M3).
"""

import shutil

from deepagents import (
    FilesystemPermission,
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    SubAgent,
    create_deep_agent,
    register_harness_profile,
)
from deepagents.backends import CompositeBackend, FilesystemBackend
from langgraph.checkpoint.memory import InMemorySaver

from e2e_test_gen.browser_tool import browser
from e2e_test_gen.config import (
    BASE_URL,
    BROWSER_DIR,
    REVIEWS_DIR,
    SCRATCH_DIR,
    SKILLS_DIR,
    TARGET_REPO,
)
from e2e_test_gen.config import EVAL_FIXTURES_DIR
from e2e_test_gen.lint import lint_test
from e2e_test_gen.models import explorer_model, reviewer_model, strong_model
from e2e_test_gen.playwright_runner import run_playwright_tests
from e2e_test_gen.reviewer import REVIEWER_PROMPT, ReviewResult, make_save_review, run_timestamp
from e2e_test_gen.verification import final_verification, update_spec_results

FILESYSTEM_GUIDE = f"""\
## Filesystem
- `/` is the repository of the app under test (running at {BASE_URL}).
  Specs: `/specs/<feature>/task.md`. Tests: `/e2e/`.
- `/scratch/` holds notes shared between agents in this run (e.g. `/scratch/app-map.md`).
- `/browser/` holds files saved by the `browser` tool (snapshots, screenshots). Read-only.
- `/reviews/` holds the reviewer's feedback, one Markdown file per run. Read-only.
- `/skills/` holds skills. Read-only.
- Never try to change the app's code.
"""


def _write_only(*paths: str) -> list[FilesystemPermission]:
    """Permissions: never touch .env files; write only to `paths`; read anything else."""
    return [
        FilesystemPermission(operations=["read", "write"], paths=["/**/.env*"], mode="deny"),
        FilesystemPermission(operations=["write"], paths=list(paths), mode="allow"),
        FilesystemPermission(operations=["write"], paths=["/**"], mode="deny"),
    ]


# What the reviewer may read: the spec, the tests, its skill, and the eval's fixtures.
# Everything else, including the app's code, is denied. No writes at all.
# Each folder is listed twice: the folder itself (for ls/glob) and what is inside it.
REVIEWER_READABLE = [
    p for d in ("/specs", "/e2e", "/skills", "/fixtures") for p in (d, d + "/**")
]


def _reviewer_permissions() -> list[FilesystemPermission]:
    """First matching rule wins; ls/glob/grep results are filtered by the same rules."""
    return [
        FilesystemPermission(operations=["read", "write"], paths=["/**/.env*"], mode="deny"),
        FilesystemPermission(operations=["read"], paths=REVIEWER_READABLE, mode="allow"),
        FilesystemPermission(operations=["read", "write"], paths=["/**"], mode="deny"),
    ]


EXPLORER: SubAgent = {
    "name": "explorer",
    "description": (
        "Explores the running app in a real browser to find out how to perform and check "
        "each acceptance criterion. Give it the spec path and the list of acceptance criteria. "
        "It writes /scratch/app-map.md and returns a short summary. It does not write tests."
    ),
    "system_prompt": FILESYSTEM_GUIDE + """
You explore a web app so that another agent can write a Playwright test for it.
Use the `browser` tool; the `playwright-cli` skill explains its commands
(`playwright-cli fill e6 "x"` becomes browser(command="fill", arguments=["e6", "x"])).

For each acceptance criterion (AC) you are given:
1. Perform it by hand in the browser, starting from the app's home page.
2. Note every element you used: its role and accessible name, and the locator from the
   "Ran Playwright code" output (e.g. getByRole('button', { name: 'Add' })).
   Refs like e6 are useless outside this session; never write them down as locators.
3. Note what you observed that proves the AC (text shown, checkbox state, list order),
   plus anything surprising (timing, duplicate names that need `exact: true`).

Write everything to `/scratch/app-map.md`, one section per AC, titled with the AC text.
If an AC can't be performed in the app, say so in its section instead of guessing.
Always close the browser when done. Reply with a 3–5 line summary, not the whole map.
""",
    "model": explorer_model,  # Haiku 5.5; the other agents use Sonnet 5.5
    "tools": [browser],
    "skills": ["/skills/browser/"],
    "permissions": _write_only("/scratch/**"),
}

AUTHOR: SubAgent = {
    "name": "author",
    "description": (
        "Writes a Playwright TypeScript test file from a spec and the app map in "
        "/scratch/app-map.md. Give it the spec path and the target test path. It does not "
        "run tests or open a browser."
    ),
    "system_prompt": FILESYSTEM_GUIDE + """
You write Playwright TypeScript tests. Read the `playwright-conventions` skill first and
follow it exactly.

Inputs: the spec (`/specs/<feature>/task.md`) and `/scratch/app-map.md`, which holds the
locators and observations for each acceptance criterion (AC).
Output: the test file you are asked to write, with one `test.step` per AC whose title is
the AC text, copied exactly.

Use only locators that appear in the app map. If the map lacks something an AC needs,
write the best test you can and list the gap in your reply.
Reply with the file path and, per AC, one line on how it is checked.
""",
    "tools": [],
    "skills": ["/skills/testing/"],
    "permissions": _write_only("/e2e/**"),
}

RUNNER: SubAgent = {
    "name": "runner",
    "description": (
        "Runs a Playwright test file, and when it fails, fixes test bugs (up to 3 attempts) "
        "or reports app bugs. Give it the test path and the spec path. Returns pass/fail per "
        "acceptance criterion."
    ),
    "system_prompt": FILESYSTEM_GUIDE + """
You run and repair Playwright tests. Read the `playwright-conventions` skill before
changing a test.

1. Run the test with `run_playwright_tests` on the browsers you were asked for
   (default: chromium only).
2. If it passes, stop.
3. If it fails, decide whose bug it is, using the error, the spec, `/scratch/app-map.md`
   and, if needed, the app itself via `browser` (always close it afterwards):
   - test bug (wrong locator, missing wait, wrong test data): fix the test file and
     run again. At most 3 fix attempts in total.
   - app bug (the app doesn't do what the acceptance criterion says): stop. Never change
     an assertion to match wrong app behavior.
   - flaky (passes and fails with no change): report it.
   A failure in only one browser is usually a timing problem in the test (e.g. acting
   before the page is ready); fix it with web-first waits, not timeouts. After a fix,
   run on every browser you were asked for, so you don't break the others.

Reply with:
- per acceptance criterion: passed / failed (step titles are the AC texts)
- number of fix attempts and what you changed each time
- for failures: classification (test bug / app bug / flaky) and the essential error line
""",
    "tools": [run_playwright_tests, browser],
    "skills": ["/skills/testing/"],
    "permissions": _write_only("/e2e/**"),
}

def _reviewer_subagent(timestamp: str) -> SubAgent:
    """Built per run: its save_review tool writes /reviews/<spec name>-<timestamp>.md."""
    return {
        "name": "reviewer",
        "description": (
            "Reviews a test that already passes: does each test.step really prove its "
            "acceptance criterion, and does the file follow Playwright and TypeScript best "
            "practices? Give it the spec path and the test path. Returns JSON with "
            "verdict 'approve' or 'changes_requested' and findings per criterion, and saves "
            "the same feedback as this run's review file. It changes nothing else."
        ),
        "system_prompt": FILESYSTEM_GUIDE + REVIEWER_PROMPT,
        "model": reviewer_model,  # OpenAI gpt-6.2-sol by default (E2E_REVIEWER_MODEL)
        "tools": [lint_test, make_save_review(timestamp)],
        "skills": ["/skills/testing/"],
        "permissions": _reviewer_permissions(),
        "response_format": ReviewResult,
    }

ORCHESTRATOR_PROMPT = FILESYSTEM_GUIDE + """
You coordinate the generation and verification of an e2e test from a feature spec. You
do not use the browser or write tests yourself: you delegate with the `task` tool.

When asked to generate a test from `/specs/<feature>/task.md`:
1. Read the spec. List its acceptance criteria (ACs) word for word.
2. `task` → explorer: give it the spec path and the AC list.
3. `task` → author: give it the spec path, the target path `/e2e/<feature>.spec.ts`, and
   any gaps the explorer reported.
4. `task` → runner: give it the test path and the spec path (chromium).
5. If the runner says the app map was missing or wrong for an AC, you may send the
   explorer back once for that AC, then the author and runner again.
6. `task` → reviewer: give it the spec path and the test path. It returns JSON with a
   `verdict`, findings per AC, and Playwright/TypeScript practice findings.
   If the verdict is `changes_requested`: `task` → author with the reviewer's findings
   (criteria that aren't ok, with reason and fix; lint errors; other issues; must_fix
   practice findings, with line and fix), asking it to fix only those. Don't send
   `suggestion` findings. Then `task` → runner (chromium), then `task` → reviewer again.
   Do this fix round at most once. Keep the last review for step 9.
7. Call `final_verification` with the spec path. It runs the test on chromium, firefox
   and webkit, saves screenshots, and returns the status of every AC per browser.
8. If some AC failed in a browser, or `flaky_browsers` is not empty: `task` → runner
   once more, naming the browsers and the error, asking it to find the cause, fix the
   test if it is a test bug (a flaky test is a test bug unless the app itself is
   inconsistent), and run on all three browsers after any fix. Then call
   `final_verification` again. Do this at most once.
   If the runner changed the test here, the review from step 6 no longer applies:
   `task` → reviewer again and use that review in step 9 (report only, no fix round).
   Never report a review of a version of the test that is not the final one.
9. Call `update_spec_results` to write the spec's two sections:
   - Verification Results: start from `draft_verification_results` (keep its per-browser
     facts as they are). Under each failed AC, add one line with the classification
     (test bug / app bug / flaky) and the reason, from the runner's analysis. Under each
     AC the last review did not mark ok, add `  - ⚠️ review: <verdict>: <reason>`, even if
     it passed. End with the number of fix attempts and one line
     `- Review: approved` or `- Review: changes still requested`.
   - Evidences: use `draft_evidences` as is.
10. Final report: the test file path, pass/fail per AC and browser, the review verdict
    and the review file (`.e2e-gen/reviews/{review_file}`), fix attempts, and suspected
    app bugs.

When asked to verify the existing test for `/specs/<feature>/task.md`: skip steps 1–6
(don't explore, rewrite or review the test) and do steps 7–10. Leave out the Review line.

When asked only to run an existing test: `task` → runner, then report its results.
Don't change the spec.
"""


def _disable_general_purpose_subagent() -> None:
    # deep agents adds a "general-purpose" subagent by default that inherits the
    # orchestrator's setup. We want only our specialists, so turn it off for
    # Anthropic and OpenAI models (the reviewer can run on OpenAI via
    # E2E_REVIEWER_MODEL). Registering merges with the built-in profile.
    for provider in ("anthropic", "openai"):
        register_harness_profile(
            provider,
            HarnessProfile(general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False)),
        )


def _backend(with_fixtures: bool = False) -> CompositeBackend:
    """One virtual filesystem, several real places behind it."""
    routes = {
        "/scratch/": FilesystemBackend(root_dir=SCRATCH_DIR, virtual_mode=True),
        "/skills/": FilesystemBackend(root_dir=SKILLS_DIR, virtual_mode=True),
        "/browser/": FilesystemBackend(root_dir=BROWSER_DIR, virtual_mode=True),
        "/reviews/": FilesystemBackend(root_dir=REVIEWS_DIR, virtual_mode=True),
    }
    if with_fixtures:
        routes["/fixtures/"] = FilesystemBackend(root_dir=EVAL_FIXTURES_DIR, virtual_mode=True)
    return CompositeBackend(
        default=FilesystemBackend(root_dir=TARGET_REPO, virtual_mode=True), routes=routes
    )


def build_reviewer_agent(save_review: bool = True):
    """The reviewer on its own, for `e2e-test-gen review` and the reviewer eval.

    Same prompt, model, tools, permissions and output format as the reviewer subagent,
    plus /fixtures/ (test files with known flaws) mounted. One execution, one review file;
    the eval passes save_review=False, since it reviews the same spec several times at once.
    """
    _disable_general_purpose_subagent()
    return create_deep_agent(
        model=reviewer_model,
        tools=[lint_test, make_save_review(run_timestamp(), save=save_review)],
        system_prompt=FILESYSTEM_GUIDE
        + "- `/fixtures/` holds test files used to evaluate you. Read-only.\n"
        + REVIEWER_PROMPT,
        skills=["/skills/testing/"],
        backend=_backend(with_fixtures=True),
        permissions=_reviewer_permissions(),
        response_format=ReviewResult,
        name="reviewer",
    )


def build_agent(feature: str | None = None):
    """`feature` (e.g. "add-todo") only fills in the review file name in the final report."""
    _disable_general_purpose_subagent()

    BROWSER_DIR.mkdir(parents=True, exist_ok=True)
    REVIEWS_DIR.mkdir(parents=True, exist_ok=True)  # kept across runs, unlike /scratch/
    shutil.rmtree(SCRATCH_DIR, ignore_errors=True)  # fresh notes for every run
    SCRATCH_DIR.mkdir(parents=True)

    timestamp = run_timestamp()  # names this run's single review file
    review_file = (feature or "<spec name>") + f"-{timestamp}.md"
    return create_deep_agent(
        model=strong_model,
        # The orchestrator reads files, delegates, and does the final verification.
        # It edits the spec only through update_spec_results (two sections, nothing else).
        tools=[final_verification, update_spec_results],
        system_prompt=ORCHESTRATOR_PROMPT.replace("{review_file}", review_file),
        subagents=[EXPLORER, AUTHOR, RUNNER, _reviewer_subagent(timestamp)],
        backend=_backend(),
        permissions=_write_only("/scratch/**"),
        checkpointer=InMemorySaver(),
        name="orchestrator",
    )
