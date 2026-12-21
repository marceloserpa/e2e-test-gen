"""CLI entry point.

  e2e-test-gen generate specs/add-todo/task.md   # explore, write e2e/add-todo.spec.ts, run, fix, fill results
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


def main() -> None:
    parser = argparse.ArgumentParser(prog="e2e-test-gen", description="Generate and run Playwright e2e tests with a deep agent.")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate", help="generate a test from specs/<feature>/task.md")
    gen.add_argument("spec")
    ver = sub.add_parser("verify", help="re-verify the existing test for specs/<feature>/task.md and update its results")
    ver.add_argument("spec")
    run = sub.add_parser("run", help="run an existing test and report")
    run.add_argument("spec", help="e.g. e2e/example.spec.ts")
    run.add_argument("--project", action="append", dest="projects", choices=["chromium", "firefox", "webkit"])
    args = parser.parse_args()
    request = _build_request(args)

    # Imported here so `--help` works without API keys or heavy imports.
    from e2e_test_gen.precheck import run_prechecks

    print("Pre-check:")
    results = run_prechecks()
    for r in results:
        print(f"  {'✅' if r.ok else '❌'} {r.name}: {r.detail}")
    if not all(r.ok for r in results):
        print("Pre-check failed; agent not started (no tokens spent).")
        sys.exit(1)

    from e2e_test_gen.agent import build_agent
    from e2e_test_gen.browser_tool import close_session

    agent = build_agent()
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
