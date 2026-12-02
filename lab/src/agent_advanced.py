from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from config import LabConfig, load_config
from memory_store import CompactMemoryManager, UserProfileStore, estimate_tokens, extract_profile_updates
from model_provider import build_chat_model
from vi_text import normalize_text


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """TODO CP3: implement Agent B / Advanced Agent.

    Required memory layers:
    1. within-session memory
    2. persistent `User.md`
    3. compact memory for long threads
    """

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=self.config.compact_keep_messages,
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}

        # (Tuỳ chọn, bonus) bật live mode khi config cho phép, ví dụ:
        # if not force_offline and self.config.live_mode:
        #     self.langchain_agent = self._maybe_build_langchain_agent()
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """Route between offline mode and live mode."""

        return self._reply_offline(user_id, thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        return self.thread_tokens.get(thread_id, 0)

    def prompt_token_usage(self, thread_id: str) -> int:
        return self.thread_prompt_tokens.get(thread_id, 0)

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return self.compact_memory.compaction_count(thread_id)

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """Deterministic advanced path with persistent User.md and compact memory."""

        updates = extract_profile_updates(message)
        if updates:
            self.profile_store.upsert_facts(user_id, updates)

        self.compact_memory.append(thread_id, "user", message)
        turn_prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)
        response_text = self._offline_response(user_id, thread_id, message)
        self.compact_memory.append(thread_id, "assistant", response_text)

        self.thread_tokens[thread_id] = (
            self.thread_tokens.get(thread_id, 0)
            + estimate_tokens(message)
            + estimate_tokens(response_text)
        )
        self.thread_prompt_tokens[thread_id] = (
            self.thread_prompt_tokens.get(thread_id, 0) + turn_prompt_tokens
        )

        return {
            "response": response_text,
            "prompt_tokens": turn_prompt_tokens,
            "mode": "offline",
        }

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        """Estimate context carried into one turn: User.md + summary + recent messages."""

        profile_text = self.profile_store.read_text(user_id)
        ctx = self.compact_memory.context(thread_id)
        summary_text = str(ctx.get("summary", ""))
        recent_messages: list[dict[str, str]] = ctx.get("messages", [])  # type: ignore[assignment]
        recent_tokens = sum(estimate_tokens(m.get("content", "")) for m in recent_messages)
        return estimate_tokens(profile_text) + estimate_tokens(summary_text) + recent_tokens

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        """Return a deterministic answer using persisted memory and thread context."""

        norm_msg = normalize_text(message).casefold()
        is_question = "?" in message or any(
            kw in norm_msg
            for kw in (
                "tên gì",
                "ở đâu",
                "sống ở",
                "làm nghề",
                "làm gì",
                "thích",
                "yêu thích",
                "nuôi",
                "style",
                "phong cách",
                "quan tâm",
                "nhắc lại",
                "nhớ gì",
            )
        )
        if not is_question:
            return "Mình đã ghi nhận và cập nhật hồ sơ nếu có thông tin mới."

        facts = self.profile_store.facts(user_id)
        if not facts:
            # Fallback to current thread context if profile has no structured facts yet
            ctx = self.compact_memory.context(thread_id)
            for msg in ctx.get("messages", [])[:-1]:  # type: ignore[index]
                if msg.get("role") == "user":
                    facts.update(extract_profile_updates(msg.get("content", "")))

        if not facts:
            return "Mình chưa có thông tin đó trong hồ sơ."

        selected: list[str] = []
        field_keywords = (
            ("name", ("tên",)),
            ("location", ("ở đâu", "sống ở", "đang sống", "sống tại", "nơi ở", "nơi mình", "chỗ ở", "thành phố")),
            ("profession", ("nghề", "công việc", "làm gì")),
            ("response_style", ("style", "phong cách", "trả lời")),
            ("interests", ("quan tâm", "hứng thú", "kỹ thuật", "lĩnh vực")),
            ("favorite_drink", ("uống", "đồ uống", "thức uống")),
            ("favorite_food", ("ăn", "món")),
            ("pet", ("thú cưng", "nuôi", "chó", "mèo")),
        )
        for key, keywords in field_keywords:
            if key in facts and any(kw in norm_msg for kw in keywords):
                selected.append(f"{key}: {facts[key]}")

        if selected:
            return "Theo hồ sơ của bạn: " + "; ".join(selected) + "."

        all_parts = [f"{k}: {v}" for k, v in facts.items()]
        return "Theo hồ sơ của bạn: " + "; ".join(all_parts) + "."

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Wire a live agent with tools and compact middleware.

        High-level design:
        - `build_chat_model(self.config.model)` for the selected provider
        - `InMemorySaver` for short-term thread state
        - tool to read `User.md`
        - tool to write/edit `User.md`
        - dynamic prompt that injects profile memory
        - summarization middleware for long threads
        """

        raise NotImplementedError
