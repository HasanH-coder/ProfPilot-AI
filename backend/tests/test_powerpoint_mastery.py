"""Role-aware layouts, narrative planning rules, graceful degradation, parallel batches and archived decks."""

import asyncio
import io
from uuid import uuid4

import pytest
from PIL import Image as PillowImage
from pptx import Presentation
from pptx.util import Inches

from app.core.config import settings
from app.powerpoint.ai import check_drafts, check_outline, lenient, sanitize_draft, text_art
from app.powerpoint.context import Context
from app.powerpoint.layouts import (
    Batch,
    DraftCitation,
    Outline,
    OutlineItem,
    blank_slide,
    content_elements,
    fit_size,
    is_chrome,
    layout_slide,
    quiz_parts,
    stack_heights,
    table_height,
    table_size,
    tint,
)
from app.powerpoint.schema import DeckSpec, Shape, Table, Text
from app.powerpoint.validation import inspect_deck
from tests.powerpoint_samples import draft


def deck_of(*drafts) -> DeckSpec:
    deck = DeckSpec(title="Evaluating models")
    deck.slides = [layout_slide(deck, item) for item in drafts]
    return DeckSpec.model_validate(deck.model_dump())


def test_roles_get_distinct_designs_without_layout_warnings():
    long_points = [f"Point {index}: " + "precision trades against recall when the threshold moves " * 4 for index in range(6)]
    deck = deck_of(
        draft("Evaluating Machine Learning Models", layout="title", points=["CMPS 262 · Lecture 5"]),
        draft("Part 2: Metrics", layout="section"),
        draft("Accuracy hides minority-class errors", points=["95% accuracy", "Zero positives found", "Use recall"]),
        draft("Long explanation", points=long_points),
        draft("Exercise: compute F1", layout="exercise", points=["TP=40, FP=10, FN=20.", "Compute precision and recall."]),
        draft("Summary", layout="summary", points=["Split before tuning.", "Cross-validate small data.", "Pick the metric."]),
    )
    cover, section, cards, dense, exercise, summary = deck.slides
    assert cover.background == deck.theme.accent and section.background == deck.theme.accent
    assert cover.elements[0].style.color == "#FFFFFF"
    assert [obj.shape for obj in cards.elements if isinstance(obj, Shape) and obj.text] == ["roundRect"] * 3
    assert all(obj.style.size <= deck.theme.body_size for obj in dense.elements if isinstance(obj, Text) and obj.bullets)
    assert next(obj for obj in dense.elements if isinstance(obj, Text) and obj.bullets).style.size < deck.theme.body_size
    assert any(isinstance(obj, Shape) and obj.allow_overlap for obj in exercise.elements)
    assert "KEY TAKEAWAYS" in [obj.text for obj in summary.elements if isinstance(obj, Text)]
    assert "CHECK YOUR UNDERSTANDING" in [obj.text for obj in exercise.elements if isinstance(obj, Text)]
    assert inspect_deck(deck) == []


def test_cards_are_optional_and_decorations_are_not_content():
    deck = DeckSpec(title="Paired")
    plain = layout_slide(deck, draft("Definition", points=["One", "Two"]), cards=False)
    assert [type(obj).__name__ for obj in content_elements(plain)] == ["Text"]
    assert content_elements(plain)[0].bullets
    # A hand-built slide starts with its title and the deck's header, nothing else.
    title, *header = blank_slide(deck).elements
    assert title.text == "Untitled slide" and header and all(map(is_chrome, header))
    assert tint("#000000", 0.5) == "#808080"


def test_slides_follow_the_aub_template():
    deck = DeckSpec(title="Evaluating models", course="CMPS 262")
    band = layout_slide(
        deck, draft("Accuracy hides minority-class errors", points=["95% accuracy"], table=[["a", "b"], ["1", "2"]])
    )
    panel = layout_slide(deck, draft("A decision boundary separates classes", points=["It is a line or surface."]))
    dense = layout_slide(deck, draft("Long explanation", points=["word " * 40] * 4))
    # The title is the first object and carries the accent band (or the left panel) as its own fill.
    for slide, width in ((band, 13.03), (panel, 3.75), (dense, 13.03)):
        title = slide.elements[0]
        assert title.text == slide.title and title.style.fill == deck.theme.accent and round(title.width, 2) == width
        assert title.style.color == "#FFFFFF" and not title.locked
    header = [obj.text for obj in band.elements if isinstance(obj, Text) and is_chrome(obj)]
    assert header == ["CMPS 262", "Evaluating models"]
    assert not any(map(is_chrome, content_elements(band)))
    table = next(obj for obj in band.elements if type(obj).__name__ == "Table")
    assert table.style.stroke == deck.theme.accent and table.style.align == "center"
    assert deck.theme.background == "#F8F8F8"
    divider = layout_slide(deck, draft("Classification metrics", layout="section"))
    assert divider.elements[0].style.align == "center" and len(divider.elements) == 1


