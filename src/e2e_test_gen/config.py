"""Settings for the target project. Override with environment variables or .env."""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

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

# Shared notes between subagents (e.g. the app map). Mounted at /scratch/.
# On disk so you can inspect it after a run; cleared at the start of each run.
SCRATCH_DIR = PROJECT_ROOT / ".e2e-gen" / "scratch"
BROWSER_SESSION = "e2e-gen"
BROWSER_TIMEOUT_SECONDS = 60
