"""CLI entry point.

  e2e-test-gen generate --text "add two todos..." # write specs/<feature>/task.md and the test, run, fix, open a PR
  e2e-test-gen generate --text "..." --no-pr     # same, but leave the files uncommitted
  e2e-test-gen verify specs/add-todo/task.md     # re-verify the existing test on all browsers, fix, fill results
  e2e-test-gen run e2e/example.spec.ts [--project chromium ...]
"""

import argparse
import sys
import uuid
from pathlib import PurePosixPath


class _Printer:
    """Print what each agent does, so you can follow the orchestrator and its subagents.

    With `subgraphs=True`, LangGraph tags every update with a namespace: empty for the
    orchestrator, a unique id for each subagent run. We learn which subagent an id belongs
    to from the orchestrator's `task(subagent_type=...)` calls, in order.
    """

    def __init__(self) -> None:
        self.pending: list[str] = []  # subagent types requested but not yet seen
        self.labels: dict[str, str] = {}

    def label(self, namespace: tuple[str, ...]) -> str:
        if not namespace:
            return "orchestrator"
        key = namespace[0]
        if key not in self.labels:
            self.labels[key] = self.pending.pop(0) if self.pending else key
        return self.labels[key]

    def __call__(self, namespace: tuple[str, ...], update: dict) -> None:
        who = self.label(namespace)
        indent = "  " if who == "orchestrator" else "      "
        for payload in update.values():
            if not isinstance(payload, dict):
                continue
            for msg in payload.get("messages", []) or []:
                if msg.type == "ai":
                    for call in getattr(msg, "tool_calls", []) or []:
                        if who == "orchestrator" and call["name"] == "task":
                            self.pending.append(call["args"].get("subagent_type", "?"))
                        args = str(call["args"])
                        args = args if len(args) < 200 else args[:200] + " …"
                        print(f"{indent}→ [{who}] {call['name']}({args})")
                elif msg.type == "tool":
                    text = str(msg.content).replace("\n", " ")
                    preview = text if len(text) < 200 else text[:200] + " …"
                    print(f"{indent}← [{who}] {msg.name}: {preview}")


def _build_request(args: argparse.Namespace) -> str:
    if args.command in ("generate", "verify"):
        spec = PurePosixPath(args.spec.lstrip("/"))
        if spec.parts[:1] != ("specs",) or spec.name != "task.md" or len(spec.parts) != 3:
            sys.exit(f"spec must look like specs/<feature>/task.md, got {args.spec!r}")
        feature = spec.parent.name
        if args.command == "verify":
            return (
                f"Verify the existing test /e2e/{feature}.spec.ts for the spec /{spec} on all browsers, "
                "fix test bugs if needed, update the spec's results, and report."
            )
        return (
            f"Generate a test from the spec /{spec}. Write it to /e2e/{feature}.spec.ts, "
            "verify it on all browsers, update the spec's results, and report."
        )
    projects = args.projects or ["chromium"]
    return f"Run the existing test {args.spec} on: {', '.join(projects)}. Report the results."


def review_test(spec: str, test: str | None = None, save_review: bool = True):
    """Run the reviewer on its own. Returns a ReviewResult. Used by the CLI and the eval.

    Saves .e2e-gen/reviews/<spec name>-<timestamp>.md unless save_review is False.
    """
    from e2e_test_gen.agent import build_reviewer_agent

    feature = PurePosixPath(spec.lstrip("/")).parent.name
    test = test or f"/e2e/{feature}.spec.ts"
    spec = "/" + spec.lstrip("/")
    result = build_reviewer_agent(save_review=save_review).invoke({
        "messages": [{"role": "user", "content": f"Review the test {test} against the spec {spec}."}]
    })
    return result["structured_response"]


