"""DecisionRecord: the single source of truth read by all three parts."""

from __future__ import annotations

import datetime
from typing import Annotated, Literal, Union

from pydantic import Field, StringConstraints, field_validator, model_validator

from schemas.common import Assumption, Id, NonEmpty, StrictModel, require_unique

PROB_TOLERANCE = 1e-6
BASIS_PATTERN = r"^(assumption|source:[A-Za-z0-9][A-Za-z0-9_.-]*)$"
PAYOFF_REF_PATTERN = r"^[^#\s]+#[A-Za-z][A-Za-z0-9_.-]*$"

Basis = Annotated[str, StringConstraints(pattern=BASIS_PATTERN)]
PayoffRef = Annotated[str, StringConstraints(pattern=PAYOFF_REF_PATTERN)]
Probability = Annotated[float, Field(ge=0, le=1)]


class RecordProblems(ValueError):
    """Every structural problem found in a decision record, one plain sentence each."""

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


class Option(StrictModel):
    id: Id
    name: NonEmpty
    cost_ref: str | None = Field(
        default=None, description="Path to this option's cost model, relative to the record."
    )


class Uncertainty(StrictModel):
    id: Id
    name: NonEmpty
    p: Probability | None = Field(
        description="The probability. Required, but may be null while it is not known: the "
        "record still validates, intake lists it as Missing, and no expected value is "
        "computed until it is filled in.",
    )
    basis: Basis = Field(description="'assumption' or 'source:<registry-id>'.")
    owner: NonEmpty
    who_can_confirm: NonEmpty | None = Field(
        default=None,
        description="Who can confirm it. Left out or null until the user names someone for this scenario: intake lists it under Who can confirm and /assure asks for it. The run stops before any math until it is filled in.",
    )
    evidence_needed: NonEmpty
    assumption: Id | None = Field(
        default=None,
        description="An assumption in this record that states the same probability. The run "
        "stops, naming both values, when the assumption's value differs from p or p is "
        "outside its range.",
    )


class DecisionNode(StrictModel):
    id: Id
    type: Literal["decision"]
    children: list[Id] = Field(min_length=1)


class ChanceNode(StrictModel):
    id: Id
    type: Literal["chance"]
    uncertainty: Id
    children: list[Id] = Field(min_length=2)
    probabilities: list[Probability] | None = Field(
        default=None,
        description="One probability per child, summing to 1. Optional for two children, "
        "where it defaults to [p, 1 - p] from the uncertainty. The first entry must equal "
        "the uncertainty's p.",
    )


class TerminalNode(StrictModel):
    id: Id
    type: Literal["terminal"]
    payoff_ref: PayoffRef = Field(description="<cost model path>#<scenario id>.")


Node = Annotated[Union[DecisionNode, ChanceNode, TerminalNode], Field(discriminator="type")]


class Claim(StrictModel):
    id: Id
    type: Literal["regulatory", "process", "numeric", "methodology", "leveraged_service"]
    text: NonEmpty
    high_stakes: bool = Field(
        default=False,
        description="Forces the independent re-check. Numeric claims are always re-checked.",
    )


class Gate(StrictModel):
    id: Id
    when: NonEmpty
    owner: str | None = None
    proceed_if: list[NonEmpty] = Field(default_factory=list)
    pause_if: list[NonEmpty] = Field(default_factory=list)


class LeveragedService(StrictModel):
    """A cloud service the offering is built on. The fact checker looks each one up in
    the FedRAMP Marketplace."""

    service: NonEmpty
    provider: NonEmpty
    region: str | None = Field(
        default=None, description="The region used. `TBD` or null: scope cannot be confirmed.")
    models: list[NonEmpty] = Field(default_factory=list)
    role: NonEmpty


class CriterionScore(StrictModel):
    """One owned judgment: how an option does on one criterion, 1 (worst) to 5 (best)."""

    score: int = Field(ge=1, le=5)
    evidence: NonEmpty = Field(description="One line saying what the score rests on.")
    owner: NonEmpty

    @field_validator("evidence")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value:
            raise ValueError("evidence is one line")
        return value


class QualitativeCriterion(StrictModel):
    """A criterion that is scored, never priced. A record may list a criterion by name
    alone; it is then shown as not yet scored."""

    criterion: NonEmpty
    scores: dict[Id, CriterionScore] = Field(
        default_factory=dict, description="Keyed by option id.")


AskStatus = Literal["heard", "asked", "written_request", "draft_term", "committed"]


