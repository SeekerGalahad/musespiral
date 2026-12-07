"""拆书实验室 · 服务与 API（拆书设计 §五 API 增量 / §六 降级 / §7.2 #5–#10）。

验收面（全部行为断言，零源码字符串锚——test_anchor_budget 新文件零锚门）：

  #5  `/api/deconstruct/plan` 对 10 章样本返回 calls=10 / chapters=10，
      且**零 LLM**（桩断言：服务层唯一 LLM 出口被替换为炸弹）
  #6  `run` 缺 confirm → 400，且零 LLM、零 job
  #7  run 后 `_deconstruct/<run_id>/chapters/` 有 10 个 json；任一章
      `failed` 时其余 9 章仍 `done`
  #8  `template/save` 产出的 yaml 能被 `beats.sheet_from_yaml` 读回，
      字段与拆解一致
  #9  **零污染**：整个流程跑完，目标 `<slug>.book/` 目录 sha256 不变
  #10 预算超限 → job `failed` 且 notes 写明已用次数，**不产出部分模板**

另加：扫描器排除两份副本同步（`_` 前缀目录不进文章队列）、路由/契约锁面、
discard 语义（留档不删）、单章 LLM 解析两次失败 → 该章 failed 且留原始输出。

隔离：工作区 / MUSESPIRAL_HOME 全在 tmp_path；书源走 `MUSESPIRAL_ENGINE_MOCK=1`
确定性假件（零网络）；LLM 全部 chat_fn 桩——零出网、零计费。
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from musespiral.core.fiction.beats import PURPOSES, sheet_from_yaml, validate_beats
from musespiral.jobs.runner import JobFailure, JobRunner
from musespiral.jobs.store import JobStore
from musespiral.services.book import store
from musespiral.services.fiction import deconstruct_service
from musespiral.studio import deconstruct_actions
from musespiral.studio.security import _HttpError, _StudioContext

# ── 夹具 ──────────────────────────────────────────────────────────────────

_BEAT_YAML = """```yaml
beats:
  - purpose: setup
    summary: 主角在雨夜抵达城门。
    target_chars: 300
    goal: 进城
    conflict: 城门下钥
    outcome: 另寻门路
  - purpose: hook
    summary: 门缝里渗出的血把疑问推向下一拍。
    target_chars: 260
    goal: 查明血迹来源
    conflict: 有人在暗处看着
    outcome: 决定绕到后巷
```"""


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _StudioContext:
    """隔离工作区 + 引擎 mock + 零网络（任何真实出网立即失败）。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MUSESPIRAL_ENGINE_MOCK", "1")
    import urllib.request

    def _no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("测试不得出网")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    return _StudioContext(root=tmp_path)


def _bomb_chat(*_a: object, **_k: object) -> str:
    raise AssertionError("本路径不得调用 LLM")


def _chat_stub(seen: list[str], *, fail_marker: str = "") -> Any:
    """网关层 chat 桩（`chat_fn=` 注入点）：签名同 client.chat，返回 str。

    记录每次调用；含 fail_marker 的章一律回不可解析文本（模拟坏输出）。
    """

    def _chat(messages: list[Any], **_kw: Any) -> str:
        text = str(messages[0].get("content") if isinstance(messages[0], dict) else "")
        seen.append(text)
        if fail_marker and fail_marker in text:
            return "这不是 YAML，也没有围栏。"
        return _BEAT_YAML

    return _chat


def _patch_chat(
    monkeypatch: pytest.MonkeyPatch, seen: list[str], *, fail_marker: str = ""
) -> None:
    """替换服务层唯一 LLM 出口 `_chat`（job 路径没有 `chat_fn` 注入点的测试面）。"""
    stub = _chat_stub(seen, fail_marker=fail_marker)

    def _chat(messages: list[dict[str, str]], *, temperature: float, chat_fn: Any = None) -> dict[str, Any]:
        return {"text": stub(messages), "cache_hit": False}

    monkeypatch.setattr(deconstruct_service, "_chat", _chat)


