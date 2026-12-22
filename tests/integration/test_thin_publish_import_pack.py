"""薄集成测试（Wave 2 轨道 B2）：真实路由分派 + 导入本地 md + 多平台批量打包 + 首页/用量聚合读面。

铁律：
  - 禁止 mock routing._get_response 与 actions._action_response
  - 使用临时工作区真实文件系统落盘验证。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from musespiral.infra.ai import usage as usage_mod
from musespiral.studio import actions as studio_actions
from musespiral.studio import routing as studio_routing
from musespiral.studio.security import _HttpError, _StudioContext


def _post(ctx: _StudioContext, path: str, body: dict) -> dict:
    handler = studio_actions._ACTION_ROUTES[path]
    return handler(ctx, body)


def _get(ctx: _StudioContext, path: str, query: dict | None = None) -> dict:
    status, _ctype, raw = studio_routing._get_response(ctx, path, query or {})
    assert status == 200
    return json.loads(raw.decode("utf-8"))


def test_thin_import_local_conflict_overwrite_and_home_payload(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    ctx = _StudioContext(root=tmp_path)

    # 1) 首次导入新建 .md（自动补 frontmatter）
    res1 = _post(
        ctx,
        "/api/article/import_local",
        {
            "filename": "drafts/wave2-demo.md",
            "content": "# Wave 2 实测\n\n正文段落。\n",
            "confirm": True,
        },
    )
    assert res1["ok"] is True
    assert res1["created"] is True
    saved = tmp_path / res1["article"]
    assert saved.is_file()
    text = saved.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "status: draft" in text

    # 2) 同名再次导入且 overwrite=False → 409
    with pytest.raises(_HttpError) as exc_info:
        _post(
            ctx,
            "/api/article/import_local",
            {
                "filename": "drafts/wave2-demo.md",
                "content": "# 新版本\n\n更新正文。\n",
                "overwrite": False,
                "confirm": True,
            },
        )
    assert exc_info.value.code == 409

    # 3) overwrite=True → 200 且遵循 F43 留档 .md.bak.*
    res2 = _post(
        ctx,
        "/api/article/import_local",
        {
            "filename": "drafts/wave2-demo.md",
            "content": "# 新版本\n\n更新正文。\n",
            "overwrite": True,
            "confirm": True,
        },
    )
    assert res2["ok"] is True
    assert res2["created"] is False
    backups = list(saved.parent.glob("wave2-demo.md.bak.*"))
    assert len(backups) >= 1

    # 4) 路径穿越 → 400
    with pytest.raises(_HttpError) as exc_bad:
        _post(
            ctx,
            "/api/article/import_local",
            {"filename": "../escape.md", "content": "bad", "confirm": True},
        )
    assert exc_bad.value.code == 400

    # 5) 写入真实 AI 用量行，验证 /api/ai/usage/summary 与 /api/studio/home 一致且无内容/密钥
    today_iso = f"{date.today().isoformat()}T10:00:00"
    usage_mod.append(
        ts=today_iso,
        task="compose",
        profile="fast",
        cache_hit=False,
        chars_in=500,
        chars_out=1200,
        tokens_in=300,
        tokens_out=600,
    )
    usage_mod.append(
        ts=today_iso,
        task="compose",
        profile="fast",
        cache_hit=True,
        chars_in=500,
        chars_out=1200,
    )

    summary = _get(ctx, "/api/ai/usage/summary", {"window": ["today"]})
    assert summary["ok"] is True
    assert summary["totals"]["calls"] == 1
    assert summary["totals"]["hits"] == 1
    assert summary["totals"]["cache_hit_rate"] == 0.5
    assert summary["totals"]["tokens_in"] == 300
    assert summary["totals"]["tokens_out"] == 600
    assert summary["by_task"][0]["task"] == "compose"

    home = _get(ctx, "/api/studio/home")
    assert home["ok"] is True
    assert home["counts"]["total_articles"] >= 1
    assert any(a["path"] == res1["article"] for a in home["recent_articles"])
    assert home["today_usage"]["calls"] == 1
    assert home["today_usage"]["tokens_out"] == 600


def test_thin_batch_pack_multi_platform_fanout_and_partial_isolation(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    ctx = _StudioContext(root=tmp_path)
    art = tmp_path / "post.md"
    art.write_text("---\ntitle: Fanout Test\n---\n\n内容测试。\n", encoding="utf-8")

    # 混合一个真实平台 xhs 与一个非法平台 __invalid__，验证单目标失败不中断其余目标
    res = _post(
        ctx,
        "/api/action/batch_pack",
        {
            "paths": ["post.md"],
            "platforms": ["xhs", "__invalid_platform__"],
            "confirm": True,
        },
    )
    assert res["ok"] is True
    assert res["partial"] is True
    assert res["totals"]["n"] == 2
    assert res["totals"]["ok"] == 1
    assert res["totals"]["error"] == 1
    rows_by_plat = {r["platform"]: r for r in res["rows"]}
    assert "dir" in rows_by_plat["xhs"]
    assert "error" in rows_by_plat["__invalid_platform__"]
