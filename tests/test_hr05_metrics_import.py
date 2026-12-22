"""HR-05 tests: platform metrics CSV/Excel import -> publish_log backfill -> attribution weights."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from musespiral.core.analytics.metrics_import import parse_metrics_csv
from musespiral.services.metrics_import_service import (
    compute_title_style_weights,
    import_platform_metrics,
)
from musespiral.studio import insight_actions
from musespiral.studio.security import _StudioContext


def test_parse_metrics_csv_chinese_headers_and_units() -> None:
    csv_text = "\n".join([
        "图文标题,阅读人数,分享次数,在看数,完读率,发布时间,平台",
        "为什么大家都在用 AI 写作,1.2万,320,450,48.5%,2026-12-10,公众号",
        "3个让你效率翻倍的技巧,\"2,400\",80,120,62%,2026-12-11,小红书",
        "空指标行,-,-,-,,2026-12-12,公众号",
    ])
    rows = parse_metrics_csv(csv_text)
    assert len(rows) == 2
    assert rows[0]["title"] == "为什么大家都在用 AI 写作"
    assert rows[0]["reads"] == 12000
    assert rows[0]["shares"] == 320
    assert rows[0]["likes"] == 450
    assert rows[0]["completion_rate"] == 0.485
    assert rows[0]["platform"] == "mp"
    assert rows[1]["reads"] == 2400
    assert rows[1]["platform"] == "xhs"


def test_import_metrics_backfills_publish_log_and_computes_weights(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Isolate home publish_log so test is deterministic
    monkeypatch.setattr("musespiral.config.home_dir", lambda: tmp_path / "home")
    (tmp_path / "home").mkdir()

    # Pre-seed 1 existing publish_log entry to verify title matching
    existing_log = tmp_path / "publish_log.jsonl"
    existing_log.write_text(
        json.dumps(
            {
                "ts": "2026-12-01T10:00:00",
                "action": "publish",
                "platform": "mp",
                "title": "为什么复盘这么重要",
                "article": "articles/review.md",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    csv_text = "\n".join([
        "标题,阅读数,分享数,发布时间",
        "为什么复盘这么重要,5000,120,2026-12-10",
        "为什么大家都忽略了节奏,4200,90,2026-12-11",
        "今天的随笔记录,1000,10,2026-12-12",
        "周末阅读笔记,1100,12,2026-12-13",
        "日常工作整理,900,8,2026-12-14",
    ])
    res = import_platform_metrics(tmp_path, csv_text=csv_text, platform="mp")
    assert res["ok"] is True
    assert res["parsed"] == 5
    assert res["imported"] == 5
    assert res["matched_existing"] == 1
    assert res["sufficient"] is True
    assert res["attribution_sample_count"] >= 5
    weights = res["title_style_weights"]
    assert "question" in weights
    assert weights["question"] > weights.get("plain", 1.0)

    # Also verify studio action routing via /api/insight/attribution_brief
    ctx = _StudioContext(root=tmp_path)
    payload = insight_actions.attribution_payload(ctx, {})
    assert payload["ok"] is True
    assert payload["title_style_weights"] == weights

    action_res = insight_actions._action_brief(
        ctx,
        {"confirm": True, "action": "import_metrics", "csv_text": csv_text, "platform": "mp"},
    )
    assert action_res["ok"] is True
    assert action_res["imported"] == 5
    assert action_res["attribution_sample_count"] == 5

    # Re-importing updated metrics for an existing title updates in place without duplicating lines
    updated_csv = "\n".join([
        "标题,阅读数,分享数,发布时间",
        "为什么复盘这么重要,8000,200,2026-12-10",
    ])
    upd = import_platform_metrics(tmp_path, csv_text=updated_csv, platform="mp")
    assert upd["ok"] is True
    assert upd["attribution_sample_count"] == 5
    lines = [
        json.loads(line)
        for line in existing_log.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == 5
    matched = [r for r in lines if r.get("title") == "为什么复盘这么重要"]
    assert len(matched) == 1
    assert matched[0]["reads"] == 8000
    assert matched[0]["article"] == "articles/review.md"


def test_compute_title_style_weights_empty_when_insufficient() -> None:
    assert compute_title_style_weights({"sufficient": False}) == {}
