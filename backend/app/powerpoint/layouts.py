"""Deterministic academic layouts. Model output supplies content and diagram topology only."""

import math
import re
from typing import Literal

from pydantic import Field

from app.powerpoint.schema import (
    Body,
    Chart,
    Citation,
    Code,
    DeckSpec,
    Diagram,
    DiagramEdge,
    DiagramNode,
    Equation,
    Image,
    Layout,
    Series,
    Shape,
    Short,
    Slide,
    Spec,
    Style,
    Table,
    Text,
    Theme,
)


class DraftCitation(Spec):
    source_id: str
    location: str


class SlideDraft(Spec):
    title: str
    layout: Layout
    points: list[str]
    secondary: list[str]
    code: str
    language: str
    latex: str
    table: list[list[str]]
    categories: list[str]
    series: list[Series]
    nodes: list[DiagramNode]
    edges: list[DiagramEdge]
    image_asset: str
    image_prompt: str
    notes: str
    citations: list[DraftCitation]
    # A quick check: on an exercise slide, points are the question then its options, and this names the right
    # option ("b"). The slide is followed by a copy that reveals the answer. Empty on every other slide.
    answer: str = ""
    explanation: str = Field(default="", max_length=82)
    focus: str = Field(default="", max_length=32)
    plot: Literal["bar", "line", "sigmoid", "threshold"] = "bar"


class OutlineItem(Spec):
    title: Short
    objective: Body
    layout: Layout
    # The one claim the slide proves, and what it covers (example, visual, source locations). Older plans lack both.
    message: Short = ""
    brief: Body = ""


class Outline(Spec):
    objectives: list[Short]
    items: list[OutlineItem]
    # Commitments every slide batch shares, because batches are written in parallel and see only the plan: the
    # symbols and terms as the sources use them ("k: number of clusters"), and the exact data that the worked
    # example and the checks reuse from slide to slide. Older plans lack both.
    notation: list[Short] = []
    running_example: Body = ""
    # False for a talk, review, report or seminar: such a deck has no worked examples or exercises, so none of its
    # slides carries a lecture label ("WORKED EXAMPLE"). Older plans lack it and were all lectures.
    lecture: bool = True


class Batch(Spec):
    slides: list[SlideDraft]


DEFAULT_SLIDES = 12  # Planned slides when neither the form nor the request names a count. Answer reveals add more.


def suggested_count(values: dict) -> int:
    """A count typed in the request ("15 slides") wins; otherwise the default, which keeps cost predictable."""
    if not values.get("paired_visuals", False):
        count = re.search(r"(?<![\d–-])(\d{1,3})[ -]+slides?\b", values.get("topic", ""), re.I)
        if count and 1 <= int(count[1]) <= 100:
            return int(count[1])
    return DEFAULT_SLIDES


class GenerationRequest(Spec):
    topic: str = Field(min_length=1, max_length=600)
    duration: int = Field(default=50, ge=5, le=480)
    paired_visuals: bool = False
    slide_count: int = Field(default_factory=suggested_count, ge=1, le=100)
    level: str = Field(default="Undergraduate", max_length=120)
    objectives: Body = ""
    instructions: Body = ""
    style: str = Field(default="", max_length=1500)
    notes: str = Field(default="Include teaching cues and examples.", max_length=1000)
    image_instructions: str = Field(default="", max_length=1000)
    allow_images: bool = False
    review_outline: bool = False
    personalize: bool = True
    quality_check: bool = True
    engine: Literal["profpilot", "gamma"] = "profpilot"


KICKERS = {"example": "WORKED EXAMPLE", "exercise": "CHECK YOUR UNDERSTANDING", "summary": "KEY TAKEAWAYS"}
OPTION = re.compile(r"^\(?([a-eA-E])[).:]\s+")


def point_lines(draft: SlideDraft) -> list[str]:
    """The slide's points one per line: a model sometimes packs a question and its options into one point."""
    return [line.strip() for point in draft.points for line in point.splitlines() if line.strip()]


def quiz_parts(draft: SlideDraft) -> tuple[str, list[str], int] | None:
    """The question, its options without their letters, and the right option's index, for a quick-check slide.

    The question is the first line, unless every line is a lettered option: then the title asks it and the
    question is empty. The answer is matched by each option's own letter, so a missing line cannot shift it."""
    lines = point_lines(draft)
    key = draft.answer.strip().casefold().rstrip(").:").lstrip("(")
    if draft.layout != "exercise" or not key or not lines:
        return None
    question, options = ("", lines) if OPTION.match(lines[0]) else (lines[0], lines[1:])
    if not 2 <= len(options) <= 5:
        return None
    letters = [
        match[1].casefold() if (match := OPTION.match(option)) else chr(97 + index) for index, option in enumerate(options)
    ]
    options = [OPTION.sub("", option).strip() for option in options]
    if len(set(letters)) != len(letters) or len(set(o.casefold() for o in options)) != len(options) or not all(options):
        return None
    matches = [i for i, option in enumerate(options) if key in (letters[i], option.casefold())]
    return (question, options, matches[0]) if len(matches) == 1 else None


