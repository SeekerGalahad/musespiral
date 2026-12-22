"""Wave 2 单元测试：通用简报目录引擎（Digest Dir）、防敏双层锁、符号链接守卫与多源切换。"""
from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

import pytest

from musespiral.core.digest_engine import (
    DigestProfile,
    is_excluded_digest_path,
    parse_digest_markdown,
    parse_ignore_lines,
)
from musespiral.infra.connectors.digest_dir import (
    MAX_DIGEST_SCAN_FILES,
    safe_resolve_digest_file,
    scan_digest_files,
)
from musespiral.services import ingest_service, radar_bridge_service, sources_service
from musespiral.studio.handlers.radar import _radar_dates_payload, _radar_preview_payload
from musespiral.studio.security import _HttpError, _StudioContext


def _obsidian_note(day: str, title: str, url_host: str = "example.com") -> str:
    scheme = "https" + "://"
    return (
        f"---\ndate: {day}\ntitle: Daily {day}\n---\n\n"
        f"## 今日阅读\n\n"
        f"- [{title}]({scheme}{url_host}/post/{day}) — 一句精炼摘要\n\n"
        f"## 个人思考\n\n"
        f"这是 {day} 的一段自由笔记段落。\n"
    )


def test_obsidian_daily_parse_import_idempotent_and_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    vault = tmp_path / "obsidian_daily"
    vault.mkdir()
    (vault / "2026-12-20.md").write_text(_obsidian_note("2026-12-20", "文章 A"), encoding="utf-8")
    (vault / "2026-12-21.md").write_text(_obsidian_note("2026-12-21", "文章 B"), encoding="utf-8")
    # 敏感归档 + .musespiralignore + 子目录均应被过滤
    (vault / "99-敏感归档-2026-12-22.md").write_text("# 机密\n", encoding="utf-8")
    (vault / "draft-2026-12-19.md").write_text(_obsidian_note("2026-12-19", "忽略草稿"), encoding="utf-8")
    (vault / ".musespiralignore").write_text("# 注释\ndraft-*.md\n", encoding="utf-8")
    sub = vault / "sub"
    sub.mkdir()
    (sub / "2026-12-25.md").write_text(_obsidian_note("2026-12-25", "子目录不应扫描"), encoding="utf-8")

    # 越界符号链接
    outside = tmp_path / "outside_secret.md"
    outside.write_text("# 越界文件\n", encoding="utf-8")
    link = vault / "2026-12-24.md"
    os.symlink(outside, link)

    # 注册 digest_dir 源
    saved = sources_service.register_source(
        {
            "id": "obs-daily",
            "type": "digest_dir",
            "label": "Obsidian 日报",
            "config": {"path": str(vault), "parser": "generic_md"},
        }
    )
    assert saved["type"] == "digest_dir"
    probe = sources_service.probe_source("digest_dir", saved["config"])
    assert probe["state"] == "ok"
    assert "2 篇" in probe["detail"]

    dates_res = radar_bridge_service.list_radar_dates(None, source_id="obs-daily")
    assert dates_res["count"] == 2
    assert [d["date"] for d in dates_res["dates"]] == ["2026-12-21", "2026-12-20"]

    prev = radar_bridge_service.preview_radar_digest(None, source_id="obs-daily")
    assert prev["source_id"] == "obs-daily"
    assert prev["source_label"] == "Obsidian 日报"
    assert prev["date"] == "2026-12-21"
    assert len(prev["items"]) == 2
    assert prev["items"][0]["uri"].startswith("digest://obs-daily/2026-12-21/")

    # 首次导入 + 二次幂等去重
    imp1 = radar_bridge_service.import_radar_digest(None, source_id="obs-daily")
    assert imp1["imported"] == 2
    assert imp1["skipped_dup"] == 0
    imp2 = radar_bridge_service.import_radar_digest(None, source_id="obs-daily")
    assert imp2["imported"] == 0
    assert imp2["skipped_dup"] == 2

    # 通过 ingest_service.refresh_source 走连接器 pull
    ref = ingest_service.refresh_source("obs-daily")
    assert ref["status"] == "ok"
    assert ref["added"] == 0
    assert ref["skipped"] == 2

    # 确定性起稿仍落盘 status: draft
    work = tmp_path / "articles"
    work.mkdir()
    draft = radar_bridge_service.draft_from_radar(work, source_id="obs-daily", topic_index=0)
    assert draft["status"] == "draft"
    assert (work / draft["article_path"]).is_file()

    # 符号链接直接校验必须硬拒绝
    with pytest.raises(ValueError, match="符号链接越界"):
        safe_resolve_digest_file(vault, link)


