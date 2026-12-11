"""CostModel: one option's costs, revenue and ROI inputs, keyed to a 10-element WBS.

Two further elements are optional: `managed_boundary_fee` (a provider's platform fee:
fixed part, share of revenue, annual minimum) and `exit_cost` (a contingent cost to
leave, kept out of base NPV). They are written in `lines` like any other line and are
held apart after loading, in `fee_lines` and `contingent_lines`, because they are not
low / likely / high amounts charged on a schedule.

A model may be written with the design's field names: `option_id` for `model_id`,
`item` for `description`, `type` for `timing`. Revenue may name an assumption for its
`acv` or `ramp` and an uncertainty of the decision record for its `p_stage`; those are
looked up when the model is read through its record.
"""

from __future__ import annotations

import datetime
import math
from typing import Annotated, Literal, get_args

from pydantic import Field, ValidationInfo, field_validator, model_validator

from schemas.common import Assumption, Id, NonEmpty, StrictModel, is_number, require_unique

Wbs = Literal[
    "readiness",
    "engineering",
    "hosting_delta",
    "tooling",
    "assessment",
    "staff",
    "conmon",
    "gtm",
    "opportunity_cost",
    "contingency",
]
WBS_ELEMENTS: tuple[str, ...] = get_args(Wbs)
FEE_WBS = "managed_boundary_fee"
EXIT_WBS = "exit_cost"
OPTIONAL_WBS: tuple[str, ...] = (FEE_WBS, EXIT_WBS)
FEE_REFERENCE = "lines.managed_boundary_fee"

BASE_SCENARIO = "base"

Fraction = Annotated[float, Field(ge=0, le=1)]


When = dict[Id, Id | list[Id]]


