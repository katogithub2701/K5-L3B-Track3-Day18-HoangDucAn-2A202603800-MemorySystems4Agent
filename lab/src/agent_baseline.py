from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config import LabConfig, load_config
from memory_store import estimate_tokens, extract_profile_updates
from model_provider import build_chat_model
from vi_text import normalize_text


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


class BaselineAgent:
    """TODO CP2: implement Agent A.

    Requirements:
    - Within-session memory only
    - No persistent `User.md`
    - Should forget long-term facts across new threads
    """

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[str, SessionState] = {}

        # (Tuỳ chọn, bonus) bật live mode khi config cho phép, ví dụ:
        # if not force_offline and self.config.live_mode:
        #     self.langchain_agent = self._maybe_build_langchain_agent()
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """Return the agent response and token accounting."""

        return self._reply_offline(thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        session = self.sessions.get(thread_id)
        return session.token_usage if session else 0

    def prompt_token_usage(self, thread_id: str) -> int:
        session = self.sessions.get(thread_id)
        return session.prompt_tokens_processed if session else 0

    def compaction_count(self, thread_id: str) -> int:
        # Baseline has no compact memory.
        return 0

    def memory_file_size(self, user_id: str) -> int:
        # Baseline has no persistent memory file, so memory growth is always 0.
        return 0

    def _reply_offline(self, thread_id: str, message: str) -> dict[str, Any]:
        """Deterministic within-thread offline baseline."""

        session = self.sessions.setdefault(thread_id, SessionState())
        session.messages.append({"role": "user", "content": message})

        turn_prompt_tokens = sum(estimate_tokens(m["content"]) for m in session.messages)
        response_text = self._generate_response(session.messages[:-1], message)

        session.messages.append({"role": "assistant", "content": response_text})
        session.token_usage += estimate_tokens(message) + estimate_tokens(response_text)
        session.prompt_tokens_processed += turn_prompt_tokens

        return {
            "response": response_text,
            "prompt_tokens": turn_prompt_tokens,
            "mode": "offline",
        }

    @staticmethod
    def _generate_response(history: list[dict[str, str]], message: str) -> str:
        norm_msg = normalize_text(message).casefold()
        is_question = "?" in message or any(
            kw in norm_msg
            for kw in ("tên gì", "ở đâu", "làm nghề", "làm gì", "thích", "yêu thích", "nuôi", "style", "phong cách", "quan tâm")
        )
        if not is_question:
            return "Mình đã ghi nhận trong phiên trò chuyện này."

        facts: dict[str, str] = {}
        for msg in history:
            if msg.get("role") == "user":
                facts.update(extract_profile_updates(msg.get("content", "")))

        if not facts:
            return "Mình chưa có thông tin đó trong cuộc trò chuyện này."

        parts = [f"{k}: {v}" for k, v in facts.items()]
        return "Theo cuộc trò chuyện này: " + "; ".join(parts) + "."

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Optionally wire `create_agent` + `InMemorySaver` here.

        Use `build_chat_model(self.config.model)` so the baseline can run with any supported provider.
        """

        raise NotImplementedError
