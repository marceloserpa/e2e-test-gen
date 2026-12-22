# e2e-test-gen

POC for learning [LangChain Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview): an agent that takes a test scenario in plain text, saves it as a feature spec, generates a **Playwright + TypeScript** e2e test for it, runs the test, and writes the verification results and evidence back into the spec.

Target project: [`../todo-list-playwright-lab`](../todo-list-playwright-lab) (Next.js todo app with Playwright already installed).

## High level view

You describe a scenario in plain text. The tool writes the spec and the test, checks the test against the running app, and opens a pull request for you to review.

```mermaid
block-beta
    columns 7
    U("<b>You</b><br/>describe a scenario") space PRE("<b>Pre-check</b><br/>is the app running?") space D("<b>Draft spec</b><br/>text to criteria<br/>[model=sonnet5.5]") space W("<b>Save spec</b><br/>task.md")
    space:7
    REV("<b>Reviewer</b><br/>may send back once<br/>[model=gpt-6.2-sol]") space R("<b>Runner</b><br/>runs and fixes<br/>[model=sonnet5.5]") space A("<b>Author</b><br/>writes the test<br/>[model=sonnet5.5]") space E("<b>Explorer</b><br/>learns the app<br/>[model=haiku5.5]")
    space:7
    FINAL("<b>Final run</b><br/>3 browsers") space RES("<b>Evidence</b><br/>results, screenshots") space PUB("<b>Open PR</b><br/>unless --no-pr") space M("<b>You</b><br/>review and merge")

    U --> PRE
    PRE --> D
    D --> W
    W --> E
    E --> A
    A --> R
    R --> REV
    REV --> FINAL
    FINAL --> RES
    RES --> PUB
    PUB --> M

    classDef human fill:#ede9fe,stroke:#7c3aed,stroke-width:2px,color:#1f2937
    classDef code fill:#e0f2fe,stroke:#0284c7,stroke-width:2px,color:#1f2937
    classDef llm fill:#fef3c7,stroke:#d97706,stroke-width:2px,color:#1f2937
    classDef agent fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#1f2937
    class U,M human
    class PRE,W,FINAL,RES,PUB code
    class D llm
    class E,A,R,REV agent
```

🟣 you · 🔵 plain code · 🟡 one model call · 🟢 agents, coordinated by an orchestrator agent [model=sonnet5.5]

## What the agent does

```
specs/<feature>/task.md  ──▶  agent  ──▶  e2e/<feature>.spec.ts                 (generated test)
  Requirements                        ──▶  specs/<feature>/evidence/*.png       (screenshots)
  Acceptance criteria                 ──▶  specs/<feature>/task.md              (results filled in)
  Verification Results  (empty)
  Evidences             (empty)
```

0. **Pre-check** (plain code, no LLM) that the app is running; stop with a clear message if it isn't.
1. **Read** the spec and split it into acceptance criteria (ACs).
2. **Explore** the running app to find how each AC is performed and checked.
3. **Generate** `e2e/<feature>.spec.ts`, with one `test.step` per AC and a screenshot attached to each step.
4. **Run** the test and fix it if the test itself is wrong (never the app).
5. **Report** by filling in `Verification Results` and `Evidences` in the same `task.md`.

## Input: a scenario in text

```bash
uv run e2e-test-gen generate --text "Add two todos, mark the first as done, and check that the Active filter only shows the second"
```

After the pre-check, Claude Sonnet 5.5 turns the text into a spec. It is printed and written to `specs/<feature>/task.md` without asking; the agents start from that file. An existing spec or test is never overwritten (the new one is named `<feature>-2`, and so on). Check the acceptance criteria in the PR, because they define what "passing" means. `generate` doesn't read an existing spec file: `verify` and `review` do.

### The pull request

`generate` commits the test and `specs/<feature>/` to `test/<feature>` in the target repo, pushes it and opens a PR against `main` (`E2E_BASE_BRANCH`) without asking. The repo then goes back to `main`. The description has the requirements, a results table per browser and the screenshots. To skip it and leave the files uncommitted:

