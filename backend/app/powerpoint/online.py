"""Licensed online images. Retrieval is restricted to a provider-owned media origin."""

import html
import re
from datetime import UTC, datetime
from urllib.parse import unquote, urlsplit

import httpx2

from app.core.config import settings
from app.core.errors import AppError, InvalidInputError
from app.db.supabase import Database
from app.powerpoint.assets import MAX_IMAGE, create_asset

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
MEDIA_HOSTS = {"upload.wikimedia.org", "thumb.wikimedia.org"}
LICENSES = {"cc0", "public domain", "cc by 4.0", "cc by 3.0", "cc by 2.0", "cc by-sa 4.0", "cc by-sa 3.0", "cc by-sa 2.0"}
HEADERS = {"User-Agent": "ProfPilotAI/1.0 (https://github.com/HasanH-coder/ProfPilot-AI)"}


def _metadata(item, key):
    return html.unescape(re.sub(r"<[^>]*>", "", item.get(key, {}).get("value", ""))).strip()[:500]


def allowed_media(url: str) -> bool:
    try:
        parts = urlsplit(url)
        path = unquote(parts.path)
        return (
            parts.scheme == "https"
            and parts.netloc in MEDIA_HOSTS
            and not parts.fragment
            and not parts.query
            and path.startswith("/wikipedia/commons/")
            and not {"..", "."} & set(path.split("/"))
            and "\\" not in path
            and path.lower().endswith((".png", ".jpeg", ".jpg", ".webp"))
        )
    except ValueError:
        return False


def _enabled():
    if not settings.ppt_enable_online_image_search:
        raise AppError("Online image search is disabled on this server.", code="image_search_disabled")


async def lookup(*, text=None, page_id=None):
    _enabled()
    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "prop": "imageinfo",
        "iiprop": "url|mime|extmetadata",
        "iiurlwidth": "1280",
    }
    if page_id is None:
        params.update(generator="search", gsrsearch=text, gsrnamespace="6", gsrlimit="14")
    else:
        params["pageids"] = str(page_id)
    try:
        async with httpx2.AsyncClient(timeout=15, follow_redirects=False, trust_env=False, headers=HEADERS) as client:
            response = await client.get(COMMONS_API, params=params)
            response.raise_for_status()
            result = response.json().get("query", {}).get("pages", [])
    except (httpx2.HTTPError, ValueError) as error:
        raise AppError("Wikimedia Commons image search is temporarily unavailable.", code="image_search_unavailable") from error
    candidates = []
    for page in result:
        for entry in page.get("imageinfo", [])[:1]:
            metadata = entry.get("extmetadata", {})
            license_name = _metadata(metadata, "LicenseShortName")
            original = entry.get("url", "")
            # Wikimedia appends tracking parameters to thumbnails. The normalized
            # path goes through the same fixed-host and file-type checks as originals.
            preview = entry.get("thumburl", original).split("?", 1)[0]
            source = entry.get("descriptionurl", "")
            if (
                license_name.casefold() in LICENSES
                and allowed_media(preview)
                and source.startswith("https://commons.wikimedia.org/wiki/File:")
            ):
                candidates.append(
                    {
                        "page_id": page["pageid"],
                        "title": page["title"].removeprefix("File:"),
                        "creator": _metadata(metadata, "Artist"),
                        "license": license_name,
                        "license_url": _metadata(metadata, "LicenseUrl"),
                        "image_url": preview,
                        "original_image_url": original if allowed_media(original) else None,
                        "source_url": source,
                    }
                )
    return candidates


async def import_online(db: Database, page_id: int) -> dict:
    items = await lookup(page_id=page_id)
    if not items:
        raise InvalidInputError("No supported reusable image was found at this Wikimedia page.")
    item = items[0]
    data = bytearray()
    try:
        async with httpx2.AsyncClient(timeout=15, follow_redirects=False, trust_env=False, headers=HEADERS) as client:
            async with client.stream("GET", item["image_url"]) as response:
                response.raise_for_status()
                if response.headers.get("content-type", "").split(";")[0] not in ("image/png", "image/jpeg", "image/webp"):
                    raise InvalidInputError("Wikimedia returned an unsupported image file.")
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_IMAGE:
                        raise InvalidInputError("The Wikimedia image exceeds the upload size limit.")
    except httpx2.HTTPError as error:
        raise AppError("The Wikimedia image could not be downloaded.", code="image_search_unavailable") from error
    ext = urlsplit(item["image_url"]).path.rsplit(".", 1)[-1].lower()
    name = item["title"].rsplit(".", 1)[0][:190] + "." + ext
    return await create_asset(db, name, "image", bytes(data), {**item, "retrieved_at": datetime.now(UTC).isoformat()})
