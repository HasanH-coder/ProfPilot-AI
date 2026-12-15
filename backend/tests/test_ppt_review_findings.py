"""Fixes from generating a product review deck with the PowerPoint agent itself: a slide's central value is set as a
callout, short lines under a visual are a caption, diagrams get room, footnote-like edge labels are dropped, and the
visual review may enlarge text it finds too small."""

from app.powerpoint.ai import sanitize_draft
from app.powerpoint.context import Context
from app.powerpoint.layouts import layout_slide
from app.powerpoint.preview import diagram_geometry
from app.powerpoint.quality import LayoutFinding, fix
from app.powerpoint.schema import Chart, DeckSpec, Diagram, DiagramEdge, DiagramNode, Slide, Style, Text
from app.powerpoint.validation import inspect_deck
from tests.powerpoint_samples import draft

COST = dict(categories=["Before", "After"], series=[{"name": "Cost of 4 requests (US dollars)", "values": [0.175, 0.05]}])


def texts(slide):
    return [obj for obj in slide.elements if isinstance(obj, Text) and not obj.locked]


def test_a_central_value_is_a_callout_above_its_points_not_a_bullet():
    deck = DeckSpec(title="Review")
    case = draft("Shared prompts cut cost by 71%", focus="−71%", points=["Cost fell from $0.175 to $0.050."], **COST)
    slide = layout_slide(deck, case)
    deck.slides = [slide]
    callout = next(obj for obj in texts(slide) if obj.text == "−71%")
    body = next(obj for obj in texts(slide) if obj.bullets)
    assert callout.style.bold and callout.style.color == deck.theme.accent and callout.style.size >= 24
    assert "−71%" not in body.text and callout.y + callout.height <= body.y
    assert not inspect_deck(deck)
    # Card slides have no room above their text: there the value stays a point, as before.
    cards = layout_slide(deck, draft("Two results", focus="7 of 13", points=["Slides refitted.", "No words changed."]))
    assert any("7 of 13" in obj.text for obj in cards.elements if hasattr(obj, "text"))


def middle(obj):
    return obj.y + obj.height / 2


def test_short_content_sits_in_the_middle_of_the_slide_not_under_the_title():
    from app.powerpoint.schema import Shape, Table

    deck = DeckSpec(title="Review")
    # Two short points beside a chart: level with the chart's middle, not at its top.
    beside = layout_slide(deck, draft("Similarity rose", points=["Test 1: 7.0", "Test 3: 8.5"], **COST))
    chart = next(obj for obj in beside.elements if isinstance(obj, Chart))
    body = next(obj for obj in texts(beside) if obj.bullets)
    assert abs(middle(body) - middle(chart)) < 0.35 and body.y > chart.y + 1
    # With a callout, the value and its points move down together.
    stat = layout_slide(deck, draft("Cost fell", focus="71%", points=["From $0.175 to $0.050."], **COST))
    callout = next(obj for obj in texts(stat) if obj.text == "71%")
    points = next(obj for obj in texts(stat) if obj.bullets)
    assert callout.y > 2.6 and points.y >= callout.y + callout.height
    # Cards, and a table on its own, are centred in the content area too.
    cards = layout_slide(deck, draft("Three gaps", points=["Course fit", "Correct keys", "Ready files"]))
    boxes = [obj for obj in cards.elements if isinstance(obj, Shape) and obj.text]
    assert abs(middle(boxes[0]) - (2.35 + 6.95) / 2) < 0.1
    table = layout_slide(deck, draft("Roadmap", table=[["Now", "Next"], ["Live run", "Golden set"]], points=[]))
    grid = next(obj for obj in table.elements if isinstance(obj, Table))
    assert abs(middle(grid) - (2.35 + 6.95) / 2) < 0.1
    # Two columns of points share one top line in the middle.
    columns = layout_slide(
        deck, draft("In short", layout="columns", points=["Reuse files", "Check keys"], secondary=["Next: research"])
    )
    left, right = (obj for obj in texts(columns) if obj.bullets)
    assert abs(left.y - right.y) < 0.01 and left.y > 3
    deck.slides = [beside, stat, cards, table, columns]
    assert not inspect_deck(deck)


