"""Code review 0.4, fact-check enforcement: each test failed before its fix.

Quotes, the re-check, user copies, mirrors and rule records (scripts.selfcheck and
schemas.report_checks); the figures and recommendation checks; intake's listing of
nulls; the registry comparison; the summary; the rate check."""

from __future__ import annotations

import copy
import datetime
import json
import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from schemas import intake, report_checks, validate
from schemas import verdict as verdict_schema
from schemas.registry import load_registry, with_libraries
from schemas.report_checks import report_problems
from schemas.verdict import FactCheckReport, Verdict
from scripts import decision_tree as dt
from scripts import rate_check, registry_check, selfcheck, summary

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = with_libraries(load_registry(libraries=False), ["iso-27001", "aiuc-1"])
NOW = datetime.datetime(2026, 12, 8, 13, 0, tzinfo=datetime.timezone.utc)
FILLER = " ".join(f"Filler sentence number {i} about something else entirely." for i in range(40))
PAGE = ("EXAMPLE PAGE. Organizations are not required to encrypt backups in this tier. " + FILLER
        + " Agencies must review the plan annually. Use of the service is unauthorized for "
        "federal data. The system is noncompliant with the baseline.")
TRUE_QUOTE = "Agencies must review the plan annually."


def v(**changes) -> dict:
    base = {"claim_id": "C1", "verdict": "Supported", "tier": "T2", "source_id": "nist-800-53",
            "url": "https://csrc.nist.gov/pubs/sp/800/53/r5/upd1/final",
            "source_version": "Rev. 5 EXAMPLE", "retrieved_at": "2026-12-08T12:00:00Z",
            "rationale": "EXAMPLE rationale.", "check_status": "machine-checked",
            "quote": TRUE_QUOTE, "fetch_file": "nist-800-53.txt", "_hash_of": "nist-800-53.txt"}
    base.update(changes)
    return base


def check(tmp_path: Path, files: dict[str, str], verdicts: list[dict], decision: str | None = None,
          recheck: dict[str, object] | None = None, decision_id: str = "example") -> list[dict]:
    """Write a report, its saved pages and (optionally) re-check replies; run the self-check."""
    root = tmp_path / "run"
    shutil.rmtree(root, ignore_errors=True)
    fetched = root / "fetched"
    fetched.mkdir(parents=True)
    for name, text in files.items():
        target = fetched / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    written = []
    for item in verdicts:
        item = dict(item)
        named = item.pop("_hash_of", None)
        if named:
            item["fetch_sha256"] = selfcheck.file_hash(fetched / named)
        written.append(item)
    report = root / "factcheck.json"
    report.write_text(json.dumps({"decision_id": decision_id, "as_of": "2026-12-08",
                                  "sources_checked_on": "2026-12-08", "verdicts": written}), "utf-8")
    for name, reply in (recheck or {}).items():
        (root / "recheck").mkdir(exist_ok=True)
        (root / "recheck" / name).write_text(reply if isinstance(reply, str) else json.dumps(reply), "utf-8")
    record = None
    if decision is not None:
        record = root / "decision.yaml"
        record.write_text(decision, encoding="utf-8")
    return selfcheck.check_factcheck(report, record, None, False, REGISTRY, NOW)


def codes(*args, **kwargs) -> list[str]:
    return [item["code"] for item in check(*args, **kwargs)]


# --- C1, C2: the quote is one unbroken passage, cut at word edges, and long enough -------


def test_the_true_quote_is_clean(tmp_path):
    assert codes(tmp_path, {"nist-800-53.txt": PAGE}, [v()]) == []


@pytest.mark.parametrize("quote", [
    "Organizations are ... required to encrypt backups",          # drops "not"
    "Organizations are … required to encrypt backups",
    "Organizations [...] must review the plan annually",          # two sentences far apart
])
def test_a_quote_with_an_ellipsis_is_refused(tmp_path, quote):
    found = check(tmp_path, {"nist-800-53.txt": PAGE}, [v(quote=quote)])
    assert [item["code"] for item in found] == ["quote-has-ellipsis"]
    assert "one unbroken passage" in found[0]["message"]


@pytest.mark.parametrize("quote", [
    "authorized for federal data",             # the page says "unauthorized"
    "compliant with the baseline",             # the page says "noncompliant"
    "Agencies must review the plan annual",    # stops inside "annually"
])
def test_a_quote_cut_inside_a_word_is_not_found(tmp_path, quote):
    assert codes(tmp_path, {"nist-800-53.txt": PAGE}, [v(quote=quote)]) == ["quote-not-in-saved-page"]


def test_a_quote_may_end_before_punctuation_or_at_the_end_of_the_page(tmp_path):
    assert codes(tmp_path, {"nist-800-53.txt": PAGE}, [v(quote="Agencies must review the plan annually")]) == []
    assert codes(tmp_path, {"nist-800-53.txt": PAGE}, [v(quote="noncompliant with the baseline.")]) == []


@pytest.mark.parametrize("quote", ["the", "must review", "(a) to (b)"])
def test_a_quote_under_two_words_or_twelve_characters_is_refused(tmp_path, quote):
    page = PAGE + " See (a) to (b) of the rule."
    assert "quote-too-short" in codes(tmp_path, {"nist-800-53.txt": page}, [v(quote=quote)])


def test_a_two_word_quote_of_twelve_characters_is_long_enough(tmp_path):
    # A Marketplace status and a control count are two words; both are whole passages.
    page = PAGE + " The baseline has 323 controls in all."
    assert "quote-too-short" not in codes(tmp_path, {"nist-800-53.txt": page}, [v(quote="323 controls")])


# --- C3: the saved re-check reply is read ------------------------------------------------

RECORD_C1 = ("decision_id: example\nclaims:\n- {id: C1, type: numeric, high_stakes: true, "
             "text: EXAMPLE agencies review annually}\n")


def rechecked(**changes) -> dict:
    return v(rechecked=True, recheck_agrees=True, **changes)


def reply(label: str, claim_id: str = "C1") -> dict:
    return {"claim_id": claim_id, "verifier": "decision-assurance:source-verifier",
            "reply": {"verdict": label, "quote": "EXAMPLE words", "rationale": "EXAMPLE"}}


def test_a_recheck_reply_that_agrees_is_clean_in_both_saved_shapes(tmp_path):
    files = {"nist-800-53.txt": PAGE}
    assert codes(tmp_path, files, [rechecked()], RECORD_C1, {"C1.json": reply("Supported")}) == []
    flat = {"claim_id": "C1", "verdict": "Supported"}
    assert codes(tmp_path, files, [rechecked()], RECORD_C1, {"C1.json": flat}) == []


def test_a_recheck_reply_with_another_verdict_means_disputed(tmp_path):
    found = check(tmp_path, {"nist-800-53.txt": PAGE}, [rechecked()], RECORD_C1,
                  {"C1.json": reply("Contradicted")})
    assert [item["code"] for item in found] == ["recheck-disagrees"]
    assert "Disputed" in found[0]["message"]


