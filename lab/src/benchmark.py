from __future__ import annotations

import json
import tempfile
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from tabulate import tabulate

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").casefold()


def load_conversations(path: Path) -> list[dict[str, Any]]:
    """Read JSON conversations from disk."""

    return json.loads(path.read_text(encoding="utf-8"))


def recall_points(answer: str, expected: list[str]) -> float:
    """Return 0 / 0.5 / 1 depending on how many expected facts appear."""

    if not expected:
        return 0.0
    norm_answer = _norm(answer)
    hits = sum(1 for item in expected if _norm(item) in norm_answer)
    if hits == len(expected):
        return 1.0
    if hits > 0:
        return 0.5
    return 0.0


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Lightweight deterministic quality heuristic in [0, 5] for offline mode."""

    cleaned = (answer or "").strip()
    if not cleaned:
        return 0.0
    recall = recall_points(cleaned, expected)
    score = 4.0 * recall
    is_unknown = "chưa có thông tin" in _norm(cleaned) or "không biết" in _norm(cleaned)
    if not is_unknown and len(cleaned) >= 10:
        score += 1.0 if recall > 0 else 0.5
    elif len(cleaned) > 0:
        score += 0.5
    return min(5.0, round(score, 2))


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    """Evaluate one agent over many conversations using fresh recall threads."""

    user_ids = list(dict.fromkeys(str(conv["user_id"]) for conv in conversations))
    initial_sizes = {uid: agent.memory_file_size(uid) for uid in user_ids}
    used_threads: list[str] = []
    recall_scores: list[float] = []
    quality_scores: list[float] = []

    for conv_idx, conv in enumerate(conversations):
        user_id = str(conv["user_id"])
        conv_id = str(conv.get("id", f"conv_{conv_idx}"))
        train_thread = f"train::{conv_id}::{conv_idx}"
        used_threads.append(train_thread)

        for turn in conv.get("turns", []):
            if isinstance(turn, dict):
                message = str(turn.get("content") or turn.get("message") or "")
            else:
                message = str(turn)
            agent.reply(user_id, train_thread, message)

        for q_idx, q in enumerate(conv.get("recall_questions", [])):
            question = str(q["question"])
            expected = [str(item) for item in q.get("expected_contains", [])]
            recall_thread = f"recall::{conv_id}::{conv_idx}::{q_idx}"
            used_threads.append(recall_thread)

            result = agent.reply(user_id, recall_thread, question)
            answer = str(result.get("response", ""))
            recall_scores.append(recall_points(answer, expected))
            quality_scores.append(heuristic_quality(answer, expected))

    agent_tokens_only = sum(agent.token_usage(tid) for tid in used_threads)
    prompt_tokens_processed = sum(agent.prompt_token_usage(tid) for tid in used_threads)
    compactions = sum(agent.compaction_count(tid) for tid in used_threads)
    memory_growth_bytes = sum(agent.memory_file_size(uid) - initial_sizes[uid] for uid in user_ids)

    avg_recall = sum(recall_scores) / len(recall_scores) if recall_scores else 0.0
    avg_quality = sum(quality_scores) / len(quality_scores) if quality_scores else 0.0

    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=agent_tokens_only,
        prompt_tokens_processed=prompt_tokens_processed,
        recall_score=round(avg_recall, 4),
        response_quality=round(avg_quality, 2),
        memory_growth_bytes=memory_growth_bytes,
        compactions=compactions,
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    """Format benchmark rows as a markdown table."""

    headers = [
        "Agent",
        "Agent tokens only",
        "Prompt tokens processed",
        "Cross-session recall",
        "Response quality",
        "Memory growth (bytes)",
        "Compactions",
    ]
    table_data = [
        [
            r.agent_name,
            r.agent_tokens_only,
            r.prompt_tokens_processed,
            f"{r.recall_score:.2f}",
            f"{r.response_quality:.2f}",
            r.memory_growth_bytes,
            r.compactions,
        ]
        for r in rows
    ]
    return tabulate(table_data, headers=headers, tablefmt="github")


def _run_suite(conversations: list[dict[str, Any]], base_config) -> list[BenchmarkRow]:
    rows: list[BenchmarkRow] = []
    for name, agent_cls in (("Baseline", BaselineAgent), ("Advanced", AdvancedAgent)):
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_dir = Path(tmp_dir)
            state_dir.mkdir(parents=True, exist_ok=True)
            suite_config = replace(base_config, state_dir=state_dir)
            agent = agent_cls(suite_config, force_offline=True)
            rows.append(run_agent_benchmark(name, agent, conversations, suite_config))
    return rows


def main() -> None:
    """Run both benchmark suites in isolated temporary directories."""

    config = load_config(Path(__file__).resolve().parents[2])
    standard = load_conversations(config.data_dir / "conversations.json")
    stress = load_conversations(config.data_dir / "advanced_long_context.json")

    print("## Standard Benchmark (10 conversations / 101 turns / 14 recall questions)")
    print(format_rows(_run_suite(standard, config)))
    print()
    print("## Long-Context Stress Benchmark (1 conversation / 16 turns / 3 recall questions)")
    print(format_rows(_run_suite(stress, config)))


if __name__ == "__main__":
    main()
