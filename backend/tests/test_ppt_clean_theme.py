"""The Clean template, after the Beamer deck the user rated better than ours: the title alone at the top left, full
sentences as short paragraphs, a large central value, unframed formulas and ruled tables, and wide visuals set at
full width under the points. The AUB template keeps its band, bullets, framed formulas and striped tables."""

from app.powerpoint.ai import PLAN_RULES, WRITER_RULES
from app.powerpoint.layouts import default_theme, layout_slide, long_formula, quiz_parts
from app.powerpoint.preview import column_aligns, render_slide
from app.powerpoint.schema import Equation, Shape, Table, Text
from app.powerpoint.validation import inspect_deck
from tests.review_clean import LECTURE, lecture_deck


def slide(title, template="clean"):
    deck = lecture_deck(template)
    return deck, layout_slide(deck, next(item for item in LECTURE if item.title == title))


def body_texts(built):
    return [obj for obj in built.elements[1:] if isinstance(obj, Text) and not obj.locked]


def test_the_clean_title_stands_alone_at_the_top_left():
    deck, built = slide("Should this email go to spam?")
    title = built.elements[0]
    assert title.text == "Should this email go to spam?" and title.y < 0.5 and title.x < 0.8
    assert title.style.fill is None and title.style.color == deck.theme.ink and title.style.align == "left"
    # No course header, lecture name, rule or band: nothing else sits above the content.
    assert not [obj for obj in built.elements[1:] if obj.y < 1.4]
    _, aub = slide("Should this email go to spam?", "academic")
    assert aub.elements[0].style.fill == default_theme("academic").accent
    assert any(obj.locked and getattr(obj, "text", "") == "CMPS 261 Machine Learning" for obj in aub.elements)


def test_sentences_read_as_paragraphs_with_a_large_central_value():
    deck, built = slide("Should this email go to spam?")
    callout = next(obj for obj in body_texts(built) if obj.text == "73.1%")
    prose = next(obj for obj in body_texts(built) if "four links" in obj.text)
    assert callout.style.size >= 44 and callout.style.color == deck.theme.accent
    assert not prose.bullets and "\n\n" in prose.text and prose.y >= callout.y + callout.height
    # Text on its own sits in the middle of the slide, not under the title.
    assert abs((callout.y + prose.y + prose.height) / 2 - (1.65 + 6.95) / 2) < 0.6
    # The AUB template keeps bullets beside a visual, where Clean writes paragraphs.
    _, aub = slide("The confusion matrix at a 50% cutoff", "academic")
    _, clean = slide("The confusion matrix at a 50% cutoff")
    assert any(obj.bullets for obj in body_texts(aub)) and not any(obj.bullets for obj in body_texts(clean))


def test_fragments_stay_a_list_and_takeaways_are_numbered_columns_without_boxes():
    deck = lecture_deck()
    fragments = layout_slide(deck, LECTURE[2].model_copy(update={"points": ["Spam: Y = 1", "Legitimate: Y = 0"]}))
    assert any(obj.bullets for obj in body_texts(fragments))
    summary = layout_slide(deck, LECTURE[-1])
    assert not [obj for obj in summary.elements if isinstance(obj, Shape) and obj.text]
    numbers = [obj for obj in body_texts(summary) if obj.text in ("01", "02", "03")]
    assert len(numbers) == 3 and len({round(obj.y, 2) for obj in numbers}) == 1


def test_formulas_are_unframed_and_tables_ruled_with_numbers_right():
    _, built = slide("Each extra link multiplies the odds by 1.82")
    formula = next(obj for obj in built.elements if isinstance(obj, Equation))
    table = next(obj for obj in built.elements if isinstance(obj, Table))
    assert formula.style.stroke is None and table.rules == "lines"
    assert column_aligns(table) == ["right", "right", "right"]
    _, terms = slide("The model starts with a linear score")
    assert column_aligns(next(obj for obj in terms.elements if isinstance(obj, Table))) == ["left", "left", "right"]
    _, aub = slide("Each extra link multiplies the odds by 1.82", "academic")
    assert next(obj for obj in aub.elements if isinstance(obj, Equation)).style.stroke
    assert next(obj for obj in aub.elements if isinstance(obj, Table)).rules == "grid"


def test_a_wide_table_or_long_formula_runs_full_width_under_the_points():
    assert long_formula(LECTURE[7].latex) and not long_formula(r"z=\beta_0+\beta_1 x_1+\beta_2 x_2")
    for title, kind in (("Which cutoff would you choose?", Table), ("Confident mistakes carry a larger penalty", Equation)):
        _, built = slide(title)
        visual = next(obj for obj in built.elements if isinstance(obj, kind))
        points = next(obj for obj in body_texts(built) if not isinstance(obj, Equation))
        assert visual.width > 11 and visual.y >= points.y + points.height, title
    # A three-column table still sits beside the points.
    _, beside = slide("The confusion matrix at a 50% cutoff")
    assert next(obj for obj in beside.elements if isinstance(obj, Table)).x > 6


def test_the_sample_lecture_lays_out_cleanly_in_both_templates():
    for template in ("academic", "clean"):
        deck = lecture_deck(template)
        for item in LECTURE:
            deck.slides.append(layout_slide(deck, item))
            if quiz_parts(item):
                deck.slides.append(layout_slide(deck, item, reveal=True))
        assert not inspect_deck(deck), template
        assert render_slide(deck, deck.slides[10], 11, {}, width=640)[:2] == b"\xff\xd8"
    assert deck.slides[0].background == deck.theme.ink  # The Clean cover is deep ink, not the accent.


def test_the_writers_build_on_one_running_case_in_full_sentences():
    assert "one concrete case" in PLAN_RULES and "computed precisely" in PLAN_RULES
    assert "complete sentence" in WRITER_RULES and "name it the same way" in WRITER_RULES