def test_a_reply_for_another_claim_that_mentions_this_one_is_not_its_reply(tmp_path):
    other = reply("Supported", claim_id="C2")
    other["reply"]["rationale"] = "EXAMPLE unlike C1, this one holds."
    files = {"nist-800-53.txt": PAGE}
    assert codes(tmp_path, files, [rechecked()], RECORD_C1, {"C2.json": other}) == ["recheck-reply-missing"]
    # A file named for the claim that holds another claim's reply is not its reply either.
    assert codes(tmp_path, files, [rechecked()], RECORD_C1, {"C1.json": other}) == ["recheck-reply-missing"]
    assert codes(tmp_path, files, [rechecked()], RECORD_C1, {"C1.json": "not json"}) == ["recheck-reply-missing"]


def test_the_shipped_recheck_replies_pass():
    folder = ROOT / "examples" / "quarry" / "sample-output"
    report = FactCheckReport.model_validate(json.loads((folder / "factcheck.json").read_text("utf-8")))
    checked = [item for item in report.verdicts if item.rechecked]
    assert {item.claim_id for item in checked} == {"C5", "C6"}
    for item in checked:
        assert selfcheck.check_recheck(item, folder) == []


# --- C4: a copy the user supplied ----------------------------------------------------------

ISO = dict(source_id="iso-27001", url="https://www.iso.org/standard/27001", tier="T2",
           source_version="ISO/IEC 27001 EXAMPLE edition",
           rationale="EXAMPLE. The user's copy of ISO 27001, EXAMPLE edition.",
           quote="The organization shall determine the boundaries")
ISO_TEXT = "EXAMPLE The organization shall determine the boundaries of the ISMS."
AIUC = dict(source_id="aiuc-1-standard", url="https://standard.aiuc-1.com/changelog", tier="T2",
            source_version="EXAMPLE edition", quote="Providers shall test the model")
AIUC_TEXT = "EXAMPLE Providers shall test the model against adversarial prompts quarterly."


def test_a_user_copy_saved_as_the_skill_says_belongs_to_its_entry(tmp_path):
    name = "iso-27001.user-copy.txt"
    confirmed = v(**ISO, check_status="needs user confirmation", fetch_file=name, _hash_of=name)
    assert codes(tmp_path, {name: ISO_TEXT}, [confirmed]) == []
    assert codes(tmp_path, {name: ISO_TEXT}, [dict(confirmed, check_status="machine-checked")]) == [
        "user-copy-unconfirmed"]


def test_fetch_file_must_name_the_file_the_hash_is_of(tmp_path):
    files = {"nist-800-53.txt": PAGE}
    assert codes(tmp_path, files, [v(fetch_file="../../../etc/passwd")]) == ["fetch-file-mismatch"]
    assert codes(tmp_path, files, [v(fetch_file=None)]) == ["fetch-file-mismatch"]


def test_whether_a_verdict_rests_on_a_user_copy_is_read_from_the_hashed_file(tmp_path):
    files = {"aiuc-1-standard.user-copy.txt": AIUC_TEXT, "aiuc-1-standard.txt": "EXAMPLE changelog page."}
    hidden = v(**AIUC, fetch_file="aiuc-1-standard.txt", _hash_of="aiuc-1-standard.user-copy.txt")
    found = codes(tmp_path, files, [hidden])
    assert "user-copy-unconfirmed" in found and "fetch-file-mismatch" in found
    # A copy saved under a name of the checker's own is still a copy.
    renamed = "aiuc-1-standard-user-copy.txt"
    assert codes(tmp_path, {renamed: AIUC_TEXT}, [v(**AIUC, fetch_file=renamed, _hash_of=renamed)]) == [
        "user-copy-unconfirmed"]
    assert codes(tmp_path, {renamed: AIUC_TEXT}, [v(**AIUC, fetch_file=renamed, _hash_of=renamed,
                                                    check_status="needs user confirmation")]) == []


# --- C5: mirrors and generated sources ------------------------------------------------------

MIRROR_TEXT = "EXAMPLE ism-oscal mirror README. Control ISM-0001 requires an EXAMPLE approval."
MIRROR_QUOTE = "Control ISM-0001 requires an EXAMPLE approval"


def test_a_file_saved_for_the_mirror_is_not_the_primary_entrys_file(tmp_path):
    name = "asd-ism-oscal-mirror.txt"
    passed_off = v(source_id="asd-ism", url="https://www.cyber.gov.au/ism", source_version="EXAMPLE 2026-12",
                   quote=MIRROR_QUOTE, fetch_file=name, _hash_of=name)
    assert codes(tmp_path, {name: MIRROR_TEXT}, [passed_off]) == [
        "quote-from-another-source", "fetch-file-for-another-source"]
    # A file named <id>-<something> still belongs to <id> when no other entry owns the name.
    own = "nist-800-53-part-2.txt"
    assert codes(tmp_path, {own: PAGE}, [v(fetch_file=own, _hash_of=own)]) == []


@pytest.mark.parametrize("url", [
    "https://github.com/FedRAMP/2026-markdown/blob/main/x.md",
    "https://github.com:443/FedRAMP/2026-markdown/blob/main/x.md",
    "https://github.com/fedramp/2026-MARKDOWN/blob/main/x.md",
    "https://github.com//FedRAMP/2026-markdown/blob/main/x.md",
    "https://github.com/./FedRAMP/2026-markdown/blob/main/x.md",
    "https://raw.githubusercontent.com/FedRAMP/2026-markdown/main/x.md",
    "https://raw.githubusercontent.com/FedRAMP/2026-markdown/some-branch/docs/y.md",
])
def test_a_generated_sources_page_is_caught_however_its_url_is_written(tmp_path, url):
    name = "fedramp-rules-repo.txt"
    text = "EXAMPLE generated markdown. Providers follow the EXAMPLE process."
    relabelled = v(source_id="fedramp-rules-repo", url=url, source_version="EXAMPLE",
                   quote="Providers follow the EXAMPLE process", fetch_file=name, _hash_of=name)
    assert "never-cited" in codes(tmp_path, {name: text}, [relabelled])


def test_the_rules_repository_itself_can_still_be_cited(tmp_path):
    name = "fedramp-rules-repo.txt"
    text = "EXAMPLE README of the rules repository. Providers follow the EXAMPLE process."
    own = v(source_id="fedramp-rules-repo", url="https://github.com/FedRAMP/rules/blob/main/README.md",
            source_version="EXAMPLE", quote="Providers follow the EXAMPLE process", fetch_file=name, _hash_of=name)
    assert codes(tmp_path, {name: text}, [own]) == []


def test_a_mirror_page_under_another_entrys_id_still_waits_on_the_user(tmp_path):
    name = "fedramp-rules-repo.txt"
    relabelled = v(source_id="fedramp-rules-repo", source_version="EXAMPLE 2026-12", quote=MIRROR_QUOTE,
                   url="https://github.com/AustralianCyberSecurityCentre/ism-oscal/blob/main/README.md",
                   fetch_file=name, _hash_of=name)
    found = codes(tmp_path, {name: MIRROR_TEXT}, [relabelled])
    assert "fallback-unconfirmed" in found and "url-of-another-entry" in found


def test_a_page_of_another_entry_on_the_same_host_is_named(tmp_path):
    notices = REGISTRY.entry("fedramp-notices")
    deadlines = REGISTRY.entry("fedramp-deadlines")
    report = FactCheckReport.model_validate({
        "decision_id": "example", "as_of": "2026-12-08", "sources_checked_on": "2026-12-08",
        "verdicts": [{k: val for k, val in v(source_id=deadlines.id, tier=deadlines.tier, url=notices.url).items()
                      if k != "_hash_of"},
                     {k: val for k, val in v(claim_id="C2", source_id=deadlines.id, tier=deadlines.tier,
                                             url=deadlines.url).items() if k != "_hash_of"}]})
    found = [(item["code"], item["where"]) for item in report_problems(report, REGISTRY)]
    assert found == [("url-of-another-entry", "claim C1")]


