"""Verdict: the result of checking one claim. Enforces the non-negotiables in code."""

from __future__ import annotations

import datetime
import hashlib
import re
import unicodedata
from enum import Enum
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from schemas.common import Id, NonEmpty, StrictModel, require_unique

MAX_QUOTE_WORDS = 25
MAX_QUOTE_CHARS = 400
# Characters that join words without a visible space. Counting on whitespace alone
# would let a long passage through as one "word".
_JOINERS = re.compile("[\u200b\u200c\u200d\u2060\ufeff/\u2013\u2014\u2015|]")


class VerdictLabel(str, Enum):
    SUPPORTED = "Supported"
    PARTIALLY_SUPPORTED = "Partially supported"
    CONTRADICTED = "Contradicted"
    OUTDATED = "Outdated"
    DISPUTED = "Disputed"
    UNVERIFIABLE = "Unverifiable"
    ASSUMPTION_OWNED = "Assumption-owned"


# Verdicts that assert what an official source says. Each needs a page fetched in
# the current run. "Partially supported" is held to the same rule as the three the
# project memory names, because it makes the same kind of assertion.
EVIDENCE_VERDICTS = frozenset(
    {
        VerdictLabel.SUPPORTED,
        VerdictLabel.PARTIALLY_SUPPORTED,
        VerdictLabel.CONTRADICTED,
        VerdictLabel.OUTDATED,
    }
)

Tier = Literal["T1", "T2", "T3", "T4", "T5"]
NEEDS_CONFIRMATION = "needs user confirmation"
# Reports written before the approver became configurable name a person:
# "needs <Name> confirmation". They still load, and read as NEEDS_CONFIRMATION.
# One capitalised word is a name; "needs No confirmation" is not a name and is refused.
LEGACY_STATUS = re.compile(r"needs (?!(?:No|Zero|None|Not) )[A-Z][A-Za-z.'-]{0,40} confirmation")


def _legacy_status(value):
    if isinstance(value, str) and LEGACY_STATUS.fullmatch(value):
        return NEEDS_CONFIRMATION
    return value


CheckStatus = Literal["machine-checked", "needs user confirmation", "assumption"]


def word_count(text: str) -> int:
    """Words as a reader would count them: separated by whitespace, slashes, long
    dashes or invisible joiners."""
    return len(_JOINERS.sub(" ", unicodedata.normalize("NFKC", text)).split())


def has_text(value: str | None) -> bool:
    return bool(value) and any(char.isalnum() for char in value)


def url_host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def url_reads_two_ways(url: str) -> bool:
    """A backslash, white space or a user name before the host: a browser and this code
    can take such a URL to different sites (`https://a.example\\@b.example/`)."""
    try:
        netloc = urlsplit(url).netloc
    except ValueError:
        return True
    return "\\" in url or any(char.isspace() for char in url) or "@" in netloc


def claim_text_hash(text: str) -> str:
    """The hash that ties a verdict to the wording it was given for. Line breaks and
    runs of spaces do not change it; any other change does."""
    return "sha256:" + hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


# A FedRAMP Consolidated Rules release label, as FedRAMP's agent guide builds it:
# info.meta.baseline + ".v" + info.version.
FETCH_HASH = re.compile(r"^sha256:[0-9a-f]{64}\Z")
RELEASE_LABEL = re.compile(r"^CR\d{2}\.v\d+\Z", re.ASCII)
DIFFERENCE_NOTE = "Narrative/JSON difference"


class DefinedTerm(StrictModel):
    """One defined term a rule uses, as the same release's definitions file gives it."""

    id: NonEmpty = Field(description="Definition identifier, e.g. FRD-PRV.")
    term: NonEmpty
    json_path: NonEmpty = Field(description="Path in the definitions file, e.g. FRD.data.all.FRD-PRV.")
    definition: NonEmpty