def _engine_plan(ctx: _StudioContext, **extra: Any) -> dict[str, Any]:
    """bookengine mock 的 10 章计划（max_chapters 缺省 10；mock 书 12 章）。"""
    return deconstruct_service.plan(
        ctx.root,
        {
            "source": "bookengine",
            "sourceUrl": "https://mock.example/source",
            "bookUrl": "https://mock.example/book/1",
            **extra,
        },
    )


def _wait_job(runner: JobRunner, job_id: str) -> dict[str, Any]:
    for _ in range(400):
        job = runner.get(job_id)
        if job and job.get("status") in ("done", "failed", "rate_limited"):
            return job
        threading.Event().wait(0.02)
    raise AssertionError(f"job 未在限定时间内终态: {job_id}")


def _dir_sha256(path: Path) -> str:
    """目录整体 sha256：相对路径 + 字节内容（含文件名，防改名漏检）。"""
    digest = hashlib.sha256()
    for entry in sorted(p for p in path.rglob("*") if p.is_file()):
        digest.update(entry.relative_to(path).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(entry.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _chapter_files(ctx: _StudioContext, run_id: str) -> list[Path]:
    return sorted((deconstruct_service.deconstruct_root(ctx.root) / run_id / "chapters").glob("*.json"))


# ── #5 计划零费用零 LLM ────────────────────────────────────────────────


def test_plan_ten_chapters_zero_llm(ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """§7.2 #5：10 章样本 → calls=10 / chapters=10，且零 LLM 调用。"""
    monkeypatch.setattr(deconstruct_service, "_chat", _bomb_chat)

    out = deconstruct_actions._action_deconstruct_plan(
        ctx,
        {
            "confirm": True,
            "source": "bookengine",
            "sourceUrl": "https://mock.example/source",
            "bookUrl": "https://mock.example/book/1",
        },
    )

    assert out["ok"] is True and out["chapters"] == 10 and out["calls"] == 10
    assert out["structure"] == "chapters" and out["chars_total"] > 0
    assert [row["index"] for row in out["chapter_rows"]] == list(range(1, 11))
    # 计划落盘：manifest + source.md（指针，不含原文）+ 空 chapters 目录
    run_dir = deconstruct_service.deconstruct_root(ctx.root) / out["run_id"]
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "planned" and manifest["planned_calls"] == 10
    assert manifest["calls"] == 0  # 计划阶段还没花过钱
    pointer = (run_dir / "source.md").read_text(encoding="utf-8")
    assert "sourceUrl" in pointer and "正文段落" not in pointer  # 不复制原文


def test_plan_falls_back_honestly_when_structure_missing(
    ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§六：切不出章 → 如实标 fallback_chunks + 明说节拍边界不可靠（仍可跑）。"""
    monkeypatch.setattr(deconstruct_service, "_chat", _bomb_chat)
    txt = ctx.root / "no-structure.txt"
    txt.write_text("没有章节标题的连续正文。" * 4000, encoding="utf-8")
    book = deconstruct_service.localbook_service.add_book(str(txt), rule="plain-split")

    out = deconstruct_actions._action_deconstruct_plan(
        ctx, {"confirm": True, "source": "local", "book_id": book["id"], "max_chapters": 3}
    )

    assert out["structure"] == "fallback_chunks"
    assert "不可靠" in out["notes"] and out["chapters"] == 3


def test_plan_requires_confirm_and_source(ctx: _StudioContext) -> None:
    """plan 也是 POST：缺 confirm 400；缺来源 400（可读原因）。"""
    with pytest.raises(_HttpError) as exc:
        deconstruct_actions._action_deconstruct_plan(ctx, {"source": "bookengine"})
    assert exc.value.code == 400 and "confirm" in exc.value.message
    with pytest.raises(_HttpError) as e2:
        deconstruct_actions._action_deconstruct_plan(ctx, {"confirm": True})
    assert e2.value.code == 400 and "sourceUrl" in e2.value.message


def test_plan_rejects_unknown_local_book(ctx: _StudioContext) -> None:
    with pytest.raises(_HttpError) as exc:
        deconstruct_actions._action_deconstruct_plan(
            ctx, {"confirm": True, "source": "local", "book_id": "0123456789ab"}
        )
    assert exc.value.code == 400


# ── #6 run 的 confirm 闸 + 零 LLM ──────────────────────────────────────


def test_run_without_confirm_is_400_and_zero_llm(
    ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7.2 #6：缺 confirm → 400，且零 LLM、零 job。"""
    seen: list[str] = []
    _patch_chat(monkeypatch, seen)
    planned = _engine_plan(ctx)

    class _StubRunner:
        def __init__(self) -> None:
            self.submitted: list[str] = []

        def submit(self, kind: str, params: dict[str, Any], fn: Any) -> str:
            self.submitted.append(kind)
            return "job-x"

    stub = _StubRunner()
    monkeypatch.setattr(deconstruct_actions, "_runner", lambda: stub)

    with pytest.raises(_HttpError) as exc:
        deconstruct_actions._action_deconstruct_run(ctx, {"run_id": planned["run_id"]})
    assert exc.value.code == 400 and "confirm" in exc.value.message
    assert seen == [] and stub.submitted == []


def test_run_unknown_run_is_404(ctx: _StudioContext) -> None:
    with pytest.raises(_HttpError) as exc:
        deconstruct_actions._action_deconstruct_run(
            ctx, {"confirm": True, "run_id": "01JZZZZZZZZZZZZZZZZZZZZZZZ"}
        )
    assert exc.value.code == 404


# ── #7 逐章落盘 + 单章失败不阻塞 ────────────────────────────────────────


def test_run_writes_ten_chapters_and_isolates_one_failure(
    ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7.2 #7：10 个 json；第 4 章 LLM 两次失败 → 只有它 failed，其余 9 章 done。"""
    planned = _engine_plan(ctx)
    seen: list[str] = []
    _patch_chat(monkeypatch, seen, fail_marker="mock 主题 4")
    runner = JobRunner(max_workers=1, store=JobStore())
    try:
        submitted = deconstruct_actions._action_deconstruct_run(
            ctx, {"confirm": True, "run_id": planned["run_id"]}
        )
        job = _wait_job(runner, submitted["job_id"])
    finally:
        runner.shutdown()

    assert job["status"] == "done", job.get("error")
    result = job["result"]
    assert result["run_id"] == planned["run_id"]
    assert result["counts"] == {"done": 9, "failed": 1, "skipped": 0}
    files = _chapter_files(ctx, planned["run_id"])
    assert len(files) == 10
    failed = json.loads((deconstruct_service.deconstruct_root(ctx.root) / planned["run_id"] / "chapters" / "004.json").read_text(encoding="utf-8"))
    assert failed["status"] == "failed" and failed["raw_output"]  # 原始输出留存供人看
    for path in files:
        if path.name == "004.json":
            continue
        chapter = json.loads(path.read_text(encoding="utf-8"))
        assert chapter["status"] == "done"
        assert chapter["beats"] and chapter["rhythm"]["tension_basis"] == "deterministic"
        assert chapter["structure"]["paragraph_count"] > 0
        # 钩子只留行号 + sha256 + 字数，不落原句（裁决 #4 版权界线）
        for hook in chapter["hooks"]:
            assert set(hook) == {"type", "line", "quote_hash", "quote_chars"}
            assert hook["quote_hash"].startswith("sha256:")
        # 每拍都是九类功能位之一（模板零转换的前提）
        assert {b["purpose"] for b in chapter["beats"]} <= set(PURPOSES)


def test_run_summary_is_deterministic_and_covers_four_pieces(ctx: _StudioContext) -> None:
    """汇总四件套（节奏曲线/钩子分布/对话描写占比/节拍分布）可复算。"""
    planned = _engine_plan(ctx, max_chapters=3)
    deconstruct_service.run_now(ctx.root, planned["run_id"], chat_fn=_chat_stub([]))
    detail = deconstruct_actions.deconstruct_payload(ctx, {"run": [planned["run_id"]]})
    chapters = detail["chapters"]

    first = deconstruct_service.summarize(chapters)
    second = deconstruct_service.summarize(list(reversed(chapters)))
    assert first == second  # 纯函数：顺序无关、逐字段相等
    assert first["chapters_done"] == 3 and first["beats_total"] == 6
    assert first["hook_counts"]["mystery"] + first["hook_counts"]["threat"] >= 0
    assert 0.0 <= first["dialogue_ratio"] <= 1.0
    assert first["tension"]["basis"] == "deterministic"


def test_run_marks_ready_and_listed_once(ctx: _StudioContext) -> None:
    planned = _engine_plan(ctx, max_chapters=2)
    deconstruct_service.run_now(ctx.root, planned["run_id"], chat_fn=_chat_stub([]))

    listing = deconstruct_actions.deconstruct_payload(ctx, {})
    rows = [r for r in listing["runs"] if r["run_id"] == planned["run_id"]]
    assert len(rows) == 1 and rows[0]["status"] == "ready"
    assert rows[0]["counts"]["done"] == 2 and rows[0]["summary"]["beats_total"] == 4
    assert listing["templates_total"] == 0


# ── #8 模板与 beats 同 schema ──────────────────────────────────────────


def test_template_save_round_trips_through_beats_reader(ctx: _StudioContext) -> None:
    """§7.2 #8：yaml 能被 sheet_from_yaml 读回，字段与拆解一致。"""
    planned = _engine_plan(ctx, max_chapters=2)
    deconstruct_service.run_now(ctx.root, planned["run_id"], chat_fn=_chat_stub([]))
    detail = deconstruct_actions.deconstruct_payload(ctx, {"run": [planned["run_id"]]})
    produced = [b for ch in detail["chapters"] for b in ch["beats"]]

    out = deconstruct_actions._action_deconstruct_template_save(
        ctx, {"confirm": True, "run_id": planned["run_id"], "name": "cheng-men-yu-ye"}
    )

    assert out["ok"] is True and out["beats"] == len(produced) == 4
    path = deconstruct_service.templates_dir(ctx.root) / "cheng-men-yu-ye.yaml"
    sheet = sheet_from_yaml(path.read_text(encoding="utf-8"))
    assert [b.id for b in sheet.beats] == ["b01", "b02", "b03", "b04"]
    assert [b.purpose for b in sheet.beats] == [b["purpose"] for b in produced]
    assert [b.target_chars for b in sheet.beats] == [b["target_chars"] for b in produced]
    assert [b.summary for b in sheet.beats] == [b["summary"] for b in produced]
    assert not sheet.beats[-1].handoff_to_next  # 末拍不悬空 → validate 零 error
    assert [i for i in validate_beats(sheet) if i.severity == "error"] == []
    # 来源指针与模板分离（meta.json），且模板只增不改
    meta = json.loads((deconstruct_service.templates_dir(ctx.root) / "cheng-men-yu-ye.meta.json").read_text(encoding="utf-8"))
    assert meta["run_id"] == planned["run_id"] and meta["beats"] == 4
    with pytest.raises(_HttpError) as exc:
        deconstruct_actions._action_deconstruct_template_save(
            ctx, {"confirm": True, "run_id": planned["run_id"], "name": "cheng-men-yu-ye"}
        )
    assert exc.value.code == 400 and "只增不改" in exc.value.message


def test_chapter_json_keeps_offsets_only_never_source_text(ctx: _StudioContext) -> None:
    """§3.2/裁决 #4：beat 行只留 evidence_span 偏移；模型没给偏移就不编造。

    同时覆盖另一面：**不落原句**——章节 JSON 里不该出现正文的整句。
    """
    planned = _engine_plan(ctx, max_chapters=1)
    # 带偏移的模型输出（第一拍给了 evidence_span、第二拍没给）
    with_span = """```yaml
beats:
  - purpose: hook
    summary: 门缝渗血
    target_chars: 200
    evidence_span: [0, 200]
  - purpose: turn
    summary: 绕去后巷
    target_chars: 180
```"""
    deconstruct_service.run_now(
        ctx.root, planned["run_id"], chat_fn=lambda *_a, **_k: with_span
    )
    chapter = json.loads(
        (deconstruct_service.deconstruct_root(ctx.root) / planned["run_id"] / "chapters" / "001.json").read_text(
            encoding="utf-8"
        )
    )
    beats = chapter["beats"]
    assert beats[0]["evidence_span"] == [0, 200]
    assert "evidence_span" not in beats[1]  # 没给就没有这个键（不编造）
    # 不存原句：正文的任意一段都不该作为字符串出现在章节 JSON 里
    body_line = "本章围绕 mock 主题 1 展开论证"
    assert body_line not in json.dumps(chapter, ensure_ascii=False)


def test_template_save_accepts_author_edits(ctx: _StudioContext) -> None:
    """作者可删拍/改字数：显式 beats 优先于拆解产物。"""
    planned = _engine_plan(ctx, max_chapters=1)
    deconstruct_service.run_now(ctx.root, planned["run_id"], chat_fn=_chat_stub([]))

    out = deconstruct_actions._action_deconstruct_template_save(
        ctx,
        {
            "confirm": True,
            "run_id": planned["run_id"],
            "name": "edited",
            "brief": "只留一拍",
            "beats": [{"purpose": "hook", "summary": "只剩钩子", "target_chars": 500}],
        },
    )
    assert out["beats"] == 1
    sheet = sheet_from_yaml((deconstruct_service.templates_dir(ctx.root) / "edited.yaml").read_text(encoding="utf-8"))
    assert sheet.brief == "只留一拍" and sheet.beats[0].target_chars == 500


# ── #9 零污染 ─────────────────────────────────────────────────────────


def test_whole_flow_leaves_target_book_untouched(
    ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7.2 #9：plan → run → template/save 全程，目标 `<slug>.book/` sha256 不变。"""
    from musespiral.core.tree import NodeMeta

    store.create_book(ctx.root, "bystander", "旁观者")
    node = store.create_node(ctx.root, "bystander", None, NodeMeta(id="", kind="chapter", title="第一章", status="drafting"))
    store.save_node(ctx.root, "bystander", node["node_id"], "旁观书正文一行。\n", hashlib.sha256(b"").hexdigest())
    book_dir = ctx.root / "bystander.book"
    before = _dir_sha256(book_dir)

    _patch_chat(monkeypatch, [])
    planned = _engine_plan(ctx, max_chapters=3)
    deconstruct_service.run_now(ctx.root, planned["run_id"], chat_fn=_chat_stub([]))
    deconstruct_actions._action_deconstruct_template_save(
        ctx, {"confirm": True, "run_id": planned["run_id"], "name": "no-pollution"}
    )

    assert _dir_sha256(book_dir) == before
    # 拆书产物全在应用级工作区（不属于任何书目录）
    assert deconstruct_service.deconstruct_root(ctx.root).is_dir()
    assert not (book_dir / "_deconstruct").exists()


def test_scanners_skip_underscore_runtime_dirs(ctx: _StudioContext) -> None:
    """扫描器排除（§3.1 推荐方案 (b)）：两份副本都跳过 `_` 前缀目录。"""
    from musespiral.services import plan_service
    from musespiral.studio import scan

    planned = _engine_plan(ctx, max_chapters=1)
    # 拆书工作区里放一份 .md（source.md 就是）——不得进文章队列
    marker = f"不存在的文章-{planned['run_id']}"
    (deconstruct_service.deconstruct_root(ctx.root) / planned["run_id"] / "note.md").write_text(
        "---\ntitle: {}\n---\n\n正文。\n".format(marker), encoding="utf-8"
    )
    (ctx.root / "_other-runtime").mkdir()
    (ctx.root / "_other-runtime" / "leak.md").write_text("---\ntitle: leak\n---\n\n正文。\n", encoding="utf-8")
    (ctx.root / "real.md").write_text("---\ntitle: real\n---\n\n正文。\n", encoding="utf-8")

    queue = {p.name for p in scan._iter_article_files(ctx.root)}
    assert "real.md" in queue
    assert "note.md" not in queue and "leak.md" not in queue
    weekly = {p.name for p in plan_service._iter_articles(ctx.root)}
    assert "real.md" in weekly
    assert "note.md" not in weekly and "leak.md" not in weekly


# ── #10 预算超限 ──────────────────────────────────────────────────────


def test_budget_exceeded_fails_job_with_used_count_and_no_template(
    ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7.2 #10：预算超限 → job failed + notes 写明已用次数，不产出部分模板。

    这里**不替换 `_chat`**：要的就是走真实治理层（cache → budget → chat），
    否则预算闸根本不在路径上。只在 `gateway._real_chat`（唯一 HTTP 出口）
    挂确定性桩——零网络、零计费。
    """
    from musespiral.infra.ai import gateway as gateway_mod

    budget = Path(str(ctx.root / "home" / "ai_budget.json"))
    budget.parent.mkdir(parents=True, exist_ok=True)
    budget.write_text(
        json.dumps({"per_task": {"chapter_digest": {"daily_calls": 2}}}), encoding="utf-8"
    )
    planned = _engine_plan(ctx, max_chapters=5)
    seen: list[str] = []

    def _real_chat(messages: list[dict[str, str]], **_kw: Any) -> str:
        seen.append(str(messages[0].get("content") or ""))
        return _BEAT_YAML

    monkeypatch.setattr(gateway_mod, "_real_chat", _real_chat)
    runner = JobRunner(max_workers=1, store=JobStore())
    try:
        submitted = deconstruct_actions._action_deconstruct_run(
            ctx, {"confirm": True, "run_id": planned["run_id"]}
        )
        job = _wait_job(runner, submitted["job_id"])
    finally:
        runner.shutdown()

    assert job["status"] == "failed"
    notes = job["result"]["notes"]
    assert "已用 2 次" in notes and "不产出任何模板" in notes
    assert len(seen) == 2  # 第 3 次在预算闸前被拦，没有真的发出
    assert job["result"]["used_calls"] == 2
    # 不产出部分模板 + run 标 failed（模板只能经人工闸产生）
    tdir = deconstruct_service.templates_dir(ctx.root)
    assert not tdir.exists() or list(tdir.glob("*.yaml")) == []
    manifest = json.loads(
        (deconstruct_service.deconstruct_root(ctx.root) / planned["run_id"] / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["status"] == "failed" and "预算不足" in manifest["last_error"]


def test_run_now_raises_jobfailure_on_budget(ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """服务直调面同语义：BudgetExceeded 转 JobFailure（带 result 计数）。

    走 `chat_fn` 注入点（网关内），治理层预算判定照常生效。"""
    budget = Path(str(ctx.root / "home" / "ai_budget.json"))
    budget.parent.mkdir(parents=True, exist_ok=True)
    budget.write_text(json.dumps({"daily_calls": 1}), encoding="utf-8")
    planned = _engine_plan(ctx, max_chapters=3)

    with pytest.raises(JobFailure) as exc:
        deconstruct_service.run_now(ctx.root, planned["run_id"], chat_fn=_chat_stub([]))
    assert "已用 1 次" in str(exc.value)
    assert exc.value.result["status"] == "failed"


# ── discard 与读面 ────────────────────────────────────────────────────


def test_discard_keeps_files_and_blocks_run(ctx: _StudioContext) -> None:
    """discard = 留档不删；已 discarded 的 run 不再执行、不能存模板。"""
    planned = _engine_plan(ctx, max_chapters=1)
    deconstruct_service.run_now(ctx.root, planned["run_id"], chat_fn=_chat_stub([]))

    out = deconstruct_actions._action_deconstruct_discard(ctx, {"confirm": True, "run_id": planned["run_id"]})
    assert out["status"] == "discarded"
    run_dir = deconstruct_service.deconstruct_root(ctx.root) / planned["run_id"]
    assert (run_dir / "manifest.json").is_file() and _chapter_files(ctx, planned["run_id"])

    with pytest.raises(_HttpError) as exc:
        deconstruct_actions._action_deconstruct_run(ctx, {"confirm": True, "run_id": planned["run_id"]})
    assert exc.value.code == 400 and "discarded" in exc.value.message
    with pytest.raises(_HttpError) as e2:
        deconstruct_actions._action_deconstruct_template_save(
            ctx, {"confirm": True, "run_id": planned["run_id"], "name": "late"}
        )
    assert e2.value.code == 400


def test_get_rejects_bad_limit_and_unknown_run(ctx: _StudioContext) -> None:
    with pytest.raises(_HttpError) as exc:
        deconstruct_actions.deconstruct_payload(ctx, {"limit": ["0"]})
    assert exc.value.code == 400
    with pytest.raises(_HttpError) as e2:
        deconstruct_actions.deconstruct_payload(ctx, {"run": ["not-a-ulid"]})
    assert e2.value.code == 400
    with pytest.raises(_HttpError) as e3:
        deconstruct_actions.deconstruct_payload(ctx, {"run": ["01JZZZZZZZZZZZZZZZZZZZZZZZ"]})
    assert e3.value.code == 404


# ── 注册面与契约锁（行为面：路由真的接得住）────────────────────────────


def test_routes_are_registered_and_served(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """5 条路由在注册表里，且经真回环服务器可达（GET 空态 200 / POST 缺 confirm 400）。"""
    import http.client

    from musespiral import studio
    from musespiral.studio.actions import _ACTION_ROUTES
    from musespiral.studio.routing import _GET_ROUTES

    assert "/api/deconstruct" in _GET_ROUTES
    for path in (
        "/api/deconstruct/plan",
        "/api/deconstruct/run",
        "/api/deconstruct/template/save",
        "/api/deconstruct/discard",
    ):
        assert path in _ACTION_ROUTES
        assert _ACTION_ROUTES[path] is deconstruct_actions.ROUTES[path]

    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MUSESPIRAL_ENGINE_MOCK", "1")
    root = tmp_path / "ws"
    root.mkdir()
    httpd = studio.make_server(root, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    def _request(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        conn = http.client.HTTPConnection(*httpd.server_address[:2], timeout=10)
        try:
            payload = json.dumps(body).encode("utf-8") if body is not None else None
            conn.request(method, path, body=payload, headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()

    try:
        code, listing = _request("GET", "/api/deconstruct")
        assert code == 200 and listing["ok"] is True and listing["runs"] == []
        for path in (
            "/api/deconstruct/plan",
            "/api/deconstruct/run",
            "/api/deconstruct/template/save",
            "/api/deconstruct/discard",
        ):
            code, payload = _request("POST", path, {"run_id": "x"})
            assert code == 400 and "confirm" in str(payload.get("error", "")), (path, payload)
    finally:
        httpd.shutdown()
        httpd.server_close()
