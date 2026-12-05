"""台词归属三层与切分（Tier C C5，TierC-03 §4.2）。

覆盖 03 §5.2 验收 #10（显式/双人轮替/三人 unknown + LLM 0 调用）、#11（LLM
只送 unknown 与低置信行 / 别名外 → unknown / evidence 非子串丢弃）、#12（人工
指认永不被覆盖）、#13（split_for_tts 长段切分 + 跨段对白合并）。零出网、零计费。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from musespiral.core.entities import EntityCard
from musespiral.core.fiction.speaker import split_lines
from musespiral.core.tts.script import split_for_tts
from musespiral.core.tree import NodeMeta
from musespiral.services.book import store
from musespiral.services.fiction import codex_service, speaker_service
from musespiral.studio.security import _StudioContext


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _StudioContext:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    return _StudioContext(root=tmp_path)


def _card(slug: str, cid: str, name: str, gender: str, imp: int = 3) -> EntityCard:
    return EntityCard(id=cid, type="character", name=name, importance=imp, extra={"gender": gender})


def _book(ctx: _StudioContext, slug: str, text: str) -> str:
    store.create_book(ctx.root, slug, "演示书")
    node = store.create_node(ctx.root, slug, None, NodeMeta(id="", title="第一章"))
    node_id = node["node_id"]
    base = store.load_node(ctx.root, slug, node_id).sha256
    store.save_node(ctx.root, slug, node_id, text, base)
    codex_service.save_card(ctx.root, slug, _card(slug, "lin_wan", "林晚", "female", 5))
    codex_service.save_card(ctx.root, slug, _card(slug, "chen_mo", "陈默", "male", 3))
    codex_service.save_card(ctx.root, slug, _card(slug, "wang_xi", "王喜", "male", 2))
    return node_id


TWO_PERSON = (
    '<!-- ms:scene s01 pov=lin_wan present="lin_wan chen_mo" -->\n'
    "林晚道：\u201c你来了。\u201d\n"
    "\u201c嗯。\u201d\n"
    "<!-- /ms:scene -->\n"
)

THREE_PERSON = (
    '<!-- ms:scene s01 pov=lin_wan present="lin_wan chen_mo wang_xi" -->\n'
    "\u201c第三句。\u201d\n"
    "\u201c第四句。\u201d\n"
    "<!-- /ms:scene -->\n"
)


def _dialogue_rows(ctx: _StudioContext, slug: str) -> list[dict]:
    return [r for r in speaker_service.load_script(ctx.root, slug) if r["kind"] == "dialogue"]


EXPLICIT_ONLY = (
    '<!-- ms:scene s01 pov=lin_wan present="lin_wan chen_mo" -->\n'
    "林晚道：\u201c你来了。\u201d\n"
    "\u201c我也来了。\u201d陈默道。\n"
    "<!-- /ms:scene -->\n"
)


def test_explicit_only_chapter_makes_zero_llm_calls(ctx: _StudioContext) -> None:
    """#10：全显式行确定性解析，LLM 桩调用数为 0。"""
    node_id = _book(ctx, "demo", EXPLICIT_ONLY)
    calls: list[int] = []

    def _chat(*_a, **_k):
        calls.append(1)
        return "[]"

    out = speaker_service.resolve_speakers_now(ctx.root, "demo", node_id, chat_fn=_chat)
    dialog = _dialogue_rows(ctx, "demo")
    assert all(r["speaker_source"] == "explicit" for r in dialog)
    assert dialog[0]["speaker"] == "lin_wan" and dialog[1]["speaker"] == "chen_mo"
    assert calls == [] and out["llm_calls"] == 0  # 全确定性 → 零 LLM


def test_two_person_clueless_alternates(ctx: _StudioContext) -> None:
    """#10：双人场无线索对白按轮替（低置信 → 归入待 LLM 行）。"""
    node_id = _book(ctx, "demo", TWO_PERSON)
    out = speaker_service.build_script(ctx.root, "demo", node_id)
    dialog = _dialogue_rows(ctx, "demo")
    assert dialog[0]["speaker_source"] == "explicit" and dialog[0]["speaker"] == "lin_wan"
    assert dialog[1]["speaker_source"] == "alternated" and dialog[1]["speaker"] == "chen_mo"
    assert out["pending"] == 1  # 轮替是低置信 → 待 LLM 复核


