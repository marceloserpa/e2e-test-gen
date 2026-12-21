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

# Model for the reviewer subagent. Any LangChain "provider:model" string works,
# e.g. "openai:<model>" (needs OPENAI_API_KEY and permission to send code to OpenAI).
REVIEWER_MODEL = os.environ.get("E2E_REVIEWER_MODEL", "anthropic:claude-opus-5-5")

# Test files with known flaws, used to evaluate the reviewer. Mounted at /fixtures/.
EVAL_FIXTURES_DIR = PROJECT_ROOT / "evals" / "reviewer" / "fixtures"

# Shared notes between subagents (e.g. the app map). Mounted at /scratch/.
# On disk so you can inspect it after a run; cleared at the start of each run.
SCRATCH_DIR = PROJECT_ROOT / ".e2e-gen" / "scratch"
BROWSER_SESSION = "e2e-gen"
BROWSER_TIMEOUT_SECONDS = 60
