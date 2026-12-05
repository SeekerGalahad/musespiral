"""章后状态抽取与采纳事务（Tier C 02 §三 / §7.2 #12–16）。

LLM 用 chat_fn 桩（固定 YAML 输出）、工作区 tmp_path 隔离——零出网、零
计费、不触真实 docs/ 与 ~/.musespiral。零源码字符串锚。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from musespiral.core.entities import CardField, EntityCard
from musespiral.core.fiction.extraction import (
    ENTITY_NOT_PRESENT,
    ExtractionSnapshot,
    StateProposal,
    UNANCHORED_QUOTE,
    majority_consensus,
    proposal_key,
    validate_extraction,
)
from musespiral.core.fiction.hooks import HookEvent
from musespiral.core.tree import NodeMeta, ops
from musespiral.services.book import store
from musespiral.services.fiction import extract_service


CHAPTER_TEXT = (
    "<!-- ms:scene s01 pov=lin_wan present=\"lin_wan gu_yan\" -->\n"
    "她掩口咳了半天，帕子上洇出一点黑。顾岩盯着那半块玉佩，手一抖。\n"
    "<!-- /ms:scene -->\n"
)

VALID_YAML = """```yaml
chapter: n000001
chapter_summary: 夜雨里旧病复发，玉佩现世。
entity_changes:
  - {entity: lin_wan, field: status, mode: addition, value: "寒毒发作，开始咳嗽",
     at: n000001/s01, quote: "她掩口咳了半天，帕子上洇出一点黑"}
knowledge_events:
  - {kind: learn, fact: "玉佩是玄铁令的半块", subject: yu_pei, holders: [gu_yan],
     at: n000001/s01, quote: "顾岩盯着那半块玉佩，手一抖"}
timeline:
  - {at: n000001/s01, story_time: "第三日夜"}
```"""


@pytest.fixture()
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    import urllib.request

    def _no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("测试不得出网")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    root = tmp_path / "ws"
    root.mkdir()
    store.create_book(root, "demo", "演示书")
    node = store.create_node(root, "demo", None, NodeMeta(id="", title="第一章"))
    store.save_node(root, "demo", node["node_id"], CHAPTER_TEXT, store.load_node(root, "demo", node["node_id"]).sha256)
    codex_service_save(root, "lin_wan", "character", "林晚")
    codex_service_save(root, "gu_yan", "character", "顾岩")
    codex_service_save(root, "yu_pei", "object", "半块玉佩")
    return root


def codex_service_save(root: Path, eid: str, ctype: str, name: str) -> None:
    from musespiral.services.fiction import codex_service

    codex_service.save_card(
        root,
        "demo",
        EntityCard(
            id=eid,
            type=ctype,
            name=name,
            fields={"status": CardField(type="text", ai="always", value="初值")},
        ),
    )


# ── #12 / #13：确定性校验 ─────────────────────────────────────────────────


def _snapshot(root: Path, node_id: str) -> ExtractionSnapshot:
    from musespiral.services.fiction.codex_service import load_cards, mentions_for_node

    cards = load_cards(root, "demo")
    return ExtractionSnapshot(
        node=node_id,
        present=frozenset({"lin_wan", "gu_yan"}),
        mentioned=frozenset(mentions_for_node(root, "demo", node_id)),
        entity_ids=frozenset(c.id for c in cards),
        scene_refs=frozenset({f"{node_id}/s01"}),
        known_hooks=frozenset(),
        field_values={c.id: {"status": "初值"} for c in cards},
        current_values={c.id: {"status": "初值"} for c in cards},
    )


def test_unanchored_quote_dropped(ws: Path) -> None:
    node_id = _first_node(ws)
    raw = {
        "entity_changes": [
            {"entity": "lin_wan", "field": "status", "mode": "addition", "value": "咳血",
             "at": f"{node_id}/s01", "quote": "这句根本不在正文里出现过"}
        ]
    }
    proposals, issues = validate_extraction(raw, CHAPTER_TEXT, _snapshot(ws, node_id))
    assert proposals == []
    assert any(i["code"] == UNANCHORED_QUOTE for i in issues)


def test_absent_entity_dropped(ws: Path) -> None:
    node_id = _first_node(ws)
    raw = {
        "entity_changes": [
            {"entity": "gu_yan", "field": "status", "mode": "addition", "value": "握紧玉佩",
             "at": f"{node_id}/s01", "quote": "顾岩盯着那半块玉佩，手一抖"}
        ]
    }
    # gu_yan 在 present 集合里 → 不丢；换成未出场实体 → 丢
    proposals, _ = validate_extraction(raw, CHAPTER_TEXT, _snapshot(ws, node_id))
    assert len(proposals) == 1
    raw2 = {
        "entity_changes": [
            {"entity": "yu_pei", "field": "status", "mode": "addition", "value": "发烫",
             "at": f"{node_id}/s01", "quote": "她掩口咳了半天，帕子上洇出一点黑"}
        ]
    }
    # yu_pei 虽被别名命中，但在「在场 + 命中集合」之外的场景口径下未出场 → 丢弃
    import dataclasses

    snap = dataclasses.replace(_snapshot(ws, node_id), mentioned=frozenset())
    proposals2, issues2 = validate_extraction(raw2, CHAPTER_TEXT, snap)
    assert proposals2 == []
    assert any(i["code"] == ENTITY_NOT_PRESENT for i in issues2)


def test_replace_conflict_flagged_not_dropped(ws: Path) -> None:
    node_id = _first_node(ws)
    snap = _snapshot(ws, node_id)
    import dataclasses

    seen = dict(snap.field_values["lin_wan"])
    seen["status"] = "抽取时的旧值"
    snap = dataclasses.replace(snap, field_values={**snap.field_values, "lin_wan": seen})
    raw = {
        "entity_changes": [
            {"entity": "lin_wan", "field": "status", "mode": "replace", "value": "新值",
             "at": f"{node_id}/s01", "quote": "她掩口咳了半天，帕子上洇出一点黑"}
        ]
    }
    proposals, _ = validate_extraction(raw, CHAPTER_TEXT, snap)
    assert len(proposals) == 1 and proposals[0].conflict is True  # 红标、默认不勾选


# ── 抽取 job（chat_fn 桩）────────────────────────────────────────────────


def _chat_stub(text: str):
    """chat_fn 是传输层桩：约定返回纯字符串（网关负责包成 {text, …}）。"""

    def _fn(_messages, **_kwargs):
        return text

    return _fn


def _first_node(ws: Path) -> str:
    view = store.load_book(ws, "demo")
    return next(m.id for m in ops.flatten(view.doc) if m.kind == "chapter")


def test_extract_now_writes_patches_and_summary(ws: Path) -> None:
    node_id = _first_node(ws)
    before = store.load_node(ws, "demo", node_id).sha256
    out = extract_service.extract_chapter_now(ws, "demo", node_id, chat_fn=_chat_stub(VALID_YAML))
    assert out["proposals"] == 3 and out["samples"] == 1 and out["summary"] is True
    assert out["body_sha256"] == before  # 正文零触碰
    patch_file = ws / "demo.book" / out["patch_file"]
    assert patch_file.is_file()
    data = json.loads(patch_file.read_text(encoding="utf-8"))
    kinds = sorted({p["kind"] for p in data["proposals"]})
    assert kinds == ["entity_change", "knowledge_event", "timeline"]
    assert (ws / "demo.book" / "state" / "summaries" / f"{node_id}.md").is_file()
    # 提案状态全部 pending、带 base_state_hash 与 text_hash（双陈旧检查的输入）
    assert all(p["status"] == "pending" and p["base_state_hash"] and p["source"]["text_hash"] for p in data["proposals"])


def test_extract_unparseable_output_raises_job_failure(ws: Path) -> None:
    from musespiral.jobs.runner import JobFailure

    node_id = _first_node(ws)
    with pytest.raises(JobFailure) as e:
        extract_service.extract_chapter_now(ws, "demo", node_id, chat_fn=_chat_stub("这不是 YAML ::: {{"))
    assert "raw_output" in (e.value.result or {})


# ── #14：双陈旧检查（改正文 → stale，零覆盖）────────────────────────────


def test_adopt_returns_stale_and_zero_writes_when_source_changed(ws: Path) -> None:
    node_id = _first_node(ws)
    extract_service.extract_chapter_now(ws, "demo", node_id, chat_fn=_chat_stub(VALID_YAML))
    proposals = extract_service.list_patches(ws, "demo", node_id=node_id)
    card_before = (ws / "demo.book" / "codex" / "character" / "lin_wan.md").read_text(encoding="utf-8")
    # 修改来源章节正文
    nv = store.load_node(ws, "demo", node_id)
    store.save_node(ws, "demo", node_id, nv.text + "\n作者补了一段。", nv.sha256)
    out = extract_service.adopt_patch(ws, "demo", [p.id for p in proposals])
    assert out["adopted"] == [] and len(out["stale"]) == len(proposals)
    assert (ws / "demo.book" / "codex" / "character" / "lin_wan.md").read_text(encoding="utf-8") == card_before
    assert extract_service.list_patches(ws, "demo", node_id=node_id, status="stale")


def test_adopt_returns_stale_when_state_hash_drifted(ws: Path) -> None:
    node_id = _first_node(ws)
    extract_service.extract_chapter_now(ws, "demo", node_id, chat_fn=_chat_stub(VALID_YAML))
    proposals = extract_service.list_patches(ws, "demo", node_id=node_id)
    codex_service_save(ws, "lin_wan", "character", "林晚")  # 卡修订号 +1 → state_hash 变
    out = extract_service.adopt_patch(ws, "demo", [p.id for p in proposals])
    assert out["adopted"] == [] and len(out["stale"]) == len(proposals)


# ── #15：采纳事务（卡字段 + progression + 快照池 + 回滚）────────────────


def test_adopt_entity_change_updates_card_and_progression(ws: Path) -> None:
    node_id = _first_node(ws)
    extract_service.extract_chapter_now(ws, "demo", node_id, chat_fn=_chat_stub(VALID_YAML))
    entity_proposals = extract_service.list_patches(ws, "demo", node_id=node_id, status="pending")
    target = next(p for p in entity_proposals if p.kind == "entity_change")
    pool = ws / "demo.book" / "state" / "snapshots" / "codex" / "lin_wan"
    pool_before = len(list(pool.iterdir())) if pool.is_dir() else 0
    out = extract_service.adopt_patch(ws, "demo", [target.id])
    assert out["adopted"] == [target.id] and out["stale"] == []
    # 卡修订号 +1、快照池多一份、progression 追加、提案 applied
    from musespiral.services.fiction.codex_service import load_cards
    from musespiral.core.entities.progressions import fold_fields

    card = next(c for c in load_cards(ws, "demo") if c.id == "lin_wan")
    assert card.revision == 2
    assert len(list(pool.iterdir())) == pool_before + 1
    assert len(card.progressions) == 1
    values, _ = fold_fields(card, (99, 0))
    assert "寒毒发作，开始咳嗽" in values["status"]
    assert extract_service.list_patches(ws, "demo", node_id=node_id, status="applied")[0].id == target.id


def test_adopt_knowledge_hook_timeline(ws: Path) -> None:
    node_id = _first_node(ws)
    hooks_service_save_plant(ws)
    yaml_text = VALID_YAML.replace(
        'chapter: n000001',
        'chapter: n000001\nhook_events:\n  - {hook: h001, action: advance, at: n000001/s01, quote: "顾岩盯着那半块玉佩，手一抖"}',
    )
    extract_service.extract_chapter_now(ws, "demo", node_id, chat_fn=_chat_stub(yaml_text))
    all_ids = [p.id for p in extract_service.list_patches(ws, "demo", node_id=node_id, status="pending")]
    out = extract_service.adopt_patch(ws, "demo", all_ids)
    assert sorted(out["adopted"]) == sorted(all_ids)
    # 知识账本：事实声明 + learn 事件（holder=gu_yan）
    rows = [json.loads(x) for x in (ws / "demo.book" / "state" / "knowledge.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    assert any(r.get("kind") == "fact" for r in rows)
    assert any(r.get("kind") == "learn" and r.get("holder") == "gu_yan" for r in rows)
    # 伏笔事件追加（宿主态由事件推导 → 既有伏笔 advance）
    hooks = json.loads((ws / "demo.book" / "state" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    h001 = next(h for h in hooks if h["id"] == "h001")
    assert any(e["action"] == "advance" and e.get("by") == "llm" for e in h001["events"])
    # 时间线
    tl = [json.loads(x) for x in (ws / "demo.book" / "state" / "timeline.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    assert tl and tl[0]["story_time"] == "第三日夜"


def hooks_service_save_plant(ws: Path) -> None:
    from musespiral.services.fiction import hooks_service

    hooks_service.save_hook(ws, "demo", {"id": "h001", "title": "半块玉佩"})


def test_new_entity_and_new_hook_adopt(ws: Path) -> None:
    node_id = _first_node(ws)
    yaml_text = """```yaml
chapter: n000001
entity_changes: []
new_entities:
  - {type: character, id: lao_zhou, name: 更夫老周, aliases: [老周], identity: "江宁城夜巡更夫"}
knowledge_events: []
hook_events:
  - {new: true, title: 湿脚印与干衣摆, priority: 2, action: plant, at: n000001/s01, quote: "她掩口咳了半天，帕子上洇出一点黑"}
timeline: []
```"""
    extract_service.extract_chapter_now(ws, "demo", node_id, chat_fn=_chat_stub(yaml_text))
    ids = [p.id for p in extract_service.list_patches(ws, "demo", node_id=node_id, status="pending")]
    out = extract_service.adopt_patch(ws, "demo", ids)
    assert len(out["adopted"]) == 2
    from musespiral.services.fiction.codex_service import load_cards

    card = next(c for c in load_cards(ws, "demo") if c.id == "lao_zhou")
    assert card.include == "detect" and card.fields["identity"].value  # 新卡默认 detect
    hooks = json.loads((ws / "demo.book" / "state" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert any(h["title"] == "湿脚印与干衣摆" and h["status"] == "open" for h in hooks)


def test_adopt_rollback_restores_bytes_and_marks_superseded(ws: Path) -> None:
    node_id = _first_node(ws)
    extract_service.extract_chapter_now(ws, "demo", node_id, chat_fn=_chat_stub(VALID_YAML))
    proposals = extract_service.list_patches(ws, "demo", node_id=node_id, status="pending")
    card_path = ws / "demo.book" / "codex" / "character" / "lin_wan.md"
    before = card_path.read_text(encoding="utf-8")
    knowledge_path = ws / "demo.book" / "state" / "knowledge.jsonl"
    assert not knowledge_path.exists()
    # 探针在第二条提案应用后抛异常 → 整个事务回退
    seen: list[str] = []

    def _probe(p: StateProposal) -> None:
        seen.append(p.id)
        if len(seen) >= 2:
            raise RuntimeError("注入的落盘失败")

    order = sorted(proposals, key=lambda p: (p.kind, p.id))
    with pytest.raises(RuntimeError):
        extract_service.adopt_patch(ws, "demo", [p.id for p in order], after_each=_probe)
    # 卡片内容与采纳前逐字节一致；中途产生的账本文件回退删除（原先不存在）
    assert card_path.read_text(encoding="utf-8") == before
    assert not knowledge_path.exists()
    # 回滚不删行：已标记条目 → superseded（留痕），失败条目保持 pending
    statuses = {p.id: p.status for p in extract_service.list_patches(ws, "demo")}
    superseded = [pid for pid, s in statuses.items() if s == "superseded"]
    assert set(superseded) == set(seen)
    assert any(s == "pending" for s in statuses.values())


# ── #16：严格模式多数一致 ─────────────────────────────────────────────────


def test_majority_consensus_filters_outliers() -> None:
    from musespiral.core.fiction.extraction import ProposalSource

    def _real(value: str, pid: str, mode: str = "addition") -> StateProposal:
        return StateProposal(
            id=pid,
            kind="entity_change",
            node="n000001",
            cursor=(0, 0),
            source=ProposalSource(scene="n000001/s01", start=0, end=1, quote="q", text_hash="h"),
            payload={"entity": "lin_wan", "field": "status", "mode": mode, "value": value},
            base_state_hash="sha256:x",
        )

    s1 = [_real("寒毒发作", "p1"), _real("咳血", "p2")]
    s2 = [_real("寒毒发作", "p3"), _real("咳血", "p4")]
    s3 = [_real("寒毒发作", "p5"), _real("离谱孤立值", "p6")]
    kept = majority_consensus([s1, s2, s3], min_votes=2, total=3)
    values = sorted(p.payload["value"] for p in kept)
    assert values == ["咳血", "寒毒发作"]  # 1 次离群不入提案
    conf = {p.payload["value"]: p.confidence for p in kept}
    assert conf["寒毒发作"] == pytest.approx(1.0)  # 3/3 采样一致
    assert conf["咳血"] == pytest.approx(2 / 3, abs=1e-3)  # 2/3
    assert proposal_key(kept[0]) == proposal_key(_real("寒毒发作", "pz"))


def test_discard_marks_rejected_only(ws: Path) -> None:
    node_id = _first_node(ws)
    extract_service.extract_chapter_now(ws, "demo", node_id, chat_fn=_chat_stub(VALID_YAML))
    card_before = (ws / "demo.book" / "codex" / "character" / "lin_wan.md").read_text(encoding="utf-8")
    ids = [p.id for p in extract_service.list_patches(ws, "demo", node_id=node_id, status="pending")]
    out = extract_service.discard_patch(ws, "demo", ids)
    assert out["rejected"] == ids
    assert extract_service.list_patches(ws, "demo", node_id=node_id, status="rejected")
    assert (ws / "demo.book" / "codex" / "character" / "lin_wan.md").read_text(encoding="utf-8") == card_before
