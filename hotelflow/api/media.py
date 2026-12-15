"""Room-type photos (SPEC §8 ``PUT /room-types/{id}/image``, §12 image storage).

JPEG, PNG or WebP up to 5 MB, checked by decoding the image (not by the file name), resized to
at most 1600 px on the long side and stored as WebP under ``MEDIA_DIR`` (default ``media/``)
with a random name; the API serves that folder at ``/media``. ``MEDIA_STORAGE=azure_blob`` is
for the hosting session after submission and is refused here.
"""

from __future__ import annotations

import io
import os
import uuid
import warnings
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from hotelflow.api.errors import ApiError

MAX_BYTES = 5 * 1024 * 1024
MAX_SIDE = 1600
MAX_PIXELS = 40_000_000  # about 7300 x 5500; refuse anything larger before decoding
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
URL_PREFIX = "/media"


def media_dir() -> Path:
    return Path(os.environ.get("MEDIA_DIR", "media")).resolve()


def save_room_photo(data: bytes) -> str:
    """Validate, resize and store one photo; returns its URL path (``/media/rooms/<id>.webp``)."""
    if os.environ.get("MEDIA_STORAGE", "local") != "local":
        raise ApiError(501, "not_supported", "Only local photo storage is available for now.")
    if len(data) > MAX_BYTES:
        raise ApiError(413, "file_too_large", "The photo must be 5 MB or smaller.")
    try:
        with warnings.catch_warnings():
            # Pillow only warns between MAX_IMAGE_PIXELS and twice that; make it an error.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                fmt = probe.format
                width, height = probe.size  # read from the header, nothing decoded yet
                probe.verify()
            if fmt not in ALLOWED_FORMATS:
                raise ApiError(415, "unsupported_type", "Use a JPEG, PNG or WebP photo.")
            if width * height > MAX_PIXELS:  # decompression bomb
                raise ApiError(415, "unsupported_type", "The photo is too large in pixels.")
            img = Image.open(io.BytesIO(data))
            img.load()
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise ApiError(415, "unsupported_type", "Use a JPEG, PNG or WebP photo.") from exc
    rgb = img.convert("RGB")
    rgb.thumbnail((MAX_SIDE, MAX_SIDE))
    folder = media_dir() / "rooms"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.webp"
    rgb.save(folder / name, "WEBP", quality=82)
    return f"{URL_PREFIX}/rooms/{name}"
