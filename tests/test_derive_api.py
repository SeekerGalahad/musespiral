"""Studio IP 衍生端点（Tier C C5，TierC-03 §0.4，契约 §3.31）。

按 R-WF3 直调 handler（路由契约面由 tests/test_architecture.py 的 CONTRACT
锁对拍）。覆盖 03 §5.2 验收 #9（章重开后 GET derive 返回 stale:true 且无 job
自动入队）与 GET/POST 的形状 / confirm 闸 / 404 / 409。job 提交用桩 runner
（零执行、零出网、零计费）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from musespiral.core.entities import EntityCard
from musespiral.core.tree import NodeMeta
from musespiral.jobs.store import JobStore
from musespiral.services.book import lifecycle, store
from musespiral.services.fiction import codex_service, derive_gate, storyboard_service
from musespiral.studio import derive_actions
from musespiral.studio.security import _HttpError, _StudioContext

CHAPTER_TEXT = (
    '<!-- ms:scene s01 pov=lin_wan present="lin_wan" place=loc_room -->\n'
    "林晚推门进来。她抬头看了一眼门外。\n"
    "\u201c你来了。\u201d林晚道。\n"
    "<!-- /ms:scene -->\n"
)


class _StubRunner:
    def __init__(self) -> None:
        self.submitted: list[tuple[str, dict]] = []

    def submit(self, kind: str, params: dict, fn) -> str:  # noqa: ANN001
        self.submitted.append((kind, params))
        return "job_stub"

    def is_cancelled(self, _jid: str) -> bool:
        return False


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _StudioContext:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    return _StudioContext(root=tmp_path)


@pytest.fixture()
def runner(monkeypatch: pytest.MonkeyPatch) -> _StubRunner:
    stub = _StubRunner()
    monkeypatch.setattr(derive_actions, "_runner", lambda: stub)
    derive_gate.reset()
    yield stub
    derive_gate.reset()


def _q(**kw: str) -> dict[str, list[str]]:
    return {k: [v] for k, v in kw.items()}


def _locked_book(ctx: _StudioContext, slug: str = "demo") -> str:
    store.create_book(ctx.root, slug, "演示书")
    node = store.create_node(ctx.root, slug, None, NodeMeta(id="", title="第一章"))
    node_id = node["node_id"]
    base = store.load_node(ctx.root, slug, node_id).sha256
    store.save_node(ctx.root, slug, node_id, CHAPTER_TEXT, base)
    codex_service.save_card(
        ctx.root, slug,
        EntityCard(id="lin_wan", type="character", name="林晚", importance=5, extra={"gender": "female"}),
    )
    codex_service.save_card(ctx.root, slug, EntityCard(id="loc_room", type="location", name="小院", extra={}))
    lifecycle.finalize(ctx.root, slug, node_id)
    return node_id


def _save_board(ctx: _StudioContext, node_id: str) -> None:
    storyboard_service.save_storyboard(ctx.root, "demo", node_id, {
        "project": {"aspect_ratio": "9:16", "style_lock": "cinematic"},
        "shots": [{
            "id": "SHOT-n000001-001", "scene": "loc_room", "source_span": {"start": 0, "end": 12},
            "shot_size": "MCU", "angle": "eye_level", "start": "林晚推门进来",
            "cast": [{"id": "lin_wan", "position": "中"}], "dialogue": [], "duration_s": 2,
        }],
    })


# ── GET /api/book/derive ─────────────────────────────────────────────────


def test_derive_get_lists_nodes_and_progress(ctx: _StudioContext) -> None:
    node_id = _locked_book(ctx)
    _save_board(ctx, node_id)
    out = derive_actions.derive_payload(ctx, _q(slug="demo"))
    assert out["ok"] is True and out["nodes"][0]["node_id"] == node_id
    node = out["nodes"][0]
    assert node["locked"] is True
    assert node["derive"]["storyboard"]["exists"] is True
    assert node["derive"]["storyboard"]["stale"] is False
    assert node["derive"]["keyframes"]["empty"] == 1
    assert "edge-tts" in out["disclosure"]


def test_reopened_chapter_marks_derive_stale_no_auto_job(ctx: _StudioContext) -> None:
    """#9：章被重开后 GET derive 返回 stale:true，且无任何 job 被自动入队。"""
    node_id = _locked_book(ctx)
    _save_board(ctx, node_id)
    lifecycle.reopen(ctx.root, "demo", node_id)
    out = derive_actions.derive_payload(ctx, _q(slug="demo"))
    assert out["nodes"][0]["derive"]["storyboard"]["stale"] is True
    assert JobStore().list(limit=None) == []  # 零自动入队


