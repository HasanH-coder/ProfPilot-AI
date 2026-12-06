"""Scanned pages (F10): a page whose words are only in a picture is transcribed even when the rest of the PDF is
typed, within the same per-file limit as a scanned PDF; blank and divider pages aren't paid for; a scan longer than
the limit says which pages weren't read; and a re-read never loses a page that was transcribed."""

import asyncio
import io
import re

from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.core.config import settings
from app.services.assessment_context import AssessmentContextService
from app.services.document_ingestion import DocumentIngestionService, TranscribedPage, Transcription
from app.services.document_parsers import PDF, parse_document
from app.services.lecture_knowledge import LectureKnowledgeService
from tests.helpers import auth
from tests.seed import seed_course, seed_course_source


def run(coroutine):
    return asyncio.run(coroutine)


def pdf(pages: list[str]) -> bytes:
    """A PDF whose pages are "scan" (a full-page picture, no text layer), "blank", or typed text."""
    out = io.BytesIO()
    page = canvas.Canvas(out)
    for number, kind in enumerate(pages, start=1):
        if kind == "scan":
            picture = io.BytesIO()
            Image.new("RGB", (60, 80), (number * 7 % 256, number * 13 % 256, 200)).save(picture, format="PNG")
            picture.seek(0)
            page.drawImage(ImageReader(picture), 0, 0, 595, 842)
        elif kind != "blank":
            page.drawString(72, 760, kind)
        page.showPage()
    page.save()
    return out.getvalue()


def typed(number: int) -> str:
    return f"Typed page {number}: gradient descent follows the negative gradient of the loss."


def transcriber(ai) -> list[list[int]]:
    """Transcribes whichever pages it is shown; returns the pages each request asked for."""
    asked: list[list[int]] = []

    def transcribe(call):
        pages = [int(n) for n in re.search(r"These are pages ([\d, ]+) of", call["input"]).group(1).split(", ")]
        asked.append(pages)
        return Transcription(
            pages=[
                TranscribedPage(page_number=index, text=f"Scanned page {n}: handwritten notes.")
                for index, n in enumerate(pages, 1)
            ]
        )

    ai.on("transcribe_pdf", transcribe)
    return asked


def read(supabase, db, ai, data: bytes):
    course = run(seed_course(db))
    source = run(seed_course_source(supabase, db, course["id"], name="Lecture.pdf", data=data))
    return run(DocumentIngestionService(db, ai).process(run(AssessmentContextService(db).get_document(source["id"]))))


def text_of(db, document_id) -> str:
    rows = run(db.select("document_chunks", filters=[("document_id", "eq", document_id)], order=[("chunk_index", "asc")]))
    return "\n".join(row["content"] for row in rows)


def test_a_few_scanned_pages_in_a_typed_pdf_are_transcribed_and_blank_pages_are_not(supabase, db_a, ai):
    kinds = [typed(1), typed(2), "scan", typed(4), "blank", typed(6), "scan", typed(8), typed(9), typed(10)]
    parsed = parse_document(pdf(kinds), PDF)
    assert parsed.pages_without_text == [3, 5, 7] and parsed.scanned_pages == [3, 7]

    asked = transcriber(ai)
    document = read(supabase, db_a, ai, pdf(kinds))
    assert document.processing_status == "ready"
    assert asked == [[3, 7]]  # the scans only: the blank page isn't paid for
    text = text_of(db_a, document.id)
    assert "Scanned page 3" in text and "Scanned page 7" in text and "Typed page 10" in text


def test_a_long_scan_is_read_up_to_the_limit_and_says_which_pages_were_not(supabase, db_a, ai, monkeypatch):
    monkeypatch.setattr(settings, "max_ocr_pages", 6)
    asked = transcriber(ai)
    document = read(supabase, db_a, ai, pdf(["scan"] * 9))
    assert sorted(n for pages in asked for n in pages) == [1, 2, 3, 4, 5, 6]
    knowledge = run(LectureKnowledgeService(db_a, ai).get(document.id))
    assert knowledge["coverage"]["units_without_text"] == [7, 8, 9]
    assert any("no extractable text" in warning and "7" in warning for warning in knowledge["warnings"])


def test_rereading_never_loses_a_transcribed_page(api, supabase, db_a, ai):
    transcriber(ai)
    mixed = read(supabase, db_a, ai, pdf([typed(1), "scan", typed(3), typed(4)]))
    before = text_of(db_a, mixed.id)
    reply = api.post(f"/api/documents/{mixed.id}/extraction", headers=auth())
    assert reply.status_code == 400 and "transcription" in reply.json()["error"]["message"]
    assert text_of(db_a, mixed.id) == before and "Scanned page 2" in before

    # A typed PDF with a blank page has nothing to lose: it can be re-read as before.
    plain = read(supabase, db_a, ai, pdf([typed(1), "blank", typed(3), typed(4)]))
    assert api.post(f"/api/documents/{plain.id}/extraction", headers=auth()).status_code == 200