# --- C6: a FedRAMP rule record is the cited rule's own ------------------------------------------

RULES_URL = "https://www.fedramp.gov/2026/rules/"
LOOKUP = {"usable": True, "release": "CR26.v33", "last_updated": "2026-11-01",
          "json_path": "FRR.FRC.data.all.APP.FRC-APP-AAA", "file": "fedramp-consolidated-rules.json",
          "retrieved_at": "2026-12-08T12:00:00Z", "url": RULES_URL, "source_id": "fedramp-cr26", "tier": "T2",
          "definitions": [], "pin_status": "pinned", "notes": []}
RULE_FILES = {"fedramp-rules-FRC-APP-AAA.json": json.dumps(LOOKUP),
              "fedramp-rules-FRC-APP-AAA.txt": "EXAMPLE rule AAA. Providers MAY submit the EXAMPLE form.",
              "fedramp-rules-FRC-APP-BBB.txt": "EXAMPLE rule BBB. Providers MUST submit the EXAMPLE form within 30 days."}


def rule_verdict(**changes) -> dict:
    return v(source_id="fedramp-cr26", url=RULES_URL, source_version="CR26.v33", rule_obligation=True,
             rationale="EXAMPLE. CR26.v33 rule FRC-APP-AAA at FRR.FRC.data.all.APP.FRC-APP-AAA.",
             rule={"release": "CR26.v33", "last_updated": "2026-11-01", "rule_id": "FRC-APP-AAA",
                   "json_path": "FRR.FRC.data.all.APP.FRC-APP-AAA", "file": "fedramp-consolidated-rules.json",
                   "retrieved": "2026-12-08"}, **changes)


def test_a_rule_verdict_quotes_the_record_of_the_rule_it_cites(tmp_path):
    own = "fedramp-rules-FRC-APP-AAA.txt"
    assert codes(tmp_path, RULE_FILES, [rule_verdict(quote="Providers MAY submit the EXAMPLE form.",
                                                     fetch_file=own, _hash_of=own)]) == []
    other = "fedramp-rules-FRC-APP-BBB.txt"
    assert codes(tmp_path, RULE_FILES, [rule_verdict(quote="Providers MUST submit the EXAMPLE form within 30 days.",
                                                     fetch_file=other, _hash_of=other)]) == [
        "quote-from-another-source", "fetch-file-for-another-source"]


NOTICE = dict(source_id="fedramp-notices", url="https://www.fedramp.gov/notices/0009/", tier="T3",
              source_version="EXAMPLE notice 0009")


@pytest.mark.parametrize("name, text", [
    ("fedramp-terms-example-term.json", json.dumps({"usable": True, "closest": [
        {"id": "FRD-XYZ", "definition": "providers follow the EXAMPLE process within 30 days"}]})),
    ("fedramp-rules-FRC-APP-ZZZ.txt", "EXAMPLE rule ZZZ: providers follow the EXAMPLE process within 30 days."),
    ("fedramp-rules-repo.txt", "EXAMPLE README: providers follow the EXAMPLE process within 30 days."),
])
def test_a_rule_or_term_file_the_verdict_does_not_name_is_not_its_source(tmp_path, name, text):
    files = {"fedramp-notices.txt": "EXAMPLE notice text with nothing relevant.", name: text}
    stray = v(**NOTICE, quote="providers follow the EXAMPLE process within 30 days", fetch_file=name, _hash_of=name)
    assert codes(tmp_path, files, [stray]) == ["quote-from-another-source", "fetch-file-for-another-source"]


def test_a_rule_id_is_not_a_file_pattern(tmp_path):
    (tmp_path / "fedramp-rules-FRC-APP-AAA.json").write_text(json.dumps(LOOKUP), "utf-8")
    (tmp_path / "fedramp-rules-FRC-APP-BBB.txt").write_text(RULE_FILES["fedramp-rules-FRC-APP-BBB.txt"], "utf-8")
    assert selfcheck.saved_rule_record(tmp_path, "FRC-APP-AAA") == LOOKUP
    for pattern in ("*", "FRC-APP-AA?", "FRC-APP-[A-Z]AA", "../fedramp-rules-FRC-APP-AAA"):
        assert selfcheck.saved_rule_record(tmp_path, pattern) is None
    claimed = Verdict.model_validate({k: val for k, val in v(
        url=RULES_URL, source_id="fedramp-cr26", verdict="Partially supported",
        check_status="needs user confirmation",
        paraphrase_of=[{"rule_id": "*", "quote": "Providers MUST submit the EXAMPLE form"}]).items() if k != "_hash_of"})
    assert [item["code"] for item in selfcheck.check_paraphrase_sources(claimed, tmp_path)] == [
        "paraphrase-rule-not-saved"]


# --- I3: the tier of a rate or method source ---------------------------------------------------


def test_a_rate_or_method_source_cannot_carry_a_verdict_tier(tmp_path):
    name = "bls-oews.txt"
    rate = v(source_id="bls-oews", url="https://www.bls.gov/oes/current/oes151212.htm", tier="T1",
             source_version="EXAMPLE May 2025", quote="The mean annual wage is an EXAMPLE figure",
             fetch_file=name, _hash_of=name)
    files = {name: "EXAMPLE The mean annual wage is an EXAMPLE figure."}
    found = check(tmp_path, files, [rate])                      # no record: the claim's type is unknown
    assert [item["code"] for item in found] == ["tier-mismatch"]
    assert "rate-anchor" in found[0]["message"]

    def record(kind: str) -> str:
        return f"decision_id: example\nclaims:\n- {{id: C1, type: {kind}, text: EXAMPLE claim}}\n"
    answer = {"C1.json": reply("Supported")}
    fixed = dict(rate, tier=report_checks.RATE_OR_METHOD_TIER, rechecked=True, recheck_agrees=True)
    assert codes(tmp_path, files, [fixed], record("numeric"), answer) == []
    assert codes(tmp_path, files, [dict(fixed, tier="T1")], record("numeric"), answer) == ["tier-mismatch"]
    assert codes(tmp_path, files, [rate], record("methodology")) == ["tier-mismatch"]
    for kind in ("regulatory", "process"):
        assert codes(tmp_path, files, [rate], record(kind)) == ["rate-or-method-source"]


# --- I8: what counts as a summarising reply ---------------------------------------------------


@pytest.mark.parametrize("text", [
    'Fetch prompt: "Return the section headings. Quote exactly; do not paraphrase."\n' + PAGE,
    "EXAMPLE PAGE. Section 1 gives a brief summary of the control families. " + TRUE_QUOTE,
    "EXAMPLE PAGE. Controllers shall not paraphrase the notice. A summary of the document follows. " + TRUE_QUOTE,
])
def test_a_page_that_mentions_summaries_or_paraphrase_is_not_a_summary_reply(tmp_path, text):
    assert selfcheck.Page(tmp_path / "x.txt", text).is_summary is False
    assert codes(tmp_path, {"nist-800-53.txt": text}, [v()]) == []


