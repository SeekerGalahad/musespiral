"""v1.4 Wave 2 (F2) 资讯雷达历史日期切换、并发写锁与 AI 超时加固单测（纯本地零网络）。"""
from __future__ import annotations

import concurrent.futures
from pathlib import Path

import pytest

from musespiral.services import radar_bridge_service as rbs
from musespiral.studio.handlers.radar import _radar_dates_payload
from musespiral.studio.security import _HttpError, _StudioContext

_TEST_LINK = "".join(("https", ":", "//", "198.51.100.1/mcp"))

_SAMPLE_DIGEST = f"""---
title: "资讯雷达 2026-12-21"
type: radar_report
radar: info_radar
generated_at: "2026-12-21"
window: daily
count: 10
s_count: 1
---

# 资讯雷达 · 2026-12-21

## 今日综述（模型推断）

1. **Agent 工程化拐点**
   - 为什么重要：多智能体协作进入生产验证阶段。
   - 依据：[Local-First AI]({_TEST_LINK})

## 今日要点（S 级 1 条）

- [本地优先知识库]({_TEST_LINK}) · DevWeekly · 工具链
  离线同步与轻量检索成为趋势。
"""


def test_list_radar_dates_descending_and_skips_sensitive(tmp_path: Path) -> None:
    radar_dir = tmp_path / "radar"
    radar_dir.mkdir()
    (radar_dir / "资讯雷达-2026-12-19.md").write_text(_SAMPLE_DIGEST, encoding="utf-8")
    (radar_dir / "资讯雷达-2026-12-21.md").write_text(_SAMPLE_DIGEST, encoding="utf-8")
    (radar_dir / "资讯雷达-2026-12-20.md").write_text(_SAMPLE_DIGEST, encoding="utf-8")
    (radar_dir / "99-敏感归档.md").write_text("sensitive", encoding="utf-8")
    (radar_dir / "notes.md").write_text("ignore", encoding="utf-8")

    res = rbs.list_radar_dates(radar_dir, limit=2)
    assert res["ok"] is True
    assert res["available"] is True
    assert res["latest"] == "2026-12-21"
    assert [d["date"] for d in res["dates"]] == ["2026-12-21", "2026-12-20"]

    missing = rbs.list_radar_dates(tmp_path / "nonexistent")
    assert missing["ok"] is True
    assert missing["available"] is False
    assert missing["dates"] == []


def test_radar_dates_http_handler_and_source_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    radar_dir = tmp_path / "radar"
    radar_dir.mkdir()
    (radar_dir / "资讯雷达-2026-12-21.md").write_text(_SAMPLE_DIGEST, encoding="utf-8")
    monkeypatch.setenv("MUSESPIRAL_RADAR_DIR", str(radar_dir))
    ctx = _StudioContext(root=tmp_path)

    payload = _radar_dates_payload(ctx, {"limit": ["14"]})
    assert payload["available"] is True
    assert payload["dates"][0]["date"] == "2026-12-21"

    with pytest.raises(_HttpError) as exc_info:
        _radar_dates_payload(ctx, {"source": ["99-敏感归档.md"]})
    assert exc_info.value.code == 400


def test_draft_from_radar_concurrent_writes_no_collision_and_ai_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    radar_dir = tmp_path / "radar"
    radar_dir.mkdir()
    (radar_dir / "资讯雷达-2026-12-21.md").write_text(_SAMPLE_DIGEST, encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()

    def _run_one(_i: int) -> str:
        res = rbs.draft_from_radar(ws, path_or_dir=radar_dir, date="2026-12-21", use_ai=False)
        return str(res["article_path"])

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        paths = list(pool.map(_run_one, range(4)))
    assert len(set(paths)) == 4
    for rel in paths:
        assert (ws / rel).is_file()

    captured: dict[str, object] = {}

    def _fake_chat_policed(messages, *, task="compose", cache=False, timeout=None, **kwargs):
        captured["task"] = task
        captured["cache"] = cache
        captured["timeout"] = timeout
        return {"text": "# AI 专栏\n\n正文内容。"}

    monkeypatch.setattr(rbs, "ai_configured", lambda _t: True)
    monkeypatch.setattr(rbs, "chat_policed", _fake_chat_policed)
    res_ai = rbs.draft_from_radar(ws, path_or_dir=radar_dir, date="2026-12-21", use_ai=True)
    assert res_ai["used_ai"] is True
    assert captured["timeout"] == 90
