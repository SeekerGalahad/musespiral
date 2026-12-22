"""SB-M3 逆向设定集服务/动作面专项测试（正典=《musespiral-百万级长篇逆向设定集详细设计-2026-12-12》§3.2.3/§4.2/§5.2）。

覆盖：`GET /api/deconstruct/bible` 四段只读读面（六栏索引 / 体检卡 / 消歧表原文 / 单卡 YAML /
`PlotMatrixInput` 同构矩阵）；`POST resolve` 人工校正落盘（`.bak.<ts>` 备份）+ `resume` 续跑
（Phase 2 零重跑、人工修正不被 LLM 覆盖）；`POST adopt` 勾选幂等入 `#material`；两 POST 的 confirm
闸门；`/run` 深度模式来源转发；读面纯读（零写零 LLM）。HTTP 真服务面与 MCP 只读面见
``tests/test_story_bible_mcp.py``。

隔离（判例纪律）：`MUSESPIRAL_HOME` 与工作区全在 tmp_path；LLM 一律传输层/`chat_fn` 桩、零出网零计费；
运行：``export no_proxy=127.0.0.1,localhost NO_PROXY=127.0.0.1,localhost`` 后
``.venv/bin/python -m pytest tests/test_story_bible_api.py``。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from musespiral.services import search_service
from musespiral.services.fiction import (
    bible_library,
    bible_resolve,
    bible_service,
    bible_synthesize,
    deconstruct_service,
)
from musespiral.studio import bible_actions, deconstruct_actions
from musespiral.studio.security import _HttpError, _StudioContext

BOOK_HASH = "a1b2c3d4e5f60718"


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """usage/预算/素材库/集合全落 tmp；根目录即 tmp_path（零污染真实 ~/.musespiral）。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(search_service, "on_material_added", lambda _mid: None)
    return tmp_path


def _fence(obj: Any) -> str:
    return "```json\n" + json.dumps(obj, ensure_ascii=False) + "\n```"


def _ledgers(n: int) -> list[dict[str, Any]]:
    """n 章最小合法账本（人物信号 + 世界观 + 伏笔 + 技法齐备，章号连续）。"""
    return [{"chapter": i, "events": [{"text": f"事件{i}", "thread": "主线"}],
             "character_signals": [{"name": "主角", "chapter": i, "text": f"第{i}章外貌", "quote": f"台词{i}"}],
             "world_lore": [{"term": "灵根", "category": "power_system", "text": "修炼体系"}],
             "hooks": [{"summary": "玉玺", "action": "plant"}],
             "craft_elements": [{"kind": "爽点", "text": "打脸"}]} for i in range(1, n + 1)]


def _resolution() -> dict[str, Any]:
    return {"characters": [{"id": "c_main", "canonical": "主角", "aliases": ["马甲"], "importance": "protagonist"}],
            "phases": [{"id": "p1", "name": "崛起", "chapter_start": 1, "chapter_end": 6}],
            "main": {"id": "main", "name": "主线", "chapter_start": 1, "chapter_end": 6},
            "subplots": [{"id": "sp1", "name": "支线甲", "chapters": [2, 5]}]}


