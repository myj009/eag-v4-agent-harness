from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document
from openpyxl import Workbook

from agent_app.documents import MAX_ARCHIVE_BYTES, MAX_DOCUMENT_BYTES, MAX_EXTRACTED_CHARACTERS, MAX_ROWS
from agent_app.tools import ToolError
from agent_app.workspace import Workspace

@pytest.mark.parametrize(("name", "content"), [
    ("receipt.pdf", "Page 1\nPDF receipt total 120 USD"),
    ("trip.docx", "Word trip notes\nTravelers\tThree adults"),
    ("budget.xlsx", "Sheet: Lodging\nRow 1\tNights\t2\tTrue\nSheet: Admission\nRow 1\tPrice\t30"),
])
def test_reads_documents(document_workspace, name, content):
    assert Workspace(document_workspace).read(path=name) == {
        "path": name, "content": content, "truncated": False,
    }


def test_document_failures(tmp_path, make_pdf):
    make_pdf(tmp_path / "blank.pdf")
    make_pdf(tmp_path / "protected.pdf", encrypted=True)
    (tmp_path / "bad.docx").write_bytes(b"Not a Word document.")
    (tmp_path / "old.xls").touch()
    with (tmp_path / "large.pdf").open("wb") as file:
        file.truncate(MAX_DOCUMENT_BYTES + 1)
    with ZipFile(tmp_path / "large.xlsx", "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("payload.xml", b" " * (MAX_ARCHIVE_BYTES + 1))
    workspace = Workspace(tmp_path)
    for filename, code in [
        ("blank.pdf", "file_no_content"),
        ("protected.pdf", "file_encrypted"),
        ("bad.docx", "invalid_document"),
        ("old.xls", "unsupported_file"),
        ("large.pdf", "file_too_large"),
        ("large.xlsx", "file_too_large"),
    ]:
        with pytest.raises(ToolError) as error:
            workspace.read(path=filename)
        assert error.value.code == code


def test_document_truncation(tmp_path):
    document = Document()
    document.add_paragraph("a" * (MAX_EXTRACTED_CHARACTERS + 1))
    document.save(tmp_path / "long.docx")
    workbook = Workbook()
    workbook.active["A1"] = "Visible value"
    workbook.active[f"A{MAX_ROWS + 1}"] = "Offscreen value"
    workbook.save(tmp_path / "long.xlsx")

    workspace = Workspace(tmp_path)
    for filename in ("long.docx", "long.xlsx"):
        document = workspace.read(path=filename)
        assert document["truncated"] is True
        assert len(document["content"]) <= MAX_EXTRACTED_CHARACTERS
        assert "Extraction truncated" in document["content"]
    assert "Offscreen value" not in workspace.read(path="long.xlsx")["content"]