def _review(args: argparse.Namespace) -> None:
    from e2e_test_gen.precheck import check_target_repo

    repo = check_target_repo()
    if not repo.ok:
        sys.exit(f"❌ {repo.name}: {repo.detail}")
    review = review_test(args.spec, args.test)
    icon = {"ok": "✅", "weak": "⚠️", "wrong": "❌", "missing": "❌"}
    print(f"\nVerdict: {review.verdict}\n{review.summary}\n")
    for c in review.criteria:
        print(f"{icon[c.verdict]} {c.verdict:7} {c.ac}")
        if c.verdict != "ok":
            print(f"    must catch: {c.bug_that_should_fail_it}\n    reason: {c.reason}")
            if c.fix:
                print(f"    fix: {c.fix}")
    for f in sorted(review.practice_findings, key=lambda f: f.severity != "must_fix"):
        where = f" (line {f.line})" if f.line else ""
        print(f"{'❌' if f.severity == 'must_fix' else '💡'} {f.area}{where}: {f.problem}\n    fix: {f.fix}")
    for e in review.lint_errors:
        print(f"❌ lint: {e}")
    for i in review.other_issues:
        print(f"⚠️ {i}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="e2e-test-gen", description="Generate and run Playwright e2e tests with a deep agent.")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate", help="generate a test from a scenario described in text")
    gen.add_argument("--text", required=True, help="the test scenario, in plain text")
    gen.add_argument("--no-pr", action="store_true", help="don't open a pull request with the test and evidence")
    ver = sub.add_parser("verify", help="re-verify the existing test for specs/<feature>/task.md and update its results")
    ver.add_argument("spec")
    run = sub.add_parser("run", help="run an existing test and report")
    run.add_argument("spec", help="e.g. e2e/example.spec.ts")
    run.add_argument("--project", action="append", dest="projects", choices=["chromium", "firefox", "webkit"])
    rev = sub.add_parser("review", help="review the existing test for specs/<feature>/task.md (changes nothing)")
    rev.add_argument("spec")
    rev.add_argument("--test", help="test to review instead of e2e/<feature>.spec.ts, e.g. /fixtures/order-weak.spec.ts")
    args = parser.parse_args()

    if args.command == "review":
        _review(args)
        return
    # Imported here so `--help` works without API keys or heavy imports.
    from e2e_test_gen.precheck import run_prechecks

    print("Pre-check:")
    open_pr = args.command == "generate" and not args.no_pr
    results = run_prechecks(pull_request=open_pr)
    for r in results:
        print(f"  {'✅' if r.ok else '❌'} {r.name}: {r.detail}")
    if not all(r.ok for r in results):
        print("Pre-check failed; agent not started (no tokens spent).")
        sys.exit(1)

    # After the pre-check, so no tokens are spent on a scenario if the app is down.
    if args.command == "generate":
        from e2e_test_gen.scenario import create_spec

        try:
            args.spec = create_spec(args.text)
        except ValueError as e:
            sys.exit(f"❌ {e}")
    request = _build_request(args)

    from e2e_test_gen.agent import build_agent
    from e2e_test_gen.browser_tool import close_session

    feature = PurePosixPath(args.spec.lstrip("/")).parent.name if args.command != "run" else None
    if args.command == "generate":
        from e2e_test_gen.records import clear_record

        for kind in ("results", "review"):  # only this run's facts may reach a PR
            clear_record(feature, kind)
    agent = build_agent(feature)
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 200}

    print(f"\nAgent: {request}")
    printer = _Printer()
    try:
        for namespace, update in agent.stream(
            {"messages": [{"role": "user", "content": request}]},
            config,
            stream_mode="updates",
            subgraphs=True,  # also stream what happens inside each subagent
        ):
            printer(namespace, update)
    finally:
        close_session()  # never leave a browser running, even after an error or Ctrl+C

    final = agent.get_state(config).values["messages"][-1]
    print("\nReport:\n" + final.text)

    if open_pr:
        from e2e_test_gen.publish import PublishError, publish

        try:
            url = publish(feature)
        except PublishError as e:
            sys.exit(f"❌ no pull request: {e}")
        print(f"\nPull request: {url}")
