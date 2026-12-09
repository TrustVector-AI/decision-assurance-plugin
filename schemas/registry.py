"""SourceRegistry: the pinned official sources every verdict and rate traces back to."""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from schemas import yamlsafe
from scripts import state as _state
from schemas.common import Id, NonEmpty, StrictModel, require_unique
from schemas.verdict import MAX_QUOTE_WORDS, word_count

# Read from the state folder when it has its own copy (scripts/state.py), else the plugin's.
DEFAULT_REGISTRY = _state.shipped("references", "source-registry.yaml")

RegistryTier = Literal[
    "T1", "T2", "T3", "T4", "T5", "rate-anchor", "method", "T2-derived", "detection-only"
]
# T2-derived: generated from a T2 source (for example the Markdown built from the rules
# JSON). Never the source of a verdict: cite the T2 source it was generated from.
# detection-only: a mirror or feed used to notice that something changed. Never cited.
NEVER_CITED = {
    "detection-only": "is a detection-only source and is never cited",
    "T2-derived": "is generated from another source; cite the source it is generated from",
}
Access = Literal["ok", "restricted", "unreachable"]
ContentHash = Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]
HttpUrl = Annotated[str, StringConstraints(pattern=r"^https?://\S+$")]


class RegistryEntry(StrictModel):
    id: Id
    title: NonEmpty
    tier: RegistryTier
    url: HttpUrl
    other_urls: list[HttpUrl] = Field(default_factory=list)
    topics: list[NonEmpty] = Field(min_length=1)
    doc_version: str | None = Field(
        default=None, description="Version or date label exactly as the source shows it."
    )
    last_verified: datetime.date | None = None
    content_hash: ContentHash | None = Field(
        default=None, description="sha256 of the normalised fetched text. Null if not readable."
    )
    access: Access = "ok"
    pinned_quotes: list[NonEmpty] = Field(
        default_factory=list,
        description="Verbatim excerpts (25 words or fewer) that must still appear on re-fetch.",
    )
    supersedes: list[HttpUrl] = Field(default_factory=list)
    fallback_for: Id | None = Field(
        default=None,
        description="Registry id of the authoritative source this one stands in for when that source "
        "cannot be reached (ASD's GitHub mirror for cyber.gov.au). Cited only then, and every "
        "verdict resting on it waits on the user's confirmation.")
    user_copy: bool = Field(
        default=False,
        description="The full text is not public (sold, licensed, or not readable by a fetch). The "
        "user may supply a copy they are entitled to; a verdict that rests on it names the copy's "
        "edition and waits on the user's confirmation.")
    library: Id | None = Field(
        default=None,
        description="The add-on library the entry comes from (libraries/<id>.yaml). Set when the "
        "library is loaded; null in the core registry.")
    notes: str = ""

    @model_validator(mode="after")
    def _check_entry(self) -> "RegistryEntry":
        if self.access != "ok" and self.content_hash is not None:
            raise ValueError(
                f"entry {self.id}: access is '{self.access}', so content_hash must be null"
            )
        if self.access == "ok" and self.last_verified is None:
            raise ValueError(f"entry {self.id}: a readable entry needs last_verified")
        for quote in self.pinned_quotes:
            if word_count(quote) > MAX_QUOTE_WORDS:
                raise ValueError(
                    f"entry {self.id}: pinned quote has {word_count(quote)} words, "
                    f"limit is {MAX_QUOTE_WORDS}"
                )
        return self


class Deadline(StrictModel):
    """A dated cut-off read from a fetched source. Never hard-coded in Python."""

    id: Id
    date: datetime.date
    description: NonEmpty
    source: Id = Field(description="Registry id of the entry the date was read from.")
    quote: str | None = None


class SourceRegistry(StrictModel):
    registry_version: int = 1
    generated: datetime.date
    entries: list[RegistryEntry] = Field(min_length=1)
    deadlines: list[Deadline] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_registry(self) -> "SourceRegistry":
        require_unique("registry entry", [e.id for e in self.entries])
        require_unique("deadline", [d.id for d in self.deadlines])
        ids = {e.id for e in self.entries}
        for deadline in self.deadlines:
            if deadline.source not in ids:
                raise ValueError(
                    f"deadline {deadline.id}: source {deadline.source} is not a registry id"
                )
        return self

    def entry(self, entry_id: str) -> RegistryEntry:
        for item in self.entries:
            if item.id == entry_id:
                return item
        raise KeyError(entry_id)

    def has(self, entry_id: str) -> bool:
        return any(item.id == entry_id for item in self.entries)

    def by_topic(self, topic: str) -> list[RegistryEntry]:
        return [e for e in self.entries if topic in e.topics]