def test_fit_size_shrinks_to_the_box_but_respects_the_floor():
    assert fit_size("Short", 5, 1, 24, 16) == 24
    assert 16 < fit_size("word " * 60, 5, 3, 24, 16) < 24
    assert fit_size("word " * 600, 2, 0.5, 24, 16) == 16


def test_tables_shrink_so_no_word_breaks_and_covers_frame_their_visuals():
    header = ["Round", "Fold 1: 100", "Fold 2: 100", "Fold 3: 100", "Validation accuracy"]
    # 17 pt broke "Validation" across two lines in a fifth of a 6.1-inch table; a 12 pt bold word fits.
    assert table_size([header], 6.10, 17) == 12
    assert table_size([["Model", "Score"]], 6.10, 17) == 17
    assert table_size([["Pneumonoultramicroscopicsilicovolcanoconiosis"] * 6], 6.10, 17) == 12
    deck = deck_of(
        draft("Evaluating models", layout="title", nodes=[{"id": "a", "label": "Data", "row": 0, "column": 0}]),
        draft("Cross-validation rotates the fold", points=["Each fold validates once."], table=[header, ["1"] * 5]),
        draft("Compute F1", layout="exercise", points=["TP=40, FP=10, FN=20.", "Compute F1."]),
    )
    cover, table_slide, exercise = deck.slides
    panel = next(obj for obj in cover.elements if isinstance(obj, Shape) and obj.style.fill == "#FFFFFF")
    diagram = next(obj for obj in cover.elements if type(obj).__name__ == "Diagram")
    assert panel.allow_overlap and panel.x < diagram.x and panel.x + panel.width > diagram.x + diagram.width
    assert next(obj for obj in table_slide.elements if type(obj).__name__ == "Table").style.size == 12
    panels = [obj.shape for obj in exercise.elements if isinstance(obj, Shape) and obj.allow_overlap and not is_chrome(obj)]
    assert panels == ["rect"]
    assert inspect_deck(deck) == []


@pytest.mark.anyio
@pytest.mark.parametrize("count, effort", [(10, "low"), (12, "low"), (20, "medium")])
async def test_short_decks_plan_faster_and_images_are_planned_when_allowed(monkeypatch, count, effort):
    from app.powerpoint import ai as module
    from app.powerpoint.layouts import GenerationRequest
    from app.powerpoint.schema import Preferences

    calls = []

    async def spy(db, ai_, **kwargs):
        calls.append(kwargs)
        return Outline(objectives=[], items=[])

    monkeypatch.setattr(module, "ask", spy)
    monkeypatch.setattr(settings, "ppt_enable_image_generation", True)
    for allow in (True, False):
        request = GenerationRequest(topic="Model evaluation", slide_count=count, allow_images=allow)
        await module.plan_lecture(None, None, DeckSpec(title="ML"), request, Preferences(), Context())
    with_images, without = calls
    assert with_images["effort"] == without["effort"] == effort
    assert module.PLAN_IMAGES in with_images["instructions"]
    assert module.PLAN_IMAGES not in without["instructions"]


