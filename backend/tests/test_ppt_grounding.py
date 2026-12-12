"""Regression tests for lecture grounding, validation and model routing."""

import json
from uuid import uuid4

import pytest

from app.core.config import settings
from app.core.errors import AIBusyError, AIServiceError, InvalidInputError
from app.powerpoint import jobs, quality
from app.powerpoint.ai import configured_cost, operation_model, sanitize_draft
from app.powerpoint.context import Context
from app.powerpoint.jobs import JobRequest, PresentationJobs
from app.powerpoint.layouts import Batch, Outline, OutlineItem, layout_slide, quiz_parts
from app.powerpoint.quality import AcademicReview, Review, ReviewFinding, academic_notes
from app.powerpoint.schema import DeckSpec, Source
from app.powerpoint.scope import Selection, page_limits, restrict_pages, select_evidence, used_locations
from tests.powerpoint_samples import draft


def sample():
    source = Source(id=uuid4(), title="Lecture", kind="material", locations=[f"Page {i}" for i in (1, 2, 4)])
    return Context(
        sources=[source],
        excerpts=[{"location": loc, "source_id": str(source.id), "text": "only " + loc} for loc in source.locations],
    )


def test_pages():
    assert page_limits("pages 12–30, 15 slides")[0] == set(range(12, 31))
    assert page_limits("pp. 1, 3-4 and 7 except page 4") == ({1, 3, 4, 7}, {4})
    assert page_limits("pages 8 through 12") == ({8, 9, 10, 11, 12}, set())
    context = sample()
    restrict_pages(context, "pages 1–4, skip page 2")
    assert context.sources[0].locations == ["Page 1", "Page 4"]
    assert "only Page 2" not in context.prompt("Page 2")
    assert "3" in context.warnings[0]
    for brief in ["pages 30–12", "page 3", "pages 1–3000", "page 0", "page 1 except page 1"]:
        with pytest.raises(InvalidInputError):
            restrict_pages(sample(), brief)


@pytest.mark.anyio
async def test_only_allowed_evidence_can_be_selected():
    context = sample()
    request = JobRequest(topic="Test", instructions="pages 2–4", objectives="Detect synonyms")
    restrict_pages(context, request.instructions)

    async def choose(*args, **kwargs):
        assert "only Page 1" not in kwargs["input"] and "Detect synonyms" in kwargs["input"]
        return Selection(relevant=[1, 1, 99, -1], missing=["power"])

    await select_evidence(None, None, request, context, {}, choose)
    assert [row["location"] for row in context.excerpts] == ["Page 4", "Page 2"]
    assert "power" in context.warnings[-1]
    await select_evidence(None, None, request.model_copy(update={"engine": "gamma"}), context, {}, None)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "message"),
    [
        (AIServiceError("ProfPilot's OpenAI account has run out of credit.", code="ai_quota"), "run out of credit"),
        (AIBusyError(), "busy"),
        (AIServiceError("The reply was unusable.", code="ai_invalid_output"), "smaller range"),
    ],
)
async def test_source_selection_keeps_what_the_ai_service_said(error, message):
    """An empty AI balance or a busy service is said as such; only a reply problem suggests a smaller range."""

    async def choose(*args, **kwargs):
        raise error

    with pytest.raises(AIServiceError) as raised:
        await select_evidence(None, None, JobRequest(topic="Test"), sample(), {}, choose)
    assert message in raised.value.message


def test_routing_and_prices(monkeypatch):
    monkeypatch.setattr(settings, "ppt_text_model", "gpt-6.3-astra")
    monkeypatch.setattr(settings, "reasoning_model", "gpt-6.1-sol")
    monkeypatch.setattr(settings, "ppt_operation_models", {"editing": "custom"})
    for operation in ["plan", "slide_generation", "full_generation"]:
        assert operation_model(operation) == "gpt-6.3-astra"
    for operation in ["academic_quality", "source_selection", "lookup"]:
        assert operation_model(operation) == "gpt-6.1-sol"
    assert operation_model("editing") == "custom"
    monkeypatch.setattr(settings, "ppt_pricing_json", '{"test":{"input":8,"output":40,"cached_input":0.4,"cache_write":10}}')
    assert (
        configured_cost("test", dict(input_tokens=1000, cached_input_tokens=100, cache_write_tokens=100, output_tokens=200))
        == 0.01544
    )