def test_short_lines_under_a_chart_are_a_caption_not_points():
    deck = DeckSpec(title="Review")
    case = draft("Figures per lecture", points=["38 of 40 figures are drawn."], secondary=["Source: CMPS 262 PDFs"], **COST)
    slide = layout_slide(deck, case)
    chart = next(obj for obj in slide.elements if isinstance(obj, Chart))
    caption = next(obj for obj in texts(slide) if obj.text == "Source: CMPS 262 PDFs")
    assert not caption.bullets and caption.y >= chart.y + chart.height and caption.style.size <= 16
    assert chart.style.size == 14  # axis labels at the deck's smallest readable size
    # Without another visual, secondary is still a second list of points.
    columns = layout_slide(deck, draft("Compare", layout="columns", points=["A"], secondary=["B", "C"]))
    assert any(obj.bullets and obj.text == "B\nC" for obj in texts(columns))


def test_a_diagram_too_cramped_beside_the_points_takes_the_full_width():
    deck = DeckSpec(title="Review")
    # A five-stage pipeline in the right half sets its labels at 9 pt; across the slide they reach 14 pt.
    labels = ["Plan: professor approves", "Literature", "Write", "Review", "Build: professor approves"]
    nodes = [{"id": f"n{i}", "label": label, "column": i, "row": 0} for i, label in enumerate(labels)]
    nodes.append({"id": "f", "label": "Figures", "column": 1, "row": 1})
    edges = [{"source": f"n{i}", "target": f"n{i + 1}", "label": ""} for i in range(4)]
    points = ["ProfPilot reuses resumable jobs and approval gates."]
    slide = layout_slide(deck, draft("Pipeline", points=points, nodes=nodes, edges=edges))
    deck.slides = [slide]
    diagram = next(obj for obj in slide.elements if isinstance(obj, Diagram))
    body = next(obj for obj in texts(slide) if obj.bullets)
    assert diagram.width > 11 and diagram.y >= body.y + body.height and body.width > 11
    assert min(box["size"] for box in diagram_geometry(diagram)[0]) >= 13
    assert not inspect_deck(deck)
    # A diagram that reads well beside the points stays there.
    small = [{"id": "a", "label": "Read", "column": 0, "row": 0}, {"id": "b", "label": "Write", "column": 1, "row": 0}]
    beside = layout_slide(deck, draft("Two steps", points=points, nodes=small, edges=[]))
    assert next(obj for obj in beside.elements if isinstance(obj, Diagram)).x > 6


def test_edge_labels_without_letters_are_dropped_and_diagram_footnotes_count_from_one():
    deck = DeckSpec(title="Review")
    nodes = [{"id": "a", "label": "FastAPI", "column": 0, "row": 0}, {"id": "b", "label": "OpenAI", "column": 1, "row": 0}]
    case = draft(
        "Server", points=["The key stays on the server."], nodes=nodes, edges=[{"source": "a", "target": "b", "label": "3"}]
    )
    clean = sanitize_draft(deck, case, Context(sources=[]), False, "Server")
    assert [edge.label for edge in clean.edges] == [""]
    kept = draft("Server", points=["x"], nodes=nodes, edges=[{"source": "a", "target": "b", "label": "key"}])
    assert [edge.label for edge in sanitize_draft(deck, kept, Context(sources=[]), False, "Server").edges] == ["key"]
    # Captions that cannot sit by their connector are listed 1, 2, … whatever the connector's position.
    many = [DiagramNode(id=f"n{i}", label=f"Step {i}", column=i, row=0) for i in range(4)]
    links = [DiagramEdge(source=f"n{i}", target=f"n{i + 1}", label=label) for i, label in enumerate(["", "", "a long reason"])]
    tight = Diagram(x=0, y=0, width=3.0, height=1.2, nodes=many, edges=links, style=Style(size=14))
    _, _, placed = diagram_geometry(tight)
    legend = [label["text"] for label in placed if label.get("legend")]
    markers = [label["text"] for label in placed if label.get("marker")]
    assert (legend, markers) == (["1. a long reason"], ["1"])  # the third connector's caption, numbered 1