class Ask(StrictModel):
    """One thing a buyer or prospect has asked for, kept apart from every other ask.

    `status` says how firm it is, from weakest to firmest:
    heard (reported verbally, nothing in writing), asked (a question, not a requirement),
    written_request (a requirement stated in writing), draft_term (in a draft contract or
    tender that neither side has signed), committed (signed or otherwise agreed). Only
    `committed` is a commitment."""

    id: Id
    party: NonEmpty = Field(description="The buyer or prospect who asked.")
    text: NonEmpty = Field(description="The ask, as supplied.")
    status: AskStatus
    region: str | None = Field(default=None, description="null: not stated.")
    framework: str | None = Field(
        default=None, description="The named framework or term, e.g. FedRAMP or IRAP. null: none named.")
    received_via: str | None = Field(
        default=None, description="How it arrived: call, message, draft contract, tender. null: not known.")
    deadline: str | None = Field(
        default=None, description="When an answer is due, as supplied. null: none given.")
    assumptions: list[Id] = Field(
        default_factory=list, description="Assumptions in this record that the ask rests on.")
    evidence: list[Id] = Field(
        default_factory=list, description="Evidence items in this record that bear on the ask.")


class Evidence(StrictModel):
    """Something observed or supplied, recorded as supplied. Never a conclusion."""

    id: Id
    text: NonEmpty = Field(description="What was observed, as supplied.")
    source: NonEmpty = Field(description="Who or what supplied it.")
    observed_on: datetime.date | None = Field(default=None, description="null: date not supplied.")
    limits: str | None = Field(
        default=None, description="What this evidence does not show. null: not stated.")
    supports: list[Id] = Field(
        default_factory=list, description="Ask or assumption ids this evidence bears on.")


