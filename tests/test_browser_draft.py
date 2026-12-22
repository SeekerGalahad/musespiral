"""Phase 5B · Slice B4 (HR-01) 浏览器草稿箱半自动填表计划与安全红线测试。"""
from __future__ import annotations

from pathlib import Path

import pytest

from musespiral.core.publish.browser_draft_plan import (
    SUPPORTED_DRAFT_PLATFORMS,
    build_draft_plan,
    normalize_draft_platform,
)
from musespiral.services.publish.browser_draft_service import browser_profile_dir, fill_browser_draft


def test_normalize_draft_platform_and_rejects_unknown():
    assert normalize_draft_platform("zhihu") == "zhihu"
    assert normalize_draft_platform("xhs") == "xiaohongshu"
    assert normalize_draft_platform("xiaohongshu") == "xiaohongshu"
    assert normalize_draft_platform("juejin") == "juejin"
    with pytest.raises(ValueError):
        normalize_draft_platform("wechat")


def test_build_draft_plan_enforces_immutable_safety_contract():
    plan = build_draft_plan(
        "xhs",
        entry_url="about:blank",
        title="测试标题",
        body_text="测试正文",
        cover_path="/tmp/cover.png",
        images=["/tmp/slide1.png", "/tmp/cover.png"],
    )
    assert plan["platform"] == "xiaohongshu"
    assert plan["auto_publish"] is False
    assert plan["never_store_passwords"] is True
    assert plan["stop_at"] == "draft_box"
    assert plan["upload_files"] == ["/tmp/cover.png", "/tmp/slide1.png"]


def test_fill_browser_draft_dry_run_reads_selectors_and_profile_dir(tmp_path: Path):
    art = tmp_path / "post.md"
    art.write_text("---\ntitle: 草稿填表测试\n---\n\n正文段落一。\n", encoding="utf-8")

    for plat in SUPPORTED_DRAFT_PLATFORMS:
        res = fill_browser_draft(art, plat, dry_run=True)
        assert res["ok"] is True
        assert res["dry_run"] is True
        assert res["auto_publish"] is False
        assert res["status"] == "plan_ready"
        assert res["plan"]["entry_url"].startswith("https://")
        assert res["plan"]["title"] == "草稿填表测试"
        assert res["plan"]["stop_at"] == "draft_box"
        assert res["profile_dir"] == str(browser_profile_dir(plat))