@pytest.mark.parametrize("text", [
    "I can't reproduce the full page text verbatim under the quoting limits.",
    "I've paraphrased the rest of the page rather than reproduce it.",
    "**Abstract (paraphrased):** The publication provides security controls.",
    "The tool's reader paraphrased most of the page; only text inside quotation marks is verbatim.",
    "I can't reproduce the clause text verbatim, but here is a summary of the opening paragraphs:",
    "so I won't quote or paraphrase them.",
    "I can't return the full page verbatim. I can give a summary, and short quotes.",
])
def test_a_reply_that_says_it_is_not_the_page_is_still_recognised(tmp_path, text):
    assert selfcheck.Page(tmp_path / "x.txt", text).is_summary is True


# --- I9: the same text saved under two names -----------------------------------------------------


def test_one_text_saved_for_two_entries_supports_a_verdict_on_either(tmp_path):
    same = "EXAMPLE shared page. " + TRUE_QUOTE
    files = {"fedramp-cr26.txt": same, "fedramp-deadlines.txt": same}
    deadlines = REGISTRY.entry("fedramp-deadlines")
    later = v(source_id=deadlines.id, url=deadlines.url, tier=deadlines.tier, source_version="EXAMPLE",
              fetch_file="fedramp-deadlines.txt", _hash_of="fedramp-deadlines.txt")
    assert codes(tmp_path, files, [later]) == []


def test_a_second_reply_that_differs_only_in_white_space_can_be_the_hashed_file(tmp_path):
    files = {"nist-800-53.txt": PAGE, "second/nist-800-53.txt": PAGE + "\n"}
    second = v(fetch_file="second/nist-800-53.txt", _hash_of="second/nist-800-53.txt")
    assert codes(tmp_path, files, [second]) == []


# --- minor: the report is for this record; odd records do not end in a traceback -----------------


def test_a_report_for_another_decision_is_named(tmp_path):
    record = "decision_id: another-decision\nclaims:\n- {id: C1, type: process, text: EXAMPLE claim}\n"
    assert codes(tmp_path, {"nist-800-53.txt": PAGE}, [v()], record) == ["decision-id-mismatch"]


def test_a_record_with_empty_lists_does_not_end_in_a_traceback(tmp_path):
    assert codes(tmp_path, {"nist-800-53.txt": PAGE}, [v()], "decision_id: example\nclaims:\nuncertainties:\n") == []


def test_urls_that_read_differently_to_a_browser_are_refused():
    plain = {k: val for k, val in v().items() if k != "_hash_of"}
    Verdict.model_validate(plain)
    for url in ("https://evil.example\\@csrc.nist.gov/x", "https://user@csrc.nist.gov/x",
                "https://csrc.nist.gov/a b"):
        with pytest.raises(ValidationError, match="url"):
            Verdict.model_validate({**plain, "url": url})


@pytest.mark.parametrize("status", ["needs No confirmation", "needs Zero confirmation",
                                    "needs None confirmation", "needs Not confirmation"])
def test_a_status_that_denies_confirmation_is_not_read_as_needing_it(status):
    plain = {k: val for k, val in v().items() if k != "_hash_of"}
    with pytest.raises(ValidationError):
        Verdict.model_validate({**plain, "check_status": status})
    assert Verdict.model_validate({**plain, "check_status": "needs Pat confirmation"}).check_status == \
        "needs user confirmation"


def test_the_list_of_verdicts_that_wait_on_the_user_is_not_named_for_a_person():
    assert verdict_schema.VerdictLabel.DISPUTED in report_checks.NEEDS_USER
    assert not hasattr(report_checks, "NEEDS_" + "E" + "D")


# --- I4: figures the numbers check used to pass over ----------------------------------------------


def numbers(tmp_path: Path, body: str, sources: dict | None = None) -> list[tuple[str, str]]:
    (tmp_path / "engine.json").write_text(json.dumps(sources or {"cost_p50": 250000.0}), "utf-8")
    report = tmp_path / "report.md"
    report.write_text("Sources checked on 2026-12-08.\n\n" + body + "\n", "utf-8")
    return [(item["code"], item["where"]) for item in selfcheck.check_numbers(report, [tmp_path / "engine.json"])]


@pytest.mark.parametrize("body", [
    "The NPV is _$7,777,777_ over the horizon.",
    "The cost is __7,777,777__ in all.",
    "The NPV is $-7,777,777.",
    "NPV:-7,777,777",
    "Cost:$7,777,777",
    "The NPV is `$7,777,777`.",
    "The cost is $7,777,777-8,888,888.",
    "The cost is 7,777,777-8,888,888 dollars.",
    "The cost is $7.7bn.",
    "The cost is $7,777MM.",
    "The return is 7.7x the cost.",
])
def test_a_figure_in_these_forms_is_checked(tmp_path, body):
    found = numbers(tmp_path, body)
    assert found and all(code in ("number-not-from-source", "number-sign-differs") for code, _ in found), found


def test_these_forms_are_read_as_the_numbers_they_are():
    def values(text):
        return [selfcheck.signed(n) for n in selfcheck.numbers_in(text)]
    assert values("$-45,000") == [-45000.0]
    assert values("NPV:-45,000") == [-45000.0]
    assert values("$45,000-60,000") == [45000.0, 60000.0]
    assert values("$7.7bn and $7MM") == [7.7e9, 7e6]
    assert values("at 12:30 on 2026-12-08, SP 800-53, CR26.v33, FedRAMP 20x") == []


def test_a_figure_in_a_form_the_check_cannot_read_is_reported(tmp_path):
    found = numbers(tmp_path, "The cost is $7,7,77 or 1.234,56 or $12,34,567.")
    assert [code for code, _ in found] == ["number-not-readable"] * 3


def test_identifiers_in_code_spans_are_still_not_figures(tmp_path):
    body = ("Read `costs/A.yaml`, `engine-A.json` and `red_flags-2.json`; rule `FRC-APP-MLF` of `CR26.v33`; "
            "line `L03`; claim `C2`; control `AC-2(1)`; `sha256:347cdc9a94f3b48086f2209859a6ea2fc67d9d95`.")
    assert numbers(tmp_path, body) == []


@pytest.mark.parametrize("body, flagged", [
    ("| Measure | P50 | P80 |\n|---|---|---|\n| NPV | 45,000 | 61,000 |", ["45,000", "61,000"]),
    ("| Measure | P50 | P80 |\n|---|---|---|\n| Net present value | $45,000 | $61,000 |", ["$45,000", "$61,000"]),
    ("| Measure | P50 | P80 |\n|---|---|---|\n| NPV | -45,000 | −61,000 |", []),
    ("| Measure | P50 | P80 |\n|---|---|---|\n| Cost | 45,000 | 61,000 |", []),
    ("Net present value: $45,000 (P50), $61,000 (P80).", ["$45,000", "$61,000"]),
])
def test_a_negative_npv_written_without_its_sign_is_caught_in_a_table_row(tmp_path, body, flagged):
    found = numbers(tmp_path, body, {"npv_p50": -45000.0, "npv_p80": -61000.0})
    assert found == [("npv-sign-missing", figure) for figure in flagged]