class RuleCitation(StrictModel):
    """Where a FedRAMP rule obligation rests: one record of the machine-readable rules.

    FedRAMP's agent guide: cite the release, the rule ID and the JSON path, in the
    file that was read. The date it was read is added so the citation can be repeated."""

    release: str = Field(description="baseline + '.v' + version, e.g. CR26.v33.")
    last_updated: datetime.date = Field(description="info.last_updated of the file.")
    rule_id: NonEmpty
    json_path: NonEmpty = Field(description="e.g. FRR.FRC.data.all.APP.FRC-APP-MLF.")
    file: NonEmpty = Field(description="The download that was read: a provider profile or the complete rules.")
    retrieved: datetime.date
    definitions: list[DefinedTerm] = Field(
        default_factory=list,
        description="Every defined term the rule uses, resolved from the same release's definitions file.",
    )

    @model_validator(mode="after")
    def _check_citation(self) -> "RuleCitation":
        if not RELEASE_LABEL.match(self.release):
            raise ValueError(f"rule {self.rule_id}: release '{self.release}' is not a release label (CR26.v33)")
        if not self.json_path.endswith("." + self.rule_id):
            raise ValueError(
                f"rule {self.rule_id}: json_path '{self.json_path}' does not end with the rule ID"
            )
        if not self.file.endswith(".json") or "/" in self.file:
            raise ValueError(f"rule {self.rule_id}: file must be the name of the JSON download that was read")
        require_unique("defined term", [term.id for term in self.definitions])
        return self


class NarrativeDifference(StrictModel):
    """A narrative page and the JSON record appear to disagree. FedRAMP's agent guide:
    "identify the page and the versioned rule and describe the difference." The verdict
    is set from the JSON record."""

    page_url: str
    rule_id: NonEmpty
    description: NonEmpty

    @model_validator(mode="after")
    def _check_difference(self) -> "NarrativeDifference":
        if not self.page_url.startswith("https://") or "." not in url_host(self.page_url):
            raise ValueError("narrative_json_difference: page_url must be the published https page URL")
        return self


class TermCheck(StrictModel):
    """Whether a FedRAMP-sounding term in a claim is FedRAMP's own, from
    `rules_diff term`: defined in the release's definitions file, used in a rule, or
    neither, with the closest terms FedRAMP does define."""

    phrase: NonEmpty = Field(description="The term as the claim writes it.")
    release: NonEmpty = Field(description="The rules release that was searched, e.g. CR26.v33.")
    is_defined: bool
    used_in_rules: bool = Field(description="True when a record of the complete rules uses the phrase as written.")
    defined: DefinedTerm | None = None
    closest: list[DefinedTerm] = Field(
        default_factory=list, description="Closest defined terms, best first, when the phrase is not defined.")

    @model_validator(mode="after")
    def _check_term(self) -> "TermCheck":
        if self.is_defined != (self.defined is not None):
            raise ValueError(f"term '{self.phrase}': `defined` is given exactly when is_defined is true")
        if not self.is_defined and not self.closest:
            raise ValueError(
                f"term '{self.phrase}': not a defined term, so the closest defined terms are "
                "listed with their identifiers")
        return self

    @property
    def is_fedramps(self) -> bool:
        return self.is_defined or self.used_in_rules


class ParaphraseSource(StrictModel):
    """The rule text a claim's wording is read as a paraphrase of, when the claim uses
    a phrase FedRAMP neither defines nor uses. The self-check confirms the quote is in
    the saved record of that rule; whether the rule supports the claim is the user's call."""

    rule_id: NonEmpty = Field(description="The rule identifier, as `rules_diff lookup` saved it.")
    quote: NonEmpty = Field(description="The rule's own words that the claim restates, 25 words or fewer.")

    @model_validator(mode="after")
    def _check_quote(self) -> "ParaphraseSource":
        if word_count(self.quote) > MAX_QUOTE_WORDS:
            raise ValueError(f"paraphrase_of {self.rule_id}: the quote is over {MAX_QUOTE_WORDS} words")
        return self


REGION_UNSPECIFIED = "region unspecified; cannot confirm scope"
MARKETPLACE_ID = "fedramp-marketplace"
ScopeAnswer = Literal["yes", "no", "not stated in the listing", "not checked",
                      "region unspecified; cannot confirm scope"]


FETCH_FAILURE_KINDS = ("refused", "not-found", "timeout", "empty", "not-allowed", "error")
# The kinds that mean the source itself could not be read. `not-allowed` is a limit of the
# script (a host outside allowed_hosts), not of the source: the page can still be read
# another way, so it does not make a verdict "blocked".
SOURCE_UNREACHABLE_KINDS = ("refused", "not-found", "timeout", "empty", "error")


class FetchFailure(StrictModel):
    """One failed attempt to read a source, as scripts/fetch_page.py classes it (or the
    nearest kind, for a WebFetch failure)."""

    url: NonEmpty
    failure: Literal["refused", "not-found", "timeout", "empty", "not-allowed", "error"] = Field(
        description="refused: HTTP 401/403/429; not-found: 404/410; timeout; empty: no text "
        "in the page as served (a JavaScript-only page); not-allowed: host outside "
        "allowed_hosts; error: anything else. A reply that is only a summary of the page is "
        "not a failed fetch."
    )
    detail: str | None = None
    at: datetime.datetime | None = None