def _pipeline_stub() -> Any:
    """四阶段传输层桩：按提示词标记回吐账本 / 三段裁决 / 设定卡（零出网零计费）。"""
    def chat(messages: list[dict[str, str]], **_kw: Any) -> str:
        text = messages[0]["content"]
        if "账本抽取器" in text:
            ids = [int(x.split(" 章")[0]) for x in text.split("=== 第 ")[1:]]
            return _fence({"chapters": [{**_ledgers(1)[0], "chapter": i} for i in ids]})
        if "[裁决A" in text:
            return _fence({"characters": [{"id": "c_main", "canonical": "主角", "aliases": ["马甲"],
                                           "importance": "protagonist"}]})
        if "[裁决B" in text:
            return _fence({"phases": [{"id": "p1", "name": "崛起", "chapter_start": 1, "chapter_end": 6}],
                           "main": {"id": "main", "name": "主线", "chapter_start": 1, "chapter_end": 6},
                           "subplots": [{"id": "sp1", "name": "支线甲", "chapters": [2, 5]}]})
        if "[裁决C" in text:
            return _fence({"power_system": [{"id": "power_system", "canonical": "灵根"}], "factions": [],
                           "items_and_cheats": [], "locations": [], "world_rules": []})
        if "[专题] character" in text:
            return _fence({"id": "c_main", "canonical": "主角", "role": "主角", "quotes": [{"text": "主角说台词1", "chapter": 1}],
                           "progressions": [{"chapter_start": 1, "chapter_end": 6, "stage": "崛起", "change": "起"}],
                           "relations": [{"target_name": "苏婉", "trajectory": "盟友"}], "evidence_chapters": [1, 6]})
        if "[专题] plotline" in text:
            # 不返回 id/name/kind——由 L2 注入（item_id + extra.kind），主线/支线分栏据此判定
            return _fence({"summary": "脉络梗概", "evidence_chapters": [1, 6]})
        if "[专题] world_lore" in text:
            return _fence({"id": "power_system", "category": "power_system", "canonical": "灵根", "summary": "修炼体系",
                           "evidence_chapters": [1]})
        if "[专题] hook_ledger" in text:
            return _fence({"id": "hooks_ledger", "summary": "玉玺", "chain": [{"chapter": 1, "action": "plant", "note": "埋"}],
                           "closed": False, "evidence_chapters": [1]})
        if "[专题] craft_element" in text:
            return _fence({"id": "craft_elements", "kind": "爽点", "formula": "先抑后扬", "evidence_chapters": [1]})
        return _fence({})
    return chat


@pytest.fixture()
def bible(tmp_path: Path) -> dict[str, Any]:
    """真实落盘的设定集：Phase 1 账本 + Phase 2 消歧表 + Phase 3 卡 + Phase 4 体检卡 + manifest。"""
    texts = {i: f"第{i}章 主角说台词{i}。" for i in range(1, 7)}
    out = bible_service.run_bible(tmp_path, BOOK_HASH, payload={"pause_after_resolve": False},
                                  chapters=sorted(texts.items()), chat_fn=_pipeline_stub())
    manifest = {"schema_version": 1, "mode": "story_bible", "book_hash": BOOK_HASH, "status": "awaiting_review",
                "label": "测试长篇", "source": {"kind": "local", "book_id": "abcdef123456", "label": "测试长篇"},
                "chapters_total": 6, "planned_calls": 6, "pause_after_resolve": True,
                "chapter_start": None, "chapter_end": None}
    bible_service._write_json(bible_service._manifest_path(tmp_path, BOOK_HASH), manifest)
    return {"root": tmp_path, "ledgers": _ledgers(6), "resolution": bible_resolve.load_resolution(tmp_path, BOOK_HASH),
            "scorecard": out["scorecard"], "status": out["status"]}


def _ctx(root: Path) -> _StudioContext:
    return _StudioContext(root=root)


def _q(**kw: str) -> dict[str, list[str]]:
    return {k: [v] for k, v in kw.items()}


def _get(bible: dict[str, Any], **kw: str) -> dict[str, Any]:
    return bible_actions.bible_payload(_ctx(bible["root"]), _q(**kw))


def _bible_path(root: Path, *parts: str) -> Path:
    from musespiral.services.fiction.bible_extract import bible_dir

    return bible_dir(root, BOOK_HASH).joinpath(*parts)


def _edited_map(bible: dict[str, Any], aliases: list[str]) -> str:
    """人工校正版消歧表全文（基于 Phase 2 产出改写别名，模拟前端编辑框提交）。"""
    resolution = bible_resolve.load_resolution(bible["root"], BOOK_HASH) or _resolution()
    resolution = {**resolution, "characters": [
        {"id": "c_main", "canonical": "主角", "aliases": aliases, "importance": "protagonist"}]}
    return yaml.safe_dump(resolution, allow_unicode=True, sort_keys=False)


# ── ① GET 读面：六栏 / 体检卡 / 消歧表 / 单卡 / 矩阵 ───────────────────────


