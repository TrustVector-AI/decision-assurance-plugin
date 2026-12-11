"""The shipped source registry: loads, is complete, and keeps its own rules."""

from pathlib import Path

import pytest

from schemas.loader import load_cost_model
from schemas.registry import DEFAULT_REGISTRY, load_registry
from scripts import registry_check as rc

ROOT = Path(__file__).resolve().parent.parent
FETCHED = ROOT / "reports" / "_registry" / "fetched"

SEED_IDS = [
    "fedramp-act", "cmmc-rule", "dfars-7012", "far-21", "omb-m-24-15", "omb-a-130",
    "omb-a-94", "fedramp-cr26", "fedramp-deadlines", "fedramp-notices",
    "fedramp-marketplace", "nist-800-53", "nist-fips-199", "nist-800-37", "nist-800-171",
    "disa-srg", "cisa-bod", "asd-ism", "asd-irap", "eu-gdpr", "eu-nis2", "gao-fedramp",
    "gao-cost-guide", "gao-schedule", "bls-oews", "gsa-calc", "aace-18r97",
]


@pytest.fixture(scope="module")
def registry():
    return load_registry()


def test_registry_file_is_where_the_skills_expect_it():
    assert DEFAULT_REGISTRY == ROOT / "references" / "source-registry.yaml"
    assert DEFAULT_REGISTRY.is_file()


def test_registry_holds_every_seed_id(registry):
    ids = [entry.id for entry in registry.entries]
    assert all(seed in ids for seed in SEED_IDS)


# Sources whose page text changes with every item or commit (feeds, repository pages).
# A whole-page hash would report a change on every check, so these are held to their
# pinned quotes alone, which registry_check accepts as a baseline.
QUOTES_ONLY = {
    "fedramp-rules-repo", "fedramp-2026-markdown", "fedramp-notices-rss",
    "fedramp-changelog-rss", "asd-ism-oscal-mirror",
    # FedRAMP's agent guidance (P13). The fetch tool returned these pages only as
    # excerpts, so there is no whole text to hash here. Regulatory Watch polls each of
    # them by its own hash of the page as served (watch/feeds.yaml pages_to_poll).
    "fedramp-latest-rules", "fedramp-agents-guide", "fedramp-llms",
    # Added 2026-12-11 (eval case 21). csrc.nist.gov is read by WebFetch, whose text is
    # never the page's whole text, so a hash would never match: the quotes do the work.
    "nist-fips-140-3",
}


def test_every_quotes_only_page_about_agent_guidance_is_polled_by_the_watch(registry):
    import yaml
    feeds = yaml.safe_load((ROOT / "watch" / "feeds.yaml").read_text())
    polled = {page["registry_id"] for page in feeds["pages_to_poll"]}
    assert {"fedramp-latest-rules", "fedramp-agents-guide", "fedramp-llms"} <= polled
    tiers = {entry.id: entry.tier for entry in registry.entries}
    assert (tiers["fedramp-latest-rules"], tiers["fedramp-agents-guide"], tiers["fedramp-llms"]) == ("T2", "T3", "T3")


def test_readable_entries_are_dated_and_hashed(registry):
    for entry in registry.entries:
        if entry.access == "ok":
            assert entry.last_verified is not None, entry.id
            if entry.id in QUOTES_ONLY:
                assert entry.content_hash is None and entry.pinned_quotes, entry.id
            else:
                assert entry.content_hash is not None, entry.id
        else:
            assert entry.content_hash is None, entry.id


def test_watch_entries_and_their_tiers(registry):
    tiers = {entry.id: entry.tier for entry in registry.entries}
    assert tiers["fedramp-rules-repo"] == "T2"
    assert tiers["fedramp-2026-markdown"] == "T2-derived"
    assert tiers["fedramp-notices-rss"] == tiers["fedramp-changelog-rss"] == "T3"
    assert tiers["asd-ism-oscal"] == "T2"
    assert tiers["asd-ism-oscal-mirror"] == "T3"
    assert registry.entry("asd-ism-oscal-mirror").fallback_for == "asd-ism-oscal"
    assert registry.entry("asd-ism-oscal").url.startswith("https://www.cyber.gov.au/")


def test_derived_sources_cannot_carry_a_verdict_and_the_mirror_can(registry):
    from schemas.registry import citation_problems

    verdicts = [
        {"claim_id": "C1", "source_id": "asd-ism-oscal-mirror"},
        {"claim_id": "C2", "source_id": "fedramp-2026-markdown"},
        {"claim_id": "C3", "source_id": "fedramp-rules-repo"},
        {"claim_id": "C4", "source_id": None},
        {"claim_id": "C5", "source_id": "not-in-the-registry"},
    ]
    assert citation_problems(verdicts, registry) == [
        "claim C2: registry entry fedramp-2026-markdown is generated from another source; "
        "cite the source it is generated from",
    ]


