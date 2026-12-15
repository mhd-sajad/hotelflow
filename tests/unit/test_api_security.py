"""Day 5 API building blocks without a database: passwords, tokens, rate limits, request
schemas (SEC-01, SEC-06, SEC-07)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import BaseModel, ValidationError

from hotelflow.api import schemas
from hotelflow.api.ratelimit import RateLimiter
from hotelflow.api.security import (
    InvalidToken,
    StaffClaims,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from hotelflow.api.settings import ApiSettings

SETTINGS = ApiSettings(jwt_secret="unit-secret-0123456789-0123456789-01234567")  # noqa: S106
CLAIMS = StaffClaims(uuid.uuid4(), uuid.uuid4(), "sunrise-inn", "manager", "m@example.test")


def test_sec06_password_is_argon2_hashed_and_verified() -> None:
    h = hash_password("s3cret-pass")
    assert h.startswith("$argon2id$") and "s3cret-pass" not in h
    assert verify_password("s3cret-pass", h)
    assert not verify_password("wrong", h)
    assert not verify_password("s3cret-pass", None)  # unknown user: same work, still False
    assert not verify_password("s3cret-pass", "not-a-hash")


def test_sec06_token_round_trip_and_short_life() -> None:
    now = datetime.now(UTC)
    token = create_token(CLAIMS, SETTINGS, now=now)
    assert decode_token(token, SETTINGS) == CLAIMS
    exp = jwt.decode(token, options={"verify_signature": False})["exp"]
    assert exp - int(now.timestamp()) == 60 * 60


@pytest.mark.parametrize(
    "mutate",
    [
        lambda t: create_token(CLAIMS, SETTINGS, now=datetime.now(UTC) - timedelta(hours=2)),
        lambda t: create_token(CLAIMS, ApiSettings(jwt_secret="another-secret-" * 4)),
        lambda t: t[:-4] + ("AAAA" if not t.endswith("AAAA") else "BBBB"),
        lambda t: jwt.encode(
            {"sub": "x", "hid": "y", "role": "manager"}, key=None, algorithm="none"
        ),
        lambda t: "garbage",
    ],
    ids=["expired", "other-secret", "tampered", "alg-none", "garbage"],
)
def test_sec06_bad_tokens_are_refused(mutate) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(InvalidToken):
        decode_token(mutate(create_token(CLAIMS, SETTINGS)), SETTINGS)


def test_sec06_token_with_unknown_role_is_refused() -> None:
    now = int(datetime.now(UTC).timestamp())
    token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "hid": str(uuid.uuid4()),
            "role": "guest",
            "iat": now,
            "exp": now + 60,
        },
        SETTINGS.jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(InvalidToken):
        decode_token(token, SETTINGS)


def test_sec07_sliding_window_per_key() -> None:
    t = [0.0]
    rl = RateLimiter(clock=lambda: t[0])
    assert all(rl.allow("ip:a", 3) for _ in range(3))
    assert not rl.allow("ip:a", 3)
    assert rl.allow("ip:b", 3)  # another key has its own window
    t[0] = 60.0
    assert rl.allow("ip:a", 3)  # the window moved on
    assert rl.allow("ip:x", 0)  # 0 = no limit


def _models() -> list[type[BaseModel]]:
    return [
        v
        for v in vars(schemas).values()
        if isinstance(v, type) and issubclass(v, BaseModel) and v.__module__ == schemas.__name__
    ]


def test_sec01_no_api_body_carries_hotel_id_or_role_for_the_hotel() -> None:
    for model in _models():
        assert "hotel_id" not in model.model_fields, model.__name__


def test_sec01_request_bodies_refuse_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        schemas.ChatRequest.model_validate(
            {"client_message_id": "m1", "message": "hi", "hotel_id": str(uuid.uuid4())}
        )
    with pytest.raises(ValidationError):
        schemas.SignupRequest.model_validate(
            {
                "email": "a@b.co",
                "password": "x" * 10,
                "hotel_name": "Inn",
                "slug": "inn",
                "timezone": "Asia/Kolkata",
                "hotel_id": str(uuid.uuid4()),
            }
        )


@pytest.mark.parametrize("slug", ["Sunrise Inn", "-inn", "inn-", "inn_1", "a" * 51, "inn/../x"])
def test_signup_slug_rules(slug: str) -> None:
    with pytest.raises(ValidationError):
        schemas.SignupRequest(
            email="a@b.co", password="x" * 10, hotel_name="Inn", slug=slug, timezone="UTC"
        )


def test_signup_lowercases_slug_and_email() -> None:
    req = schemas.SignupRequest(
        email=" Owner@Example.COM ",
        password="x" * 10,
        hotel_name="Inn",
        slug="MY-Inn",
        timezone="UTC",
    )
    assert (req.slug, req.email) == ("my-inn", "owner@example.com")


def test_money_serialises_as_decimal_string() -> None:
    from decimal import Decimal

    rt = schemas.RoomTypePublic(
        id=uuid.uuid4(),
        name="Deluxe",
        capacity_adults=2,
        capacity_children=0,
        description="",
        nightly_price=Decimal("3500"),
        image_url=None,
    )
    assert rt.model_dump(mode="json")["nightly_price"] == "3500.00"