def test_diagram_boxes_take_the_room_their_connectors_leave():
    from tests.review_diagrams import RESEARCH, RETRIEVAL, review_deck

    deck = review_deck()
    # The generated deck set these at 11 pt (two long chains) and 7 pt (a branching pipeline with a legend).
    chains = next(obj for obj in layout_slide(deck, RETRIEVAL).elements if isinstance(obj, Diagram))
    assert min(box["size"] for box in diagram_geometry(chains)[0]) >= 14
    research = next(obj for obj in layout_slide(deck, RESEARCH).elements if isinstance(obj, Diagram))
    boxes, lines, labels = diagram_geometry(research)
    assert min(box["size"] for box in boxes) >= 12
    # The legend takes one row for its four one-word captions, not a row per captioned connector.
    legend = [label for label in labels if label.get("legend")]
    assert len({label["y"] for label in legend}) == 1 and legend[0]["height"] < 0.42
    # Markers on slanted connectors keep their size; boxes never touch.
    assert all(label["size"] >= 9 for label in labels if label.get("marker"))
    for one in boxes:
        for other in boxes:
            if one is not other and abs(one["x"] - other["x"]) < one["width"]:
                assert abs(one["y"] - other["y"]) >= one["height"] + 0.08
    # A diagram that already reads at full size keeps its boxes.
    roomy = Diagram(
        x=0, y=0, width=6.0, height=4.5, style=Style(size=16),
        nodes=[DiagramNode(id="a", label="CPU", column=0, row=0), DiagramNode(id="b", label="Disk", column=1, row=0)],
        edges=[DiagramEdge(source="a", target="b", label="")],
    )  # fmt: skip
    assert diagram_geometry(roomy)[0][0]["width"] == 0.78 * 6.0 / 2


def test_a_talk_has_no_worked_example_slides_or_lecture_label():
    from app.powerpoint.ai import check_outline, talk_roles
    from app.powerpoint.layouts import Outline, OutlineItem

    def item(title, layout):
        return OutlineItem(title=title, objective="o", layout=layout, message=f"{title} matters.", brief="b")

    items = [item("ProfPilot AI review", "title")] + [item(f"Finding number {n} holds up", "content") for n in range(8)]
    talk = Outline(objectives=["Review"], items=items, lecture=False)
    lecture = talk.model_copy(update={"lecture": True})
    # A lecture must practise what it teaches; a review is not asked for an example.
    assert any("worked example" in issue for issue in check_outline(lecture, 9))
    assert not check_outline(talk, 9)
    # A walkthrough the plan still marks "example" is a content slide in a talk, and so has no "WORKED EXAMPLE".
    demo = talk.model_copy(update={"items": [*items[:-1], item("The brief becomes a checked exam", "example")]})
    assert talk_roles(demo).items[-1].layout == "content"
    assert talk_roles(demo.model_copy(update={"lecture": True})).items[-1].layout == "example"
    deck = DeckSpec(title="Review")
    shown = layout_slide(deck, draft("The brief becomes a checked exam", layout="content", points=["Three stages."]))
    assert not any(isinstance(obj, Text) and obj.text == "WORKED EXAMPLE" for obj in shown.elements)
    # Plans saved before the field existed were all lectures.
    assert Outline(objectives=["x"], items=items).lecture


def test_the_review_may_enlarge_text_it_finds_too_small_within_limits():
    deck = DeckSpec(title="Fix")
    box = Text(x=0.7, y=1.5, width=6.0, height=2.0, text="Small labels", style=Style(size=14))
    slide = Slide(title="Fit", elements=[box])
    deck.slides = [slide]

    def size(value):
        return LayoutFinding(
            slide_number=1,
            element_id=str(box.id),
            issue="Too small",
            severity="major",
            action="font_size",
            x=None,
            y=None,
            width=None,
            height=None,
            font_size=value,
            replacement_text=None,
        )

    assert not fix(slide, size(40), deck)  # past the largest size the review may set
    assert not fix(slide, size(14), deck)  # no change
    assert fix(slide, size(20), deck) and box.style.size == 20