def test_numbers_in_saved_pages_do_not_vouch_for_a_reports_figures(tmp_path):
    (tmp_path / "engine.json").write_text(json.dumps({"cost_p50": 250000.0}), "utf-8")
    (tmp_path / "fetched").mkdir()
    (tmp_path / "fetched" / "nist-800-53.txt").write_text("EXAMPLE page. Published 9,999,999 times.", "utf-8")
    assert tmp_path / "fetched" not in selfcheck.result_files(tmp_path)
    brief = tmp_path / "brief.md"
    brief.write_text("# Brief\n\nThe program costs $9,999,999.\n", "utf-8")
    assert selfcheck.main(["--no-log", "brief", str(brief)]) == 2


# --- I5: the recommendation is the engine's ----------------------------------------------------------


def decision(tmp_path: Path, text: str, **changes) -> list[str]:
    result = {
        "recommended": {"p50": "D", "p80": "D", "stable": True},
        "ev_table": [
            {"option": "C", "name": "EXAMPLE platform", "ev_p50": -5.0, "ev_p80": -6.0,
             "best_at_p50": False, "best_at_p80": False},
            {"option": "D", "name": "EXAMPLE wait", "ev_p50": 0.0, "ev_p80": 0.0,
             "best_at_p50": True, "best_at_p80": True},
        ],
    }
    result.update(changes)
    report, data = tmp_path / "decision.md", tmp_path / "decision.json"
    report.write_text("Sources checked on 2026-12-08.\n\n" + text, "utf-8")
    data.write_text(json.dumps(result), "utf-8")
    return [item["code"] for item in selfcheck.check_decision(report, data)]


def test_the_recommendation_section_names_the_engines_option(tmp_path):
    good = ("# Decision\n\n## Recommendation\n\nOn expected value, the best option is **D: EXAMPLE wait**.\n\n"
            "## Tree\n\nC and D are compared.\n")
    assert decision(tmp_path, good) == []
    # D appears elsewhere in the report and inside other words, but is not what is recommended.
    swapped = ("# Decision\n\nDecision record D-12. Options C and D.\n\n## Recommendation\n\nOn expected value, "
               "the best option is **C: EXAMPLE platform**. Do it.\n\n## Tree\n\nD is shown.\n")
    assert decision(tmp_path, swapped) == ["recommendation-missing", "recommendation-missing",
                                           "recommendation-not-the-engines"]
    both = ("## Recommendation\n\nD was considered, but C is best at both cost levels.\n")
    assert decision(tmp_path, both) == ["recommendation-not-the-engines"]


def test_a_tie_and_a_disagreement_are_stated_in_words_not_inside_other_words(tmp_path):
    tie = {"ev_table": [
        {"option": "C", "name": "EXAMPLE platform", "ev_p50": 0.0, "ev_p80": 0.0, "best_at_p50": True, "best_at_p80": True},
        {"option": "D", "name": "EXAMPLE wait", "ev_p50": 0.0, "ev_p80": 0.0, "best_at_p50": True, "best_at_p80": True}]}
    text = "## Recommendation\n\nD is the choice over C. Priorities and activities follow.\n"
    assert decision(tmp_path, text, **tie) == ["tie-not-stated", "tie-not-stated"]
    assert decision(tmp_path, "## Recommendation\n\nC and D tie; D sorts first.\n", **tie) == []
    assert decision(tmp_path, "## Recommendation\n\nC and D are tied.\n", **tie) == []
    split = {"recommended": {"p50": "D", "p80": "C", "stable": False}, "ev_table": [
        {"option": "C", "name": "EXAMPLE platform", "ev_p50": -5.0, "ev_p80": 1.0, "best_at_p50": False, "best_at_p80": True},
        {"option": "D", "name": "EXAMPLE wait", "ev_p50": 0.0, "ev_p80": 0.0, "best_at_p50": True, "best_at_p80": False}]}
    vague = "## Recommendation\n\nD at P50 cost, C at P80 cost. An indifferent reader may stop here.\n"
    assert decision(tmp_path, vague, **split) == ["p50-p80-disagreement-not-stated"]
    assert decision(tmp_path, "## Recommendation\n\nD at P50 cost, C at P80 cost: P50 and P80 cost disagree.\n",
                    **split) == []
    assert decision(tmp_path, "## Recommendation\n\nD at P50 cost, C at P80 cost: the two differ.\n", **split) == []


# --- I12: the executive summary's limits cover its sub-headings ---------------------------------------


def test_a_sub_heading_does_not_end_the_executive_summary(tmp_path):
    long = " ".join(["word"] * 2000) + " " + " ".join(f"{1000 + i}," for i in range(100))
    report = tmp_path / "cost-roi.md"
    report.write_text("Sources checked on 2026-12-08.\n\n## Executive summary\n\nShort opener.\n\n"
                      "### Key points\n\n" + long + "\n\n## Detail\n\n" + "word " * 3000, "utf-8")
    assert [item["code"] for item in selfcheck.check_summary_length(report)] == [
        "summary-too-long", "summary-too-many-figures"]
    report.write_text("Sources checked on 2026-12-08.\n\n## Executive summary\n\nShort opener.\n\n"
                      "### Key points\n\nA few words.\n\n## Detail\n\n" + long, "utf-8")
    assert selfcheck.check_summary_length(report) == []
    report.write_text("# Cost\n\n### Executive summary\n\nShort.\n\n## Detail\n\n" + long, "utf-8")
    assert selfcheck.check_summary_length(report) == []


# --- A14: the engine's own method sentence is not a P50 figure ----------------------------------------


def test_the_engines_method_sentence_is_not_a_p50_without_its_p80():
    from scripts.cost_engine import METHOD
    bullet = "- " + METHOD["p50"].rstrip(".") + "; " + METHOD["p80"]
    assert selfcheck.check_p80_pairs("Copied from the engine's `method`:\n\n" + bullet + "\n") == []
    assert selfcheck.check_p80_pairs(METHOD["p50"] + "\n") == []
    # Anything added to the sentence is the report's own and is checked.
    added = METHOD["p50"].rstrip(".") + ", which comes to 500,000."
    assert [item["code"] for item in selfcheck.check_p80_pairs(added)] == ["p50-without-p80"]


def test_the_shipped_quickstart_cost_report_no_longer_trips_on_the_method_sentence():
    text = (ROOT / "examples" / "quickstart" / "sample-output" / "cost-roi.md").read_text("utf-8")
    section = text[text.index("## How the figures were made"):]
    assert selfcheck.check_p80_pairs(section.split("\n## ", 1)[0]) == []


# --- I7: the registry comparison reads every registry entry's file --------------------------------------


def test_the_rules_repository_page_is_compared_and_rule_records_are_not(tmp_path):
    for name in ("fedramp-rules-repo.txt", "fedramp-notices.txt", "fedramp-rules-FRC-APP-AAA.txt",
                 "fedramp-terms-example-term.txt", "iso-27001.user-copy.txt"):
        (tmp_path / name).write_text("EXAMPLE text", "utf-8")
    ids = {entry.id for entry in REGISTRY.entries}
    assert sorted(registry_check.load_fetched(tmp_path, ids)) == ["fedramp-notices", "fedramp-rules-repo", "iso-27001"]
    results = {r.id: r.status for r in registry_check.check(REGISTRY, registry_check.load_fetched(tmp_path, ids))}
    assert results["fedramp-rules-repo"] != registry_check.NOT_FETCHED
    assert registry_check.UNKNOWN_ID not in results.values()


