"""书稿生命周期：定稿 / 重开 / 影响分析（Tier C 01 §2.5 / §5.2 #7–8）。

抽取入队经注入桩（lifecycle 只引用 job kind 字符串——00 §2.1 依赖注入表）；
EventBus 订阅断言「先落盘后发布」；工作区 tmp_path 隔离，零出网零计费。
零源码字符串锚。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from musespiral.core.tree import NodeMeta
from musespiral.services.book import lifecycle, store
from musespiral.core.fiction.hooks import HookEvent
from musespiral.services.book.store import BookError, BookNotFoundError


CHAPTER_TEXT = "<!-- ms:scene s01 pov=lin_wan -->\n城门下钥，雨落江宁。\n<!-- /ms:scene -->\n"


@pytest.fixture()
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    root = tmp_path / "ws"
    root.mkdir()
    store.create_book(root, "demo", "演示书")
    return root


def _chapters(root: Path, slug: str, n: int) -> list[str]:
    ids = []
    for i in range(n):
        node = store.create_node(root, slug, None, NodeMeta(id="", title=f"第{i + 1}章"))
        ids.append(node["node_id"])
        store.save_node(root, slug, ids[-1], CHAPTER_TEXT, store.load_node(root, slug, ids[-1]).sha256)
    return ids


class _Recorder:
    """enqueue 注入桩：记录 (kind, payload) 入队调用；可注入失败。"""

    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.fail = fail

    def __call__(self, kind: str, payload: dict) -> str:
        self.calls.append((kind, payload))
        if self.fail:
            raise RuntimeError("注入的入队失败")
        return "job_1"


# ── #7：定稿事务 ──────────────────────────────────────────────────────────


def test_finalize_locks_snapshots_and_enqueues_extract(ws: Path) -> None:
    (node_id,) = _chapters(ws, "demo", 1)
    node_path = ws / "demo.book" / "nodes" / f"{node_id}.md"
    body_before = node_path.read_bytes()
    pool = ws / "demo.book" / "state" / "snapshots" / node_id
    pool_before = len(list(pool.iterdir())) if pool.is_dir() else 0
    # 订阅事件：先落盘后发布（发布时磁盘已是 locked）
    from musespiral.infra.events import default_bus

    seen: list[dict] = []
    bus = default_bus()
    sub = bus.subscribe(topics=frozenset({"book"}))  # topic = 一级前缀
    recorder = _Recorder()
    try:
        out = lifecycle.finalize(ws, "demo", node_id, enqueue=recorder)
        event = sub.queue.get(timeout=5)
        seen.append(event.data)
    finally:
        bus.unsubscribe(sub)
    assert seen and seen[0]["node_id"] == node_id and seen[0]["sha256"]
    # ③ 置锁：状态与锁定元数据
    view = store.load_book(ws, "demo")
    meta = view.doc.nodes[0]
    assert meta.status == "locked"
    assert meta.extra.get("locked_at") and meta.extra.get("locked_sha")
    # ② 快照：池多一份；正文逐字节不变（定稿不改写正文一个字）
    assert len(list(pool.iterdir())) == pool_before + 1
    assert node_path.read_bytes() == body_before
    # ④ 入队：kind 只以字符串引用（00 §2.1 注入表）
    assert recorder.calls == [("fiction_extract", {"slug": "demo", "node_id": node_id})]
    assert out["job_id"] == "job_1"
    # 已定稿再定稿 → 拒绝
    with pytest.raises(BookError):
        lifecycle.finalize(ws, "demo", node_id, enqueue=recorder)


def test_finalize_enqueue_failure_keeps_lock_and_body(ws: Path) -> None:
    (node_id,) = _chapters(ws, "demo", 1)
    node_path = ws / "demo.book" / "nodes" / f"{node_id}.md"
    before = node_path.read_bytes()
    out = lifecycle.finalize(ws, "demo", node_id, enqueue=_Recorder(fail=True))
    assert out["status"] == "locked"  # ④ 失败不回滚 ②③（抽取可重试）
    assert "extract_error" in out
    assert node_path.read_bytes() == before
    meta = store.load_book(ws, "demo").doc.nodes[0]
    assert meta.status == "locked"


def test_finalize_preflight_rejections(ws: Path) -> None:
    (node_id,) = _chapters(ws, "demo", 1)
    # 未闭合围栏 → 预检拒绝
    nv = store.load_node(ws, "demo", node_id)
    bad = "<!-- ms:scene s01 pov=lin_wan -->\n只有开头没有结尾。\n"
    store.save_node(ws, "demo", node_id, bad, nv.sha256)
    with pytest.raises(BookError):
        lifecycle.finalize(ws, "demo", node_id)
    # 卷不能定稿
    vol = store.create_node(ws, "demo", None, NodeMeta(id="", kind="volume", title="第一卷"))
    with pytest.raises(BookError):
        lifecycle.finalize(ws, "demo", vol["node_id"])
    # 节点不存在 → 404 语义
    with pytest.raises(BookNotFoundError):
        lifecycle.finalize(ws, "demo", "n999999")


# ── 重开与提案联动 ────────────────────────────────────────────────────────


def _pending_patch(root: Path, slug: str, node_id: str) -> str:
    """直接落一个 pending 提案文件（抽取 job 的产物形状）。"""
    import json

    from musespiral.core.fiction.extraction import ProposalSource, StateProposal

    p = StateProposal(
        id="p_test000000000000000000",
        kind="timeline",
        node=node_id,
        cursor=(0, 0),
        source=ProposalSource(scene=f"{node_id}/s01", start=0, end=0, quote="", text_hash=""),
        payload={"story_time": "第一夜"},
        base_state_hash="",
    )
    fs = root / f"{slug}.book"
    (fs / "state" / "patches").mkdir(parents=True, exist_ok=True)
    rel = fs / "state" / "patches" / f"{node_id}-test.json"
    rel.write_text(
        json.dumps({"schema_version": 1, "node": node_id, "proposals": [p.to_dict()]}, ensure_ascii=False),
        encoding="utf-8",
    )
    return p.id


def test_reopen_reverts_status_and_marks_pending_stale(ws: Path) -> None:
    (node_id,) = _chapters(ws, "demo", 1)
    lifecycle.finalize(ws, "demo", node_id, enqueue=_Recorder())
    pid = _pending_patch(ws, "demo", node_id)
    pool = ws / "demo.book" / "state" / "snapshots" / node_id
    pool_before = len(list(pool.iterdir()))
    from musespiral.infra.events import default_bus

    bus = default_bus()
    sub = bus.subscribe(topics=frozenset({"book"}))
    try:
        out = lifecycle.reopen(ws, "demo", node_id, mark_stale=_mark_stale_stub)
    finally:
        bus.unsubscribe(sub)
    assert out["status"] == "revising"
    meta = store.load_book(ws, "demo").doc.nodes[0]
    assert meta.status == "revising"
    assert "locked_at" not in meta.extra and "locked_sha" not in meta.extra
    assert len(list(pool.iterdir())) == pool_before + 1  # 重开前自动快照
    assert out["stale_proposals"] == [pid]
    event = sub.queue.get(timeout=5)
    assert event.data["node_id"] == node_id
    # 未定稿章重开 → 拒绝
    with pytest.raises(BookError):
        lifecycle.reopen(ws, "demo", node_id)


def _mark_stale_stub(root: Path, slug: str, node_id: str) -> list[str]:
    return ["p_test000000000000000000"]


# ── #8：重开影响分析（纯读）──────────────────────────────────────────────


def test_reopen_impact_returns_hook_and_later_chapter(ws: Path) -> None:
    ids = _chapters(ws, "demo", 3)
    from musespiral.services.fiction import extract_service, hooks_service

    hooks_service.save_hook(ws, "demo", {"id": "h001", "title": "湿脚印"})
    hooks_service.append_event(ws, "demo", "h001", HookEvent(action="plant", cursor=(0, 0), scene=f"{ids[0]}/s01"))
    hooks_service.append_event(ws, "demo", "h001", HookEvent(action="advance", cursor=(2, 0), scene=f"{ids[2]}/s01"))
    # 纯读断言基线：tree.yaml / ops.jsonl / 章文件字节
    book_dir = ws / "demo.book"
    before_tree = (book_dir / "tree.yaml").read_bytes()
    before_ops = (book_dir / "state" / "ops.jsonl")
    ops_before = before_ops.read_bytes() if before_ops.exists() else b""
    before_node = (book_dir / "nodes" / f"{ids[0]}.md").read_bytes()
    out = lifecycle.reopen_impact(
        ws, "demo", ids[0],
        impact_readers=(hooks_service.impact_hooks, extract_service.impact_patches),
    )
    assert out["pure_read"] is True
    hooks = out["hooks"]["hooks"] if isinstance(out.get("hooks"), dict) else out["hooks"]
    row = next(h for h in hooks if h["id"] == "h001")
    assert ids[2] in row["later_touches"]  # 本章伏笔在后续第 3 章被触达
    assert row["later_chapters_display"] == [3]
    # 调用前后字节不变（纯读）
    assert (book_dir / "tree.yaml").read_bytes() == before_tree
    ops_after = before_ops.read_bytes() if before_ops.exists() else b""
    assert ops_after == ops_before
    assert (book_dir / "nodes" / f"{ids[0]}.md").read_bytes() == before_node


def test_reopen_impact_via_get_payload(ws: Path) -> None:
    from musespiral.services.fiction import extract_service, hooks_service
    from musespiral.studio import fiction_actions
    from musespiral.studio.security import _HttpError, _StudioContext

    ids = _chapters(ws, "demo", 2)
    hooks_service.save_hook(ws, "demo", {"id": "h001", "title": "半块玉佩"})
    hooks_service.append_event(ws, "demo", "h001", HookEvent(action="plant", cursor=(0, 0), scene=f"{ids[0]}/s01"))
    ctx = _StudioContext(root=ws)
    out = fiction_actions.reopen_impact_payload(ctx, {"slug": ["demo"], "node": [ids[0]]})
    assert out["ok"] is True and out["node_id"] == ids[0]
    assert "hooks" in out and "patches" in out and "beats_downstream" in out
    # 缺节点 / 书不存在 → 400 / 404
    with pytest.raises(_HttpError) as e1:
        fiction_actions.reopen_impact_payload(ctx, {"slug": ["demo"]})
    assert e1.value.code == 400
    with pytest.raises(_HttpError) as e2:
        fiction_actions.reopen_impact_payload(ctx, {"slug": ["demo"], "node": ["n999999"]})
    assert e2.value.code == 404


# ── finalize / reopen 的 Studio handler ──────────────────────────────────


def test_finalize_and_reopen_handlers(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from musespiral.studio import fiction_actions
    from musespiral.studio.security import _HttpError, _StudioContext

    (node_id,) = _chapters(ws, "demo", 1)
    submitted: list[tuple[str, dict]] = []

    class _Runner:
        def submit(self, kind, params, fn):
            submitted.append((kind, params))
            return "job_ext"

    monkeypatch.setattr(fiction_actions, "_runner", lambda: _Runner())
    ctx = _StudioContext(root=ws)
    out = fiction_actions._action_book_finalize(ctx, {"confirm": True, "slug": "demo", "node_id": node_id})
    assert out["ok"] is True and out["status"] == "locked"
    assert submitted and submitted[0][0] == "fiction_extract"  # 第④步入队真实发生
    # 漏 confirm → 400 零费用
    with pytest.raises(_HttpError) as e:
        fiction_actions._action_book_finalize(ctx, {"slug": "demo", "node_id": node_id})
    assert e.value.code == 400
    # reopen（mark_stale 走 fiction 侧真实函数——提案域零提案时为空表）
    out2 = fiction_actions._action_book_reopen(ctx, {"confirm": True, "slug": "demo", "node_id": node_id})
    assert out2["status"] == "revising" and out2["stale_proposals"] == []
    # hooks GET payload 走通（含派生态）
    hooks_view = fiction_actions.hooks_payload(ctx, {"slug": ["demo"]})
    assert hooks_view["ok"] is True and hooks_view["hooks"] == []
    patches_view = fiction_actions.patches_payload(ctx, {"slug": ["demo"]})
    assert patches_view["proposals"] == []
