"""Text taken out of a PDF or a workbook for the independent re-check is the file's own.

The re-check of an Outdated verdict may read a `doc-<name>.txt` that the first checker
wrote. These tests pin that the file can only come from scripts.extract_text, and that
the self-check notices any word added, dropped or changed after it was written.
"""

import json
import shutil
from pathlib import Path

import openpyxl
import pytest

from scripts import extract_text, selfcheck
from test_selfcheck import run, verdict

HAS_PDFTOTEXT = shutil.which("pdftotext") is not None


def workbook(path: Path, rows: list[list[object]], title: str = "Moderate Baseline") -> Path:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = title
    for row in rows:
        sheet.append(row)
    book.save(path)
    return path


ROWS = [["NIST 800-53 Security Controls Catalog Revision 4"], ["Count", "Moderate 325"],
        [1, "AC-1", None], [], [2, "AC-2", "Account Management"]]


def pdf(path: Path, words: str) -> Path:
    """A one-page PDF holding one line of text, written by hand."""
    stream = f"BT /F1 12 Tf 72 720 Td ({words}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return path


def test_a_workbook_comes_out_as_its_sheets_and_rows(tmp_path):
    source = workbook(tmp_path / "download.bin", ROWS)
    out = tmp_path / "fetched" / "doc-moderate-controls.txt"
    record = extract_text.write(source, out, "https://example.gov/controls.xlsx")
    assert out.read_text() == (
        "=== Sheet: Moderate Baseline ===\n"
        "NIST 800-53 Security Controls Catalog Revision 4\n"
        "Count | Moderate 325\n"
        "1 | AC-1\n"
        "2 | AC-2 | Account Management\n")
    assert (out.parent / "doc-moderate-controls.xlsx").read_bytes() == source.read_bytes()
    saved = json.loads((out.parent / "doc-moderate-controls.extract.json").read_text())
    assert saved == record
    assert saved["address"] == "https://example.gov/controls.xlsx"
    assert saved["source_file"] == "doc-moderate-controls.xlsx"
    assert saved["extractor"].startswith("openpyxl ")
    assert extract_text.verify(out) == []


@pytest.mark.skipif(not HAS_PDFTOTEXT, reason="pdftotext is not installed")
def test_a_pdf_comes_out_as_its_words(tmp_path):
    out = tmp_path / "doc-transition-deck.txt"
    extract_text.write(pdf(tmp_path / "deck.pdf", "MODERATE 323 controls"), out)
    assert "MODERATE 323 controls" in out.read_text()
    assert extract_text.verify(out) == []


@pytest.mark.parametrize("change", [
    lambda text: text.replace("Moderate 325", "Moderate 323"),          # a word changed
    lambda text: text + "Note: the claim matches the Rev. 4 count.\n",  # a comment added
    lambda text: text.split("1 | AC-1\n")[0],                           # a selection
])
def test_any_change_to_the_text_is_caught(tmp_path, change):
    out = tmp_path / "doc-moderate-controls.txt"
    extract_text.write(workbook(tmp_path / "w.xlsx", ROWS), out)
    out.write_text(change(out.read_text()))
    assert [code for code, _ in extract_text.verify(out)] == ["extracted-text-differs"]


def test_text_written_by_another_route_cannot_be_vouched_for(tmp_path):
    out = tmp_path / "doc-moderate-controls.txt"
    out.write_text("Moderate 325\n")
    assert [code for code, _ in extract_text.verify(out)] == ["extracted-text-unverified"]


@pytest.mark.parametrize("damage", ["remove the copy", "replace the copy", "point elsewhere"])
def test_the_copy_must_be_the_file_the_record_names(tmp_path, damage):
    out = tmp_path / "doc-moderate-controls.txt"
    extract_text.write(workbook(tmp_path / "w.xlsx", ROWS), out)
    copy = tmp_path / "doc-moderate-controls.xlsx"
    sidecar = tmp_path / "doc-moderate-controls.extract.json"
    if damage == "remove the copy":
        copy.unlink()
    elif damage == "replace the copy":
        workbook(copy, ROWS + [["Moderate 999"]])
    else:
        record = json.loads(sidecar.read_text())
        record["source_file"] = "../w.xlsx"
        sidecar.write_text(json.dumps(record))
    assert [code for code, _ in extract_text.verify(out)] == ["extracted-text-unverified"]


def test_a_text_file_must_be_named_doc_something(tmp_path):
    source = workbook(tmp_path / "w.xlsx", ROWS)
    for name in ("controls.txt", "doc-Controls.txt", "doc-.txt", "doc-a.md"):
        with pytest.raises(ValueError):
            extract_text.write(source, tmp_path / name)


def test_a_file_that_is_neither_a_pdf_nor_a_workbook_exits_2(tmp_path, capsys):
    page = tmp_path / "page.html"
    page.write_text("<html>Moderate 325</html>")
    assert extract_text.main([str(page), "--out", str(tmp_path / "doc-page.txt")]) == 2
    assert json.loads(capsys.readouterr().out)["written"] is False
    assert not (tmp_path / "doc-page.txt").exists()


def test_the_self_check_reports_an_edited_text_file(tmp_path):
    fetched = tmp_path / "fetched" / "g3"
    fetched.mkdir(parents=True)
    out = fetched / "doc-moderate-controls.txt"
    extract_text.write(workbook(tmp_path / "w.xlsx", ROWS), out)
    assert run(tmp_path, [verdict()]) == []
    out.write_text(out.read_text().replace("325", "323"))
    assert run(tmp_path, [verdict()]) == ["extracted-text-differs"]
    found = selfcheck.check_factcheck(tmp_path / "factcheck.json", registry=selfcheck.load_registry())
    assert [item["where"] for item in found if item["code"].startswith("extracted-text")] == [
        "file g3/doc-moderate-controls.txt"]


def test_a_term_lookup_saved_in_a_checkers_own_subfolder_is_found(tmp_path):
    """An eval run gives each checker its own subfolder of fetched/; the lookup the
    checker saved there is the lookup this run made."""
    from schemas.verdict import FactCheckReport
    closest = {"id": "FRD-FCT", "term": "FedRAMP Certified", "json_path": "FRD.data.all.FRD-FCT",
               "definition": "The status of an offering that has received FedRAMP Certification."}
    saved = {"usable": True, "release": "CR26.v33", "is_defined": False,
             "is_used_in_the_rules": True, "notes": [],
             "closest": [{**closest, "path": closest["json_path"]}]}
    (tmp_path / "g1").mkdir()
    (tmp_path / "g1" / "fedramp-terms-fedramp-certification.json").write_text(json.dumps(saved))
    check = {"phrase": "FedRAMP Certification", "release": "CR26.v33", "is_defined": False,
             "used_in_rules": True, "closest": [closest]}
    report = FactCheckReport.model_validate({
        "decision_id": "d1", "as_of": "2026-12-05", "sources_checked_on": "2026-12-05",
        "verdicts": [verdict(terminology=[check], rationale=(
            "FedRAMP Certification is not a defined term of CR26.v33; the closest is FedRAMP "
            "Certified (FRD-FCT). No FedRAMP rules release is pinned."))]})
    codes = [item["code"] for item in selfcheck.check_terminology(report.verdicts[0], tmp_path)]
    assert "term-check-not-saved" not in codes
    (tmp_path / "g1" / "fedramp-terms-fedramp-certification.json").unlink()
    codes = [item["code"] for item in selfcheck.check_terminology(report.verdicts[0], tmp_path)]
    assert "term-check-not-saved" in codes
