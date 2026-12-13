"""Find the figures in a lecture PDF, so a slide can show the professor's own plot or diagram instead of a new one.

Two kinds are found without any model. Pictures are embedded images. Drawings are groups of vector paths, the way
LaTeX (TikZ, pgfplots) and PowerPoint exports draw plots and diagrams. Template decoration, such as header bars,
footers and logos, repeats on many pages at the same place, so it is left out. A group of straight horizontal and
vertical rules is a table, which the slide writer rebuilds as an editable table instead.
"""

import io
from collections import Counter
from dataclasses import dataclass

import pypdfium2 as pdfium
import pypdfium2.raw as raw
from PIL import Image, ImageStat

Box = tuple[float, float, float, float]  # left, bottom, right, top, in PDF points

MAX_PAGES = 300
PER_PAGE = 2
SCALE = 3.0  # 216 dpi: sharp on a projected slide
MIN_PICTURE = 0.03  # share of the page area
MAX_SHARE = 0.85  # larger is a background or a scanned page
MIN_DRAWING = 0.025
MIN_PATHS = 4
GAP = 0.03  # share of the page width: paths closer than this belong to one drawing
REPEATED = 0.3  # an object at the same place on this share of the pages is part of the template
WIDE = 0.6  # a path wider than this share of the page is a bar, a rule or a block background
LABEL_GAP = 0.035  # share of the page width: text this close to a drawing labels it
WORDS = 18  # a box holding more words than this is a text block or a table, which the writer rebuilds as text
MAX_ASPECT = 5  # a strip this elongated is a flow of boxes, better redrawn as an editable diagram


@dataclass
class Figure:
    page: int  # 1-based
    box: Box
    kind: str  # "picture" or "drawing"
    png: bytes
    width: int
    height: int