def test_outline_rules_are_strict_first_and_hard_on_repair():
    outline = Outline(
        objectives=["Evaluate models"],
        items=[OutlineItem(title=f"Slide {index}", objective="o", layout="content") for index in range(8)],
    )
    strict = check_outline(outline, 8)
    assert "Give every slide a distinct one-sentence message." in strict
    assert "Start the lecture with a title slide." in strict
    assert "Include at least one worked example or exercise slide." in strict
    assert check_outline(outline, 8, strict=False) == []
    claims = Outline(
        objectives=["Evaluate models"],
        items=[
            OutlineItem(title="Evaluating Models", objective="o", layout="title", message="m0"),
            OutlineItem(title="Precision and Recall", objective="o", layout="example", message="m1"),
            OutlineItem(title="Accuracy misleads on imbalanced data", objective="o", layout="content", message="m2"),
            OutlineItem(title="Regression Metrics", objective="o", layout="content", message="m3"),
            OutlineItem(title="Key Takeaways", objective="o", layout="summary", message="m4"),
        ],
    )
    assert [issue for issue in check_outline(claims, 5) if "topic titles" in issue] == [
        "Slides 2, 4 have topic titles. State each slide's point as a short claim (\"Accuracy misleads on "
        'imbalanced data", not "Accuracy").'
    ]
    assert check_outline(claims, 5, strict=False) == []
    validate = lenient(lambda _: ["style problem"], lambda _: [])
    assert validate(outline) == ["style problem"]
    assert validate(outline) == []


def test_sanitize_keeps_the_slide_and_drops_only_invalid_parts():
    source = str(uuid4())
    context = Context(excerpts=[{"source_id": source, "location": "Page 3", "text": "Cross validation folds"}])
    broken = draft(
        "Cross-validation averages folds",
        points=["Train on k-1 folds"] * 9,
        categories=["Fold 1", "Fold 2"],
        series=[{"name": "Accuracy", "values": [0.9]}],
        image_prompt="A cake cut in five slices",
        citations=[
            DraftCitation(source_id=source, location="Page 3"),
            DraftCitation(source_id=source, location="Page 99"),
        ],
    )
    clean = sanitize_draft(DeckSpec(title="ML"), broken, context, False, "cross validation")
    assert clean.series == [] and clean.categories == []
    assert len(clean.points) == 7 and clean.image_prompt == ""
    assert [(item.location) for item in clean.citations] == ["Page 3"]


F1_TABLE = [
    ["Hypothetical teaching scenario", "Precision", "Recall", "F1"],
    ["Reliable positives; many missed cases", "0.90", "0.30", "0.45"],
    ["Many false alarms; few missed cases", "0.30", "0.90", "0.45"],
    ["Balanced precision and recall", "0.70", "0.70", "0.70"],
]


def test_wrapping_tables_get_the_room_they_need_and_cover_points_stay_subtitle():
    # From a generated deck: under an equation, this table's wrapped rows ran past the slide's bottom edge.
    deck = deck_of(
        draft(
            "F1 hides the error profile",
            points=["Equal F1 scores can conceal different missed-case rates."],
            latex=r"F_1 = \frac{2PR}{P+R}",
            table=F1_TABLE,
        ),
        draft("Evaluating models", layout="title", points=["CMPS 262"], secondary=["We will examine unseen data."]),
    )
    content, cover = deck.slides
    table = next(obj for obj in content.elements if type(obj).__name__ == "Table")
    equation = next(obj for obj in content.elements if type(obj).__name__ == "Equation")
    assert table.height >= table_height(F1_TABLE, table.width, table.style.size) - 1e-6
    # The table keeps the right column; the short formula moves under the points rather than squeezing it.
    assert table.y + table.height <= 6.95 and equation.x + equation.width <= table.x
    assert equation.height >= 1.0
    assert table_height([["a b c d e f g h i j k l m n o p"] * 4], 6.1, 14) > table_height([["a"] * 4], 6.1, 14)
    # A second point list on a cover joins the subtitle instead of filling an empty white panel.
    assert not [obj for obj in cover.elements if isinstance(obj, Shape) and obj.style.fill == "#FFFFFF"]
    assert "We will examine unseen data." in next(
        obj.text for obj in cover.elements if isinstance(obj, Text) and "CMPS" in obj.text
    )
    assert inspect_deck(deck) == []


