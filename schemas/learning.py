"""Learning records: lessons, and actual outcomes to compare forecasts against.

A lesson is a mistake that was seen, why it happened, and the rule that prevents it.
It never relaxes a non-negotiable. The user approves lessons; nothing here approves itself,
and no lesson applies before a named person has approved it.
"""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Annotated, Literal

import yaml

from schemas import yamlsafe
from pydantic import Field, StringConstraints, model_validator

from scripts import state as _state
from schemas.common import Id, NonEmpty, StrictModel, require_unique

# Written to the state folder; read from the plugin's copy until the state folder has one.
DEFAULT_LESSONS = _state.path("references", "lessons.yaml")

SKILLS = ("fact-check", "cost-roi-verify", "decision-tree", "regulatory-watch")
SkillName = Literal["fact-check", "cost-roi-verify", "decision-tree", "regulatory-watch", "all"]
LessonId = Annotated[str, StringConstraints(pattern=r"^L-\d{3}$")]


class Guard(StrictModel):
    """What would catch the mistake if it came back."""

    kind: Literal["eval-case", "test", "selfcheck", "none"]
    ref: str | None = Field(
        default=None,
        description="Eval case id, 'tests/file.py::test_name', or a self-check problem code.",
    )

    @model_validator(mode="after")
    def _check(self) -> "Guard":
        if self.kind == "none" and self.ref:
            raise ValueError("guard kind 'none' takes no ref")
        if self.kind != "none" and not self.ref:
            raise ValueError(f"guard kind '{self.kind}' needs a ref")
        return self


class Lesson(StrictModel):
    id: LessonId
    recorded_on: datetime.date
    skills: list[SkillName] = Field(min_length=1)
    observed: NonEmpty = Field(description="What went wrong, in general terms. No record content.")
    evidence: NonEmpty = Field(description="Where it was seen: eval case, results file, test.")
    cause: NonEmpty
    rule: NonEmpty = Field(description="What to do so it does not happen again.")
    effect: Literal["tighten", "change"] = Field(
        description="What kind of lesson it is. tighten: adds a check or makes a result more "
        "cautious. change: alters the method. Either kind is in force only once a named "
        "person has approved it."
    )
    status: Literal["proposed", "approved", "retired"] = "proposed"
    approved_by: str | None = None
    approved_on: datetime.date | None = None
    guard: Guard
    checks: list[NonEmpty] = Field(
        default_factory=list,
        description="Self-check problem codes or event names this lesson answers.",
    )
    in_skill_text: bool = Field(
        default=False, description="True once the rule is also written into the skill itself."
    )
    note: str | None = None

    @model_validator(mode="after")
    def _check(self) -> "Lesson":
        if self.status == "approved" and not (self.approved_by and self.approved_on):
            raise ValueError(f"lesson {self.id}: approved needs approved_by and approved_on")
        if self.status == "proposed" and (self.approved_by or self.approved_on):
            raise ValueError(f"lesson {self.id}: a proposed lesson carries no approval")
        return self

    @property
    def approval_problem(self) -> str | None:
        """Why the name on an approved or retired lesson is not a person's (the test that
        `learn approve` applies), or None. A file edited by hand is read with the same test
        as the command, and a name that fails it does not stop the file from loading."""
        if self.status == "proposed" or not self.approved_by:
            return None
        from scripts.approver import not_a_person
        return not_a_person(self.approved_by)

    @property
    def in_force(self) -> bool:
        """Approved, by a named person. A proposed lesson of either effect waits."""
        return self.status == "approved" and self.approval_problem is None

    def applies_to(self, skill: str) -> bool:
        return "all" in self.skills or skill in self.skills


class LessonBook(StrictModel):
    lessons: list[Lesson] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> "LessonBook":
        require_unique("lesson", [lesson.id for lesson in self.lessons])
        return self

    def next_id(self) -> str:
        highest = max((int(lesson.id[2:]) for lesson in self.lessons), default=0)
        return f"L-{highest + 1:03d}"


class Outcome(StrictModel):
    """What actually happened, set beside what was forecast. Entered by the user, never guessed."""

    decision_id: Id
    metric: NonEmpty = Field(description="For example total_cost, authorization_month, npv.")
    scenario: str | None = None
    forecast_on: datetime.date
    forecast_p50: float
    forecast_p80: float | None = None
    estimate_class: int | None = Field(default=None, ge=1, le=5)
    actual: float
    actual_on: datetime.date
    source: NonEmpty = Field(description="The document or person that confirms the actual.")

    @model_validator(mode="after")
    def _dates(self) -> "Outcome":
        if self.actual_on < self.forecast_on:
            raise ValueError(
                f"{self.decision_id}/{self.metric}: the actual is dated before the forecast"
            )
        return self


class OutcomeLog(StrictModel):
    outcomes: list[Outcome] = Field(default_factory=list)


def load_lessons(path: str | Path = DEFAULT_LESSONS) -> LessonBook:
    target = Path(path)
    if not target.is_file() and target == DEFAULT_LESSONS:
        target = _state.shipped("references", "lessons.yaml")
    if not target.is_file():
        return LessonBook()
    return LessonBook.model_validate(yamlsafe.load(target.read_text(encoding="utf-8")) or {})


def save_lessons(book: LessonBook, path: str | Path = DEFAULT_LESSONS) -> None:
    data = book.model_dump(mode="json", exclude_none=True)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the file and moved into place, so that an interrupted write never
    # leaves half a lessons file.
    part = target.with_name(target.name + ".part")
    part.write_text(
        "# Lessons learned by the skills. Written by scripts/learn.py; approved only by the user.\n"
        "# General terms only: nothing from a decision record goes in this file.\n"
        + yaml.safe_dump(data, sort_keys=False, width=100, allow_unicode=True),
        encoding="utf-8",
    )
    try:
        part.replace(target)
    except OSError:
        part.unlink(missing_ok=True)
        raise