def tint(color: str, amount: float) -> str:
    """Blend a theme color toward white so panels and cards stay legible behind ink-colored text."""
    channels = [int(color[index : index + 2], 16) for index in (1, 3, 5)]
    return "#" + "".join(f"{round(value + (255 - value) * amount):02X}" for value in channels)


def fit_size(text: str, width: float, height: float, ceiling: float, floor: float, *, bullets: bool = False) -> float:
    """Largest font size (points) at which the text fits its box, using the same estimate as inspect_deck."""
    size = float(ceiling)
    while size > floor:
        usable = width - (size / 72 if bullets else 0)
        capacity = max(1, int(usable * 72 / (size * 0.55)))
        lines = sum(max(1, math.ceil(len(line) / capacity)) for line in (text.splitlines() or [""]))
        if lines * size * 1.2 <= height * 72:
            return size
        size -= 1
    return float(floor)


def long_formula(latex: str) -> bool:
    """A formula whose longest line shows more than 24 symbols once commands and braces are dropped, too wide to read
    in half the slide (the log loss sum is; z = β0 + β1x1 + β2x2 is not)."""
    lines = re.split(r"\\\\", latex)
    return max((len(re.sub(r"\\[A-Za-z]+|[{}^_\s&]", "", line)) for line in lines), default=0) > 24


def text_height(text: str, width: float, size: float, *, bullets: bool = False) -> float:
    """Inches the text takes at this size in a box `width` inches wide, by fit_size's estimate."""
    usable = width - (size / 72 if bullets else 0)
    capacity = max(1, int(usable * 72 / (size * 0.55)))
    lines = sum(max(1, math.ceil(len(line) / capacity)) for line in (text.splitlines() or [""]))
    return lines * size * 1.2 / 72


def table_size(rows: list[list[str]], width: float, ceiling: float, floor: float = 12) -> float:
    """Largest font size (points) at which the longest word of every column fits on one line of its cell.

    Columns share the table width equally. A word wider than its cell breaks mid-word ("Validatio / n"), which
    reads worse than slightly smaller text. Headers are bold, so the estimate allows wider letters.
    """
    columns = max((len(row) for row in rows), default=1)
    usable = width / columns - 2 * 4 / 72 - 0.04  # Inches: the renderer's 4 pt cell margins and a little slack.
    longest = max((len(word) for row in rows for cell in row for word in str(cell).split()), default=1)
    size = math.floor(usable * 72 / (0.6 * longest))
    return float(max(floor, min(ceiling, size)))


def table_height(rows: list[list[str]], width: float, size: float) -> float:
    """Inches a table needs once each cell wraps in its equal-width column. Header cells are bold, so wider."""
    columns = max((len(row) for row in rows), default=1)
    usable = max(0.2, width / columns - 2 * 4 / 72)
    total = 0.0
    for index, row in enumerate(rows):
        letter = 0.55 * size / 72 * (1.1 if index == 0 else 1)
        lines = 1
        for cell in row:
            line, count = 0.0, 1
            for word in str(cell).split():
                needed = len(word) * letter
                if line and line + letter + needed > usable:
                    count, line = count + 1, 0.0
                line += (letter if line else 0) + needed
            lines = max(lines, count)
        total += lines * size * 1.2 / 72 + 2 * 4 / 72 + 0.04
    return total


RIGID = {"table", "code", "secondary"}


def visual_need(kind: str, payload, width: float, code_size: float, table_font: float) -> float | None:
    """Inches a stacked visual wants. Tables, code and note text cannot shrink much; a formula scales, but
    reads best near its natural height; pictures, diagrams and charts (None) take whatever is left."""
    if kind == "table":
        return table_height(payload, width, table_font)
    if kind == "code":
        return 0.32 + code_size * 1.30 / 72 * (payload.count("\n") + 1)
    if kind == "secondary":
        across = max(10, int(width * 72 / (18 * 0.52)))
        return 0.15 + 18 * 1.25 / 72 * sum(max(1, math.ceil(len(item) / across)) for item in payload)
    if kind == "equation":
        return max(1.0, 0.30 + 0.42 * (payload.count("\\\\") + 1))
    return None