def test_overview_six_columns_manifest_and_scorecard(bible: dict[str, Any]) -> None:
    out = _get(bible, book_hash=BOOK_HASH)
    assert out["ok"] and out["book_title"] == "测试长篇" and out["status"] == "awaiting_review"
    assert [c["id"] for c in out["columns"]] == ["characters", "main", "subplots", "world", "hooks", "craft"]
    counts = {c["id"]: len(c["items"]) for c in out["columns"]}
    # 1 人物 + 主线/支线各 1 + 5 世界观分类 + 伏笔 + 技法 = 10 张卡（Phase 3 逐轴落卡）
    assert counts == {"characters": 1, "main": 1, "subplots": 1, "world": 5, "hooks": 1, "craft": 1}
    subplot = out["columns"][2]["items"][0]
    assert subplot["label"] == "支线甲" and subplot["sub_type"] == "plotline"
    assert out["totals"]["cards"] == 10 and out["totals"]["unmatched"] == 0
    char = out["columns"][0]["items"][0]
    assert char["label"] == "主角" and char["evidence_chapters"] == [1, 6] and char["path"].startswith("characters/")
    assert "yaml" not in char  # 索引行不带正文（长篇设定集正文单读）
    assert out["scorecard"]["chapter_coverage_ratio"] == 1.0 and out["scorecard"]["pass_coverage"] is True


def test_overview_of_unknown_book_is_honest_empty_state(tmp_path: Path) -> None:
    out = bible_actions.bible_payload(_ctx(tmp_path), _q(book_hash=BOOK_HASH))
    assert out["status"] == "missing" and out["book_title"] == "" and out["scorecard"] is None
    assert len(out["columns"]) == 6 and out["totals"]["cards"] == 0


def test_get_rejects_bad_book_hash_shape(bible: dict[str, Any]) -> None:
    for bad in ({}, {"book_hash": "../../etc"}, {"book_hash": "a1b2c3d4e5f6071"},
                {"book_hash": "a1b2c3d4e5f60718x"}):
        with pytest.raises(_HttpError) as exc:
            _get(bible, **bad)
        assert exc.value.code == 400
    with pytest.raises(_HttpError):
        _get(bible, book_hash=BOOK_HASH, section="nope")
    # 大写 hex 归一为小写后正常读（盘上目录名恒小写；不因大小写差异给 404）
    assert _get(bible, book_hash=BOOK_HASH.upper())["status"] == "awaiting_review"


def test_card_and_resolution_sections(bible: dict[str, Any]) -> None:
    card = _get(bible, book_hash=BOOK_HASH, section="card", sub_type="character", item_id="c_main")
    assert card["card"]["canonical"] == "主角" and "canonical: 主角" in card["yaml"]
    with pytest.raises(_HttpError) as exc:
        _get(bible, book_hash=BOOK_HASH, section="card", sub_type="character", item_id="nobody")
    assert exc.value.code == 404
    res = _get(bible, book_hash=BOOK_HASH, section="resolution")
    assert res["exists"] is True and yaml.safe_load(res["yaml"])["characters"][0]["id"] == "c_main"


def test_matrix_section_is_plot_matrix_input_shaped(bible: dict[str, Any]) -> None:
    out = _get(bible, book_hash=BOOK_HASH, section="matrix", lens="hooks")
    assert out["axis"] == "hooks"
    assert {"nodes", "codexCards", "cards", "hooks", "appearances", "gapThreshold", "currentChapter"} <= set(out)
    node_ids = {ch["id"] for vol in out["nodes"] for ch in vol["children"]}
    assert node_ids == {f"ch{i}" for i in range(1, 7)}  # 1..6 全章入树（卷标题取大阶段名）
    assert out["nodes"][0]["title"] == "崛起"
    assert out["hooks"] and out["appearances"]
    assert all(a["nodeId"] in node_ids for a in out["appearances"])
    assert _get(bible, book_hash=BOOK_HASH, section="matrix", lens="bogus")["axis"] == "characters"
    assert _get(bible, book_hash=BOOK_HASH, section="matrix")["currentChapter"] == 6


# ── ② POST resolve：confirm 闸 + 备份落盘 + resume 续跑 ─────────────────────


