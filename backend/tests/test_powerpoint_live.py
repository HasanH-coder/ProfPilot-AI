"""Opt-in provider verification with a public synthetic topic and one generated image."""

import io
import os

import pytest
from openai import AsyncOpenAI
from PIL import Image

from app.ai.openai_service import OpenAIService
from app.core.config import settings
from app.powerpoint.ai import generate_image, plan_lecture, write_batch
from app.powerpoint.assets import export_images
from app.powerpoint.context import Context
from app.powerpoint.layouts import GenerationRequest, blank_slide, layout_slide
from app.powerpoint.render import render_powerpoint
from app.powerpoint.schema import DeckSpec, Preferences
from app.powerpoint.schema import Image as ImageElement

pytestmark = pytest.mark.skipif(
    os.environ.get("PROFPILOT_LIVE_POWERPOINT") != "1" or not settings.is_openai_configured,
    reason="Requires opt-in and a configured OpenAI key.",
)


@pytest.mark.anyio
async def test_live_lecture_plan_slide_and_editable_export(db_a):
    request = GenerationRequest(topic="Binary search", slide_count=1, level="First-year computer science")
    deck = DeckSpec(title="Binary search")
    profile, context = Preferences(), Context()
    async with AsyncOpenAI(api_key=settings.openai_api_key.get_secret_value(), timeout=120, max_retries=1) as client:
        ai = OpenAIService(client)
        outline = await plan_lecture(db_a, ai, deck, request, profile, context)
        batch = await write_batch(db_a, ai, deck, request, profile, context, outline, outline.items, 0)
    assert len(batch.slides) == 1
    deck.slides = [layout_slide(deck, batch.slides[0])]
    assert (await render_powerpoint(deck, {})).startswith(b"PK")


@pytest.mark.anyio
async def test_live_image_generation_and_render(db_a):
    async with AsyncOpenAI(api_key=settings.openai_api_key.get_secret_value(), timeout=120, max_retries=1) as client:
        asset = await generate_image(
            db_a,
            OpenAIService(client),
            "A simple editorial illustration of a stack of three closed books, burgundy and ivory, no words.",
            "square",
        )
    deck = DeckSpec(title="Image generation smoke test")
    slide = blank_slide(deck, deck.title)
    item = ImageElement(asset_id=asset["id"], x=1, y=2, width=4, height=4, alt="Generated stack of books")
    slide.elements.append(item)
    deck.slides = [slide]
    images = await export_images(db_a, deck.images())
    with Image.open(io.BytesIO(images[item.asset_id][1])) as normalized:
        assert normalized.width > 100
    assert (await render_powerpoint(deck, images)).startswith(b"PK")
