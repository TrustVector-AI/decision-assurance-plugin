"""Take the text out of a saved file the fetch tool cannot return as text. Never fetches.

    uv run python -m scripts.extract_text <saved file> --out <fetched folder>/doc-<short name>.txt [--url <address>]

A PDF or a workbook often comes back from a fetch as a saved binary. This script:

- copies the file beside the text as `doc-<short name>.<ext>` (unless it is already there);
- writes the file's own words to `doc-<short name>.txt`, and nothing else;
- writes `doc-<short name>.extract.json`: the address, the sha256 of both files and the
  extractor that was used.

The text goes to the independent re-check (`agents/source-verifier.md`), which reads it
in place of a file it cannot fetch as text. The self-check takes the text out of the copy
again and compares, so that text is shown to be the file's own, with nothing added,
dropped or changed by whoever ran the check.

PDF: `pdftotext` (poppler), which must be installed. Workbook (.xlsx, .xlsm): openpyxl.
A workbook's text is each sheet in order, under a line `=== Sheet: <sheet name> ===`,
then one line per row with the row's cells joined by ` | `.

Exit codes: 0 written, 2 the file cannot be read this way (the verdict cannot rest on
its text), 1 error.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import shutil
import subprocess
import sys
import warnings
from pathlib import Path

NAME = re.compile(r"^doc-[a-z0-9][a-z0-9-]*\.txt$")
PDF_SUFFIXES = {".pdf"}
WORKBOOK_SUFFIXES = {".xlsx", ".xlsm"}
SUFFIXES = PDF_SUFFIXES | WORKBOOK_SUFFIXES
TOOL = "decision-assurance extract_text"


class CannotExtract(Exception):
    """The file cannot be read by this script: wrong type, damaged, or no extractor."""


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sidecar_for(text_path: Path) -> Path:
    return text_path.with_name(text_path.stem + ".extract.json")


def kind_of(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in PDF_SUFFIXES:
        return "pdf"
    if suffix in WORKBOOK_SUFFIXES:
        return "workbook"
    head = path.read_bytes()[:8]
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        return "workbook"
    raise CannotExtract(f"{path.name}: not a PDF or a workbook (.xlsx, .xlsm)")


def pdftotext_version() -> str:
    try:
        done = subprocess.run(["pdftotext", "-v"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        raise CannotExtract(f"pdftotext is not installed or does not run: {error}") from error
    first = (done.stderr or done.stdout).strip().splitlines()
    return first[0].strip() if first else "pdftotext"


def pdf_text(path: Path) -> str:
    try:
        done = subprocess.run(["pdftotext", "-enc", "UTF-8", "-q", str(path), "-"],
                              capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as error:
        raise CannotExtract(f"pdftotext is not installed or does not run: {error}") from error
    if done.returncode != 0:
        raise CannotExtract(f"{path.name}: pdftotext could not read it (exit {done.returncode})")
    return done.stdout.decode("utf-8", errors="replace")


def cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    return " ".join(str(value).split())


def workbook_text(path: Path) -> str:
    try:
        import openpyxl
    except ImportError as error:              # a dependency of the plugin; say so if missing
        raise CannotExtract("openpyxl is not installed: run `uv sync` in the plugin") from error
    try:
        with warnings.catch_warnings():       # openpyxl warns about parts it skips
            warnings.simplefilter("ignore")
            book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as error:                # a damaged or encrypted file
        raise CannotExtract(f"{path.name}: openpyxl could not read it ({type(error).__name__})") from error
    lines = []
    try:
        with warnings.catch_warnings():       # rows are read lazily, so warnings come here too
            warnings.simplefilter("ignore")
            for sheet in book.worksheets:
                lines.append(f"=== Sheet: {sheet.title} ===")
                # In read-only mode openpyxl trusts the sheet's <dimension> record, and some
                # writers set it to A1: without a reset only the first cell would come out.
                sheet.reset_dimensions()
                for row in sheet.iter_rows(values_only=True):
                    cells = [cell(value) for value in row]
                    while cells and not cells[-1]:
                        cells.pop()
                    if cells:
                        lines.append(" | ".join(cells))
    except Exception as error:                # a damaged sheet shows only when its rows are read
        raise CannotExtract(f"{path.name}: openpyxl could not read its rows ({type(error).__name__})") from error
    finally:
        book.close()
    return "\n".join(lines) + "\n"


def extractor_name(kind: str) -> str:
    if kind == "pdf":
        return pdftotext_version()
    import openpyxl
    return f"openpyxl {openpyxl.__version__}"


def extract(path: Path) -> tuple[str, str]:
    """(text, extractor) for a saved PDF or workbook."""
    kind = kind_of(path)
    text = pdf_text(path) if kind == "pdf" else workbook_text(path)
    if not text.strip():
        raise CannotExtract(f"{path.name}: no text came out of it (a scanned image needs OCR, "
                            "which this script does not do)")
    return text, extractor_name(kind)


def write(source: Path, out: Path, url: str | None = None) -> dict:
    if not NAME.match(out.name):
        raise ValueError(f"{out.name}: the text file is named doc-<short name>.txt, in lower "
                         "case letters, digits and hyphens")
    if not source.is_file():
        raise ValueError(f"{source}: no such file")
    out.parent.mkdir(parents=True, exist_ok=True)
    suffix = source.suffix.lower() if source.suffix.lower() in SUFFIXES else (
        ".pdf" if kind_of(source) == "pdf" else ".xlsx")
    copy = out.with_name(out.stem + suffix)
    if source.resolve() != copy.resolve():
        shutil.copyfile(source, copy)
    text, extractor = extract(copy)
    # Bytes, not text mode: on Windows text mode writes \r\n, and verify() compares bytes.
    out.write_bytes(text.encode("utf-8"))
    record = {
        "tool": TOOL,
        "address": url,
        "source_file": copy.name,
        "source_sha256": sha256(copy.read_bytes()),
        "text_file": out.name,
        "text_sha256": sha256(out.read_bytes()),
        "extractor": extractor,
        "extracted_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    sidecar_for(out).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def verify(text_path: Path) -> list[tuple[str, str]]:
    """(code, message) for a doc-<name>.txt whose text cannot be shown to be its file's own.
    Codes: extracted-text-unverified (no record, no copy, or the copy cannot be read again)
    and extracted-text-differs (the text is not what the copy gives)."""
    redo = (f"Run `uv run python -m scripts.extract_text <the saved file> --out {text_path.name}` "
            "(in the same folder) and give the re-check that file. Never edit it.")
    sidecar = sidecar_for(text_path)
    try:
        record = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            raise ValueError
    except (OSError, ValueError):
        return [("extracted-text-unverified",
                 f"{text_path.name} has no {sidecar.name}, so nothing shows it was taken out of "
                 f"the saved file by scripts.extract_text. {redo}")]
    name = str(record.get("source_file") or "")
    copy = text_path.with_name(name) if name and Path(name).name == name and name not in (".", "..") else None
    if copy is None or not copy.is_file():
        return [("extracted-text-unverified",
                 f"The saved file {record.get('source_file')!r} that {text_path.name} was taken "
                 f"from is not beside it. {redo}")]
    if sha256(copy.read_bytes()) != record.get("source_sha256"):
        return [("extracted-text-unverified",
                 f"{copy.name} is not the file {sidecar.name} records (its sha256 differs). {redo}")]
    try:
        text, extractor = extract(copy)
    except CannotExtract as error:
        return [("extracted-text-unverified",
                 f"{text_path.name} could not be checked: {error}. The re-check must not rely "
                 "on text that cannot be checked.")]
    if text.encode("utf-8") != text_path.read_bytes():
        note = ("" if extractor == record.get("extractor") else
                f" (it was written with {record.get('extractor')!r}; this machine has {extractor!r})")
        return [("extracted-text-differs",
                 f"{text_path.name} is not the text that {copy.name} gives{note}. Something was "
                 f"added, dropped or changed. {redo}")]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("source", type=Path, help="the saved PDF or workbook")
    parser.add_argument("--out", type=Path, required=True,
                        help="where to write the text: <fetched folder>/doc-<short name>.txt")
    parser.add_argument("--url", help="the address the file was fetched from")
    args = parser.parse_args(argv)
    try:
        record = write(args.source, args.out, args.url)
    except CannotExtract as error:
        print(json.dumps({"written": False, "reason": str(error)}))
        return 2
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"written": True, **record}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
