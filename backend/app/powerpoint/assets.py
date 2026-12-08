"""Private assets are validated before storing. No user-supplied URLs are fetched."""

import asyncio
import io
import logging
import re
import stat
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath
from uuid import UUID, uuid4
from zipfile import BadZipFile, ZipFile

from PIL import Image as PillowImage
from PIL import ImageOps

from app.core.errors import AppError, InvalidInputError, NotFoundError
from app.db.supabase import Database
from app.powerpoint.render import ROOT, run_tool
from app.powerpoint.store import ASSETS, get_row
from app.services.document_parsers import DOCX, PDF, PPTX, TXT

BUCKET = "presentation-assets"
MAX_UPLOAD = 25 * 1024 * 1024
MAX_IMAGE = 12 * 1024 * 1024
IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/svg+xml"}
OFFICE_EXTENSIONS = {".pptx": PPTX, ".docx": DOCX}
MATERIAL_EXTENSIONS = {**OFFICE_EXTENSIONS, ".pdf": PDF, ".txt": TXT, ".md": TXT, ".markdown": TXT}
logger = logging.getLogger(__name__)


def asset_path(db: Database, asset: UUID | str) -> str:
    return f"{db.professor_id}/{asset}"


def verify_office(data: bytes, mime: str) -> None:
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            root = "ppt/presentation.xml" if mime == PPTX else "word/document.xml"
            names = {info.filename for info in entries}
            if len(entries) > 4000 or len(entries) != len(names) or not {root, "[Content_Types].xml"} <= names:
                raise ValueError
            if sum(info.file_size for info in entries) > 90 * 1024 * 1024:
                raise ValueError
            for entry in entries:
                name = entry.filename.lower()
                if (
                    entry.flag_bits & 1
                    or entry.file_size > MAX_UPLOAD
                    or entry.file_size > max(entry.compress_size, 1024) * 400
                    or stat.S_ISLNK(entry.external_attr >> 16)
                    or name.startswith("/")
                    or "\\" in name
                    or ".." in PurePosixPath(name).parts
                    or "vbaproject" in name
                    or "/activex/" in name
                    or not entry.is_dir()
                    and "/embeddings/" in name
                    and not name.endswith(".xlsx")
                ):
                    raise ValueError
    except (OSError, ValueError, BadZipFile) as error:
        raise InvalidInputError("This Office file has an unsupported or unsafe archive structure.") from error


SVG_NAMESPACE = "{http://www.w3.org/2000/svg}"
SVG_ELEMENTS = {
    "svg",
    "g",
    "rect",
    "path",
    "circle",
    "ellipse",
    "line",
    "polyline",
    "polygon",
    "title",
    "desc",
    "defs",
    "clipPath",
    "linearGradient",
    "radialGradient",
    "stop",
}
SVG_ATTRIBUTES = {
    "width",
    "height",
    "viewBox",
    "x",
    "y",
    "x1",
    "y1",
    "x2",
    "y2",
    "cx",
    "cy",
    "r",
    "rx",
    "ry",
    "d",
    "points",
    "transform",
    "id",
    "fill",
    "fill-rule",
    "fill-opacity",
    "stroke",
    "stroke-width",
    "stroke-linecap",
    "stroke-linejoin",
    "stroke-dasharray",
    "stroke-opacity",
    "opacity",
    "offset",
    "stop-color",
    "stop-opacity",
    "gradientUnits",
    "gradientTransform",
    "clip-path",
    "clip-rule",
    "preserveAspectRatio",
}
LOCAL_LINK = re.compile(r"^url\(#[A-Za-z0-9_.-]{1,80}\)$")


def sanitize_svg(data: bytes) -> bytes:
    try:
        if len(data) > 500_000 or not data.isascii() and data.startswith((b"\xff", b"\xfe")):
            raise ValueError
        text = data.decode("utf-8-sig")
        if "<!" in text or "\x00" in text:
            raise ValueError
        root = ET.fromstring(text)
        if root.tag != SVG_NAMESPACE + "svg":
            raise ValueError
        nodes = list(root.iter())
        if len(nodes) > 1800 or float(root.get("height", "100").removesuffix("px")) > 8000:
            raise ValueError
        for element in nodes:
            if not element.tag.startswith(SVG_NAMESPACE) or element.tag.removeprefix(SVG_NAMESPACE) not in SVG_ELEMENTS:
                raise ValueError
            for key, value in element.attrib.items():
                if (
                    key not in SVG_ATTRIBUTES
                    or len(value) > 20_000
                    or ("url" in value.lower() and not LOCAL_LINK.fullmatch(value))
                ):
                    raise ValueError
        view_box = root.get("viewBox")
        if view_box:
            _, _, width, height = map(float, view_box.replace(",", " ").split())
        else:
            width = float(root.get("width", "100").removesuffix("px"))
            height = float(root.get("height", "100").removesuffix("px"))
        if not (1 <= width <= 8000 and 1 <= height <= 8000 and 0.1 <= height / width <= 5):
            raise ValueError
        root.set("width", str(width))
        root.set("height", str(height))
        return ET.tostring(root, encoding="utf-8")
    except (ET.ParseError, ValueError, OverflowError) as error:
        raise InvalidInputError("This SVG uses unsupported elements, dimensions, or external references.") from error