def stack_heights(wants: list[tuple[str, float | None]], free: float, floor: float = 1.0) -> list[float]:
    """Split a column's height between stacked visuals: rigid ones get what they need, formulas up to their
    natural height, and the rest is shared by the visuals that scale, each at least `floor` inches."""
    elastic = [index for index, (kind, _) in enumerate(wants) if kind not in RIGID]
    rigid_total = sum(want for kind, want in wants if kind in RIGID)
    room = free - rigid_total
    if room < floor * len(elastic):
        # Even the rigid visuals do not fit: they share what the scalable ones leave.
        scale = max(0.0, free - floor * len(elastic)) / rigid_total if rigid_total else 0.0
        return [want * scale if kind in RIGID else floor for kind, want in wants]
    heights = [want if kind in RIGID else 0.0 for kind, want in wants]
    if not elastic:
        spare = room / len(wants)
        return [height + spare for height in heights]
    formulas = [index for index in elastic if wants[index][1] is not None]
    fill = [index for index in elastic if wants[index][1] is None]
    budget = room - floor * len(fill)
    asked = sum(wants[index][1] for index in formulas)
    for index in formulas:
        share = wants[index][1] if not fill else wants[index][1] * min(1.0, budget / asked)
        heights[index] = max(floor, share if fill else room * wants[index][1] / asked)
    for index in fill:
        heights[index] = (room - sum(heights[i] for i in formulas)) / len(fill)
    return heights


def diagram_text_size(draft: SlideDraft, width: float, height: float, size: float) -> float:
    """The point size the exporter gives a diagram's box labels in a width x height area (inches)."""
    from app.powerpoint.preview import diagram_geometry  # Pillow and fonts load only when a diagram needs them.

    try:
        diagram = Diagram(x=0, y=0, width=width, height=height, nodes=draft.nodes, edges=draft.edges, style=Style(size=size))
    except ValueError:
        return size  # An invalid graph is reported where the slide is built.
    boxes, _, _ = diagram_geometry(diagram)
    return min(box["size"] for box in boxes)


