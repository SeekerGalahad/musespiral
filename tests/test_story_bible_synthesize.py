"""SB-M2 StoryBible Phase 3/4 + 采纳 专项测试（正典=《musespiral-百万级长篇逆向设定集详细设计-2026-12-12》§3.3/§3.4/§4.2/§5.3）。

覆盖 SB-M2 Done Criteria：>32,000 字主角切片触发阶段折叠产出完整 ``progressions``；单卡按 ``input_slice_sha256``
原子缓存（二跑零 LLM）；采纳前 ``<slug>.book/`` 与 ``materials.jsonl`` SHA-256 零变化；重复采纳零重复行且自动入
向量索引（幂等 ``bible://`` URI + ``collections_service`` 集合）；``quality_scorecard.json`` 含五项体检指标；
``deconstruct_service`` 入口按 ``mode="story_bible"`` 分派转交。零出网零计费：LLM 全部经传输层桩，``MUSESPIRAL_HOME``
指向 tmp。运行（判例纪律）：``export no_proxy=127.0.0.1,localhost NO_PROXY=127.0.0.1,localhost`` 后
``.venv/bin/python -m pytest tests/test_story_bible_synthesize.py``。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any

import pytest
import yaml

from musespiral.core.composition.novel import validate_character
from musespiral.core.fiction.bible_index import AXIS_SYNTH_MAX_CHARS, build_inverted_index, bucket_phases
from musespiral.infra.ai import gateway
from musespiral.jobs.runner import JobRunner
from musespiral.services import collections_service, search_service
from musespiral.services.fiction import bible_library, bible_service, bible_synthesize, deconstruct_service


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """usage/预算/素材库/集合全落 tmp；根目录即 tmp_path（零污染真实 ~/.musespiral）。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    return tmp_path


def _fence(obj: Any) -> str:
    return "```json\n" + json.dumps(obj, ensure_ascii=False) + "\n```"


def _ledger(idx: int, *, name: str = "主角", text: str = "外" * 40, thread: str = "主线") -> dict[str, Any]:
    """单章合法账本（五字段齐备；信号带逐字引证）。"""
    return {"chapter": idx,
            "events": [{"text": f"事件{idx}", "thread": thread}],
            "character_signals": [{"name": name, "chapter": idx, "text": text, "quote": f"台词{idx}"}],
            "world_lore": [{"term": "灵根", "category": "power_system", "text": "修炼体系"}],
            "hooks": [{"summary": "玉玺", "action": "plant"}],
            "craft_elements": [{"kind": "爽点", "text": "打脸"}]}


def _big_ledgers(n: int = 1000) -> list[dict[str, Any]]:
    return [_ledger(i) for i in range(1, n + 1)]


