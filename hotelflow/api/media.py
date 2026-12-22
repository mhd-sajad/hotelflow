"""Room-type photos (SPEC §8 ``PUT /room-types/{id}/image``, §12 image storage).

JPEG, PNG or WebP up to 5 MB, checked by decoding the image (not by the file name), resized to
at most 1600 px on the long side and stored as WebP under ``MEDIA_DIR`` (default ``media/``)
with a random name. Where the file goes depends on ``MEDIA_STORAGE``:

* ``local`` (default): under ``MEDIA_DIR`` (default ``media/``); the API serves that folder at
  ``/media`` (``main.py``).
* ``azure_blob`` (Azure deployment, docs/deployment.md §4): as a blob ``rooms/<id>.webp`` in the
  private container ``AZURE_STORAGE_CONTAINER`` (default ``media``) of the storage account in
  ``AZURE_STORAGE_CONNECTION_STRING``; the API serves ``GET /media/rooms/<id>.webp`` from it
  (``main.py``), so the stored URL is ``/media/...`` either way.
"""

from __future__ import annotations

import io
import os
import re
import uuid
import warnings
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from hotelflow.api.errors import ApiError

MAX_BYTES = 5 * 1024 * 1024
MAX_SIDE = 1600
MAX_PIXELS = 40_000_000  # about 7300 x 5500; refuse anything larger before decoding
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
URL_PREFIX = "/media"


def media_dir() -> Path:
    return Path(os.environ.get("MEDIA_DIR", "media")).resolve()


STORAGES = ("local", "azure_blob")
# Names are always <32 hex>.webp (uuid4), so a request can't name any other blob or file.
PHOTO_NAME = re.compile(r"^[0-9a-f]{32}\.webp$")
CACHE_CONTROL = "public, max-age=31536000, immutable"  # a name never gets new content


def media_storage() -> str:
    value = os.environ.get("MEDIA_STORAGE", "local").strip().lower() or "local"
    if value not in STORAGES:
        raise ValueError(f"MEDIA_STORAGE must be one of {', '.join(STORAGES)}, not {value!r}")
    return value


class BlobPhotos:
    """Room photos in a private Azure Blob container (``MEDIA_STORAGE=azure_blob``)."""

    def __init__(self, container: Any) -> None:
        self._container = container  # azure.storage.blob.ContainerClient (or a test fake)

    @classmethod
    def from_env(cls) -> BlobPhotos:
        from azure.storage.blob import BlobServiceClient

        conn = os.environ.get("AZURE_STORAGE_CONNECTION_STRING", "").strip()
        if not conn:
            raise RuntimeError("MEDIA_STORAGE=azure_blob needs AZURE_STORAGE_CONNECTION_STRING")
        name = os.environ.get("AZURE_STORAGE_CONTAINER", "").strip() or "media"
        return cls(BlobServiceClient.from_connection_string(conn).get_container_client(name))

    def save(self, name: str, data: bytes) -> None:
        from azure.storage.blob import ContentSettings

        self._container.upload_blob(
            f"rooms/{name}",
            data,
            overwrite=False,
            content_settings=ContentSettings(
                content_type="image/webp", cache_control=CACHE_CONTROL
            ),
        )

    def read(self, name: str) -> bytes | None:
        """The photo's bytes, or None if there is no such blob."""
        from azure.core.exceptions import ResourceNotFoundError

        try:
            return bytes(self._container.download_blob(f"rooms/{name}").readall())
        except ResourceNotFoundError:
            return None

    def delete(self, name: str) -> bool:
        """Delete one photo; False if it was already gone."""
        from azure.core.exceptions import ResourceNotFoundError

        try:
            self._container.delete_blob(f"rooms/{name}")
        except ResourceNotFoundError:
            return False
        return True


def delete_room_photo(url: str) -> bool:
    """Delete the stored photo behind an ``image_url`` this module wrote (``/media/rooms/<id>
    .webp``), from Blob or ``MEDIA_DIR``. Any other URL (the seeded ``/rooms/...`` photos that
    ship with the web app) is not ours and is left alone: returns False."""
    prefix = f"{URL_PREFIX}/rooms/"
    name = url[len(prefix) :] if url.startswith(prefix) else ""
    if not PHOTO_NAME.match(name):
        return False
    if media_storage() == "azure_blob":
        return blob_photos().delete(name)
    path = media_dir() / "rooms" / name
    if not path.is_file():
        return False
    path.unlink()
    return True


@lru_cache(maxsize=1)
def blob_photos() -> BlobPhotos:
    return BlobPhotos.from_env()


def save_room_photo(data: bytes) -> str:
    """Validate, resize and store one photo; returns its URL path (``/media/rooms/<id>.webp``)."""
    storage = media_storage()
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
    name = f"{uuid.uuid4().hex}.webp"
    if storage == "azure_blob":
        out = io.BytesIO()
        rgb.save(out, "WEBP", quality=82)
        blob_photos().save(name, out.getvalue())  # module-level, so tests can patch it
    else:
        folder = media_dir() / "rooms"
        folder.mkdir(parents=True, exist_ok=True)
        rgb.save(folder / name, "WEBP", quality=82)
    return f"{URL_PREFIX}/rooms/{name}"
