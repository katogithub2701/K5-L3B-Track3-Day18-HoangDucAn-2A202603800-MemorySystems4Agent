from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from vi_text import find_known_locations, normalize_text, split_sentences

# Schema gợi ý (CHO SẴN): các field mà câu hỏi recall trong `lab/raw-data/` cần tới.
# Không bắt buộc lưu đúng dạng key-value này (lưu câu khẳng định nguyên văn rồi truy xuất
# theo từ khoá cũng được); tách fact thành field có cấu trúc là hướng bonus "Entity extraction".
PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}


def estimate_tokens(text: str) -> int:
    """Estimate token count deterministically from normalized character length."""

    cleaned = (text or "").strip()
    if not cleaned:
        return 0
    return max(1, (len(cleaned) + 3) // 4)


def _sanitize_user_id(user_id: str) -> str:
    """Validate and sanitize user_id so it stays inside root_dir without collisions."""

    raw = (user_id or "").strip()
    if not raw or raw in {".", ".."}:
        raise ValueError("Invalid user_id")
    if any(sep in raw for sep in ("/", "\\", "..", ":", "\x00")):
        raise ValueError(f"Unsafe user_id: {user_id!r}")
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._-")
    if not slug:
        slug = "user"
    if slug != raw:
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
        slug = f"{slug}_{digest}"
    return slug


@dataclass
class UserProfileStore:
    """Persistent storage for `User.md`."""

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        safe_id = _sanitize_user_id(user_id)
        target = (self.root_dir / safe_id / "User.md").resolve()
        if not target.is_relative_to(self.root_dir.resolve()):
            raise ValueError(f"Path escapes root_dir: {user_id!r}")
        return target

    def read_text(self, user_id: str) -> str:
        path = self.path_for(user_id)
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8")

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        if not search_text:
            return False
        content = self.read_text(user_id)
        if search_text not in content:
            return False
        self.write_text(user_id, content.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        path = self.path_for(user_id)
        if not path.exists():
            return 0
        return path.stat().st_size

    def facts(self, user_id: str) -> dict[str, str]:
        """Parse stored `key: value` lines from User.md."""

        content = self.read_text(user_id)
        parsed: dict[str, str] = {}
        for line in content.splitlines():
            match = re.match(r"^-\s+\*\*([a-zA-Z0-9_]+)\*\*:\s*(.+)$", line.strip())
            if match:
                parsed[match.group(1)] = match.group(2).strip()
        return parsed

    def upsert_facts(self, user_id: str, updates: dict[str, str]) -> Path:
        """Merge new facts into User.md and persist."""

        current = self.facts(user_id)
        current.update({k: v for k, v in updates.items() if v.strip()})
        lines = [f"# User Profile: {user_id}", ""]
        for key, value in current.items():
            lines.append(f"- **{key}**: {value}")
        return self.write_text(user_id, "\n".join(lines) + "\n")


_QUESTION_PATTERNS = re.compile(
    r"(\?$|\b(phải không|đúng không|không nhỉ|tên gì|ở đâu|làm nghề gì|thích gì|gì vậy|như thế nào|bao nhiêu)\b)",
    re.IGNORECASE,
)
_NOISE_PATTERNS = re.compile(
    r"\b(chỉ là câu đùa|câu đùa|đùa thôi|nói đùa|nơi đi họp|chỉ đi họp|bay ra họp|đi công tác|chuyến công tác|tạm thời|ghé qua)\b",
    re.IGNORECASE,
)
_NEGATION_PREFIX = re.compile(
    r"(không còn|không sống|không ở|không làm|không phải|rời khỏi|chuyển khỏi|trước đây|từng ở)",
    re.IGNORECASE,
)


def _is_question(sentence: str) -> bool:
    if "?" in sentence:
        return True
    if _QUESTION_PATTERNS.search(sentence):
        return True
    if re.search(r"\b(mình|tôi|em|anh|chị)\s+có\s+.+\s+không\b", sentence, re.IGNORECASE):
        return True
    return False


def _clean_value(raw: str) -> str:
    value = raw.strip(" .,;:\"'()[]")
    value = re.split(r"\b(?:nhưng|chứ|vì|nên|và\s+mình|mà\s+mình)\b", value, maxsplit=1, flags=re.IGNORECASE)[0]
    return value.strip(" .,;:\"'()[]")


def extract_profile_updates(message: str) -> dict[str, str]:
    """Convert raw user text into stable profile facts, handling corrections and noise."""

    updates: dict[str, str] = {}
    for sentence in split_sentences(message):
        if not sentence or _is_question(sentence):
            continue

        clauses = [c.strip() for c in re.split(r"[;,]|\b(?:nhưng|chứ)\b", sentence) if c.strip()]
        for clause in clauses:
            if _NOISE_PATTERNS.search(clause):
                continue

            # Location
            if re.search(
                r"\b(sống ở|đang ở|hiện ở|ở tại|nơi ở(?:\s+hiện tại)?\s+(?:là|đã cập nhật)|chuyển sang|chuyển về|chuyển tới|chuyển đến|mình ở|tôi ở|làm việc ở)\b",
                clause,
                re.IGNORECASE,
            ):
                if not _NEGATION_PREFIX.search(clause):
                    locs = find_known_locations(clause)
                    if locs:
                        updates["location"] = locs[-1][0]

            # Name
            name_match = re.search(
                r"\b(?:[Mm]ình|[Tt]ôi|[Ee]m|[Aa]nh|[Cc]hị)\s+tên\s+(?:là\s+)?([A-ZĐÀ-Ỹ][^\d,.!?]{1,40})",
                clause,
                re.UNICODE,
            ) or re.search(
                r"\b[Tt]ên\s+(?:của\s+)?(?:[Mm]ình|[Tt]ôi|[Ee]m)?\s*(?:là\s+)?([A-ZĐÀ-Ỹ][^\d,.!?]{1,40})",
                clause,
                re.UNICODE,
            )
            if name_match and not _NEGATION_PREFIX.search(clause):
                updates["name"] = _clean_value(name_match.group(1))

            # Profession
            prof_match = re.search(
                r"\b(?:nghề(?:\s+nghiệp)?(?:\s+hiện tại|\s+của\s+mình)?(?:\s+vẫn)?\s+là|công việc(?:\s+hiện tại)?\s+là|(?:mình|tôi)\s+(?:đang\s+)?làm(?:\s+nghề)?)\s+([^,.!?]{2,50})",
                clause,
                re.IGNORECASE,
            )
            if prof_match and not _NEGATION_PREFIX.search(clause):
                prof_val = _clean_value(prof_match.group(1))
                if prof_val and not re.match(r"^(ở|tại)\b", prof_val, re.IGNORECASE):
                    updates["profession"] = prof_val

            # Response style
            style_match = re.search(
                r"\b(?:style\s+trả lời[^:]*:\s*|(?:câu\s+)?trả lời\s+(?:theo\s+dạng\s+|theo\s+kiểu\s+|một\s+cách\s+)?|phong cách trả lời(?:\s+là)?\s+|hãy trả lời(?:\s+mình)?\s+)([^,.!?]{3,60})",
                clause,
                re.IGNORECASE,
            )
            if style_match and not _NEGATION_PREFIX.search(clause):
                updates["response_style"] = _clean_value(style_match.group(1))

            # Favorite drink
            drink_match = re.search(
                r"\b(?:đồ uống|thức uống)\s+yêu thích(?:\s+của\s+mình)?\s+là\s+([^,.!?]{2,50})|\b(?:mình|tôi)\s+(?:rất\s+)?thích\s+uống\s+([^,.!?]{2,50})",
                clause,
                re.IGNORECASE,
            )
            if drink_match and not _NEGATION_PREFIX.search(clause):
                val = drink_match.group(1) or drink_match.group(2)
                updates["favorite_drink"] = _clean_value(val)

            # Favorite food
            food_match = re.search(
                r"\b(?:món ăn|món)\s+yêu thích(?:\s+của\s+mình)?\s+là\s+([^,.!?]{2,50})|\b(?:mình|tôi)\s+(?:rất\s+)?thích\s+ăn\s+([^,.!?]{2,50})",
                clause,
                re.IGNORECASE,
            )
            if food_match and not _NEGATION_PREFIX.search(clause):
                val = food_match.group(1) or food_match.group(2)
                updates["favorite_food"] = _clean_value(val)

            # Pet
            pet_match = re.search(
                r"\b(?:thú cưng(?:\s+của\s+mình)?\s+là|(?:mình|tôi)\s+(?:có\s+)?nuôi(?:\s+một)?)\s+([^,.!?]{2,50})",
                clause,
                re.IGNORECASE,
            )
            if pet_match and not _NEGATION_PREFIX.search(clause):
                updates["pet"] = _clean_value(pet_match.group(1))

            # Interests
            interest_match = re.search(
                r"\b(?:mối quan tâm(?:\s+kỹ thuật)?\s+là|(?:mình|tôi)\s+(?:đang\s+)?(?:quan tâm|hứng thú|tìm hiểu)(?:\s+đến|\s+về|\s+với)?)\s+([^,.!?]{2,60})",
                clause,
                re.IGNORECASE,
            )
            if interest_match and not _NEGATION_PREFIX.search(clause):
                updates["interests"] = _clean_value(interest_match.group(1))

    return updates


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Create a compact summary of older messages while preserving key facts."""

    fact_lines: list[str] = []
    other_lines: list[str] = []
    seen: set[str] = set()

    for msg in messages:
        content = normalize_text(str(msg.get("content", "")))
        if not content:
            continue
        facts = extract_profile_updates(content)
        if facts:
            fact_text = "; ".join(f"{k}: {v}" for k, v in facts.items())
            entry = f"- [Fact] {fact_text}"
            if entry not in seen:
                seen.add(entry)
                fact_lines.append(entry)
        else:
            snippet = content[:100] + ("..." if len(content) > 100 else "")
            role = msg.get("role", "user")
            entry = f"- {role}: {snippet}"
            if entry not in seen:
                seen.add(entry)
                other_lines.append(entry)

    combined = fact_lines + other_lines[-max(1, max_items - len(fact_lines)):]
    return "\n".join(combined[:max_items])


@dataclass
class CompactMemoryManager:
    """Compact memory manager for long threads."""

    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)

    def _ensure_thread(self, thread_id: str) -> dict[str, object]:
        if thread_id not in self.state:
            self.state[thread_id] = {"messages": [], "summary": "", "compactions": 0}
        return self.state[thread_id]

    def append(self, thread_id: str, role: str, content: str) -> None:
        thread = self._ensure_thread(thread_id)
        messages: list[dict[str, str]] = thread["messages"]  # type: ignore[assignment]
        messages.append({"role": role, "content": content})

        summary = str(thread["summary"])
        total_tokens = estimate_tokens(summary) + sum(estimate_tokens(m["content"]) for m in messages)
        if total_tokens > self.threshold_tokens and len(messages) > self.keep_messages:
            cutoff = len(messages) - max(0, self.keep_messages)
            older = messages[:cutoff]
            recent = messages[cutoff:]
            new_chunk = summarize_messages(older)
            merged_lines: list[str] = []
            seen: set[str] = set()
            for line in (summary.splitlines() + new_chunk.splitlines()):
                cleaned = line.strip()
                if cleaned and cleaned not in seen:
                    seen.add(cleaned)
                    merged_lines.append(cleaned)
            # Keep fact lines first and most recent summary lines, capped at 10 lines
            fact_lines = [l for l in merged_lines if l.startswith("- [Fact]")]
            other_lines = [l for l in merged_lines if not l.startswith("- [Fact]")]
            keep_others = max(1, 10 - len(fact_lines))
            thread["summary"] = "\n".join(fact_lines + other_lines[-keep_others:])
            thread["messages"] = recent
            thread["compactions"] = int(thread["compactions"]) + 1

    def context(self, thread_id: str) -> dict[str, object]:
        thread = self.state.get(thread_id)
        if not thread:
            return {"messages": [], "summary": "", "compactions": 0}
        return {
            "messages": list(thread["messages"]),  # type: ignore[arg-type]
            "summary": str(thread["summary"]),
            "compactions": int(thread["compactions"]),
        }

    def compaction_count(self, thread_id: str) -> int:
        thread = self.state.get(thread_id)
        return int(thread["compactions"]) if thread else 0
