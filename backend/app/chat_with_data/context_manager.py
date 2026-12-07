"""Bounded per-session conversation context manager (ported from dsa-aiml-text-to-insight)."""

from __future__ import annotations

import collections
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

SESSION_TTL_SECONDS = 3600


@dataclass
class TurnRecord:
    turn_id: str
    user_query: str
    classification: str  # INDEPENDENT | RELATED
    chain_id: str
    timestamp: str
    sql: str | None = None
    summary_text: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn_id": self.turn_id,
            "user_query": self.user_query,
            "classification": self.classification,
            "chain_id": self.chain_id,
            "timestamp": self.timestamp,
            "sql": self.sql,
            "summary_text": self.summary_text,
        }


class SessionState:
    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self.history: collections.deque[TurnRecord] = collections.deque(maxlen=5)
        self.active_chain_id: str | None = None
        self.active_chain_turns: list[TurnRecord] = []
        self.last_accessed = time.time()

    def touch(self) -> None:
        self.last_accessed = time.time()

    def reset_chain(self) -> str:
        self.active_chain_id = str(uuid.uuid4())
        self.active_chain_turns = []
        return self.active_chain_id

    def add_turn(self, user_query: str, classification: str) -> TurnRecord:
        self.touch()
        if classification == "INDEPENDENT" or not self.active_chain_id:
            chain_id = self.reset_chain()
        else:
            chain_id = self.active_chain_id

        rec = TurnRecord(
            turn_id=str(uuid.uuid4()),
            user_query=user_query,
            classification=classification,
            chain_id=chain_id,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        self.history.append(rec)
        self.active_chain_turns.append(rec)
        return rec

    def update_last_turn(self, *, sql: str | None = None, summary_text: str | None = None) -> None:
        self.touch()
        if self.active_chain_turns:
            if sql is not None:
                self.active_chain_turns[-1].sql = sql
            if summary_text is not None:
                self.active_chain_turns[-1].summary_text = summary_text

    def get_active_context_history(self) -> list[dict[str, str]]:
        self.touch()
        return [
            {
                "user_query": t.user_query,
                "sql": t.sql or "",
                "summary": (t.summary_text or "")[:240],
            }
            for t in self.active_chain_turns
        ]


class SessionContextManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, SessionState] = {}

    def get_session(self, session_id: str) -> SessionState:
        with self._lock:
            now = time.time()
            expired = [k for k, v in self._sessions.items() if now - v.last_accessed > SESSION_TTL_SECONDS]
            for k in expired:
                del self._sessions[k]
            if session_id not in self._sessions:
                self._sessions[session_id] = SessionState(session_id)
            else:
                self._sessions[session_id].touch()
            return self._sessions[session_id]

    def clear_session(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)


context_manager = SessionContextManager()
