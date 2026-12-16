"""Keep authored text readable when exporting older decks from their stored PowerPoint."""

from app.core.errors import AIServiceError
from app.powerpoint.layouts import OPTION, fit_size, table_height, tint
from app.powerpoint.preview import Canvas, contains, overflows
from app.powerpoint.schema import (
    Chart,
    Code,
    DeckSpec,
    Diagram,
    Equation,
    Image,
    Line,
    RichText,
    Shape,
    Slide,
    Style,
    Table,
    Text,
)


def chart_copy(categories, data) -> list[str]:
    return [
        f"{series.name}: "
        + ", ".join(f"{label} = {str(value).removesuffix('.0')}" for label, value in zip(categories, series.values, strict=False))
        for series in data
    ]


def diagram_copy(nodes, edges) -> list[str]:
    labels = {node.id: node.label for node in nodes}
    connections = [
        f"{labels[edge.source]} → {labels[edge.target]} {edge.label}".strip()
        for edge in edges
        if edge.source in labels and edge.target in labels
    ]
    connected = {endpoint for edge in edges for endpoint in (edge.source, edge.target)}
    return [*connections, *(label for node, label in labels.items() if node not in connected)]


def element_copy(element) -> list[str]:
    if isinstance(element, (Text, Shape, Code)):
        return [element.text] if element.text.strip() else []
    if isinstance(element, RichText):
        return ["".join(run.text for run in element.runs)]
    if isinstance(element, Table):
        return [" | ".join(row) for row in element.rows]
    if isinstance(element, Equation):
        return [element.latex]
    if isinstance(element, Chart):
        return chart_copy(element.categories, element.series)
    if isinstance(element, Diagram):
        return diagram_copy(element.nodes, element.edges)
    return []


def slide_copy(slide: Slide) -> list[str]:
    return [line for obj in slide.elements for line in element_copy(obj)]


def design_has_clipping(deck: DeckSpec, slide: Slide) -> bool:
    if overflows(deck.model_copy(update={"slides": [slide]})):
        return True
    canvas = Canvas(deck)
    for index, item in enumerate(slide.elements):
        copy = element_copy(item)
        if not copy:
            continue
        if (
            item.x < -0.01
            or item.y < -0.01
            or item.x + item.width > deck.width + 0.01
            or item.y + item.height > deck.height + 0.01
        ):
            return True
        if isinstance(item, (Text, RichText, Shape, Code)):
            if item.style.size < 14:
                return True
            bullets = isinstance(item, Text) and item.bullets
            margin = 8 if isinstance(item, Shape) else 6 if isinstance(item, Code) else 14 if item.style.fill else 0
            face, _, _, inset = canvas.text_block(item, "", bullets=bullets, mono=isinstance(item, Code), margin=margin)
            width = canvas.px(item.width) - 2 * inset - (canvas.pt(item.style.size) if bullets else 0)
            if any(face.getlength(word) > width for word in " ".join(copy).split()):
                return True
        if isinstance(item, (Text, Shape, Code)):
            background = item.style.fill
            if not background:
                background = next(
                    (
                        behind.style.fill
                        for behind in reversed(slide.elements[:index])
                        if isinstance(behind, Shape) and behind.style.fill and contains(behind, item)
                    ),
                    slide.background or deck.theme.background,
                )
            minimum = 3 if item.style.size >= 18 or item.style.bold and item.style.size >= 14 else 4.5
            if contrast(item.style.color, background) < minimum:
                return True
        for above in slide.elements[index + 1 :]:
            if not (element_copy(above) or isinstance(above, Image) or isinstance(above, Shape) and above.style.fill):
                continue
            # Table/shape frames and pictures imported after a text object can occlude it in the final export.
            width = min(item.x + item.width, above.x + above.width) - max(item.x, above.x)
            height = min(item.y + item.height, above.y + above.height) - max(item.y, above.y)
            if width > 0.06 and height > 0.06:
                return True
    return False