def layout_slide(
    deck: DeckSpec, draft: SlideDraft, *, image_id=None, slide_id=None, cards: bool = True, reveal: bool = False
) -> Slide:
    """Role-aware deterministic layout. `cards` sets two to four short points as cards. Paired lectures turn it off.
    `reveal` marks a quick check's right option, for the slide that follows the question."""
    if draft.plot == "sigmoid" and not draft.series:
        scores = list(range(-5, 6))
        draft = draft.model_copy(
            update={
                "categories": [str(z) for z in scores],
                "series": [Series(name="Probability by score z", values=[1 / (1 + math.exp(-z)) for z in scores])],
            }
        )
    theme = deck.theme
    plain = theme.frame == "plain"
    title = draft.title.strip()[:150]
    role = draft.layout
    cover = role in ("title", "section")
    sx, sy = deck.width / 13.333333, deck.height / 7.5
    body = Style(font=theme.font, color=theme.ink, size=theme.body_size)
    compact = body.model_copy(update={"size": min(17, body.size)})
    points = [point.strip() for point in draft.points if point.strip()]
    secondary = list(draft.secondary)
    focus = "" if quiz_parts(draft) else draft.focus.strip()
    if cover and focus and focus not in "\n".join([title, *points]):
        # The writer states the value inside a point; only a value said nowhere else is added as its own line.
        points.insert(0, focus)
    if cover:
        # A second point list on a cover is more subtitle, not a figure: set it with the subtitle in light type.
        points += [point.strip() for point in secondary if point.strip()]
        secondary = []

    def bounds(x, y, w, h):
        return {"x": x * sx, "y": y * sy, "width": w * sx, "height": h * sy}

    def text_box(value, x, y, w, h, *, ceiling, floor=16, bullets=False, **style):
        size = fit_size(value, w * sx, h * sy, ceiling, floor, bullets=bullets)
        return Text(**bounds(x, y, w, h), text=value, bullets=bullets, style=body.model_copy(update={"size": size, **style}))

    has_visual = bool(image_id or draft.nodes or draft.code or draft.latex or draft.table or draft.series or secondary)
    formula_left = False
    wide_y = None  # Where a diagram set full width under the points starts, in inches.
    column_offset = 0.0  # How far short points moved down to the middle; a second column of points moves with them.
    background = None
    if cover:
        # Covers and section dividers: a full accent background with light type; the plain frame uses its deep ink.
        background = theme.ink if plain else theme.accent
        light = "#FFFFFF"
        # A section divider is its name alone, centered, as in the AUB template; the cover sets title and course left.
        divider = role == "section" and not has_visual
        title_x, title_width = (0.9, 11.53) if divider else (0.90, 7.0 if has_visual else 11.4)
        align = "center" if divider else "left"
        elements = [
            text_box(
                title,
                title_x,
                1.70 if role == "title" else 2.35,
                title_width,
                1.70,
                ceiling=theme.heading_size + 12,
                floor=28,
                color=light,
                bold=True,
                align=align,
            ),
        ]
        if not divider:
            elements.append(
                Shape(
                    **bounds(0.93, 3.55 if role == "title" else 4.15, 1.1, 0.07),
                    shape="rect",
                    style=Style(fill=tint(theme.accent, 0.55), stroke=tint(theme.accent, 0.55)),
                )
            )
        if points:
            elements.append(
                text_box(
                    "\n".join(points)[:600],
                    title_x + 0.03,
                    3.85 if role == "title" else 4.30,
                    title_width,
                    2.2,
                    ceiling=min(26, theme.body_size + 2),
                    color=tint(theme.accent, 0.85),
                    align=align,
                )
            )
        x, width, content_y, content_h = 8.30, 4.35, 1.40, 4.90
    else:
        # The AUB lecture template: a white header with the course and the lecture name over a light content area,
        # and the title in white on an accent band. A text-only slide whose points do not suit cards puts its title
        # in an accent panel down the left instead, like the template's definition slides. The title text box carries
        # the band's fill itself, because the title stays the slide's first object and objects draw in order.
        quiz = quiz_parts(draft)
        text_size = theme.body_size if role != "references" else min(18, theme.body_size)
        card_role = role not in ("exercise", "references")

        def arrangement():
            cards_ = bool(
                points and not has_visual and cards and card_role and 2 <= len(points) <= 4 and max(map(len, points)) <= 140
            )
            # The plain frame keeps columns for takeaways and short phrases; full sentences read as a paragraph.
            if plain and role != "summary" and points and max(map(len, points)) > 60:
                cards_ = False
            # The panel narrows the text column, so it is kept for short definition-style text; dense text gets the band.
            # The plain frame has no panel: its title always sits at the top left.
            panel_ = role == "content" and 0 < sum(map(len, points)) <= 520 and not has_visual and not cards_ and not quiz
            return cards_, panel_ and not plain

        as_cards, panel = arrangement()
        # A slide's central value ("−71%", "7.2 → 1.9") is set large above the points that interpret it, the way a
        # stat callout reads; set as a bullet of its own it reads as a stray fragment. Cards and panels have no room
        # above their text, so there it stays a point, and only when no point already states it.
        callout = focus if focus and points and not as_cards and not panel and card_role else ""
        if focus and not callout and focus not in "\n".join([title, *points]):
            points.insert(0, focus)
            as_cards, panel = arrangement()
        white = "#FFFFFF"
        heading = Style(font=theme.font, color=white, bold=True, fill=theme.accent)
        if plain:
            # The title alone, in bold ink at the top left, with no band, header or rule around it.
            size = fit_size(title, 11.85 * sx, 1.0 * sy, theme.heading_size, 20)
            elements = [
                Text(
                    **bounds(0.72, 0.42, 11.85, 1.0),
                    text=title,
                    style=heading.model_copy(update={"size": size, "color": theme.ink, "fill": None}),
                )
            ]
        elif panel:
            size = fit_size(title, 3.75 * sx - 0.6, 4.2 * sy, theme.heading_size, 20)
            elements = [Text(**bounds(0.15, 1.12, 3.75, 6.38), text=title, style=heading.model_copy(update={"size": size}))]
        else:
            size = fit_size(title, 13.03 * sx - 0.6, 0.85 * sy, theme.heading_size, 20)
            elements = [
                Text(
                    **bounds(0.15, 1.12, 13.03, 0.95),
                    text=title,
                    style=heading.model_copy(update={"size": size, "align": "center"}),
                )
            ]
        chrome = {"locked": True}
        if not plain:
            elements.append(
                Shape(
                    **bounds(0, 0, 13.333, 1.10),
                    shape="rect",
                    allow_overlap=True,
                    **chrome,
                    style=Style(fill=white, stroke=white),
                )
            )
        if deck.course.strip() and not plain:
            elements.append(
                Text(
                    **bounds(0.45, 0.36, 6.3, 0.42),
                    text=deck.course.strip()[:150],
                    **chrome,
                    style=Style(font=theme.font, size=16, bold=True, color=theme.accent),
                )
            )
        if deck.title.strip() and not plain:
            elements.append(
                Text(
                    **bounds(6.95, 0.30, 5.9, 0.36),
                    text=deck.title.strip()[:150],
                    **chrome,
                    style=Style(font=theme.font, size=14, color=theme.ink, align="right"),
                )
            )
            elements.append(
                Shape(**bounds(8.6, 0.70, 4.25, 0.02), shape="rect", **chrome, style=Style(fill="#7F7F7F", stroke="#7F7F7F"))
            )
        kicker = ("ANSWER" if reveal else "QUICK CHECK") if quiz else KICKERS.get(role)
        if kicker:
            elements.append(
                Text(
                    **(bounds(0.72, 1.45, 6.0, 0.28) if plain else bounds(0.30, 2.13, 6.0, 0.28)),
                    text=kicker,
                    **chrome,
                    style=Style(font=theme.font, size=14, bold=True, color=theme.accent if plain else tint(theme.ink, 0.35)),
                )
            )
        if plain:
            top, bottom = (1.85 if kicker else 1.65), 6.95
        else:
            top, bottom = (1.50, 6.95) if panel else (2.45 if kicker else 2.30, 6.95)
        callout_h = 1.25 if plain else 1.0  # Room the central value takes above the points.
        if quiz:
            # The question, any table or figure it refers to, then one boxed option each. Students read the
            # evidence before the choices, so a visual sits above the options at full width, never beside them,
            # and the options then share a grid. The reveal copy fills and ticks the right one, the way
            # professors show an answer on the slide after the question.
            question, options, correct = quiz
            gap, y = 0.22, top + 0.05
            # The reason for the answer shows under the options on the reveal. Both copies keep the line free,
            # so the options do not move between the question and the answer.
            end = bottom - (0.55 if draft.explanation.strip() else 0)
            if question:
                question_h = 0.95 if has_visual else 1.30
                elements.append(text_box(question, 0.72, y, 11.85, question_h, ceiling=text_size + 2, floor=18, bold=True))
                y += question_h + 0.10
            columns = (3 if len(options) == 3 else 2) if has_visual else 1
            rows = math.ceil(len(options) / columns)
            if has_visual:
                # Leave each row of options at least 0.65 in; the table gets its natural height up to that.
                most = end - y - 0.25 - rows * 0.65 - gap * (rows - 1)
                if draft.table:
                    columns_in_table = max(len(row) for row in draft.table)
                    quiz_visual_w = min(11.85, 2.4 * columns_in_table)
                    want = table_height(draft.table, quiz_visual_w * sx, compact.size) / sy
                elif draft.series:
                    # Students read a value off the chart, so it gets the height and a readable width.
                    quiz_visual_w, want = 9.0, 3.2
                else:
                    quiz_visual_w, want = 11.85, 1.9
                quiz_visual = (y, max(0.8, min(want, most)), quiz_visual_w)
                y += quiz_visual[1] + 0.25
            first = y + (0.10 if not has_visual and not question else 0)
            row = min(0.85, (end - first - gap * (rows - 1)) / rows)
            width = (11.85 - gap * (columns - 1)) / columns
            labels = [f"{chr(97 + index)})  {option}" for index, option in enumerate(options)]
            size = min(fit_size(label + "  ✓", width * sx - 0.3, row * sy - 0.1, text_size, 14) for label in labels)
            for index, label in enumerate(labels):
                right = reveal and index == correct
                column, line = index % columns, index // columns
                elements.append(
                    Shape(
                        **bounds(0.72 + column * (width + gap), first + line * (row + gap), width, row),
                        shape="rect",
                        text=label + ("  ✓" if right else ""),
                        style=Style(
                            font=theme.font,
                            size=size,
                            color=theme.ink,
                            bold=right,
                            fill=tint(theme.accent, 0.86) if right else "#FFFFFF",
                            stroke=theme.accent if right else tint(theme.ink, 0.75),
                        ),
                    )
                )
            if reveal and draft.explanation.strip():
                elements.append(
                    text_box(draft.explanation.strip(), 0.72, end + 0.10, 11.85, 0.42, ceiling=18, floor=14, color=theme.accent)
                )
        elif as_cards:
            # Short point sets read better as cards than as a bullet list.
            count, gap = len(points), 0.28
            columns = count if count != 4 else 2
            rows = 1 if count != 4 else 2
            card_w = (11.9 - gap * (columns - 1)) / columns
            card_h = min(3.2, (bottom - top - gap * (rows - 1)) / rows)
            # Cards that do not fill the content area sit in its middle, not against the title band.
            first_y = top + 0.05 + max(0.0, (bottom - top - 0.05 - rows * card_h - gap * (rows - 1)) / 2)
            # White cards with centered text, as in the template; takeaways get an accent border and a number.
            stroke = theme.accent if role == "summary" else "#D9D9D9"
            sizes = [fit_size(point, card_w * sx - 0.5, card_h * sy - 0.6, min(24, text_size), 16) for point in points]
            if plain:
                # No boxes: each point is a left-aligned column of text, level with its neighbours, and the group sits
                # in the middle of the slide. Takeaways keep their number, large in the accent color.
                number_h = 0.75 if role == "summary" else 0.0
                text_h = max(text_height(point, card_w * sx, min(sizes)) / sy + 0.1 for point in points)
                block = number_h + text_h
                first_y = top + max(0.0, (bottom - top - rows * block - gap * (rows - 1)) / 2)
                for index, point in enumerate(points):
                    column, row = index % columns, index // columns
                    x_, y_ = 0.72 + column * (card_w + gap), first_y + row * (block + gap)
                    if number_h:
                        elements.append(
                            Text(
                                **bounds(x_, y_, card_w, number_h),
                                text=f"{index + 1:02d}",
                                style=body.model_copy(update={"size": 36, "bold": True, "color": theme.accent}),
                            )
                        )
                    elements.append(
                        Text(
                            **bounds(x_, y_ + number_h, card_w, text_h),
                            text=point,
                            style=body.model_copy(update={"size": min(sizes)}),
                        )
                    )
            for index, point in enumerate([] if plain else points):
                column, row = index % columns, index // columns
                elements.append(
                    Shape(
                        **bounds(0.70 + column * (card_w + gap), first_y + row * (card_h + gap), card_w, card_h),
                        shape="roundRect",
                        text=(f"{index + 1:02d}\n" if role == "summary" else "") + point,
                        style=Style(
                            font=theme.font, size=min(sizes), color=theme.ink, fill="#FFFFFF", stroke=stroke, align="center"
                        ),
                    )
                )
        elif points:
            width = 5.45 if has_visual else 11.85
            # In the plain frame a few full sentences read as a short paragraph each, separated by a blank line and
            # without bullets; a list of fragments, an exercise or references stay a bulleted list.
            prose = (
                plain
                and role not in ("exercise", "references")
                and len(points) <= 4
                and all(re.search(r"[.?!][\"')\]]*$", point) for point in points)
            )
            bullets = not prose
            value = ("\n\n" if prose else "\n").join(points)[:2200]
            if role == "exercise":
                elements.append(
                    Shape(
                        **bounds(0.62, top - 0.04, width + 0.2, bottom - top + 0.08),
                        # Square corners: at panel size the default rounded corner turns into a bubble.
                        shape="rect",
                        allow_overlap=True,
                        style=Style(fill=tint(theme.accent, 0.93), stroke=tint(theme.accent, 0.75)),
                    )
                )
                elements.append(
                    text_box(value, 0.85, top + 0.18, width - 0.3, bottom - top - 0.36, ceiling=text_size, bullets=True)
                )
            elif panel:
                elements.append(text_box(value, 4.35, top, 8.45, bottom - top, ceiling=text_size, bullets=True))
            else:
                text_top = top
                if callout:
                    callout_box = text_box(
                        callout,
                        0.72,
                        top + 0.05,
                        width,
                        callout_h - 0.15,
                        ceiling=60 if plain else 44,
                        floor=24,
                        bold=True,
                        color=theme.accent,
                    )
                    elements.append(callout_box)
                    text_top = top + callout_h
                text_h = bottom - text_top - 0.05
                shares = draft.latex and any((image_id, draft.nodes, draft.code, draft.table, draft.series))
                formula_h = visual_need("equation", draft.latex, 0, 0, 0)

                def estimated(across: float) -> float:
                    """Height of the points at full size (fit_size's model), plus breathing room."""
                    capacity = max(1, int((across * sx - (text_size / 72 if bullets else 0)) * 72 / (text_size * 0.55)))
                    lines = sum(max(1, math.ceil(len(line) / capacity)) for line in value.splitlines())
                    return lines * text_size * 1.2 / 72 / sy + 0.25

                used = estimated(width)
                if draft.nodes and not any((image_id, draft.code, draft.latex, draft.table, draft.series)):
                    # A diagram squeezed into the right half sets its labels too small to read; when the points are
                    # short, they run across the top and the diagram takes the full width below them.
                    full = estimated(11.85)
                    below = bottom - (text_top + 0.05 + full + 0.25)
                    beside = diagram_text_size(draft, 6.10 * sx, (bottom - top - 0.05) * sy, compact.size)
                    if beside < 13 and below >= 2.4 and diagram_text_size(draft, 11.85 * sx, below * sy, compact.size) > beside:
                        width, used, text_h = 11.85, full, full
                        wide_y = text_top + 0.05 + full + 0.25
                visuals = [v for v in (image_id, draft.nodes, draft.code, draft.latex, draft.table, draft.series) if v]
                wide_table = draft.table and max(map(len, draft.table)) >= 4
                if plain and wide_y is None and len(visuals) == 1 and (wide_table or long_formula(draft.latex)):
                    # A table of four or more columns, or a long formula, is unreadable in the right half; the plain
                    # frame sets it at full width under the points, as a typeset deck does.
                    full = estimated(11.85)
                    width, used, text_h = 11.85, full, full
                    wide_y = text_top + 0.05 + full + 0.25
                if shares and used + 0.25 + formula_h <= text_h:
                    # A formula sharing the right column with a table or figure gets squeezed; when the points
                    # are short it reads well under them instead, the way a lecture derives it from the text.
                    formula_left = True
                    elements.append(text_box(value, 0.72, text_top + 0.05, width, used, ceiling=text_size, bullets=bullets))
                    elements.append(
                        Equation(
                            **bounds(0.72, text_top + 0.05 + used + 0.25, width, min(formula_h, text_h - used - 0.25)),
                            latex=draft.latex,
                            style=body.model_copy(update={"stroke": None if plain else theme.accent}),
                        )
                    )
                else:
                    # Two or three short points beside a chart, picture or diagram sit in the middle of the content
                    # area, level with the visual, instead of at its top over an empty lower half. A table centres
                    # itself with the points below; a diagram set under the points starts right after them.
                    offset = 0.0
                    beside = [image_id, draft.nodes, draft.series, secondary]
                    centred = any(beside) and not any((draft.table, draft.code, draft.latex))
                    if plain:
                        # The plain frame also centres text on its own, and the points beside a lone formula, as
                        # Beamer's centred columns do.
                        lone_formula = draft.latex and not any((*beside, draft.table, draft.code))
                        centred = centred or not has_visual or bool(lone_formula)
                    if wide_y is None and centred:
                        group = (callout_h if callout else 0.0) + used
                        if secondary and not any((image_id, draft.nodes, draft.series)):
                            # Two columns of points (a comparison or the closing slide) share one top line.
                            group = max(group, visual_need("secondary", secondary, 6.10 * sx, 0, 0) / sy)
                        room = bottom - top - 0.05
                        if group + 0.6 < room:
                            offset = (room - group) / 2
                            column_offset = offset
                    if callout and offset:
                        callout_box.y += offset * sy
                    height = used + 0.2 if offset else text_h
                    elements.append(
                        text_box(
                            value, 0.72, text_top + 0.05 + offset, width, height, ceiling=text_size, floor=14, bullets=bullets
                        )
                    )
        x, width = (6.52, 6.10) if points else (0.75, 11.85)
        content_y, content_h = top + 0.05, bottom - top - 0.05
        if wide_y is not None:
            x, width, content_y, content_h = 0.75, 11.85, wide_y, bottom - wide_y
        if quiz and has_visual:
            content_y, content_h, width = quiz_visual
            x = 0.72 + (11.85 - width) / 2
    visual_types = [
        (kind, payload)
        for kind, payload in [
            ("image", image_id),
            ("diagram", draft.nodes),
            ("code", draft.code),
            ("equation", "" if formula_left else draft.latex),
            ("table", draft.table),
            ("chart", draft.series),
            ("secondary", secondary),
        ]
        if payload
    ]
    if cover and any(kind in ("diagram", "code", "equation", "table", "chart") for kind, _ in visual_types):
        # A diagram, table or chart draws in ink colors, which vanish on the accent cover: give it a light panel.
        pad = 0.22
        elements.append(
            Shape(
                **bounds(x - pad, content_y - pad, width + 2 * pad, content_h + 2 * pad),
                shape="rect",
                allow_overlap=True,
                style=Style(fill="#FFFFFF", stroke="#FFFFFF"),
            )
        )
    if visual_types:
        gap = 0.20
        free = content_h - gap * (len(visual_types) - 1)
        table_font = compact.size

        def wants(font):
            return [
                (kind, None if need is None else need / sy)
                for kind, payload in visual_types
                for need in [visual_need(kind, payload, width * sx, compact.size, font)]
            ]

        if draft.table:
            # Rows grow as their cells wrap; the table's text shrinks only while the column cannot hold
            # every rigid visual plus an inch for each one that scales.
            table_font = table_size(draft.table, width * sx, compact.size)
            while table_font > 12:
                needs = wants(table_font)
                rigid = sum(want for kind, want in needs if kind in RIGID)
                if rigid + sum(kind not in RIGID for kind, _ in needs) <= free:
                    break
                table_font -= 1
        heights = stack_heights(wants(table_font), free) if len(visual_types) > 1 else [free]
        top_y = content_y
        for (kind, payload), block_height in zip(visual_types, heights, strict=True):
            block = bounds(x, top_y, width, block_height)
            top_y += block_height + gap
            if kind == "image":
                obj = Image(**block, asset_id=payload, alt=title)
            elif kind == "diagram":
                obj = Diagram(
                    **block, nodes=payload, edges=draft.edges, style=compact.model_copy(update={"stroke": theme.accent})
                )
            elif kind == "code":
                obj = Code(
                    **block,
                    text=payload[:4500],
                    language=draft.language[:250],
                    style=compact.model_copy(update={"fill": "#FFFFFF", "stroke": theme.accent}),
                )
                line_height = compact.size * 1.30 / 72
                obj.height = min(obj.height, (0.32 + line_height * (payload.count("\n") + 1)) * sy)
            elif kind == "equation":
                # The renderer frames the formula in the accent color, as the template boxes its key equations. The
                # plain frame sets it unframed, at about display size in the middle of its block, not stretched to fill.
                frame = None if plain else theme.accent
                obj = Equation(**block, latex=payload, style=body.model_copy(update={"stroke": frame}))
                if plain and not cover:
                    natural = min(
                        obj.height, (0.9 if wide_y is not None else 1.2) * visual_need("equation", payload, 0, 0, 0) * sy
                    )
                    if wide_y is None:
                        obj.y += (obj.height - natural) / 2  # Under the points it follows them; beside, it centres.
                    obj.height = natural
            elif kind == "table":
                # Short cells center, as in the template; prose cells read better left-aligned.
                # The plain frame rules the table like a typeset paper's: text left and numbers right, so no centring.
                short = max((len(str(cell)) for row in payload for cell in row), default=0) <= 24 and not plain
                obj = Table(
                    **block,
                    rows=payload,
                    rules="lines" if plain else "grid",
                    style=compact.model_copy(
                        update={
                            "size": float(table_font),
                            "align": "center" if short else "left",
                            "stroke": theme.ink if plain else theme.accent,
                        }
                    ),
                )
                natural = table_height(payload, block["width"], table_font)
                if not cover and not quiz and len(visual_types) == 1 and not formula_left and role != "exercise":
                    # Leave space for students to read short rows. Keep both columns aligned in the content area.
                    natural = max(natural, min(3.6, len(payload) * 0.78) * sy)
                    if points and used < text_h:
                        shift = max(0, (text_h - max(used, natural / sy)) / 2) * sy
                        elements[-1].y += shift
                        elements[-1].height -= shift
                        obj.y += shift
                        obj.height -= shift
                obj.height = min(obj.height, natural)
                if not points and len(visual_types) == 1 and not cover and not quiz:
                    obj.y += (block["height"] - obj.height) / 2  # A table alone sits in the middle of the slide.
            elif kind == "chart":
                obj = Chart(
                    **block,
                    chart="line" if draft.plot == "sigmoid" else draft.plot,
                    categories=draft.categories,
                    series=payload,
                    # The accent stroke turns on the renderer's teaching style: a 0-1 axis for probabilities,
                    # light gridlines and a legend that names each series.
                    # 14 pt axis labels: the smallest size the deck sets anywhere, readable from the back of a room.
                    style=compact.model_copy(update={"size": 14, "stroke": theme.accent}),
                )
            else:
                value = "\n".join(payload)[:2200]
                if len(visual_types) > 1 and len(payload) <= 2 and max(map(len, payload)) <= 120:
                    # One or two short lines under a chart, diagram, table or picture name it or give its source:
                    # a caption, not a second list of points.
                    size = fit_size(value, block["width"], block["height"], 16, 14)
                    obj = Text(**block, text=value, style=body.model_copy(update={"size": size, "color": tint(theme.ink, 0.35)}))
                else:
                    size = fit_size(value, block["width"], block["height"], body.size, 16, bullets=True)
                    obj = Text(**block, text=value, bullets=True, style=body.model_copy(update={"size": size}))
                    if column_offset and len(visual_types) == 1:
                        obj.y += column_offset * sy
                        obj.height -= column_offset * sy
            elements.append(obj)
    citations = [Citation(source_id=value.source_id, location=value.location) for value in draft.citations]
    identifiers = {"id": slide_id} if slide_id else {}
    return Slide(
        **identifiers,
        title=title,
        layout=draft.layout,
        background=background,
        notes=draft.notes[:6000],
        elements=elements,
        citations=citations,
    )


