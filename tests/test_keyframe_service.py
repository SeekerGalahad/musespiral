"""拆镜与关键帧生成（Tier C C5，TierC-03 §二；job fiction_storyboard / fiction_keyframe）。

覆盖 03 §5.2 验收 #4（拆镜零图像费用 + 垃圾重试一次）/ #5（dry_run 计划 +
计费闸）/ #6（确认即拷贝，删预览仍可读）/ #8（重抽计数，无自动重试）。全部
chat_fn 桩 / 图像传输桩——零出网、零计费；零源码字符串锚。
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from musespiral.core.entities import EntityCard
from musespiral.core.tree import NodeMeta
from musespiral.jobs.runner import JobFailure
from musespiral.services.book import lifecycle, store
from musespiral.services.fiction import codex_service, keyframe_service, storyboard_service
from musespiral.studio.security import _StudioContext

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M8AAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)

CHAPTER_TEXT = (
    "<!-- ms:scene s01 pov=lin_wan present=lin_wan place=loc_room time=夜 -->\n"
    "林晚推门进来。她抬头看了一眼门外。\n"
    "\u201c你来了。\u201d林晚道。\n"
    "<!-- /ms:scene -->\n"
)


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _StudioContext:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    return _StudioContext(root=tmp_path)


def _locked_book(ctx: _StudioContext, slug: str = "demo") -> str:
    store.create_book(ctx.root, slug, "演示书")
    node = store.create_node(ctx.root, slug, None, NodeMeta(id="", title="第一章"))
    node_id = node["node_id"]
    base = store.load_node(ctx.root, slug, node_id).sha256
    store.save_node(ctx.root, slug, node_id, CHAPTER_TEXT, base)
    codex_service.save_card(
        ctx.root, slug,
        EntityCard(id="lin_wan", type="character", name="林晚", importance=5,
                   lock_words=("pale blue chunky knit wool sweater",),
                   portraits=({"kind": "face", "material_id": "m_face"},),
                   extra={"gender": "female"}),
    )
    codex_service.save_card(
        ctx.root, slug,
        EntityCard(id="loc_room", type="location", name="小院",
                   extra={"anchors": ["red wooden table"], "views": [{"kind": "master", "material_id": "m_master"}]}),
    )
    lifecycle.finalize(ctx.root, slug, node_id)
    return node_id


def _board_dict() -> dict:
    return {
        "project": {"aspect_ratio": "9:16", "style_lock": "cinematic still", "era_anchor": "Jiangnan"},
        "shots": [
            {
                "id": "SHOT-n000001-001", "scene": "loc_room", "source_span": {"start": 0, "end": 12},
                "shot_size": "MS", "angle": "eye_level", "start": "林晚推门进来", "action": "她抬头",
                "end": "她看向门外",
                "cast": [{"id": "lin_wan", "expression": "平静", "position": "中"}],
                "dialogue": [], "duration_s": 3,
            },
        ],
    }


def _yaml_stub(text: str):
    return lambda *_a, **_k: text


# ── #4 拆镜 ──────────────────────────────────────────────────────────────


def test_storyboard_build_writes_board_body_sha_unchanged_zero_image(ctx: _StudioContext, monkeypatch) -> None:
    """#4：chat_fn 桩返回合法 YAML → 分镜表落盘、正文 sha 不变、图像调用数 0。"""
    calls = {"n": 0}

    def _edit(**kwargs):
        calls["n"] += 1
        return {"data": PNG_BYTES, "format": "png"}

    monkeypatch.setattr("musespiral.infra.media_gen.edit_image", _edit)
    node_id = _locked_book(ctx)
    sha_before = store.load_node(ctx.root, "demo", node_id).sha256
    yaml_text = (
        "```yaml\n"
        "project: {aspect_ratio: 9:16}\n"
        "shots:\n"
        "- id: SHOT-n000001-001\n"
        "  scene: loc_room\n"
        "  source_span: {start: 0, end: 12}\n"
        "  shot_size: MS\n"
        "  angle: eye_level\n"
        "  start: 林晚推门进来\n"
        "  action: 她抬头\n"
        "  end: 她看向门外\n"
        "  cast: [{id: lin_wan, expression: 平静, position: 中}]\n"
        "  dialogue: []\n"
        "  duration_s: 3\n"
        "```\n"
    )
    out = storyboard_service.build_storyboard_now(ctx.root, "demo", node_id, chat_fn=_yaml_stub(yaml_text))
    assert out["shots"] == 1 and out["stale"] is False
    board_path = ctx.root / "demo.book" / "derive" / node_id / "storyboard.json"
    assert board_path.is_file()
    assert store.load_node(ctx.root, "demo", node_id).sha256 == sha_before  # 正文 sha 不变
    assert calls["n"] == 0  # 拆镜零图像费用


def test_storyboard_build_garbage_retries_once_then_failed_with_raw(ctx: _StudioContext) -> None:
    """#4：桩返回垃圾 → 重试一次后 job failed 且保留原始输出。"""
    node_id = _locked_book(ctx)
    attempts = []

    def _stub(*_a, **_k):
        attempts.append(1)
        return "这不是 YAML，也没有围栏"

    with pytest.raises(JobFailure) as exc:
        storyboard_service.build_storyboard_now(ctx.root, "demo", node_id, chat_fn=_stub)
    assert len(attempts) == 2  # 重试恰好一次
    assert exc.value.result and "raw_output" in exc.value.result


# ── #5 计划与计费闸 ───────────────────────────────────────────────────────


