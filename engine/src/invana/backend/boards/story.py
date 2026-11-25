"""A board's story: the assistant's read-only walk through it, and its check.

A story is steps of caption, panel, focus and camera. It holds no value: a caption's
numbers are references (``{panel#n.measure}``) the engine resolves on every read, and
``focus`` names records by position, which the engine resolves to ids. A story is checked
before it is saved; every check runs and any issue refuses the whole of it::

    step = Step(id="top", caption="{rank#1.group} leads", panel="rank", focus=Focus(rows=[1]))
    story = Story(title="Hubs", steps=[step])
    issues = check_story(story, spec)
"""

from typing import Literal

from pydantic import BaseModel, Field

from invana.backend.boards.spec import BoardIssue, BoardSpec, text_issues

STORY_VERSION = 1
MAX_STEPS = 12
MAX_FOCUS = 25
CAMERA_KINDS = ("canvas", "map")  # the panels a camera can move


class Focus(BaseModel):
    """The records lit: 1-based positions in the order the panel's read answers them."""

    rows: list[int] = Field(default=[], max_length=MAX_FOCUS)


class Step(BaseModel):
    """One step of a story."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$", max_length=40)  # unique in the story
    caption: str  # numbers as references
    panel: str  # the panel in focus
    focus: Focus | None = None
    camera: Literal["fit", "focus"] | None = None  # a canvas or map panel: all of it, or the records lit


class Story(BaseModel):
    """A board's story: a title and its steps."""

    version: Literal[1] = STORY_VERSION
    title: str = ""
    steps: list[Step]


def _limit(spec: BoardSpec, panel: str) -> int | None:
    """How many positions ``panel``'s source can answer; none for a panel with no source."""
    held = {p.id: p for p in spec.panels()}[panel]
    if held.source is None:
        return None
    return held.source.limit if held.source.kind == "aggregate" else held.source.plan.limit


def check_story(story: Story, spec: BoardSpec) -> list[BoardIssue]:
    """Every issue with ``story`` over ``spec``: steps, panels, focus, camera, captions."""
    issues: list[BoardIssue] = []
    held = {p.id: p for p in spec.panels()}
    if not story.steps or len(story.steps) > MAX_STEPS:
        message = f"A story holds 1 to {MAX_STEPS} steps; this one has {len(story.steps)}."
        issues.append(BoardIssue(code="story.too_many_steps", where="steps", message=message))
    seen: set[str] = set()
    for i, step in enumerate(story.steps):
        at = f"steps[{i}]"
        if step.id in seen:
            message = f"Two steps are {step.id!r}."
            issues.append(BoardIssue(code="story.duplicate_step", where=f"{at}.id", message=message))
        seen.add(step.id)
        issues += text_issues(step.caption, held, f"{at}.caption", "story")
        if step.panel not in held:
            message = f"The board holds no panel {step.panel!r}."
            issues.append(BoardIssue(code="story.unknown_panel", where=f"{at}.panel", message=message))
            continue
        rows = step.focus.rows if step.focus else []
        limit = _limit(spec, step.panel)
        if rows and limit is None:
            message = f"{step.panel!r} reads nothing, so it has no records to light."
            issues.append(BoardIssue(code="story.bad_focus", where=f"{at}.focus", message=message))
        elif any(n < 1 or n > (limit or 0) for n in rows):
            message = f"Positions run from 1 to {limit}, the limit of {step.panel!r}'s source."
            issues.append(BoardIssue(code="story.bad_focus", where=f"{at}.focus", message=message))
        if step.camera is not None and held[step.panel].kind not in CAMERA_KINDS:
            message = f"{step.panel!r} is a {held[step.panel].kind} panel; a camera moves a canvas or a map."
            issues.append(BoardIssue(code="story.bad_camera", where=f"{at}.camera", message=message))
        elif step.camera == "focus" and not rows:
            message = "The camera looks at the records lit, and this step lights none."
            issues.append(BoardIssue(code="story.bad_camera", where=f"{at}.camera", message=message))
    return issues
