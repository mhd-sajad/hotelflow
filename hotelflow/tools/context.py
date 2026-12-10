"""ToolContext: tenant and role injected by code, never by the LLM (SEC-01, SEC-02, SPEC §5.5)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

Role = Literal["guest", "manager", "system"]


@dataclass(frozen=True, slots=True)
class ToolContext:
    hotel_id: uuid.UUID
    role: Role
    conversation_id: uuid.UUID | None = None
    # Where the request came from; set by the API/graph, never by the model (SEC-02).
    channel: Literal["chat", "manager", "voice"] = "chat"

    @property
    def actor(self) -> Literal["agent", "manager", "system"]:
        """`audit_log.actor` for writes made under this context (SEC-09)."""
        return {"guest": "agent", "manager": "manager", "system": "system"}[self.role]  # type: ignore[return-value]
