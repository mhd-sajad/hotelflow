"""Room photos in Azure Blob Storage (`MEDIA_STORAGE=azure_blob`, docs/deployment.md §4).

The storage account is replaced by an in-memory container with the two calls the app makes
(``upload_blob``, ``download_blob``); the API, validation and resizing are the real ones.
"""

from __future__ import annotations

import io
from typing import Any

import pytest
from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from PIL import Image

from hotelflow.api import media


class FakeContainer:
    def __init__(self) -> None:
        self.blobs: dict[str, tuple[bytes, Any]] = {}

    def upload_blob(self, name: str, data: bytes, overwrite: bool, content_settings: Any) -> None:
        if name in self.blobs and not overwrite:
            raise ResourceExistsError("exists")
        self.blobs[name] = (bytes(data), content_settings)

    def download_blob(self, name: str) -> Any:
        if name not in self.blobs:
            raise ResourceNotFoundError("missing")
        data = self.blobs[name][0]

        class _Downloader:
            def readall(self) -> bytes:
                return data

        return _Downloader()


@pytest.fixture
def blob_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> FakeContainer:
    """Must come before ``api`` in a test's arguments: the app picks the storage at start."""
    container = FakeContainer()
    monkeypatch.setenv("MEDIA_STORAGE", "azure_blob")
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path))  # must stay empty
    monkeypatch.setattr(media, "blob_photos", lambda: media.BlobPhotos(container))
    return container


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (2400, 1200), (20, 120, 90)).save(buf, "PNG")
    return buf.getvalue()


def test_photo_goes_to_blob_and_is_served_from_it(  # type: ignore[no-untyped-def]
    blob_store, api, make_hotel, staff_headers, tmp_path
) -> None:
    h = make_hotel()
    res = api.put(
        f"/api/{h.slug}/room-types/{h.room_types['Deluxe']}/image",
        headers=staff_headers(h),
        files={"file": ("room.png", _png(), "image/png")},
    )
    assert res.status_code == 200, res.text
    url = res.json()["image_url"]
    name = url.rsplit("/", 1)[1]
    assert url == f"/media/rooms/{name}" and media.PHOTO_NAME.match(name)
    data, settings = blob_store.blobs[f"rooms/{name}"]
    assert settings.content_type == "image/webp"
    with Image.open(io.BytesIO(data)) as img:
        assert img.format == "WEBP" and max(img.size) == 1600
    assert not any(tmp_path.iterdir())  # nothing written to the local folder

    got = api.get(url)
    assert got.status_code == 200 and got.content == data
    assert got.headers["content-type"] == "image/webp"
    assert "immutable" in got.headers["cache-control"]


@pytest.mark.parametrize(
    "path",
    [
        "/media/rooms/" + "0" * 32 + ".webp",  # well-formed, not stored
        "/media/rooms/..%2F..%2Fsecret.webp",
        "/media/rooms/notes.txt",
        "/media/other/" + "0" * 32 + ".webp",
    ],
)
def test_only_stored_photo_names_are_served(blob_store, api, path) -> None:  # type: ignore[no-untyped-def]
    blob_store.blobs["secret.webp"] = (b"x", None)
    assert api.get(path).status_code == 404


def test_bad_photo_is_refused_before_upload(  # type: ignore[no-untyped-def]
    blob_store, api, make_hotel, staff_headers
) -> None:
    h = make_hotel()
    res = api.put(
        f"/api/{h.slug}/room-types/{h.room_types['Deluxe']}/image",
        headers=staff_headers(h),
        files={"file": ("x.png", b"<?php echo 1; ?>", "image/png")},
    )
    assert res.status_code == 415 and blob_store.blobs == {}


def test_unknown_storage_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDIA_STORAGE", "s3")
    with pytest.raises(ValueError, match="MEDIA_STORAGE"):
        media.media_storage()


def test_blob_storage_needs_a_connection_string(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AZURE_STORAGE_CONNECTION_STRING", raising=False)
    with pytest.raises(RuntimeError, match="AZURE_STORAGE_CONNECTION_STRING"):
        media.BlobPhotos.from_env()


def test_blob_client_uses_the_configured_container(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "AZURE_STORAGE_CONNECTION_STRING",
        "DefaultEndpointsProtocol=https;AccountName=sthf;AccountKey=a2V5;EndpointSuffix=core.windows.net",
    )
    monkeypatch.setenv("AZURE_STORAGE_CONTAINER", "photos")
    photos = media.BlobPhotos.from_env()
    assert photos._container.container_name == "photos"  # no network call until used