def is_chrome(obj) -> bool:
    """The template's locked header (course, lecture name, rule) and kicker, which sit above the content area."""
    flat = isinstance(obj, Shape) and not obj.text or isinstance(obj, Text) and not obj.bullets
    return obj.locked and flat and obj.y + obj.height <= 2.45


def content_elements(slide: Slide) -> list:
    """The objects a draft contributes beyond its title and the layout's decorations (accent rules, panels, and the
    locked header and kicker)."""
    return [obj for obj in slide.elements[1:] if not (isinstance(obj, Shape) and not obj.text) and not obj.locked]


def blank_slide(deck: DeckSpec, title: str = "Untitled slide") -> Slide:
    slide = layout_slide(
        deck,
        SlideDraft(
            title=title,
            layout="content",
            points=[],
            secondary=[],
            code="",
            language="",
            latex="",
            table=[],
            categories=[],
            series=[],
            nodes=[],
            edges=[],
            image_asset="",
            image_prompt="",
            notes="",
            citations=[],
        ),
    )
    # A slide the professor builds by hand starts with its title and the deck's header, without other decoration.
    slide.elements = [obj for index, obj in enumerate(slide.elements) if not index or obj.locked]
    return slide


def default_theme(style: str) -> Theme:
    themes = {
        # Deep ink on white with one teal accent, after the user's favourite Beamer deck.
        "clean": Theme(
            name="Clean",
            ink="#10233E",
            accent="#00756D",
            background="#FFFFFF",
            heading_size=34,
            body_size=22,
            frame="plain",
        ),
        "seminar": Theme(name="Seminar", font="Georgia", accent="#214B61", background="#F9FCFD", heading_size=36),
        "high-contrast": Theme(
            name="High Contrast", accent="#351576", ink="#121212", background="#FFFFFF", heading_size=38, body_size=25
        ),
    }
    return themes.get(style, Theme())