def test_resolve_requires_confirm_and_zero_write(bible: dict[str, Any]) -> None:
    before = _bible_path(bible["root"], "resolution_map.yaml").read_bytes()
    with pytest.raises(_HttpError) as exc:
        bible_actions._action_bible_resolve(_ctx(bible["root"]),
                                            {"book_hash": BOOK_HASH, "yaml": "characters: []"})
    assert exc.value.code == 400
    assert _bible_path(bible["root"], "resolution_map.yaml").read_bytes() == before
    assert not list(_bible_path(bible["root"]).glob("resolution_map.yaml.bak.*"))


def test_resolve_saves_edited_yaml_with_backup(bible: dict[str, Any]) -> None:
    edited = _edited_map(bible, ["马甲", "真名"])
    out = bible_actions._action_bible_resolve(_ctx(bible["root"]),
                                              {"confirm": True, "book_hash": BOOK_HASH, "yaml": edited})
    assert out["saved"]["backup"] and Path(out["saved"]["backup"]).is_file()
    on_disk = _bible_path(bible["root"], "resolution_map.yaml").read_text(encoding="utf-8")
    assert on_disk == edited  # 逐字节写人工文本（不重排、不丢注释）
    assert yaml.safe_load(on_disk)["characters"][0]["aliases"] == ["马甲", "真名"]


def test_resolve_rejects_broken_yaml_zero_write(bible: dict[str, Any]) -> None:
    before = _bible_path(bible["root"], "resolution_map.yaml").read_bytes()
    for bad in ("characters: [", "not-a-mapping"):
        with pytest.raises(_HttpError) as exc:
            bible_actions._action_bible_resolve(_ctx(bible["root"]),
                                                {"confirm": True, "book_hash": BOOK_HASH, "yaml": bad})
        assert exc.value.code == 400
    assert _bible_path(bible["root"], "resolution_map.yaml").read_bytes() == before


def test_resolve_needs_yaml_or_resume(bible: dict[str, Any]) -> None:
    with pytest.raises(_HttpError) as exc:
        bible_actions._action_bible_resolve(_ctx(bible["root"]), {"confirm": True, "book_hash": BOOK_HASH})
    assert exc.value.code == 400


