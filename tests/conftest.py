import pytest
from docx import Document
from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def _make_pdf(path, text: bytes | None = None, *, encrypted: bool = False) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(200, 200)
    if text:
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 20 150 Td (" + text + b") Tj ET")
        page.replace_contents(stream)
    if encrypted:
        writer.encrypt("fixture-password")
    writer.write(path)


@pytest.fixture
def make_pdf():
    return _make_pdf


@pytest.fixture
def document_workspace(tmp_path, make_pdf):
    make_pdf(tmp_path / "receipt.pdf", b"PDF receipt total 120 USD")

    document = Document()
    document.add_paragraph("Word trip notes")
    cells = document.add_table(rows=1, cols=2).rows[0].cells
    cells[0].text, cells[1].text = "Travelers", "Three adults"
    document.save(tmp_path / "trip.docx")

    workbook = Workbook()
    workbook.active.title = "Lodging"
    workbook.active.append(["Nights", 2, True])
    workbook.create_sheet("Admission").append(["Price", 30, "=A1+A2"])
    workbook.save(tmp_path / "budget.xlsx")
    return tmp_path
