"""Text extraction keeps page, slide and section locations; bad files fail clearly."""

import io

import docx
import pytest
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfReader, PdfWriter

from app.services.document_parsers import (
    DOCX,
    PDF,
    PPTX,
    TXT,
    DocumentParseError,
    TextUnit,
    chunk_units,
    parse_document,
)
from tests.seed import pdf_bytes


def test_pdf_pages_keep_their_numbers():
    parsed = parse_document(pdf_bytes(["Gradient descent basics and learning rates", "Regularization with an L2 penalty"]), PDF)
    assert parsed.page_count == 2
    assert [(unit.page_start, unit.kind) for unit in parsed.units] == [(1, "Page"), (2, "Page")]
    assert "learning rates" in parsed.units[0].text


def test_scanned_pdf_pages_are_flagged_for_transcription():
    parsed = parse_document(pdf_bytes(["Real text on the first page here", ""]), PDF)
    assert parsed.pages_without_text == [2]


def test_password_protected_pdf_fails_with_a_clear_message():
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(pdf_bytes(["secret"]))))
    writer.encrypt("hunter2")
    buffer = io.BytesIO()
    writer.write(buffer)
    with pytest.raises(DocumentParseError, match="password"):
        parse_document(buffer.getvalue(), PDF)


def test_damaged_files_fail_with_a_clear_message():
    with pytest.raises(DocumentParseError):
        parse_document(b"%PDF-1.4 this is not really a pdf", PDF)
    with pytest.raises(DocumentParseError):
        parse_document(b"not a zip", PPTX)
    with pytest.raises(DocumentParseError):
        parse_document(b"not a zip", DOCX)


def test_pptx_pictures_are_flagged_so_their_content_is_never_assumed_covered():
    from PIL import Image

    image = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(image, format="PNG")
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Decision boundary of a linear classifier"
    image.seek(0)
    slide.shapes.add_picture(image, Inches(1), Inches(2), width=Inches(5))  # a figure
    image.seek(0)
    slide.shapes.add_picture(image, Inches(8), Inches(0.2), width=Inches(0.3))  # an icon: not content
    buffer = io.BytesIO()
    presentation.save(buffer)
    parsed = parse_document(buffer.getvalue(), PPTX)
    text = parsed.units[0].text
    assert "Decision boundary" in text and "[Figure on slide 1: 1 picture(s) or chart(s)" in text
    [spot] = parsed.figures
    assert spot.number == 1 and spot.kind == "Slide" and len(spot.pictures) == 1
    assert spot.pictures[0].image and spot.pictures[0].image[0] == "image/png"


def test_chunks_never_span_a_page_without_text():
    units = [TextUnit(text=f"page {n} text", page_start=n, page_end=n, kind="Page") for n in (1, 3, 4)]
    labels = [chunk.location_label for chunk in chunk_units(units)]
    assert labels == ["Page 1", "Pages 3–4"]  # never "Pages 1–4", which would claim page 2


def test_pptx_slides_titles_tables_and_notes():
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Backpropagation"
    slide.placeholders[1].text = "Chain rule applied layer by layer"
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(4), Inches(4), Inches(1)).table
    table.cell(0, 0).text, table.cell(0, 1).text = "Layer", "Gradient"
    slide.notes_slide.notes_text_frame.text = "Mention vanishing gradients"
    buffer = io.BytesIO()
    presentation.save(buffer)
    parsed = parse_document(buffer.getvalue(), PPTX)
    assert parsed.page_count == 1
    unit = parsed.units[0]
    assert unit.kind == "Slide" and unit.page_start == 1
    for expected in ("Backpropagation", "Chain rule", "Layer | Gradient", "Speaker notes: Mention vanishing gradients"):
        assert expected in unit.text


def test_docx_sections_follow_headings():
    document = docx.Document()
    document.add_heading("Week 1: Probability", level=1)
    document.add_paragraph("Bayes' rule relates conditional probabilities.")
    document.add_heading("Week 2: Estimation", level=1)
    document.add_paragraph("Maximum likelihood chooses the most likely parameters.")
    buffer = io.BytesIO()
    document.save(buffer)
    parsed = parse_document(buffer.getvalue(), DOCX)
    assert [unit.heading for unit in parsed.units] == ["Week 1: Probability", "Week 2: Estimation"]
    chunks = chunk_units(parsed.units)
    assert chunks[0].location_label == "Section: Week 1: Probability"


def _docx_table_text(build) -> str:
    document = docx.Document()
    build(document)
    buffer = io.BytesIO()
    document.save(buffer)
    return parse_document(buffer.getvalue(), DOCX).units[0].text


def test_docx_table_keeps_equal_values_in_distinct_cells():
    def build(document):
        table = document.add_table(rows=2, cols=3)
        for cell, text in zip(table.rows[0].cells, ["Item", "Before", "After"], strict=True):
            cell.text = text
        for cell, text in zip(table.rows[1].cells, ["A", "5", "5"], strict=True):
            cell.text = text

    text = _docx_table_text(build)
    assert "Item | Before | After" in text
    assert "A | 5 | 5" in text


def test_docx_table_merged_cells_appear_once_and_empty_cells_keep_their_column():
    def build(document):
        table = document.add_table(rows=2, cols=3)
        merged = table.cell(0, 0).merge(table.cell(0, 1))
        merged.text = "Model"
        table.cell(0, 2).text = "Error"
        table.cell(1, 0).text = "SVM"
        table.cell(1, 2).text = "0.1"

    text = _docx_table_text(build)
    assert "Model | Error" in text
    assert "SVM | | 0.1" in text


def test_text_files_in_common_encodings():
    assert "café" in parse_document("Notes about café data".encode("cp1252"), TXT).units[0].text
    assert "Σ" in parse_document("Sum Σ".encode("utf-8-sig"), TXT).units[0].text


def test_chunks_combine_short_slides_and_split_long_pages():
    slides = [TextUnit(text=f"Slide {n} text " * 10, page_start=n, page_end=n, kind="Slide") for n in range(1, 5)]
    chunks = chunk_units(slides, target_chars=400)
    # Three 130-character slides fit in 400 characters; the fourth starts a new chunk.
    assert [chunk.location_label for chunk in chunks] == ["Slides 1–3", "Slide 4"]
    long_page = TextUnit(text=("A sentence about optimization. " * 200).strip(), page_start=7, page_end=7, kind="Page")
    pieces = chunk_units([long_page], target_chars=1000, overlap_chars=100)
    assert len(pieces) > 3
    assert all(len(piece.text) <= 1100 for piece in pieces)
    assert all(piece.location_label == "Page 7" for piece in pieces)
