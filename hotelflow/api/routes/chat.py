"""Guest chat (SPEC §8, §8.1, §5.7, §5.8; SEC-01, SEC-07; AC-15).

``POST /api/{hotel}/chat`` resolves the hotel from the slug (never the body), builds the
runtime context in code (``ToolContext`` with role ``guest``, SEC-02) and calls the session
layer's one entry point, ``agents.session.handle_message``: it opens or links the conversation,
holds the per-conversation lock, dedupes ``client_message_id``, runs the guest graph with the
Postgres checkpointer and stores the turn. This route only adds the rate limits and turns the
result into the §8.1 reply (``api.chat_view``).

``POST /api/{hotel}/chat/{conversation_id}/end``: the guest closed the chat. The conversation
is ended now; its BR-42 summary is written by the scheduler's summary job (agents thread).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from hotelflow.agents.session import end_conversation, handle_message
from hotelflow.agents.state import GuestDeps
from hotelflow.api.chat_view import build_response
from hotelflow.api.deps import EngineDep, GuestHotel, SettingsDep, client_ip, get_gateway, limit
from hotelflow.api.errors import ApiError
from hotelflow.api.schemas import ChatRequest, ChatResponse
from hotelflow.llm.gateway import LLMError, LLMGateway
from hotelflow.tools.context import ToolContext

router = APIRouter(prefix="/api/{hotel}/chat", tags=["guest chat"])

BUSY_MESSAGE = "Reception is very busy right now. Please try again in a minute."


@router.post("", response_model=ChatResponse)
def chat(
    body: ChatRequest,
    hotel: GuestHotel,
    request: Request,
    engine: EngineDep,
    settings: SettingsDep,
    gateway: Annotated[LLMGateway, Depends(get_gateway)],
) -> ChatResponse:
    limit(f"chat-ip:{client_ip(request, settings)}", settings.rate_limit_per_min)
    if body.conversation_id is not None:
        limit(f"chat-conv:{body.conversation_id}", settings.rate_limit_per_min)
    ctx = ToolContext(hotel_id=hotel.id, role="guest", channel="chat")
    deps = GuestDeps(ctx=ctx, gateway=gateway, engine=engine)
    try:
        turn = handle_message(
            deps,
            body.message,
            conversation_id=body.conversation_id,
            client_message_id=body.client_message_id,
            channel="chat",
        )
    except LLMError as exc:
        # Every provider failed or its quota is used up. The guest's message was not answered;
        # resending the same client_message_id is safe (SPEC §5.8), so the page offers "Retry".
        raise ApiError(503, "not_available", BUSY_MESSAGE) from exc
    return build_response(ctx, turn, body.client_message_id, engine)


@router.post("/{conversation_id}/end", status_code=204)
def end_chat(conversation_id: uuid.UUID, hotel: GuestHotel, engine: EngineDep) -> None:
    # Unknown, already ended or another hotel's id (hidden by RLS): nothing to do, same answer.
    end_conversation(hotel.id, conversation_id, engine=engine)