def test_a_chart_drawn_in_characters_is_flagged_and_then_dropped():
    drawn = "Accuracy (%)   76   80   84\n          |-------|-------|\nA          [-----●-----]"
    chart = draft("Point estimates need uncertainty", points=["Report the interval."], code=drawn, language="text")
    program = draft(
        "Cross-validation in code",
        points=["Five folds."],
        code="# ----------------\nscores = cross_val_score(model, X, y, cv=5)\nbest = [x for x in scores]",
        language="python",
    )
    boxed = draft("Pipeline", points=["Steps."], code="┌────┐\n│ fit │\n└────┘", language="python")
    assert (text_art(chart), text_art(program), text_art(boxed)) == (True, False, True)
    context = Context()
    assert any("text characters" in issue for issue in check_drafts([chart], 1, DeckSpec(title="ML"), context, False, "q"))
    assert not check_drafts([program], 1, DeckSpec(title="ML"), context, False, "q")
    clean = sanitize_draft(DeckSpec(title="ML"), chart, context, False, "q")
    assert clean.code == "" and clean.points == ["Report the interval."]
    assert sanitize_draft(DeckSpec(title="ML"), program, context, False, "q").code == program.code


def test_tools_run_under_a_selector_event_loop_and_time_out(tmp_path):
    """uvicorn --reload on Windows runs a selector loop, where asyncio's subprocess API raises NotImplementedError."""
    import sys

    from app.core.errors import AppError
    from app.powerpoint.render import run_tool

    script = "import pathlib; pathlib.Path('done.txt').write_text('ok')"
    loop = asyncio.SelectorEventLoop()
    try:
        loop.run_until_complete(run_tool([sys.executable, "-c", script], directory=tmp_path, timeout=30))
        assert (tmp_path / "done.txt").read_text() == "ok"
        with pytest.raises(AppError, match="took too long"):
            loop.run_until_complete(run_tool([sys.executable, "-c", "import time; time.sleep(5)"], directory=tmp_path, timeout=1))
        with pytest.raises(AppError, match="could not process"):
            loop.run_until_complete(run_tool([sys.executable, "-c", "raise SystemExit(3)"], directory=tmp_path, timeout=30))
    finally:
        loop.close()