def test_a_verdict_cited_to_the_mirror_waits_on_the_user_and_names_the_mirror(tmp_path):
    import json

    from schemas.validate import problems

    report = {
        "decision_id": "example", "as_of": "2026-12-05", "sources_checked_on": "2026-12-05",
        "verdicts": [{
            "claim_id": "C1", "verdict": "Supported", "tier": "T3", "source_id": "asd-ism-oscal-mirror",
            "url": "https://raw.githubusercontent.com/AustralianCyberSecurityCentre/ism-oscal/v2026.09.4/ISM_catalog.json",
            "quote": "EXAMPLE quote.", "source_version": "ISM v2026.09.4",
            "retrieved_at": "2026-12-05T12:00:00Z", "rationale": "EXAMPLE.",
        }],
    }
    path = tmp_path / "factcheck.json"
    path.write_text(json.dumps(report))
    assert problems("factcheck", path) == [
        "claim C1: registry entry asd-ism-oscal-mirror stands in for asd-ism-oscal when that source "
        "cannot be reached, so the verdict waits on the user's confirmation (check_status: needs user confirmation)"
    ]
    report["verdicts"][0]["check_status"] = "needs user confirmation"
    path.write_text(json.dumps(report))
    assert problems("factcheck", path) == []
    # Naming the official entry does not help: the page is still the mirror's.
    report["verdicts"][0].update(source_id="asd-ism-oscal", tier="T2")
    path.write_text(json.dumps(report))
    assert "raw.githubusercontent.com is not a host of registry entry asd-ism-oscal" in problems("factcheck", path)[0]


def test_factcheck_validation_checks_the_source_against_the_registry(tmp_path, registry):
    import json

    from schemas.validate import problems

    entry = registry.entry("fedramp-notices")
    good = {
        "claim_id": "C1", "verdict": "Contradicted", "tier": entry.tier, "source_id": entry.id,
        "url": entry.url, "quote": "EXAMPLE quote.", "source_version": "EXAMPLE",
        "retrieved_at": "2026-12-05T12:00:00Z", "rationale": "EXAMPLE.",
    }
    path = tmp_path / "factcheck.json"

    def check(**changes) -> list[str]:
        report = {"decision_id": "example", "as_of": "2026-12-05",
                  "sources_checked_on": "2026-12-05", "verdicts": [{**good, **changes}]}
        path.write_text(json.dumps(report))
        return problems("factcheck", path)

    assert check() == []
    assert "tier" in check(tier="T1")[0]                             # tier is the registry's
    assert "not a host of registry entry" in check(url="https://example.com/notices")[0]
    assert "not a registry id" in check(source_id="no-such-source")[0]
    assert "names the registry entry" in check(source_id=None)[0]
    assert "fetched in this run" in check(retrieved_at="2026-11-01T12:00:00Z")[0]
    assert "machine-checked" in check(check_status="machine-checked", source_changed=True)[0]


def test_unreachable_entries_carry_no_quotes(registry):
    for entry in registry.entries:
        if entry.access == "unreachable":
            assert entry.pinned_quotes == [], entry.id
            assert entry.doc_version is None, entry.id


def test_every_entry_explains_itself(registry):
    for entry in registry.entries:
        assert entry.notes.strip(), entry.id
        assert entry.url.startswith("https://"), entry.id


def test_deadlines_are_dated_and_sourced(registry):
    assert registry.deadlines
    for deadline in registry.deadlines:
        assert registry.has(deadline.source)


def test_example_cost_model_anchors_exist_in_the_registry(registry):
    for name in ("A.yaml", "B.yaml"):
        model = load_cost_model(ROOT / "examples" / "quickstart" / "costs" / name)
        for line in model.lines:
            if line.anchor:
                assert registry.has(line.anchor), f"{name} {line.id}: {line.anchor}"


@pytest.mark.skipif(not FETCHED.is_dir(), reason="local fetched texts are gitignored")
def test_registry_matches_the_locally_saved_fetches(registry):
    results = rc.check(registry, rc.load_fetched(FETCHED))
    changed = [(r.id, r.status) for r in results if r.status in (rc.QUOTE_MISSING, rc.HASH_CHANGED)]
    assert changed == []
