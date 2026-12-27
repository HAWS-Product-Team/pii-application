"""Synthetic PDF fixtures shared by conversion tests."""

import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


@pytest.fixture
def synthetic_pdf_bytes():
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
        })
    })
    content = DecodedStreamObject()
    content.set_data(
        b"BT /F1 12 Tf 50 750 Td (Search Amazon) Tj 0 -18 Td "
        b"(ORDER PLACED TOTAL SHIP TO ORDER # 114-1234567-7654321) Tj 0 -18 Td "
        b"(July 15, 2026 $19.99 Bob) Tj 0 -18 Td (Delivered July 18) Tj 0 -18 Td "
        b"(Stainless Steel Water Bottle 32oz) Tj 0 -18 Td (Buy it again) Tj ET"
    )
    page[NameObject("/Contents")] = writer._add_object(content)
    pdf = io.BytesIO()
    writer.write(pdf)
    return pdf.getvalue()


@pytest.fixture
def pdf_dir(tmp_path, synthetic_pdf_bytes):
    directory = tmp_path / "pdfs"
    directory.mkdir()
    for index in range(7):
        (directory / f"statement{index}.pdf").write_bytes(synthetic_pdf_bytes)
    return str(directory)