def test_the_registry_check_cli_reads_the_rules_repository_page(tmp_path, capsys):
    (tmp_path / "fedramp-rules-repo.txt").write_text("EXAMPLE text", "utf-8")
    registry_check.main([str(tmp_path), "--only-fetched", "--json"])
    assert [row["id"] for row in json.loads(capsys.readouterr().out)] == ["fedramp-rules-repo"]


# --- I10: a leveraged service ------------------------------------------------------------------------


def service_verdict(label: str, **listing) -> dict:
    block = {"service": "EXAMPLE Cloud", "provider": "EXAMPLE Provider", "role": "hosting",
             "region": "example-region-1", "listing_found": True,
             "listing_url": "https://marketplace.fedramp.gov/products/EXAMPLE", "listing_name": "EXAMPLE Cloud",
             "status": "FedRAMP In Process", "region_in_scope": "yes", "role_in_scope": "yes", **listing}
    data = {"claim_id": "LS1", "verdict": label, "rationale": "EXAMPLE", "leveraged_service": block,
            "check_status": "needs user confirmation"}
    if label != "Unverifiable":
        data.update(tier="T3", source_id="fedramp-marketplace", url="https://marketplace.fedramp.gov/products/EXAMPLE",
                    quote="EXAMPLE Cloud In Process", source_version="EXAMPLE", retrieved_at="2026-12-08T12:00:00Z")
    return data


def test_a_listing_url_is_a_marketplace_address():
    Verdict.model_validate(service_verdict("Contradicted"))
    with pytest.raises(ValidationError, match="Marketplace"):
        Verdict.model_validate(service_verdict("Contradicted", listing_url="https://provider.example.com/compliance"))


@pytest.mark.parametrize("label", ["Contradicted", "Outdated", "Unverifiable", "Partially supported"])
def test_scope_is_confirmed_only_by_a_supported_verdict(label):
    report = FactCheckReport.model_validate({"decision_id": "example", "as_of": "2026-12-08",
                                             "sources_checked_on": "2026-12-08", "verdicts": [service_verdict(label)]})
    services = [{"id": "LS1", "service": "EXAMPLE Cloud", "provider": "EXAMPLE Provider"}]
    found = summary.leveraged_scope(services, report)["leveraged_unconfirmed"]
    assert [item["id"] for item in found] == ["LS1"]
    assert label in found[0]["why"] and "FedRAMP In Process" in found[0]["why"]
    supported = service_verdict("Supported", status="FedRAMP Authorized")
    report = FactCheckReport.model_validate({"decision_id": "example", "as_of": "2026-12-08",
                                             "sources_checked_on": "2026-12-08", "verdicts": [supported]})
    assert summary.leveraged_scope(services, report)["leveraged_unconfirmed"] == []


# --- I1, I2: the summary ---------------------------------------------------------------------------------

KESTREL = ROOT / "examples" / "kestrel" / "decision.yaml"


@pytest.fixture
def folder(tmp_path):
    target = tmp_path / "reports" / "example-build-vs-buy"
    dt.write_reports(dt.run(KESTREL), target)
    return target


def summary_verdict(claim_id: str, label: str, status: str, **extra) -> dict:
    base = {"claim_id": claim_id, "verdict": label, "rationale": "EXAMPLE rationale", "check_status": status}
    if label != "Unverifiable":
        base.update(tier="T3", source_id="fedramp-notices", url="https://www.fedramp.gov/notices/0002",
                    quote="EXAMPLE quote of fewer than twenty-five words", source_version="EXAMPLE version label",
                    retrieved_at="2026-12-05T10:00:00Z")
    base.update(extra)
    return base


def write_factcheck(folder: Path, verdicts: list[dict], **more) -> None:
    (folder / "factcheck.json").write_text(json.dumps({
        "decision_id": "example-build-vs-buy", "as_of": "2026-12-05", "sources_checked_on": "2026-12-05",
        "verdicts": verdicts, **more}), "utf-8")


def test_the_summary_runs_the_registry_checks_and_says_what_they_found(folder):
    write_factcheck(folder, [
        summary_verdict("C1", "Supported", "machine-checked", source_id="some-blog", tier="T1",
                        url="https://blog.example.com/post", retrieved_at="2024-01-01T12:00:00Z"),
        summary_verdict("C2", "Supported", "machine-checked")])
    data = summary.collect(KESTREL, folder, load_registry())
    assert [item["claim"] for item in data["factcheck_problems"]] == ["C1", "C1"]
    assert data["verification_log"]["machine-checked"] == ["C2"]
    text = summary.write(KESTREL, folder, load_registry()).read_text("utf-8")
    assert "## Fact-check problems" in text and "'some-blog' is not a registry id" in text
    assert text.index("## Fact-check problems") < text.index("## Recommendation")
    assert "- machine-checked: 1 (C2)" in text
    assert "- failed the registry checks: 1 (C1)" in text
    assert "fact-check problem" in text.split("not yet safe to act on:**")[1].splitlines()[0]


def test_a_summary_of_a_sound_fact_check_is_unchanged(folder):
    write_factcheck(folder, [summary_verdict("C1", "Supported", "machine-checked"),
                             summary_verdict("C2", "Unverifiable", "needs user confirmation")])
    data = summary.collect(KESTREL, folder, load_registry())
    assert data["factcheck_problems"] == [] and data["verification_log"]["machine-checked"] == ["C1"]
    text = summary.render(data)
    assert "Fact-check problems" not in text and "failed the registry checks" not in text
    assert "different wording" not in text


def test_a_verdict_given_for_other_wording_is_not_a_check_of_the_claim(folder):
    record = yaml.safe_load(KESTREL.read_text("utf-8"))
    texts = {claim["id"]: claim["text"] for claim in record["claims"]}
    current = {key: verdict_schema.claim_text_hash(text) for key, text in texts.items()}
    verdicts = [summary_verdict("C1", "Contradicted", "machine-checked"),
                summary_verdict("C2", "Supported", "machine-checked")]
    write_factcheck(folder, verdicts, claim_text_sha256=current)
    data = summary.collect(KESTREL, folder, load_registry())
    assert data["claims_reworded"] == [] and data["claims_not_checked"] == []
    assert [item["claim"] for item in data["failed_claims"]] == ["C1"]

    stale = dict(current, C1=verdict_schema.claim_text_hash("EXAMPLE claim as it was worded before."))
    write_factcheck(folder, verdicts, claim_text_sha256=stale)
    data = summary.collect(KESTREL, folder, load_registry())
    assert data["claims_reworded"] == ["C1"] and data["claims_not_checked"] == ["C1"]
    assert data["failed_claims"] == [] and data["verification_log"]["machine-checked"] == ["C2"]
    text = summary.render(data)
    assert "different wording" in text and "C1" in text.split("different wording")[0].splitlines()[-1]


def test_the_claim_text_hash_ignores_layout_only():
    one = verdict_schema.claim_text_hash("EXAMPLE claim:  the rule\n  requires 30 days.")
    assert one == verdict_schema.claim_text_hash("EXAMPLE claim: the rule requires 30 days.")
    assert one != verdict_schema.claim_text_hash("EXAMPLE claim: the rule requires 60 days.")
    assert one.startswith("sha256:") and len(one) == 71
    with pytest.raises(ValidationError):
        FactCheckReport.model_validate({"decision_id": "d", "as_of": "2026-12-08", "sources_checked_on": "2026-12-08",
                                        "verdicts": [], "claim_text_sha256": {"C1": "not a hash"}})


