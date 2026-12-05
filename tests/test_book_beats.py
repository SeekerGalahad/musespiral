"""Beat 契约与按拍扩写 · C3（Tier C 01 §四 / §5.2 验收 #14–18、18a，契约 §3.29.2）。

按 R-WF3 直调 handler / service 函数（路由契约面由 tests/test_architecture.py
的 CONTRACT 锁对拍）。工作区 tmp_path 隔离、MUSESPIRAL_HOME 指向 tmp；
LLM 全部 chat_fn 桩、语义召回 available=False——零出网、零计费、零源码字符串锚。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from musespiral.core.fiction.beats import (
    BAD_TARGET_CHARS,
    DANGLING_HANDOFF,
    DUP_ID,
    UNKNOWN_HOOK_REF,
    Beat,
    BeatSheet,
    binding_status,
    merge_by_target,
    sheet_from_yaml,
    sheet_to_yaml,
    validate_beats,
)
from musespiral.core.fiction.scenes import beat_spans, scene_pov
from musespiral.core.tree.count import count_chars
from musespiral.core.tree.model import SceneSpan
from musespiral.core.tree.scene_parse import SCENE_UNCLOSED, parse_anchors, parse_scenes
from musespiral.services.article_apply import body_sha256
from musespiral.services.book import store
from musespiral.services.fiction import beats_service, expand_service
from musespiral.services.fiction.expand_service import postcheck
from musespiral.studio import book_actions, fiction_actions
from musespiral.studio.security import _HttpError, _StudioContext

# ── 夹具 ──────────────────────────────────────────────────────────────────

_NODE_TEXT = (
    "<!-- ms:scene s01 pov=lin_wan present=lin_wan -->\n"
    "雨夜的江宁城门早已下钥。\n"
    "<!-- ms:beat b01 -->\n"
    "她把半块玉佩按进烛泪里。\n"
    "<!-- ms:beat b02 -->\n"
    "<!-- /ms:scene -->\n"
)


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _StudioContext:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    import urllib.request

    def _no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("测试不得出网")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    return _StudioContext(root=tmp_path)


def _query(**kw: str) -> dict[str, list[str]]:
    return {k: [v] for k, v in kw.items()}


def _meta(title: str, status: str = "outline", kind: str = "chapter") -> Any:
    from musespiral.core.tree import NodeMeta

    return NodeMeta(id="", kind=kind, title=title, status=status)


@pytest.fixture()
def chapter(ctx: _StudioContext) -> str:
    """drafting 状态的章：场景围栏 + b01（有锚有正文）+ b02（有锚无正文）。"""
    store.create_book(ctx.root, "demo", "演示书")
    node = store.create_node(ctx.root, "demo", None, _meta("夜雨", "drafting"))
    store.save_node(ctx.root, "demo", node["node_id"], _NODE_TEXT, body_sha256(""))
    return node["node_id"]


def _sheet(node_id: str, **beat_kw: Any) -> BeatSheet:
    b1 = Beat(
        id="b01",
        title="雨夜叩门",
        purpose="hook",
        summary="更夫敲响三更，有人叩门。",
        target_chars=beat_kw.get("t1", 420),
        goal="把人打发走",
        conflict="来人知道她的乳名",
        outcome="她让他进门",
        must_include=("乳名", "袖中匕首"),
        must_not_include=("顾岩的真名",),
        delta="戒备转为将信将疑",
        handoff_to_next="门口的脚印是湿的",
        status="todo",
    )
    b2 = Beat(id="b02", title="故人对坐", target_chars=beat_kw.get("t2", 380), status="todo")
    return BeatSheet(chapter=node_id, brief="旧识夜访，玉佩现世。", beats=(b1, b2))


_VALID_YAML = """```yaml
schema_version: 1
chapter: {chapter}
brief: 旧识夜访，玉佩现世。
beats:
  - id: b01
    title: 雨夜叩门
    purpose: hook
    summary: 更夫敲响三更，有人叩门。
    target_chars: 420
    goal: 把人打发走
    conflict: 来人知道她的乳名
    outcome: 她让他进门
    delta: 戒备转为将信将疑
    handoff_to_next: 门口的脚印是湿的
    hook_refs: []
    cast_refs: []
    status: todo
  - id: b02
    title: 故人对坐
    target_chars: 380
    status: todo
```"""


# ── #14 场景围栏与块锚解析（Core 只做通用解析）──────────────────────────


def test_parse_scenes_unclosed_yields_scene_unclosed(ctx: _StudioContext) -> None:
    out = parse_scenes("<!-- ms:scene s01 pov=lin_wan -->\n正文未闭合\n", node_id="n000001")
    assert len(out) == 1 and not hasattr(out[0], "sid")
    assert out[0].code == SCENE_UNCLOSED and out[0].severity == "error"  # type: ignore[union-attr]


def test_scene_attrs_preserved_and_pov_fallback_chain() -> None:
    text = (
        "<!-- ms:scene s02 place=jiangning_inn -->\n正文\n<!-- /ms:scene -->\n"
    )
    span = next(s for s in parse_scenes(text) if hasattr(s, "sid"))
    assert isinstance(span, SceneSpan)
    assert span.attrs == {"place": "jiangning_inn"}  # 属性原样进 attrs
    quoted = next(
        s for s in parse_scenes('<!-- ms:scene s03 present="lin_wan gu_yan" -->\n<!-- /ms:scene -->') if hasattr(s, "sid")
    )
    assert isinstance(quoted, SceneSpan) and quoted.attrs["present"] == "lin_wan gu_yan"
    # pov 回落链：围栏缺 pov → 章默认；都没有 → None
    assert scene_pov(span, "lin_wan") == "lin_wan"
    assert scene_pov(span, None) is None
    fenced = next(
        s for s in parse_scenes("<!-- ms:scene s04 pov=gu_yan -->\n<!-- /ms:scene -->") if hasattr(s, "sid")
    )
    assert isinstance(fenced, SceneSpan)
    assert scene_pov(fenced, "lin_wan") == "gu_yan"  # 围栏优先于章默认


def test_parse_anchors_beat_line_numbers() -> None:
    anchors = parse_anchors(_NODE_TEXT, "beat")
    assert [(a.aid, a.line_no) for a in anchors] == [("b01", 3), ("b02", 5)]
    assert parse_anchors(_NODE_TEXT, "hook") == ()  # 其他 kind 无锚


# ── #15 beat_spans 与绑定状态 ─────────────────────────────────────────────


def test_beat_spans_two_anchors_belong_to_first_and_binding_statuses(
    ctx: _StudioContext, chapter: str
) -> None:
    nv = store.load_node(ctx.root, "demo", chapter)
    spans = beat_spans(nv.text, nv.scene_map)
    # b01 区间 = 锚行（3）后到 b02 锚行（5）前 → 第 4 行；两锚之间只归属前一拍
    assert spans["b01"].start_line == 4 and spans["b01"].end_line == 4
    # b02 锚后只剩闭围栏行（不算正文）→ start > end = 有锚无正文
    assert spans["b02"].start_line > spans["b02"].end_line
    sheet = _sheet(chapter)
    assert binding_status(sheet.beats[0], spans) == "bound"
    assert binding_status(sheet.beats[1], spans) == "empty"
    ghost = Beat(id="b09", target_chars=100)
    assert binding_status(ghost, spans) == "unbound"  # 无锚节拍


# ── #16 validate_beats ────────────────────────────────────────────────────


def test_validate_beats_unknown_hook_ref_is_error() -> None:
    sheet = BeatSheet(
        chapter="n000001",
        beats=(Beat(id="b01", target_chars=100, hook_refs=("h003",)),),
    )
    issues = validate_beats(sheet, hook_exists={"h001", "h002"})
    assert [i.code for i in issues] == [UNKNOWN_HOOK_REF]
    assert issues[0].severity == "error"
    assert validate_beats(sheet, hook_exists={"h003"}) == ()  # 指向存在 → 零 issue


def test_validate_beats_four_contract_checks() -> None:
    sheet = BeatSheet(
        chapter="n000001",
        beats=(
            Beat(id="b01", target_chars=0),
            Beat(id="b01", target_chars=10),  # 重复 id
            Beat(id="b04"),  # 缺 id
            Beat(id="b03", target_chars=10, handoff_to_next="钩子"),  # 末拍 handoff 悬空
        ),
    )
    codes = [i.code for i in validate_beats(sheet)]
    assert BAD_TARGET_CHARS in codes and DUP_ID in codes
    assert DANGLING_HANDOFF in codes
    # 手写合法表零 error（hook_refs 校验需注册表注入，缺省跳过）
    ok = validate_beats(_sheet("n000001"))
    assert ok == ()


def test_sheet_roundtrip_and_merge_by_target() -> None:
    sheet = _sheet("n000001")
    assert sheet_from_yaml(sheet_to_yaml(sheet)) == sheet
    # 420 + 380 = 800 ≤ 800 → 一批装下
    batches = merge_by_target(sheet.beats, 800)
    assert [tuple(b.id for b in batch) for batch in batches] == [("b01", "b02")]
    b3 = Beat(id="b03", target_chars=400)
    batches = merge_by_target(sheet.beats + (b3,), 799)
    assert [tuple(b.id for b in batch) for batch in batches] == [("b01",), ("b02", "b03")]
    assert merge_by_target(sheet.beats, 0) == ((sheet.beats[0],), (sheet.beats[1],))


# ── #17 AI 起节拍 ─────────────────────────────────────────────────────────


def test_generate_beats_lands_yaml_and_body_sha_unchanged(ctx: _StudioContext, chapter: str) -> None:
    node_path = ctx.root / "demo.book" / "nodes" / f"{chapter}.md"
    before = node_path.read_bytes()
    stub_calls: list[float] = []

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        stub_calls.append(kw.get("temperature", -1))
        return _VALID_YAML.format(chapter=chapter)

    out = beats_service.generate_beats_now(
        ctx.root, "demo", chapter, brief="旧识夜访。", chat_fn=chat, available=False
    )
    assert out["candidate"] is False
    assert out["file"] == f"beats/{chapter}.yaml"
    assert out["brief"] == "旧识夜访。"  # 请求显式 brief 是解析输入
    sheet = beats_service.load_sheet(ctx.root, "demo", chapter)
    assert sheet is not None and [b.id for b in sheet.beats] == ["b01", "b02"]
    assert sheet.brief == "旧识夜访，玉佩现世。"  # 落盘 brief 以模型输出为准
    assert node_path.read_bytes() == before  # 正文文件字节不变
    assert body_sha256(store.load_node(ctx.root, "demo", chapter).text) == body_sha256(
        store.split_node_text(before.decode("utf-8"))[1]
    )
    assert stub_calls and stub_calls[0] == beats_service.DEFAULT_TEMPERATURE


def test_generate_beats_garbage_retries_once_then_failed_with_raw(ctx: _StudioContext, chapter: str) -> None:
    from musespiral.jobs.runner import JobFailure

    calls: list[float] = []

    def garbage(messages: list[dict[str, str]], **kw: Any) -> str:
        calls.append(kw.get("temperature", -1))
        return "这不是 YAML，也不是围栏：模型跑题输出。"

    with pytest.raises(JobFailure) as exc:
        beats_service.generate_beats_now(
            ctx.root, "demo", chapter, brief="旧识夜访。", chat_fn=garbage, available=False
        )
    assert len(calls) == 2  # 恰重试一次
    assert calls[1] < calls[0]  # 降温重试
    assert "模型跑题" in exc.value.result["raw_output"]  # 原始输出留存供人工取用
    assert beats_service.load_sheet(ctx.root, "demo", chapter) is None  # 零产物


def test_generate_beats_existing_sheet_goes_to_candidates(ctx: _StudioContext, chapter: str) -> None:
    beats_service.save_sheet(ctx.root, "demo", chapter, _sheet(chapter))
    original = (ctx.root / "demo.book" / "beats" / f"{chapter}.yaml").read_bytes()

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        return _VALID_YAML.format(chapter=chapter)

    out = beats_service.generate_beats_now(
        ctx.root, "demo", chapter, brief="旧识夜访。", chat_fn=chat, available=False
    )
    assert out["candidate"] is True and out["file"].startswith("state/candidates/")
    assert (ctx.root / "demo.book" / out["file"]).is_file()
    assert (
        ctx.root / "demo.book" / "beats" / f"{chapter}.yaml"
    ).read_bytes() == original  # 作者手写的表不被覆盖
    assert beats_service.load_sheet(ctx.root, "demo", chapter).brief == "旧识夜访，玉佩现世。"


def test_generate_beats_requires_brief(ctx: _StudioContext, chapter: str) -> None:
    with pytest.raises(beats_service.BeatsError, match="brief"):
        beats_service.generate_beats_now(ctx.root, "demo", chapter, chat_fn=lambda *_a, **_k: "", available=False)


def test_generate_beats_missing_node_is_404_semantics(ctx: _StudioContext) -> None:
    store.create_book(ctx.root, "demo", "演示书")
    with pytest.raises(store.BookNotFoundError):
        beats_service.generate_beats_now(
            ctx.root, "demo", "n999999", brief="x", chat_fn=lambda *_a, **_k: "", available=False
        )


def test_beats_generate_submit_runs_job_and_land(ctx: _StudioContext, chapter: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from musespiral.jobs.runner import JobRunner
    from musespiral.jobs.store import JobStore

    monkeypatch.setattr(
        beats_service,
        "_chat",
        lambda messages, *, temperature, chat_fn=None: {"text": _VALID_YAML.format(chapter=chapter)},
    )
    store.update_node(ctx.root, "demo", chapter, {"synopsis": "旧识夜访，玉佩现世。"})
    runner = JobRunner(max_workers=1, store=JobStore())
    try:
        out = beats_service.submit_beats_generate(
            runner, ctx.root, {"slug": "demo", "node_id": chapter}
        )
        deadline = threading.Event()
        for _ in range(200):
            job = runner.get(out["job_id"])
            if job and job.get("status") in ("done", "failed"):
                deadline.set()
                break
            deadline.wait(0.05)
        job = runner.get(out["job_id"])
        assert job["status"] == "done", job.get("error")
        assert job["result"]["file"] == f"beats/{chapter}.yaml"
    finally:
        runner.shutdown()


def test_beats_generate_volume_synopsis_enters_prompt(ctx: _StudioContext, chapter: str) -> None:
    vol = store.create_node(ctx.root, "demo", None, _meta("风起", "drafting", kind="volume"))
    store.move_node(ctx.root, "demo", chapter, vol["node_id"], 0)
    store.update_node(ctx.root, "demo", vol["node_id"], {"synopsis": "织造风云"})
    seen: dict[str, str] = {}

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        seen["prompt"] = messages[0]["content"]
        return _VALID_YAML.format(chapter=chapter)

    beats_service.generate_beats_now(
        ctx.root, "demo", chapter, brief="旧识夜访。", chat_fn=chat, available=False
    )
    assert "织造风云" in seen["prompt"]  # 卷提要进上下文


# ── #18 按拍扩写 ──────────────────────────────────────────────────────────

_PROSE = "更夫的梆子敲过三更，门环响了两声。她隔着门问出乳名，袖中匕首横在腕下。林晚终于把门开了一条缝，戒备变成了将信将疑。"


def _expand_stub(text: str = _PROSE, calls: list[int] | None = None) -> Any:
    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        if calls is not None:
            calls.append(1)
        assert "[场景上下文]" in messages[0]["content"]
        assert "[节拍契约]" in messages[0]["content"]
        assert "[输出协议]" in messages[0]["content"]
        return text

    return chat


def _prepare(ctx: _StudioContext, chapter: str, **beat_kw: Any) -> BeatSheet:
    sheet = _sheet(chapter, **beat_kw)
    beats_service.save_sheet(ctx.root, "demo", chapter, sheet)
    return sheet


def test_expand_over_limit_is_400_with_zero_llm_calls(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter, t1=700, t2=700)  # 合计 1400 > 默认 1200

    def chat(*_a: Any, **_k: Any) -> str:
        raise AssertionError("超字数闸必须零 LLM 调用")

    with pytest.raises(expand_service.ExpandLimitError):
        expand_service.expand_beats_now(
            ctx.root, "demo", chapter, ["b01", "b02"], chat_fn=chat, available=False
        )
    with pytest.raises(_HttpError) as exc:
        fiction_actions._action_book_expand(
            ctx, {"confirm": True, "slug": "demo", "node_id": chapter, "bids": ["b01", "b02"]}
        )
    assert exc.value.code == 400
    assert not list((ctx.root / "demo.book" / "state" / "candidates").glob("*.md"))


def test_expand_limit_is_book_configurable_with_hard_cap(ctx: _StudioContext, chapter: str) -> None:
    store.update_book(ctx.root, "demo", {"fiction": {"expand_max_chars": 1500}})
    assert expand_service.expand_limit(ctx.root, "demo") == 1500
    _prepare(ctx, chapter, t1=750, t2=750)  # 1500 ≤ 1500 → 放行
    out = expand_service.expand_beats_now(
        ctx.root, "demo", chapter, ["b01"], chat_fn=_expand_stub(), available=False
    )
    assert out["limit"] == 1500
    store.update_book(ctx.root, "demo", {"fiction": {"expand_max_chars": 9999}})
    assert expand_service.expand_limit(ctx.root, "demo") == 3000  # 硬顶收口
    _prepare(ctx, chapter, t1=2000, t2=2000)  # 合计 4000 > 硬顶 3000 → 仍拒
    with pytest.raises(expand_service.ExpandLimitError):
        expand_service.expand_beats_now(
            ctx.root, "demo", chapter, ["b01", "b02"], chat_fn=_expand_stub(), available=False
        )


def test_expand_normal_path_candidate_lands_and_body_unchanged(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter)
    sha_before = store.load_node(ctx.root, "demo", chapter).sha256
    node_bytes_before = (ctx.root / "demo.book" / "nodes" / f"{chapter}.md").read_bytes()

    sub = None
    from musespiral.infra.events import default_bus

    sub = default_bus().subscribe(topics=["fiction"])  # topic = 点分名一级前缀
    try:
        out = expand_service.expand_beats_now(
            ctx.root, "demo", chapter, ["b01"], chat_fn=_expand_stub(), available=False
        )
        event = sub.queue.get(timeout=2)
    finally:
        default_bus().unsubscribe(sub)
    assert event.type == "fiction.candidate_ready"  # Q4：落盘后发事件
    assert event.data == {"slug": "demo", "node_id": chapter, "bid": "b01"}
    landed = out["landed"]
    assert len(landed) == 1 and landed[0]["bid"] == "b01"
    cand_dir = ctx.root / "demo.book" / "state" / "candidates"
    md_files = sorted(cand_dir.glob("*.md"))
    assert len(md_files) == 1 and md_files[0].name.startswith(f"{chapter}-b01-")
    meta = json.loads((cand_dir / (md_files[0].stem + ".json")).read_text(encoding="utf-8"))
    assert meta["node_id"] == chapter and meta["bid"] == "b01"
    assert meta["chars"] == count_chars(_PROSE) and meta["checks"]["slop"]["grade"]
    assert (ctx.root / "demo.book" / "nodes" / f"{chapter}.md").read_bytes() == node_bytes_before
    assert store.load_node(ctx.root, "demo", chapter).sha256 == sha_before  # 正文 sha 不变


def test_expand_must_not_include_hit_marks_leak_risk(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter)
    leaky = "来人报出顾岩的真名，满堂皆惊。" + _PROSE
    out = expand_service.expand_beats_now(
        ctx.root, "demo", chapter, ["b01"], chat_fn=_expand_stub(leaky), available=False
    )
    row = out["landed"][0]
    assert row["leak_risk"] is True
    checks = json.loads(
        (ctx.root / "demo.book" / "state" / "candidates" / (Path(row["file"]).stem + ".json")).read_text(
            encoding="utf-8"
        )
    )["checks"]
    assert "顾岩的真名" in checks["must_not_include"]["hits"]
    assert checks["must_include"]["ok"]  # must_include 逐项字面命中


def test_postcheck_zero_llm_faces() -> None:
    beat = Beat(
        id="b01",
        target_chars=100,
        must_include=("匕首",),
        must_not_include=("真名",),
        hook_refs=("h003",),
    )
    hooks = {"h003": {"id": "h003", "title": "玉佩裂缝", "keywords": ["裂缝"]}}
    checks = postcheck("袖中有匕首，裂缝在玉佩上。" * 10, beat, hooks)
    assert checks["must_include"]["ok"] and checks["must_not_include"]["ok"]
    assert checks["chars"]["ok"]  # ±30% 容差内
    assert checks["hooks"][0]["keywords"] == [{"kw": "裂缝", "found": True}]
    bad = postcheck("他报出了真名。", beat, hooks)
    assert not bad["must_include"]["ok"] and bad["must_not_include"]["hits"] == ["真名"]
    assert not bad["chars"]["ok"] and bad["hooks"][0]["keywords"][0]["found"] is False


def test_node_get_candidates_contains_candidate(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter)
    expand_service.expand_beats_now(
        ctx.root, "demo", chapter, ["b01"], chat_fn=_expand_stub(), available=False
    )
    out = book_actions._book_node_payload(ctx, _query(slug="demo", node=chapter))
    assert len(out["candidates"]) == 1
    cand = out["candidates"][0]
    assert cand["bid"] == "b01" and cand["text"] == _PROSE and cand["checks"]["chars"]["target"] == 420


def test_expand_rejects_done_without_rewrite_and_dropped(ctx: _StudioContext, chapter: str) -> None:
    sheet = _prepare(ctx, chapter)
    from dataclasses import replace

    updated = replace(sheet, beats=(replace(sheet.beats[0], status="done"), sheet.beats[1]))
    beats_service.save_sheet(ctx.root, "demo", chapter, updated)
    # done 拍不显式 rewrite → 提交期拒绝（状态口径在 submit_expand，零 job 零 LLM）
    with pytest.raises(expand_service.ExpandError, match="rewrite"):
        expand_service.submit_expand(
            _SyncRunner(), ctx.root, {"slug": "demo", "node_id": chapter, "bids": ["b01"]}
        )
    out = expand_service.expand_beats_now(
        ctx.root, "demo", chapter, ["b01"], rewrite=True, chat_fn=_expand_stub(), available=False
    )
    assert out["landed"][0]["bid"] == "b01"  # 显式 rewrite 放行
    dropped = replace(sheet, beats=(sheet.beats[0], replace(sheet.beats[1], status="dropped")))
    beats_service.save_sheet(ctx.root, "demo", chapter, dropped)
    with pytest.raises(expand_service.ExpandError, match="dropped"):
        expand_service.submit_expand(
            _SyncRunner(), ctx.root, {"slug": "demo", "node_id": chapter, "bids": ["b02"], "rewrite": True}
        )


class _SyncRunner:
    """submit 同步执行闭包的最小桩（只用 submit 的提交期校验面）。"""

    def submit(self, kind: str, params: dict[str, Any], fn: Any) -> str:  # pragma: no cover
        raise AssertionError("本用例不应走到 job 执行")


def test_expand_requires_drafting_or_revising(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter)
    store.update_node(ctx.root, "demo", chapter, {"status": "outline"})
    with pytest.raises(expand_service.ExpandError, match="drafting/revising|outline"):
        expand_service.submit_expand(
            _SyncRunner(), ctx.root, {"slug": "demo", "node_id": chapter, "bids": ["b01"]}
        )
    store.update_node(ctx.root, "demo", chapter, {"status": "locked"})
    with pytest.raises(expand_service.ExpandError, match="drafting/revising|locked"):
        expand_service.submit_expand(
            _SyncRunner(), ctx.root, {"slug": "demo", "node_id": chapter, "bids": ["b01"]}
        )


def test_expand_busy_same_chapter_is_409(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter)
    with expand_service._ACTIVE_LOCK:
        expand_service._ACTIVE.add(("demo", chapter))
    try:
        with pytest.raises(expand_service.ExpandBusyError):
            expand_service.submit_expand(
                _SyncRunner(), ctx.root, {"slug": "demo", "node_id": chapter, "bids": ["b01"]}
            )
        with pytest.raises(_HttpError) as exc:
            fiction_actions._action_book_expand(
                ctx, {"confirm": True, "slug": "demo", "node_id": chapter, "bids": ["b01"]}
            )
        assert exc.value.code == 409
    finally:
        with expand_service._ACTIVE_LOCK:
            expand_service._ACTIVE.discard(("demo", chapter))


def test_expand_cancel_before_call_abandons_rest(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter)

    def chat(*_a: Any, **_k: Any) -> str:
        raise AssertionError("取消后不得再发起调用")

    out = expand_service.expand_beats_now(
        ctx.root, "demo", chapter, ["b01", "b02"], chat_fn=chat, available=False, should_stop=lambda: True
    )
    assert out["cancelled"] is True
    assert [s["bid"] for s in out["skipped"]] == ["b01", "b02"]
    assert out["landed"] == []
    assert "已计费" not in out["note"]  # 一次调用都没发出：无计费文案


def test_expand_cancel_after_call_bills_and_drops(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter)
    state = {"cancelled": False}

    def stop() -> bool:
        return state["cancelled"]

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        state["cancelled"] = True  # 调用进行中收到取消：调用不中断、费用如实入账
        return _PROSE

    out = expand_service.expand_beats_now(
        ctx.root, "demo", chapter, ["b01", "b02"], chat_fn=chat, available=False, should_stop=stop
    )
    assert out["cancelled"] is True
    assert out["landed"] == []  # 结果到达后不落候选
    assert out["skipped"][0] == {"bid": "b01", "reason": "cancelled_after_call"}
    assert "已取消，但本次调用已计费" in out["note"]
    assert not list((ctx.root / "demo.book" / "state" / "candidates").glob("*.md"))


def test_expand_q2_gate_skips_when_body_changed_midflight(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter)

    def chat_and_edit(messages: list[dict[str, str]], **kw: Any) -> str:
        nv = store.load_node(ctx.root, "demo", chapter)
        store.save_node(ctx.root, "demo", chapter, nv.text + "\n作者插了一行。", nv.sha256)
        return _PROSE

    out = expand_service.expand_beats_now(
        ctx.root, "demo", chapter, ["b01"], chat_fn=chat_and_edit, available=False
    )
    assert out["landed"] == []
    assert "正文在扩写期间被修改" in out["skipped"][0]["reason"]
    assert not list((ctx.root / "demo.book" / "state" / "candidates").glob("*.md"))


# ── #18a 丢弃候选稿 ───────────────────────────────────────────────────────


def test_discard_moves_to_discarded_and_keeps_body_and_beats_intact(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter)
    beats_yaml_path = ctx.root / "demo.book" / "beats" / f"{chapter}.yaml"
    beats_bytes = beats_yaml_path.read_bytes()
    sha_before = store.load_node(ctx.root, "demo", chapter).sha256
    expand_service.expand_beats_now(
        ctx.root, "demo", chapter, ["b01"], chat_fn=_expand_stub(), available=False
    )
    stem = sorted(p.stem for p in (ctx.root / "demo.book" / "state" / "candidates").glob("*.md"))[0]
    out = expand_service.discard_candidate(ctx.root, "demo", chapter, stem)
    discarded = ctx.root / "demo.book" / "state" / "candidates" / "discarded"
    assert (discarded / f"{stem}.md").is_file() and (discarded / f"{stem}.json").is_file()
    assert out["moved"] == f"{stem}.md"
    # GET node 的 candidates 不再含它
    node_face = book_actions._book_node_payload(ctx, _query(slug="demo", node=chapter))
    assert node_face["candidates"] == []
    # 正文 sha 与节拍表字节都不变
    assert store.load_node(ctx.root, "demo", chapter).sha256 == sha_before
    assert beats_yaml_path.read_bytes() == beats_bytes


def test_discard_missing_candidate_is_404_semantics(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter)
    with pytest.raises(expand_service.CandidateNotFoundError):
        expand_service.discard_candidate(ctx.root, "demo", chapter, f"{chapter}-b01-20990101-000000")
    with pytest.raises(_HttpError) as exc:
        fiction_actions._action_expand_discard(
            ctx, {"confirm": True, "slug": "demo", "node_id": chapter, "name": f"{chapter}-b01-20990101-000000"}
        )
    assert exc.value.code == 404
    with pytest.raises(_HttpError) as exc2:
        fiction_actions._action_expand_discard(
            ctx, {"confirm": True, "slug": "demo", "node_id": chapter, "name": "../escape"}
        )
    assert exc2.value.code == 400  # 名字形态非法（穿越拒绝）


def test_discard_pool_keeps_five_per_node(ctx: _StudioContext, chapter: str) -> None:
    _prepare(ctx, chapter)
    fs_dir = ctx.root / "demo.book" / "state" / "candidates"
    fs_dir.mkdir(parents=True, exist_ok=True)
    stems = [f"{chapter}-b0{i + 1}-20990101-00000{i + 1}" for i in range(7)]
    for stem in stems:
        (fs_dir / f"{stem}.md").write_text("候选正文", encoding="utf-8")
        (fs_dir / f"{stem}.json").write_text(
            json.dumps({"node_id": chapter, "bid": "b01", "chars": 4}), encoding="utf-8"
        )
    for stem in stems:
        expand_service.discard_candidate(ctx.root, "demo", chapter, stem)
    discarded = list((fs_dir / "discarded").glob("*.md"))
    assert len(discarded) == expand_service.DISCARD_KEEP  # 丢弃池滚动保 5
    assert {p.stem for p in discarded} == set(stems[2:])  # 最旧的被清


# ── 节拍读面与保存（GET /api/book/beats + POST beats/save）────────────────


def test_beats_payload_binds_and_lists_candidates(ctx: _StudioContext, chapter: str) -> None:
    # 无表 → sheet:null（缺表不是 404）
    empty = fiction_actions.beats_payload(ctx, _query(slug="demo", node=chapter))
    assert empty["ok"] and empty["sheet"] is None and empty["candidates"] == []
    beats_service.save_sheet(ctx.root, "demo", chapter, _sheet(chapter))
    out = fiction_actions.beats_payload(ctx, _query(slug="demo", node=chapter))
    sheet = out["sheet"]
    assert sheet["chapter"] == chapter and sheet["brief"] == "旧识夜访，玉佩现世。"
    assert [b["binding"] for b in sheet["beats"]] == ["bound", "empty"]  # #15 的读面投影
    assert out["issues"] == []
    # AI 起节拍的候选表随读面返回
    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        return _VALID_YAML.format(chapter=chapter)

    gen = beats_service.generate_beats_now(
        ctx.root, "demo", chapter, brief="旧识夜访。", chat_fn=chat, available=False
    )
    assert gen["candidate"] is True
    again = fiction_actions.beats_payload(ctx, _query(slug="demo", node=chapter))
    assert any(name.endswith(".yaml") for name in again["candidates"])
    # 节点不存在 → 404
    with pytest.raises(_HttpError) as exc:
        fiction_actions.beats_payload(ctx, _query(slug="demo", node="n999999"))
    assert exc.value.code == 404


def test_beats_save_action_validates_before_landing(ctx: _StudioContext, chapter: str) -> None:
    raw = {
        "schema_version": 1,
        "chapter": chapter,
        "brief": "旧识夜访。",
        "beats": [
            {"id": "b01", "title": "雨夜叩门", "target_chars": 420, "must_include": ["乳名"]},
            {"id": "b02", "target_chars": 380},
        ],
    }
    out = fiction_actions._action_beats_save(
        ctx, {"slug": "demo", "node_id": chapter, "sheet": raw}
    )
    assert out["ok"] and out["beats"] == 2
    assert (ctx.root / "demo.book" / "beats" / f"{chapter}.yaml").is_file()
    # 校验 error → 400 且零落盘改写（DUP_ID）
    bad = {**raw, "beats": [{"id": "b01", "target_chars": 10}, {"id": "b01", "target_chars": 10}]}
    before = (ctx.root / "demo.book" / "beats" / f"{chapter}.yaml").read_bytes()
    with pytest.raises(_HttpError) as exc:
        fiction_actions._action_beats_save(ctx, {"slug": "demo", "node_id": chapter, "sheet": bad})
    assert exc.value.code == 400 and "重复" in str(exc.value)
    assert (ctx.root / "demo.book" / "beats" / f"{chapter}.yaml").read_bytes() == before
    # 缺 sheet / 缺字段形状 → 400；节点不存在 → 404
    with pytest.raises(_HttpError) as e2:
        fiction_actions._action_beats_save(ctx, {"slug": "demo", "node_id": chapter})
    assert e2.value.code == 400
    with pytest.raises(_HttpError) as e3:
        fiction_actions._action_beats_save(ctx, {"slug": "demo", "node_id": "n999999", "sheet": raw})
    assert e3.value.code == 404


def test_beats_generate_action_confirm_gate_and_job_shape(
    ctx: _StudioContext, chapter: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musespiral.jobs.runner import JobRunner
    from musespiral.jobs.store import JobStore
    from musespiral.studio import actions as studio_actions

    class _Stub:
        def __init__(self) -> None:
            self.submitted: list[str] = []

        def submit(self, kind: str, params: dict[str, Any], fn: Any) -> str:
            self.submitted.append(kind)
            fn("job-x")
            return "job-x"

    stub = _Stub()
    monkeypatch.setattr(studio_actions, "_runner", lambda: stub)
    monkeypatch.setattr(
        beats_service,
        "_chat",
        lambda messages, *, temperature, chat_fn=None: {"text": _VALID_YAML.format(chapter=chapter)},
    )
    # 漏 confirm → 400 零费用零 job
    with pytest.raises(_HttpError) as exc:
        fiction_actions._action_beats_generate(
            ctx, {"slug": "demo", "node_id": chapter, "brief": "旧识夜访。"}
        )
    assert exc.value.code == 400 and stub.submitted == []
    out = fiction_actions._action_beats_generate(
        ctx, {"confirm": True, "slug": "demo", "node_id": chapter, "brief": "旧识夜访。"}
    )
    assert out["ok"] and stub.submitted == ["fiction_beats"]
    assert beats_service.load_sheet(ctx.root, "demo", chapter) is not None
    # 同章第二个起节拍 → 409（首个 job 闭包同步完成后活跃集已清，这里再占一次）
    with expand_service._ACTIVE_LOCK:
        beats_service._ACTIVE.add(("demo", chapter))
    try:
        with pytest.raises(_HttpError) as e2:
            fiction_actions._action_beats_generate(
                ctx, {"confirm": True, "slug": "demo", "node_id": chapter, "brief": "再来一次"}
            )
        assert e2.value.code == 409
    finally:
        with expand_service._ACTIVE_LOCK:
            beats_service._ACTIVE.discard(("demo", chapter))
    # 书不存在 → 404 零 job
    with pytest.raises(_HttpError) as e3:
        fiction_actions._action_beats_generate(ctx, {"confirm": True, "slug": "nope", "node_id": chapter})
    assert e3.value.code == 404
    assert stub.submitted == ["fiction_beats"]


def test_expand_submit_runs_job_end_to_end(
    ctx: _StudioContext, chapter: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musespiral.jobs.runner import JobRunner
    from musespiral.jobs.store import JobStore

    monkeypatch.setattr(
        expand_service, "_chat", lambda messages, *, chat_fn=None: {"text": _PROSE}
    )
    _prepare(ctx, chapter)
    runner = JobRunner(max_workers=1, store=JobStore())
    try:
        out = expand_service.submit_expand(
            runner, ctx.root, {"slug": "demo", "node_id": chapter, "bids": ["b01"]}
        )
        for _ in range(200):
            job = runner.get(out["job_id"])
            if job and job.get("status") in ("done", "failed"):
                break
            threading.Event().wait(0.05)
        assert job["status"] == "done", job.get("error")
        assert job["result"]["landed"][0]["bid"] == "b01"
        assert any((ctx.root / "demo.book" / "state" / "candidates").glob("*.md"))
    finally:
        runner.shutdown()
