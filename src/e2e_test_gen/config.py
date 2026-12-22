"""Settings for the target project. Override with environment variables or .env."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Load .env before reading any setting below, whichever module imports config first.
load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=True)

TARGET_REPO = Path(
    os.environ.get("E2E_TARGET_REPO", PROJECT_ROOT.parent / "todo-list-playwright-lab")
).resolve()

BASE_URL = os.environ.get("E2E_BASE_URL", "http://localhost:3000")

# Text that only the target app's HTML contains. Proves we reached the right
# app and not some other process listening on the same port.
APP_MARKER = os.environ.get("E2E_APP_MARKER", 'aria-label="New todo"')

PLAYWRIGHT_PROJECTS = ("chromium", "firefox", "webkit")
TEST_RUN_TIMEOUT_SECONDS = 300

# Skills folder in this repo, mounted into the agent's filesystem at /skills/.
SKILLS_DIR = PROJECT_ROOT / "skills"

# playwright-cli writes snapshots and screenshots into its working directory.
# Mounted read-only into the agent's filesystem at /browser/.
BROWSER_DIR = PROJECT_ROOT / ".e2e-gen" / "browser"

# Model for the reviewer subagent: OpenAI's gpt-6.2-sol by default (needs OPENAI_API_KEY;
# the reviewer sends the spec and the test to OpenAI). A different model from the Claude
# models that write the tests, so the review is a second opinion. Any LangChain
# "provider:model" string works, e.g. "anthropic:claude-opus-5-5".
REVIEWER_MODEL = os.environ.get("E2E_REVIEWER_MODEL", "openai:gpt-6.2-sol")

# Test files with known flaws, used to evaluate the reviewer. Mounted at /fixtures/.
EVAL_FIXTURES_DIR = PROJECT_ROOT / "evals" / "reviewer" / "fixtures"

# Shared notes between subagents (e.g. the app map). Mounted at /scratch/.
# On disk so you can inspect it after a run; cleared at the start of each run.
SCRATCH_DIR = PROJECT_ROOT / ".e2e-gen" / "scratch"

# Review feedback written by the reviewer, one Markdown file per review. Mounted at
# /reviews/. Gitignored (under .e2e-gen/) and kept across runs.
REVIEWS_DIR = PROJECT_ROOT / ".e2e-gen" / "reviews"
# JSON records of each run's results and review, read by publish.py.
RESULTS_DIR = PROJECT_ROOT / ".e2e-gen" / "results"

# Branch of the target repo that `generate` starts from and opens the PR against.
BASE_BRANCH = os.environ.get("E2E_BASE_BRANCH", "main")

BROWSER_SESSION = "e2e-gen"
BROWSER_TIMEOUT_SECONDS = 60
