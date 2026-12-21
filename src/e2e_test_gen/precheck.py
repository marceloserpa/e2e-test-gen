"""Checks that run before the agent starts. Plain code, no LLM, no tokens spent."""

import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass

from e2e_test_gen.config import APP_MARKER, BASE_URL, TARGET_REPO


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str


def check_target_repo() -> CheckResult:
    name = "target repo"
    if not (TARGET_REPO / "playwright.config.ts").is_file():
        return CheckResult(name, False, f"no playwright.config.ts in {TARGET_REPO} (set E2E_TARGET_REPO)")
    return CheckResult(name, True, str(TARGET_REPO))


def check_playwright_cli() -> CheckResult:
    name = "playwright-cli"
    if shutil.which("playwright-cli") is None:
        return CheckResult(name, False, "not found. Install it: npm install -g @playwright/cli@0.1.27")
    try:
        out = subprocess.run(
            ["playwright-cli", "--version"], capture_output=True, text=True, timeout=15, check=True
        )
    except (subprocess.SubprocessError, OSError) as e:
        return CheckResult(name, False, f"`playwright-cli --version` failed: {e}")
    return CheckResult(name, True, out.stdout.strip())


def check_app_running(timeout: float = 30.0) -> CheckResult:
    # The first request to `next dev` compiles the page, so allow a slow response.
    name = "app"
    hint = f"Start it with `yarn dev` in {TARGET_REPO}"
    try:
        with urllib.request.urlopen(BASE_URL, timeout=timeout) as resp:
            status = resp.status
            body = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return CheckResult(name, False, f"not reachable at {BASE_URL} ({e}). {hint}")
    if status != 200:
        return CheckResult(name, False, f"{BASE_URL} returned HTTP {status}. {hint}")
    if APP_MARKER not in body:
        return CheckResult(
            name, False, f"{BASE_URL} responded, but the page doesn't contain {APP_MARKER!r}: wrong app on this port?"
        )
    return CheckResult(name, True, f"{BASE_URL} is up")


def run_prechecks() -> list[CheckResult]:
    results = [check_target_repo(), check_playwright_cli()]
    if results[0].ok:
        results.append(check_app_running())
    return results
