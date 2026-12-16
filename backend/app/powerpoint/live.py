"""Project a streamed model response into a temporary, read-only slide."""

from collections.abc import Awaitable, Callable
from contextlib import suppress
from time import monotonic
from uuid import UUID, uuid4, uuid5

from pydantic import ValidationError
from pydantic_core import from_json

from app.powerpoint.layouts import SlideDraft, content_elements, layout_slide
from app.powerpoint.schema import Code, DeckSpec, Diagram, Equation, Shape, Slide, Text

Progress = Callable[[dict], Awaitable[None]]


def partial_object(text: str) -> dict:
    with suppress(ValueError):
        value = from_json(text, allow_partial="trailing-strings")
        if isinstance(value, dict):
            return value
    return {}


class SlidePreview:
    def __init__(
        self,
        deck: DeckSpec,
        selected: list[Slide],
        scope: str,
        element_id: UUID | None,
        emit: Progress,
        *,
        quick_edit: bool = False,
    ):
        self.deck = deck
        self.original = selected[0] if len(selected) == 1 else None
        self.scope = scope
        self.element_id = element_id
        self.quick_edit = quick_edit
        self.emit = emit
        self.new_slide = uuid4()
        self.last_update = 0.0
        self.previous: dict | None = None

    async def show(self, slide: Slide, *, image_id: UUID | None = None) -> None:
        original_index = next((index for index, item in enumerate(self.deck.slides) if item.id == slide.id), None)
        if original_index is not None:
            number = original_index + 1
        else:
            number = self.deck.slides.index(self.original) + 2 if self.original else len(self.deck.slides) + 1
        event = {
            "event": "preview",
            "slide": slide.model_dump(mode="json"),
            "slide_number": number,
            "image_id": str(image_id) if image_id else None,
        }
        if event != self.previous:
            self.previous = event
            await self.emit(event)

    async def image(self, slide: Slide, image_id: UUID) -> Callable[[str], Awaitable[None]]:
        await self.show(slide, image_id=image_id)
        await self.emit({"event": "stage", "message": "Generating the slide image"})

        async def preview(data_url: str) -> None:
            await self.emit({"event": "image", "image_id": str(image_id), "url": data_url})

        return preview

    async def feed(self, text: str) -> None:
        now = monotonic()
        if now - self.last_update < 0.04:
            return
        changes = partial_object(text).get("changes")
        if not isinstance(changes, list):
            return
        slide = self.original.model_copy(deep=True) if self.original else None
        for change in changes[:80]:
            if not isinstance(change, dict):
                continue
            if self.original and change.get("slide_id") != str(self.original.id):
                continue
            raw = change.get("draft")
            action = change.get("action", "patch")
            if isinstance(raw, dict) and self.scope != "object" and action in ("patch", "append_objects", "append_slide"):
                if self.quick_edit and action != "append_objects":
                    if slide and action == "patch" and raw.get("nodes"):
                        for index, item in enumerate(slide.elements):
                            if isinstance(item, Diagram) and not item.locked and str(item.id) == change.get("element_id"):
                                with suppress(ValidationError):
                                    slide.elements[index] = Diagram.model_validate(
                                        {**item.model_dump(), "nodes": raw["nodes"], "edges": raw.get("edges", [])}
                                    )
                                break
                    continue
                slide_id = self.original.id if self.original and action != "append_slide" else self.new_slide
                drafted = self.draft(raw, slide_id)
                if drafted is None:
                    continue
                if slide and action == "append_objects":
                    slide.elements.extend(content_elements(drafted)[: max(0, 80 - len(slide.elements))])
                elif action == "append_slide" or not slide or not any(item.locked for item in slide.elements):
                    slide = drafted
                continue
            if not slide or not self.original:
                continue
            element_id = change.get("element_id")
            if self.scope == "object" and element_id != str(self.element_id):
                continue
            message = change.get("text")
            if isinstance(message, str):
                for item in slide.elements:
                    if str(item.id) != element_id or item.locked:
                        continue
                    if isinstance(item, Equation) and message:
                        item.latex = message[:1000]
                    elif isinstance(item, (Text, Code, Shape)):
                        item.text = message[:6000]
                    break
            notes = change.get("notes")
            if self.scope != "object" and isinstance(notes, str) and not element_id:
                slide.notes = notes[:6000]
        if slide and slide != self.original:
            self.last_update = now
            await self.show(slide)

    def draft(self, raw: dict, slide_id: UUID) -> Slide | None:
        def short(key, size):
            value = raw.get(key)
            return value[:size] if isinstance(value, str) else ""

        def points(key):
            values = raw.get(key)
            return [value[:300] for value in values[:7] if isinstance(value, str)] if isinstance(values, list) else []

        title = short("title", 150)
        if not title.strip():
            if self.original is None or slide_id != self.original.id:
                return None
            title = self.original.title
        try:
            draft = SlideDraft.model_validate(
                {
                    "title": title,
                    "layout": short("layout", 40) or "content",
                    "points": points("points"),
                    "secondary": points("secondary"),
                    "code": short("code", 4500),
                    "language": short("language", 80),
                    "notes": short("notes", 6000),
                    "latex": "",
                    "table": [],
                    "categories": [],
                    "series": [],
                    "nodes": [],
                    "edges": [],
                    "image_asset": "",
                    "image_prompt": "",
                    "citations": [],
                }
            )
        except ValidationError:
            return None
        slide = layout_slide(self.deck, draft, slide_id=slide_id)
        for index, item in enumerate(slide.elements):
            item.id = uuid5(self.new_slide, str(index))
        return slide