async def raster_svg(data: bytes) -> bytes:
    clean = sanitize_svg(data)
    with tempfile.TemporaryDirectory(prefix="profpilot-ppt-svg-") as temp:
        directory = Path(temp)
        source = directory / "source.svg"
        source.write_bytes(clean)
        output = directory / "image.png"
        await run_tool(
            ["node", str(ROOT / "frontend/scripts/sanitize-presentation-svg.mjs"), str(source), str(output)],
            directory=directory,
            timeout=15,
        )
        return output.read_bytes()


def normalize_image(data: bytes) -> tuple[bytes, str, int, int]:
    try:
        with PillowImage.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
            width, height = image.size
            if width * height > 24_000_000 or not width or not height or getattr(image, "is_animated", False):
                raise ValueError
            image.load()
            normalized = ImageOps.exif_transpose(image)
            normalized.thumbnail((3000, 3000))
            output = io.BytesIO()
            if "A" not in normalized.getbands() and "transparency" not in normalized.info:
                normalized.convert("RGB").save(output, "JPEG", quality=93, optimize=True)
                mime = "image/jpeg"
            else:
                normalized.convert("RGBA").save(output, "PNG", optimize=True)
                mime = "image/png"
            result = output.getvalue()
            if len(result) > MAX_IMAGE:
                raise ValueError
            return result, mime, *normalized.size
    except (OSError, ValueError, PillowImage.DecompressionBombError) as error:
        raise InvalidInputError("Upload a valid static PNG, JPEG, WebP, or supported SVG image.") from error


async def create_asset(db: Database, name: str, kind: str, data: bytes, origin: dict | None = None) -> dict:
    if not data or len(data) > MAX_UPLOAD:
        raise InvalidInputError("Files must be between 1 byte and 25 MB.")
    name = Path(name.replace("\\", "/")).name.strip()[:200]
    if not name or any(ord(char) < 32 for char in name):
        raise InvalidInputError("The file needs a valid name.")
    ext = Path(name).suffix.lower()
    width = height = None
    if kind == "image":
        if len(data) > MAX_IMAGE or ext not in (".png", ".jpg", ".jpeg", ".webp", ".svg"):
            raise InvalidInputError("Image uploads must be PNG, JPEG, WebP, or SVG and under 12 MB.")
        if ext == ".svg":
            data = await raster_svg(data)
        data, mime, width, height = await asyncio.to_thread(normalize_image, data)
    else:
        mime = MATERIAL_EXTENSIONS.get(ext)
        if not mime or kind == "style" and mime != PPTX:
            raise InvalidInputError("Use PDF, PPTX, DOCX, TXT or Markdown for course materials, or PPTX for a style reference.")
        if mime in (PPTX, DOCX):
            await asyncio.to_thread(verify_office, data, mime)
        elif mime == PDF and not data.startswith(b"%PDF-"):
            raise InvalidInputError("This PDF has an invalid file signature.")
        elif mime == TXT:
            try:
                if "\x00" in data.decode("utf-8-sig"):
                    raise ValueError
            except ValueError as error:
                raise InvalidInputError("Upload plain text or Markdown encoded in UTF-8.") from error
    asset_id = str(uuid4())
    path = asset_path(db, asset_id)
    await db.upload(BUCKET, path, data, mime)
    try:
        return (
            await db.insert(
                ASSETS,
                {
                    "id": asset_id,
                    "professor_id": db.professor_id,
                    "name": name,
                    "kind": kind,
                    "mime": mime,
                    "width": width,
                    "height": height,
                    "origin": origin or {},
                },
            )
        )[0]
    except AppError:
        try:
            await db.remove_object(BUCKET, path)
        except AppError:
            logger.warning("Could not remove staged presentation asset")
        raise


async def read_asset(db: Database, asset_id: UUID | str, kind: str | None = None) -> tuple[dict, bytes]:
    asset = await get_row(db, ASSETS, asset_id)
    if kind and asset["kind"] != kind:
        raise NotFoundError()
    return asset, await db.download(BUCKET, asset_path(db, asset_id))


async def export_images(db: Database, asset_ids: set[UUID]) -> dict:
    async def get(asset_id):
        async with slots:
            item = await read_asset(db, asset_id, "image")
            return asset_id, item

    if len(asset_ids) > 100:
        raise InvalidInputError("A presentation can export at most 100 unique images.")
    slots = asyncio.Semaphore(4)
    result = {}
    size = 0
    for index in range(0, len(ordered := sorted(asset_ids)), 8):
        for asset_id, item in await asyncio.gather(*(get(asset_id) for asset_id in ordered[index : index + 8])):
            size += len(item[1])
            if size > 90 * 1024 * 1024:
                raise InvalidInputError("Export supports up to 90 MB of images per presentation.")
            result[asset_id] = item
    return result