def test_derive_get_unknown_book_404(ctx: _StudioContext) -> None:
    with pytest.raises(_HttpError) as exc:
        derive_actions.derive_payload(ctx, _q(slug="nope"))
    assert exc.value.code == 404


# ── POST storyboard/* ────────────────────────────────────────────────────


def test_storyboard_build_requires_confirm_and_submits_job(ctx: _StudioContext, runner: _StubRunner) -> None:
    node_id = _locked_book(ctx)
    with pytest.raises(_HttpError) as exc:
        derive_actions._action_storyboard_build(ctx, {"slug": "demo", "node_id": node_id})
    assert exc.value.code == 400
    out = derive_actions._action_storyboard_build(ctx, {"confirm": True, "slug": "demo", "node_id": node_id})
    assert out["job_id"] == "job_stub"
    assert runner.submitted == [("fiction_storyboard", {"slug": "demo", "node_id": node_id})]


def test_storyboard_render_dry_run_returns_plan_no_job(ctx: _StudioContext, runner: _StubRunner) -> None:
    node_id = _locked_book(ctx)
    _save_board(ctx, node_id)
    out = derive_actions._action_storyboard_render(ctx, {"slug": "demo", "node_id": node_id, "dry_run": True})
    assert out["dry_run"] is True and "calls" in out and "missing_assets" in out
    assert runner.submitted == []  # dry_run 零 job
    # 真跑缺 confirm → 400
    with pytest.raises(_HttpError) as exc:
        derive_actions._action_storyboard_render(ctx, {"slug": "demo", "node_id": node_id})
    assert exc.value.code == 400


def test_storyboard_approve_and_skip(ctx: _StudioContext, runner: _StubRunner) -> None:
    node_id = _locked_book(ctx)
    _save_board(ctx, node_id)
    out = derive_actions._action_storyboard_approve(
        ctx, {"confirm": True, "slug": "demo", "node_id": node_id, "shot_id": "SHOT-n000001-001", "action": "skip"}
    )
    assert out["status"] == "skipped"


def test_derive_busy_409(ctx: _StudioContext, runner: _StubRunner) -> None:
    node_id = _locked_book(ctx)
    derive_gate.acquire("demo", "fiction_keyframe")  # 模拟另一衍生 job 占位
    try:
        with pytest.raises(_HttpError) as exc:
            derive_actions._action_storyboard_build(ctx, {"confirm": True, "slug": "demo", "node_id": node_id})
        assert exc.value.code == 409
    finally:
        derive_gate.release("demo")


# ── POST audiobook/* ─────────────────────────────────────────────────────


def test_audiobook_cast_and_script_save(ctx: _StudioContext, runner: _StubRunner) -> None:
    _locked_book(ctx)
    out = derive_actions._action_audiobook_cast(
        ctx, {"confirm": True, "slug": "demo", "cast": {"narrator": {"voice": "zh-CN-YunxiNeural"}}}
    )
    assert out["ok"] is True
    # 脚本归属（确定性）后人工指认
    from musespiral.services.fiction import speaker_service

    node_id = "n000001"
    speaker_service.build_script(ctx.root, "demo", node_id)
    rows = [r for r in speaker_service.load_script(ctx.root, "demo") if r["kind"] == "dialogue"]
    lines = [{"line_id": rows[0]["line_id"], "speaker": "lin_wan"}]
    out2 = derive_actions._action_audiobook_script_save(ctx, {"confirm": True, "slug": "demo", "lines": lines})
    assert out2["ok"] is True and out2["updated"] == [rows[0]["line_id"]]


def test_audiobook_render_submits_job(ctx: _StudioContext, runner: _StubRunner) -> None:
    _locked_book(ctx)
    out = derive_actions._action_audiobook_render(ctx, {"confirm": True, "slug": "demo"})
    assert out["job_id"] == "job_stub"
    assert runner.submitted == [("fiction_audiobook", {"slug": "demo", "nodes": []})]