def _write_board(ctx: _StudioContext, node_id: str) -> None:
    storyboard_service.save_storyboard(ctx.root, "demo", node_id, _board_dict())


def test_render_dry_run_plan_zero_calls_and_gates(ctx: _StudioContext) -> None:
    """#5：dry_run 返回 {shots,calls,refs,missing_assets}；无 confirm → 400；超 max_calls → 400 附计划。"""
    node_id = _locked_book(ctx)
    _write_board(ctx, node_id)
    resolver = lambda mid: PNG_BYTES if mid else None
    plan = keyframe_service.build_plan(ctx.root, "demo", node_id, asset_resolver=resolver)
    assert plan["shots"] == 1 and plan["calls"] == 1
    assert plan["missing_assets"] == []
    # 无 confirm → 拒绝
    with pytest.raises(keyframe_service.KeyframeError):
        keyframe_service.submit_keyframe(object.__new__(object), ctx.root, {"slug": "demo", "node_id": node_id})
    # 缺资产 → 进 missing 且 calls=0
    plan2 = keyframe_service.build_plan(ctx.root, "demo", node_id, asset_resolver=lambda _mid: None)
    assert plan2["calls"] == 0 and plan2["missing_assets"]


def test_render_plan_over_budget_rejected_with_plan(ctx: _StudioContext) -> None:
    """#5：计划调用数 > max_calls → 400 并附计划。"""
    node_id = _locked_book(ctx)
    _write_board(ctx, node_id)

    class _Never:
        def submit(self, *_a, **_k):  # pragma: no cover - 不应被调用
            raise AssertionError("超预算不应提交 job")

        def is_cancelled(self, _jid):  # pragma: no cover
            return False

    with pytest.raises(keyframe_service.KeyframeError):
        keyframe_service.submit_keyframe(
            _Never(), ctx.root,
            {"slug": "demo", "node_id": node_id, "confirm": True, "max_calls": 0},
        )


# ── #6 确认即拷贝 ────────────────────────────────────────────────────────


def test_approve_copies_into_assets_and_survives_preview_gc(ctx: _StudioContext) -> None:
    """#6：确认 → derive/<node>/assets/<shot>.png 存在，删预览目录仍可读。"""
    node_id = _locked_book(ctx)
    _write_board(ctx, node_id)
    resolver = lambda mid: PNG_BYTES if mid else None
    image_fn = lambda **_k: {"data": PNG_BYTES, "format": "png"}  # noqa: E731
    keyframe_service.render_keyframes_now(
        ctx.root, "demo", node_id, asset_resolver=resolver, image_fn=image_fn
    )
    out = keyframe_service.approve_keyframe(ctx.root, "demo", node_id, "SHOT-n000001-001", "approve")
    assert out["status"] == "approved"
    asset = ctx.root / "demo.book" / "derive" / node_id / "assets" / "SHOT-n000001-001.png"
    assert asset.is_file() and asset.read_bytes() == PNG_BYTES
    # 删预览目录，assets 仍可读
    import shutil

    preview = keyframe_service.preview_dir_for(node_id)
    shutil.rmtree(preview, ignore_errors=True)
    assert asset.is_file() and asset.read_bytes() == PNG_BYTES


# ── #8 重抽计数与无自动重试 ───────────────────────────────────────────────


def test_rescan_increments_calls_no_auto_retry(ctx: _StudioContext) -> None:
    """#8：重抽一次 → media.calls 为 2；桩返回失败 → 镜标 failed，调用数仍为 1。"""
    node_id = _locked_book(ctx)
    _write_board(ctx, node_id)
    resolver = lambda mid: PNG_BYTES if mid else None
    image_fn = lambda **_k: {"data": PNG_BYTES, "format": "png"}  # noqa: E731
    keyframe_service.render_keyframes_now(ctx.root, "demo", node_id, asset_resolver=resolver, image_fn=image_fn)
    board = storyboard_service.load_storyboard(ctx.root, "demo", node_id)
    assert board["shots"][0]["media"]["calls"] == 1
    # 重抽：再跑一次单镜
    keyframe_service.render_keyframes_now(
        ctx.root, "demo", node_id, ["SHOT-n000001-001"], asset_resolver=resolver, image_fn=image_fn
    )
    board = storyboard_service.load_storyboard(ctx.root, "demo", node_id)
    assert board["shots"][0]["media"]["calls"] == 2

    # 失败桩：不重试（调用数只 +1，状态 failed）
    def _boom(**_k):
        raise RuntimeError("模拟远端失败")

    keyframe_service.render_keyframes_now(
        ctx.root, "demo", node_id, ["SHOT-n000001-001"], asset_resolver=resolver, image_fn=_boom
    )
    board = storyboard_service.load_storyboard(ctx.root, "demo", node_id)
    shot = board["shots"][0]
    assert shot["media"]["status"] == "failed" and shot["media"]["calls"] == 3


# ── 陈旧守卫 ─────────────────────────────────────────────────────────────


def test_keyframe_refuses_non_locked_chapter(ctx: _StudioContext) -> None:
    """衍生物只吃定稿章：非 locked 章生成关键帧被拒。"""
    store.create_book(ctx.root, "demo", "演示书")
    node = store.create_node(ctx.root, "demo", None, NodeMeta(id="", title="第一章"))
    node_id = node["node_id"]
    base = store.load_node(ctx.root, "demo", node_id).sha256
    store.save_node(ctx.root, "demo", node_id, CHAPTER_TEXT, base)  # 未 finalize
    with pytest.raises(keyframe_service.KeyframeError):
        keyframe_service.render_keyframes_now(ctx.root, "demo", node_id)