def test_intake_gives_the_hash_of_each_claims_text():
    listed = intake.claims(KESTREL)["claims"]
    assert listed and all(item["text_sha256"] == verdict_schema.claim_text_hash(item["text"]) for item in listed)


def stopped_record(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "examples" / "fernhill" / "costs", tmp_path / "costs")
    shutil.copy(ROOT / "examples" / "fernhill" / "decision.yaml", tmp_path / "decision.yaml")
    return tmp_path / "decision.yaml"


def test_the_stopped_summary_says_when_the_fact_check_is_older_than_the_record(tmp_path):
    record = stopped_record(tmp_path)
    raw = yaml.safe_load(record.read_text("utf-8"))
    out = tmp_path / "out"
    out.mkdir()
    (out / "factcheck.json").write_text(json.dumps({
        "decision_id": raw["decision_id"], "as_of": str(raw["as_of"]), "sources_checked_on": "2025-01-15",
        "verdicts": []}), "utf-8")
    text = summary.write(record, out, None).read_text("utf-8")
    assert "RUN STOPPED" in text
    assert "Sources were last checked on 2025-01-15, before this record's as-of date" in text
    assert "Sources checked on 2025-01-15." not in text


def test_the_stopped_summary_runs_the_registry_checks_too(tmp_path):
    record = stopped_record(tmp_path)
    raw = yaml.safe_load(record.read_text("utf-8"))
    out = tmp_path / "out"
    out.mkdir()
    bad = summary_verdict("C1", "Supported", "machine-checked", source_id="some-blog",
                          url="https://blog.example.com/post", retrieved_at="2026-12-09T12:00:00Z")
    (out / "factcheck.json").write_text(json.dumps({
        "decision_id": raw["decision_id"], "as_of": str(raw["as_of"]), "sources_checked_on": "2026-12-09",
        "verdicts": [bad]}), "utf-8")
    text = summary.write(record, out, load_registry()).read_text("utf-8")
    assert "## Fact-check problems" in text and "- machine-checked: 0" in text


# --- I6: intake lists every null, and a claim cut at a comma ------------------------------------------------

RECORD = {
    "decision_id": "probe", "as_of": "2026-12-07", "question": "EXAMPLE question?", "owner": "EXAMPLE Owner",
    "options": [{"id": "A", "name": "first"}, {"id": "B", "name": "second"}],
    "claims": [{"id": "C1", "type": "process", "text": "EXAMPLE claim one"}],
    "assumptions": [{"id": "A1", "text": "EXAMPLE assumption", "owner": "EXAMPLE Owner", "basis": "EXAMPLE basis",
                     "range": ["yes", "no"], "who_can_confirm": "EXAMPLE person"}],
}


def write_record(tmp_path: Path, data: dict, tail: str = "") -> Path:
    path = tmp_path / "decision.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False) + tail, encoding="utf-8")
    return path


def test_a_sound_record_has_nothing_missing(tmp_path):
    found = intake.audit(write_record(tmp_path, RECORD))
    assert found["complete"] and found["nulls"] == 0
    assert validate.problems("decision", write_record(tmp_path, RECORD)) == []


@pytest.mark.parametrize("change, where", [
    (lambda data: data["options"][1].update(name=None), "options.1.name"),
    (lambda data: data.update(owner=None), "owner"),
    (lambda data: data["claims"][0].update(text=None), "claims.0.text"),
    (lambda data: data["assumptions"][0].update(text=None), "assumptions.0.text"),
])
def test_a_null_anywhere_in_the_record_is_listed(tmp_path, change, where):
    data = copy.deepcopy(RECORD)
    change(data)
    path = write_record(tmp_path, data)
    found = intake.audit(path)
    assert not found["complete"] and found["nulls"] == 1
    assert [item["where"] for item in found["missing"] if item.get("null")] == [where]
    assert "Nothing is missing" not in intake.render(found)
    assert intake.main([str(path)]) == intake.EXIT_MISSING
    listing = validate.problems("decision", path)
    assert listing[0].startswith(intake.STOP_LINE) and any(where in line for line in listing)
    assert listing[-1] == validate.SCHEMA_OK


def test_a_null_the_schema_allows_is_not_made_a_missing_input(tmp_path):
    data = copy.deepcopy(RECORD)
    data["options"][0]["cost_ref"] = None
    data["gates"] = [{"id": "G1", "when": "EXAMPLE review", "owner": None}]
    found = intake.audit(write_record(tmp_path, data))
    assert found["complete"] and found["nulls"] == 0


def test_a_claim_cut_at_an_unquoted_comma_is_reported_and_read_whole(tmp_path):
    data = {key: value for key, value in RECORD.items() if key != "claims"}
    tail = ("claims:\n  - {id: C1, type: process, text: EXAMPLE providers must encrypt data at rest, "
            "unless the agency waives it in writing}\n")
    path = write_record(tmp_path, data, tail)
    found = intake.audit(path)
    assert [item["where"] for item in found["file_problems"]] == ["claim C1"]
    assert "cut at 1 unquoted comma" in found["file_problems"][0]["problem"]
    listed = intake.claims(path)
    assert listed["claims"][0]["text"] == ("EXAMPLE providers must encrypt data at rest, unless the agency "
                                           "waives it in writing")
    assert set(listed["claims"][0]) == {"id", "type", "text", "text_sha256"}
    assert [item["where"] for item in listed["file_problems"]] == ["claim C1"]
    assert validate.SCHEMA_OK not in validate.problems("decision", path)


def test_well_formed_is_said_only_when_intake_listed_every_schema_problem(tmp_path):
    data = copy.deepcopy(RECORD)
    data["owner"] = None                              # a null, listed
    data["claims"][0]["type"] = "opinion"             # not a null: a schema problem
    listing = validate.problems("decision", write_record(tmp_path, data))
    assert validate.SCHEMA_HEADING in listing and validate.SCHEMA_OK not in listing
    assert any("claims.0.type" in line for line in listing)


@pytest.mark.parametrize("text", ["uncertainties: 3\n", "claims: 7\n", "assumptions: yes\n", "tree: 1\n",
                                  "leveraged_services: 2\n", "asks: 4\n"])
def test_a_list_written_as_a_number_is_a_file_problem_not_a_traceback(tmp_path, text):
    data = {key: value for key, value in RECORD.items() if key not in ("claims", "assumptions")}
    path = write_record(tmp_path, data, text)
    found = intake.audit(path)
    assert any("is not a list" in item["problem"] for item in found["file_problems"])
    intake.claims(path)
    assert intake.main([str(path)]) == intake.EXIT_MISSING


# --- minor: the rate check -------------------------------------------------------------------------------------


@pytest.mark.parametrize("yours, fetched, burden", [(float("nan"), 100.0, None), (100.0, float("nan"), None),
                                                    (100.0, 100.0, float("nan")), (float("inf"), 100.0, None)])
def test_a_rate_that_is_not_a_number_is_refused(yours, fetched, burden):
    with pytest.raises(ValueError):
        rate_check.compare(yours, fetched, burden)


