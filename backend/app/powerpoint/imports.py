"""Inspect Open XML styling and reconstruct supported objects without executing Office content."""

import asyncio
import io
from collections import Counter
from statistics import median
from zipfile import ZipFile

from lxml import etree
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN

from app.core.errors import InvalidInputError
from app.db.supabase import Database
from app.powerpoint.assets import create_asset, verify_office
from app.powerpoint.preview import contains
from app.powerpoint.schema import Chart, DeckSpec, Image, Line, Shape, Slide, Source, Style, Table, Text, Theme
from app.services.document_parsers import PPTX

EMU = 914400
NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
SHAPES = {"rect", "roundRect", "ellipse", "diamond"}


def _deck(data):
    verify_office(data, PPTX)
    try:
        presentation = Presentation(io.BytesIO(data))
        if len(presentation.slides) > 100:
            raise InvalidInputError("PowerPoint import supports up to 100 slides.")
        return presentation
    except InvalidInputError:
        raise
    except (ValueError, KeyError, OSError, etree.XMLSyntaxError) as error:
        raise InvalidInputError("The PowerPoint file could not be read.") from error


def _rgb(color) -> str | None:
    try:
        return "#" + str(color.rgb)
    except (AttributeError, TypeError, ValueError):
        return None


def _theme_tokens(data: bytes) -> dict:
    with ZipFile(io.BytesIO(data)) as archive:
        if "ppt/theme/theme1.xml" not in archive.namelist():
            return {}
        raw = archive.read("ppt/theme/theme1.xml")
    node = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
    colors = {}
    for name in ("accent1", "dk1", "lt1", "dk2", "lt2"):
        match = node.find(f".//a:clrScheme/a:{name}/*", NS)
        if match is not None:
            value = match.get("lastClr") or match.get("val")
            if value and len(value) == 6 and all(char in "0123456789abcdefABCDEF" for char in value):
                colors[name] = "#" + value.upper()
    font = node.find(".//a:minorFont/a:latin", NS)
    return {"colors": colors, "font": font.get("typeface") if font is not None else None}


def infer_style(data: bytes) -> dict:
    presentation = _deck(data)
    try:
        tokens = _theme_tokens(data)
    except etree.XMLSyntaxError as error:
        raise InvalidInputError("The PowerPoint theme could not be read.") from error
    colors = tokens.get("colors", {})
    heading_sizes, body_sizes, text_counts = [], [], []
    fonts, layouts = Counter(), Counter()
    images = notes = code = 0
    for slide in presentation.slides:
        title = slide.shapes.title
        count = 0
        layouts[slide.slide_layout.name] += 1
        notes += slide.has_notes_slide and bool(
            slide.notes_slide.notes_text_frame and slide.notes_slide.notes_text_frame.text.strip()
        )
        for obj in slide.shapes:
            images += obj.shape_type == MSO_SHAPE_TYPE.PICTURE
            if not obj.has_text_frame:
                continue
            for paragraph in obj.text_frame.paragraphs:
                count += bool(paragraph.text.strip())
                code += any(run.font.name in ("Courier New", "Consolas", "Monaco") for run in paragraph.runs)
                for run in paragraph.runs:
                    if run.font.name:
                        fonts[run.font.name] += 1
                    if run.font.size:
                        group = heading_sizes if title is not None and title.shape_id == obj.shape_id else body_sizes
                        group.append(run.font.size.pt)
        text_counts.append(count)
    font = fonts.most_common(1)[0][0] if fonts else tokens.get("font")
    theme = Theme(
        name="Imported academic style",
        font=(font or "Arial")[:200],
        accent=colors.get("accent1", "#830029"),
        ink=colors.get("dk1", "#242125"),
        background=colors.get("lt1", "#FFFFFF"),
        heading_size=max(16, min(56, median(heading_sizes))) if heading_sizes else 32,
        body_size=max(12, min(36, median(body_sizes))) if body_sizes else 22,
    )
    density = median(text_counts) if text_counts else 0
    return {
        "theme": theme.model_dump(mode="json"),
        "dimensions": [presentation.slide_width / EMU, presentation.slide_height / EMU],
        "observations": {
            "slides": len(text_counts),
            "median_text_paragraphs": density,
            "slides_with_notes": notes,
            "images": images,
            "monospace_paragraphs": code,
            "layouts": dict(layouts.most_common(8)),
            "theme_colors": colors,
            "explicit_heading_sizes": len(heading_sizes),
            "explicit_body_sizes": len(body_sizes),
        },
        "suggested_density": "detailed" if density > 7 else "concise" if density < 4 else "balanced",
    }