def test_three_person_clueless_is_unknown(ctx: _StudioContext) -> None:
    """#10：三人以上场无线索 → unknown。"""
    node_id = _book(ctx, "demo", THREE_PERSON)
    speaker_service.build_script(ctx.root, "demo", node_id)
    dialog = _dialogue_rows(ctx, "demo")
    assert dialog and all(r["speaker_source"] == "unknown" for r in dialog)


def test_llm_receives_only_pending_and_validates(ctx: _StudioContext) -> None:
    """#11：请求体只含 pending 行；别名外 → unknown；evidence 非子串 → 丢弃。"""
    node_id = _book(ctx, "demo", THREE_PERSON)
    speaker_service.build_script(ctx.root, "demo", node_id)
    dialog = _dialogue_rows(ctx, "demo")
    lid1, lid2 = dialog[0]["line_id"], dialog[1]["line_id"]
    captured: list[str] = []

    def _chat(messages, **_k):
        captured.append(messages[0]["content"])
        return json.dumps([
            {"line_id": lid1, "speaker": "lin_wan", "confidence": "high", "evidence": "第三句"},
            {"line_id": lid2, "speaker": "ghost", "confidence": "high", "evidence": "第四句"},
        ])

    out = speaker_service.resolve_speakers_now(ctx.root, "demo", node_id, chat_fn=_chat)
    prompt = captured[0]
    assert "第三句" in prompt and "第四句" in prompt
    rows = {r["line_id"]: r for r in speaker_service.load_script(ctx.root, "demo")}
    assert rows[lid1]["speaker"] == "lin_wan" and rows[lid1]["speaker_source"] == "llm"
    assert rows[lid2]["speaker_source"] == "unknown"  # 别名表外 → 保持未定
    assert out["resolved"] == 1

    # evidence 非子串 → 丢弃
    speaker_service.build_script(ctx.root, "demo", node_id)
    dialog = _dialogue_rows(ctx, "demo")
    lid = dialog[0]["line_id"]

    def _bad_evidence(messages, **_k):
        return json.dumps([{"line_id": lid, "speaker": "lin_wan", "confidence": "high", "evidence": "不在正文里的话"}])

    out2 = speaker_service.resolve_speakers_now(ctx.root, "demo", node_id, chat_fn=_bad_evidence)
    assert out2["resolved"] == 0


def test_human_assignment_never_overwritten(ctx: _StudioContext) -> None:
    """#12：人工指认后重跑归属 → 该行保持 speaker_source: human。"""
    node_id = _book(ctx, "demo", THREE_PERSON)
    speaker_service.build_script(ctx.root, "demo", node_id)
    lid = _dialogue_rows(ctx, "demo")[0]["line_id"]
    speaker_service.save_lines(ctx.root, "demo", [{"line_id": lid, "speaker": "lin_wan"}])

    def _chat(messages, **_k):
        return json.dumps([{"line_id": lid, "speaker": "chen_mo", "confidence": "high", "evidence": "第三句"}])

    speaker_service.resolve_speakers_now(ctx.root, "demo", node_id, chat_fn=_chat)
    after = {r["line_id"]: r for r in speaker_service.load_script(ctx.root, "demo")}
    assert after[lid]["speaker_source"] == "human" and after[lid]["speaker"] == "lin_wan"


def test_split_for_tts_long_paragraph_and_multibyte_safe() -> None:
    """#13：5,000+ 字节中文长段按句切开、每片 ≤ 上限、无多字节字符被截断。"""
    para = "这是一句中文测试。" * 400  # 10,800 字节
    parts = split_for_tts(para)
    assert len(parts) > 1
    for p in parts:
        assert len(p.encode("utf-8")) <= 1000
        p.encode("utf-8").decode("utf-8")  # 不抛 → 未切断多字节字符
    assert "".join(parts) == para.strip()


def test_split_lines_merges_cross_paragraph_dialogue() -> None:
    """#13：段首有开引号而段尾无闭引号 → 跨段对白合并为一条。"""
    text = "他说：\u201c这是第一段\n继续第二段。\u201d然后沉默。\n"
    lines = split_lines(text)
    dialogue = [l for l in lines if l.kind == "dialogue"]
    assert len(dialogue) == 1
    assert "这是第一段" in dialogue[0].text and "继续第二段" in dialogue[0].text
