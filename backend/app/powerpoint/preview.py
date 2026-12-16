"""Draw slides straight from the DeckSpec, so the visual review needs neither LibreOffice nor a browser.

Text is laid out the way the exporter writes it (render-powerpoint.mjs): no autofit, so text longer than its box runs
past the box in PowerPoint, and the same happens here. Lines wrap with the real font's metrics, from Arial or Calibri
when the server has them, else their metric-compatible twins (Liberation Sans, Carlito), else DejaVu Sans, which runs
wider and so errs towards reporting overflow. Charts and diagrams are drawn simply: their placement and size are
exact, their inner details are not.
"""

import io
import math
import re
from functools import lru_cache
from pathlib import Path

import matplotlib
from PIL import Image as PILImage
from PIL import ImageDraw, ImageFont

from app.core.config import settings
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
    Table,
    Text,
)

WIDTH = 1280  # pixels across a rendered slide
LINE = 1.2  # PowerPoint's single line spacing, as a multiple of the font size
FAMILIES = {
    "arial": ["arial", "LiberationSans", "Arimo"],
    "helvetica": ["arial", "LiberationSans", "Arimo"],
    "calibri": ["calibri", "Carlito"],
    "courier new": ["cour", "LiberationMono", "Cousine"],
    "times new roman": ["times", "LiberationSerif", "Tinos"],
}
STYLES = {  # file-name endings: Windows names, then the Liberation and Croscore names
    (False, False): ["", "-Regular"],
    (True, False): ["bd", "b", "-Bold"],
    (False, True): ["i", "-Italic"],
    (True, True): ["bi", "z", "-BoldItalic"],
}


@lru_cache(maxsize=1)
def font_files() -> dict[str, str]:
    folders = [settings.ppt_font_dir, r"C:\Windows\Fonts", "/usr/share/fonts", "/usr/local/share/fonts"]
    folders.append(str(Path.home() / ".fonts"))
    found: dict[str, str] = {}
    for folder in filter(None, folders):
        root = Path(folder)
        if root.is_dir():
            for path in root.rglob("*.tt[fc]"):
                found.setdefault(path.stem.casefold(), str(path))
    bundled = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
    for path in bundled.glob("DejaVu*.ttf"):
        found.setdefault(path.stem.casefold(), str(path))
    return found


@lru_cache(maxsize=64)
def font_path(family: str, bold: bool, italic: bool, mono: bool = False) -> str:
    files = font_files()
    names = FAMILIES.get("courier new" if mono else family.casefold(), FAMILIES["arial"])
    for name in names:
        for ending in STYLES[(bold, italic)]:
            if path := files.get((name + ending).casefold()):
                return path
    fallback = "DejaVuSansMono" if mono else "DejaVuSans"
    suffix = {(True, False): "-Bold", (False, True): "-Oblique", (True, True): "-BoldOblique"}.get((bold, italic), "")
    return files.get((fallback + suffix).casefold()) or files[fallback.casefold()]


