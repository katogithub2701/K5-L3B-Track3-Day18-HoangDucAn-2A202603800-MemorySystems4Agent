from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import CompactMemoryManager, UserProfileStore


def make_config(tmp_path: Path):
    """Build an isolated config for tests."""

    base = load_config()
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    return replace(
        base,
        state_dir=state_dir,
        compact_threshold_tokens=120,
        compact_keep_messages=2,
        live_mode=False,
    )


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    """Verify `User.md` can be created, updated, and edited."""

    store = UserProfileStore(tmp_path / "profiles")
    assert store.read_text("alice") == ""

    path = store.write_text("alice", "Tên: An\nNơi ở: Hà Nội\n")
    assert path.exists()
    assert "Hà Nội" in store.read_text("alice")

    assert store.edit_text("alice", "Hà Nội", "Đà Nẵng") is True
    assert "Đà Nẵng" in store.read_text("alice")
    assert "Hà Nội" not in store.read_text("alice")
    assert store.edit_text("alice", "Không tồn tại", "Huế") is False
    assert store.file_size("alice") > 0


def test_compact_trigger(tmp_path: Path) -> None:
    """Verify long threads trigger compaction while preserving recent messages."""

    manager = CompactMemoryManager(threshold_tokens=60, keep_messages=2)
    manager.append("t1", "user", "Mình tên là Minh Quân.")
    for idx in range(6):
        manager.append("t1", "user", f"Đoạn hội thoại dài số {idx}: " + ("chi tiết kỹ thuật " * 12))

    ctx = manager.context("t1")
    assert manager.compaction_count("t1") > 0
    assert ctx["compactions"] == manager.compaction_count("t1")
    assert len(ctx["messages"]) == 2
    assert "Minh Quân" in str(ctx["summary"])


def test_cross_session_recall(tmp_path: Path) -> None:
    """Verify advanced remembers across sessions and baseline does not."""

    cfg = make_config(tmp_path)
    base = BaselineAgent(cfg, force_offline=True)
    adv = AdvancedAgent(cfg, force_offline=True)

    base.reply("user_1", "train", "Mình tên là Bảo Trâm. Mình đang sống ở Cần Thơ.")
    adv.reply("user_1", "train", "Mình tên là Bảo Trâm. Mình đang sống ở Cần Thơ.")

    base_ans = base.reply("user_1", "fresh_thread", "Mình tên gì và ở đâu?")["response"].casefold()
    adv_reloaded = AdvancedAgent(cfg, force_offline=True)
    adv_ans = adv_reloaded.reply("user_1", "fresh_thread", "Mình tên gì và ở đâu?")["response"].casefold()

    assert "bảo trâm" not in base_ans
    assert "bảo trâm" in adv_ans and "cần thơ" in adv_ans


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    """Compare prompt load of baseline vs advanced on a long thread."""

    cfg = make_config(tmp_path)
    base = BaselineAgent(cfg, force_offline=True)
    adv = AdvancedAgent(cfg, force_offline=True)

    for idx in range(20):
        msg = f"Lượt {idx}: " + ("bối cảnh hệ thống phân tán và log dài " * 10)
        base.reply("user_long", "long_thread", msg)
        adv.reply("user_long", "long_thread", msg)

    assert adv.compaction_count("long_thread") > 0
    assert 0 < adv.prompt_token_usage("long_thread") < base.prompt_token_usage("long_thread")
