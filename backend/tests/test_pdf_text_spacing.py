"""PDF text keeps its words apart, as PDFium places them, and pypdf still reads what PDFium can't."""

import io

from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from app.services import document_parsers
from app.services.document_parsers import parse_pdf

LINE = [("Choose", "Helvetica"), ("the", "Helvetica"), ("number", "Helvetica"), ("of", "Helvetica"),
        ("clusters", "Helvetica"), ("K", "Helvetica-Bold"), ("and", "Helvetica"), ("select", "Helvetica"),
        ("K", "Helvetica-Bold"), ("centroids.", "Helvetica")]  # fmt: skip


def lecture_page() -> bytes:
    """A slide line whose words are placed one by one, the symbol in bold, as slide software writes them."""
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer)
    x = 72
    for word, font in LINE:
        page.setFont(font, 14)
        page.drawString(x, 700, word)
        x += stringWidth(word, font, 14) + 4
    page.setFont("Helvetica", 14)
    page.drawString(72, 650, "Repeat until the assignments stop changing.")
    page.showPage()
    page.save()
    return buffer.getvalue()


def test_words_placed_one_by_one_read_as_a_sentence():
    text = parse_pdf(lecture_page()).units[0].text
    assert "Choose the number of clusters K and select K centroids." in text
    assert parse_pdf(lecture_page()).page_texts[1] == text


def test_soft_hyphens_join_and_glyph_numbers_go():
    assert document_parsers.clean_pdfium("squared Eu￾clidean dis￾\r\ntance") == "squared Euclidean distance"
    assert document_parsers.clean_pdfium("\x04\x05 Score\r\n\tnext") == " Score\r\n\tnext"


def test_pypdf_reads_the_text_when_pdfium_cannot(monkeypatch):
    monkeypatch.setattr(document_parsers, "pdfium_texts", lambda data, count: None)
    text = parse_pdf(lecture_page()).units[0].text
    assert "centroids." in text and "Repeat until the assignments stop changing." in text