@lru_cache(maxsize=256)
def font(family: str, size: float, bold=False, italic=False, mono=False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(font_path(family, bold, italic, mono), max(1.0, size))


def wrap(text: str, face: ImageFont.FreeTypeFont, width: float) -> list[str]:
    """Greedy word wrap, as PowerPoint does; a word longer than the line breaks between characters."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split(" "):
            candidate = f"{line} {word}" if line else word
            if face.getlength(candidate) <= width or not line and not word:
                line = candidate
                continue
            if line:
                lines.append(line)
            line = ""
            while word and face.getlength(word) > width:
                cut = max(1, next((n for n in range(len(word), 0, -1) if face.getlength(word[:n]) <= width), 1))
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    return lines


class Canvas:
    def __init__(self, deck: DeckSpec, width: int = WIDTH):
        self.deck = deck
        self.scale = width / deck.width  # pixels per inch
        self.size = (width, round(deck.height * self.scale))

    def px(self, inches: float) -> float:
        return inches * self.scale

    def pt(self, points: float) -> float:
        return points * self.scale / 72

    def text_block(self, element, text: str, *, bullets=False, mono=False, margin=0.0, bold=None):
        """Lines and their pixel geometry for a text box: (face, lines with indents, line height, inner box)."""
        style = element.style
        face = font(style.font, self.pt(style.size), style.bold if bold is None else bold, style.italic, mono)
        inset = self.pt(margin)
        inner = self.px(element.width) - 2 * inset
        indent = self.pt(style.size) if bullets else 0.0
        lines: list[tuple[str, float, bool]] = []
        paragraphs = [line for line in text.split("\n") if line] if bullets else [text]
        for paragraph in paragraphs:
            for index, line in enumerate(wrap(paragraph, face, max(1.0, inner - indent))):
                lines.append((line, indent, bullets and index == 0))
        return face, lines, self.pt(style.size) * LINE, inset

    def needed(self, element) -> float | None:
        """Inches of height the element's text takes, or None when it has no text to fit."""
        if isinstance(element, Text) and element.text.strip():
            fill = bool(element.style.fill)
            _, lines, height, inset = self.text_block(element, element.text, bullets=element.bullets, margin=14 if fill else 0)
            return (len(lines) * height + 2 * inset) / self.scale
        if isinstance(element, RichText):
            _, lines, height, _ = self.text_block(element, "".join(run.text for run in element.runs))
            return len(lines) * height / self.scale
        if isinstance(element, Code) and element.text.strip():
            _, lines, height, inset = self.text_block(element, element.text, mono=True, margin=6)
            return (len(lines) * height + 2 * inset) / self.scale
        if isinstance(element, Shape) and element.text.strip():
            _, lines, height, inset = self.text_block(element, element.text, margin=8)
            return (len(lines) * height + 2 * inset) / self.scale
        if isinstance(element, Table):
            return sum(self.row_height(element, row) for row in element.rows) / self.scale
        return None

    def row_height(self, table: Table, row: list[str]) -> float:
        """PowerPoint grows a table row to fit its tallest cell, at least to the row height the exporter sets."""
        width = self.px(table.width) / len(row) - 2 * self.pt(4)
        face = font(table.style.font, self.pt(table.style.size), True)
        height = self.pt(table.style.size) * LINE
        tallest = max(len(wrap(cell, face, max(1.0, width))) for cell in row) * height + 2 * self.pt(4)
        return max(self.px(table.height) / len(table.rows), tallest)


FOOTER = 0.36  # inches at the bottom of a slide kept for the slide number and the source line


def contains(outer, inner) -> bool:
    return (
        outer.x <= inner.x + 0.01
        and outer.y <= inner.y + 0.01
        and outer.x + outer.width >= inner.x + inner.width - 0.01
        and outer.y + outer.height >= inner.y + inner.height - 0.01
    )


def room_below(deck: DeckSpec, slide: Slide, element) -> float:
    """Inches the element can grow downwards before it meets other content or the footer."""
    bottom = element.y + element.height
    limit = deck.height - FOOTER
    for other in slide.elements:
        if other.id == element.id or contains(other, element) or contains(element, other):
            continue
        if other.x < element.x + element.width - 0.01 and other.x + other.width > element.x + 0.01 and other.y >= bottom - 0.01:
            limit = min(limit, other.y)
    return max(0.0, limit - bottom)


def overflows(deck: DeckSpec, numbers: set[int] | None = None) -> list[dict]:
    """Text measured with real font metrics that runs past its box, in inspect_deck's format. "blocking" marks
    overflow that reaches other content or the footer, which shows on the slide; the rest only leaves the box short."""
    canvas = Canvas(deck)
    issues = []
    for number, slide in enumerate(deck.slides, 1):
        if numbers is not None and number not in numbers:
            continue
        for element in slide.elements:
            needed = canvas.needed(element)
            if needed is None or needed <= element.height + 0.04:
                continue
            excess = needed - element.height
            blocking = excess > room_below(deck, slide, element) + 0.02
            what = "The table grows" if isinstance(element, Table) else "Text runs"
            where = "into other content or the footer" if blocking else "past its box"
            issues.append(
                {
                    "slide": number,
                    "element_id": str(element.id),
                    "message": f"{what} {excess:.2f} in {where}.",
                    "blocking": blocking,
                    "needed": needed,
                }
            )
    return issues


def draw_text(
    draw: ImageDraw.ImageDraw,
    canvas: Canvas,
    element,
    text: str,
    *,
    bullets=False,
    mono=False,
    margin=0.0,
    valign="top",
    align=None,
    fill_color=None,
    bold=None,
):
    face, lines, height, inset = canvas.text_block(element, text, bullets=bullets, mono=mono, margin=margin, bold=bold)
    left, top = canvas.px(element.x) + inset, canvas.px(element.y) + inset
    inner_w = canvas.px(element.width) - 2 * inset
    inner_h = canvas.px(element.height) - 2 * inset
    total = len(lines) * height
    if valign == "mid":
        top += (inner_h - total) / 2
    align = align or element.style.align
    ink = fill_color or element.style.color
    for index, (line, indent, first) in enumerate(lines):
        y = top + index * height + (height - canvas.pt(element.style.size)) / 2
        span = face.getlength(line)
        x = left + indent
        if align == "center":
            x = left + indent + (inner_w - indent - span) / 2
        elif align == "right":
            x = left + inner_w - span
        if first:
            draw.text((left, y), "•", font=face, fill=ink)
        draw.text((x, y), line, font=face, fill=ink)


def box(canvas: Canvas, element) -> tuple[float, float, float, float]:
    x, y = canvas.px(element.x), canvas.px(element.y)
    return x, y, x + canvas.px(element.width), y + canvas.px(element.height)


def arrow(draw, start, end, ink, width, dashed=False):
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    if dashed:
        length = math.dist(start, end)
        for offset in range(0, math.ceil(length), 5 * width):
            stop = min(length, offset + 3 * width)
            draw.line(
                [(start[0] + d * math.cos(angle), start[1] + d * math.sin(angle)) for d in (offset, stop)],
                fill=ink,
                width=width,
            )
    else:
        draw.line([start, end], fill=ink, width=width)
    size = 4 * width + 4
    left = (end[0] - size * math.cos(angle - 0.4), end[1] - size * math.sin(angle - 0.4))
    right = (end[0] - size * math.cos(angle + 0.4), end[1] - size * math.sin(angle + 0.4))
    draw.polygon([end, left, right], fill=ink)


def mathtext_lines(latex: str) -> list[str]:
    """MathJax LaTeX as lines matplotlib's mathtext can set: environments dropped, rows split, \\text as \\mathrm."""
    body = re.sub(r"\\(?:begin|end)\{(?:aligned|align\*?|gathered|split|cases|array)\}(?:\{[^}]*\})?", "", latex)
    lines = []
    for row in re.split(r"\\\\", body):
        row = re.sub(r"\\(?:text|textrm|textbf|operatorname)\{", r"\\mathrm{", row.replace("&", ""))
        row = row.replace(r"\dfrac", r"\frac").replace(r"\tfrac", r"\frac").replace(r"\!", "")
        if row.strip():
            lines.append(row.strip())
    return lines


def formula_image(latex: str, ink: str) -> PILImage.Image | None:
    from matplotlib.mathtext import math_to_image

    from app.services.pdf_math import _lock

    rows = []
    for line in mathtext_lines(latex)[:8]:
        buffer = io.BytesIO()
        try:
            with _lock:
                math_to_image("$" + line + "$", buffer, dpi=200, format="png", color=ink)
            rows.append(PILImage.open(buffer).convert("RGBA"))
        except (ValueError, RuntimeError, OSError):
            return None
    if not rows:
        return None
    gap = 12
    stacked = PILImage.new("RGBA", (max(r.width for r in rows), sum(r.height for r in rows) + gap * (len(rows) - 1)))
    y = 0
    for row in rows:
        stacked.alpha_composite(row, ((stacked.width - row.width) // 2, y))
        y += row.height + gap
    return stacked


def draw_equation(image, draw, canvas: Canvas, element: Equation):
    formula = formula_image(element.latex, element.style.color)
    left, top, right, bottom = box(canvas, element)
    if formula is None:
        # PowerPoint gets MathJax's rendering, which reads more LaTeX than matplotlib does: mark the place only.
        draw.rectangle([left, top, right, bottom], outline="#B0B0B0", width=1)
        centered_text(draw, canvas, element.style.font, 12, False, "formula", (left, top, right, bottom), "#8C8C8C")
        return
    pad = canvas.px(0.18) if element.style.stroke else 0
    ratio = formula.width / formula.height
    width = max(1, min(right - left - 2 * pad, (bottom - top - 2 * pad) * ratio))
    height = width / ratio
    x, y = left + (right - left - width) / 2, top + (bottom - top - height) / 2
    if pad:
        draw.rectangle([x - pad, y - pad, x + width + pad, y + height + pad], outline=element.style.stroke, width=2)
    image.alpha_composite(formula.resize((max(1, round(width)), max(1, round(height)))), (round(x), round(y)))


def draw_chart(draw, canvas: Canvas, element: Chart, accent: str):
    left, top, right, bottom = box(canvas, element)
    palette = [accent, "#486B8A", "#528078", "#BB742E", "#72609C", "#9A5364"]
    label = font(element.style.font, canvas.pt(min(element.style.size, 28)))
    if element.chart == "pie":
        values = element.series[0].values
        total = sum(values) or 1
        side = min(right - left, bottom - top) * 0.8
        cx, cy = (left + right) / 2, (top + bottom) / 2
        start = -90.0
        for index, value in enumerate(values):
            end = start + 360 * value / total
            draw.pieslice([cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2], start, end, fill=palette[index % 6])
            start = end
        return
    plot_left = left + canvas.pt(40)
    # PowerPoint wraps a category label inside its slot rather than letting it run into the next one, so the
    # preview wraps it too (up to three lines): drawn on one line, long labels read as overlapping to the reviewer.
    slot = (right - plot_left) / len(element.categories)
    wrapped = [wrap(category, label, max(1.0, slot * 0.92))[:3] for category in element.categories]
    line_height = canvas.pt(min(element.style.size, 28)) * LINE
    plot_bottom = bottom - canvas.pt(min(element.style.size, 28) * 1.4) - line_height * max(map(len, wrapped))
    values = [value for series in element.series for value in series.values]
    low, high = min(0.0, *values), max(0.0, *values)
    if element.chart == "threshold":
        low, high = 0.0, 1.0
    span = (high - low) or 1

    def y_of(value):
        return plot_bottom - (value - low) / span * (plot_bottom - top - canvas.pt(10))

    draw.line([(plot_left, y_of(0)), (right, y_of(0))], fill="#8C8C8C", width=1)
    for index, lines in enumerate(wrapped):
        for row, text in enumerate(lines):
            draw.text(
                (plot_left + slot * (index + 0.5) - label.getlength(text) / 2, plot_bottom + 4 + row * line_height),
                text,
                font=label,
                fill="#4C4445",
            )
    shown = element.series[:1] if element.chart == "threshold" else element.series
    if element.chart in ("bar", "threshold"):
        width = slot * 0.6 / len(shown)
        for number, series in enumerate(shown):
            for index, value in enumerate(series.values):
                x = plot_left + slot * index + slot * 0.2 + width * number
                draw.rectangle([x, min(y_of(value), y_of(0)), x + width, max(y_of(value), y_of(0))], fill=palette[number % 6])
    if element.chart == "line" or element.chart == "threshold":
        lines = element.series[1:] if element.chart == "threshold" else element.series
        for number, series in enumerate(lines):
            points = [(plot_left + slot * (index + 0.5), y_of(value)) for index, value in enumerate(series.values)]
            draw.line(points, fill=palette[(number + 2) % 6] if element.chart == "threshold" else palette[number % 6], width=3)


BOLD = 1.1


def estimate(text: str, size: float, weight: float = 1) -> float:
    """diagram.mjs's text width estimate, in inches, so boxes and labels get the sizes the exporter gives them."""
    units = 0.0
    for letter in text:
        if letter in "ilI.,:!' ":
            units += 0.32
        elif letter in "MW@%" or ord(letter) > 255:
            units += 0.92
        else:
            units += 0.66 if letter.isupper() or letter.isdigit() else 0.55
    return units * size * weight / 72


def estimated_lines(text: str, width: float, size: float, weight: float = 1) -> int:
    space = estimate(" ", size, weight)
    total = 0
    for paragraph in text.split("\n"):
        used, lines = 0.0, 1
        for word in paragraph.split():
            span = estimate(word, size, weight)
            if used and used + space + span > width:
                lines, used = lines + 1, 0.0
            if span > width:
                extra = math.ceil(span / width) - 1
                lines += extra
                used = span - extra * width
            else:
                used += (space if used else 0) + span
        total += lines
    return total


def fit_estimate(text: str, width: float, height: float, maximum: float, weight: float = 1) -> float:
    room = max(width, 0.05)

    def fits(size):
        return estimated_lines(text, room, size, weight) * size * 1.22 / 72 <= height

    size = maximum
    while size >= min(8, maximum):
        if fits(size) and all(estimate(word, size, weight) <= room for word in text.split()):
            return size
        size -= 1
    size = maximum
    while size > 6:
        if fits(size):
            return size
        size -= 1
    return min(6, maximum)


def overlapping(a: dict, b: dict, gap: float) -> bool:
    return (
        a["x"] < b["x"] + b["width"] + gap
        and a["x"] + a["width"] + gap > b["x"]
        and a["y"] < b["y"] + b["height"] + gap
        and a["y"] + a["height"] + gap > b["y"]
    )


# These proportions match the editor and the PowerPoint renderer in diagram.mjs.
DIAGRAM_GLYPHS = {
    "client": [(0.06, 0.08, 0.88, 0.62, "outline"), (0.21, 0.80, 0.58, 0.12, "solid")],
    "service": [(0.09, 0.12, 0.82, 0.76, "outline"), (0.12, 0.28, 0.76, 0.09, "solid")],
    "server": [(0.11, 0.12, 0.78, 0.30, "outline"), (0.11, 0.53, 0.78, 0.30, "outline")],
    "database": [
        (0.12, 0.08, 0.76, 0.32, "ellipse"),
        (0.12, 0.57, 0.76, 0.32, "ellipse"),
        (0.12, 0.24, 0.08, 0.48, "solid"),
        (0.80, 0.24, 0.08, 0.48, "solid"),
    ],
    "container": [(0.09, 0.19, 0.82, 0.62, "outline"), (0.29, 0.27, 0.08, 0.46, "solid"), (0.60, 0.27, 0.08, 0.46, "solid")],
    "network": [(0.07, 0.25, 0.86, 0.49, "outline"), (0.23, 0.43, 0.12, 0.12, "solid"), (0.63, 0.43, 0.12, 0.12, "solid")],
    "operator": [(0.31, 0.06, 0.38, 0.36, "ellipse"), (0.14, 0.53, 0.72, 0.39, "solid")],
}


def diagram_zones(boxes, width, height):
    groups = {}
    for item in boxes:
        for depth, name in enumerate(item["groups"]):
            key = tuple(item["groups"][: depth + 1])
            groups.setdefault(key, (name, depth, []))[2].append(item)
    zones = []
    for name, depth, members in sorted(groups.values(), key=lambda group: group[1]):
        padding = 0.07 if depth else 0.13
        left = max(0.01, min(box["x"] for box in members) - padding)
        right = min(width - 0.01, max(box["x"] + box["width"] for box in members) + padding)
        top = max(0.01, min(box["y"] for box in members) - (0.22 if depth else 0.46))
        bottom = min(height - 0.01, max(box["y"] + box["height"] for box in members) + padding)
        zone = {"x": left, "y": top, "width": right - left, "height": bottom - top, "depth": depth}
        title = {
            "x": left + 0.08,
            "y": top + 0.025,
            "width": zone["width"] - 0.16,
            "height": 0.18,
            "text": name,
            "size": fit_estimate(name, zone["width"] - 0.16, 0.18, 11, BOLD),
        }
        if (
            any(box not in members and overlapping(box, zone, 0.02) for box in boxes)
            or any(overlapping(box, title, 0.01) for box in boxes)
            or any(overlapping(other["title"], title, 0.02) for other in zones)
        ):
            continue
        zones.append({**zone, "title": title})
    return zones


def crosses(line, rect):
    first, last = 0, 1
    for start, end, low, high in (
        (line["x1"], line["x2"], rect["x"], rect["x"] + rect["width"]),
        (line["y1"], line["y2"], rect["y"], rect["y"] + rect["height"]),
    ):
        delta = end - start
        if not delta:
            if start < low or start > high:
                return False
            continue
        near, far = (low - start) / delta, (high - start) / delta
        first, last = max(first, min(near, far)), min(last, max(near, far))
    return first <= last


def diagram_geometry(element: Diagram) -> tuple[list[dict], list[dict], list[dict]]:
    """A port of diagramGeometry (frontend/src/lib/powerpoint/diagram.mjs): boxes, connectors and labels, in inches
    from the diagram's top left corner."""
    width, height, size = element.width, element.height, element.style.size
    columns = max(node.column for node in element.nodes) + 1
    rows = max(node.row for node in element.nodes) + 1
    group_depth = max(len(node.groups) for node in element.nodes)
    architecture = (
        group_depth
        or any(node.kind in DIAGRAM_GLYPHS for node in element.nodes)
        or any(edge.step or edge.flow == "control" for edge in element.edges)
    )

    def layout(graph_height, across, down):
        w = across * width / columns  # As diagram.mjs: the shares of its column and row a box takes.
        inset = min(group_depth * 0.23, graph_height * 0.16)
        body_height = graph_height - inset
        h = min(0.97, down * body_height / rows)

        def icon_space(node):
            return 0.48 if node.kind in DIAGRAM_GLYPHS and w >= 0.95 and h >= 0.40 else 0

        font_size = min(fit_estimate(node.label, w - 0.16 - icon_space(node), h - 0.09, size, BOLD) for node in element.nodes)
        boxes = {
            node.id: {
                "id": node.id,
                "label": node.label,
                "row": node.row,
                "x": (node.column + 0.5) * width / columns - w / 2,
                "y": inset + (node.row + 0.5) * body_height / rows - h / 2,
                "groups": node.groups,
                "kind": node.kind,
                "icon_space": icon_space(node),
                "width": w,
                "height": h,
                "size": font_size,
                "highlight": bool(re.match(r"^affected(?: component| boundary)?\s*:", node.label, re.I)),
            }
            for node in element.nodes
        }
        lines = []
        for edge in element.edges:
            start, end = boxes[edge.source], boxes[edge.target]
            x, y = start["x"] + start["width"] / 2, start["y"] + start["height"] / 2
            dx, dy = end["x"] - start["x"], end["y"] - start["y"]
            ratio = max(abs(dx) * 2 / start["width"], abs(dy) * 2 / start["height"]) or 1
            lines.append(
                {"edge": edge, "x1": x + dx / ratio, "y1": y + dy / ratio, "x2": x + dx - dx / ratio, "y2": y + dy - dy / ratio}
            )
        zones = diagram_zones(list(boxes.values()), width, graph_height)
        labels, deferred = [], []
        for index, line in enumerate(lines):
            edge = line["edge"]
            text = f"{edge.step}. {edge.label}".strip() if edge.step else edge.label
            if not text.strip():
                continue
            label_size = min(13, size)
            w = min(width, 2.55, max(0.44, estimate(text, label_size) + 0.16))
            h = max(0.27, estimated_lines(text, w - 0.1, label_size) * label_size * 1.25 / 72 + 0.06)
            mx, my = (line["x1"] + line["x2"]) / 2, (line["y1"] + line["y2"]) / 2
            horizontal = abs(line["y2"] - line["y1"]) <= abs(line["x2"] - line["x1"])

            def position(x, y, w=w, h=h):
                return {"x": max(0, min(width - w, x)), "y": y, "width": w, "height": h}

            above, below = position(mx - w / 2, my - h - 0.06), position(mx - w / 2, my + 0.07)
            right, left = position(mx + 0.13, my - h / 2), position(mx - w - 0.13, my - h / 2)
            source = boxes[line["edge"].source]
            same_row = source["row"] == boxes[line["edge"].target]["row"]
            if same_row:
                candidates = [
                    above,
                    position(mx - w / 2, source["y"] - h - 0.10),
                    below,
                    position(mx - w / 2, source["y"] + source["height"] + 0.10),
                    right,
                    left,
                ]
            else:
                candidates = [above, below, right, left] if horizontal else [right, left, above, below]
            if architecture and not same_row:
                for t in (0.34, 0.66):
                    x = line["x1"] + (line["x2"] - line["x1"]) * t
                    y = line["y1"] + (line["y2"] - line["y1"]) * t
                    candidates.extend([position(x + 0.14, y + 0.06), position(x - w - 0.14, y - h - 0.06)])
            place = next(
                (
                    rect
                    for rect in candidates
                    if rect["y"] >= 0
                    and rect["y"] + h <= graph_height
                    and not any(overlapping(box, rect, 0.08) for box in boxes.values())
                    and not any(overlapping(label, rect, 0.05) for label in labels)
                    and not any(overlapping(zone["title"], rect, 0.04) for zone in zones)
                    and (not architecture or not any(crosses(other, rect) for other in lines))
                ),
                None,
            )
            if place:
                labels.append({**place, "text": text, "size": label_size})
            else:
                deferred.append((line, index, mx))
        return list(boxes.values()), lines, labels, deferred

    def build(across, down):
        """The diagram with these box shares, captions that fit nowhere moved to a numbered legend; also how many
        moved and the height left for the boxes."""
        boxes, lines, labels, deferred = layout(height, across, down)
        if not deferred:
            return boxes, lines, labels, 0, height
        legend_columns = max(1, math.floor(width / 2))  # As diagram.mjs: rows for the captions that moved.
        legend_height = min(height * 0.46, max(0.42, math.ceil(len(deferred) / legend_columns) * 0.34))
        graph_height = height - legend_height
        boxes, lines, labels, deferred = layout(graph_height, across, down)
        cell_w = width / legend_columns
        cell_h = (legend_height - 0.04) / max(1, math.ceil(len(deferred) / legend_columns))
        for slot, (line, _, _) in enumerate(deferred):
            edge = line["edge"]
            number = edge.step or slot + 1
            text = f"{number}. {edge.label}".strip()
            labels.append(
                {
                    "text": text,
                    "size": fit_estimate(text, cell_w - 0.14, cell_h - 0.02, min(12, size)),
                    "x": (slot % legend_columns) * cell_w,
                    "y": graph_height + 0.04 + (slot // legend_columns) * cell_h,
                    "width": cell_w - 0.06,
                    "height": cell_h,
                    "legend": True,
                }
            )
            # As diagram.mjs: only a straight connector's gap limits its marker.
            level, upright = abs(line["y2"] - line["y1"]) < 0.01, abs(line["x2"] - line["x1"]) < 0.01
            marker_w = min(0.22, 0.9 * abs(line["x2"] - line["x1"]) or 0.22) if level else 0.22
            marker_h = min(0.19, 0.9 * abs(line["y2"] - line["y1"]) or 0.19) if upright else 0.19
            spots = []
            for fraction in (0.5, 0.35, 0.65, 0.25, 0.75):
                x = line["x1"] + (line["x2"] - line["x1"]) * fraction
                y = line["y1"] + (line["y2"] - line["y1"]) * fraction
                spots.append(
                    {
                        "x": max(0, min(width - marker_w, x - marker_w / 2)),
                        "y": max(0, y - marker_h / 2),
                        "width": marker_w,
                        "height": marker_h,
                    }
                )
            spot = next(
                (
                    rect
                    for rect in spots
                    if not any(not label.get("legend") and overlapping(label, rect, 0.03) for label in labels)
                    and not any(overlapping(box, rect, 0.01) for box in boxes)
                ),
                spots[0],
            )
            labels.append(
                {
                    **spot,
                    "text": str(number),
                    "size": min(9, marker_w * 48, marker_h * 55),
                    "marker": True,
                }
            )
        return boxes, lines, labels, len(deferred), graph_height

    # As diagram.mjs: try other box shares and keep the largest label that moves no more captions into the legend
    # and leaves a visible connector across each gap that one runs straight through.
    nodes = {node.id: node for node in element.nodes}

    def straight(same: str, other: str) -> bool:
        return any(
            edge.source in nodes
            and edge.target in nodes
            and getattr(nodes[edge.source], same) == getattr(nodes[edge.target], same)
            and getattr(nodes[edge.source], other) != getattr(nodes[edge.target], other)
            for edge in element.edges
        )

    across_gap = 0.3 if straight("row", "column") else 0.12
    down_gap = 0.14 if straight("column", "row") else 0.08
    base = best = build(0.78, 0.58)
    for across in (0.66, 0.78, 0.86):
        if columns > 1 and (1 - across) * width / columns < across_gap:
            continue
        for down in (0.58, 0.66, 0.74, 0.82):
            graph = build(across, down)
            if rows > 1 and (1 - down) * graph[4] / rows < down_gap or graph[3] > base[3]:
                continue
            size_now, size_best = graph[0][0]["size"], best[0][0]["size"]
            if size_now > size_best or size_now == size_best and graph[3] < best[3]:
                best = graph
    return best[0], best[1], best[2]


def centered_text(draw, canvas: Canvas, family: str, size: float, bold: bool, text: str, rect, ink, align="center"):
    face = font(family, canvas.pt(size), bold)
    left, top, right, bottom = rect
    lines = wrap(text, face, max(1.0, right - left))
    height = canvas.pt(size) * LINE
    y = (top + bottom) / 2 - len(lines) * height / 2
    for index, line in enumerate(lines):
        x = left if align == "left" else (left + right) / 2 - face.getlength(line) / 2
        draw.text((x, y + index * height), line, font=face, fill=ink)


def draw_diagram(draw, canvas: Canvas, element: Diagram):
    boxes, lines, labels = diagram_geometry(element)
    left, top = canvas.px(element.x), canvas.px(element.y)

    def rect(item):
        x, y = left + canvas.px(item["x"]), top + canvas.px(item["y"])
        return x, y, x + canvas.px(item["width"]), y + canvas.px(item["height"])

    ink = element.style.stroke or element.style.color
    zones = diagram_zones(boxes, element.width, element.height)
    for zone in zones:
        draw.rectangle(rect(zone), fill="#E2F0F3" if zone["depth"] else "#F1F7FB", outline="#65869C")
    for line in lines:
        start = (left + canvas.px(line["x1"]), top + canvas.px(line["y1"]))
        end = (left + canvas.px(line["x2"]), top + canvas.px(line["y2"]))
        arrow(draw, start, end, ink, 2, dashed=line["edge"].flow == "control")
    for zone in zones:
        title = zone["title"]
        centered_text(draw, canvas, element.style.font, title["size"], True, title["text"], rect(title), "#24455A", "left")
    for item in boxes:
        fill = "#086C71" if item["highlight"] else element.style.fill or ("#EAF3F7" if item["icon_space"] else "#F5EDF0")
        accent = "#FFFFFF" if item["highlight"] else ink
        draw.rounded_rectangle(rect(item), radius=canvas.px(0.12), fill=fill, outline="#086C71" if item["highlight"] else ink)
        x0, y0, x1, y1 = rect(item)
        if item["icon_space"]:
            size = canvas.px(min(0.34, item["height"] * 0.72))
            x_start, y_start = x0 + canvas.px(0.085), (y0 + y1 - size) / 2
            for x, y, w, h, kind in DIAGRAM_GLYPHS[item["kind"]]:
                bounds = (x_start + x * size, y_start + y * size, x_start + (x + w) * size, y_start + (y + h) * size)
                if kind == "ellipse":
                    draw.ellipse(bounds, outline=accent)
                else:
                    draw.rectangle(bounds, outline=accent, fill=accent if kind == "solid" else fill)
        centered_text(
            draw,
            canvas,
            element.style.font,
            item["size"],
            True,
            item["label"],
            (x0 + canvas.px(item["icon_space"]) + canvas.pt(4), y0, x1 - canvas.pt(4), y1),
            "#FFFFFF" if item["highlight"] else element.style.color,
        )
    for label in labels:
        area_ = rect(label)
        if label.get("marker"):
            draw.rectangle(area_, fill="#FFFFFF")
        centered_text(
            draw,
            canvas,
            element.style.font,
            label["size"],
            bool(label.get("marker")),
            label["text"],
            area_,
            "#17293B" if label.get("marker") else element.style.color,
            "left" if label.get("legend") else "center",
        )


def draw_table(draw, canvas: Canvas, element: Table, accent: str):
    left, top = canvas.px(element.x), canvas.px(element.y)
    width = canvas.px(element.width) / len(element.rows[0])
    face_bold = font(element.style.font, canvas.pt(element.style.size), True)
    face = font(element.style.font, canvas.pt(element.style.size))
    height = canvas.pt(element.style.size) * LINE
    inset = canvas.pt(4)
    y = top
    for number, row in enumerate(element.rows):
        row_h = canvas.row_height(element, row)
        fill = (element.style.stroke or accent) if number == 0 else "#FFFFFF" if number % 2 else "#E4E4E4"
        for index, cell in enumerate(row):
            x = left + index * width
            draw.rectangle([x, y, x + width, y + row_h], fill=fill, outline="#8C8C8C")
            face_now = face_bold if number == 0 else face
            lines = wrap(cell, face_now, max(1.0, width - 2 * inset))
            start = y + (row_h - len(lines) * height) / 2
            for line_number, line in enumerate(lines):
                offset = {
                    "center": (width - 2 * inset - face_now.getlength(line)) / 2,
                    "right": width - 2 * inset - face_now.getlength(line),
                }.get(element.style.align, 0)
                draw.text(
                    (x + inset + offset, start + line_number * height),
                    line,
                    font=face_now,
                    fill="#FFFFFF" if number == 0 else element.style.color,
                )
        y += row_h


def draw_image(image, canvas: Canvas, element: Image, images: dict):
    item = images.get(element.asset_id) or images.get(str(element.asset_id))
    left, top, right, bottom = box(canvas, element)
    if not item:
        ImageDraw.Draw(image).rectangle([left, top, right, bottom], fill="#D9D9D9")
        return
    picture = PILImage.open(io.BytesIO(item[1])).convert("RGBA")
    width, height = right - left, bottom - top
    ratio = picture.width / picture.height
    if element.fit == "contain":
        w = min(width, height * ratio)
        h = w / ratio
        image.alpha_composite(
            picture.resize((max(1, round(w)), max(1, round(h)))), (round(left + (width - w) / 2), round(top + (height - h) / 2))
        )
    elif element.fit == "cover":
        scale = max(width / picture.width, height / picture.height)
        resized = picture.resize((max(1, round(picture.width * scale)), max(1, round(picture.height * scale))))
        x, y = (resized.width - width) / 2, (resized.height - height) / 2
        image.alpha_composite(resized.crop((round(x), round(y), round(x + width), round(y + height))), (round(left), round(top)))
    else:
        image.alpha_composite(picture.resize((max(1, round(width)), max(1, round(height)))), (round(left), round(top)))


def render_slide(deck: DeckSpec, slide: Slide, number: int, images: dict, width: int = WIDTH) -> bytes:
    canvas = Canvas(deck, width)
    image = PILImage.new("RGBA", canvas.size, slide.background or deck.theme.background)
    draw = ImageDraw.Draw(image)
    accent = deck.theme.accent
    for element in slide.elements:
        if isinstance(element, Text):
            left, top, right, bottom = box(canvas, element)
            if element.style.fill:
                draw.rectangle([left, top, right, bottom], fill=element.style.fill)
            draw_text(
                draw,
                canvas,
                element,
                element.text,
                bullets=element.bullets,
                margin=14 if element.style.fill else 0,
                valign="mid" if element.style.fill else "top",
            )
        elif isinstance(element, RichText):
            draw_text(draw, canvas, element, "".join(run.text for run in element.runs))
        elif isinstance(element, Code):
            left, top, right, bottom = box(canvas, element)
            draw.rectangle([left, top, right, bottom], fill=element.style.fill or None, outline=element.style.stroke, width=2)
            draw_text(draw, canvas, element, element.text, mono=True, margin=6)
        elif isinstance(element, Shape):
            outline = element.style.stroke or element.style.color
            shape_box = box(canvas, element)
            fill = element.style.fill or "#F5EDF0"
            if element.shape == "ellipse":
                draw.ellipse(shape_box, fill=fill, outline=outline, width=2)
            elif element.shape == "roundRect":
                draw.rounded_rectangle(shape_box, radius=canvas.px(0.15), fill=fill, outline=outline, width=2)
            elif element.shape == "diamond":
                left, top, right, bottom = shape_box
                draw.polygon(
                    [
                        ((left + right) / 2, top),
                        (right, (top + bottom) / 2),
                        ((left + right) / 2, bottom),
                        (left, (top + bottom) / 2),
                    ],
                    fill=fill,
                    outline=outline,
                )
            else:
                draw.rectangle(shape_box, fill=fill, outline=outline, width=2)
            if element.text:
                draw_text(draw, canvas, element, element.text, margin=8, valign="mid")
        elif isinstance(element, Line):
            left, top, right, bottom = box(canvas, element)
            start = (right if element.flip_x else left, bottom if element.flip_y else top)
            end = (left if element.flip_x else right, top if element.flip_y else bottom)
            ink = element.style.stroke or element.style.color
            if element.arrow:
                arrow(draw, start, end, ink, 2)
            else:
                draw.line([start, end], fill=ink, width=2)
        elif isinstance(element, Image):
            draw_image(image, canvas, element, images)
            draw = ImageDraw.Draw(image)
        elif isinstance(element, Equation):
            draw_equation(image, draw, canvas, element)
            draw = ImageDraw.Draw(image)
        elif isinstance(element, Table):
            draw_table(draw, canvas, element, accent)
        elif isinstance(element, Chart):
            draw_chart(draw, canvas, element, accent)
        elif isinstance(element, Diagram):
            draw_diagram(draw, canvas, element)
    footer = "#655C64"
    if deck.theme.slide_numbers:
        face = font(deck.theme.font, canvas.pt(9))
        draw.text(
            (canvas.px(deck.width - 0.21) - face.getlength(str(number)), canvas.px(deck.height - 0.31)),
            str(number),
            font=face,
            fill=footer,
        )
    titles = {source.id: source.title for source in deck.sources}
    credit = ", ".join(f"{titles.get(c.source_id, '')}, {c.location}" for c in slide.citations)
    if credit:
        # The exporter's source line along the bottom edge (render-powerpoint.mjs), shortened the same way.
        credit = credit if len(credit) <= 220 else credit[:217] + "…"
        draw.text((canvas.px(0.3), canvas.px(deck.height - 0.30)), credit, font=font(deck.theme.font, canvas.pt(8)), fill=footer)
    output = io.BytesIO()
    image.convert("RGB").save(output, "JPEG", quality=85)
    return output.getvalue()


def render_slides(deck: DeckSpec, images: dict, numbers: list[int], width: int = WIDTH) -> list[tuple[int, bytes]]:
    """JPEG renders of the given 1-based slides."""
    return [(number, render_slide(deck, deck.slides[number - 1], number, images, width)) for number in numbers]
