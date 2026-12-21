"""`browser` tool: drives a real browser through `playwright-cli`, with guardrails.

The guardrails are what make this tool safe to run without human approval:
- every call goes to one named session (`-s=e2e-gen`); the agent can't pick another
- arguments are passed as a list, never through a shell, so nothing can be chained on
- only an explicit list of subcommands is allowed (no eval / run-code / route / storage writes)
- `open` / `goto` only accept URLs on the app's own origin
- only an explicit list of flags is allowed; `--filename` is reduced to a bare file name
  so files can only be written inside BROWSER_DIR
"""

import re
import subprocess
from urllib.parse import urljoin, urlparse

from langchain_core.tools import tool

from e2e_test_gen.config import BASE_URL, BROWSER_DIR, BROWSER_SESSION, BROWSER_TIMEOUT_SECONDS

ALLOWED_COMMANDS = {
    "open", "goto", "reload", "go-back", "go-forward",
    "snapshot", "find",
    "click", "dblclick", "fill", "type", "press", "check", "uncheck",
    "hover", "drag", "select",
    "mousemove", "mousedown", "mouseup",
    "screenshot", "console",
    "close",
}
ALLOWED_FLAGS = {"--submit", "--depth", "--max-results", "--regex", "--full-page", "--filename"}

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_MAX_OUTPUT_CHARS = 8000


def _same_origin(url: str) -> bool:
    base, target = urlparse(BASE_URL), urlparse(urljoin(BASE_URL, url))
    return (target.scheme, target.netloc) == (base.scheme, base.netloc)


def _check_args(command: str, args: list[str]) -> list[str]:
    """Validate and normalize arguments. Raises ValueError with a message for the agent."""
    if command not in ALLOWED_COMMANDS:
        raise ValueError(f"command {command!r} is not allowed. Allowed: {sorted(ALLOWED_COMMANDS)}")

    clean: list[str] = []
    for arg in args:
        if arg.startswith("-"):
            flag, _, value = arg.partition("=")
            if flag not in ALLOWED_FLAGS:
                raise ValueError(f"flag {flag!r} is not allowed. Allowed: {sorted(ALLOWED_FLAGS)}")
            if flag == "--filename":
                name = value.replace("\\", "/").rsplit("/", 1)[-1]
                if not name or name.startswith("."):
                    raise ValueError("--filename needs a plain file name, e.g. --filename=after-add.png")
                arg = f"--filename={name}"
        clean.append(arg)

    if command in ("open", "goto"):
        urls = [a for a in clean if not a.startswith("-")]
        if command == "goto" and not urls:
            raise ValueError("goto needs a URL")
        for url in urls:
            if not _same_origin(url):
                raise ValueError(f"only URLs on {BASE_URL} are allowed, got {url!r}")
        clean = [urljoin(BASE_URL, a) if not a.startswith("-") else a for a in clean]
    return clean


def _to_virtual_paths(text: str) -> str:
    """Rewrite file links in the CLI output so the agent can open them with read_file."""
    text = text.replace("](.playwright-cli/", "](/browser/.playwright-cli/")
    text = text.replace("](./", "](/browser/")
    text = re.sub(r"(?<![\w/])\.playwright-cli/", "/browser/.playwright-cli/", text)
    return text


def run_cli(command: str, args: list[str]) -> str:
    BROWSER_DIR.mkdir(parents=True, exist_ok=True)
    cmd = ["playwright-cli", f"-s={BROWSER_SESSION}", command, *args]
    try:
        proc = subprocess.run(
            cmd, cwd=BROWSER_DIR, capture_output=True, text=True, timeout=BROWSER_TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired:
        return f"Error: `{command}` took longer than {BROWSER_TIMEOUT_SECONDS}s and was stopped."
    out = _ANSI.sub("", (proc.stdout or "") + (proc.stderr or "")).strip()
    out = _to_virtual_paths(out)
    if len(out) > _MAX_OUTPUT_CHARS:
        out = out[:_MAX_OUTPUT_CHARS] + "\n…[output truncated; use `snapshot --filename=...` and read_file, or `find`]"
    return out or f"(no output, exit code {proc.returncode})"


@tool
def browser(command: str, arguments: list[str] | None = None) -> str:
    """Control a real browser (playwright-cli) to explore the app under test.

    This is how you run the `playwright-cli` commands from the playwright-cli skill:
    `playwright-cli click e15` becomes browser(command="click", arguments=["e15"]).
    The session is always the same, so the page state is kept between calls.

    Typical flow:
      browser("open", ["/"])                       # opens the app (relative URLs are resolved)
      browser("snapshot")                          # accessibility tree with refs like e6
      browser("fill", ["e6", "Buy milk", "--submit"])
      browser("check", ["e21"])
      browser("screenshot", ["--filename=after-add.png"])
      browser("close")

    Allowed commands: open, goto, reload, go-back, go-forward, snapshot, find, click,
    dblclick, fill, type, press, check, uncheck, hover, drag, select, mousemove,
    mousedown, mouseup, screenshot, console, close.
    Only URLs on the app's own origin can be opened. Files the CLI saves (snapshots,
    screenshots) are readable with read_file under /browser/.

    Each action prints the Playwright code it ran (e.g. getByRole(...)). Use those
    locators in tests; never use refs like e6 in a test.
    """
    try:
        clean = _check_args(command, list(arguments or []))
    except ValueError as e:
        return f"Error: {e}"
    return run_cli(command, clean)


def close_session() -> None:
    """Close the browser session; safe to call when it isn't open."""
    try:
        subprocess.run(
            ["playwright-cli", f"-s={BROWSER_SESSION}", "close"],
            cwd=BROWSER_DIR if BROWSER_DIR.exists() else None,
            capture_output=True, timeout=30,
        )
    except (subprocess.SubprocessError, OSError):
        pass
