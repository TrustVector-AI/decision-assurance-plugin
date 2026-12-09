"""Shared building blocks for the decision-assurance schemas."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

ID_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]*$"

Id = Annotated[str, StringConstraints(pattern=ID_PATTERN)]
NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class StrictModel(BaseModel):
    """Unknown keys are errors, so a typo never silently drops a field."""

    model_config = ConfigDict(extra="forbid")


def require_unique(kind: str, ids: list[str]) -> None:
    seen: set[str] = set()
    for item in ids:
        if item in seen:
            raise ValueError(f"duplicate {kind} id: {item}")
        seen.add(item)


def is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class Assumption(StrictModel):
    """A stated judgment. Never fact-checked, only owned and bounded."""

    id: Id
    text: NonEmpty
    owner: NonEmpty
    basis: NonEmpty
    range: tuple[float | str, float | str] = Field(
        description="[low, high]. Numbers where the assumption is numeric."
    )
    who_can_confirm: NonEmpty | None = Field(
        default=None,
        description="Who can confirm it. Left out or null until the user names someone for this scenario: intake lists it under Who can confirm and /assure asks for it. The run stops before any math until it is filled in.",
    )
    value: float | None = Field(
        default=None,
        description="The working value, required where a calculation reads it "
        "(for example the discount rate).",
    )
    tags: list[str] = Field(
        default_factory=list,
        description="Labels read by the red-flag checks, e.g. fips199_categorization, "
        "boundary_scope, soc2_iso_netting.",
    )

    @model_validator(mode="after")
    def _check_range(self) -> "Assumption":
        low, high = self.range
        if is_number(low) and is_number(high):
            if low > high:
                raise ValueError(f"assumption {self.id}: range low {low} > high {high}")
            if self.value is not None and not (low <= self.value <= high):
                raise ValueError(
                    f"assumption {self.id}: value {self.value} is outside its range "
                    f"[{low}, {high}]"
                )
        return self
