from collections.abc import Iterable, Iterator
from io import BytesIO
from itertools import islice
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from pypdf import PdfReader, apply_configuration

from .tools import ToolError

DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".xlsx"}
MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 1_024
MAX_EXTRACTED_CHARACTERS = 12_000
MAX_PDF_PAGES = 40
MAX_WORD_BLOCKS = 1_000
MAX_SHEETS = 10
MAX_ROWS = 200
MAX_COLUMNS = 40

TRUNCATION_NOTE = "[Extraction truncated at the document preview limit.]"
_OFFICE_COMPOUND_HEADER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _validate_office_archive(data: bytes) -> None:
    if data.startswith(_OFFICE_COMPOUND_HEADER):
        raise ToolError("unsupported_file", "Save a modern, unencrypted .docx or .xlsx copy of this Office file.")
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ARCHIVE_ENTRIES or sum(entry.file_size for entry in entries) > MAX_ARCHIVE_BYTES:
            raise ToolError("file_too_large", "This Office file exceeds the expanded document limit.")
        if any(entry.flag_bits & 1 for entry in entries):
            raise ToolError("file_encrypted", "Use an unencrypted copy of the Office file.")


def _preview(lines: Iterable[str | None]) -> tuple[str, bool]:
    pieces: list[str] = []
    used = 0
    truncated = False
    remaining_note_space = len(TRUNCATION_NOTE) + 1
    budget = MAX_EXTRACTED_CHARACTERS - remaining_note_space
    for line in lines:
        if line is None:
            truncated = True
            continue
        if not line.strip():
            continue
        remaining = budget - used - bool(pieces)
        if len(line) > remaining:
            if remaining > 0:
                pieces.append(line[:remaining])
            truncated = True
            break
        used += len(line) + bool(pieces)
        pieces.append(line)
    if not pieces:
        raise ToolError("file_no_content", "No readable content was found within the document preview limits.")
    if truncated:
        pieces.append(TRUNCATION_NOTE)
    return "\n".join(pieces), truncated


def _pdf_lines(data: bytes) -> Iterator[str | None]:
    with apply_configuration(
        maximum_declared_stream_length=MAX_DOCUMENT_BYTES,
        array_based_stream_maximum_output_length=MAX_DOCUMENT_BYTES,
        lzw_maximum_output_length=MAX_DOCUMENT_BYTES,
        run_length_maximum_output_length=MAX_DOCUMENT_BYTES,
        zlib_maximum_output_length=MAX_DOCUMENT_BYTES,
        brotli_maximum_output_length=MAX_DOCUMENT_BYTES,
        ascii85_maximum_output_length=MAX_DOCUMENT_BYTES,
        image_maximum_buffer_size=MAX_DOCUMENT_BYTES,
        stream_decoding_work_maximum_length=MAX_ARCHIVE_BYTES,
        stream_parsing_work_maximum_count=250_000,
        page_tree_maximum_entries=10_000,
        page_tree_maximum_page_entries=100_000,
        xform_maximum_invocations_per_extraction=200,
        jbig2dec_binary=None,
        disable_legacy_handling=True,
    ):
        with PdfReader(
            BytesIO(data), xref_stream_maximum_entries=100_000, xref_rebuild_maximum_entries=100_000,
        ) as pdf:
            if pdf.is_encrypted:
                raise ToolError("file_encrypted", "Use an unencrypted copy of the PDF.")
            for number, page in enumerate(islice(pdf.pages, MAX_PDF_PAGES), start=1):
                text = (page.extract_text() or "").strip()
                if text:
                    yield f"Page {number}\n{text}"
            if len(pdf.pages) > MAX_PDF_PAGES:
                yield None


def _word_lines(data: bytes) -> Iterator[str | None]:
    _validate_office_archive(data)
    document = Document(BytesIO(data))
    # Bound merged-cell expansion before python-docx constructs row cell tuples.
    for span in document.element.xpath(".//w:gridSpan"):
        if not 1 <= int(span.get(qn("w:val"), "1")) <= MAX_COLUMNS:
            raise ToolError("file_too_large", "A Word table cell exceeds the supported column span.")
    for index, block in enumerate(document.iter_inner_content()):
        if index >= MAX_WORD_BLOCKS:
            yield None
            break
        if isinstance(block, Paragraph):
            yield block.text
            continue
        for row_index, row in enumerate(block.rows):
            if row_index >= MAX_ROWS:
                yield None
                break
            cells = row.cells
            if len(cells) > MAX_COLUMNS:
                yield None
            values = [cell.text.strip()[:MAX_EXTRACTED_CHARACTERS] for cell in cells[:MAX_COLUMNS]]
            if any(values):
                yield "\t".join(values)


def _worksheet_lines(sheet) -> Iterator[str | None]:
    if sheet.max_row is None or sheet.max_column is None or sheet.max_row > MAX_ROWS or sheet.max_column > MAX_COLUMNS:
        yield None
    # Some workbook writers store a smaller dimension than the actual occupied rows.
    sheet.reset_dimensions()
    wrote_heading = False
    rows = sheet.iter_rows(max_row=MAX_ROWS + 1, max_col=MAX_COLUMNS + 1, values_only=True)
    for number, row in enumerate(rows, start=1):
        if number > MAX_ROWS:
            if any(cell is not None for cell in row):
                yield None
            break
        if row[-1] is not None:
            yield None
        values = ["" if cell is None else str(cell) for cell in row[:MAX_COLUMNS]]
        while values and not values[-1]:
            values.pop()
        if not any(values):
            continue
        if not wrote_heading:
            yield f"Sheet: {sheet.title}"
            wrote_heading = True
        yield f"Row {number}\t" + "\t".join(values)


def _excel_lines(data: bytes) -> Iterator[str | None]:
    _validate_office_archive(data)
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        if len(workbook.worksheets) > MAX_SHEETS:
            yield None
        for sheet in workbook.worksheets[:MAX_SHEETS]:
            yield from _worksheet_lines(sheet)
    finally:
        workbook.close()


def extract_document(extension: str, data: bytes) -> tuple[str, bool]:
    readers = {".pdf": _pdf_lines, ".docx": _word_lines, ".xlsx": _excel_lines}
    lines = readers[extension](data)
    try:
        return _preview(lines)
    except ToolError as error:
        if extension == ".pdf" and error.code == "file_no_content":
            raise ToolError("file_no_content", "No readable PDF text was found. Scanned pages require OCR.") from None
        raise
    except Exception:
        # The parsers raise a variety of errors for damaged files. Keep parser internals out of the trace.
        raise ToolError("invalid_document", "Could not read this document. Check its format, encryption, and size.") from None
    finally:
        lines.close()