class DecisionRecord(StrictModel):
    decision_id: Id
    as_of: datetime.date
    question: NonEmpty
    owner: NonEmpty
    options: list[Option] = Field(default_factory=list)
    uncertainties: list[Uncertainty] = Field(default_factory=list)
    tree: list[Node] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    assumptions: list[Assumption] = Field(default_factory=list)
    gates: list[Gate] = Field(default_factory=list)
    leveraged_services: list[LeveragedService] = Field(default_factory=list)
    qualitative_criteria: list[QualitativeCriterion] = Field(default_factory=list)
    asks: list[Ask] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)

    @field_validator("qualitative_criteria", mode="before")
    @classmethod
    def _criteria_by_name(cls, value: object) -> object:
        if isinstance(value, list):
            return [{"criterion": item} if isinstance(item, str) else item for item in value]
        return value

    @model_validator(mode="after")
    def _check_structure(self) -> "DecisionRecord":
        """Every structural problem is collected, so one run lists them all."""
        problems: list[str] = []
        for kind, ids in (
            ("option", [o.id for o in self.options]),
            ("uncertainty", [u.id for u in self.uncertainties]),
            ("node", [n.id for n in self.tree]),
            ("claim", [c.id for c in self.claims]),
            ("assumption", [a.id for a in self.assumptions]),
            ("gate", [g.id for g in self.gates]),
            ("ask", [a.id for a in self.asks]),
            ("evidence", [e.id for e in self.evidence]),
        ):
            try:
                require_unique(kind, ids)
            except ValueError as error:
                problems.append(str(error))
        option_ids = {o.id for o in self.options}
        try:
            require_unique("qualitative criterion", [c.criterion for c in self.qualitative_criteria])
        except ValueError as error:
            problems.append(str(error))
        for criterion in self.qualitative_criteria:
            unknown = sorted(set(criterion.scores) - option_ids)
            if unknown:
                problems.append(
                    f"qualitative criterion '{criterion.criterion}': scores for {unknown}, "
                    "which are not option ids")
        assumption_ids = {a.id for a in self.assumptions}
        evidence_ids = {e.id for e in self.evidence}
        ask_ids = {a.id for a in self.asks}
        for ask in self.asks:
            for ref in ask.assumptions:
                if ref not in assumption_ids:
                    problems.append(f"ask {ask.id}: assumption {ref} is not defined")
            for ref in ask.evidence:
                if ref not in evidence_ids:
                    problems.append(f"ask {ask.id}: evidence {ref} is not defined")
        for item in self.evidence:
            for ref in item.supports:
                if ref not in ask_ids and ref not in assumption_ids:
                    problems.append(
                        f"evidence {item.id}: supports {ref}, which is not an ask or assumption id")
        if self.tree:
            problems += self._tree_problems()
        if problems:
            raise RecordProblems(problems)
        return self

    def _tree_problems(self) -> list[str]:
        problems: list[str] = []
        nodes = {n.id: n for n in self.tree}
        uncertainties = {u.id: u for u in self.uncertainties}
        parent: dict[str, str] = {}
        for node in self.tree:
            for child in getattr(node, "children", []):
                if child not in nodes:
                    problems.append(f"node {node.id}: child {child} is not defined in tree")
                elif child in parent:
                    problems.append(
                        f"node {child} has two parents: {parent[child]} and {node.id}"
                    )
                else:
                    parent[child] = node.id
        shape_is_sound = not problems

        if shape_is_sound:
            roots = [n.id for n in self.tree if n.id not in parent]
            if len(roots) != 1:
                problems.append(
                    f"tree must have exactly one root node, found {roots or 'none'}"
                )
                shape_is_sound = False
            else:
                root = nodes[roots[0]]
                if not isinstance(root, DecisionNode):
                    problems.append(f"root node {root.id} must be a decision node")
                    shape_is_sound = False
                reached: set[str] = set()
                stack = [root.id]
                while stack:
                    current = stack.pop()
                    reached.add(current)
                    stack.extend(getattr(nodes[current], "children", []))
                unreachable = sorted(set(nodes) - reached)
                if unreachable:
                    problems.append(
                        f"nodes not reachable from root {root.id}: {unreachable}"
                    )
                    shape_is_sound = False
                option_ids = {o.id for o in self.options}
                if isinstance(root, DecisionNode) and set(root.children) != option_ids:
                    problems.append(
                        f"root decision {root.id} children {sorted(root.children)} must match "
                        f"option ids {sorted(option_ids)}"
                    )

        vectors: dict[str, tuple[str, list[float]]] = {}
        for node in self.tree:
            if not isinstance(node, ChanceNode):
                continue
            if node.uncertainty not in uncertainties:
                problems.append(
                    f"chance node {node.id}: uncertainty {node.uncertainty} is not defined"
                )
                continue
            p = uncertainties[node.uncertainty].p
            if p is None:
                # Not known yet: intake lists it as Missing. With no value there is
                # nothing to check the branch probabilities against.
                if node.probabilities is not None:
                    problems.append(
                        f"chance node {node.id}: gives probabilities, but uncertainty "
                        f"{node.uncertainty} has p null; state p, or remove the list")
                elif len(node.children) != 2:
                    problems.append(
                        f"chance node {node.id}: {len(node.children)} children need an "
                        "explicit probabilities list")
                continue
            if node.probabilities is None:
                if len(node.children) != 2:
                    problems.append(
                        f"chance node {node.id}: {len(node.children)} children need an "
                        "explicit probabilities list"
                    )
                    continue
                vector = [p, 1.0 - p]
            else:
                vector = list(node.probabilities)
                if len(vector) != len(node.children):
                    problems.append(
                        f"chance node {node.id}: {len(vector)} probabilities for "
                        f"{len(node.children)} children"
                    )
                    continue
                total = sum(vector)
                if abs(total - 1.0) > PROB_TOLERANCE:
                    problems.append(
                        f"chance node {node.id}: probabilities sum to {total:.6g}, not 1"
                    )
                    continue
                if abs(vector[0] - p) > PROB_TOLERANCE:
                    problems.append(
                        f"chance node {node.id}: first probability {vector[0]} "
                        f"does not equal uncertainty {node.uncertainty} p={p}"
                    )
                    continue
            # One uncertainty is one event: every chance node on it must carry the
            # same outcomes with the same probabilities.
            if node.uncertainty not in vectors:
                vectors[node.uncertainty] = (node.id, vector)
                continue
            first_id, first = vectors[node.uncertainty]
            if len(first) != len(vector):
                problems.append(
                    f"uncertainty {node.uncertainty}: chance nodes {first_id} and {node.id} "
                    f"give it {len(first)} and {len(vector)} outcomes; one uncertainty has "
                    "one set of outcomes"
                )
            elif any(abs(a - b) > PROB_TOLERANCE for a, b in zip(first, vector)):
                problems.append(
                    f"uncertainty {node.uncertainty}: chance nodes {first_id} and {node.id} "
                    f"give it different probabilities ({first} and {vector}); one "
                    "uncertainty has one set of probabilities"
                )

        if shape_is_sound:
            # An uncertainty resolves once. Met a second time on the same path it would
            # be rolled back as a second, independent draw.
            def walk(node_id: str, resolved: dict[str, str]) -> None:
                node = nodes[node_id]
                if isinstance(node, ChanceNode):
                    if node.uncertainty in resolved:
                        problems.append(
                            f"uncertainty {node.uncertainty}: chance node {node.id} is below "
                            f"chance node {resolved[node.uncertainty]}, which already "
                            "resolves it; an uncertainty can appear only once on a path"
                        )
                    resolved = {**resolved, node.uncertainty: node.id}
                for child in getattr(node, "children", []):
                    walk(child, resolved)

            walk(next(n.id for n in self.tree if n.id not in parent), {})
        return problems

    def node(self, node_id: str) -> DecisionNode | ChanceNode | TerminalNode:
        for item in self.tree:
            if item.id == node_id:
                return item
        raise KeyError(node_id)

    def uncertainty(self, uncertainty_id: str) -> Uncertainty:
        for item in self.uncertainties:
            if item.id == uncertainty_id:
                return item
        raise KeyError(uncertainty_id)

    def root(self) -> DecisionNode:
        children = {c for n in self.tree for c in getattr(n, "children", [])}
        for item in self.tree:
            if item.id not in children:
                return item  # type: ignore[return-value]
        raise ValueError("record has no tree")

    def branch_probabilities(self, node: ChanceNode) -> list[float]:
        """Probabilities for a chance node's children, in child order."""
        if node.probabilities is not None:
            return list(node.probabilities)
        p = self.uncertainty(node.uncertainty).p
        if p is None:
            raise ValueError(
                f"uncertainty {node.uncertainty} has p null; no branch probability is "
                "computed until it is filled in")
        return [p, 1.0 - p]