def non_finite_numbers(value: object, path: str = "") -> list[str]:
    """Paths of every inf or nan found in a dumped model. YAML reads `.inf` and `.nan`
    as numbers, and one of them turns every total into nan without an error."""
    found: list[str] = []
    if isinstance(value, float) and not math.isfinite(value):
        found.append(path or "(root)")
    elif isinstance(value, dict):
        for key, item in value.items():
            found += non_finite_numbers(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            label = item.get("id", index) if isinstance(item, dict) else index
            found += non_finite_numbers(item, f"{path}[{label}]")
    return found


class ChoiceOption(StrictModel):
    """One way of meeting a need: build it in-house or buy it from a vendor."""

    id: Id
    name: NonEmpty
    kind: Literal["build", "buy"]
    authorization_delta_months: int = Field(
        default=0,
        description="Months this option adds to (or, if negative, takes off) the "
        "model's authorization_month.",
    )
    assumption: Id | None = Field(
        default=None, description="Owned assumption behind a non-zero delta."
    )
    notes: str = ""


class ChoiceGroup(StrictModel):
    """A build-versus-buy choice, e.g. hardened images or the hosting environment."""

    id: Id
    name: NonEmpty
    options: list[ChoiceOption] = Field(min_length=2)


class Risk(StrictModel):
    """A risk-register entry: probability, cost impact and schedule impact."""

    id: Id
    text: NonEmpty
    p: Fraction
    impact_low: float = Field(ge=0)
    impact_likely: float = Field(ge=0)
    impact_high: float = Field(ge=0)
    delay_months: float = Field(default=0, ge=0)
    owner: NonEmpty
    assumption: Id = Field(description="Id of the owned assumption behind p and the impact.")
    when: When | None = Field(
        default=None, description="Applies only when these choices are made."
    )

    @model_validator(mode="after")
    def _check_risk(self) -> "Risk":
        if not (self.impact_low <= self.impact_likely <= self.impact_high):
            raise ValueError(f"risk {self.id}: need impact_low <= impact_likely <= impact_high")
        return self


class CostLine(StrictModel):
    """One cost line. low / likely / high are per unit, per period."""

    id: Id
    wbs: Wbs
    description: str = ""
    low: float = Field(ge=0)
    likely: float = Field(ge=0)
    high: float = Field(ge=0)
    unit: NonEmpty
    quantity: float = Field(default=1, ge=0)
    timing: Literal["one_time", "recurring"]
    start_month: int = Field(ge=1)
    end_month: int | None = Field(
        default=None, ge=1, description="Last month a recurring line is charged."
    )
    period_months: int = Field(
        default=1, ge=1, description="Recurring lines only: charged every N months (12 = annual)."
    )
    ramp_months: int = Field(
        default=0,
        ge=0,
        description="Recurring lines only: months to reach 100%. Month k (from 1) is "
        "charged at min(1, k / ramp_months).",
    )
    anchor: str | None = Field(default=None, description="Registry id of the published anchor.")
    assumption: str | None = Field(default=None, description="Id of the owned assumption.")
    area: str | None = Field(
        default=None, description="BLS OEWS area override. Default anchor is national."
    )
    quotes: int | None = Field(
        default=None, ge=0, description="Number of written quotes held for this line."
    )
    vendor: str | None = Field(
        default=None,
        description="Name of the vendor whose price this line is. A vendor line needs a "
        "written quote; the tool never supplies a vendor price.",
    )
    fte: float | None = Field(
        default=None,
        ge=0,
        description="Full-time equivalents this line represents at full ramp. Feeds the "
        "staffing profile; it does not change the cost.",
    )
    duration_months: int | None = Field(
        default=None,
        ge=1,
        description="One-time lines only: spread the cost evenly over this many months.",
    )
    after_authorization: bool = Field(
        default=False,
        description="If true, start_month counts from the authorization month "
        "(1 = the authorization month itself), so the line moves with it.",
    )
    when: When | None = Field(
        default=None,
        description="Include this line only when these choices are made, e.g. "
        "{images: vendor} or {platform: [self_hosted, hybrid]}.",
    )
    escalation_rate: float = Field(
        default=0.0,
        ge=-0.2,
        le=0.5,
        description="Annual escalation as a fraction (0.03 is three percent a year). The "
        "line's amount in model year k (k = 0 for months 1-12) is multiplied by "
        "(1 + escalation_rate) ** k. Leave at 0 for constant (price-year) dollars; with a "
        "nominal discount rate, set it to the expected price or wage growth.",
    )
    notes: str = ""

    @model_validator(mode="after")
    def _check_line(self) -> "CostLine":
        if not (self.low <= self.likely <= self.high):
            raise ValueError(
                f"line {self.id}: need low <= likely <= high, got "
                f"{self.low}, {self.likely}, {self.high}"
            )
        if (self.anchor is None) == (self.assumption is None):
            raise ValueError(
                f"line {self.id}: needs exactly one of anchor or assumption"
            )
        if self.timing == "one_time":
            if self.end_month is not None or self.period_months != 1 or self.ramp_months != 0:
                raise ValueError(
                    f"line {self.id}: end_month, period_months and ramp_months apply to "
                    "recurring lines only"
                )
        else:
            if self.duration_months is not None:
                raise ValueError(f"line {self.id}: duration_months applies to one-time lines only")
            if (
                self.end_month is not None
                and not self.after_authorization
                and self.end_month < self.start_month
            ):
                raise ValueError(f"line {self.id}: end_month is before start_month")
        return self


class Triple(StrictModel):
    """A three-point estimate."""

    low: float = Field(ge=0)
    likely: float = Field(ge=0)
    high: float = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> "Triple":
        if not (self.low <= self.likely <= self.high):
            raise ValueError(f"need low <= likely <= high, got {self.low}, {self.likely}, {self.high}")
        return self


class FeeLine(StrictModel):
    """A managed-boundary provider's platform fee. For each 12-month period from
    start_month the fee is max(annual_minimum, fixed_annual + revenue_share_pct * the
    revenue of that period)."""

    id: Id
    wbs: Literal["managed_boundary_fee"]
    description: str = ""
    fixed_annual: Triple
    revenue_share_pct: Triple = Field(
        description="Share of revenue as a fraction: 0.10 is ten percent.")
    annual_minimum: float = Field(ge=0)
    timing: Literal["recurring"] = "recurring"
    start_month: int = Field(ge=1)
    end_month: int | None = Field(default=None, ge=1)
    anchor: str | None = None
    assumption: str | None = None
    quotes: int | None = Field(default=None, ge=0)
    vendor: str | None = None
    notes: str = ""

    @model_validator(mode="after")
    def _check_fee(self) -> "FeeLine":
        if self.revenue_share_pct.high > 1:
            raise ValueError(
                f"line {self.id}: revenue_share_pct is a fraction of revenue between 0 and 1 "
                f"(write 0.10 for ten percent), got {self.revenue_share_pct.high}"
            )
        if (self.anchor is None) == (self.assumption is None):
            raise ValueError(f"line {self.id}: needs exactly one of anchor or assumption")
        if self.end_month is not None and self.end_month < self.start_month:
            raise ValueError(f"line {self.id}: end_month is before start_month")
        return self


class ContingentLine(StrictModel):
    """A cost that is paid only if something happens, e.g. the cost to leave a
    provider. It is never part of base NPV: it is reported on its own and in a stress
    case."""

    id: Id
    wbs: Literal["exit_cost"]
    description: str = ""
    low: float = Field(ge=0)
    likely: float = Field(ge=0)
    high: float = Field(ge=0)
    unit: NonEmpty
    quantity: float = Field(default=1, ge=0)
    timing: Literal["contingent"]
    start_month: int | None = Field(
        default=None, ge=1,
        description="The month the stress case pays it. Null: the last month of the horizon.")
    anchor: str | None = None
    assumption: str | None = None
    quotes: int | None = Field(default=None, ge=0)
    vendor: str | None = None
    notes: str = ""

    @model_validator(mode="after")
    def _check_contingent(self) -> "ContingentLine":
        if not (self.low <= self.likely <= self.high):
            raise ValueError(f"line {self.id}: need low <= likely <= high")
        if (self.anchor is None) == (self.assumption is None):
            raise ValueError(f"line {self.id}: needs exactly one of anchor or assumption")
        return self


class UnitFigure(StrictModel):
    """A per-tenant, per-month figure with its range and the basis it rests on."""

    low: float = Field(ge=0)
    likely: float = Field(ge=0)
    high: float = Field(ge=0)
    anchor: str | None = None
    assumption: str | None = None

    @model_validator(mode="after")
    def _check_figure(self) -> "UnitFigure":
        if not (self.low <= self.likely <= self.high):
            raise ValueError(f"need low <= likely <= high, got {self.low}, {self.likely}, {self.high}")
        if self.anchor is not None and self.assumption is not None:
            raise ValueError("a figure has one basis: an anchor or an assumption, not both")
        return self

    @property
    def mean(self) -> float:
        return (self.low + 4 * self.likely + self.high) / 6

    @property
    def has_range(self) -> bool:
        return self.high > self.low


class UnitEconomics(StrictModel):
    """What one tenant brings in and costs, per month. A plain number is read as a
    figure with no range; `assumption` at this level is the basis of every figure
    that names none of its own."""

    revenue_per_tenant_month: UnitFigure
    model_call_cost_per_tenant_month: dict[NonEmpty, UnitFigure] = Field(min_length=1)
    hosting_cost_per_tenant_month: UnitFigure
    managed_boundary_fee: float | str = Field(
        description="`none`, a figure per tenant per month, or `see lines.managed_boundary_fee`.")
    assumption: Id | None = None
    anchor: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _plain_numbers(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        data = dict(value)

        def figure(item: object) -> object:
            return {"low": item, "likely": item, "high": item} if is_number(item) else item

        for key in ("revenue_per_tenant_month", "hosting_cost_per_tenant_month"):
            if key in data:
                data[key] = figure(data[key])
        calls = data.get("model_call_cost_per_tenant_month")
        if isinstance(calls, dict):
            data["model_call_cost_per_tenant_month"] = {k: figure(v) for k, v in calls.items()}
        return data

    @model_validator(mode="after")
    def _check_economics(self) -> "UnitEconomics":
        if self.anchor is not None and self.assumption is not None:
            raise ValueError("unit_economics: one basis at this level: an anchor or an assumption")
        figures = {"revenue_per_tenant_month": self.revenue_per_tenant_month,
                   "hosting_cost_per_tenant_month": self.hosting_cost_per_tenant_month,
                   **{f"model_call_cost_per_tenant_month.{k}": v
                      for k, v in self.model_call_cost_per_tenant_month.items()}}
        unowned = [name for name, item in figures.items()
                   if item.anchor is None and item.assumption is None
                   and self.anchor is None and self.assumption is None]
        if unowned:
            raise ValueError(
                "unit_economics: every figure needs a published anchor or an owned assumption, "
                "its own or one for the whole block; none for " + ", ".join(unowned))
        if self.revenue_per_tenant_month.low <= 0:
            raise ValueError("unit_economics: revenue_per_tenant_month must be above zero")
        fee = self.managed_boundary_fee
        if isinstance(fee, str) and fee.strip().lower() != "none" and FEE_REFERENCE not in fee:
            raise ValueError(
                "unit_economics: managed_boundary_fee is `none`, a figure per tenant per month, "
                f"or `see {FEE_REFERENCE}`")
        if is_number(fee) and fee < 0:
            raise ValueError("unit_economics: managed_boundary_fee cannot be negative")
        return self

    @property
    def fee_is_reference(self) -> bool:
        return isinstance(self.managed_boundary_fee, str) and FEE_REFERENCE in self.managed_boundary_fee

    @property
    def fee_per_tenant_month(self) -> float:
        """A fee stated per tenant per month; 0 when there is none or it is on a line."""
        return float(self.managed_boundary_fee) if is_number(self.managed_boundary_fee) else 0.0

    def basis_of(self, figure: UnitFigure) -> str:
        if figure.anchor or figure.assumption:
            return f"anchor:{figure.anchor}" if figure.anchor else f"assumption:{figure.assumption}"
        return f"anchor:{self.anchor}" if self.anchor else f"assumption:{self.assumption}"


class RevenueLine(StrictModel):
    id: Id
    customer: NonEmpty
    agency: str | None = None
    acv: float = Field(ge=0, description="Annual contract value.")
    p_stage: Fraction = Field(description="Probability of closing at the current deal stage.")
    ramp: list[Fraction] = Field(
        min_length=1,
        description="Share of ACV realised in each contract year; the last value repeats.",
    )
    earliest_month: int = Field(ge=1)
    depends_on_authorization: bool
    assumption: Id = Field(description="Id of the owned assumption behind this revenue.")
    sponsor_uncertainty: str | None = Field(
        default=None,
        description="Id of the decision-record uncertainty this revenue hangs on.",
    )
    p_stage_uncertainty: str | None = Field(
        default=None,
        description="Set when p_stage was written as the id of a decision-record "
        "uncertainty: p_stage is that uncertainty's p. A scenario that takes the "
        "uncertainty as given counts this revenue in full, or not at all.",
    )

    @field_validator("ramp", mode="before")
    @classmethod
    def _scalar_ramp(cls, value: object) -> object:
        return [value] if is_number(value) else value


class Scenario(StrictModel):
    """A named variant of the model that a decision-tree terminal can point at."""

    id: Id
    description: str = ""
    revenue: Literal["all", "none"] | list[Id] = "all"
    stop_month: int | None = Field(
        default=None, ge=1, description="Costs and revenue stop after this month."
    )
    choices: dict[Id, Id] = Field(
        default_factory=dict,
        description="The option picked in each choice group, e.g. {images: vendor}.",
    )
    given: dict[Id, bool] = Field(
        default_factory=dict,
        description="Uncertainties this scenario takes as settled, e.g. {U3: true}. "
        "Revenue whose p_stage is that uncertainty is counted at probability 1 when "
        "true and left out when false.",
    )


def _lookup_assumption(assumption_id: str, data: dict, record: dict | None) -> dict | None:
    for source in (data.get("assumptions") or [], (record or {}).get("assumptions") or []):
        for item in source:
            if isinstance(item, dict) and item.get("id") == assumption_id:
                return item
    return None


def normalise_cost_model(raw: object, record: dict | None = None) -> object:
    """Bring a model written with the design's field names to this schema's, and hold
    the fee and contingent lines apart. Nothing is given a value here: a reference to
    an assumption or an uncertainty is replaced by the value that assumption or
    uncertainty holds, and is left alone (to fail validation) when it holds none."""
    if not isinstance(raw, dict):
        return raw
    data = dict(raw)
    if "option_id" in data and "model_id" not in data:
        data["model_id"] = data.pop("option_id")
    entries = data.get("lines")
    if isinstance(entries, list) and all(isinstance(entry, dict) for entry in entries):
        number = not any("id" in entry for entry in entries)
        lines, fees, contingent = [], list(data.get("fee_lines") or []), list(data.get("contingent_lines") or [])
        for index, entry in enumerate(entries):
            line = dict(entry)
            if "item" in line and "description" not in line:
                line["description"] = line.pop("item")
            if "type" in line and "timing" not in line:
                line["timing"] = line.pop("type")
            if "ramp" in line and "ramp_months" not in line:
                line["ramp_months"] = line.pop("ramp")
            if number:
                line["id"] = f"L{index + 1:02d}"
            if line.get("wbs") == FEE_WBS:
                fees.append(line)
            elif line.get("timing") == "contingent" or line.get("wbs") == EXIT_WBS:
                contingent.append(line)
            else:
                lines.append(line)
        data["lines"] = lines
        if fees:
            data["fee_lines"] = fees
        if contingent:
            data["contingent_lines"] = contingent

    uncertainties = {item.get("id"): item for item in (record or {}).get("uncertainties") or []
                     if isinstance(item, dict)}
    borrowed: list[str] = []
    revenue = data.get("revenue")
    if isinstance(revenue, list):
        rows = []
        for entry in revenue:
            if not isinstance(entry, dict):
                rows.append(entry)
                continue
            row = dict(entry)
            if "stream" in row:
                stream = row.pop("stream")
                row.setdefault("id", stream)
                row.setdefault("customer", stream)
            for key in ("acv", "ramp"):
                if isinstance(row.get(key), str):
                    found = _lookup_assumption(row[key], data, record)
                    if found is not None and is_number(found.get("value")):
                        if key == "acv":
                            row.setdefault("assumption", row[key])
                        borrowed.append(row[key])
                        row[key] = found["value"]
            if isinstance(row.get("p_stage"), str) and row["p_stage"] in uncertainties:
                uncertainty = row["p_stage"]
                if is_number(uncertainties[uncertainty].get("p")):
                    row["p_stage"] = uncertainties[uncertainty]["p"]
                    row["p_stage_uncertainty"] = uncertainty
                    row.setdefault("sponsor_uncertainty", uncertainty)
            rows.append(row)
        data["revenue"] = rows

    if record is not None:
        # An assumption the model refers to and does not define is taken from the
        # decision record, where its owner wrote it.
        own = {item.get("id") for item in data.get("assumptions") or [] if isinstance(item, dict)}
        wanted = [data.get("discount_rate"), data.get("authorization_assumption"), *borrowed]
        for group in ("lines", "fee_lines", "contingent_lines", "revenue", "risks"):
            wanted += [entry.get("assumption") for entry in data.get(group) or [] if isinstance(entry, dict)]
        economics = data.get("unit_economics")
        if isinstance(economics, dict):
            wanted.append(economics.get("assumption"))
            for value in [economics.get("revenue_per_tenant_month"),
                          economics.get("hosting_cost_per_tenant_month"),
                          *((economics.get("model_call_cost_per_tenant_month") or {}).values()
                            if isinstance(economics.get("model_call_cost_per_tenant_month"), dict) else [])]:
                if isinstance(value, dict):
                    wanted.append(value.get("assumption"))
        added = list(data.get("assumptions") or [])
        for assumption_id in wanted:
            if isinstance(assumption_id, str) and assumption_id not in own:
                found = _lookup_assumption(assumption_id, {}, record)
                if found is not None:
                    added.append(found)
                    own.add(assumption_id)
        if added:
            data["assumptions"] = added
    return data


class CostModel(StrictModel):
    model_id: Id
    currency: NonEmpty = "USD"
    as_of: datetime.date | None = None
    horizon_years: int = Field(ge=1, le=10)
    estimate_class: int = Field(ge=1, le=5)
    discount_rate: Id = Field(
        description="Id of the owned assumption whose value is the annual discount rate."
    )
    price_year: int | None = Field(
        default=None,
        ge=1900,
        le=2200,
        description="The year whose dollars the low / likely / high amounts are stated in "
        "(GAO Cost Estimating Guide; OMB Circular A-94). Left out, the red-flag checks "
        "report price_basis_unstated.",
    )
    rate_basis: Literal["real", "nominal"] | None = Field(
        default=None,
        description="Whether the discount rate is real (for constant price-year dollars) "
        "or nominal (for dollars that include inflation, i.e. escalated lines). OMB "
        "Circular A-94: match the rate to the dollars. Left out, the red-flag checks "
        "report price_basis_unstated.",
    )
    authorization_month: int | None = Field(default=None, ge=1)
    authorization_assumption: Id | None = Field(
        default=None, description="Id of the owned assumption behind authorization_month."
    )
    lines: list[CostLine] = Field(min_length=1)
    fee_lines: list[FeeLine] = Field(
        default_factory=list,
        description="Lines with wbs managed_boundary_fee, written under `lines`.")
    contingent_lines: list[ContingentLine] = Field(
        default_factory=list,
        description="Lines with timing contingent (wbs exit_cost), written under `lines`.")
    unit_economics: UnitEconomics | None = None
    revenue: list[RevenueLine] = Field(default_factory=list)
    assumptions: list[Assumption] = Field(default_factory=list)
    scenarios: list[Scenario] = Field(default_factory=list)
    choice_groups: list[ChoiceGroup] = Field(default_factory=list)
    risks: list[Risk] = Field(default_factory=list)

    @property
    def horizon_months(self) -> int:
        return self.horizon_years * 12

    @model_validator(mode="before")
    @classmethod
    def _design_shape(cls, value: object, info: ValidationInfo) -> object:
        record = (info.context or {}).get("record") if info.context else None
        return normalise_cost_model(value, record)

    @model_validator(mode="after")
    def _check_model(self) -> "CostModel":
        not_finite = non_finite_numbers(self.model_dump())
        if not_finite:
            raise ValueError(
                "inf and nan are not numbers a cost can be computed from: "
                + ", ".join(not_finite)
            )
        require_unique("line", [x.id for x in [*self.lines, *self.fee_lines, *self.contingent_lines]])
        require_unique("revenue", [x.id for x in self.revenue])
        require_unique("assumption", [x.id for x in self.assumptions])
        require_unique("scenario", [x.id for x in self.scenarios])
        known = {a.id: a for a in self.assumptions}

        def need(assumption_id: str, where: str) -> Assumption:
            if assumption_id not in known:
                raise ValueError(f"{where}: assumption {assumption_id} is not defined")
            return known[assumption_id]

        for line in self.lines:
            if line.assumption is not None:
                need(line.assumption, f"line {line.id}")
            if not line.after_authorization and line.start_month > self.horizon_months:
                raise ValueError(f"line {line.id}: start_month is beyond the horizon")
            if line.after_authorization and self.authorization_month is None:
                raise ValueError(
                    f"line {line.id}: after_authorization needs an authorization_month"
                )
        for line in [*self.fee_lines, *self.contingent_lines]:
            if line.assumption is not None:
                need(line.assumption, f"line {line.id}")
            if line.start_month is not None and line.start_month > self.horizon_months:
                raise ValueError(f"line {line.id}: start_month is beyond the horizon")
        if len(self.fee_lines) > 1:
            raise ValueError("a model has at most one managed_boundary_fee line")
        economics = self.unit_economics
        if economics is not None:
            for figure in [economics.revenue_per_tenant_month, economics.hosting_cost_per_tenant_month,
                           *economics.model_call_cost_per_tenant_month.values()]:
                if figure.assumption is not None:
                    need(figure.assumption, "unit_economics")
            if economics.assumption is not None:
                need(economics.assumption, "unit_economics")
            if economics.fee_is_reference and not self.fee_lines:
                raise ValueError(
                    "unit_economics: managed_boundary_fee points at a managed_boundary_fee "
                    "line, and the model has none")
            if not economics.fee_is_reference and self.fee_lines:
                raise ValueError(
                    "unit_economics: the model has a managed_boundary_fee line, so "
                    f"managed_boundary_fee must be `see {FEE_REFERENCE}`; a second figure "
                    "would count the fee twice")
        for rev in self.revenue:
            need(rev.assumption, f"revenue {rev.id}")
        require_unique("risk", [x.id for x in self.risks])
        for risk in self.risks:
            need(risk.assumption, f"risk {risk.id}")
        self._check_choices(need)

        rate = need(self.discount_rate, "discount_rate")
        if rate.value is None or not (0 <= rate.value < 1):
            raise ValueError(
                f"discount_rate: assumption {rate.id} needs a value between 0 and 1"
            )

        if any(r.depends_on_authorization for r in self.revenue) and self.authorization_month is None:
            raise ValueError(
                "authorization_month is required when revenue depends on authorization"
            )
        if self.authorization_month is not None:
            if self.authorization_assumption is None:
                raise ValueError("authorization_month needs an authorization_assumption")
            need(self.authorization_assumption, "authorization_assumption")

        revenue_ids = {r.id for r in self.revenue}
        hanging = {r.p_stage_uncertainty for r in self.revenue if r.p_stage_uncertainty}
        for scenario in self.scenarios:
            if isinstance(scenario.revenue, list):
                missing = sorted(set(scenario.revenue) - revenue_ids)
                if missing:
                    raise ValueError(f"scenario {scenario.id}: unknown revenue ids {missing}")
            if scenario.stop_month is not None and scenario.stop_month > self.horizon_months:
                raise ValueError(f"scenario {scenario.id}: stop_month is beyond the horizon")
            # `given` settles revenue whose p_stage is that uncertainty. An id no revenue
            # line hangs on (a typo, say) would change nothing and say nothing.
            unknown = sorted(set(scenario.given) - hanging)
            if unknown:
                raise ValueError(
                    f"scenario {scenario.id}: given names {', '.join(unknown)}, but no revenue "
                    "line takes its p_stage from that uncertainty, so it would change nothing. "
                    "Name an uncertainty that a revenue line's p_stage is written as"
                    + (f" ({', '.join(sorted(hanging))})" if hanging else "") + ", or remove it")
        return self

    def _check_choices(self, need) -> None:
        require_unique("choice group", [g.id for g in self.choice_groups])
        options: dict[str, set[str]] = {}
        for group in self.choice_groups:
            require_unique(f"option in choice group {group.id}", [o.id for o in group.options])
            options[group.id] = {o.id for o in group.options}
            for option in group.options:
                if option.assumption is not None:
                    need(option.assumption, f"choice {group.id}.{option.id}")
                if option.authorization_delta_months != 0:
                    if option.assumption is None:
                        raise ValueError(
                            f"choice {group.id}.{option.id}: a change to the authorization "
                            "month needs an owned assumption"
                        )
                    if self.authorization_month is None:
                        raise ValueError(
                            f"choice {group.id}.{option.id}: authorization_delta_months "
                            "needs an authorization_month on the model"
                        )

        def check_when(when: dict | None, where: str) -> None:
            for group_id, picked in (when or {}).items():
                if group_id not in options:
                    raise ValueError(f"{where}: unknown choice group '{group_id}'")
                for option_id in [picked] if isinstance(picked, str) else picked:
                    if option_id not in options[group_id]:
                        raise ValueError(
                            f"{where}: '{option_id}' is not an option of choice group "
                            f"'{group_id}'"
                        )

        for line in self.lines:
            check_when(line.when, f"line {line.id}")
        for risk in self.risks:
            check_when(risk.when, f"risk {risk.id}")
        if self.choice_groups and not self.scenarios:
            raise ValueError("a model with choice_groups must define its scenarios")
        for scenario in self.scenarios:
            check_when(scenario.choices, f"scenario {scenario.id}")
            missing = sorted(set(options) - set(scenario.choices))
            if missing:
                raise ValueError(
                    f"scenario {scenario.id}: no choice made for group(s) {missing}"
                )

    def choice_option(self, group_id: str, option_id: str) -> ChoiceOption:
        for group in self.choice_groups:
            if group.id == group_id:
                for option in group.options:
                    if option.id == option_id:
                        return option
        raise KeyError(f"{group_id}.{option_id}")

    def assumption(self, assumption_id: str) -> Assumption:
        for item in self.assumptions:
            if item.id == assumption_id:
                return item
        raise KeyError(assumption_id)

    @property
    def discount_rate_value(self) -> float:
        value = self.assumption(self.discount_rate).value
        assert value is not None  # guaranteed by _check_model
        return value

    def scenario(self, scenario_id: str = BASE_SCENARIO) -> Scenario:
        """Return a named scenario. 'base' exists implicitly: all revenue, no stop."""
        for item in self.scenarios:
            if item.id == scenario_id:
                return item
        if scenario_id == BASE_SCENARIO and not self.choice_groups:
            return Scenario(id=BASE_SCENARIO, description="All lines and all revenue.")
        derived = self._scenario_by_convention(scenario_id)
        if derived is not None:
            return derived
        raise KeyError(scenario_id)

    def _scenario_by_convention(self, scenario_id: str) -> Scenario | None:
        """`npv_if_<U>` and `npv_if_not_<U>` need no entry under `scenarios` when revenue
        in this model has that uncertainty as its p_stage: the first takes the
        uncertainty as true, the second as false."""
        if self.choice_groups:
            return None
        hanging = {rev.p_stage_uncertainty for rev in self.revenue if rev.p_stage_uncertainty}
        for prefix, outcome in (("npv_if_not_", False), ("npv_if_", True)):
            if scenario_id.startswith(prefix) and scenario_id[len(prefix):] in hanging:
                uncertainty = scenario_id[len(prefix):]
                return Scenario(
                    id=scenario_id,
                    description=f"Uncertainty {uncertainty} taken as "
                    f"{'true' if outcome else 'false'}: revenue that hangs on it is counted "
                    f"{'in full' if outcome else 'as nil'}.",
                    given={uncertainty: outcome},
                )
        return None