def _text_style(shape, theme, title) -> Style:
    paragraph = next(iter(shape.text_frame.paragraphs), None)
    run = next(iter(paragraph.runs), None) if paragraph is not None else None
    alignment = (
        {
            PP_ALIGN.CENTER: "center",
            PP_ALIGN.RIGHT: "right",
        }.get(paragraph.alignment, "left")
        if paragraph is not None
        else "left"
    )
    return Style(
        font=(run.font.name or theme.font)[:200] if run else theme.font,
        size=max(6, min(144, run.font.size.pt)) if run and run.font.size else theme.heading_size if title else theme.body_size,
        color=(_rgb(run.font.color) if run else None) or (theme.accent if title else theme.ink),
        bold=bool(run.font.bold) if run and run.font.bold is not None else title,
        italic=bool(run.font.italic) if run else False,
        underline=bool(run.font.underline) if run else False,
        align=alignment,
    )


def read_objects(data: bytes, name: str, asset_id) -> tuple[DeckSpec, dict, list[str]]:
    presentation = _deck(data)
    analysis = infer_style(data)
    theme = Theme.model_validate(analysis["theme"])
    width, height = analysis["dimensions"]
    if not (4 <= width <= 30 and 3 <= height <= 20):
        raise InvalidInputError("The imported slide dimensions exceed the editor's supported range.")
    deck = DeckSpec(
        title=(name.rsplit(".", 1)[0] or "Imported presentation")[:200],
        width=width,
        height=height,
        theme=theme,
        sources=[Source(id=asset_id, title=name[:200], kind="style")],
    )
    images = {}
    warnings = []
    for index, original in enumerate(presentation.slides, 1):
        if len(original.shapes) > 80:
            warnings.append(f"Slide {index}: only the first 80 top-level objects can be imported.")
        title = original.shapes.title
        notes = original.notes_slide.notes_text_frame if original.has_notes_slide else None
        slide = Slide(
            title=(title.text if title is not None else f"Slide {index}")[:250], notes=notes.text[:6000] if notes else ""
        )
        try:
            if original.background.fill.type is not None:
                slide.background = _rgb(original.background.fill.fore_color)
        except (AttributeError, TypeError, ValueError):
            pass
        for obj in list(original.shapes)[:80]:
            x, y, w, h = (getattr(obj, key) / EMU for key in ("left", "top", "width", "height"))
            geometry_name = next(iter(obj.element.xpath("./p:spPr/a:prstGeom/@prst")), "")
            line = obj.shape_type == MSO_SHAPE_TYPE.LINE or geometry_name in ("line", "straightConnector1")
            if line:
                w, h = max(w, 0.001), max(h, 0.001)
            if not (-40 <= x <= 40 and -40 <= y <= 40 and 0 < w <= 40 and 0 < h <= 40):
                warnings.append(f"Slide {index}: an object has unsupported dimensions.")
                continue
            geometry = dict(x=x, y=y, width=w, height=h, rotation=obj.rotation)
            if line:
                transform = next(iter(obj.element.xpath("./p:spPr/a:xfrm")), {})
                line_color = _rgb(obj.line.color) if hasattr(obj, "line") else None
                slide.elements.append(
                    Line(
                        **geometry,
                        type="connector" if obj.shape_type == MSO_SHAPE_TYPE.LINE else "line",
                        flip_x=transform.get("flipH") in ("1", "true"),
                        flip_y=transform.get("flipV") in ("1", "true"),
                        arrow=any(value != "none" for value in obj.element.xpath("./p:spPr/a:ln/a:tailEnd/@type")),
                        style=Style(stroke=line_color or theme.accent),
                    )
                )
            elif obj.shape_type == MSO_SHAPE_TYPE.PICTURE:
                image = obj.image
                if image.ext not in ("png", "jpg", "jpeg", "webp"):
                    warnings.append(f"Slide {index}: {image.ext} picture was omitted.")
                    continue
                from uuid import uuid4

                image_id = uuid4()
                images[image_id] = (image.filename, image.blob)
                slide.elements.append(Image(**geometry, asset_id=image_id, alt=obj.name[:250], fit="cover"))
            elif obj.has_table and 1 <= len(obj.table.rows) <= 20 and 1 <= len(obj.table.columns) <= 12:
                rows = [[cell.text[:250] for cell in row.cells] for row in obj.table.rows]
                slide.elements.append(Table(**geometry, rows=rows, style=Style(font=theme.font, size=16)))
            elif obj.has_chart:
                try:
                    chart = obj.chart
                    chart_type = chart.chart_type.name
                    if not chart_type.startswith(("COLUMN_", "BAR_", "LINE", "PIE")) or len(chart.plots) != 1:
                        raise ValueError
                    subtype = "line" if chart_type.startswith("LINE") else "pie" if chart_type.startswith("PIE") else "bar"
                    slide.elements.append(
                        Chart(
                            **geometry,
                            chart=subtype,
                            categories=[category.label for category in chart.plots[0].categories],
                            series=[{"name": series.name, "values": list(series.values)} for series in chart.series],
                            style=Style(font=theme.font, size=12),
                        )
                    )
                except (ValueError, AttributeError, KeyError):
                    warnings.append(f"Slide {index}: a chart uses an unsupported data format or chart type.")
            elif obj.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and geometry_name in SHAPES:
                style = _text_style(obj, theme, False)
                try:
                    style.fill = _rgb(obj.fill.fore_color)
                except (AttributeError, TypeError, ValueError):
                    pass
                if not style.fill and obj.text.strip() and geometry_name == "rect":
                    slide.elements.append(Text(**geometry, style=style, text=obj.text[:6000]))
                else:
                    slide.elements.append(Shape(**geometry, style=style, shape=geometry_name, text=obj.text[:6000]))
            elif obj.has_text_frame and obj.text.strip():
                style = _text_style(obj, theme, title is not None and title.shape_id == obj.shape_id)
                slide.elements.append(Text(**geometry, text=obj.text[:6000], style=style))
            elif obj.shape_type != MSO_SHAPE_TYPE.PLACEHOLDER:
                warnings.append(
                    f"Slide {index}: unsupported object omitted ({obj.shape_type.name if obj.shape_type else 'unknown'})."
                )
        for number, item in enumerate(slide.elements):
            if isinstance(item, Image) and any(
                isinstance(front, (Text, Shape)) and front.text.strip() and contains(item, front)
                for front in slide.elements[number + 1 :]
            ):
                # The picture is backing for separate PowerPoint labels. It cannot stand alone as an illustration.
                item.decorative = True
        deck.slides.append(slide)
    warnings.append(
        "Reconstruction approximates theme inheritance, bullets, text runs and master objects. The original file is retained."
    )
    return deck, images, warnings


async def reconstruct(db: Database, data: bytes, original: dict) -> tuple[DeckSpec, list[str]]:
    deck, images, warnings = await asyncio.to_thread(read_objects, data, original["name"], original["id"])
    new_ids = {}
    if len(images) > 100:
        raise InvalidInputError("This import has more than 100 supported pictures.")
    for asset_id, (name, blob) in images.items():
        asset = await create_asset(db, name, "image", blob, {"imported_from": original["id"]})
        new_ids[asset_id] = asset["id"]
    from uuid import UUID

    for slide in deck.slides:
        for element in slide.elements:
            if isinstance(element, Image):
                element.asset_id = UUID(new_ids[element.asset_id])
    return deck, warnings[:300]