def readable_slide(deck: DeckSpec, slide: Slide, lines: list[str], rows: list[list[str]] | None = None) -> Slide:
    """Recover editable copy when an imported Gamma card has lost text or has a collision."""
    picture = (
        max(
            (obj for obj in slide.elements if isinstance(obj, Image) and not obj.decorative and obj.width * obj.height > 1),
            key=lambda obj: obj.width * obj.height,
            default=None,
        )
        if not rows
        else None
    )
    left = deck.width * 0.06
    content_width = deck.width - 2 * left
    background = deck.theme.background
    # Use the imported colors when they offer sufficient contrast with the slide background.
    ink = deck.theme.ink
    if contrast(ink, background) < 4.5:
        ink = max(("#161616", "#FFFFFF"), key=lambda color: contrast(color, background))
    accent = deck.theme.accent if contrast(deck.theme.accent, background) >= 4.5 else ink
    title_height = deck.height * 0.19
    title, *body = lines
    base = Style(font=deck.theme.font, color=ink)
    heading = Text(
        x=left,
        y=deck.height * 0.07,
        width=content_width,
        height=title_height,
        text=title,
        style=base.model_copy(
            update={
                "size": fit_size(title, content_width, title_height, max(32, deck.theme.heading_size), 18),
                "bold": True,
                "color": accent,
            }
        ),
    )
    canvas = Canvas(deck)
    heading.height = max(0.42, (canvas.needed(heading) or title_height) + 0.16)
    rule_y = heading.y + heading.height + 0.06
    rule = Line(x=left, y=rule_y, width=deck.width * 0.08, height=0.001, arrow=False, style=Style(stroke=accent))
    body_y = rule_y + 0.25
    body_height = deck.height * 0.91 - body_y
    choices = [line for line in body if OPTION.match(line)]
    is_quiz = 2 <= len(choices) <= 4
    items = choices if is_quiz else body
    if not picture and not rows and 2 <= len(items) <= 4 and all(len(line) < 170 and "\n" not in line for line in items):
        panels = []
        panel_top = body_y
        if is_quiz:
            prompt = Text(
                x=left,
                y=body_y,
                width=content_width,
                height=body_height,
                text="\n".join(line for line in body if not OPTION.match(line)),
                style=base.model_copy(update={"size": 20}),
            )
            prompt.height = (canvas.needed(prompt) or 0.2) + 0.12
            panel_top += prompt.height + 0.2
            if prompt.text:
                panels.append(prompt)
        columns = 2 if len(items) == 4 else len(items)
        gap = 0.22
        cell_width = (content_width - gap * (columns - 1)) / columns
        available = deck.height * 0.91 - panel_top
        cell_height = min(2.0, (available - gap) / 2) if len(items) == 4 else min(2.3, available)
        panel_fill = tint(accent, 0.92)
        panel_ink = ink if contrast(ink, panel_fill) >= 4.5 else "#161616"
        for index, line in enumerate(items if cell_height >= 1.25 else []):
            x = left + (index % columns) * (cell_width + gap)
            y = panel_top + (index // columns) * (cell_height + gap)
            panels.append(
                Shape(
                    x=x,
                    y=y,
                    width=cell_width,
                    height=cell_height,
                    shape="rect",
                    allow_overlap=True,
                    style=Style(fill=panel_fill, stroke=panel_fill),
                )
            )
            size = fit_size(line, cell_width - 0.46, cell_height - 0.52, 21, 16)
            panels.append(
                Text(
                    x=x + 0.23,
                    y=y + 0.26,
                    width=cell_width - 0.46,
                    height=cell_height - 0.52,
                    text=line,
                    style=base.model_copy(update={"size": size, "color": panel_ink}),
                )
            )
        candidate = slide.model_copy(update={"background": background, "elements": [heading, rule, *panels]})
        if cell_height >= 1.25 and not design_has_clipping(deck, candidate):
            return candidate
    for image in (picture, None) if picture else (None,):
        width = content_width * 0.58 if image and body else content_width
        content = "\n\n".join(body)
        elements = [heading, rule]
        table_space = table_height(rows, width, 16) if rows else 0
        table_y = body_y
        if content:
            if len(content) > 6000:
                raise AIServiceError("A slide has too much text for the editable PowerPoint. Shorten the lecture copy.")
            text_height = max(body_height * 0.35, body_height - table_space - 0.28) if rows else body_height
            size = fit_size(content, width, text_height, 23, 14)
            box = Text(
                x=left, y=body_y, width=width, height=text_height, text=content, style=base.model_copy(update={"size": size})
            )
            box.height = min(text_height, (canvas.needed(box) or text_height) + 0.12)
            elements.append(box)
            table_y = box.y + box.height + 0.28
        if rows and deck.height * 0.93 > table_y:
            elements.append(
                Table(
                    x=left,
                    y=table_y,
                    width=width,
                    height=min(table_space, deck.height * 0.93 - table_y),
                    rows=rows,
                    style=base.model_copy(update={"size": 16, "fill": background, "stroke": accent}),
                )
            )
        elif rows:
            continue
        if image:
            x = left + content_width * 0.62 if body else left
            elements.append(
                image.model_copy(
                    update={
                        "x": x,
                        "y": body_y,
                        "width": deck.width - left - x,
                        "height": body_height,
                        "rotation": 0,
                        "fit": "contain",
                    }
                )
            )
        recovered = slide.model_copy(update={"background": background, "elements": elements})
        if not design_has_clipping(deck, recovered):
            return recovered
    raise AIServiceError("A slide could not fit its full copy at a readable size. Try a shorter brief or more slides.")


def contrast(first: str, second: str) -> float:
    def luminance(color):
        values = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(
            weight * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
            for weight, v in zip((0.2126, 0.7152, 0.0722), values, strict=True)
        )

    dark, light = sorted((luminance(first), luminance(second)))
    return (light + 0.05) / (dark + 0.05)
