"""Export Gamma layouts from their native PowerPoint package, with editable ProfPilot repairs where needed."""

import asyncio
import io
import re
import unicodedata
from copy import deepcopy

from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from app.powerpoint.assets import normalize_image
from app.powerpoint.imports import _deck, read_objects
from app.powerpoint.legacy_design import element_copy, readable_slide, slide_copy
from app.powerpoint.render import render_powerpoint
from app.powerpoint.schema import DeckSpec, Table

NS_RELATIONSHIPS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
FILLER = frozenset("a an the to of in on at for and or from by with this that its it as is are be was were".split())
LIST_MARKER = re.compile(r"(?m)^\s*(?:\(?[a-e][.)]|\d+[.)]|[•▪])\s+")
VALUE = re.compile(r"\d+(?:[.,:]\d+)*(?:%)?")
ARITHMETIC = re.compile(r"[=÷×<>≤≥]")


def normalized(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold().replace("’", "'")
    return LIST_MARKER.sub("", value)


def equivalent_copy(authored: list[str], native: list[str]) -> bool:
    """Accept rearranged copy, repeated labels, and changes in punctuation or capitalization."""

    def groups(lines):
        return [normalized(line) for line in lines if line.strip() and not line.strip().isdigit()]

    expected, actual = map(groups, (authored, native))
    if not expected or not actual:
        return False

    def words(line):
        return set(re.findall(r"[^\W_]+", line)) - FILLER

    if words(expected[0]) != words(actual[0]):
        return False
    before, after = "\n".join(expected), "\n".join(actual)
    if set(VALUE.findall(before)) != set(VALUE.findall(after)):
        return False
    # A new expression can change the claim even when it contains the same numbers.
    if {line for line in actual if ARITHMETIC.search(line)} != {line for line in expected if ARITHMETIC.search(line)}:
        return False
    authored_words = words(before)
    if authored_words - words(after):
        return False
    # Preserve the order inside each statement even when Gamma rearranges the locations of the cards.
    protected = re.compile(r"\b(?:not|only|never|without|unless|correct|answer|false|always|must)\b")

    def phrase(line):
        return " " + " ".join(token for token in re.findall(r"[^\W_]+", line) if token not in FILLER) + " "

    approved = phrase(before)
    return all(
        phrase(line) in approved for line in actual if len(line.split()) > 4 or VALUE.search(line) or protected.search(line)
    )


def split_table(lines: list[str]) -> tuple[list[str], list[list[str]]]:
    """Recover a source data table from older decks where the import flattened rows into text."""
    rows = [[cell.strip() for cell in line.split(" | ")] for line in lines[1:] if " | " in line]
    if not 2 <= len(rows) <= 20 or not 2 <= len(rows[0]) <= 12 or any(len(row) != len(rows[0]) for row in rows):
        return lines, []
    if any(len(cell) > 250 for row in rows for cell in row):
        return lines, []
    return [line for line in lines if " | " not in line], rows


def prepare_export(deck: DeckSpec, original: bytes, asset_id):
    source, pictures, _ = read_objects(original, "Gamma PowerPoint.pptx", asset_id)
    if len(source.slides) != len(deck.slides) or (source.width, source.height) != (deck.width, deck.height):
        return None
    kept = set()
    slides = []
    for index, (saved, designed) in enumerate(zip(deck.slides, source.slides, strict=True)):
        lines = [line.strip() for text in slide_copy(saved) for line in text.splitlines() if line.strip()]
        native = [line.strip() for text in slide_copy(designed) for line in text.splitlines() if line.strip()]
        if equivalent_copy(lines, native) and all(
            item.x >= -0.02
            and item.y >= -0.02
            and item.x + item.width <= deck.width + 0.02
            and item.y + item.height <= deck.height + 0.02
            for item in designed.elements
            if element_copy(item)
        ):
            kept.add(index)
            slides.append(saved.model_copy(update={"elements": []}))
            continue

        lines, rows = split_table(lines or [saved.title or deck.title])
        if not rows:
            rows = next((item.rows for item in saved.elements if isinstance(item, Table)), [])
        slides.append(readable_slide(deck, saved.model_copy(update={"elements": designed.elements}), lines, rows))

    fallback = deck.model_copy(update={"slides": slides})
    assets = {}
    for asset_id in fallback.images():
        _, blob = pictures[asset_id]
        content, mime, width, height = normalize_image(blob)
        assets[asset_id] = ({"mime": mime, "width": width, "height": height}, content)
    return fallback, assets, kept


def merge_powerpoints(original: bytes, repaired: bytes, kept: set[int]) -> bytes:
    native, fallback = _deck(original), _deck(repaired)
    native.core_properties.title = fallback.core_properties.title
    native.core_properties.subject = fallback.core_properties.subject
    native.core_properties.author = fallback.core_properties.author
    for index, (slide, donor) in enumerate(zip(native.slides, fallback.slides, strict=True)):
        if index not in kept:
            # Repairs contain editable PowerPoint text, tables, shapes, and raster photographs.
            # Resolve each image against the original package so its media stays attached.
            slide.background.fill.solid()
            slide.background.fill.fore_color.rgb = donor.background.fill.fore_color.rgb
            slide._element.set("showMasterSp", "0")
            shape_tree = slide.shapes._spTree
            for shape in list(slide.shapes):
                shape_tree.remove(shape.element)
            for shape in donor.shapes:
                item = deepcopy(shape.element)
                for element in item.iter():
                    for name, relation_id in list(element.attrib.items()):
                        if not name.startswith(NS_RELATIONSHIPS):
                            continue
                        rel = donor.part.rels[relation_id]
                        if rel.reltype != RT.IMAGE or rel.is_external:
                            raise ValueError("A repaired slide has an unsupported PowerPoint relationship.")
                        _, local_id = slide.part.get_or_add_image_part(io.BytesIO(rel.target_part.blob))
                        element.set(name, local_id)
                shape_tree.insert_element_before(item, "p:extLst")
        if donor.has_notes_slide:
            slide.notes_slide.notes_text_frame.text = donor.notes_slide.notes_text_frame.text
    result = io.BytesIO()
    native.save(result)
    return result.getvalue()


async def render_legacy_export(deck: DeckSpec, original: bytes, asset_id) -> bytes | None:
    prepared = await asyncio.to_thread(prepare_export, deck, original, asset_id)
    if not prepared:
        return None
    fallback, assets, kept = prepared
    repaired = await render_powerpoint(fallback, assets)
    return await asyncio.to_thread(merge_powerpoints, original, repaired, kept)