def citation_problems(verdicts: list, registry: SourceRegistry) -> list[str]:
    """Verdicts that rest on a registry entry which may not be cited. `verdicts` are
    Verdict models or plain dicts. A source id the registry does not know is ignored."""
    found = []
    for verdict in verdicts:
        get = verdict.get if isinstance(verdict, dict) else lambda key, v=verdict: getattr(v, key, None)
        source_id = get("source_id")
        if not source_id or not registry.has(source_id):
            continue
        reason = NEVER_CITED.get(registry.entry(source_id).tier)
        if reason:
            found.append(f"claim {get('claim_id')}: registry entry {source_id} {reason}")
    return found


# --- add-on libraries -----------------------------------------------------------------
# A library is a set of registry entries for one framework, shipped in libraries/<id>.yaml
# and off until the user turns it on (scripts/libraries.py). Which are on is the user's
# setting, kept in the state folder, so a published copy ships with none enabled.
LIBRARY_DIR = _state.PLUGIN_ROOT / "libraries"
ENABLED_FILE = ("libraries.yaml",)


class Library(StrictModel):
    library: Id
    title: NonEmpty
    publisher: NonEmpty
    description: NonEmpty
    covers: list[NonEmpty] = Field(default_factory=list)
    guidance: list[NonEmpty] = Field(
        default_factory=list,
        description="How the fact checker judges claims about this framework. Method, not "
        "evidence: a verdict still rests on a source read in the run.")
    entries: list[RegistryEntry] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_library(self) -> "Library":
        require_unique(f"entry in library {self.library}", [e.id for e in self.entries])
        for entry in self.entries:
            if entry.library not in (None, self.library):
                raise ValueError(f"entry {entry.id}: library is {entry.library}, not {self.library}")
        return self


PERSONAL_DIR = ("my-libraries",)


def available_libraries(folder: Path | None = None) -> dict[str, Path]:
    """The shipped libraries, then the user's own (state folder, my-libraries/). A personal
    library never replaces a shipped one of the same id."""
    if folder is not None:
        return {p.stem: p for p in sorted(Path(folder).glob("*.yaml"))}
    found = {p.stem: p for p in sorted(LIBRARY_DIR.glob("*.yaml"))}
    personal = _state.path(*PERSONAL_DIR)
    if personal.resolve() != LIBRARY_DIR.resolve():
        for path in sorted(personal.glob("*.yaml")):
            if path.stem in found:
                raise ValueError(f"{path}: a personal library may not reuse the shipped id {path.stem}")
            found[path.stem] = path
    return found


def load_library(path: str | Path) -> Library:
    with open(path, encoding="utf-8") as handle:
        library = Library.model_validate(yamlsafe.load(handle))
    if Path(path).stem != library.library:
        raise ValueError(f"{path}: the file name must be the library id ({library.library})")
    return library.model_copy(update={"entries": [e.model_copy(update={"library": library.library})
                                                  for e in library.entries]})


def enabled_libraries() -> list[str]:
    """The ids the user has turned on, in the order they were turned on."""
    target = _state.path(*ENABLED_FILE)
    if not target.is_file():
        return []
    with open(target, encoding="utf-8") as handle:
        data = yamlsafe.load(handle) or {}
    enabled = data.get("enabled") or [] if isinstance(data, dict) else []
    return [str(item) for item in enabled]


def with_libraries(registry: SourceRegistry, ids: list[str] | None = None,
                   folder: Path | None = None) -> SourceRegistry:
    """The registry with each enabled library's entries added after the core entries."""
    ids = enabled_libraries() if ids is None else ids
    if not ids:
        return registry
    known = available_libraries(folder)
    entries = list(registry.entries)
    for library_id in ids:
        if library_id not in known:
            raise ValueError(f"library {library_id} is enabled but libraries/{library_id}.yaml "
                             "does not exist; run python3 -m scripts.libraries list")
        entries += load_library(known[library_id]).entries
    return SourceRegistry.model_validate({**registry.model_dump(), "entries": [
        e.model_dump() for e in entries]})


def load_registry(path: str | Path = DEFAULT_REGISTRY, libraries: bool | None = None) -> SourceRegistry:
    """The registry at `path`. The enabled add-on libraries are added when `libraries` is
    true, or when it is None and `path` is the default registry."""
    with open(path, encoding="utf-8") as handle:
        registry = SourceRegistry.model_validate(yamlsafe.load(handle))
    if libraries is None:
        libraries = Path(path).resolve() == Path(DEFAULT_REGISTRY).resolve()
    return with_libraries(registry) if libraries else registry