@pytest.mark.anyio
async def test_batches_are_written_in_parallel_and_saved_in_order(supabase, ai, monkeypatch):
    from app.powerpoint.jobs import JobRequest, PresentationJobs
    from app.powerpoint.store import JOBS, create_deck, get_deck

    active = peak = 0

    async def writer(db, ai_, deck, request, profile, context, outline, items, offset):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.05 * (3 - offset // 5))  # Later batches finish first.
        active -= 1
        return Batch(slides=[draft(item.title, points=[item.message]) for item in items])

    ai.on(
        "ppt_plan",
        lambda _: Outline(
            objectives=["Evaluate"],
            items=[
                OutlineItem(
                    title=f"Slide {index + 1} proves one idea",
                    objective="o",
                    layout="title" if index == 0 else "example" if index == 1 else "content",
                    message=f"Message {index + 1}",
                )
                for index in range(15)
            ],
        ),
    )
    monkeypatch.setattr("app.powerpoint.jobs.write_batch", writer)
    monkeypatch.setattr(settings, "ppt_batch_size", 5)
    db = supabase.connect(str(uuid4()))
    deck = await create_deck(db, DeckSpec(title="Models"))
    runner = PresentationJobs()
    job = await runner.start(db, ai, deck.id, JobRequest(topic="Models", slide_count=15, quality_check=False))
    await asyncio.wait_for(asyncio.gather(*runner.tasks.values()), timeout=90)
    assert (await db.select_one(JOBS, filters=[("id", "eq", job["id"])]))["status"] == "complete"
    assert peak == 3
    titles = [f"Slide {index + 1} proves one idea" for index in range(15)]
    assert [slide.title for slide in (await get_deck(db, deck.id)).slides] == titles


QUIZ = dict(
    layout="exercise",
    points=[
        "Which metric counts the cases a screening test misses?",
        "a) Precision",
        "b) Recall",
        "c) Accuracy",
    ],
    answer="b",
    notes="Recall's denominator includes the false negatives: the missed cases.",
)


def test_a_quick_check_is_laid_out_as_options_and_revealed_on_the_next_slide():
    question, options, correct = quiz_parts(draft("Screening check", **QUIZ))
    assert (question[:5], options, correct) == ("Which", ["Precision", "Recall", "Accuracy"], 1)
    assert quiz_parts(draft("Screening check", **QUIZ | {"answer": "Recall"}))[2] == 1
    assert quiz_parts(draft("Screening check", **QUIZ | {"answer": "d"})) is None
    assert quiz_parts(draft("Screening check", **QUIZ | {"layout": "content"})) is None

    deck = DeckSpec(title="Metrics")
    plain, shown = (layout_slide(deck, draft("Screening check", **QUIZ), reveal=reveal) for reveal in (False, True))
    rows = [[obj for obj in slide.elements if isinstance(obj, Shape) and obj.text] for slide in (plain, shown)]
    assert [row.text for row in rows[0]] == ["a)  Precision", "b)  Recall", "c)  Accuracy"]
    assert rows[1][1].text == "b)  Recall  ✓" and rows[1][1].style.bold
    assert not any(row.style.bold for row in rows[0]) and rows[1][0].style.fill == "#FFFFFF"
    kickers = [next(obj.text for obj in slide.elements if isinstance(obj, Text) and obj.y > 2) for slide in (plain, shown)]
    assert kickers == ["QUICK CHECK", "ANSWER"]
    deck.slides = [plain, shown]
    assert inspect_deck(DeckSpec.model_validate(deck.model_dump())) == []

    # An answer the slide cannot show is sent back for repair, then dropped so the slide stays a plain exercise.
    broken = draft("Screening check", **QUIZ | {"points": ["Explain recall in one sentence."]})
    context = Context()
    assert any("not a quick check" in issue for issue in check_drafts([broken], 1, deck, context, False, "q"))
    assert not check_drafts([draft("Screening check", **QUIZ)], 1, deck, context, False, "q")
    assert sanitize_draft(deck, broken, context, False, "q").answer == ""
    # Options with no answer would leave the question unrevealed, even when packed into one point.
    unanswered = draft("Screening check", **QUIZ | {"answer": ""})
    packed = draft("Screening check", **QUIZ | {"answer": "", "points": ["\n".join(QUIZ["points"])]})
    for item in (unanswered, packed):
        assert any("without an answer" in issue for issue in check_drafts([item], 1, deck, context, False, "q"))
    assert quiz_parts(draft("Screening check", **QUIZ | {"points": ["\n".join(QUIZ["points"])]}))[2] == 1

    # Test deck 4: the title asked the question and the points were all options. Option a) is not the question,
    # and the answer follows each option's own letter, so the reveal ticks the right one.
    titled = draft(
        "Quick check: Does overlap establish equality?",
        layout="exercise",
        points=["a) The models are equally accurate.", "b) A is better because 88 > 84.", "c) The gap needs a test."],
        answer="c",
    )
    question, options, correct = quiz_parts(titled)
    assert (question, options[correct]) == ("", "The gap needs a test.")
    shown = layout_slide(deck, titled, reveal=True)
    rows = [obj.text for obj in shown.elements if isinstance(obj, Shape) and obj.text]
    assert rows[0].startswith("a)  The models") and rows[2].endswith("✓")
    assert not any(isinstance(obj, Text) and obj.text.startswith("a)") for obj in shown.elements)

    # The evidence goes above the options at full width, centered, and the options share a two-column grid.
    rows = [["Model", "Accuracy", "Approximate 95% CI"], ["A", "88%", "[85.2%, 90.9%]"], ["B", "84%", "[80.8%, 87.2%]"]]
    evidence = titled.model_copy(update={"points": titled.points + ["d) The intervals hold 95% of predictions."]})
    for reveal in (False, True):
        slide = layout_slide(deck, evidence.model_copy(update={"table": rows}), reveal=reveal)
        table = next(obj for obj in slide.elements if isinstance(obj, Table))
        boxes = [obj for obj in slide.elements if isinstance(obj, Shape) and obj.text]
        assert all(box.y >= table.y + table.height for box in boxes)
        assert abs((table.x + table.width / 2) - (0.72 + 11.85 / 2)) < 0.01
        second = 0.72 + (11.85 - 0.22) / 2 + 0.22
        assert sorted({round(box.x, 3) for box in boxes}) == [0.72, round(second, 3)] and len({box.y for box in boxes}) == 2
        deck.slides = [slide]
        assert inspect_deck(DeckSpec.model_validate(deck.model_dump())) == []


def test_a_long_formula_moves_under_short_points_instead_of_shrinking_beside_a_table():
    latex = r"\begin{aligned}" + r" \\ ".join(f"x_{index} &= {index}" for index in range(6)) + r"\end{aligned}"
    rows = [["House", "Actual", "Predicted", "Absolute error", "Squared error"]] + [["1", "200", "190", "10", "100"]] * 5
    deck = deck_of(
        draft(
            "Regression metrics",
            layout="example",
            points=["MAE and RMSE use target units."],
            latex=latex,
            table=rows,
            secondary=["Hypothetical house prices in thousands of dollars."],
        )
    )
    slide = deck.slides[0]
    equation = next(obj for obj in slide.elements if type(obj).__name__ == "Equation")
    table = next(obj for obj in slide.elements if type(obj).__name__ == "Table")
    assert equation.x < 1 and equation.height >= 2.5 and table.x > 6
    assert inspect_deck(deck) == []
    # With no points to sit under, a formula and a table share the column by what each needs.
    assert stack_heights([("equation", 2.82), ("table", 2.0)], 4.0) == pytest.approx([2.0, 2.0])
    assert stack_heights([("table", 2.0), ("diagram", None)], 4.0) == pytest.approx([2.0, 2.0])
    assert stack_heights([("table", 5.0), ("diagram", None)], 4.0) == pytest.approx([3.0, 1.0])


@pytest.mark.anyio
async def test_a_generated_quick_check_is_followed_by_its_answer(supabase, ai, monkeypatch):
    from app.powerpoint.jobs import JobRequest, PresentationJobs
    from app.powerpoint.store import JOBS, create_deck, get_deck

    async def writer(db, ai_, deck, request, profile, context, outline, items, offset):
        return Batch(
            slides=[
                draft(item.title, **QUIZ) if offset + index == 3 else draft(item.title, points=[item.message])
                for index, item in enumerate(items)
            ]
        )

    ai.on(
        "ppt_plan",
        lambda _: Outline(
            objectives=["Evaluate"],
            items=[
                OutlineItem(
                    title=f"Slide {index + 1} proves one idea",
                    objective="o",
                    layout="title" if index == 0 else "exercise" if index == 3 else "content",
                    message=f"Message {index + 1}",
                )
                for index in range(6)
            ],
        ),
    )
    monkeypatch.setattr("app.powerpoint.jobs.write_batch", writer)
    monkeypatch.setattr(settings, "ppt_batch_size", 2)
    db = supabase.connect(str(uuid4()))
    deck = await create_deck(db, DeckSpec(title="Models"))
    runner = PresentationJobs()
    job = await runner.start(db, ai, deck.id, JobRequest(topic="Models", slide_count=6, quality_check=False))
    await asyncio.wait_for(asyncio.gather(*runner.tasks.values()), timeout=90)
    row = await db.select_one(JOBS, filters=[("id", "eq", job["id"])])
    assert row["status"] == "complete", row
    titles = [slide.title for slide in (await get_deck(db, deck.id)).slides]
    assert titles[3] == titles[4] == "Slide 4 proves one idea" and len(titles) == 7


@pytest.mark.anyio
async def test_gamma_export_preserves_native_layout_and_repairs_older_deck_without_generation(supabase):
    from app.powerpoint.api import export_bytes
    from app.powerpoint.assets import create_asset
    from app.powerpoint.imports import read_objects
    from app.powerpoint.schema import Slide, Source
    from app.powerpoint.store import JOBS, create_deck

    native = Presentation()
    native.slide_width, native.slide_height = Inches(13.333), Inches(7.5)
    good = native.slides.add_slide(native.slide_layouts[6])
    good.shapes.add_textbox(Inches(1.5), Inches(1), Inches(8), Inches(1)).text = "Scaling"
    good.shapes.add_textbox(Inches(1.5), Inches(2), Inches(8), Inches(1)).text = "Add capacity when demand rises."
    bad = native.slides.add_slide(native.slide_layouts[6])
    bad.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text = "Recovery exercise"
    picture = io.BytesIO()
    PillowImage.new("RGB", (450, 240), "#ddddff").save(picture, format="PNG")
    bad.shapes.add_picture(picture, Inches(1), Inches(2), Inches(6), Inches(3))
    bad.shapes.add_textbox(Inches(1.2), Inches(2.2), Inches(5), Inches(1)).text = "Gamma rewrote the timing."
    stream = io.BytesIO()
    native.save(stream)

    db = supabase.connect(str(uuid4()))
    original = await create_asset(db, "Lecture (Gamma).pptx", "style", stream.getvalue(), {"provider": "gamma"})
    parsed, _, _ = read_objects(stream.getvalue(), original["name"], original["id"])
    deck = await create_deck(
        db,
        DeckSpec(
            title="Lecture",
            revision=1,
            width=parsed.width,
            height=parsed.height,
            sources=[Source(id=original["id"], kind="style", title=original["name"])],
            slides=[
                Slide(
                    title="Scaling",
                    notes="Preserve the authored notes.",
                    elements=[
                        Text(x=1, y=1, width=10, height=1, text="Scaling\nAdd capacity when demand rises."),
                    ],
                ),
                Slide(
                    title="Recovery exercise",
                    elements=[
                        Text(x=1, y=1, width=10, height=3, text="Recovery exercise\nIncident | Switchover\nA | 4 minutes"),
                    ],
                ),
            ],
        ),
        kind="generation",
    )
    await db.insert(
        JOBS,
        {
            "professor_id": db.professor_id,
            "presentation_id": str(deck.id),
            "status": "complete",
            "base_revision": 0,
            "request": {"engine": "gamma"},
        },
    )
    _, exported = await export_bytes(db, deck.id)
    output = Presentation(io.BytesIO(exported))
    assert output.slides[0].shapes[0].left == Inches(1.5)
    assert "Preserve the authored notes." in output.slides[0].notes_slide.notes_text_frame.text
    assert not any(shape.shape_type.name == "PICTURE" for shape in output.slides[1].shapes)
    table = next(shape.table for shape in output.slides[1].shapes if shape.has_table)
    assert table.cell(1, 1).text == "4 minutes"
    assert "Gamma rewrote" not in " ".join(shape.text for shape in output.slides[1].shapes if shape.has_text_frame)
    assert (await export_bytes(db, deck.id))[1] == exported


@pytest.mark.anyio
async def test_native_architecture_export_keeps_boundaries_icons_and_numbered_control_flows():
    from zipfile import ZipFile

    from app.powerpoint.preview import diagram_geometry, diagram_zones
    from app.powerpoint.render import render_powerpoint
    from app.powerpoint.schema import Diagram

    deck = deck_of(
        draft(
            "A scaling controller adds an instance",
            points=["The load balancer routes to healthy instances."],
            nodes=[
                {"id": "client", "label": "Client laptop", "column": 0, "row": 0, "kind": "client"},
                {
                    "id": "balancer",
                    "label": "Load balancer",
                    "column": 1,
                    "row": 0,
                    "kind": "network",
                    "groups": ["Cloud environment"],
                },
                {
                    "id": "instance",
                    "label": "New instance",
                    "column": 2,
                    "row": 0,
                    "kind": "server",
                    "groups": ["Cloud environment", "Scaling group"],
                },
                {
                    "id": "controller",
                    "label": "Scaling controller",
                    "column": 1,
                    "row": 1,
                    "kind": "service",
                    "groups": ["Cloud environment"],
                },
            ],
            edges=[
                {"source": "client", "target": "balancer", "label": "Sends request", "step": 1},
                {"source": "controller", "target": "instance", "label": "Starts instance", "flow": "control", "step": 2},
            ],
        )
    )
    diagram = next(obj for obj in deck.slides[0].elements if isinstance(obj, Diagram))
    assert diagram.width > deck.width * 0.8
    boxes, _, labels = diagram_geometry(diagram)
    assert min(box["size"] for box in boxes) >= 13
    assert {zone["title"]["text"] for zone in diagram_zones(boxes, diagram.width, diagram.height)} == {
        "Cloud environment",
        "Scaling group",
    }
    assert any(label["text"] == "2. Starts instance" for label in labels)
    with ZipFile(io.BytesIO(await render_powerpoint(deck, {}))) as package:
        slide = package.read("ppt/slides/slide1.xml").decode()
    assert slide.count("<p:cxnSp>") == 2
    assert 'prstDash val="dash"' in slide
    assert "Cloud environment" in slide and "Scaling group" in slide
    assert "2. Starts instance" in slide
