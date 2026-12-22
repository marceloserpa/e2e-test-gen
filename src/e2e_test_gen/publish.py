"""The last step of `generate` (unless `--no-pr`): open a pull request in the target repo with the test and its evidence.

Plain code, no LLM: the agents can't push anything. Whether tests passed comes from the
JSON saved by `final_verification` and `save_review`, not from the text in task.md, which
the model partly writes.
"""

import html
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from e2e_test_gen.config import BASE_BRANCH, TARGET_REPO
from e2e_test_gen.records import file_hash, read_record
from e2e_test_gen.spec_file import section

ICON = {"passed": "✅", "failed": "❌", "not run": "⏭️", "missing": "⚠️"}


class PublishError(Exception):
    pass


def run(*command: str, stdin: str | None = None) -> str:
    """Run git or gh in the target repo and return its output."""
    try:
        done = subprocess.run(
            command, cwd=TARGET_REPO, input=stdin, capture_output=True, text=True, timeout=120
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PublishError(f"`{' '.join(command[:3])}` failed: {e}") from e
    if done.returncode != 0:
        raise PublishError(f"`{' '.join(command[:3])}` failed: {done.stderr.strip()}")
    return done.stdout.strip()


@dataclass
class PullRequest:
    feature: str
    title: str
    draft_reasons: list[str]
    results: dict
    spec: str  # text of task.md

    @property
    def test_file(self) -> str:
        return f"e2e/{self.feature}.spec.ts"

    @property
    def paths(self) -> list[str]:
        return [self.test_file, f"specs/{self.feature}"]


def prepare(feature: str) -> PullRequest:
    """Decide from the saved records whether there is a PR to open, and whether it is a draft."""
    test = TARGET_REPO / "e2e" / f"{feature}.spec.ts"
    spec_path = TARGET_REPO / "specs" / feature / "task.md"
    if not test.is_file():
        raise PublishError(f"no test file at {test}")
    results = read_record(feature, "results")
    if results is None:
        raise PublishError("there are no verification results for this run")
    if results["test_hash"] != file_hash(test):
        raise PublishError("the test changed after its last verification")

    reasons = []
    statuses = results["results"]
    failed = [ac for ac, by_browser in statuses.items() if any(s != "passed" for s in by_browser.values())]
    if failed:
        reasons.append(f"{len(failed)} of {len(statuses)} acceptance criteria did not pass")
    if results["flaky"]:
        reasons.append(f"flaky in {', '.join(results['flaky'])}")
    review = read_record(feature, "review")
    if review is None or review["test_hash"] != results["test_hash"]:
        reasons.append("the final version of the test was not reviewed")
    elif review["verdict"] != "approve":
        reasons.append("the reviewer still requests changes")

    spec = spec_path.read_text()
    heading = next((line for line in spec.splitlines() if line.startswith("#")), feature)
    return PullRequest(feature, f"Add e2e test: {heading.lstrip('# ').strip()}", reasons, results, spec)


def _no_mentions(text: str) -> str:
    """Text from the spec must not notify anyone: GitHub treats a bare @name as a mention."""
    return re.sub(r"(?<![\w`])@(?=\w)", "@\u200b", text)


def build_body(pr: PullRequest, repo_url: str, sha: str) -> str:
    browsers = list(next(iter(pr.results["results"].values())))
    lines = []
    if pr.draft_reasons:
        lines += [f"> ⚠️ **Draft:** {'; '.join(pr.draft_reasons)}.", ""]
    lines += [f"Adds `{pr.test_file}`, generated from this scenario.", ""]
    if requirements := section(pr.spec, "requirements"):
        lines += ["## Requirements", "", _no_mentions(requirements), ""]

    lines += ["## Results", "", f"| Acceptance criterion | {' | '.join(browsers)} |"]
    lines += ["|---" * (len(browsers) + 1) + "|"]
    for ac, by_browser in pr.results["results"].items():
        cells = " | ".join(ICON.get(by_browser[b], by_browser[b]) for b in browsers)
        lines.append(f"| {_no_mentions(ac).replace('|', chr(92) + '|')} | {cells} |")
    lines.append("")
    if pr.draft_reasons and (notes := section(pr.spec, "verification results")):
        lines += ["## Notes from the run", "", _no_mentions(notes), ""]

    # Pinned to the commit, so a later run can't change what this description shows.
    def image(shot: dict) -> list[str]:
        path = quote(f"specs/{pr.feature}/{shot['path']}")
        label = html.escape(f"{shot['browser']}: {shot['name']}")
        return [
            f"**{_no_mentions(label)}**",
            "",
            f'<img src="{repo_url}/blob/{sha}/{path}?raw=true" alt="{label}" width="600">',
            "",
        ]

    evidence = pr.results["evidence"]
    # Shown: one browser's steps and every failure. The rest is collapsed.
    shown = [s for s in evidence if s["browser"] == browsers[0] or s["name"] == "failure screenshot"]
    hidden = [s for s in evidence if s not in shown]
    if evidence:
        lines += ["## Evidence", ""]
        for shot in shown:
            lines += image(shot)
        if hidden:
            lines += ["<details>", "<summary>Other browsers</summary>", ""]
            for shot in hidden:
                lines += image(shot)
            lines += ["</details>", ""]
    lines += ["## Run it", "", f"`npx playwright test {pr.test_file}`"]
    return "\n".join(lines)


def _free_branch(feature: str) -> str:
    name, n = f"test/{feature}", 1
    candidate = name
    while run("git", "branch", "--list", candidate) or run("git", "ls-remote", "--heads", "origin", candidate):
        n += 1
        candidate = f"{name}-{n}"
    return candidate


def publish(feature: str) -> str:
    """Branch, commit, push and open the PR. Returns its URL."""
    pr = prepare(feature)
    files = run("git", "status", "--porcelain", "--untracked-files=all", "--", *pr.paths)
    if not files:
        raise PublishError("there is nothing new to commit")
    branch = _free_branch(feature)
    kind = "draft pull request" if pr.draft_reasons else "pull request"
    print(f"\n{kind.capitalize()}: {pr.title}\nBranch: {branch} -> {BASE_BRANCH}\n{files}")
    if pr.draft_reasons:
        print(f"Draft because: {'; '.join(pr.draft_reasons)}")
    repo_url = run("gh", "repo", "view", "--json", "url", "--jq", ".url")
    run("git", "switch", "-c", branch)
    run("git", "add", "--", *pr.paths)
    run("git", "commit", "-m", pr.title, "--", *pr.paths)
    # The files are safe in the commit now, so always go back, ready for the next run.
    try:
        sha = run("git", "rev-parse", "HEAD")
        run("git", "push", "-u", "origin", branch)
        create = ["gh", "pr", "create", "--base", BASE_BRANCH, "--head", branch, "--title", pr.title, "--body-file", "-"]
        if pr.draft_reasons:
            create.append("--draft")
        return run(*create, stdin=build_body(pr, repo_url, sha))
    except PublishError as e:
        raise PublishError(f"{e}\nYour files are committed on branch {branch} in {TARGET_REPO}.") from e
    finally:
        run("git", "switch", BASE_BRANCH)
