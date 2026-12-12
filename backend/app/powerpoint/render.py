"""Use PptxGenJS from the existing Node application. Optional LibreOffice visual QA is isolated."""

import asyncio
import json
import os
import subprocess
import tempfile
from pathlib import Path

from app.core.config import settings
from app.core.errors import AppError, InvalidInputError
from app.powerpoint.schema import DeckSpec

ROOT = Path(__file__).resolve().parents[3]
MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
_render_slots = asyncio.Semaphore(2)
_qa_slots = asyncio.Semaphore(1)


async def run_tool(args: list[str], *, directory: Path, timeout: int) -> None:
    # A worker thread runs the tool, not asyncio's subprocess API: on Windows, uvicorn --reload runs a selector
    # event loop, which cannot start child processes (NotImplementedError). subprocess.run kills it on timeout.
    try:
        child = await asyncio.to_thread(
            subprocess.run,
            args,
            cwd=directory,
            env={"PATH": os.defpath + os.pathsep + os.environ.get("PATH", ""), "HOME": str(directory)},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise AppError("The presentation renderer is unavailable or took too long.", code="renderer_unavailable") from error
    if child.returncode:
        raise AppError("The presentation renderer could not process this file.", code="render_failed")


async def render_powerpoint(deck: DeckSpec, images: dict) -> bytes:
    if not deck.slides:
        raise InvalidInputError("Add at least one slide before exporting.")
    script = settings.ppt_renderer_path or str(ROOT / "frontend/scripts/render-powerpoint.mjs")
    async with _render_slots:
        with tempfile.TemporaryDirectory(prefix="profpilot-ppt-") as temp:
            directory = Path(temp)
            assets = {}
            for asset_id, (asset, data) in images.items():
                extension = ".jpg" if asset["mime"] == "image/jpeg" else ".png"
                path = directory / (str(asset_id) + extension)
                path.write_bytes(data)
                assets[str(asset_id)] = {**asset, "file": str(path)}
            source = directory / "deck.json"
            source.write_text(json.dumps({"deck": deck.model_dump(mode="json"), "assets": assets}), encoding="utf-8")
            output = directory / "slides.pptx"
            await run_tool(["node", script, str(source), str(output)], directory=directory, timeout=90)
            if not output.is_file():
                raise AppError("No PowerPoint file was produced.", code="render_failed")
            return output.read_bytes()


async def render_pdf(powerpoint: bytes) -> bytes:
    if not settings.ppt_soffice:
        raise AppError("LibreOffice visual rendering is not configured.", code="visual_qa_unavailable")
    async with _qa_slots:
        with tempfile.TemporaryDirectory(prefix="profpilot-ppt-qa-") as temp:
            directory = Path(temp)
            (directory / "slides.pptx").write_bytes(powerpoint)
            await run_tool(
                [
                    settings.ppt_soffice,
                    "-env:UserInstallation=" + (directory / "profile").as_uri(),
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    temp,
                    str(directory / "slides.pptx"),
                ],
                directory=directory,
                timeout=120,
            )
            pdf = directory / "slides.pdf"
            if not pdf.is_file():
                raise AppError("LibreOffice did not produce a slide preview.", code="visual_qa_unavailable")
            return pdf.read_bytes()
