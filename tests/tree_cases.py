"""EXAMPLE decision records with tiny cost models, for the decision-tree and summary tests.

Every figure here is invented for testing. A cost model built by `cost_model` has one
one-time line and a discount rate of 0, so a terminal's NPV can be worked out by hand:

    cost given as one number c            NPV = -c at P50 and at P80
    cost given as (low, likely, high)     P50 cost = (low + 4 * likely + high) / 6
                                          P80 cost = P50 + 0.8416 * (high - low) / 6
                                          NPV = -cost at each level

`write_case` writes <folder>/decision.yaml and <folder>/costs/<terminal>.yaml and
returns the path of the record.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from schemas import DecisionRecord


def cost_model(model_id: str, cost) -> dict:
    low, likely, high = cost if isinstance(cost, tuple) else (cost, cost, cost)
    return {
        "model_id": model_id, "currency": "USD", "horizon_years": 1, "estimate_class": 5,
        "discount_rate": "DR",
        "lines": [{"id": "L1", "wbs": "opportunity_cost", "low": low, "likely": likely,
                   "high": high, "unit": "USD", "timing": "one_time", "start_month": 1,
                   "assumption": "A1"}],
        "assumptions": [
            {"id": "DR", "text": "EXAMPLE", "owner": "EXAMPLE", "basis": "EXAMPLE",
             "range": [0, 0.5], "who_can_confirm": "EXAMPLE", "value": 0},
            {"id": "A1", "text": "EXAMPLE", "owner": "EXAMPLE", "basis": "EXAMPLE",
             "range": [0, 1e12], "who_can_confirm": "EXAMPLE"},
        ],
    }


def unc(uid: str, p: float, name: str | None = None, basis: str = "assumption") -> dict:
    return {"id": uid, "name": name or f"EXAMPLE {uid}", "p": p, "basis": basis,
            "owner": "EXAMPLE", "who_can_confirm": f"EXAMPLE confirmer {uid}",
            "evidence_needed": f"EXAMPLE evidence {uid}"}


def T(tid: str, ref: str | None = None) -> dict:
    return {"id": tid, "type": "terminal", "payoff_ref": ref or f"costs/{tid}.yaml#base"}


def C(cid: str, uncertainty: str, children: list[str], probabilities=None) -> dict:
    node = {"id": cid, "type": "chance", "uncertainty": uncertainty, "children": children}
    if probabilities is not None:
        node["probabilities"] = probabilities
    return node


def D(did: str, children: list[str]) -> dict:
    return {"id": did, "type": "decision", "children": children}


GATE = {"id": "G1", "when": "EXAMPLE review", "owner": "EXAMPLE Owner",
        "proceed_if": ["EXAMPLE signed letter received by 2027-01-01"]}


def record_dict(name, options, uncertainties, tree, option_names=None, cost_refs=None,
                gates=None) -> dict:
    return {
        "decision_id": name, "as_of": "2026-12-05", "question": f"EXAMPLE case {name}",
        "owner": "EXAMPLE",
        "options": [
            {"id": o, "name": (option_names or {}).get(o, f"EXAMPLE option {o}"),
             **({"cost_ref": cost_refs[o]} if cost_refs and o in cost_refs else {})}
            for o in options
        ],
        "uncertainties": uncertainties,
        "tree": tree,
        "gates": gates if gates is not None else [GATE],
    }


def in_memory(options, uncertainties, tree, **kwargs) -> DecisionRecord:
    return DecisionRecord.model_validate(record_dict("example-case", options, uncertainties,
                                                     tree, **kwargs))


def write_case(folder: Path, name, options, uncertainties, tree, costs, **kwargs) -> Path:
    (folder / "costs").mkdir(parents=True, exist_ok=True)
    for terminal, cost in costs.items():
        (folder / "costs" / f"{terminal}.yaml").write_text(
            yaml.safe_dump(cost_model(terminal.replace("-", "_"), cost))
        )
    path = folder / "decision.yaml"
    path.write_text(yaml.safe_dump(record_dict(name, options, uncertainties, tree, **kwargs),
                                   sort_keys=False))
    return path


# --- named cases (the working for each is in the test that uses it) -------------------


def one_chance(folder: Path, name: str, p: float, costs: dict, options=("A", "B"),
               **kwargs) -> Path:
    """A is a sure thing; B depends on U1 (first child By with probability p).
    `options` only sets the order the record lists them in."""
    return write_case(
        folder, name, list(options), [unc("U1", p)],
        [D("D1", list(options)), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn")],
        costs, **kwargs,
    )


def nested_p80(folder: Path) -> Path:
    """Option A: U1 (0.5) -> if yes a nested decision between 'risky' and 'safe'."""
    return write_case(
        folder, "example-nested-p80", ["A", "B"], [unc("U1", 0.5)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), D("Ay", ["risky", "safe"]),
         T("risky"), T("safe"), T("An"), T("B")],
        {"risky": (0, 80, 250), "safe": 100, "An": 100, "B": 5000},
    )
