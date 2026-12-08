"""Deterministic academic layouts. Model output supplies content and diagram topology only."""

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


class OutlineItem(Spec):
    title: Short
    objective: Body
    layout: Layout


class Outline(Spec):
    objectives: list[Short]
    items: list[OutlineItem]


class Batch(Spec):
    slides: list[SlideDraft]


class GenerationRequest(Spec):
    topic: str = Field(min_length=1, max_length=600)
    slide_count: int = Field(default=12, ge=1, le=100)
    duration: int = Field(default=50, ge=5, le=480)
    level: str = Field(default="Undergraduate", max_length=120)
    objectives: Body = ""
    instructions: Body = ""
    style: str = Field(default="", max_length=1500)
    notes: str = Field(default="Include teaching cues and examples.", max_length=1000)
    image_instructions: str = Field(default="", max_length=1000)
    allow_images: bool = False
    paired_visuals: bool = False
    review_outline: bool = False
    personalize: bool = True
    quality_check: bool = True


def layout_slide(deck: DeckSpec, draft: SlideDraft, *, image_id=None, slide_id=None) -> Slide:
    theme = deck.theme
    title = draft.title.strip()[:150]
    cover = draft.layout in ("title", "section")
    sx, sy = deck.width / 13.333333, deck.height / 7.5
    heading = Style(font=theme.font, color=theme.accent, bold=True, size=theme.heading_size + (8 if cover else 0))
    body = Style(font=theme.font, color=theme.ink, size=theme.body_size)
    compact = body.model_copy(update={"size": min(17, body.size)})

    def bounds(x, y, w, h):
        return {"x": x * sx, "y": y * sy, "width": w * sx, "height": h * sy}

    primary = Text(
        **(bounds(0.90, 1.62, 11.55, 1.55) if cover else bounds(0.66, 0.53, 12.0, 1.0)),
        text=title,
        style=heading,
    )
    elements = [primary]
    has_visual = bool(image_id or draft.nodes or draft.code or draft.latex or draft.table or draft.series or draft.secondary)
    if draft.points:
        position = bounds(0.93, 3.38, 10.9, 2.55) if cover else bounds(0.72, 1.85, 5.50 if has_visual else 11.85, 4.92)
        elements.append(Text(**position, text="\n".join(draft.points)[:2200], bullets=not cover, style=body))
    x, width = (6.52, 6.10) if draft.points and not cover else (0.75, 11.85)
    if cover:
        x, width = (8.3, 4.35) if has_visual else (0.93, 11)
        if draft.points and has_visual:
            elements[-1].width = 6.9 * sx
    content_y, content_h = (3.42, 3.30) if cover else (1.83, 4.95)
    visual_types = [
        (kind, payload)
        for kind, payload in [
            ("image", image_id),
            ("diagram", draft.nodes),
            ("code", draft.code),
            ("equation", draft.latex),
            ("table", draft.table),
            ("chart", draft.series),
            ("secondary", draft.secondary),
        ]
        if payload
    ]
    if visual_types:
        block_height = (content_h - 0.20 * (len(visual_types) - 1)) / len(visual_types)
        for index, (kind, payload) in enumerate(visual_types):
            block = bounds(x, content_y + index * (block_height + 0.20), width, block_height)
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
                    style=compact.model_copy(update={"fill": "#F2ECEF"}),
                )
                line_height = compact.size * 1.30 / 72
                obj.height = min(obj.height, (0.32 + line_height * (payload.count("\n") + 1)) * sy)
            elif kind == "equation":
                obj = Equation(**block, latex=payload, style=body)
            elif kind == "table":
                obj = Table(**block, rows=payload, style=compact)
                obj.height = min(obj.height, (0.28 + 0.54 * len(obj.rows)) * sy)
            elif kind == "chart":
                obj = Chart(**block, categories=draft.categories, series=payload, style=compact.model_copy(update={"size": 12}))
            else:
                obj = Text(**block, text="\n".join(payload)[:2200], bullets=True, style=body)
            elements.append(obj)
    citations = [Citation(source_id=value.source_id, location=value.location) for value in draft.citations]
    identifiers = {"id": slide_id} if slide_id else {}
    return Slide(
        **identifiers, title=title, layout=draft.layout, notes=draft.notes[:6000], elements=elements, citations=citations
    )


def blank_slide(deck: DeckSpec, title: str = "Untitled slide") -> Slide:
    return layout_slide(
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


def default_theme(style: str) -> Theme:
    themes = {
        "seminar": Theme(name="Seminar", font="Georgia", accent="#214B61", background="#F9FCFD", heading_size=36),
        "high-contrast": Theme(name="High Contrast", accent="#351576", ink="#121212", heading_size=38, body_size=25),
    }
    return themes.get(style, Theme())
