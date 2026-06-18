import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional


@dataclass
class Turn:
    role: Literal["user", "assistant"]
    text: str
    timestamp: float = field(default_factory=lambda: datetime.now().timestamp())


@dataclass
class Conversation:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    title: str = "New Chat"
    turns: list[Turn] = field(default_factory=list)
    provider: Optional[str] = None
    chat_url: Optional[str] = None

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "turns": [
                {"role": t.role, "text": t.text, "timestamp": t.timestamp}
                for t in self.turns
            ],
            "provider": self.provider,
            "chat_url": self.chat_url,
        }

    @classmethod
    def from_dict(cls, data: dict):
        turns = [
            Turn(role=t["role"], text=t["text"], timestamp=t["timestamp"])
            for t in data.get("turns", [])
        ]
        return cls(
            id=data.get("id", str(uuid.uuid4())),
            title=data.get("title", "New Chat"),
            turns=turns,
            provider=data.get("provider"),
            chat_url=data.get("chat_url") or data.get("deepseek_chat_url"),
        )


def _write_private(path: Path, content: str) -> None:
    """Write content to path with owner-only permissions (0o600)."""
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(content)


class ConversationManager:
    def __init__(self, storage_dir: Path):
        self.storage_dir = storage_dir
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.storage_dir.chmod(0o700)
        except Exception:
            pass
        self.active_conversation: Optional[Conversation] = None

    def new_conversation(self) -> Conversation:
        self.active_conversation = Conversation()
        return self.active_conversation

    def save_conversation(self, conv: Optional[Conversation] = None):
        c = conv or self.active_conversation
        if not c:
            return
        path = self.storage_dir / f"{c.id}.json"
        _write_private(path, json.dumps(c.to_dict(), indent=2))

    def load_conversation(self, conv_id: str) -> Optional[Conversation]:
        # Try exact match first, then prefix match (for the 12-char IDs shown by /list)
        path = self.storage_dir / f"{conv_id}.json"
        if not path.exists():
            matches = sorted(self.storage_dir.glob(f"{conv_id}*.json"))
            path = matches[0] if matches else None
        if not path:
            return None
        try:
            data = json.loads(path.read_text())
            self.active_conversation = Conversation.from_dict(data)
            return self.active_conversation
        except Exception:
            return None

    def list_conversations(self) -> list[dict]:
        results = []
        for path in self.storage_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text())
                results.append({
                    "id": data["id"],
                    "title": data["title"],
                    "timestamp": data["turns"][-1]["timestamp"] if data["turns"] else 0
                })
            except Exception:
                continue
        return sorted(results, key=lambda x: x["timestamp"], reverse=True)