def area(box: Box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def union(a: Box, b: Box) -> Box:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def near(a: Box, b: Box, gap: float) -> bool:
    return a[0] - gap <= b[2] and b[0] - gap <= a[2] and a[1] - gap <= b[3] and b[1] - gap <= a[3]


def inside(inner: Box, outer: Box) -> bool:
    return inner[0] >= outer[0] and inner[1] >= outer[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def key(kind: int, box: Box) -> tuple:
    return (kind, *(round(value) for value in box))


def clusters(boxes: list[Box], gap: float) -> list[list[int]]:
    """Group boxes that touch or nearly touch, transitively."""
    parent = list(range(len(boxes)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            if near(boxes[i], boxes[j], gap):
                parent[find(i)] = find(j)
    groups: dict[int, list[int]] = {}
    for index in range(len(boxes)):
        groups.setdefault(find(index), []).append(index)
    return list(groups.values())


def page_objects(page) -> list[tuple[int, Box]]:
    """Top-level paths, pictures and text. Form objects are skipped: Beamer's shadows report unusable bounds."""
    found = []
    for obj in page.get_objects(max_depth=1):
        if obj.type in (raw.FPDF_PAGEOBJ_PATH, raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_TEXT):
            try:
                found.append((obj.type, tuple(obj.get_bounds())))
            except pdfium.PdfiumError:
                continue
    return found


def words(text: str) -> int:
    """Words of three or more letters: labels and numbers on a plot count little, sentences count."""
    return sum(1 for word in text.split() if sum(ch.isalpha() for ch in word) >= 3)


def content_band(objects: list[tuple[int, Box]], height: float, template: set) -> tuple[float, float]:
    """The space between the template's header and footer, so a crop never takes in a bar or a page number."""
    low, high = 0.0, height
    for kind, box in objects:
        if key(kind, box) not in template:
            continue
        if box[3] <= 0.2 * height:
            low = max(low, box[3])
        elif box[1] >= 0.8 * height:
            high = min(high, box[1])
    return low, high


def candidates(
    objects: list[tuple[int, Box]], width: float, height: float, template: set, read=lambda box: ""
) -> list[tuple[str, Box]]:
    page_area = width * height
    texts = [box for kind, box in objects if kind == raw.FPDF_PAGEOBJ_TEXT and box[2] - box[0] < 0.4 * width]
    found: list[tuple[str, Box]] = []
    for kind, box in objects:
        if kind == raw.FPDF_PAGEOBJ_IMAGE and key(kind, box) not in template:
            if MIN_PICTURE <= area(box) / page_area <= MAX_SHARE:
                found.append(("picture", box))
    paths = [
        box
        for kind, box in objects
        if kind == raw.FPDF_PAGEOBJ_PATH
        and key(kind, box) not in template
        and box[2] - box[0] < WIDE * width
        and area(box) < 0.5 * page_area
    ]
    for group in clusters(paths, GAP * width):
        boxes = [paths[index] for index in group]
        if len(boxes) < MIN_PATHS:
            continue
        # Rules are lines with no height or no width. A drawing has at least some shapes or curves.
        shapes = [box for box in boxes if box[2] - box[0] > 1.5 and box[3] - box[1] > 1.5]
        if len(shapes) < 2 or len(shapes) < 0.25 * len(boxes) and len(boxes) >= 8:
            continue
        box = boxes[0]
        for other in boxes[1:]:
            box = union(box, other)
        # Axis labels, node labels and legends are short text next to the drawing, sometimes next to each other.
        for _ in range(3):
            grown = box
            for text in texts:
                # Labels are short; a sentence beside the figure belongs to the slide text, not the figure.
                if text[2] - text[0] < 0.2 * width and near(text, grown, LABEL_GAP * width):
                    grown = union(grown, text)
            if grown == box:
                break
            box = grown
        share = area(box) / page_area
        if not MIN_DRAWING <= share <= MAX_SHARE or box[2] - box[0] < 0.08 * width or box[3] - box[1] < 0.08 * height:
            continue
        found.append(("drawing", box))
    found = [
        (kind, box)
        for kind, box in found
        if max((box[2] - box[0]) / (box[3] - box[1]), (box[3] - box[1]) / (box[2] - box[0])) <= MAX_ASPECT
        and (kind == "picture" or words(read(box)) <= WORDS)
    ]
    # A picture inside a drawing (or the reverse) is one figure.
    merged: list[tuple[str, Box]] = []
    for kind, box in sorted(found, key=lambda item: -area(item[1])):
        for index, (other_kind, other) in enumerate(merged):
            if near(box, other, 0):
                merged[index] = (other_kind, union(other, box))
                break
        else:
            merged.append((kind, box))
    return sorted(merged, key=lambda item: -area(item[1]))[:PER_PAGE]


def blank(image: Image.Image) -> bool:
    return max(ImageStat.Stat(image.convert("L")).stddev) < 6


def find_figures(data: bytes, pages: set[int] | None = None, limit: int = 40) -> list[Figure]:
    """Figures on the given 1-based pages (all pages when None), largest first on each page, in page order."""
    pdf = pdfium.PdfDocument(data)
    try:
        count = min(len(pdf), MAX_PAGES)
        per_page = []
        seen: Counter = Counter()
        for index in range(count):
            page = pdf[index]
            objects = page_objects(page)
            per_page.append((page.get_size(), objects))
            seen.update({key(kind, box) for kind, box in objects if kind != raw.FPDF_PAGEOBJ_TEXT})
        template = {item for item, times in seen.items() if times >= max(3, REPEATED * count)}
        figures: list[Figure] = []
        for index, ((width, height), objects) in enumerate(per_page):
            # The cover carries the university logo, not teaching content.
            if index == 0 and count > 1 or pages is not None and index + 1 not in pages:
                continue
            page = pdf[index]
            text = page.get_textpage()
            try:
                found = candidates(objects, width, height, template, lambda box, text=text: text.get_text_bounded(*box))
            finally:
                text.close()
            if not found:
                continue
            low, high = content_band(objects, height, template)
            rendered = page.render(scale=SCALE).to_pil().convert("RGB")
            for kind, box in found:
                pad = 0.012 * width
                left, bottom = max(0.0, box[0] - pad), max(low, box[1] - pad)
                right, top = min(width, box[2] + pad), min(high, box[3] + pad)
                if top - bottom < 0.08 * height:
                    continue
                crop = rendered.crop(
                    (round(left * SCALE), round((height - top) * SCALE), round(right * SCALE), round((height - bottom) * SCALE))
                )
                if crop.width < 120 or crop.height < 90 or blank(crop):
                    continue
                buffer = io.BytesIO()
                crop.save(buffer, "PNG", optimize=True)
                figures.append(Figure(index + 1, (left, bottom, right, top), kind, buffer.getvalue(), crop.width, crop.height))
                if len(figures) >= limit:
                    return figures
        return figures
    finally:
        pdf.close()
