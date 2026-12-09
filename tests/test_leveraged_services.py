"""P12: leveraged-service claims, the FedRAMP terminology lookup, and the claims list
read from a record that still has nulls. Every document here is an EXAMPLE."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from schemas import intake
from schemas.verdict import REGION_UNSPECIFIED, LeveragedServiceCheck, Verdict
from scripts import registry_check as rc
from scripts import rules_diff as rd
from scripts import rules_read as rr
from test_rules_lookup import HOSTS, NOW, TAG, complete, definitions, site, web
from test_watch_fetch import Reply, Web, no_sleep

ROOT = Path(__file__).resolve().parent.parent
ATTACHMENT = ROOT / "examples" / "fernhill" / "decision.yaml"
BOUNDARY = ROOT / "tests" / "fixtures" / "boundary" / "decision.yaml"


def term(phrase: str, tmp_path: Path, net: Web | None = None, **kwargs):
    return rd.term(phrase, HOSTS, pins=tmp_path / "pins.json", open_url=net or web(), sleep=no_sleep,
                   now=NOW, **kwargs)


# --- the terminology check ----------------------------------------------------------


def test_a_defined_term_is_found_by_name_plural_or_listed_alternative(tmp_path):
    for phrase in ("Example Listing", "example listings", "EXAMPLE   LISTING"):
        found = term(phrase, tmp_path)
        assert found["usable"] and found["is_defined"] is True
        assert found["defined"]["id"] == "FRD-LST" and found["defined"]["path"] == "FRD.data.all.FRD-LST"
        assert found["defined"]["definition"] == "EXAMPLE: an entry in the example register."
    # The defined term is not also offered as its own nearest neighbour.
    assert [row["id"] for row in found["closest"]] == ["FRD-PRV"]


def test_an_absent_term_gets_the_closest_defined_terms_with_identifiers(tmp_path):
    found = term("Example Managed Listing Zone", tmp_path)
    assert found["usable"] and found["is_defined"] is False and found["defined"] is None
    assert found["is_used_in_the_rules"] is False and found["used_in"] == []
    first = found["closest"][0]
    assert (first["id"], first["term"], first["path"]) == ("FRD-LST", "Example Listing", "FRD.data.all.FRD-LST")
    assert first["shared_words"] == ["example", "listing"] and first["definition"].startswith("EXAMPLE")
    assert found["closest"][0]["score"] > found["closest"][1]["score"]
    assert (found["source_id"], found["tier"], found["release"]) == ("fedramp-latest-rules", "T2", TAG)
    assert found["source_version"] == f"{TAG} (last_updated 2098-07-01)"
    assert found["url"] == f"{rd.SITE_LATEST}/{rd.DEFINITIONS_FILE}" and found["retrieved_at"] == "2026-12-06T04:30:00Z"


def test_a_phrase_the_rules_use_without_defining_is_reported_as_used(tmp_path):
    found = term("review the example", tmp_path)
    assert found["is_defined"] is False and found["is_used_in_the_rules"] is True
    assert [row["id"] for row in found["used_in"]] == ["EXA-CSO-VAR"]
    assert found["used_in"][0]["path"] == "FRR.EXA.data.all.CSO.EXA-CSO-VAR"


def test_the_term_check_says_when_no_release_is_pinned_and_stops_on_another_pin(tmp_path):
    found = term("Provider", tmp_path)
    assert found["pin_status"] == "no release is pinned"
    assert any("Pinning a release is the user's decision" in note for note in found["notes"])
    (tmp_path / "pins.json").write_text(json.dumps({"fedramp_rules": {"release": "CR98.v06", "approved_by": "EXAMPLE"}}))
    stopped = term("Provider", tmp_path)
    assert stopped["usable"] is False and stopped["pinned_release"] == "CR98.v06"
    assert "The user must review CR98.v07" in stopped["reason"]
    (tmp_path / "pins.json").write_text(json.dumps({"fedramp_rules": {"release": TAG, "approved_by": "EXAMPLE"}}))
    assert term("Provider", tmp_path)["pin_status"] == f"matches the pinned release {TAG}"


def test_a_failed_fetch_or_mixed_releases_give_no_answer(tmp_path):
    down = Web({f"{rd.SITE_LATEST}/{rd.DATA_FILE}": OSError("connection reset")})
    found = term("Provider", tmp_path, down)
    assert found["usable"] is False and "could not be fetched in this run" in found["reason"]
    mixed = web(site({rd.DEFINITIONS_FILE: definitions("06")}))
    found = term("Provider", tmp_path, mixed)
    assert found["usable"] is False and "cannot be used together" in found["reason"]
    assert "is_defined" not in found


def test_the_saved_term_text_is_fedramps_words_and_is_not_taken_for_a_registry_page(tmp_path, monkeypatch, capsys):
    found = term("Example Managed Listing Zone", tmp_path)
    text = rd.term_text(found)
    assert "defines no term with this name" in text and "Example Listing (FRD-LST, FRD.data.all.FRD-LST" in text
    assert "EXAMPLE: an entry in the example register." in text and f"Release: {TAG}" in text
    folder = tmp_path / "fetched"
    folder.mkdir()
    (folder / "fedramp-terms-example-managed-listing-zone.txt").write_text(text)
    (folder / "fedramp-rules-EXA-CSO-LST.txt").write_text("EXAMPLE")
    assert rc.load_fetched(folder) == {}
    # The command line saves both files under a name made from the phrase.
    monkeypatch.setattr(rd, "term", lambda phrase, hosts, limit=5: found)
    monkeypatch.setattr(rd.wf, "load_config", lambda path: {"allowed_hosts": HOSTS})
    assert rd.main(["term", "Example Managed Listing Zone!", "--save", str(tmp_path / "saved")]) == rd.EXIT_SAME
    names = sorted(path.name for path in (tmp_path / "saved").iterdir())
    assert names == ["fedramp-terms-example-managed-listing-zone.json", "fedramp-terms-example-managed-listing-zone.txt"]
    assert json.loads(capsys.readouterr().out)["is_defined"] is False


def test_the_term_reader_ranks_by_shared_words_then_spelling():
    doc = {"FRD": {"data": {"all": {
        "FRD-AAA": {"term": "Managed Zone", "definition": "EXAMPLE one."},
        "FRD-BBB": {"term": "Example Listing", "definition": "EXAMPLE two.", "alts": ["example listings"]},
        "FRD-CCC": {"term": "Unrelated", "definition": "EXAMPLE three."},
        "FRD-DDD": {"definition": "EXAMPLE: no term, so it is skipped."},
    }}}}
    found = rr.term_lookup("Managed Zones", doc, {}, limit=2)
    assert found["defined"]["id"] == "FRD-AAA" and [row["id"] for row in found["closest"]] != []
    assert all(row["id"] != "FRD-AAA" and row["id"] != "FRD-DDD" for row in found["closest"])
    absent = rr.term_lookup("Customer Managed Zone", doc, {}, limit=3)
    assert absent["defined"] is None and absent["closest"][0]["id"] == "FRD-AAA"
    assert absent["closest"][0]["shared_words"] == ["managed", "zone"]
    assert all(row["shared_words"] == [] for row in absent["closest"][1:]) and absent["used_in_count"] == 0
    refused = rd.term("Provider", ["github.com"], pins=Path("/nonexistent/pins.json"), open_url=web(),
                      sleep=no_sleep, now=NOW)
    assert refused["usable"] is False                       # www.fedramp.gov is not on that list


# --- the claims list, read from a record that still has nulls --------------------------


def test_every_leveraged_service_becomes_a_claim_even_when_the_record_has_nulls():
    found = intake.claims(ATTACHMENT)
    assert found["decision_id"] and len(found["claims"]) == 5
    services = found["leveraged_services"]
    assert [item["id"] for item in services] == [f"LS{n}" for n in range(1, 7)]
    assert all(item["type"] == "leveraged_service" and item["region_unspecified"] for item in services)
    assert all("none is given in the record" in item["text"] for item in services)
    # The sixth entry was cut at an unquoted comma; it is read whole and the cut is reported.
    written = re.search(r"role: (.*?)}", [
        row for row in ATTACHMENT.read_text().splitlines() if row.strip().startswith("- {service:")][5]).group(1)
    assert "," in written and services[5]["role"] == written
    assert len(found["file_problems"]) == 1
    assert intake.main([str(ATTACHMENT), "--claims"]) == 0


def test_a_stated_region_is_carried_into_the_claim(tmp_path):
    record = {"decision_id": "EXAMPLE-1", "as_of": "2026-12-06", "claims": [],
              "leveraged_services": [{"service": "EXAMPLE Store", "provider": "EXAMPLE Co",
                                      "region": "example-region-1", "models": [], "role": "storage"}]}
    path = tmp_path / "decision.yaml"
    path.write_text(json.dumps(record))
    service = intake.claims(path)["leveraged_services"][0]
    assert service["region_unspecified"] is False and "region example-region-1" in service["text"]
    assert intake.claims(BOUNDARY)["leveraged_services"][0]["region_unspecified"] is True


# --- the verdict for a leveraged service ------------------------------------------------


def check(**more) -> dict:
    return {"service": "EXAMPLE Store", "provider": "EXAMPLE Co", "role": "storage", "region": "TBD",
            "listing_found": True, "listing_url": "https://marketplace.fedramp.gov/products/EXAMPLE",
            "listing_name": "EXAMPLE Store", "certification_type": "Rev5", "certification_class": "Moderate",
            "path": "Agency", "status": "FedRAMP Authorized", "region_in_scope": REGION_UNSPECIFIED,
            "role_in_scope": "yes", **more}


def verdict(label: str = "Partially supported", rationale: str | None = None, **more) -> dict:
    data = {"claim_id": "LS1", "verdict": label, "tier": "T3", "source_id": "fedramp-marketplace",
            "url": "https://marketplace.fedramp.gov/products/EXAMPLE", "quote": "EXAMPLE Store FedRAMP Authorized",
            "source_version": "listing as fetched 2026-12-06", "retrieved_at": "2026-12-06T04:30:00Z",
            "rationale": rationale or f"The listing is Authorized; {REGION_UNSPECIFIED}.",
            "leveraged_service": check(), **more}
    if label == "Unverifiable":
        for name in ("tier", "url", "quote", "source_version", "retrieved_at"):
            data[name] = None
    return data


def test_a_service_with_region_tbd_cannot_be_confirmed_in_scope():
    found = Verdict.model_validate(verdict())
    assert found.leveraged_service.region_in_scope == REGION_UNSPECIFIED
    assert found.leveraged_service.scope_confirmed is False
    with pytest.raises(ValidationError, match="Supported needs the listing to cover the record's region"):
        Verdict.model_validate(verdict("Supported"))
    with pytest.raises(ValidationError, match="the rationale must say 'region unspecified; cannot confirm scope'"):
        Verdict.model_validate(verdict(rationale="The listing is Authorized."))
    for region in ("TBD", "tbd", None, "", "unknown"):
        with pytest.raises(ValidationError, match="the record gives no region"):
            LeveragedServiceCheck.model_validate(check(region=region, region_in_scope="yes"))
    with pytest.raises(ValidationError, match="the record gives region example-region-1"):
        LeveragedServiceCheck.model_validate(check(region="example-region-1"))


def test_a_stated_region_the_listing_covers_can_be_supported():
    data = verdict("Supported", rationale="The listing covers the region and the role.")
    data["leveraged_service"] = check(region="example-region-1", region_in_scope="yes")
    assert Verdict.model_validate(data).leveraged_service.scope_confirmed is True
    data["leveraged_service"] = check(region="example-region-1", region_in_scope="not stated in the listing")
    with pytest.raises(ValidationError, match="Supported needs"):
        Verdict.model_validate(data)
    data["leveraged_service"] = check(region="example-region-1", region_in_scope="yes", role_in_scope="no")
    with pytest.raises(ValidationError, match="Supported needs"):
        Verdict.model_validate(data)


def test_without_a_listing_the_verdict_is_unverifiable_and_a_provider_page_is_secondary():
    no_listing = {"listing_found": None, "listing_url": None, "listing_name": None, "certification_type": None,
                  "certification_class": None, "path": None, "status": None, "role_in_scope": "not checked",
                  "secondary_sources": [{"url": "https://example.com/compliance",
                                         "what_it_supports": "EXAMPLE: the provider's own scope page"}]}
    data = verdict("Unverifiable", rationale=f"The Marketplace could not be read; {REGION_UNSPECIFIED}.")
    data["leveraged_service"] = check(**no_listing)
    assert Verdict.model_validate(data).leveraged_service.scope_confirmed is False
    # A provider's own page cannot carry an evidence verdict for the service.
    held = verdict(rationale=f"From the provider's page; {REGION_UNSPECIFIED}.", source_id=None,
                   url="https://example.com/compliance", tier="T4")
    held["leveraged_service"] = check(**no_listing)
    with pytest.raises(ValidationError, match="no Marketplace listing was read"):
        Verdict.model_validate(held)
    with pytest.raises(ValidationError, match="cannot be stated"):
        LeveragedServiceCheck.model_validate(check(**{**no_listing, "status": "FedRAMP Authorized"}))
    with pytest.raises(ValidationError, match="scope cannot be confirmed without a Marketplace listing"):
        LeveragedServiceCheck.model_validate(check(**{**no_listing, "role_in_scope": "yes"}))
    # Not found is the same: the Marketplace was read and holds no such listing.
    data["leveraged_service"] = check(**{**no_listing, "listing_found": False})
    assert Verdict.model_validate(data).verdict.value == "Unverifiable"


def test_a_found_listing_is_cited_to_the_marketplace_with_its_url_and_status():
    with pytest.raises(ValidationError, match="source_id must be fedramp-marketplace"):
        Verdict.model_validate(verdict(source_id="aws-services-in-scope"))
    with pytest.raises(ValidationError, match="has a listing_url and a status"):
        LeveragedServiceCheck.model_validate(check(status=None))
    with pytest.raises(ValidationError):
        LeveragedServiceCheck.model_validate(check(certification_type="Rev4"))


# --- terminology findings in a verdict, and the self-check ---------------------------------


def closest_term() -> dict:
    return {"id": "FRD-LST", "term": "Example Listing", "json_path": "FRD.data.all.FRD-LST",
            "definition": "EXAMPLE: an entry in the example register."}


def term_verdict(label: str = "Partially supported", rationale: str | None = None, **check) -> dict:
    entry = {"phrase": "Example Managed Listing Zone", "release": TAG, "is_defined": False,
             "used_in_rules": False, "closest": [closest_term()], **check}
    return {"claim_id": "C4", "verdict": label, "tier": "T2", "source_id": "fedramp-latest-rules",
            "url": f"{rd.SITE_LATEST}/{rd.DEFINITIONS_FILE}", "quote": "EXAMPLE: an entry in the example register.",
            "source_version": f"{TAG} (last_updated 2098-07-01)", "retrieved_at": "2026-12-06T04:30:00Z",
            "rationale": rationale or (f"'Example Managed Listing Zone' is not a term of {TAG}; no release is "
                                       "pinned. Closest defined term: Example Listing (FRD-LST)."),
            "terminology": [entry]}


def test_a_term_fedramp_does_not_use_is_supported_only_as_a_stated_paraphrase_and_names_the_closest_terms():
    assert Verdict.model_validate(term_verdict()).terminology[0].is_fedramps is False
    # Maintainer note, 2026-12-06: reject the exact-wording rule. A faithful paraphrase can be
    # Supported; the rationale must say it is one.
    # Saying "paraphrase" is not enough: the verdict names the rule text it restates
    # and waits on the user, because whether the rule supports the claim is a judgment.
    worded = f"'Example Managed Listing Zone' is not a term of {TAG}; a paraphrase of FRD-LST."
    with pytest.raises(ValidationError, match="only as a paraphrase of rule text"):
        Verdict.model_validate(term_verdict("Supported", rationale=worded))
    source = [{"rule_id": "EXA-CSO-LST", "quote": "EXAMPLE: providers MUST list the offering."}]
    with pytest.raises(ValidationError, match="only as a paraphrase of rule text"):
        Verdict.model_validate({**term_verdict("Supported", rationale=worded), "paraphrase_of": source})
    confirmed = {**term_verdict("Supported", rationale=worded), "paraphrase_of": source,
                 "check_status": "needs user confirmation"}
    assert Verdict.model_validate(confirmed).paraphrase_of[0].rule_id == "EXA-CSO-LST"
    with pytest.raises(ValidationError, match="closest defined terms with identifiers"):
        Verdict.model_validate(term_verdict(rationale="Example Managed Listing Zone is not FedRAMP's term."))
    with pytest.raises(ValidationError, match="must name the term"):
        Verdict.model_validate(term_verdict(rationale=f"Not a term of {TAG}; closest FRD-LST."))
    with pytest.raises(ValidationError, match="closest defined terms are listed"):
        Verdict.model_validate(term_verdict(closest=[]))
    with pytest.raises(ValidationError, match="exactly when is_defined is true"):
        Verdict.model_validate(term_verdict(is_defined=True))
    # A term the rules do define or use does not hold the verdict down.
    defined = term_verdict("Supported", rationale="Example Listing is a defined term (FRD-LST).",
                           phrase="Example Listing", is_defined=True, defined=closest_term(), closest=[])
    assert Verdict.model_validate(defined).terminology[0].is_fedramps is True


def test_the_self_check_holds_a_terminology_entry_to_the_saved_lookup(tmp_path):
    from scripts import selfcheck

    folder = tmp_path / "fetched"
    folder.mkdir()
    verdict = Verdict.model_validate(term_verdict())
    codes = [item["code"] for item in selfcheck.check_terminology(verdict, folder)]
    assert codes == ["term-check-not-saved"]
    saved = term("Example Managed Listing Zone", tmp_path)
    name = f"fedramp-terms-{selfcheck.term_slug('Example Managed Listing Zone')}.json"
    assert name == "fedramp-terms-example-managed-listing-zone.json"
    (folder / name).write_text(json.dumps(saved))
    assert selfcheck.check_terminology(verdict, folder) == []
    # The closest term must be the one the lookup printed first, in the file's own words.
    wrong = term_verdict(rationale=f"'Example Managed Listing Zone' is not a term of {TAG}; no release is "
                                   "pinned. Closest defined term: Provider (FRD-PRV).",
                         closest=[{"id": "FRD-PRV", "term": "Provider", "json_path": "FRD.data.all.FRD-PRV",
                                   "definition": "EXAMPLE: someone who provides."}])
    found = selfcheck.check_terminology(Verdict.model_validate(wrong), folder)
    assert [item["code"] for item in found] == ["term-check-mismatch"]
    assert "not the definitions file's own text" in found[0]["message"]
    assert "printed first is FRD-LST" in found[0]["message"]
    unpinned = term_verdict(rationale=f"'Example Managed Listing Zone' is not a term of {TAG}. "
                                      "Closest defined term: Example Listing (FRD-LST).")
    found = selfcheck.check_terminology(Verdict.model_validate(unpinned), folder)
    assert [item["code"] for item in found] == ["unpinned-release-not-stated"]


def test_the_self_check_wants_a_verdict_with_listing_fields_for_every_leveraged_service():
    from schemas.verdict import FactCheckReport
    from scripts import selfcheck

    record = {"leveraged_services": [{"service": "EXAMPLE Store", "provider": "EXAMPLE Co", "region": "TBD",
                                      "role": "storage"},
                                     {"service": "EXAMPLE Queue", "provider": "EXAMPLE Co", "region": "TBD",
                                      "role": "queue"},
                                     {"service": "EXAMPLE Cache", "provider": "EXAMPLE Co", "region": "TBD",
                                      "role": "cache"}]}
    plain = verdict("Unverifiable", rationale="Not looked up.", claim_id="LS2")
    plain.pop("leveraged_service")
    other = verdict(claim_id="LS3")
    report = FactCheckReport.model_validate({"decision_id": "EXAMPLE-1", "as_of": "2026-12-06",
                                             "sources_checked_on": "2026-12-06",
                                             "verdicts": [verdict(), plain, other]})
    found = selfcheck.check_leveraged_services(report, record)
    assert [(item["code"], item["where"]) for item in found] == [
        ("leveraged-service-without-listing-fields", "leveraged service LS2 (EXAMPLE Queue)"),
        ("leveraged-service-mismatch", "leveraged service LS3 (EXAMPLE Cache)")]
    report.verdicts.pop()
    found = selfcheck.check_leveraged_services(report, record)
    assert found[-1]["code"] == "leveraged-service-without-verdict"
    assert selfcheck.check_leveraged_services(report, {}) == []


# --- vendor-neutral -------------------------------------------------------------------------


def test_no_vendor_named_in_the_supplied_record_is_named_anywhere_else_in_the_plugin():
    """Vendor names may appear in a decision record the user supplies, and nowhere else: not
    in code, defaults, prompts, references, tests or eval cases."""
    supplied = [ATTACHMENT, ROOT / "examples" / "fernhill" / "costs" / "A_whole_product.yaml",
                ROOT / "examples" / "fernhill" / "costs" / "B_federal_edition.yaml"]
    names: set[str] = set()
    for service in intake.claims(ATTACHMENT)["leveraged_services"]:
        for field in ("service", "provider"):
            for part in re.split(r"[,/()]| on | in ", str(service.get(field) or "")):
                part = part.strip()
                if len(part) >= 3 and part.lower() not in ("self", "self-hosted"):
                    names.add(part)
    # Model names are left out: the plugin runs in Claude Code and says so throughout.
    assert len(names) >= 8
    words = names
    pattern = re.compile(r"(?<![A-Za-z])(" + "|".join(re.escape(word) for word in sorted(words)) + r")(?![A-Za-z])")
    found = []
    for folder in ("skills", "commands", "agents", "scripts", "schemas", "references", "evals", "tests",
                   "examples", "watch"):
        for path in (ROOT / folder).rglob("*"):
            if not path.is_file() or path in supplied or path.suffix not in (".py", ".md", ".yaml", ".yml", ".json", ".txt"):
                continue
            if any(part in (".venv", "__pycache__", "fedramp-rules", "fedramp-rules-diff", "ism", "ism-diff",
                            "inbox", "digests", "state", "sample-output")
                   for part in path.parts):
                # Downloads of official sources are not the plugin's words; a sample
                # report written from the record names what the record names.
                continue
            for hit in set(pattern.findall(path.read_text(encoding="utf-8", errors="replace"))):
                found.append(f"{path.relative_to(ROOT)}: {hit}")
    assert found == [], found


def test_the_self_check_finds_a_paraphrase_quote_in_the_saved_rule_record(tmp_path):
    from scripts import selfcheck
    folder = tmp_path / "fetched"
    folder.mkdir()
    (folder / "fedramp-rules-EXA-CSO-LST.txt").write_text(
        "FedRAMP rules record EXA-CSO-LST\nEXAMPLE: providers MUST list the offering in the register.\n")
    good = Verdict.model_validate({
        **term_verdict("Supported", rationale=f"'Example Managed Listing Zone' is not a term of {TAG}; closest FRD-LST."),
        "check_status": "needs user confirmation",
        "paraphrase_of": [{"rule_id": "EXA-CSO-LST", "quote": "providers MUST list the offering"}]})
    assert selfcheck.check_paraphrase_sources(good, folder) == []
    wrong = good.model_copy(update={"paraphrase_of": [
        good.paraphrase_of[0].model_copy(update={"quote": "providers MUST publish every package"})]})
    assert [p["code"] for p in selfcheck.check_paraphrase_sources(wrong, folder)] == ["paraphrase-quote-not-in-rule"]
    missing = good.model_copy(update={"paraphrase_of": [
        good.paraphrase_of[0].model_copy(update={"rule_id": "EXA-CSO-NONE"})]})
    assert [p["code"] for p in selfcheck.check_paraphrase_sources(missing, folder)] == ["paraphrase-rule-not-saved"]