class StatusFacts(StrictModel):
    """What a source says about whether a thing already holds, read from the page and
    nothing more (fact-check step 6b). scripts/status_rule.py turns these into the verdict."""

    source_status: Literal["in_effect", "announced_future", "proposed", "withdrawn"] = Field(
        description="in_effect: the page says it holds ('is', 'has been renamed'); "
        "announced_future: it says it will ('will be'); proposed; withdrawn.")
    status_quote: NonEmpty = Field(description="The page's sentence that shows the status, verbatim.")
    effective_date: datetime.date | None = Field(
        default=None, description="The date the page gives for it, or null when it gives none.")
    effective_date_quote: str | None = Field(
        default=None, description="The page's words giving that date, verbatim.")
    claim_asserts: Literal["present_status", "future_status", "name_only"] = Field(
        description="present_status: the claim says it holds now ('is now', 'are called'); "
        "future_status: the claim speaks of the future; name_only: it only uses the name.")
    decided_by: Literal["T1", "T2", "T3", "T4", "T5", "T6"]

    @model_validator(mode="after")
    def _date_has_words(self) -> "StatusFacts":
        if self.effective_date is not None and not (self.effective_date_quote or "").strip():
            raise ValueError("an effective_date needs effective_date_quote: the page's own words")
        return self


class SecondarySource(StrictModel):
    """A provider's own compliance-scope page. It can add model or region detail to a
    Marketplace listing; it cannot stand in for one."""

    url: str
    what_it_supports: NonEmpty


class LeveragedServiceCheck(StrictModel):
    """What the FedRAMP Marketplace says about one service the offering is built on."""

    service: NonEmpty
    provider: NonEmpty
    role: NonEmpty
    region: str | None = Field(description="As the record gives it; `TBD` or null if it gives none.")
    listing_found: bool | None = Field(
        description="True: a Marketplace listing was read in this run. False: the Marketplace "
        "was read and holds no listing under this name. Null: the Marketplace could not be read.")
    listing_url: str | None = None
    listing_name: str | None = Field(default=None, description="The offering's name as listed.")
    certification_type: Literal["Rev5", "20x"] | None = None
    certification_class: str | None = Field(
        default=None, description="Class or impact level, as the listing states it.")
    path: str | None = Field(default=None, description="Program or Agency, as listed.")
    status: str | None = Field(default=None, description="The listing's status, in its words.")
    region_in_scope: ScopeAnswer
    role_in_scope: ScopeAnswer
    secondary_sources: list[SecondarySource] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_listing(self) -> "LeveragedServiceCheck":
        unspecified = self.region is None or self.region.strip().lower() in (
            "", "tbd", "unknown", "n/a", "none")
        if unspecified and self.region_in_scope != REGION_UNSPECIFIED:
            raise ValueError(
                f"{self.service}: the record gives no region, so region_in_scope is "
                f"'{REGION_UNSPECIFIED}'")
        if not unspecified and self.region_in_scope == REGION_UNSPECIFIED:
            raise ValueError(f"{self.service}: the record gives region {self.region}")
        if self.listing_found is not True:
            stated = [name for name in ("listing_url", "listing_name", "certification_type",
                                        "certification_class", "path", "status")
                      if getattr(self, name) is not None]
            if stated:
                raise ValueError(
                    f"{self.service}: no listing was read, so {', '.join(stated)} cannot be stated")
            if "yes" in (self.region_in_scope, self.role_in_scope):
                raise ValueError(
                    f"{self.service}: scope cannot be confirmed without a Marketplace listing; "
                    "a provider's own page is a secondary source")
        elif not self.listing_url or not self.status:
            raise ValueError(f"{self.service}: a listing that was found has a listing_url and a status")
        elif not (url_host(self.listing_url) == "fedramp.gov" or url_host(self.listing_url).endswith(".fedramp.gov")):
            raise ValueError(
                f"{self.service}: listing_url must be the FedRAMP Marketplace listing "
                "(marketplace.fedramp.gov); a provider's own page is a secondary source")
        return self

    @property
    def scope_confirmed(self) -> bool:
        return self.listing_found is True and self.region_in_scope == "yes" and self.role_in_scope == "yes"


