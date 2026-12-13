"""Deterministic checks shared by generation, the editor and export."""

import math
from itertools import combinations

from app.powerpoint.preview import Canvas
from app.powerpoint.schema import Code, DeckSpec, Line, RichText, Text


def inspect_deck(deck: DeckSpec) -> list[dict]:
    issues: list[dict] = []
    canvas = Canvas(deck)
    for number, slide in enumerate(deck.slides, 1):

        def warn(message, element=None, slide_number=number):
            issues.append({"slide": slide_number, "element_id": str(element.id) if element else None, "message": message})

        if not slide.title.strip():
            warn("This slide has no title.")
        for element in slide.elements:
            angle = math.radians(element.rotation)
            width = abs(element.width * math.cos(angle)) + abs(element.height * math.sin(angle))
            height = abs(element.width * math.sin(angle)) + abs(element.height * math.cos(angle))
            center_x = element.x + element.width / 2
            center_y = element.y + element.height / 2
            if (
                center_x - width / 2 < -0.01
                or center_y - height / 2 < -0.01
                or center_x + width / 2 > deck.width + 0.01
                or center_y + height / 2 > deck.height + 0.01
            ):
                warn("An object extends beyond the slide.", element)
            if isinstance(element, (Text, RichText, Code)):
                content = "".join(run.text for run in element.runs) if isinstance(element, RichText) else element.text
                size = element.style.size
                if size < 14 and content:
                    warn("Text is smaller than 14 pt.", element)
                if not content.strip():
                    warn("A text box is empty.", element)
                # Measured with the font's own metrics, as the exporter lays the text out (preview.py).
                needed = canvas.needed(element)
                if needed is not None and needed > element.height + 0.04:
                    warn("Text may overflow its box.", element)
        for left, right in combinations(slide.elements, 2):
            if left.allow_overlap or right.allow_overlap or isinstance(left, Line) or isinstance(right, Line):
                continue
            w = min(left.x + left.width, right.x + right.width) - max(left.x, right.x)
            h = min(left.y + left.height, right.y + right.height) - max(left.y, right.y)
            if w > 0.02 and h > 0.02 and w * h > min(left.width * left.height, right.width * right.height) * 0.18:
                warn("Two objects overlap. Mark intentional overlaps in the inspector.", right)
    return issues[:200]
