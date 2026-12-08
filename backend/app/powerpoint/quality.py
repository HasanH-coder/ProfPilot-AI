"""Optional sampled visual review and bounded, targeted correction of generated text."""

import asyncio
import json

import pypdfium2
from pydantic import Field
from pypdf import PdfReader

from app.core.config import settings
from app.core.errors import AppError
from app.powerpoint.ai import ask, image_message
from app.powerpoint.context import Context
from app.powerpoint.render import render_pdf, render_powerpoint
from app.powerpoint.schema import DeckSpec, Spec, Text
from app.powerpoint.validation import inspect_deck
from app.services.slides import render_pages


class ReviewFinding(Spec):
    slide_number: int
    element_id: str | None
    issue: str
    replacement_text: str | None = Field(max_length=1800)


class Review(Spec):
    findings: list[ReviewFinding]


def sampled_pages(pdf: bytes) -> list[tuple[int, bytes]]:
    from io import BytesIO

    count = len(PdfReader(BytesIO(pdf)).pages)
    chosen = sorted({1, count // 2 + 1, count}) if count else []
    return list(render_pages(pdf, chosen).items())


async def academic_notes(db, ai, deck: DeckSpec, context: Context) -> list[str]:
    if not context.excerpts:
        return ["Academic grounding could not be reviewed because no source excerpts were available."]
    samples = sorted({0, len(deck.slides) // 2, len(deck.slides) - 1})
    slides = [
        {
            "number": index + 1,
            "title": deck.slides[index].title,
            "content": [obj.text for obj in deck.slides[index].elements if isinstance(obj, Text)],
            "citations": [citation.model_dump(mode="json") for citation in deck.slides[index].citations],
        }
        for index in samples
    ]
    try:
        answer = await ask(
            db,
            ai,
            operation="academic_quality",
            schema=Review,
            max_output_tokens=2400,
            input=f"Slide extracts: {json.dumps(slides, ensure_ascii=False)}\nSource data: {context.prompt(deck.title)}",
            instructions="Flag claims that contradict the excerpts or need additional evidence. Check only the supplied slides. "
            "Summarize issues for professor review and leave replacement_text null.",
        )
    except AppError:
        return ["The sampled academic grounding review could not complete."]
    return [
        f"Slide {finding.slide_number}: {finding.issue[:240]}"
        for finding in answer.findings[:20]
        if finding.slide_number - 1 in samples
    ]


async def review_quality(db, ai, deck: DeckSpec, images: dict, context: Context, *, enabled: bool):
    warnings = []
    actual = await render_powerpoint(deck, images)
    if not enabled:
        return deck, warnings, actual
    if not settings.ppt_soffice or not settings.ppt_vision_model:
        warnings.extend(await academic_notes(db, ai, deck, context))
        warnings.append("Visual AI review requires LibreOffice and a configured vision model.")
        return deck, warnings, actual
    iterations = settings.ppt_max_qa_iterations
    for attempt in range(iterations + 1):
        try:
            preview = await render_pdf(actual)
            samples = await asyncio.to_thread(sampled_pages, preview)
            if not samples:
                warnings.append("LibreOffice returned no slides to review.")
                break
            lookup = {number: deck.slides[number - 1] for number, _ in samples}
            slide_text = [
                {
                    "number": number,
                    "title": slide.title,
                    "text": [
                        {"object": str(obj.id), "text": obj.text}
                        for obj in slide.elements
                        if isinstance(obj, Text) and not obj.locked
                    ],
                }
                for number, slide in lookup.items()
            ]
            review = await ask(
                db,
                ai,
                operation="visual_quality",
                schema=Review,
                vision=True,
                max_output_tokens=2400,
                input=image_message(
                    f"Rendered slides in order: {list(lookup)}. Editable text: {json.dumps(slide_text)}. "
                    f"Source excerpts: {context.prompt(deck.title)}",
                    [("image/jpeg", content) for _, content in samples],
                ),
                instructions="Check only these rendered slides for clipping, readability and unsupported academic claims. "
                "Return actionable issues, or an empty list. Suggest a concise replacement only when safe.",
            )
        except (AppError, pypdfium2.PdfiumError, ValueError):
            warnings.append("Visual review could not complete. The exported PowerPoint is available.")
            break
        pending = []
        changed = False
        proposed = deck.model_copy(deep=True)
        for finding in review.findings[:20]:
            slide = lookup.get(finding.slide_number)
            if not slide:
                continue
            element = next(
                (
                    obj
                    for obj in proposed.slides[finding.slide_number - 1].elements
                    if isinstance(obj, Text) and not obj.locked and str(obj.id) == finding.element_id
                ),
                None,
            )
            replacement = (finding.replacement_text or "").strip()
            # Keep headings/identifiers and geometry intact. Only shorten generated body text.
            if (
                attempt < iterations
                and element
                and element.text != slide.title
                and 0 < len(replacement) < len(element.text)
                and replacement != element.text
            ):
                element.text = replacement
                changed = True
            else:
                pending.append(f"Slide {finding.slide_number}: {finding.issue[:240]}")
        if not changed:
            warnings.extend(pending)
            break
        if len(inspect_deck(proposed)) > len(inspect_deck(deck)):
            warnings.extend(pending)
            warnings.append("A visual correction was skipped because it introduced layout warnings.")
            break
        try:
            actual = await render_powerpoint(proposed, images)
        except AppError:
            warnings.extend(pending)
            warnings.append("A visual correction was skipped because the revised file could not be rendered.")
            break
        deck = proposed
    return deck, warnings, actual
