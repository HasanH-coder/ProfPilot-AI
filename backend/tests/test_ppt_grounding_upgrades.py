"""Per-batch evidence retrieval, shared plan commitments, and verified corrections from the academic review."""

import json
from uuid import uuid4

import pytest

from app.powerpoint import ai as ppt_ai
from app.powerpoint import quality
from app.powerpoint.context import Context, named_locations
from app.powerpoint.jobs import JobRequest
from app.powerpoint.layouts import Batch, Outline, OutlineItem, layout_slide
from app.powerpoint.quality import AcademicReview, ReviewFinding, academic_review
from app.powerpoint.schema import DeckSpec, Preferences, Source, Text
from tests.powerpoint_samples import draft

FILLER = "This lecture uses data and models with many examples of results and methods for students. "


def lecture_context(pages: dict[int, str]) -> Context:
    source = Source(id=uuid4(), title="Lecture 6", kind="material", locations=[f"Page {n}" for n in pages])
    return Context(
        sources=[source],
        excerpts=[{"source_id": str(source.id), "location": f"Page {n}", "text": text} for n, text in pages.items()],
    )


def test_distinctive_terms_outrank_long_pages_of_common_words():
    context = lecture_context(
        {
            1: FILLER * 40 + "clustering clustering",
            2: "The silhouette score compares cohesion with separation for each point in a cluster.",
            3: FILLER * 40,
        }
    )
    ranked = context.ranked("Silhouette score: how well separated are the clusters? Show the method on data.")
    assert ranked[0]["location"] == "Page 2"


def test_a_batch_retrieves_for_its_own_slides():
    request = "Use a comparison table, formulas with their variables, two quick checks and key takeaways."
    context = lecture_context(
        {
            1: "Regression table: formulas, variables, comparison and key takeaways with quick checks.",
            2: "Agglomerative clustering merges the closest clusters; cut the dendrogram to choose clusters.",
            3: "Naive Bayes table of variables, formulas and a comparison of priors.",
        }
    )
    assert context.ranked(request + " Cutting the dendrogram chooses the clusters")[0]["location"] == "Page 1"
    assert context.ranked(request, "Cutting the dendrogram chooses the clusters")[0]["location"] == "Page 2"


def test_short_acronyms_count():
    context = lecture_context({1: FILLER * 3, 2: "PCA projects the data onto directions of largest variance."})
    assert context.ranked("Apply PCA before k-means")[0]["location"] == "Page 2"


def test_pages_named_in_a_brief_come_first_and_fit_the_budget():
    pages = {n: f"Page text {n} " + "word " * 2000 for n in range(1, 13)}
    pages[11] = "Agglomerative merging and the dendrogram cut. " + "word " * 2000
    context = lecture_context(pages)
    assert named_locations("draw on Pages 11–12 and p. 3") == [("page", 11, 12), ("page", 3, 3)]
    chosen = json.loads(context.prompt("Hierarchical clustering, see Pages 11–12"))["selected_source_excerpts"]
    assert {row["location"] for row in chosen[:2]} == {"Page 11", "Page 12"}
    assert len(chosen) < len(pages)  # The budget is binding, so ranking decides what the writer sees.
    # Nothing is reordered for an empty query: the selection order stands.
    assert [row["location"] for row in context.ranked("")] == [f"Page {n}" for n in range(1, 13)]


@pytest.mark.anyio
async def test_writers_share_the_plans_notation_and_running_example(monkeypatch):
    seen = {}

    async def fake_ask(db, ai, **kwargs):
        seen["input"] = kwargs["input"]
        return Batch(slides=[draft("k-means assigns each point to its nearest centroid", citations=[])])

    async def no_images(db, context):
        return []

    monkeypatch.setattr(ppt_ai, "ask", fake_ask)
    monkeypatch.setattr(ppt_ai, "source_images", no_images)
    outline = Outline(
        objectives=["Run k-means by hand"],
        items=[OutlineItem(title="k-means assigns each point to its nearest centroid", objective="o", layout="example")],
        notation=["k: number of clusters", "μ_j: centroid of cluster j"],
        running_example="Points A(1,1), B(1,2), C(5,4), D(6,5); k = 2; start μ_1 = A, μ_2 = C",
    )
    await ppt_ai.write_batch(
        None,
        None,
        DeckSpec(title="Clustering"),
        JobRequest(topic="Clustering"),
        Preferences(),
        Context(),
        outline,
        outline.items,
        0,
    )
    assert "μ_j: centroid of cluster j" in seen["input"]
    assert "A(1,1), B(1,2), C(5,4), D(6,5)" in seen["input"]
    # Plans saved before these fields existed still load.
    assert Outline.model_validate({"objectives": ["o"], "items": []}).notation == []


def cited_deck(context: Context) -> DeckSpec:
    deck = DeckSpec(title="Clustering", sources=context.sources)
    cite = [{"source_id": context.excerpts[0]["source_id"], "location": "Page 1"}]
    deck.slides.append(
        layout_slide(
            deck, draft("k-means needs k fixed in advance", points=["k-means needs k = 3 chosen before running"], citations=cite)
        )
    )
    deck.slides.append(
        layout_slide(deck, draft("Inertia falls as k grows", points=["Inertia never increases with k"], citations=cite))
    )
    return deck


