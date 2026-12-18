"""Ephemeral, per-conversation context for the first JARVIS phase."""
from __future__ import annotations

from collections import OrderedDict
from threading import Lock
from typing import Any
from uuid import uuid4


class ConversationManager:
    def __init__(self, max_conversations: int = 50, max_messages: int = 24) -> None:
        self.max_conversations = max_conversations
        self.max_messages = max_messages
        self._items: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        self._lock = Lock()

    def get_or_create(self, conversation_id: str | None = None) -> tuple[str, list[dict[str, Any]]]:
        with self._lock:
            identifier = conversation_id or uuid4().hex
            messages = self._items.setdefault(identifier, [])
            self._items.move_to_end(identifier)
            while len(self._items) > self.max_conversations:
                self._items.popitem(last=False)
            return identifier, list(messages)

    def append(self, conversation_id: str, *messages: dict[str, Any]) -> None:
        with self._lock:
            items = self._items.setdefault(conversation_id, [])
            items.extend(messages)
            self._items[conversation_id] = items[-self.max_messages :]

    def reset(self, conversation_id: str) -> bool:
        with self._lock:
            return self._items.pop(conversation_id, None) is not None
