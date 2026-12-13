"""The built-in slide preview, layout-only visual fixes with revert, and figures reused from lecture PDFs."""

import io
import json
from uuid import uuid4

import pytest
from PIL import Image as PILImage
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdf_canvas

from app.powerpoint import jobs, quality
from app.powerpoint.ai import check_drafts, sanitize_draft
from app.powerpoint.context import Context, pdf_figures
from app.powerpoint.figures import find_figures
from app.powerpoint.jobs import PresentationJobs
from app.powerpoint.layouts import layout_slide
from app.powerpoint.preview import Canvas, mathtext_lines, overflows, render_slides
from app.powerpoint.quality import LayoutFinding, LayoutReview, fix, tidy, visual_review
from app.powerpoint.schema import DeckSpec, Slide, Source, Style, Text
from app.powerpoint.scope import restrict_pages
from app.powerpoint.validation import inspect_deck
from tests.powerpoint_samples import binary_search_trees, draft, neural_networks


def lecture_pdf() -> bytes:
    """Five Beamer-like pages: a header bar on each; a plot on the cover, a plot, a text block, a picture, nothing."""
    buffer = io.BytesIO()
    page = pdf_canvas.Canvas(buffer, pagesize=(454, 255))
    photo = PILImage.new("RGB", (400, 260), "white")
    for x in range(0, 400, 20):
        photo.paste((30 + x // 2, 90, 160), (x, 0, x + 10, 260))
    for number in range(1, 6):
        page.setFillColorRGB(0.1, 0.15, 0.3)
        page.rect(0, 230, 454, 25, fill=1, stroke=0)  # the template's header bar
        page.setFillColorRGB(0, 0, 0)
        page.drawString(10, 238, f"Slide {number}")
        if number in (1, 2):
            page.line(60, 40, 260, 40)
            page.line(60, 40, 60, 200)
            path = page.beginPath()
            path.moveTo(60, 190)
            for step in range(1, 8):
                path.lineTo(60 + step * 25, 190 - 140 * (1 - 0.6**step))
            page.drawPath(path)
            for step in range(8):
                page.circle(60 + step * 25, 190 - 140 * (1 - 0.6**step), 3, fill=1)
            page.drawString(150, 25, "K")
            page.drawString(30, 120, "WCSS")
        if number == 3:
            page.roundRect(20, 40, 414, 170, 6)
            page.roundRect(25, 180, 404, 25, 4, fill=0)
            words = "Clustering groups observations by similarity so that members of a group resemble each other"
            for line in range(6):
                page.drawString(30, 160 - line * 18, words)
        if number == 4:
            page.drawImage(ImageReader(photo), 100, 40, 250, 160)
        page.showPage()
    page.save()
    return buffer.getvalue()


def test_figures_are_the_lectures_own_plots_and_pictures():
    figures = find_figures(lecture_pdf())
    assert [(figure.page, figure.kind) for figure in figures] == [(2, "drawing"), (4, "picture")]
    plot = figures[0]
    # The crop keeps the axis labels and leaves out the header bar.
    assert plot.box[0] < 30 and plot.box[1] < 25 and plot.box[3] < 230
    assert PILImage.open(io.BytesIO(plot.png)).size == (plot.width, plot.height)
    assert find_figures(lecture_pdf(), pages={3, 4}) == figures[1:]


def test_figures_are_offered_with_their_page_and_cited_when_used():
    source = Source(id=uuid4(), title="Lecture 6.pdf", kind="material", locations=["Page 2", "Page 3", "Page 4"])
    context = Context(
        sources=[source],
        excerpts=[{"source_id": str(source.id), "location": loc, "text": "elbow WCSS " + loc} for loc in source.locations],
        figures=pdf_figures(source.id, lecture_pdf()),
    )
    assert [figure["location"] for figure in context.figures] == ["Page 2", "Page 4"]
    # Stable IDs, so a resumed job offers the same figures.
    assert [f["id"] for f in pdf_figures(source.id, lecture_pdf())] == [f["id"] for f in context.figures]
    offered = json.loads(context.prompt("elbow"))["source_figures"]
    assert {figure["location"] for figure in offered} == {"Page 2", "Page 4"} and "png" not in offered[0]
    plot = context.figures[0]["id"]
    deck = DeckSpec(title="Clustering", sources=context.sources)
    slide = draft("The elbow marks diminishing returns", points=["WCSS falls fast, then slowly."], image_asset=plot)
    assert check_drafts([slide], 1, deck, context, False, "elbow") == []
    kept = sanitize_draft(deck, slide, context, False, "elbow")
    assert kept.image_asset == plot and [(c.location) for c in kept.citations] == ["Page 2"]
    # A page range keeps only the figures on its pages.
    restrict_pages(context, "pages 3-4")
    assert [figure["location"] for figure in context.figures] == ["Page 4"]


@pytest.mark.anyio
async def test_a_figure_is_stored_once_when_a_slide_uses_it(monkeypatch):
    created = []

    async def create(db, name, kind, data, origin):
        created.append((name, kind, origin["location"]))
        return {"id": str(uuid4())}

    monkeypatch.setattr(jobs, "create_asset", create)
    source = Source(id=uuid4(), title="Lecture 6.pdf", kind="material", locations=["Page 2"])
    figure = {"id": str(uuid4()), "source_id": str(source.id), "location": "Page 2", "png": b"png"}
    context, checkpoint = Context(sources=[source], figures=[figure]), {}
    first = await PresentationJobs()._figure_asset(None, context, figure, checkpoint, [], 3)
    again = await PresentationJobs()._figure_asset(None, context, figure, checkpoint, [], 5)
    assert first == again and created == [("Lecture 6 - Page 2 figure.png", "image", "Page 2")]


def test_preview_renders_every_kind_of_object_and_measures_overflow():
    deck, images = neural_networks()
    renders = render_slides(deck, images, list(range(1, len(deck.slides) + 1)))
    assert len(renders) == len(deck.slides)
    assert all(PILImage.open(io.BytesIO(data)).size == (1280, 720) for _, data in renders)
    assert overflows(deck) == [] and not any("overflow" in issue["message"] for issue in inspect_deck(deck))
    slide = deck.slides[1]
    body = next(obj for obj in slide.elements if isinstance(obj, Text) and obj.bullets)
    body.text = "\n".join(["A long point that wraps across the whole column of the slide several times over"] * 9)
    measured = overflows(deck)
    assert [issue["element_id"] for issue in measured] == [str(body.id)]
    assert Canvas(deck).needed(body) > body.height
    # MathJax environments become rows that matplotlib can set.
    assert mathtext_lines(r"\begin{aligned}a&=1\\ b&=\text{two}\end{aligned}") == ["a=1", r"b=\mathrm{two}"]


def text_slide(deck, text, *, y=1.5, height=1.0, size=24.0, below=None):
    elements = [Text(x=0.7, y=y, width=6.0, height=height, text=text, style=Style(size=size))]
    if below is not None:
        elements.append(Text(x=0.7, y=below, width=6.0, height=0.6, text="Next", style=Style(size=24)))
    return Slide(title="Fit", elements=elements)


def test_tidy_grows_the_box_or_sets_smaller_type_but_never_changes_words():
    deck = DeckSpec(title="Tidy")
    long = "Clustering groups similar observations without labels. " * 4
    deck.slides = [
        text_slide(deck, long, height=0.5),  # room below: the box grows
        text_slide(deck, long, height=1.3, below=2.85),  # little room: smaller type
        text_slide(deck, long * 6, height=0.5, below=2.05),  # cannot fit at 14 pt: left for the professor
    ]
    tidied, notes = tidy(deck)
    grown, smaller, stuck = (slide.elements[0] for slide in tidied.slides)
    assert grown.style.size == 24 and grown.height > 0.5
    assert 14 <= smaller.style.size < 24 and smaller.y + smaller.height <= 2.86
    assert stuck == deck.slides[2].elements[0]
    assert [element.text for slide in tidied.slides for element in slide.elements[:1]] == [long, long, long * 6]
    assert notes == ["Slide 1: text was refitted to its box.", "Slide 2: text was refitted to its box."]
    assert overflows(tidied, {1, 2}) == []


def finding(slide, element=None, action="none", severity="major", **fields):
    values = dict(x=None, y=None, width=None, height=None, font_size=None, replacement_text=None)
    values.update(fields)
    return LayoutFinding(
        slide_number=slide,
        element_id=str(element.id) if element else None,
        issue="Crowded",
        severity=severity,
        action=action,
        **values,
    )


def test_fixes_change_layout_only_within_the_slide_and_readable_sizes():
    deck = DeckSpec(title="Fix")
    deck.slides = [text_slide(deck, "Short point", size=24)]
    slide = deck.slides[0]
    box = slide.elements[0]
    assert not fix(slide, finding(1, box, "resize", x=0.1, y=1, width=6, height=1), deck)  # past the margin
    assert not fix(slide, finding(1, box, "move", x=1, y=1, width=3, height=1), deck)  # a move keeps its size
    assert not fix(slide, finding(1, box, "font_size", font_size=10), deck)  # under 14 pt
    assert not fix(slide, finding(1, box, "shorten", replacement_text="A much longer replacement point"), deck)
    assert fix(slide, finding(1, box, "move", x=1.0, y=2.0), deck) and (box.x, box.y) == (1.0, 2.0)
    assert fix(slide, finding(1, box, "font_size", font_size=18), deck) and box.style.size == 18
    assert fix(slide, finding(1, box, "shorten", replacement_text="Short"), deck) and box.text == "Short"
    box.locked = True
    assert not fix(slide, finding(1, box, "move", x=2.0, y=2.0), deck)


@pytest.mark.anyio
async def test_visual_review_keeps_a_fix_only_when_the_slide_is_not_worse(monkeypatch):
    deck = binary_search_trees()
    first, second = deck.slides[1], deck.slides[2]
    first_box = next(obj for obj in first.elements if isinstance(obj, Text) and obj.bullets)
    second_box = next(obj for obj in second.elements if isinstance(obj, Text) and obj.bullets)
    asked = []

    async def review(db, ai, **kwargs):
        assert kwargs["operation"] == "visual_quality" and kwargs["input"][0]["content"][1]["detail"] == "high"
        numbers = json.loads(kwargs["input"][0]["content"][0]["text"].split("Their objects: ")[1])
        numbers = [item["slide"] for item in numbers]
        asked.append(numbers)
        if len(asked) == 1:
            return LayoutReview(
                findings=[
                    finding(2, first_box, "font_size", font_size=first_box.style.size - 2),
                    finding(3, second_box, "font_size", font_size=second_box.style.size - 2),
                ]
            )
        # Second look: slide 2 reads better, slide 3 now has two major problems.
        return LayoutReview(findings=[finding(3, second_box), finding(3, second_box)] if 3 in numbers else [])

    monkeypatch.setattr(quality, "ask", review)
    warnings = []
    reviewed = await visual_review(None, None, deck, {}, warnings)
    assert asked[0] == list(range(1, 7)) and asked[1:] == [[2, 3]]
    assert next(o for o in reviewed.slides[1].elements if o.id == first_box.id).style.size == first_box.style.size - 2
    assert reviewed.slides[2] == second
    assert warnings == ["Slide 2: the layout was adjusted after a visual review.", "Slide 3: Crowded"]


def test_figure_slide_layout_uses_the_figure_shape():
    deck = DeckSpec(title="Figures")
    image = uuid4()
    slide = layout_slide(deck, draft("The elbow marks diminishing returns", points=["WCSS falls fast."]), image_id=image)
    assert any(getattr(obj, "asset_id", None) == image for obj in slide.elements)