def body(slide):
    return next(obj for obj in slide.elements[1:] if isinstance(obj, Text) and not obj.locked)


def reviewer(first_findings, second_findings=()):
    calls = []

    async def fake_ask(db, ai, **kwargs):
        rows = json.loads(kwargs["input"])
        calls.append([row["number"] for row in rows])
        numbers = [row["number"] for row in rows]
        findings = first_findings(rows) if len(calls) == 1 else [f for f in second_findings if f.slide_number in numbers]
        return AcademicReview(reviewed=numbers, findings=findings)

    return fake_ask, calls


@pytest.mark.anyio
async def test_a_verified_correction_replaces_the_wrong_text(monkeypatch):
    context = lecture_context({1: "k-means requires the number of clusters k to be chosen before running."})
    deck = cited_deck(context)

    def findings(rows):
        element = next(obj for obj in rows[0]["content"][1:] if obj.get("text"))
        return [
            ReviewFinding(
                slide_number=1,
                element_id=element["id"],
                issue="The source fixes no value of k.",
                replacement_text="k-means needs k chosen before running",
            )
        ]

    fake, calls = reviewer(findings)
    monkeypatch.setattr(quality, "ask", fake)
    revised, warnings = await academic_review(None, None, deck, context)
    assert body(revised.slides[0]).text == "k-means needs k chosen before running"
    assert body(deck.slides[0]).text == "k-means needs k = 3 chosen before running"  # The input deck is untouched.
    assert calls == [[1, 2], [1]]  # Only the corrected slide is checked again.
    assert warnings == ["Slide 1: corrected from the cited source. The review found: The source fixes no value of k."]


@pytest.mark.anyio
async def test_a_correction_the_recheck_doubts_is_rolled_back(monkeypatch):
    context = lecture_context({1: "Source text."})
    deck = cited_deck(context)

    def findings(rows):
        element = next(obj for obj in rows[1]["content"][1:] if obj.get("text"))
        return [ReviewFinding(slide_number=2, element_id=element["id"], issue="Wrong claim.", replacement_text="Inertia rises")]

    still_wrong = [ReviewFinding(slide_number=2, element_id=None, issue="Still wrong.", replacement_text=None)]
    fake, _ = reviewer(findings, still_wrong)
    monkeypatch.setattr(quality, "ask", fake)
    revised, warnings = await academic_review(None, None, deck, context)
    assert revised is deck
    assert warnings == ["Slide 2: Wrong claim."]


@pytest.mark.anyio
async def test_unsafe_corrections_stay_warnings(monkeypatch):
    context = lecture_context({1: "Source text."})
    deck = cited_deck(context)
    title_id = str(deck.slides[0].elements[0].id)

    def findings(rows):
        element = next(obj for obj in rows[1]["content"][1:] if obj.get("text"))
        return [
            # Titles are never rewritten.
            ReviewFinding(slide_number=1, element_id=title_id, issue="Title overstates.", replacement_text="k-means"),
            # Far longer than the text it replaces: it would overflow its box.
            ReviewFinding(slide_number=2, element_id=element["id"], issue="Incomplete.", replacement_text="x" * 400),
        ]

    fake, calls = reviewer(findings)
    monkeypatch.setattr(quality, "ask", fake)
    revised, warnings = await academic_review(None, None, deck, context)
    assert revised is deck and len(calls) == 1
    assert warnings == ["Slide 1: Title overstates.", "Slide 2: Incomplete."]


@pytest.mark.anyio
async def test_notes_can_be_corrected_and_quiz_questions_are_checked_once(monkeypatch):
    context = lecture_context({1: "Source text."})
    deck = DeckSpec(title="Quiz", sources=context.sources)
    cite = [{"source_id": context.excerpts[0]["source_id"], "location": "Page 1"}]
    quiz = draft("Which k?", layout="exercise", points=["Pick k", "a) 2", "b) 3"], answer="b", citations=cite, notes="Say k=5.")
    deck.slides += [layout_slide(deck, quiz), layout_slide(deck, quiz, reveal=True)]
    deck.slides.append(
        layout_slide(deck, draft("Elbow method picks k", points=["Look for the bend"], notes="Use k=9", citations=cite))
    )

    def findings(rows):
        return [
            ReviewFinding(slide_number=3, element_id="notes", issue="The notes misstate k.", replacement_text="Use the bend.")
        ]

    fake, calls = reviewer(findings)
    monkeypatch.setattr(quality, "ask", fake)
    revised, warnings = await academic_review(None, None, deck, context)
    assert calls[0] == [2, 3]  # The question is reviewed through its reveal, which marks the answer.
    assert revised.slides[2].notes == "Use the bend."
    assert warnings == ["Slide 3: corrected from the cited source. The review found: The notes misstate k."]
