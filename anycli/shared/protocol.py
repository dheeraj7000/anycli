from typing import Any, Literal
from pydantic import BaseModel, Field
import uuid

METHODS = Literal[
    "ask",
    "new_chat",
    "stats",
    "health",
    "reload_auth",
    "shutdown",
    "list_conversations",
    "load_conversation",
    "current_conversation",
    "save_conversation",
]

EVENTS = Literal["token", "done", "error", "status"]


class Request(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    method: METHODS
    params: dict[str, Any] = Field(default_factory=dict)


class ResponseEvent(BaseModel):
    id: str
    event: EVENTS
    data: Any
