"""Turn a scenario written in plain text into `specs/<feature>/task.md`.

This runs before the agent, as plain code around one model call: the agents still start
from a spec file, and the orchestrator still can't write to /specs/ beyond the two result
sections. The user confirms the spec before it is written, because its acceptance criteria
define what "passing" means.
"""

from pydantic import BaseModel, Field

from e2e_test_gen.config import TARGET_REPO
from e2e_test_gen.models import strong_model

PROMPT = """\
Turn the test scenario below into a spec for a browser e2e test.
- Acceptance criteria are the steps and checks, in execution order, one sentence each.
- Keep the user's test data and expected results exactly as written.
- Don't add steps or checks the user didn't ask for. Requirements describe only what the
  scenario says about how the app should behave.
- Write in the language of the scenario.

Scenario:
"""


class Scenario(BaseModel):
    feature: str = Field(
        pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$",
        max_length=40,
        description="short kebab-case name in English, e.g. add-todo",
    )
    title: str
    requirements: list[str]
    acceptance_criteria: list[str] = Field(min_length=1)


def _one_line(text: str) -> str:
    """Specs are parsed line by line, so no value may span lines."""
    return " ".join(text.split())


def render_spec(scenario: Scenario) -> str:
    def bullets(items: list[str]) -> str:
        return "\n".join(f"- {_one_line(i)}" for i in items)

    return (
        f"# {_one_line(scenario.title)}\n\n"
        f"**Requirements**\n\n{bullets(scenario.requirements)}\n\n"
        f"**acceptance criteria**\n\n{bullets(scenario.acceptance_criteria)}\n\n"
        "**Verification Results:**\n\n-\n\n"
        "**Evidences:**\n\n-\n"
    )


def _free_feature_name(name: str) -> str:
    """`name`, or `name-2`, `name-3`...: never overwrite an existing spec or test."""
    candidate, n = name, 1
    while (TARGET_REPO / "specs" / candidate).exists() or (
        TARGET_REPO / "e2e" / f"{candidate}.spec.ts"
    ).exists():
        n += 1
        candidate = f"{name}-{n}"
    return candidate


def create_spec(text: str) -> str:
    """Draft a spec from `text`, ask the user to confirm, write it.

    Returns its path relative to the target repo. Raises ValueError if nothing was written.
    """
    if not text.strip():
        raise ValueError("the scenario is empty")
    scenario = strong_model.with_structured_output(Scenario, method="json_schema").invoke(PROMPT + text)
    feature = _free_feature_name(scenario.feature)
    relative = f"specs/{feature}/task.md"
    content = render_spec(scenario)

    print(f"\n{content}")
    try:
        answer = input(f"Write {TARGET_REPO / relative} and generate the test? [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        raise ValueError("cancelled, nothing was written")

    path = TARGET_REPO / relative
    path.parent.mkdir(parents=True)
    path.write_text(content)
    return relative