```bash
uv run e2e-test-gen generate --text "..." --no-pr
```

- **Before any tokens are spent:** `gh` must be logged in, and the target repo must have an `origin` remote, no uncommitted changes, and `main` checked out and in sync. `--no-pr` skips these checks.
- **Draft PR:** if a criterion failed or is flaky, or the final test wasn't approved by the reviewer.
- **No PR:** if there is no test file or no verification results for this version of it.
- **Plain code, no agent:** results come from JSON records in `.e2e-gen/results/`, not from the text in `task.md`.

## Spec format

A spec is `specs/<feature>/task.md` in the target repo, for example `specs/drag-n-drop/task.md`:

```markdown
# Allow sort items using drag-n-drop

**Requeriments**
- user must to click and hold the mouse
- move and drop in the new location
- other items must to adjust

**acceptance criteria**
- create a todo-list with 5 elements
- must the 4th to 1st
- verify if the order was repected

**Verification Results:**
-

**Evidences:**
-
```

The agent writes **only** the last two sections and leaves everything above them unchanged.

## Architecture

| Agent | Tools | Reads | Writes |
|---|---|---|---|
| **Orchestrator** | `task`, file tools, `final_verification`, `update_spec_results` | `task.md` | `/scratch/`; the spec's two result sections, only through `update_spec_results` |
| **Explorer** subagent (Claude Haiku 5.5; the orchestrator, author and runner use Claude Sonnet 5.5) | `browser` tool (wraps `playwright-cli`, `localhost:3000` only) + `playwright-cli` skill | running app | `/scratch/app-map.md` only |
| **Author** subagent | file tools + `playwright-conventions` skill (no browser, can't run tests) | `task.md`, app map | `/e2e/**` only |
| **Runner/healer** subagent | `run_playwright_tests`, `browser` (to re-check the app), file tools + `playwright-conventions` skill | JSON results, error messages, app map | `/e2e/**` only |
| **Reviewer** subagent (OpenAI `gpt-6.2-sol`, set by `E2E_REVIEWER_MODEL`) | `lint_test`, `save_review`, file tools + `playwright-conventions` skill | only the spec, `/e2e/` and its skill (never the app's code) | nothing; `save_review` writes its one review file |

Each subagent's tools, skills and write permissions are set separately in `agent.py`, so these limits are enforced, not just requested in the prompt. deep agents' default `general-purpose` subagent is turned off (it would inherit the orchestrator's setup and be a way around the limits).

### Overall flow

```mermaid
flowchart TD
    U["User: --text scenario"] --> PRE{"Pre-check: playwright-cli installed, GET localhost:3000 returns 200 and page has the New todo input?"}
    PRE -- no --> STOP["Stop: ask user to run yarn dev - no tokens spent"]
    PRE -- yes --> D["Draft spec from the text<br/><i>one call to Claude Sonnet 5.5</i>"]
    D --> W["Write specs/feature/task.md"]
    W --> O
    O["Orchestrator: parse requirements + acceptance criteria<br/><i>Claude Sonnet 5.5</i>"]

    O -->|"task()"| E["Explorer subagent - playwright-cli on localhost:3000<br/><i>Claude Haiku 5.5</i>"]
    E --> AM[("/scratch/app-map.md: elements, labels, states per AC")]
    AM --> A["Author subagent - playwright-conventions skill<br/><i>Claude Sonnet 5.5</i>"]
    A --> T[("e2e/feature.spec.ts - one test.step per AC + screenshot")]
    T --> R["Runner / healer subagent<br/><i>Claude Sonnet 5.5</i>"]

    R --> RUN["run_playwright_tests: chromium only"]
    RUN --> RES{"All steps pass?"}
    RES -- no --> CLS{"Classify failure"}
    CLS -- "test bug and attempts left" --> FIX["edit_file: fix spec"] --> RUN
    CLS -- "app bug / flaky / attempts exhausted" --> FINAL
    RES -- yes --> REV["Reviewer subagent - lint_test + does each step prove its AC?<br/><i>OpenAI gpt-6.2-sol</i>"]
    REV -- "changes requested (once)" --> A
    REV -- approve --> FINAL["run_playwright_tests: chromium + firefox + webkit"]

    FINAL --> EV[("specs/feature/evidence/*.png")]
    FINAL --> O
    O --> WR["Fill Verification Results + Evidences in task.md"]
    WR --> OUT["Updated task.md + generated test"]
    OUT -- "unless --no-pr" --> PUB["Commit, push and open a PR in the target repo"]

    classDef agent fill:#c8e6c9,stroke:#2e7d32,color:#000
    classDef code fill:#e3f2fd,stroke:#1565c0,color:#000
    class O,E,A,R,REV agent
    class D llm
    class PRE,STOP,W,PUB code
    classDef llm fill:#fff9c4,stroke:#f9a825,color:#000
```

Green boxes are agents; the yellow box is a single model call, not an agent; blue boxes are plain code with no LLM involved.

### Pre-check: is the app running?

Runs in the CLI entry point **before** the agent is invoked:

0. `playwright-cli --version` succeeds; otherwise stop and print how to install it.
1. `GET http://localhost:3000` with a ~30 s timeout (the first request to `next dev` compiles the page and can be slow).
2. Pass only if the response is HTTP 200 **and** the HTML contains `aria-label="New todo"`, which proves it's this app and not another process on port 3000.
3. On failure, stop and print how to start the app (`yarn dev` in the target repo).

Fail fast instead of starting the app automatically: managing a background dev server isn't worth it for the POC. Test runs are covered separately by Playwright's `webServer` with `reuseExistingServer: true`. Later options: move the check into a `before_agent` middleware hook (so it also runs from LangGraph Studio), and add a `check_app_health` tool the agent can call if the app stops in the middle of a run.

### Browser access: `playwright-cli` (no MCP)

MCP is not allowed, so the explorer drives the browser with [`playwright-cli`](https://github.com/microsoft/playwright-cli) (`@playwright/cli`). Each command is a short shell call against a long-lived browser session, and big page data goes to files instead of into the model's context:

```bash
playwright-cli -s=e2e-gen open http://localhost:3000
playwright-cli -s=e2e-gen snapshot --filename=snap.yml   # accessibility tree with element refs (e21, e35...)
playwright-cli -s=e2e-gen fill e12 "Item 1" --submit
playwright-cli -s=e2e-gen drag e40 e21                    # try the drag-n-drop before writing the test
playwright-cli -s=e2e-gen screenshot --filename=after-drag.png
playwright-cli -s=e2e-gen close
```

**How the agent calls it.** Not through the generic `execute` tool, which would need approval on every call. Instead, a custom `browser(command, args)` tool:

- always prefixes `playwright-cli -s=e2e-gen`, so every call goes to one named session
- passes arguments as a list (no shell), so nothing can be chained onto the command
- allows only an explicit list of subcommands: `open`, `goto`, `snapshot`, `find`, `click`, `fill`, `type`, `press`, `check`, `uncheck`, `hover`, `drag`, `select`, `screenshot`, `close`
- rejects `open`/`goto` to any URL outside `http://localhost:3000`
- blocks `eval`, `run-code`, `route`, cookie and storage writes, because they run arbitrary code or change app state outside the user flow

With those limits, the tool needs no approval.

**The explorer's skill.** `playwright-cli install --skills` generates a `SKILL.md` that explains the commands. The explorer loads it through deep agents' `skills` parameter, Our own `playwright-conventions` skill goes to the author and the runner. They live in `skills/browser/` and `skills/testing/` in this repo, which a `CompositeBackend` mounts read-only at `/skills/`; each subagent's `skills` setting points at only its own folder. The generated skill loads as-is (confirmed in M1).

**From refs to locators.** Snapshot refs such as `e21` only work within the current session, so they must never appear in a test. The explorer records each element's **role and accessible name** from the snapshot (e.g. `checkbox "Mark \"Item 1\" as done"`) in the app map, and the author turns those into `getByRole` / `getByLabel` locators.

**Cleanup.** The CLI entry point runs `playwright-cli -s=e2e-gen close` when the run ends, including when it fails.

### Mapping acceptance criteria to results

Each AC becomes one `test.step` whose name is the AC text. The JSON reporter returns pass/fail per step, so each AC gets its own result per browser:

```markdown
**Verification Results:**
- ✅ create a todo-list with 5 elements — chromium ✅ firefox ✅ webkit ✅
- ✅ must the 4th to 1st — chromium ✅ firefox ✅ webkit ✅
- ❌ verify if the order was repected — chromium ✅ firefox ❌ webkit ✅
  - firefox: expected order [D, A, B, C, E], got [A, B, C, D, E]
  - classification: suspected app bug (drop not handled in Firefox)
- Test: `e2e/drag-n-drop.spec.ts` · run 2026-12-21 · 2 heal attempts

**Evidences:**
- [after creating 5 items](evidence/01-five-items.png)
- [after drag 4th → 1st](evidence/02-after-drag.png)
- HTML report: `playwright-report/index.html`
```

Screenshots are copied into `specs/<feature>/evidence/<browser>/` so they are versioned with the spec. The `test-results/` folder is overwritten on each run.

How it's split between code and agent:

- **Code (`final_verification` tool):** runs the test on all 3 browsers with one retry, maps each `test.step` back to its AC by exact title, saves the step screenshots (sent as base64 in the JSON report) and failure screenshots (`screenshot: 'only-on-failure'`), and drafts both sections. An AC is `passed`, `failed`, `not run` (an earlier step failed) or `missing` (no step has that exact title). A test that fails and then passes on retry is reported as **flaky**, not hidden.
- **Agent (orchestrator):** if anything failed or was flaky, sends the runner back once with the failing browsers, verifies again, then adds the classification (test bug / app bug / flaky) to the draft.
- **Code (`update_spec_results` tool):** replaces only the two sections; everything above them stays byte for byte.

### Reviewer: does the test prove the spec, and is it well written?

A passing test isn't necessarily a good one: an assertion can be too weak to catch the bug the acceptance criterion is about. Two layers check for that after the runner gets a pass:

1. **`lint_test` (code, no LLM):** fixed rules. Errors: `waitForTimeout`, CSS/XPath locators, snapshot refs, hard-coded URLs, `.only`, `expect` inside `try`, a criterion with no step of the same title. Warnings: `toPass`, custom timeouts, `.first()/.nth()`, `force: true`.
2. **`reviewer` subagent (OpenAI `gpt-6.2-sol`):** a different model family from the Claude models that write the test, so it is a second opinion rather than the author grading itself. It changes nothing in the spec, test or app. For each criterion it names a realistic app bug the step must catch, then rates the step `ok`, `weak`, `wrong` or `missing`, with a code fix. It also reviews the whole file against Playwright and TypeScript best practices (the "Playwright best practices" and "TypeScript practices" sections of the `playwright-conventions` skill, and general practice beyond them): missing `await`, non-retrying assertions, manual waits, element handles, `any`, casts and `!`, unused code, and so on. Each practice finding is `must_fix` (makes the test unreliable or breaks a skill rule; blocks approval and goes to the author in the fix round) or `suggestion` (reported only). Its answer is structured (`ReviewResult`, via `response_format`), so the orchestrator can act on it. It reviews only the test it is given and may read only the spec, the files under `/e2e/` and its skill; reading the app's code (or anything else) is denied, so it judges the test against the spec, not the implementation. It saves the same feedback as Markdown with `save_review`: one file per execution, `.e2e-gen/reviews/<spec name>-<timestamp>.md` (gitignored), where the timestamp is when the run started. A re-review in the same run replaces that file, so it always matches the final test. The reviewer eval doesn't save files.

On `changes_requested`, the orchestrator sends the findings to the author once, then the runner and reviewer again. If the test changes later (a fix after the 3-browser run), the reviewer runs again so the spec never reports a review of an older version. Criteria still flagged go into Verification Results as `⚠️ review: …`.

**Evaluating the reviewer:** `evals/reviewer/fixtures/` has the add-todo test once without flaws and 8 times with one known flaw each: 5 about the criteria (weak filter check, order not checked, no assertion after marking done, `toPass` workaround, CSS locator) and 3 about practices (a floating `expect` with no `await`, `expect(await items.count())` instead of a web-first assertion, `any` plus a non-null-asserted element handle). `run_eval.py` checks the verdict, that the right criterion is flagged, that the practice flaws get a `must_fix` finding in the right area, and that the flawless test gets no `must_fix` finding. `gpt-6.2-sol` scores 9/9 in about 40 seconds. (Claude Opus 5.5, the earlier default, scored 6/6 on the first 6 cases, before the practice review was added; it hasn't been run on the new ones.) To compare another model:

```bash
uv run python evals/reviewer/run_eval.py
E2E_REVIEWER_MODEL=anthropic:claude-opus-5-5 uv run python evals/reviewer/run_eval.py
```

## Rules and approval

| Action | Allowed? |
|---|---|
| Write `e2e/**` | Yes, no approval |
| Write `specs/<feature>/task.md` (only the Verification Results and Evidences sections) and `specs/<feature>/evidence/**` | Yes, no approval |
| Write anywhere else in the target repo (e.g. `app/**`, `playwright.config.ts`) | **Blocked** by filesystem permissions, so the healer can never "fix" the app |
| `browser(command, args)`: wraps `playwright-cli` with the subcommand and URL allowlists above | Yes, no approval |
| `run_playwright_tests(spec, projects)`: a custom tool that builds `npx playwright test <spec> --project=... --reporter=json` itself | Yes, no approval |
| `execute` (any shell command; rarely needed, e.g. `npx playwright install` when browsers are missing) | **Human approval required** |

Approval (`interrupt_on`) is set per tool, not per command. That's why test runs go through the narrow custom tool and only the generic shell needs a human.

```mermaid
sequenceDiagram
    box #c8e6c9 Agent
        participant Ag as Orchestrator (Claude Sonnet 5.5)
    end
    participant MW as Approval middleware
    participant CP as Checkpointer
    participant H as You (CLI)
    participant SH as Shell

    Ag->>MW: execute("npx playwright install")
    MW->>CP: save graph state
    MW-->>H: interrupt, show command
    H->>MW: resume with approve / edit / reject
    alt approve or edit
        MW->>SH: run command
        SH-->>Ag: output
    else reject
        MW-->>Ag: "rejected by user", agent re-plans
    end
```

## Prerequisites (one-time, done by hand)

Install `playwright-cli` (version pinned for reproducibility) and generate its skill:

```bash
npm install -g @playwright/cli@0.1.27
# The skill is already in skills/playwright-cli/ (generated with 0.1.22).
# To regenerate it, run `playwright-cli install --skills` in an empty folder and copy
# .claude/skills/playwright-cli/ here. Don't run it in this repo's root: it would also
# install the skill into .claude/ for Claude Code.
```

In the target repo's `playwright.config.ts`:

- set `use.baseURL` to `http://localhost:3000`
- enable `webServer` with `yarn dev`, `url: 'http://localhost:3000'` and `reuseExistingServer: true`
- set `use.screenshot` to `'only-on-failure'`, so failures have evidence

Every test run then starts the app on its own, and the explorer and the tests use the same URL.

## Running it

```bash
# in ../todo-list-playwright-lab
yarn dev

# in this repo
uv run e2e-test-gen generate --text "add a todo and ..."    # write the spec and test, run, fix, fill results, open a PR
uv run e2e-test-gen verify specs/add-todo/task.md          # re-verify the existing test on 3 browsers, fix, fill results
uv run e2e-test-gen review specs/add-todo/task.md          # review the existing test, change nothing
uv run e2e-test-gen review specs/add-todo/task.md --test /fixtures/order-weak.spec.ts
uv run e2e-test-gen run e2e/add-todo.spec.ts                # run an existing test (chromium)
uv run e2e-test-gen run e2e/add-todo.spec.ts --project chromium --project firefox --project webkit
```

Settings (env vars or `.env`): `ANTHROPIC_API_KEY` (orchestrator, explorer, author, runner), `OPENAI_API_KEY` (reviewer; it sends the spec and the test to OpenAI), `E2E_REVIEWER_MODEL` (default `openai:gpt-6.2-sol`; any LangChain `provider:model`, e.g. `anthropic:claude-opus-5-5`), `E2E_TARGET_REPO` (default `../todo-list-playwright-lab`), `E2E_BASE_URL` (default `http://localhost:3000`), `E2E_APP_MARKER`.

Code layout (`src/e2e_test_gen/`):

| File | What it does |
|---|---|
| `__init__.py` | CLI: runs the pre-check, then streams the agent's tool calls and prints the final report |
| `precheck.py` | Target repo exists, `playwright-cli` installed, app up and the right one |
| `playwright_runner.py` | `run_playwright_tests` tool: runs one spec, turns Playwright's JSON report into a compact summary |
| `verification.py` | `final_verification` and `update_spec_results` tools (M3) |
| `scenario.py` | `generate`: drafts `task.md` from plain text and writes it |
| `publish.py` | End of `generate`: branch, commit, push and open the PR |
| `records.py` | JSON records of results and review that `publish.py` trusts |
| `spec_file.py` | Parses acceptance criteria from `task.md` and replaces only the result sections |
| `lint.py` | `lint_test` tool: fixed rules for generated tests |
| `reviewer.py` | Reviewer prompt and its structured output (`ReviewResult`) |
| `browser_tool.py` | `browser` tool: wraps `playwright-cli` with the command, flag and URL allowlists |
| `agent.py` | Orchestrator plus the explorer, author and runner subagents, each with its own tools, skills and write permissions; `CompositeBackend` |
| `config.py`, `models.py` | Settings and model setup |

Agent filesystem (`CompositeBackend`):

| Virtual path | Real location | Access |
|---|---|---|
| `/` | target repo | read; write only `/e2e/**` |
| `/scratch/` | `.e2e-gen/scratch/` in this repo, cleared at the start of each run (read `app-map.md` there after a run) | write: orchestrator and explorer |
| `/skills/` | `skills/` in this repo (`browser/`, `testing/`) | read |
| `/browser/` | `.e2e-gen/browser/` (playwright-cli snapshots and screenshots) | read |
| `/reviews/` | `.e2e-gen/reviews/` (one review per run, `<spec name>-<timestamp>.md`, kept across runs) | read; written only by the reviewer's `save_review` tool |

## Milestones

| # | Goal |
|---|---|
| M0 ✅ | Single deep agent: run the existing `e2e/example.spec.ts` through `run_playwright_tests` and print the parsed results |
| M1 ✅ | Add the `browser` tool (playwright-cli) and its skill; generate and run a test for a simple spec (e.g. add todo / mark as done) |
| M2 ✅ | Split into explorer, author and runner subagents; add the `playwright-conventions` skill and write permissions |
| M3 ✅ | Heal loop and final run on all 3 browsers (one retry, flaky detection); fill in `Verification Results` / `Evidences` in `task.md` with screenshots in `specs/<feature>/evidence/` |
| Reviewer ✅ | `lint_test` + `gpt-6.2-sol` reviewer subagent in the loop; reviewer eval (9/9, incl. Playwright/TypeScript practice cases) |
| M4 | `specs/drag-n-drop` end to end. Evals: do the tests catch a deliberately broken app |