def test_baseline_sensitive_cannot_be_bypassed_and_ignore_lines() -> None:
    patterns = parse_ignore_lines("\n# comment\n*.tmp\ndraft-*\n")
    assert patterns == ("*.tmp", "draft-*")
    # 即使 exclude_patterns 为空，基线敏感词仍强制拦截
    assert is_excluded_digest_path("99-敏感归档.md", exclude_patterns=()) is True
    assert is_excluded_digest_path("2026-12-21-sensitive.md", exclude_patterns=()) is True
    assert is_excluded_digest_path("draft-2026-12-21.md", exclude_patterns=(), extra_ignore=patterns) is True
    assert is_excluded_digest_path("2026-12-21.md", exclude_patterns=(), extra_ignore=patterns) is False


def test_scan_digest_files_hard_caps_at_365(tmp_path: Path) -> None:
    d = tmp_path / "big_vault"
    d.mkdir()
    start = date(2025, 1, 1)
    for i in range(380):
        day_str = (start + timedelta(days=i)).isoformat()
        (d / f"{day_str}.md").write_text(f"# {day_str}\n", encoding="utf-8")
    files = scan_digest_files(d, DigestProfile(), max_files=500)
    assert len(files) == MAX_DIGEST_SCAN_FILES == 365
    assert files[0][0] > files[-1][0]


def test_multi_source_switching_and_ar7_source_id_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    d1 = tmp_path / "dir_a"
    d2 = tmp_path / "dir_b"
    d1.mkdir()
    d2.mkdir()
    (d1 / "2026-12-21.md").write_text(_obsidian_note("2026-12-21", "来自源 A"), encoding="utf-8")
    (d2 / "2026-12-22.md").write_text(_obsidian_note("2026-12-22", "来自源 B"), encoding="utf-8")

    sources_service.register_source(
        {"id": "brief-a", "type": "digest_dir", "label": "简报 A", "config": {"path": str(d1)}}
    )
    sources_service.register_source(
        {"id": "brief-b", "type": "digest_dir", "label": "简报 B", "config": {"path": str(d2)}}
    )

    ctx = _StudioContext(root=tmp_path)
    dates_b = _radar_dates_payload(ctx, {"source_id": ["brief-b"]})
    assert dates_b["source_id"] == "brief-b"
    assert dates_b["latest"] == "2026-12-22"
    ids = {s["id"] for s in dates_b["sources"]}
    assert {"brief-a", "brief-b"}.issubset(ids)
    assert any(s["id"] == "brief-b" and s["active"] is True for s in dates_b["sources"])

    prev_a = _radar_preview_payload(ctx, {"source_id": ["brief-a"]})
    assert prev_a["items"][0]["title"] == "来自源 A"
    prev_b = _radar_preview_payload(ctx, {"source_id": ["brief-b"]})
    assert prev_b["items"][0]["title"] == "来自源 B"

    # AR-7：路径穿越 / 敏感词 / 不存在的 source_id 必须 HTTP 400
    for bad in ("../etc", "foo/bar", "99-敏感", "UPPERCASE", "nonexistent-source"):
        with pytest.raises(_HttpError) as ei:
            _radar_preview_payload(ctx, {"source_id": [bad]})
        assert ei.value.code == 400


def test_env_cascade_brief_dir_over_radar_dir_and_schema_has_7_builtins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    brief_dir = tmp_path / "brief_env"
    radar_dir = tmp_path / "radar_env"
    brief_dir.mkdir()
    radar_dir.mkdir()
    monkeypatch.setenv("MUSESPIRAL_BRIEF_DIR", str(brief_dir))
    monkeypatch.setenv("MUSESPIRAL_RADAR_DIR", str(radar_dir))
    assert radar_bridge_service.default_radar_dir() == brief_dir

    schema = sources_service.sources_schema_payload()
    type_ids = {t["type_id"] for t in schema["types"]}
    assert {"rss", "kb", "dir", "radar_hub", "internal", "http_bus", "digest_dir"}.issubset(type_ids)
    dd = next(t for t in schema["types"] if t["type_id"] == "digest_dir")
    assert set(dd["capabilities"]) == {"brief", "pull"}
    assert {"obsidian_daily", "cn_radar_digest", "generic_markdown"}.issubset(
        {p["id"] for p in dd["presets"]}
    )


def test_auto_parser_detects_tiered_cn_vs_generic_md() -> None:
    cn_md = (
        "---\ngenerated_at: 2026-12-21\n---\n\n"
        "## 今日综述\n\n1. **主线一**\n- 为什么重要：关键趋势\n"
    )
    res_cn = parse_digest_markdown(cn_md, source_name="资讯雷达-2026-12-21.md")
    assert res_cn["parser_used"] == "tiered_cn"
    assert res_cn["items"][0]["tier"] == "synthesis"

    res_gen = parse_digest_markdown(_obsidian_note("2026-12-21", "通用条目"), source_name="2026-12-21.md")
    assert res_gen["parser_used"] == "generic_md"
    assert res_gen["items"][0]["tier"] == "digest"