def test_a_threshold_that_is_not_a_share_is_refused():
    with pytest.raises(ValueError):
        rate_check.compare(500.0, 100.0, threshold=float("nan"))
    with pytest.raises(ValueError):
        rate_check.compare(500.0, 100.0, threshold=-0.1)


def test_the_same_line_id_in_two_models_keeps_both_comparisons(tmp_path):
    out = tmp_path / "rate_checks.json"
    out.write_text(json.dumps([{"line": "L03", "flagged": False, "yours": 1.0}]), "utf-8")   # written before --model
    assert rate_check.main(["--line", "L03", "--model", "A", "--yours", "300000", "--fetched", "100000",
                            "--out", str(out)]) == 0
    assert rate_check.main(["--line", "L03", "--model", "B", "--yours", "100000", "--fetched", "100000",
                            "--out", str(out)]) == 0
    assert rate_check.main(["--line", "L03", "--model", "B", "--yours", "101000", "--fetched", "100000",
                            "--out", str(out)]) == 0
    rows = json.loads(out.read_text("utf-8"))
    assert [(row["line"], row.get("model"), row["flagged"]) for row in rows] == [
        ("L03", None, False), ("L03", "A", True), ("L03", "B", False)]
    assert rows[2]["yours"] == 101000.0
    # Without --model the old behaviour holds: one comparison per line id.
    assert rate_check.main(["--line", "L03", "--yours", "2", "--fetched", "2", "--out", str(out)]) == 0
    rows = json.loads(out.read_text("utf-8"))
    assert [(row["line"], row.get("model")) for row in rows] == [("L03", "A"), ("L03", "B"), ("L03", None)]


# --- additions from the docs review ----------------------------------------------------------------------------

DIGEST = """Sources checked on 2026-12-05.

## Top 3 items that matter

## Items

| Date | Source | Item | Type | Impact | Link |
| --- | --- | --- | --- | --- | --- |
| 2026-12-03 | fedramp-notices | NTC-0021 | Rule or control change | x | https://www.fedramp.gov/notices/0021 |

## Releases

Added 3, removed 5.

## Open decisions for the user

## Proposed changes
"""


def test_a_diff_folder_that_is_not_there_is_skipped_with_a_note(tmp_path, capsys):
    digest = tmp_path / "digest.md"
    digest.write_text(DIGEST, "utf-8")
    (tmp_path / "fedramp-rules-diff").mkdir()
    (tmp_path / "fedramp-rules-diff" / "diff.json").write_text(json.dumps({"added": 3, "removed": 5}), "utf-8")
    absent = tmp_path / "ism-diff"
    args = ["--no-log", "digest", str(digest), "--against", str(tmp_path / "fedramp-rules-diff"), str(absent)]
    assert selfcheck.main(args) == 0
    captured = capsys.readouterr()
    assert captured.err.count(str(absent)) == 1 and "skipped" in captured.err
    # The rest is still checked: a figure that is in no diff is caught.
    digest.write_text(DIGEST.replace("Added 3", "Added 4,444"), "utf-8")
    assert selfcheck.main(args) == 2
    assert "4,444" in capsys.readouterr().out
    # A digest that is not there is still an error.
    assert selfcheck.main(["--no-log", "digest", str(tmp_path / "none.md")]) == 1


def test_the_registry_update_example_gives_an_absolute_path():
    from scripts import registry_update
    assert "registry_update <absolute path>/reports/_refresh/<date>/fetched" in registry_update.__doc__


def test_the_fast_banner_does_not_say_monte_carlo_was_skipped():
    assert "FAST RUN: the independent re-check was skipped, and no Monte Carlo was run." in summary.FAST_BANNER
    assert "Monte Carlo were skipped" not in summary.FAST_BANNER


# --- additions from the engines review -------------------------------------------------------------------------


def test_a_small_value_of_information_is_shown_not_dropped(folder):
    path = folder / "decision.json"
    decision = json.loads(path.read_text("utf-8"))
    row = decision["evpi"]["p50"][0]
    decision["evpi"]["p50"] = [dict(row, rank=n + 1, evpi=0.3) for n in range(summary.TOP_QUESTIONS + 2)]
    decision["evpi"]["p80"] = [dict(row, evpi=0.004)]
    path.write_text(json.dumps(decision), "utf-8")
    data = summary.collect(KESTREL, folder, load_registry())
    assert data["questions_not_shown"] == 2                     # 0.3 is not "no value"
    lines = summary._questions(data)
    assert len(lines) == summary.TOP_QUESTIONS
    assert "worth up to 0.3000 at P50 cost (0.0040 at P80 cost)" in lines[0]
    assert "2 more questions" in lines[-1]
    # Only an exact 0 everywhere means no question changes the choice.
    for level in ("p50", "p80"):
        decision["evpi"][level] = [dict(item, evpi=0.0) for item in decision["evpi"][level]]
    path.write_text(json.dumps(decision), "utf-8")
    assert summary._questions(summary.collect(KESTREL, folder, load_registry())) == [
        "- No question changes the choice: the value of information is 0 for every "
        "uncertainty, at P50 and at P80 cost."]


SECRET = "SECRET-EXAMPLE-TEXT"


@pytest.mark.parametrize("how", ["relative", "absolute", "payoff"])
def test_a_cost_model_outside_the_records_folder_is_not_read(tmp_path, capsys, how):
    outside = tmp_path / "outside"
    outside.mkdir()
    private = outside / "private.yaml"
    private.write_text(f"model_id: private\nlines:\n- {{id: L01, wbs: labor, item: {SECRET}, low: null, "
                       "likely: null, high: null}\n", "utf-8")
    inside = tmp_path / "record"
    inside.mkdir()
    ref = str(private) if how == "absolute" else "../outside/private.yaml"
    data = copy.deepcopy(RECORD)
    if how == "payoff":
        data["tree"] = [{"id": "D", "type": "decision", "children": ["A", "B"]},
                        {"id": "A", "type": "terminal", "payoff_ref": ref + "#base"},
                        {"id": "B", "type": "terminal", "payoff_ref": ref + "#base"}]
    else:
        data["options"][0]["cost_ref"] = ref
    path = write_record(inside, data)
    found = intake.audit(path)
    assert [(item["file"], item["problem"]) for item in found["file_problems"]] == [
        (ref, "is outside the record's folder; it was not read")]
    assert found["unanchored"] == [] and not found["complete"]
    assert SECRET not in json.dumps(found) and SECRET not in intake.render(found)
    assert SECRET not in "\n".join(validate.problems("decision", path))
    assert intake.main([str(path)]) == intake.EXIT_MISSING
    validate.main(["decision", str(path)])
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err


def test_the_summary_does_not_join_a_ref_that_leaves_the_records_folder(tmp_path):
    from types import SimpleNamespace
    record = SimpleNamespace(options=[SimpleNamespace(cost_ref="costs/A.yaml")], tree=[])
    assert summary.cost_model_paths(record, tmp_path / "decision.yaml") == [tmp_path / "costs/A.yaml"]
    for ref in ("../outside/private.yaml", str(tmp_path.parent / "private.yaml")):
        record = SimpleNamespace(options=[SimpleNamespace(cost_ref=ref)], tree=[])
        with pytest.raises(ValueError, match="outside the record's folder"):
            summary.cost_model_paths(record, tmp_path / "decision.yaml")