@pytest.mark.anyio
async def test_visual_review_keeps_all_slide_checks(monkeypatch):
    context = sample()
    deck = DeckSpec(title="Example", sources=context.sources)
    for i in range(7):
        d = draft(
            f"Slide {i}",
            table=[["score"], ["0.4"]],
            latex="1+1=2",
            citations=[dict(source_id=context.excerpts[0]["source_id"], location="Page 1")],
        )
        deck.slides.append(layout_slide(deck, d))
    seen = []

    async def review(*args, **kwargs):
        if kwargs["operation"] == "visual_quality":
            return Review(findings=[])
        rows = json.loads(kwargs["input"])
        assert "only Page 2" not in kwargs["input"] and "0.4" in kwargs["input"] and "1+1=2" in kwargs["input"]
        numbers = [row["number"] for row in rows]
        seen.extend(numbers)
        findings = (
            [ReviewFinding(slide_number=2, element_id=None, issue="incorrect score", replacement_text=None)]
            if 2 in numbers
            else []
        )
        return AcademicReview(reviewed=numbers, findings=findings)

    async def fake_render(*args):
        return b"fake"

    monkeypatch.setattr(settings, "ppt_soffice", "soffice")
    monkeypatch.setattr(settings, "ppt_vision_model", "vision")
    monkeypatch.setattr(quality, "render_pdf", fake_render)
    monkeypatch.setattr(quality, "render_powerpoint", fake_render)
    monkeypatch.setattr(quality, "sampled_pages", lambda _: [(1, b"image")])
    monkeypatch.setattr(quality, "ask", review)
    _, warnings, _ = await quality.review_quality(None, None, deck, {}, context, enabled=True)
    assert sorted(seen) == list(range(1, 8))
    assert warnings == ["Slide 2: incorrect score"]
    assert used_locations(deck) == ["Cited in Lecture: Page 1"]
    deck.slides[0].citations = []
    assert "no citation" in (await academic_notes(None, None, deck, context))[0]


def test_generated_cover_and_ambiguous_quiz():
    cover = draft("Test", layout="title", table=[["a"], ["b"]], image_prompt="decorate")
    result = sanitize_draft(DeckSpec(title="Lecture"), cover, Context(), True, "")
    assert not result.table and not result.image_prompt
    assert quiz_parts(draft("Quiz", layout="exercise", points=["a) A", "a) B"], answer="a")) is None
    # Twelve planned slides unless the request names a count; the lecture length does not double the deck.
    assert JobRequest(topic="A", duration=50).slide_count == 12
    assert JobRequest(topic="A", duration=120).slide_count == 12
    assert JobRequest(topic="A", paired_visuals=True).slide_count == 12
    assert JobRequest(topic="Pages 8–12, 15 slides").slide_count == 15
    assert JobRequest(topic="A", duration=50, slide_count=9).slide_count == 9


@pytest.mark.anyio
@pytest.mark.parametrize(
    "answer,limit,warning", [("", 100, "no clear answer"), ("b", 1, "no answer slide, to stay within 1 slides")]
)
async def test_an_unclear_or_unfitting_quick_check_keeps_the_deck(db_a, ai, monkeypatch, answer, limit, warning):
    """No reveal is published for them, but the lecture is kept and the professor is told which slide to fix."""
    monkeypatch.setattr(settings, "ppt_max_slides", limit)

    async def write(*args):
        return Batch(slides=[draft("Quiz", layout="exercise", points=["Which?", "a) Up", "b) Down"], answer=answer)])

    async def update(**kwargs):
        pass

    monkeypatch.setattr(jobs, "write_batch", write)
    outline = Outline(objectives=["Choose"], items=[OutlineItem(title="Quiz", objective="Choose", layout="exercise")])
    deck = DeckSpec(title="Test")
    _, warnings = await PresentationJobs()._draft(
        db_a, ai, deck, JobRequest(topic="Q", slide_count=1), {"outline": outline.model_dump()}, update
    )
    assert len(deck.slides) == 1
    assert any(warning in message and message.startswith("Slide 1:") for message in warnings), warnings


def test_actual_visual_sample_includes_plain_pages():
    import io

    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(7):
        writer.add_blank_page(320, 180)
    buf = io.BytesIO()
    writer.write(buf)
    samples = quality.sampled_pages(buf.getvalue())
    assert [i for i, _ in samples] == [1, 4, 7]
    assert all(data.startswith(b"\xff\xd8") for _, data in samples)


def test_case_cover_includes_the_specimen_and_question():
    from app.powerpoint.schema import Image, Text
    from app.powerpoint.validation import inspect_deck

    deck = DeckSpec(title="Classification")
    image_id = uuid4()
    case = draft("Classification", layout="title", focus="70%", points=["Pack this pear?"])
    deck.slides = [layout_slide(deck, case, image_id=image_id)]
    items = deck.slides[0].elements
    assert [obj.asset_id for obj in items if isinstance(obj, Image)] == [image_id]
    text = "\n".join(obj.text for obj in items if isinstance(obj, Text))
    assert "70%" in text and "Pack this pear?" in text
    # The cover keeps the AUB template: the accent background with the title in white, not a separate design.
    assert deck.slides[0].background == deck.theme.accent and items[0].text == "Classification"
    assert not inspect_deck(deck)


