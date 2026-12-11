"""书稿域 Studio 端点测试（Tier C C0，验收=TierC-01 §5.2 #6 #19）。

按 R-WF3 直调 handler / payload 函数（不经全局路由表——路由契约面由
tests/test_architecture.py 的 CONTRACT 锁对拍）。工作区 tmp_path 隔离；
零出网零计费。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from musespiral.core.tree import NodeMeta, ops
from musespiral.services.article_apply import body_sha256
from musespiral.services.book import store
from musespiral.studio.book_actions import (
    ROUTES as _BOOK_ROUTES,
    _action_book_create,
    _action_book_import,
    _action_book_node_apply,
    _action_book_node_create,
    _action_book_node_delete,
    _action_book_node_move,
    _action_book_node_save,
    _action_book_node_update,
    _action_book_snapshot_create,
    _action_book_snapshot_restore,
    _action_book_update,
    _book_node_payload,
    _book_overview_payload,
    _book_snapshots_payload,
    _books_payload,
)
from musespiral.studio.scan import _iter_article_files
from musespiral.studio.security import _HttpError, _StudioContext
from musespiral.services.plan_service import _iter_articles

NODE_ID_RE = __import__("re").compile(r"^n\d{6}$")


class _StubRunner:
    """submit 只记录（import 动作的 job 分支用）。"""

    def __init__(self) -> None:
        self.submitted: list[tuple[str, dict]] = []

    def submit(self, kind: str, params: dict, fn):  # type: ignore[no-untyped-def]
        self.submitted.append((kind, params))
        return "job-1"


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _StudioContext:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    return _StudioContext(root=tmp_path)


@pytest.fixture()
def slug(ctx: _StudioContext) -> str:
    store.create_book(ctx.root, "demo", "演示书")
    vol = store.create_node(
        ctx.root, "demo", None, NodeMeta(id="", kind="volume", title="第一卷")
    )
    store.create_node(ctx.root, "demo", vol["node_id"], NodeMeta(id="", title="第一章"))
    return "demo"


def _query(**kw: str) -> dict[str, list[str]]:
    return {k: [v] for k, v in kw.items()}


# ── 验收 #6：两份扫描副本都不返回 .book/ 下的 .md ──────────────────


def test_scan_excludes_book_dir_in_both_copies(ctx: _StudioContext) -> None:
    (ctx.root / "文章.md").write_text(
        "---\ntitle: 普通文章\n---\n\n正文\n", encoding="utf-8"
    )
    book_dir = ctx.root / "demo.book"
    (book_dir / "nodes").mkdir(parents=True, exist_ok=True)
    (book_dir / "nodes" / "n000001.md").write_text(
        "---\nid: n000001\ntitle: 第一章\n---\n书稿正文不应进文章队列\n",
        encoding="utf-8",
    )
    (book_dir / "ToC.md").write_text("# 演示书\n", encoding="utf-8")
    studio_seen = [p.name for p in _iter_article_files(ctx.root)]
    plan_seen = [p.name for p in _iter_articles(ctx.root)]
    assert studio_seen == ["文章.md"]
    assert plan_seen == ["文章.md"]


# ── 验收 #19：node/apply 乐观锁 409 + 成功路径快照 +1 落盘逐字节 ────


def _save_body(ctx: _StudioContext, slug_str: str, node_id: str, body: str) -> str:
    nv = store.load_node(ctx.root, slug_str, node_id)
    out = store.save_node(ctx.root, slug_str, node_id, body, nv.sha256)
    return out["sha256"]


def test_node_apply_expired_base_conflicts(ctx: _StudioContext, slug: str) -> None:
    node_id = "n000002"
    sha_v1 = _save_body(ctx, slug, node_id, "第一行\n第二行\n第三行\n")
    sha_v2 = _save_body(ctx, slug, node_id, "第一行\n第二行已改\n第三行\n")
    assert sha_v2 != sha_v1
    node_path = ctx.root / "demo.book" / "nodes" / f"{node_id}.md"
    before = node_path.read_bytes()
    pool_before = len(
        __import__("musespiral.services.book.snapshots", fromlist=["x"]).list_snapshots(
            ctx.root, slug, node_id
        )
    )
    with pytest.raises(_HttpError) as excinfo:
        _action_book_node_apply(
            ctx,
            {
                "confirm": True,
                "slug": slug,
                "node_id": node_id,
                "base_sha256": sha_v1,  # 过期：磁盘已是 v2
                "hunks": [
                    {"old_start": 1, "old_end": 2, "new_lines": ["第一行改"]},
                ],
            },
        )
    assert excinfo.value.code == 409
    assert node_path.read_bytes() == before  # 磁盘未变、快照池未动
    pool_after = len(
        __import__("musespiral.services.book.snapshots", fromlist=["x"]).list_snapshots(
            ctx.root, slug, node_id
        )
    )
    assert pool_after == pool_before


def test_node_apply_success_snapshots_and_writes_exact_bytes(
    ctx: _StudioContext, slug: str
) -> None:
    node_id = "n000002"
    sha = _save_body(ctx, slug, node_id, "第一行\n第二行\n第三行\n")
    pool_before = len(
        __import__("musespiral.services.book.snapshots", fromlist=["x"]).list_snapshots(
            ctx.root, slug, node_id
        )
    )
    out = _action_book_node_apply(
        ctx,
        {
            "confirm": True,
            "slug": slug,
            "node_id": node_id,
            "base_sha256": sha,
            "hunks": [
                {"old_start": 1, "old_end": 2, "new_lines": ["新的一行", "又一行"]},
            ],
        },
    )
    expected_body = "第一行\n新的一行\n又一行\n第三行\n"  # [1,2) = 第二行 被替换
    assert out["ok"] is True and out["sha256"] == body_sha256(expected_body)
    node_path = ctx.root / "demo.book" / "nodes" / f"{node_id}.md"
    head, body = store.split_node_text(node_path.read_text(encoding="utf-8"))
    assert body == expected_body  # 落盘内容与预期逐字节一致（头块剥后全等）
    assert head["id"] == node_id and head["title"] == "第一章"
    pool_after = len(
        __import__("musespiral.services.book.snapshots", fromlist=["x"]).list_snapshots(
            ctx.root, slug, node_id
        )
    )
    assert pool_after == pool_before + 1  # 采纳前自动快照


# ── node/save：无 confirm 闸 + 409 映射 ──────────────────────────


def test_node_save_no_confirm_needed_and_conflict_409(
    ctx: _StudioContext, slug: str
) -> None:
    node_id = "n000002"
    sha = _save_body(ctx, slug, node_id, "初稿\n")
    out = _action_book_node_save(
        ctx,
        {"slug": slug, "node_id": node_id, "text": "二稿\n", "base_sha256": sha},
    )
    assert out["ok"] is True  # save 不要求 confirm（乐观锁即闸门）
    stale = body_sha256("初稿\n")
    with pytest.raises(_HttpError) as excinfo:
        _action_book_node_save(
            ctx,
            {"slug": slug, "node_id": node_id, "text": "三稿\n", "base_sha256": stale},
        )
    assert excinfo.value.code == 409


# ── GET 读面 ─────────────────────────────────────────────────────


def test_books_payload_lists_created_book(ctx: _StudioContext, slug: str) -> None:
    out = _books_payload(ctx, {})
    assert out["ok"] is True
    assert [b["slug"] for b in out["books"]] == [slug]


def test_book_overview_payload_shape(ctx: _StudioContext, slug: str) -> None:
    out = _book_overview_payload(ctx, _query(slug=slug))
    assert out["ok"] is True
    assert out["book"]["title"] == "演示书"
    assert out["tree"][0]["kind"] == "volume"
    assert out["tree"][0]["children"][0]["title"] == "第一章"
    assert out["numbers"][out["tree"][0]["children"][0]["id"]] == "第一章"
    assert out["recovered"] is None
    assert out["issues"] == []
    assert len(out["tree_sha"]) == 64


def test_book_node_payload_scenes_and_beats(ctx: _StudioContext, slug: str) -> None:
    node_id = "n000002"
    nv = store.load_node(ctx.root, slug, node_id)
    body = (
        "场景前的段。\n"
        "<!-- ms:scene s01 pov=lin present=\"lin gu\" -->\n"
        "场景正文。\n"
        "<!-- ms:beat b01 -->\n"
        "拍内正文。\n"
        "<!-- /ms:scene -->\n"
    )
    store.save_node(ctx.root, slug, node_id, body, nv.sha256)
    out = _book_node_payload(ctx, _query(slug=slug, node=node_id))
    assert out["ok"] is True and out["sha256"] == body_sha256(body)
    scenes = out["scenes"]
    assert scenes[0]["sid"] == "s01" and scenes[0]["attrs"]["pov"] == "lin"
    assert out["beats"]["b01"]["start_line"] == 5


def test_get_payloads_404_and_400(ctx: _StudioContext, slug: str) -> None:
    with pytest.raises(_HttpError) as e404:
        _book_overview_payload(ctx, _query(slug="ghost"))
    assert e404.value.code == 404
    with pytest.raises(_HttpError) as e400:
        _book_overview_payload(ctx, _query(slug="大写非法"))
    assert e400.value.code == 400
    with pytest.raises(_HttpError) as n404:
        _book_node_payload(ctx, _query(slug=slug, node="n999999"))
    assert n404.value.code == 404
    with pytest.raises(_HttpError) as s404:
        _book_snapshots_payload(ctx, _query(slug="ghost", node="n000001"))
    assert s404.value.code == 404


# ── POST 动作 ────────────────────────────────────────────────────


def test_create_requires_confirm_and_validates_slug(ctx: _StudioContext) -> None:
    with pytest.raises(_HttpError) as noconfirm:
        _action_book_create(ctx, {"slug": "abc", "title": "无确认"})
    assert noconfirm.value.code == 400
    with pytest.raises(_HttpError) as badslug:
        _action_book_create(ctx, {"confirm": True, "slug": "Bad Slug", "title": "x"})
    assert badslug.value.code == 400
    out = _action_book_create(
        ctx, {"confirm": True, "slug": "newbook", "title": "新书"}
    )
    assert out["ok"] is True and out["slug"] == "newbook"
    with pytest.raises(_HttpError) as dup:
        _action_book_create(ctx, {"confirm": True, "slug": "newbook", "title": "重名"})
    assert dup.value.code == 409  # 同名书稿 = 资源冲突（B1 设计 §3.4）


def test_update_book_merges_patch(ctx: _StudioContext, slug: str) -> None:
    out = _action_book_update(
        ctx,
        {
            "confirm": True,
            "slug": slug,
            "patch": {
                "title": "改名",
                "targets": {"total_chars": 100000},
                "status_flow": ["outline", "drafting", "revising", "locked"],
            },
        },
    )
    assert out["ok"] is True
    book = store.load_book(ctx.root, slug).book
    assert book["title"] == "改名"
    assert book["targets"]["total_chars"] == 100000
    with pytest.raises(_HttpError) as locked:
        _action_book_update(
            ctx,
            {"confirm": True, "slug": slug, "patch": {"status_flow": ["drafting"]}},
        )
    assert locked.value.code == 400  # locked 保留态不可删


def test_node_create_move_update_delete_actions(
    ctx: _StudioContext, slug: str
) -> None:
    out = _action_book_node_create(
        ctx,
        {"confirm": True, "slug": slug, "parent_id": None, "kind": "volume", "title": "第二卷"},
    )
    assert out["ok"] is True and NODE_ID_RE.fullmatch(out["node_id"])
    vol_id = out["node_id"]
    ch = _action_book_node_create(
        ctx,
        {
            "confirm": True,
            "slug": slug,
            "parent_id": vol_id,
            "kind": "chapter",
            "title": "新章",
            "pov_default": "lin",
        },
    )
    meta = ops.find(store.load_book(ctx.root, slug).doc, ch["node_id"])
    assert meta is not None and meta.extra["pov_default"] == "lin"
    moved = _action_book_node_move(
        ctx,
        {"confirm": True, "slug": slug, "node_id": ch["node_id"], "parent_id": None, "index": 0},
    )
    assert moved["ok"] is True
    assert store.load_book(ctx.root, slug).doc.nodes[0].id == ch["node_id"]
    _action_book_node_update(
        ctx,
        {"confirm": True, "slug": slug, "node_id": ch["node_id"], "patch": {"status": "drafting"}},
    )
    assert (
        ops.find(store.load_book(ctx.root, slug).doc, ch["node_id"]).status == "drafting"
    )
    with pytest.raises(_HttpError) as delerr:
        _action_book_node_delete(
            ctx, {"confirm": True, "slug": slug, "node_id": "n000001"}  # 有子节点
        )
    assert delerr.value.code == 400
    deleted = _action_book_node_delete(
        ctx, {"confirm": True, "slug": slug, "node_id": ch["node_id"]}
    )
    assert deleted["ok"] is True
    assert ops.find(store.load_book(ctx.root, slug).doc, ch["node_id"]) is None


def test_snapshot_actions(ctx: _StudioContext, slug: str) -> None:
    node_id = "n000002"
    _save_body(ctx, slug, node_id, "有内容\n")
    out = _action_book_snapshot_create(
        ctx, {"confirm": True, "slug": slug, "node_id": node_id}
    )
    name = out["snapshot"]["name"]
    assert name.endswith(".md")
    listing = _book_snapshots_payload(ctx, _query(slug=slug, node=node_id))
    assert name in [s["name"] for s in listing["snapshots"]]
    _save_body(ctx, slug, node_id, "改掉\n")
    restored = _action_book_snapshot_restore(
        ctx, {"confirm": True, "slug": slug, "node_id": node_id, "name": name}
    )
    assert restored["sha256"] == body_sha256("有内容\n")
    with pytest.raises(_HttpError) as missing:
        _action_book_snapshot_restore(
            ctx,
            {
                "confirm": True,
                "slug": slug,
                "node_id": node_id,
                "name": "20260101-000000-deadbeef.md",  # 形态合法但不存在
            },
        )
    assert missing.value.code == 404
    with pytest.raises(_HttpError) as malformed:
        _action_book_snapshot_restore(
            ctx, {"confirm": True, "slug": slug, "node_id": node_id, "name": "没这份.md"}
        )
    assert malformed.value.code == 400  # 池名形态非法


def test_import_action_sync_single_and_job_multi(
    ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    (ctx.root / "单篇.md").write_text(
        "---\ntitle: 单篇\n---\n\n正文\n", encoding="utf-8"
    )
    out = _action_book_import(
        ctx,
        {
            "confirm": True,
            "slug": "single",
            "source": {"type": "articles", "paths": ["单篇.md"]},
        },
    )
    assert out["ok"] is True and out["chapters"] == 1  # 单篇同步
    (ctx.root / "a.md").write_text("---\ntitle: A\n---\n\n甲\n", encoding="utf-8")
    (ctx.root / "b.md").write_text("---\ntitle: B\n---\n\n乙\n", encoding="utf-8")
    stub = _StubRunner()
    monkeypatch.setattr(
        "musespiral.studio.book_actions._runner", lambda: stub
    )
    out2 = _action_book_import(
        ctx,
        {
            "confirm": True,
            "slug": "multi",
            "source": {"type": "articles", "paths": ["a.md", "b.md"]},
        },
    )
    assert out2 == {"ok": True, "job_id": "job-1"}  # 多文件走 job book_import
    assert stub.submitted[0][0] == "book_import"
    with pytest.raises(_HttpError) as noconfirm:
        _action_book_import(
            ctx,
            {
                "slug": "x",
                "source": {"type": "articles", "paths": ["a.md"]},
            },
        )
    assert noconfirm.value.code == 400


def test_all_routes_registered() -> None:
    """C0 的 11 条 POST 路由都进本模块 ROUTES 片段（actions.py 合并面）。"""
    expected = {
        "/api/book/create",
        "/api/book/update",
        "/api/book/import",
        "/api/book/node/create",
        "/api/book/node/update",
        "/api/book/node/move",
        "/api/book/node/delete",
        "/api/book/node/save",
        "/api/book/node/apply",
        "/api/book/snapshot/create",
        "/api/book/snapshot/restore",
    }
    assert expected <= set(_BOOK_ROUTES)
    assert all(callable(fn) for fn in _BOOK_ROUTES.values())