def test_resolve_resume_submits_job_from_manifest(bible: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _StubRunner:
        def submit(self, kind: str, params: dict[str, Any], fn: Any) -> str:
            seen.update({"kind": kind, "params": params})
            return "job-bible-1"

    monkeypatch.setattr(bible_actions, "_runner", lambda: _StubRunner())
    monkeypatch.setattr(deconstruct_service, "_local_meta", lambda _bid: {"path": "/tmp/x.txt", "title": "测试长篇"})
    out = bible_actions._action_bible_resolve(_ctx(bible["root"]),
                                              {"confirm": True, "book_hash": BOOK_HASH, "resume": True})
    assert out["resume"] is True and out["job_id"] == "job-bible-1"
    assert seen["kind"] == "fiction_story_bible"  # 深度模式 job kind（SB-M0 注册）


def test_resume_payload_rebuilds_source_and_range(bible: dict[str, Any]) -> None:
    manifest = bible_library.library(bible["root"], BOOK_HASH)["manifest"]
    payload = bible_actions._resume_payload({**manifest, "chapter_start": 3, "chapter_end": 6})
    assert payload == {"mode": "story_bible", "resume": True, "pause_after_resolve": False, "title": "测试长篇",
                       "source": "local", "book_id": "abcdef123456", "chapter_start": 3, "chapter_end": 6}


def test_run_bible_resume_reuses_manual_map_and_skips_phase2(bible: dict[str, Any],
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    """检查点续跑：Phase 2 零重跑（零 LLM 重裁决），人工校对过的消歧表逐字节不变（设计 §3.2.3）。"""
    bible_resolve.save_resolution(bible["root"], BOOK_HASH, _edited_map(bible, ["马甲", "人工加的别名"]))
    before = _bible_path(bible["root"], "resolution_map.yaml").read_bytes()

    def _phase2_bomb(*_a: Any, **_kw: Any) -> dict[str, Any]:
        raise AssertionError("resume 续跑不得重跑 Phase 2（会覆盖人工消歧表）")

    monkeypatch.setattr(bible_service, "run_phase2", _phase2_bomb)
    out = bible_service.run_bible(bible["root"], BOOK_HASH, payload={"resume": True, "pause_after_resolve": True},
                                  chapters=[(i, f"第{i}章 主角说台词{i}。") for i in range(1, 7)],
                                  chat_fn=_pipeline_stub())
    assert out["status"] == "ready" and out["phase2"]["reused"] is True
    assert _bible_path(bible["root"], "resolution_map.yaml").read_bytes() == before


# ── ③ POST adopt：勾选幂等入素材库 ──────────────────────────────────────────


def test_adopt_requires_confirm_and_keeps_materials_untouched(bible: dict[str, Any]) -> None:
    materials = bible["root"] / "home" / "materials" / "materials.jsonl"
    with pytest.raises(_HttpError) as exc:
        bible_actions._action_bible_adopt(_ctx(bible["root"]), {"book_hash": BOOK_HASH})
    assert exc.value.code == 400
    assert not materials.exists()


def test_adopt_selection_rows_collection_and_idempotence(bible: dict[str, Any]) -> None:
    picked = {"confirm": True, "book_hash": BOOK_HASH,
              "items": [{"sub_type": "character", "item_id": "c_main"}, {"sub_type": "hook_ledger", "item_id": "hooks_ledger"}]}
    first = bible_actions._action_bible_adopt(_ctx(bible["root"]), picked)
    assert first["adopted"] == 2 and first["cards_total"] == 10
    rows = [json.loads(ln) for ln in (bible["root"] / "home" / "materials" / "materials.jsonl").read_text().splitlines()]
    assert {r["payload"]["meta"]["sub_type"] for r in rows} == {"character", "hook_ledger"}
    assert all(r["origin"]["uri"].startswith(f"bible://{BOOK_HASH}/") for r in rows)
    second = bible_actions._action_bible_adopt(_ctx(bible["root"]), picked)
    assert second["material_ids"] == first["material_ids"]  # 幂等 URI → 零重复行
    lines = (bible["root"] / "home" / "materials" / "materials.jsonl").read_text().strip().splitlines()
    assert len(lines) == 2


# ── ④ /run 深度模式来源转发（复用 plan/run，设计 §5.2）─────────────────────


def test_run_endpoint_forwards_story_bible_source(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict[str, Any] = {}

    def _submit(runner: Any, root: Any, payload: dict[str, Any]) -> dict[str, Any]:
        seen.update(payload)
        return {"job_id": "job-x", "book_hash": BOOK_HASH}

    monkeypatch.setattr(deconstruct_actions.deconstruct_service, "submit_run", _submit)
    out = deconstruct_actions._action_deconstruct_run(_ctx(tmp_path), {
        "confirm": True, "mode": "story_bible", "source": "local", "book_id": "abcdef123456",
        "chapter_start": 1, "chapter_end": 60, "pause_after_resolve": True})
    assert out == {"ok": True, "run_id": "", "job_id": "job-x", "book_hash": BOOK_HASH}
    assert seen["mode"] == "story_bible" and seen["book_id"] == "abcdef123456" and seen["chapter_end"] == 60
    assert "run_id" not in seen  # 深度模式无 run 目录

    with pytest.raises(_HttpError) as exc:  # 经典模式仍强制 run_id
        deconstruct_actions._action_deconstruct_run(_ctx(tmp_path), {"confirm": True, "mode": "classic"})
    assert exc.value.code == 400


# ── ⑤ 读面纯读（零写零 LLM：同输入两次逐字节相等）────────────────────────


def test_bible_library_is_pure_read(bible: dict[str, Any]) -> None:
    """读面稳定：同输入两次调用逐字节相等，且不改动设定集目录。"""
    def digest() -> str:
        engine = hashlib.sha256()
        for path in sorted(p for p in _bible_path(bible["root"]).rglob("*") if p.is_file()):
            engine.update(path.name.encode("utf-8"))
            engine.update(path.read_bytes())
        return engine.hexdigest()

    before = digest()
    first = json.dumps(bible_library.library(bible["root"], BOOK_HASH), ensure_ascii=False, sort_keys=True)
    second = json.dumps(bible_library.library(bible["root"], BOOK_HASH), ensure_ascii=False, sort_keys=True)
    assert first == second and digest() == before
    assert bible_library.card(bible["root"], BOOK_HASH, "character", "nobody") is None