class Verdict(StrictModel):
    claim_id: Id
    verdict: VerdictLabel
    tier: Tier | None = None
    source_id: str | None = Field(default=None, description="Registry id of the source used.")
    url: str | None = None
    quote: str | None = Field(default=None, description="Governing text, 25 words or fewer.")
    source_version: str | None = Field(
        default=None, description="The source's own version or date label."
    )
    retrieved_at: datetime.datetime | None = None
    rationale: NonEmpty
    rechecked: bool = False
    recheck_agrees: bool | None = None
    source_changed: bool = Field(
        default=False,
        description="True when a quote pinned in the registry is missing from a page that "
        "was fetched in full. A hash difference with the pinned quotes intact is not a change.",
    )
    check_status: CheckStatus | None = None
    fetch_failures: list[FetchFailure] = Field(
        default_factory=list,
        description="Every failed attempt to read a source for this claim. An Unverifiable "
        "verdict because a source could not be read lists the attempts here.",
    )
    status_facts: StatusFacts | None = Field(
        default=None,
        description="For a claim about whether something already holds (a name, a status, "
        "a change in effect): what the source says, as fact-check step 6b records it.",
    )

    @field_validator("check_status", mode="before")
    @classmethod
    def _read_legacy_status(cls, value):
        return _legacy_status(value)
    fetch_file: str | None = Field(
        default=None,
        description="The saved file the quote was taken from, relative to the run's fetched/ folder.",
    )
    fetch_sha256: str | None = Field(
        default=None,
        description="sha256 of that saved file's bytes, as `sha256:<64 hex digits>`. It says which "
        "fetch the verdict rests on, so two runs that read different text can be told apart.",
    )
    fetches_differ: bool = Field(
        default=False,
        description="True when this run holds more than one saved reply for the page and they do "
        "not give the same words for the governing passage. Such a verdict goes to the user.",
    )
    rule_obligation: bool = Field(
        default=False,
        description="True when the claim says what the FedRAMP Consolidated Rules require of someone: "
        "MUST, SHOULD or MAY, a rule's timeframe or effective date, or which class or path a rule "
        "applies to. Such a verdict rests on a JSON record, never on a narrative page alone.",
    )
    rule: RuleCitation | None = None
    narrative_json_difference: NarrativeDifference | None = None
    leveraged_service: LeveragedServiceCheck | None = Field(
        default=None,
        description="Set for a leveraged_service claim: what the Marketplace listing says.",
    )
    paraphrase_of: list[ParaphraseSource] = Field(
        default_factory=list,
        description="For a Supported claim worded with a phrase FedRAMP neither defines nor uses: "
                    "the rule text it restates. The verdict then waits on the user's confirmation.",
    )
    terminology: list[TermCheck] = Field(
        default_factory=list,
        description="One entry for each FedRAMP-sounding term in the claim that was looked up.",
    )

    @model_validator(mode="after")
    def _check_terminology(self) -> "Verdict":
        for check in self.terminology:
            if check.phrase.lower() not in self.rationale.lower():
                raise ValueError(
                    f"claim {self.claim_id}: the rationale must name the term '{check.phrase}' "
                    "and say whether FedRAMP defines it")
            if check.is_fedramps:
                continue
            # Wording alone does not decide the verdict: a faithful paraphrase of what the
            # rules say can be Supported. A machine cannot tell whether the meaning and scope
            # match, so a Supported verdict names the rule text it restates (checked against
            # the saved record by the self-check) and waits on the user's confirmation.
            if self.verdict == VerdictLabel.SUPPORTED:
                status = getattr(self.check_status, "value", self.check_status)
                if not self.paraphrase_of or status != "needs user confirmation":
                    raise ValueError(
                        f"claim {self.claim_id}: '{check.phrase}' is neither defined nor used in "
                        f"{check.release}. It can be Supported only as a paraphrase of rule text: give "
                        "`paraphrase_of` (rule id and the rule's own words) and set check_status to "
                        "'needs user confirmation', since whether the rule supports the claim's meaning "
                        "and scope is a judgment, not a match of words")
            if check.release not in self.rationale or check.closest[0].id not in self.rationale:
                raise ValueError(
                    f"claim {self.claim_id}: the rationale must say '{check.phrase}' is not a term "
                    f"of {check.release} and give the closest defined terms with identifiers "
                    f"(the first is {check.closest[0].term}, {check.closest[0].id})")
        return self

    @model_validator(mode="after")
    def _check_leveraged_service(self) -> "Verdict":
        check = self.leveraged_service
        if check is None:
            return self
        if check.listing_found is not True and self.verdict != VerdictLabel.UNVERIFIABLE:
            raise ValueError(
                f"claim {self.claim_id}: no Marketplace listing was read for {check.service}, so "
                "the verdict is Unverifiable. A listing that was not found is not a quote, and a "
                "provider's own page is a secondary source")
        if check.listing_found is True and self.verdict in EVIDENCE_VERDICTS:
            if self.source_id != MARKETPLACE_ID:
                raise ValueError(
                    f"claim {self.claim_id}: the Marketplace listing is the primary source for a "
                    f"leveraged service; source_id must be {MARKETPLACE_ID}")
        if self.verdict == VerdictLabel.SUPPORTED and not check.scope_confirmed:
            raise ValueError(
                f"claim {self.claim_id}: Supported needs the listing to cover the record's region "
                f"and role; region is '{check.region_in_scope}', role is '{check.role_in_scope}'")
        if check.region_in_scope == REGION_UNSPECIFIED and REGION_UNSPECIFIED not in self.rationale:
            raise ValueError(
                f"claim {self.claim_id}: the rationale must say '{REGION_UNSPECIFIED}'")
        return self

    @model_validator(mode="after")
    def _check_fetch_record(self) -> "Verdict":
        if self.fetch_sha256 is not None and not FETCH_HASH.match(self.fetch_sha256):
            raise ValueError(
                f"claim {self.claim_id}: fetch_sha256 must be 'sha256:' followed by 64 hex digits"
            )
        if self.fetches_differ:
            status = getattr(self.check_status, "value", self.check_status)
            if status != "needs user confirmation":
                raise ValueError(
                    f"claim {self.claim_id}: the fetches of this page differ, so check_status must "
                    "be 'needs user confirmation'"
                )
            if "fetches differ" not in self.rationale.lower():
                raise ValueError(
                    f"claim {self.claim_id}: the fetches of this page differ; the rationale must say "
                    "'Fetches differ' and what each reply gave"
                )
        return self

    @model_validator(mode="after")
    def _check_rule_record(self) -> "Verdict":
        # A FedRAMP notice may take an obligation away (fact-check step 6): Contradicted,
        # resting on the notices entry, needs no record. A notice never establishes one.
        withdrawn = self.verdict == VerdictLabel.CONTRADICTED and self.source_id == "fedramp-notices"
        if self.rule_obligation and self.verdict in EVIDENCE_VERDICTS and self.rule is None and not withdrawn:
            raise ValueError(
                f"claim {self.claim_id}: a FedRAMP rule obligation rests on a JSON record. "
                f"'{self.verdict.value}' needs `rule` (release, rule ID, JSON path); a narrative "
                "page alone cannot establish an obligation. With no record, follow fact-check "
                "step 6: Contradicted when a FedRAMP notice says the obligation will not be "
                "adopted or required, otherwise Unverifiable"
            )
        if self.rule is not None:
            if self.verdict not in EVIDENCE_VERDICTS and self.verdict != VerdictLabel.DISPUTED:
                raise ValueError(
                    f"claim {self.claim_id}: a rule citation was given but the verdict is "
                    f"'{self.verdict.value}', which rests on no source"
                )
            if self.source_version is not None and self.rule.release not in self.source_version:
                raise ValueError(
                    f"claim {self.claim_id}: source_version '{self.source_version}' does not name "
                    f"the cited release {self.rule.release}"
                )
            if self.retrieved_at is not None and self.retrieved_at.tzinfo is not None:
                fetched_on = self.retrieved_at.astimezone(datetime.timezone.utc).date()
                if fetched_on != self.rule.retrieved:
                    raise ValueError(
                        f"claim {self.claim_id}: the rule citation says retrieved {self.rule.retrieved} "
                        f"but retrieved_at is {fetched_on} (UTC)"
                    )
            for part, value in (("release", self.rule.release), ("rule ID", self.rule.rule_id),
                                ("JSON path", self.rule.json_path)):
                if value not in self.rationale:
                    raise ValueError(
                        f"claim {self.claim_id}: the rationale must cite the {part} ({value})"
                    )
            for term in self.rule.definitions:
                if term.term.lower() not in self.rationale.lower():
                    raise ValueError(
                        f"claim {self.claim_id}: the rationale must show the defined term "
                        f"'{term.term}' ({term.id}) the rule uses"
                    )
        if self.narrative_json_difference is not None:
            if self.rule is None:
                raise ValueError(
                    f"claim {self.claim_id}: a narrative/JSON difference needs the rule citation "
                    "the verdict was set from"
                )
            if self.narrative_json_difference.rule_id != self.rule.rule_id:
                raise ValueError(
                    f"claim {self.claim_id}: the narrative/JSON difference names rule "
                    f"{self.narrative_json_difference.rule_id}, the citation {self.rule.rule_id}"
                )
            for needed in (DIFFERENCE_NOTE, self.narrative_json_difference.page_url):
                if needed not in self.rationale:
                    raise ValueError(
                        f"claim {self.claim_id}: the rationale must carry a '{DIFFERENCE_NOTE}' note "
                        "naming the page URL and the rule"
                    )
        return self

    @model_validator(mode="after")
    def _check_non_negotiables(self) -> "Verdict":
        if self.quote is not None and word_count(self.quote) > MAX_QUOTE_WORDS:
            raise ValueError(
                f"claim {self.claim_id}: quote has {word_count(self.quote)} words, "
                f"limit is {MAX_QUOTE_WORDS}"
            )
        if self.quote is not None and len(self.quote) > MAX_QUOTE_CHARS:
            raise ValueError(
                f"claim {self.claim_id}: quote has {len(self.quote)} characters, "
                f"limit is {MAX_QUOTE_CHARS}"
            )
        for name in ("quote", "source_version"):
            value = getattr(self, name)
            if value is not None and not has_text(value):
                raise ValueError(f"claim {self.claim_id}: {name} is blank")
        if self.url is not None and "." not in url_host(self.url):
            raise ValueError(f"claim {self.claim_id}: url has no host name")
        if self.url is not None and url_reads_two_ways(self.url):
            raise ValueError(
                f"claim {self.claim_id}: url has a backslash, white space or a user name before "
                "the host; give the page's plain address")

        if self.verdict in EVIDENCE_VERDICTS:
            missing = [
                name
                for name in ("url", "quote", "source_version", "retrieved_at", "tier")
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError(
                    f"claim {self.claim_id}: verdict '{self.verdict.value}' needs a page "
                    f"fetched in this run; missing {', '.join(missing)}"
                )
            if not self.url.startswith(("https://", "http://")):
                raise ValueError(f"claim {self.claim_id}: url must be http(s)")
            if self.retrieved_at.tzinfo is None:
                raise ValueError(
                    f"claim {self.claim_id}: retrieved_at needs a timezone (write it in UTC)"
                )
            if self.tier == "T5":
                raise ValueError(
                    f"claim {self.claim_id}: an industry source (T5) cannot stand alone "
                    f"behind '{self.verdict.value}'"
                )

        if not self.rechecked and self.recheck_agrees is not None:
            raise ValueError(f"claim {self.claim_id}: recheck_agrees set but rechecked is false")
        if self.rechecked and self.recheck_agrees is None:
            raise ValueError(f"claim {self.claim_id}: rechecked is true but recheck_agrees is unset")
        if self.rechecked and self.recheck_agrees is False and self.verdict != VerdictLabel.DISPUTED:
            raise ValueError(
                f"claim {self.claim_id}: the re-check disagreed, so the verdict must be Disputed"
            )
        if self.verdict == VerdictLabel.DISPUTED and not (
            self.rechecked and self.recheck_agrees is False
        ):
            raise ValueError(
                f"claim {self.claim_id}: Disputed requires a re-check that disagreed"
            )
        return self


class FactCheckReport(StrictModel):
    """Shape of reports/<decision_id>/factcheck.json."""

    decision_id: Id
    as_of: datetime.date
    sources_checked_on: datetime.date
    verdicts: list[Verdict]
    claim_text_sha256: dict[str, str] | None = Field(
        default=None,
        description="Optional. For each record claim checked, by claim id, the hash of the "
        "claim's text as it was when checked (`text_sha256` from `schemas.intake --claims`). "
        "The summary compares it with the record, so a verdict is never shown beside "
        "wording it was not given for.")

    @model_validator(mode="after")
    def _one_verdict_per_claim(self) -> "FactCheckReport":
        require_unique("claim", [verdict.claim_id for verdict in self.verdicts])
        for claim_id, value in (self.claim_text_sha256 or {}).items():
            if not FETCH_HASH.match(value):
                raise ValueError(
                    f"claim_text_sha256 for {claim_id} must be 'sha256:' followed by 64 hex digits")
        return self