def _resolution(*, aliases: list[str] | None = None, phases: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """最小消歧表：主角 c_main（protagonist）+ 主线 + 可选别名/阶段。"""
    return {"characters": [{"id": "c_main", "canonical": "主角", "aliases": aliases or [],
                            "importance": "protagonist"}],
            "phases": phases or [{"id": "p1", "name": "崛起", "chapter_start": 1, "chapter_end": 500},
                                 {"id": "p2", "name": "终局", "chapter_start": 501, "chapter_end": 1000}],
            "main": {"id": "main", "name": "主线", "chapter_start": 1, "chapter_end": 1000}, "subplots": []}


def _synth_stub(quote: str = "台词1") -> Any:
    """Phase 3 桩：阶段折叠 / 终版归约各回合法 JSON，单卡合成回空对象（卡即 item_id）。"""
    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        text = messages[0]["content"]
        if "终版归约器" in text:
            return _fence({"id": "c_main", "canonical": "主角", "role": "主角",
                           "progressions": [{"chapter_start": 1, "chapter_end": 1000, "stage": "全程", "change": "崛起"}],
                           "evidence_chapters": [1, 1000], "quotes": [{"text": quote, "chapter": 1}]})
        if "阶段折叠器" in text:
            return _fence({"stage": "阶段", "progressions": [{"chapter_start": 1, "chapter_end": 500, "change": "演变"}],
                           "signals": ["要点"]})
        return _fence({})
    return chat


# ── Phase 3：超长折叠 + 单卡缓存 ───────────────────────────────────────────


def test_oversized_character_folds_into_progressions(tmp_path: Path) -> None:
    """>32,000 字主角切片 → 分桶逐桶《阶段演变卡》+ 终盘归约 → 完整 progressions（§3.3.2）。"""
    ledgers, res = _big_ledgers(), _resolution()
    signals = build_inverted_index(ledgers, res)["c_main"]["signals"]
    expected_buckets = len(bucket_phases(signals, res["phases"]))
    assert sum(len(v) for s in signals for v in s.values() if isinstance(v, str)) > AXIS_SYNTH_MAX_CHARS
    assert expected_buckets >= 2

    out = bible_synthesize.run_phase3(tmp_path, "foldbook001", ledgers=ledgers, resolution=res, chat_fn=_synth_stub())
    assert out["characters"] == 1 and out["folded"] == ["c_main"]
    assert out["calls"] == (expected_buckets + 1) + 8  # 折叠桶+终盘归约 + 其余 8 张单卡（主线/5 世界观/hooks/craft）

    char = {c["item_id"]: c["card"] for c in bible_synthesize.load_cards(tmp_path, "foldbook001")}["c_main"]
    assert len(char["progressions"]) >= 1 and char["progressions"][-1]["chapter_end"] == 1000
    assert char["input_slice_sha256"]
    base = bible_synthesize.bible_dir(tmp_path, "foldbook001") / "characters" / "c_main"
    assert (base.parent / "index.json").is_file() and (base.with_suffix(".md")).is_file()  # yaml/md/index 三件


def test_card_cache_second_run_zero_llm(tmp_path: Path) -> None:
    """同输入二跑 Phase 3：全部单卡按 ``input_slice_sha256`` 命中，零 LLM 调用（§3.3.3）。"""
    ledgers, res, calls = _big_ledgers(), _resolution(), {"n": 0}
    stub = _synth_stub()

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        calls["n"] += 1
        return stub(messages, **kw)

    first = bible_synthesize.run_phase3(tmp_path, "cachebook1", ledgers=ledgers, resolution=res, chat_fn=chat)
    assert first["calls"] >= 1
    before = calls["n"]
    second = bible_synthesize.run_phase3(tmp_path, "cachebook1", ledgers=ledgers, resolution=res, chat_fn=chat)
    assert second["calls"] == 0 and calls["n"] == before  # 零 LLM 调用
    cards_total = second["characters"] + second["plotlines"] + second["world_categories"] + 2
    assert second["cache_hits"] == cards_total == 9


def test_llm_exit_is_chat_policed_task_cache_false(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """唯一 LLM 出口=gateway.chat_policed，且 task=bible_synthesize_axis、cache=False。"""
    seen: list[dict[str, Any]] = []
    real = bible_synthesize.gateway.chat_policed

    def spy(messages: list[dict[str, str]], **kw: Any) -> dict[str, Any]:
        seen.append({"task": kw.get("task"), "cache": kw.get("cache")})
        return real(messages, **kw)

    monkeypatch.setattr(bible_synthesize.gateway, "chat_policed", spy)
    bible_synthesize.run_phase3(tmp_path, "exitbook01", ledgers=_big_ledgers(3), resolution=_resolution(),
                                chat_fn=_synth_stub())
    assert seen and all(s["task"] == "bible_synthesize_axis" and s["cache"] is False for s in seen)


# ── Phase 4：质量体检卡 ───────────────────────────────────────────────────


def test_quality_scorecard_has_five_metrics(tmp_path: Path) -> None:
    """Phase 4 体检卡含五项硬指标，且落 ``quality_scorecard.json``（§3.4）。"""
    ledgers = _big_ledgers(12)
    res = _resolution(aliases=["马甲"], phases=[{"id": "p1", "name": "崛起", "chapter_start": 1, "chapter_end": 13}])
    ledgers.append(_ledger(13, name="马甲"))  # 别名证据 → alias_merge_count ≥ 1
    res["main"]["chapter_end"] = 13
    bible_synthesize.run_phase3(tmp_path, "scorebook1", ledgers=ledgers, resolution=res, chat_fn=_synth_stub())
    texts = {i: f"第{i}章 主角说台词{i}，林默望着石阶。" for i in range(1, 14)}

    card = bible_synthesize.run_phase4(tmp_path, "scorebook1", ledgers=ledgers, chapter_texts=texts, resolution=res)
    assert set(card) >= {"chapter_coverage_ratio", "quote_grounding_ratio", "alias_merge_count",
                         "hook_closure_stats", "plotlines_count"}
    assert card["alias_merge_count"] >= 1 and card["plotlines_count"] == 1
    assert card["hook_closure_stats"]["planted"] == 13 and card["chapter_coverage_ratio"] == 1.0
    assert (bible_synthesize.bible_dir(tmp_path, "scorebook1") / "quality_scorecard.json").is_file()


# ── 采纳：confirm 闸门 + 幂等 + 向量索引 ─────────────────────────────────


def _dir_sha256(path: Path) -> str:
    """目录整体 sha256：相对路径 + 字节内容（含文件名，防改名漏检）。"""
    digest = hashlib.sha256()
    for entry in sorted(p for p in path.rglob("*") if p.is_file()):
        digest.update(entry.relative_to(path).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(entry.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "<absent>"


def _materials_path(tmp_path: Path) -> Path:
    return tmp_path / "home" / "materials" / "materials.jsonl"


def test_adopt_requires_confirm_and_zero_write_before(tmp_path: Path) -> None:
    """采纳前 ``<slug>.book/`` 与 ``materials.jsonl`` 零变化；未 confirm 的 adopt 抛错且零写入（§4.2 红线）。"""
    book_dir = tmp_path / "bystander.book"
    (book_dir / "chapters").mkdir(parents=True)
    (book_dir / "chapters" / "chapter.md").write_text("自有书稿正文\n", encoding="utf-8")
    book_before, materials_before = _dir_sha256(book_dir), _file_sha256(_materials_path(tmp_path))

    bible_synthesize.run_phase3(tmp_path, "adoptzero1", ledgers=_big_ledgers(4), resolution=_resolution(),
                                chat_fn=_synth_stub())
    assert _dir_sha256(book_dir) == book_before  # 三阶段只写 _deconstruct/books/...

    with pytest.raises(ValueError, match="confirm"):
        bible_service.adopt(tmp_path, "adoptzero1", {"title": "测试书"})
    assert _dir_sha256(book_dir) == book_before
    assert _file_sha256(_materials_path(tmp_path)) == materials_before == "<absent>"  # 未确认 → 未创建


def test_adopt_confirm_idempotent_rows_and_vector_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """confirm 采纳 → 幂等 URI 入素材库 + 集合成员 + 自动建向量索引；重复采纳零重复行（§4.2 出口 A）。"""
    indexed: list[str] = []
    monkeypatch.setattr(search_service, "on_material_added", indexed.append)
    bible_synthesize.run_phase3(tmp_path, "adoptbook1", ledgers=_big_ledgers(4), resolution=_resolution(),
                                chat_fn=_synth_stub())
    materials = _materials_path(tmp_path)

    first = bible_service.adopt(tmp_path, "adoptbook1", {"confirm": True, "title": "测试书"})
    assert first["adopted"] == 9 and len(first["material_ids"]) == 9
    lines = materials.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 9 and indexed  # 每张卡落库并触发一次索引（_notify_indexed）

    second = bible_service.adopt(tmp_path, "adoptbook1", {"confirm": True, "title": "测试书"})
    assert second["material_ids"] == first["material_ids"]  # 幂等 id（bible://<book_hash>/<sub_type>/<item_id>）
    assert len(materials.read_text(encoding="utf-8").strip().splitlines()) == 9  # 零重复行
    assert len(indexed) == 18  # 重复采纳仍触发索引收敛（add_material 无条件 _notify_indexed）
    row = json.loads(lines[0])
    assert row["type"] == "text" and row["payload"]["meta"]["source_kind"] == "story_bible"
    assert row["origin"]["uri"].startswith("bible://adoptbook1/")

    collection = collections_service.get_collection(second["collection_id"])
    assert collection and collection["name"] == "《测试书》· 逆向设定集" and collection["active_member_count"] == 9


def test_adopt_character_payload_passes_validate_character(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """人物卡采纳平铺写 ``payload.meta`` 且 100% 过 ``character_from_meta`` + ``validate_character`` + ``render_character``。"""
    from musespiral.core.composition.novel import character_from_meta, render_character
    monkeypatch.setattr(search_service, "on_material_added", lambda _mid: None)
    bible_synthesize.run_phase3(tmp_path, "charbook01", ledgers=_big_ledgers(3), resolution=_resolution(),
                                chat_fn=_synth_stub())
    bible_service.adopt(tmp_path, "charbook01", {"confirm": True, "title": "书"})
    rows = [json.loads(ln) for ln in _materials_path(tmp_path).read_text(encoding="utf-8").splitlines()]
    chars = [r for r in rows if r["payload"]["meta"]["sub_type"] == "character"]
    assert chars
    for r in chars:
        assert r["payload"].get("text")
        card = character_from_meta(r["payload"]["meta"])
        assert validate_character(card) == [] and card["name"] and render_character(card)


def test_bible_busy_mutex_raises_busy(tmp_path: Path) -> None:
    """同 ``book_hash`` 已有任务在跑 → ``submit_run`` / ``adopt`` 抛 ``BibleBusyError``（§5.3 #5，表现层 409）。"""

    class _StubRunner:
        def submit(self, kind: str, params: dict[str, Any], fn: Any) -> str:
            return "job-x"  # 不执行 fn → 互斥锁保持占用

    payload = {"source": "bookengine", "sourceUrl": "https://mock.example/s", "bookUrl": "https://mock.example/b"}
    book_hash = deconstruct_service.compute_book_hash(deconstruct_service._source_of(payload))  # noqa: SLF001
    try:
        bible_service.submit_run(_StubRunner(), tmp_path, payload)
        with pytest.raises(bible_service.BibleBusyError):
            bible_service.submit_run(_StubRunner(), tmp_path, payload)
        with pytest.raises(bible_service.BibleBusyError):
            bible_service.adopt(tmp_path, book_hash, {"confirm": True})
    finally:
        bible_service._release(book_hash)  # noqa: SLF001 - 清理模块级互斥锁


# ── 入口分派（deconstruct_service ≤12 行转交）────────────────────────────


def _make_local_novel(root: Path, n: int, *, name: str = "novel.txt") -> dict[str, Any]:
    """合成多章中文小说并导入本地书架。"""
    parts = [f"第{i}章 标题{i}\n\n第{i}章开场，林默站在宗门石阶前。\n\n苏婉低声道：\u201c小心。\u201d\n\n"
             for i in range(1, n + 1)]
    txt = root / name
    txt.write_text("\n".join(parts), encoding="utf-8")
    return deconstruct_service.localbook_service.add_book(str(txt), rule="cn-chapter")


def _transport(messages: list[dict[str, str]], **kw: Any) -> str:
    """传输层桩（patch gateway._real_chat）：按提示词标记回吐账本/裁决/设定卡。"""
    text = messages[0]["content"]
    if "账本抽取器" in text:
        ids = [int(x.split(" 章")[0]) for x in text.split("=== 第 ")[1:]]
        return _fence({"chapters": [_ledger(i) for i in ids]})
    if "[裁决A" in text:
        return _fence({"characters": [{"id": "c_main", "canonical": "主角", "aliases": [],
                                       "importance": "protagonist"}]})
    if "[裁决B" in text:
        return _fence({"phases": [{"id": "p1", "name": "崛起", "chapter_start": 1, "chapter_end": 6}],
                       "main": {"id": "main", "name": "主线", "chapter_start": 1, "chapter_end": 6}, "subplots": []})
    if "[裁决C" in text:
        return _fence({"power_system": [], "factions": [], "items_and_cheats": [], "locations": [], "world_rules": []})
    if "[专题] character" in text:
        return _fence({"id": "c_main", "canonical": "主角", "progressions": [{"chapter_start": 1, "chapter_end": 6,
                                                                             "stage": "全程", "change": "起"}],
                       "evidence_chapters": [1], "quotes": [{"text": "林默站在宗门石阶前", "chapter": 1}]})
    return _fence({})


def test_deconstruct_entry_dispatches_story_bible_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``plan``/``submit_run`` 见 ``mode="story_bible"`` 即分派 bible_service；四阶段端到端产出体检卡（§5.1 转交）。"""
    monkeypatch.setattr(gateway, "_real_chat", _transport)
    book = _make_local_novel(tmp_path, 6)
    payload = {"source": "local", "book_id": book["id"], "mode": "story_bible",
               "pause_after_resolve": False, "title": "端到端书"}

    planned = deconstruct_service.plan(tmp_path, payload)
    assert planned["mode"] == "story_bible" and planned["chapters"] == 6
    assert not list((tmp_path / "_deconstruct").glob("*/manifest.json"))  # 不落 classic run 目录

    runner = JobRunner(max_workers=2)
    try:
        submitted = deconstruct_service.submit_run(runner, tmp_path, payload)
        for _ in range(600):
            job = runner.get(submitted["job_id"])
            if job and job.get("status") in ("done", "failed"):
                break
            threading.Event().wait(0.02)
        job = runner.get(submitted["job_id"])
        assert job and job["status"] == "done", job
        result = job["result"]
        assert result["status"] == "ready" and result["phase1"]["ledgers"] == [1, 2, 3, 4, 5, 6]
        scorecard = result["scorecard"]
        assert scorecard["chapter_coverage_ratio"] == 1.0 and scorecard["quote_grounding_ratio"] == 1.0
        assert (bible_synthesize.bible_dir(tmp_path, submitted["book_hash"]) / "quality_scorecard.json").is_file()
    finally:
        runner.shutdown()


# ── 运行期 manifest 刷新（§0.1-C8 / §4.1 / §5.3#2）────────────────────────


def test_manifest_refreshed_per_phase_with_progress_and_fingerprint(tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """四阶段运行 + 每波次持续刷新 manifest（planned→running→awaiting_review→ready）
    + 阶段进度与缓存指纹字段（读面 overview 读的就是该文件，不得滞留 planned）。"""
    book = _make_local_novel(tmp_path, 3)
    payload = {"source": "local", "book_id": book["id"], "mode": "story_bible", "title": "进度书"}
    planned = deconstruct_service.plan(tmp_path, payload)
    book_hash = planned["book_hash"]
    manifest = bible_library.library(tmp_path, book_hash)["manifest"]
    assert manifest["status"] == "planned" and manifest["progress"]["total"] == 3  # 计划态即同形（零进度）
    assert manifest["cache_fingerprint"]["ledger_chapters"] == 0

    written: list[dict[str, Any]] = []
    real = bible_service._manifest_update  # noqa: SLF001 - 观测写点（唯一持有者仍是 bible_service）

    def spy(root: Any, token: str, **fields: Any) -> None:
        written.append(dict(fields))
        real(root, token, **fields)

    monkeypatch.setattr(bible_service, "_manifest_update", spy)
    first = bible_service.run_bible(tmp_path, book_hash, payload={**payload, "pause_after_resolve": True},
                                    chat_fn=_transport)
    assert first["status"] == "awaiting_review"
    manifest = bible_library.library(tmp_path, book_hash)["manifest"]
    assert manifest["status"] == "awaiting_review" and manifest["phase"] == "awaiting_review"  # 不滞留 planned
    phase1_stages = [str(w["progress"]["stage"]) for w in written if "progress" in w]
    assert any(s.startswith("Phase 1 抽取") for s in phase1_stages)  # 每波次刷新（含波末 done==total）……
    assert any(s.endswith("3/3") and s.startswith("Phase 1 抽取") for s in phase1_stages)
    assert manifest["cache_fingerprint"]["ledger_chapters"] == 3 and manifest["cache_fingerprint"]["ledger_digest"]

    second = bible_service.run_bible(tmp_path, book_hash, payload={**payload, "resume": True}, chat_fn=_transport)
    assert second["status"] == "ready"
    manifest = bible_library.library(tmp_path, book_hash)["manifest"]
    assert manifest["status"] == "ready" and manifest["finished_at"]
    assert manifest["progress"]["done"] == manifest["progress"]["total"] == 3
    assert manifest["cache_fingerprint"]["cards"] >= 1 and manifest["cache_fingerprint"]["cards_digest"]
    assert manifest["usage"]["calls"] >= 1 and manifest["usage"]["chars_out"] > 0


def test_canonical_id_override_and_orphan_filtering(tmp_path: Path) -> None:
    """LLM 返回错位 id（如 lin-li）必须被规范 id（c_linli）覆盖，且旧孤儿卡不污染 load_cards。"""
    from musespiral.services.fiction import bible_extract
    from musespiral.services.fiction.bible_synthesize import _synth, load_cards

    bdir = bible_extract.bible_dir(tmp_path, "feed000011112222")
    cdir = bdir / "characters"
    cdir.mkdir(parents=True, exist_ok=True)
    # 模拟历史残留孤儿卡
    (cdir / "c_orphan.yaml").write_text("id: orphan\ncanonical: 废卡\n", encoding="utf-8")
    (cdir / "index.json").write_text(json.dumps({"characters": [{"id": "c_linli"}], "minor": []}), encoding="utf-8")

    def drift_chat(messages, **kwargs):
        return json.dumps({"id": "lin-li", "canonical": "林立", "evidence_chapters": [1]}, ensure_ascii=False)

    card = _synth(
        "character", "c_linli", [{"chapter": 1, "text": "林立出场"}], [],
        chat_fn=drift_chat, stats={"calls": 0, "cache_hits": 0, "failed": 0, "folded": [], "lock": __import__("threading").Lock()},
        base=cdir / "c_linli", extra={"canonical": "林立", "importance": "protagonist"},
    )
    assert card["id"] == "c_linli" and card["axis"] == "character"
    loaded = [c["item_id"] for c in load_cards(tmp_path, "feed000011112222") if c["sub_type"] == "character"]
    assert loaded == ["c_linli"]

    # resolution_map 规范 id（如 c_baifan）优先于字典序更靠前且较旧的同 id 孤儿卡（c_baibufan）
    (bdir / "resolution_map.yaml").write_text(
        yaml.safe_dump({"characters": [{"id": "c_linli", "canonical": "林立", "importance": "protagonist"},
                                       {"id": "c_baifan", "canonical": "白不凡", "importance": "major"}]},
                       allow_unicode=True),
        encoding="utf-8",
    )
    (cdir / "index.json").write_text(
        json.dumps({"characters": [{"id": "c_linli"}, {"id": "c_baifan"}, {"id": "bai_bufan"}], "minor": []}),
        encoding="utf-8",
    )
    stale = cdir / "c_baibufan.yaml"
    canon = cdir / "c_baifan.yaml"
    stale.write_text("id: bai_bufan\ncanonical: 白不凡\n", encoding="utf-8")
    canon.write_text("id: bai_bufan\ncanonical: 白不凡\n", encoding="utf-8")
    os.utime(stale, (1000, 1000))
    os.utime(canon, (2000, 2000))
    baibufan_cards = [c for c in load_cards(tmp_path, "feed000011112222")
                      if c["sub_type"] == "character" and c["item_id"] == "bai_bufan"]
    assert len(baibufan_cards) == 1 and Path(baibufan_cards[0]["path"]).name == "c_baifan.yaml"


def test_plan_quota_breakdown_and_remaining_budget_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """plan() 输出精准 chars_total / cached_chapters / quota_plan，并扣减当日已用预算预警。"""
    from musespiral.infra.ai import budget as ai_budget, usage as ai_usage

    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    book = _make_local_novel(tmp_path, 4)
    ai_usage.append(ts=__import__("datetime").datetime.now().isoformat(timespec="seconds"),
                    task="bible_extract_ledger", profile="cloud", cache_hit=False, chars_in=500, chars_out=500)
    monkeypatch.setattr(ai_budget, "limits_for", lambda task, state=None, is_local=False: {"daily_calls": 1, "daily_out_chars": 100})
    planned = deconstruct_service.plan(tmp_path, {"source": "local", "book_id": book["id"], "mode": "story_bible"})
    assert planned["chars_total"] > 0 and planned["cached_chapters"] == 0
    assert planned["quota_plan"]["phase_breakdown"]["phase1"] >= 1
    assert planned["budget_ok"] is False and "今日已用" in planned["budget_warning"]


def test_plan_preserves_ready_manifest_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """对已完成（ready）设定集再次调用 plan() 只刷新配额预估，不覆写 status/finished_at/usage/progress。"""
    monkeypatch.setattr(gateway, "_real_chat", _transport)
    book = _make_local_novel(tmp_path, 3)
    payload = {"source": "local", "book_id": book["id"], "mode": "story_bible",
               "pause_after_resolve": False, "title": "已完成保留"}
    deconstruct_service.plan(tmp_path, payload)
    runner = JobRunner(max_workers=2)
    try:
        sub = deconstruct_service.submit_run(runner, tmp_path, payload)
        for _ in range(300):
            job = runner.get(sub["job_id"])
            if job and job.get("status") in ("done", "failed"):
                break
            threading.Event().wait(0.02)
        assert runner.get(sub["job_id"])["status"] == "done"
    finally:
        runner.shutdown()

    before = bible_library.library(tmp_path, sub["book_hash"])["manifest"]
    assert before["status"] == "ready" and before.get("finished_at")

    replanned = deconstruct_service.plan(tmp_path, payload)
    after = bible_library.library(tmp_path, sub["book_hash"])["manifest"]
    assert replanned["status"] == "ready"
    assert after["status"] == "ready"
    assert after["finished_at"] == before["finished_at"]
    assert after["usage"] == before["usage"]
    assert after["progress"] == before["progress"]
    assert after["quota_plan"]["phase_breakdown"]["phase1"] == 0


def test_list_bibles_reports_exact_cards_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """list_bibles() 返回精确去重 cards_count：planned=0 卡，ready 与 library totals.cards 一致。"""
    monkeypatch.setattr(gateway, "_real_chat", _transport)
    book_planned = _make_local_novel(tmp_path, 2, name="novel_planned.txt")
    book_ready = _make_local_novel(tmp_path, 3, name="novel_ready.txt")
    p1 = deconstruct_service.plan(tmp_path, {"source": "local", "book_id": book_planned["id"], "mode": "story_bible", "title": "仅计划书"})
    p2_payload = {"source": "local", "book_id": book_ready["id"], "mode": "story_bible", "pause_after_resolve": False, "title": "完成卡数书"}
    p2 = deconstruct_service.plan(tmp_path, p2_payload)
    runner = JobRunner(max_workers=2)
    try:
        sub = deconstruct_service.submit_run(runner, tmp_path, p2_payload)
        for _ in range(300):
            job = runner.get(sub["job_id"])
            if job and job.get("status") in ("done", "failed"):
                break
            threading.Event().wait(0.02)
        assert runner.get(sub["job_id"])["status"] == "done"
    finally:
        runner.shutdown()

    by_hash = {row["book_hash"]: row for row in bible_library.list_bibles(tmp_path)}
    assert by_hash[p1["book_hash"]]["status"] == "planned"
    assert by_hash[p1["book_hash"]]["cards_count"] == 0
    expected_cards = bible_library.library(tmp_path, p2["book_hash"])["totals"]["cards"]
    assert expected_cards > 0
    assert by_hash[p2["book_hash"]]["status"] == "ready"
    assert by_hash[p2["book_hash"]]["cards_count"] == expected_cards
