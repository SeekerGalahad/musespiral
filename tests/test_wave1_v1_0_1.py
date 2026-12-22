"""Wave 1 (v1.0.1 极速收口) 自动化验收测试：
1. POST /api/article/import_local：新建 .md、自动补齐 frontmatter、409 冲突与 overwrite、路径安全校验；
2. POST /api/action/batch_pack：多平台 fan-out、单目标失败隔离（partial）、旧单平台兼容；
3. dist/app.js gzip 水位线（<= 10,300 B）。
"""
from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from musespiral.studio import edit_actions
from musespiral.studio.handlers import platform as platform_handlers
from musespiral.studio.security import _HttpError, _StudioContext


def _ctx(root: Path) -> _StudioContext:
    return _StudioContext(root=root.resolve())


def test_import_local_creates_new_md_with_frontmatter_and_handles_conflict(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    res = edit_actions._action_article_import_local(
        ctx,
        {
            "filename": "hello_v101.md",
            "content": "# 测试标题\n\n第一段正文。\n",
            "confirm": True,
        },
    )
    assert res["ok"] is True
    assert res["article"] == "hello_v101.md"
    assert res["created"] is True

    written = (tmp_path / "hello_v101.md").read_text(encoding="utf-8")
    assert written.startswith("---\n")
    assert 'title: "测试标题"' in written
    assert "status: draft" in written
    assert "第一段正文。" in written

    # 重复导入未开 overwrite → 409 Conflict
    with pytest.raises(_HttpError) as exc_info:
        edit_actions._action_article_import_local(
            ctx,
            {"filename": "hello_v101.md", "content": "# 新版本\n", "confirm": True},
        )
    assert exc_info.value.code == 409

    # 开启 overwrite=True → 覆盖成功且保留已有 frontmatter
    res2 = edit_actions._action_article_import_local(
        ctx,
        {
            "filename": "hello_v101.md",
            "content": "---\ntitle: 自定义头\nstatus: review\n---\n\n覆盖正文。\n",
            "overwrite": True,
            "confirm": True,
        },
    )
    assert res2["ok"] is True
    assert res2["created"] is False
    written2 = (tmp_path / "hello_v101.md").read_text(encoding="utf-8")
    assert "status: review" in written2
    assert "覆盖正文。" in written2
    # F43 红线：覆盖前必留版本池备份
    assert list(tmp_path.glob("hello_v101.md.bak.*")), "覆盖导入未生成 .md.bak.* 备份"


def test_import_local_rejects_traversal_and_non_md(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    with pytest.raises(_HttpError) as e1:
        edit_actions._action_article_import_local(
            ctx, {"filename": "../escape.md", "content": "x", "confirm": True}
        )
    assert e1.value.code == 400

    with pytest.raises(_HttpError) as e2:
        edit_actions._action_article_import_local(
            ctx, {"filename": "note.txt", "content": "x", "confirm": True}
        )
    assert e2.value.code == 400


def test_batch_pack_multi_platform_fanout_and_partial_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _ctx(tmp_path)
    (tmp_path / "a.md").write_text("---\ntitle: A\n---\n\n正文A。\n", encoding="utf-8")

    def _fake_build_pack_for(article_path: Path, platform: str, **_kwargs):
        if platform == "broken_plat":
            raise RuntimeError("mock pack failure")
        out = tmp_path / "packs" / f"{article_path.stem}_{platform}"
        out.mkdir(parents=True, exist_ok=True)
        return out

    from musespiral.services import pack_service

    monkeypatch.setattr(pack_service, "build_pack_for", _fake_build_pack_for)

    res = platform_handlers._action_batch_pack(
        ctx,
        {
            "paths": ["a.md"],
            "platforms": ["wechat", "xiaohongshu", "broken_plat"],
            "confirm": True,
        },
    )
    assert res["ok"] is True
    assert res["partial"] is True
    assert res["totals"]["n"] == 3
    assert res["totals"]["ok"] == 2
    assert res["totals"]["error"] == 1
    assert res["totals"]["platforms"] == ["wechat", "xiaohongshu", "broken_plat"]
    assert [r["platform"] for r in res["rows"]] == ["wechat", "xiaohongshu", "broken_plat"]
    assert "dir" in res["rows"][0]
    assert "error" in res["rows"][2]

    # 旧单平台接口仍完全兼容
    legacy = platform_handlers._action_batch_pack(
        ctx, {"paths": ["a.md"], "platform": "wechat", "confirm": True}
    )
    assert legacy["ok"] is True
    assert legacy["partial"] is False
    assert legacy["totals"]["ok"] == 1


def test_app_js_gzip_under_v101_budget() -> None:
    dist_app = Path(__file__).resolve().parent.parent / "musespiral" / "studio" / "assets" / "dist" / "app.js"
    assert dist_app.is_file()
    gz_size = len(gzip.compress(dist_app.read_bytes(), compresslevel=9))
    assert gz_size <= 10300, f"dist/app.js gzip {gz_size} B > 10300 B target"