def test_sigmoid_exercise_shows_the_reason_only_on_reveal():
    from app.powerpoint.schema import Chart, Shape, Text
    from app.powerpoint.validation import inspect_deck

    deck = DeckSpec(title="Classification")
    question = draft(
        "Where does class 1 begin?",
        layout="exercise",
        plot="sigmoid",
        points=["Pick the first score at p ≥ 0.5", "a) z = −1", "b) z = 0", "c) z = 1"],
        answer="b",
        explanation="At z = 0 the probability equals 0.5.",
    )
    for reveal in (False, True):
        slide = layout_slide(deck, question, reveal=reveal)
        deck.slides.append(slide)
        (graph,) = [item for item in slide.elements if isinstance(item, Chart)]
        assert graph.chart == "line"
        assert graph.series[0].values[graph.categories.index("0")] == 0.5
        body = " ".join(item.text for item in slide.elements if isinstance(item, Text | Shape))
        assert ("✓" in body) == reveal
        assert (question.explanation in body) == reveal
        # AUB template: the title on the accent band, the chart above the options and never beside them.
        assert slide.elements[0].style.fill == deck.theme.accent and slide.background is None
        options = [item for item in slide.elements if isinstance(item, Shape) and item.text]
        assert len(options) == 3 and graph.y + graph.height <= min(option.y for option in options)
    assert [o.y for o in deck.slides[0].elements if isinstance(o, Shape)] == [
        o.y for o in deck.slides[1].elements if isinstance(o, Shape)
    ]
    assert not inspect_deck(deck)


@pytest.mark.anyio
async def test_cutoff_export_combines_two_native_plots_and_rejects_variable_cutoff():
    import io
    import zipfile

    from app.powerpoint.render import render_powerpoint
    from app.powerpoint.schema import Chart

    deck = DeckSpec(title="Classification")
    case = draft(
        "Two qualify",
        layout="example",
        plot="threshold",
        categories=list("ABC"),
        series=[{"name": "p", "values": [0.2, 0.5, 0.9]}, {"name": "cutoff", "values": [0.5] * 3}],
        focus="0.50",
        points=["Equality counts."],
    )
    deck.slides = [layout_slide(deck, case)]
    (graph,) = [item for item in deck.slides[0].elements if isinstance(item, Chart)]
    assert graph.chart == "threshold"
    with zipfile.ZipFile(io.BytesIO(await render_powerpoint(deck, {}))) as archive:
        chart = archive.read("ppt/charts/chart1.xml")
        assert b"<c:barChart>" in chart and b"<c:lineChart>" in chart
        assert any(path.endswith(".xlsx") for path in archive.namelist())
    case.series[1].values[0] = 0.3
    with pytest.raises(ValueError, match="constant cutoff"):
        layout_slide(deck, case)


def test_relevant_cover_needs_no_invented_focus_and_example_can_use_a_distinct_photo():
    from app.powerpoint.schema import Image
    from app.powerpoint.validation import inspect_deck

    context = sample()
    deck = DeckSpec(title="Classification", sources=context.sources)
    topic = draft(
        "Classification",
        layout="title",
        points=["Which class?"],
        citations=[dict(source_id=str(deck.sources[0].id), location="Page 1")],
        image_prompt="Groups of zeros and ones",
    )
    clean = sanitize_draft(deck, topic, context, True, "Classification")
    assert clean.image_prompt and not clean.focus
    assert not sanitize_draft(deck, topic, context, False, "Classification").image_prompt
    example = draft("A measurement", layout="example", focus="70%", points=["What does this probability mean?"])
    cover_id, sample_id = uuid4(), uuid4()
    deck.slides = [layout_slide(deck, clean, image_id=cover_id), layout_slide(deck, example, image_id=sample_id)]
    assert [e.asset_id for s in deck.slides for e in s.elements if isinstance(e, Image)] == [cover_id, sample_id]
    # The example keeps the template's title band and header; the photo sits in the content area.
    assert deck.slides[1].elements[0].style.fill == deck.theme.accent and deck.slides[1].background is None
    assert not inspect_deck(deck)


@pytest.mark.anyio
async def test_previews_use_the_actual_equation_even_after_a_chart():
    import io
    import zipfile

    from PIL import Image

    from app.powerpoint.render import render_powerpoint

    deck = DeckSpec(title="Classification")
    deck.slides = [
        layout_slide(deck, draft("A curve", plot="sigmoid", latex="p=x", points=["Read the graph."])),
        layout_slide(deck, draft("A formula", layout="example", latex=r"p=\frac{1}{1+e^{-z}}", points=["Compute p."])),
    ]
    with zipfile.ZipFile(io.BytesIO(await render_powerpoint(deck, {}))) as archive:
        pictures = [archive.read(path) for path in archive.namelist() if path.endswith(".png")]
        assert len(set(pictures)) == 2
        assert len([s for s in archive.namelist() if s.endswith(".svg")]) == 2
        for data in pictures:
            with Image.open(io.BytesIO(data)) as picture:
                assert picture.width > 300
                assert picture.getchannel("A").getextrema() == (0, 255)
