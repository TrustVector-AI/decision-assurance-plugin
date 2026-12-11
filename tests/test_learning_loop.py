"""The learning loop as a whole: every skill runs it, every lesson has a working
guard, and nothing in it changes a skill, a lesson or an answer key on its own."""

import re
from pathlib import Path

import pytest
import yaml

from schemas import report_checks
from schemas.learning import SKILLS, load_lessons
from scripts import learn, selfcheck

ROOT = Path(__file__).resolve().parent.parent
SELFCHECK = {"fact-check": "selfcheck factcheck", "cost-roi-verify": "selfcheck cost",
             "decision-tree": "selfcheck decision", "regulatory-watch": "selfcheck digest"}


def skill_text(skill: str) -> str:
    return (ROOT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")


def squashed(skill: str) -> str:
    return " ".join(skill_text(skill).split())


# ---------------------------------------------------------------- every skill


@pytest.mark.parametrize("skill", SKILLS)
def test_each_skill_reads_lessons_first_and_checks_itself_last(skill):
    text = skill_text(skill)
    start, procedure, hand_over = (text.index(heading) for heading in (
        "\n## Before you start\n", "\n## Procedure\n", "\n## Before you hand over\n"))
    assert start < procedure < hand_over
    before = text[start:procedure]
    assert f"scripts.learn brief {skill}" in before
    assert "references/learning.md" in text
    after = text[hand_over:]
    after = after[: after.index("\n## ", 1)] if "\n## " in after[1:] else after
    assert SELFCHECK[skill] in " ".join(after.split())
    for word in ("**Check.**", "**Correct.**", "**Record.**"):
        assert word in after, word
    assert "scripts.learn correct" in after           # a correction from the user is recorded


@pytest.mark.parametrize("skill", SKILLS)
def test_no_skill_makes_a_check_pass_by_loosening_the_result(skill):
    text = squashed(skill)
    hand_over = text[text.index("## Before you hand over"):]
    assert re.search(r"(Do not|Never) [^.]*make the check pass", hand_over), skill
    assert "Self-check problems" in hand_over


@pytest.mark.parametrize("skill", SKILLS)
def test_no_skill_approves_its_own_lessons_or_edits_the_answer_key(skill):
    # A skill may name the approval commands only to forbid running them.
    for line in skill_text(skill).splitlines():
        if "learn approve" in line or "learn retire" in line:
            assert "Never run" in line, line
    text = skill_text(skill)
    assert "Never run `learn approve`, `learn retire`, `rules_diff pin` or `ism_diff pin` yourself" in text
    assert "--approved-by" not in text or skill == "regulatory-watch"   # pins, shown to the user only


@pytest.mark.parametrize("skill", SKILLS)
def test_each_skill_applies_only_approved_lessons(skill):
    text = squashed(skill)
    start = text[text.index("## Before you start"):text.index("## Procedure")]
    assert "those are the lessons the user has approved" in start
    assert "A lesson listed as not in force waits for the user's approval" in start


def test_the_shared_description_says_every_lesson_waits_for_approval():
    text = " ".join((ROOT / "references" / "learning.md").read_text().split())
    assert "No lesson takes effect until the user approves it by name" in text
    assert "Every proposed lesson, whether it only adds a check or caution (`tighten`) or changes the method (`change`)" in text
    assert "Do not approve or retire a lesson yourself" in text
    assert "from the moment it is recorded" not in text


@pytest.mark.parametrize("skill", SKILLS)
def test_the_brief_runs_for_each_skill_and_keeps_unapproved_lessons_out_of_force(skill):
    book = load_lessons()
    text = learn.brief(skill, book)
    for lesson in book.lessons:
        if not lesson.applies_to(skill):
            assert lesson.id not in text
            continue
        in_force, waiting = text.split("NOT IN FORCE", 1) if "NOT IN FORCE" in text else (text, "")
        if lesson.status == "proposed":         # whatever its effect: it waits for approval
            assert lesson.id in waiting and lesson.id not in in_force
        elif lesson.status != "retired":
            assert lesson.id in in_force


# ---------------------------------------------------------------- the lessons


def emitted_codes() -> set[str]:
    source = (ROOT / "scripts" / "selfcheck.py").read_text() + \
        Path(report_checks.__file__).read_text()
    return set(re.findall(r'"([a-z0-9]+(?:-[a-z0-9]+)+)"', source))


def test_every_lesson_guard_resolves_to_something_that_exists():
    cases = {str(case["id"]) for case in
             yaml.safe_load((ROOT / "evals" / "cases.yaml").read_text())["cases"]}
    codes = emitted_codes()
    for lesson in load_lessons().lessons:
        guard = lesson.guard
        if guard.kind == "selfcheck":
            assert guard.ref in codes, f"{lesson.id}: no self-check emits '{guard.ref}'"
        elif guard.kind == "eval-case":
            assert str(guard.ref) in cases, f"{lesson.id}: no eval case {guard.ref}"
        elif guard.kind == "test":
            path, _, name = guard.ref.partition("::")
            assert (ROOT / path).is_file(), f"{lesson.id}: {path} does not exist"
            assert re.search(rf"^def {re.escape(name)}\(", (ROOT / path).read_text(), re.M), \
                f"{lesson.id}: {name} is not defined in {path}"
        else:
            assert guard.kind == "none"
            assert lesson.status == "proposed", f"{lesson.id}: an approved lesson needs a guard"


def test_a_selfcheck_guard_is_a_code_a_test_exercises():
    tests = (ROOT / "tests" / "test_selfcheck.py").read_text() + \
        (ROOT / "tests" / "test_evals.py").read_text()
    for lesson in load_lessons().lessons:
        if lesson.guard.kind == "selfcheck":
            assert f'"{lesson.guard.ref}' in tests, \
                f"{lesson.id}: no test triggers the self-check '{lesson.guard.ref}'"


def test_lessons_are_written_in_general_terms():
    # The ledger is committed. Nothing from a decision record belongs in it.
    for lesson in load_lessons().lessons:
        text = " ".join([lesson.observed, lesson.evidence, lesson.cause, lesson.rule,
                         lesson.note or ""])
        assert not re.search(r"[$€£]\s?\d", text), f"{lesson.id} holds a money figure"
        assert not re.search(r"\b\d{1,3}(,\d{3})+\b", text), f"{lesson.id} holds a large figure"


def test_a_lesson_said_to_be_in_the_skill_text_has_left_a_trace_there():
    traces = {
        "L-001": ("fact-check", "one unbroken passage"),
        "L-002": ("fact-check", "each saves into its own folder"),
        "L-003": ("fact-check", "on a page you fetched in full"),
        "L-005": ("fact-check", "A summary is not the page."),
        "L-008": ("fact-check", "the tier is not yours to choose"),
        "L-010": ("fact-check", "recheck/<claim_id>.json"),
        "L-012": ("cost-roi-verify", "How the figures were made"),
        "L-013": ("cost-roi-verify", "A stopped scenario is not cheap by default."),
        "L-014": ("cost-roi-verify", "A value is not checked by citing an assumption."),
        "L-015": ("cost-roi-verify", "write the note, never a month"),
        "L-016": ("cost-roi-verify", "A key written twice"),
        "L-017": ("decision-tree", "Read a switch point from where the probability stands now"),
        "L-018": ("decision-tree", "report it and recommend nothing"),
        "L-019": ("decision-tree", "the summary refuses a stale one"),
        "L-020": ("decision-tree", "under the uncertainty's id"),
        "L-021": ("decision-tree", "report every tied option and recommend none"),
        "L-022": ("regulatory-watch", "a release can change without any identifier changing"),
    }
    for lesson in load_lessons().lessons:
        if lesson.in_skill_text:
            assert lesson.id in traces, f"{lesson.id}: add the phrase that carries it to this test"
            skill, phrase = traces[lesson.id]
            assert phrase in squashed(skill), f"{lesson.id}: '{phrase}' is no longer in {skill}"


def test_fact_check_keeps_parallel_runs_apart():
    """Guard for L-002: checks running at once must not overwrite each other's pages."""
    text = squashed("fact-check")
    assert "each saves into its own folder" in text
    assert "so one run never overwrites another's text" in text
    runs = " ".join((ROOT / "evals" / "run_evals.md").read_text().split())
    assert "each saves fetched text in its own subfolder" in runs


def test_fact_check_limits_source_changed_to_full_pages():
    """Guard for L-003: a missing pinned quote means a change only on a page read in full."""
    text = squashed("fact-check")
    assert "`quote-missing` on a page you fetched in full" in text
    assert "this is not evidence of a change. Leave `source_changed` false" in text
    from schemas.verdict import Verdict

    assert "fetched in full" in Verdict.model_fields["source_changed"].description


# ---------------------------------------------------------------- nothing is automatic


def test_the_shared_description_names_everything_that_waits_for_the_user():
    text = " ".join((ROOT / "references" / "learning.md").read_text().split())
    for phrase in (
        "A lesson never relaxes a guardrail",
        "Never make a check pass by loosening a verdict",
        "Do not add it to `evals/cases.yaml` yourself",
        "They are never applied to a new estimate",
        "a lesson becoming approved or retired",
        "the text of a skill, the method or the guardrails",
        "an eval answer key, or a new eval case",
        "a registry entry, a deadline, a pinned release",
        "any number in a cost model or a probability in a decision record",
    ):
        assert phrase in text, phrase


def test_the_review_command_proposes_and_never_applies():
    text = " ".join((ROOT / "commands" / "learn-review.md").read_text().split())
    for phrase in ("It never edits a skill, an answer key, the registry, a pin or a lesson's status",
                   "Do not apply the patch", "Keep the edit only if no case that passed before fails now",
                   "\"The model made a mistake\" is not a cause"):
        assert phrase in text, phrase


def test_only_a_named_person_can_approve_a_lesson(tmp_path, monkeypatch):
    from schemas.learning import save_lessons
    from scripts import approver

    # The person at the terminal confirms; the name alone must still refuse it.
    monkeypatch.setattr(approver, "confirm_by_person", lambda action, target: f"{action} {target}")

    book = load_lessons(ROOT / "tests" / "fixtures" / "lessons" / "sample.yaml")
    path = tmp_path / "lessons.yaml"
    save_lessons(book, path)
    target = next(lesson.id for lesson in book.lessons if lesson.status == "proposed")
    for name in ("", "  ", "Claude", "the assistant", "AI"):
        code = learn.main(["--lessons", str(path), "approve", target, "--approved-by", name])
        assert code != 0, name
        assert next(l for l in load_lessons(path).lessons if l.id == target).status == "proposed"
    assert learn.main(["--lessons", str(path), "approve", target, "--approved-by", "Jane Doe"]) == 0
    approved = next(l for l in load_lessons(path).lessons if l.id == target)
    assert approved.status == "approved" and approved.approved_by == "Jane Doe"


def test_learning_scripts_make_no_network_imports():
    for name in ("learn.py", "selfcheck.py", "rate_check.py"):
        source = (ROOT / "scripts" / name).read_text()
        # selfcheck runs `git apply --check` on the proposed patch, so subprocess is allowed.
        for module in ("urllib", "http.client", "socket", "requests", "httpx", "ssl"):
            assert not re.search(rf"^\s*(import|from) {re.escape(module)}\b", source, re.M), \
                f"{name} imports {module}"


def test_review_survives_a_failed_fetch_logged_without_a_detail():
    from schemas.learning import LessonBook
    event = {"ts": "2026-12-05T00:00:00Z", "skill": "fact-check", "check": "fetch", "result": "fail",
             "count": 1, "run": "r1", "detail": ""}
    review = learn.review([event, {**event, "detail": "   "}], LessonBook(), [], [])
    assert review                                   # no IndexError; both counted under "?"
