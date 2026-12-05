"""POV 防火墙 · 确定性审计与 LLM 二遍（Tier C 02 §五 / §7.2 #20–22）。

LLM 二遍用 chat_fn 桩、工作区 tmp_path 隔离、语义召回显式 unavailable——
零出网、零计费、不触真实 docs/ 与 ~/.musespiral。零源码字符串锚。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from musespiral.core.entities import EntityCard
from musespiral.core.entities.model import CardField as CF
from musespiral.core.entities.knowledge import Fact, KnowledgeEvent, KnowledgeView, fold
from musespiral.core.fiction import pov as pov_core
from musespiral.core.fiction.context_layers import KEEP, visibility_filter
from musespiral.core.fiction.extraction import ProposalSource, StateProposal
from musespiral.core.tree import NodeMeta
from musespiral.services.book import store
from musespiral.services.fiction import pov_service


# ── 夹具 ──────────────────────────────────────────────────────────────────


def _scene_node(root: Path, slug: str, title: str, body: str) -> str:
    node = store.create_node(root, slug, None, NodeMeta(id="", title=title))
    store.save_node(root, slug, node["node_id"], body, store.load_node(root, slug, node["node_id"]).sha256)
    return node["node_id"]


def _make_book(root: Path, slug: str = "demo") -> None:
    store.create_book(root, slug, "演示书")


def _cards(root: Path):
    from musespiral.services.fiction.codex_service import save_card

    save_card(root, "demo", EntityCard(id="lin_wan", type="character", name="林晚", aliases=["晚娘"],
                                       extra={"pov_ok": True},
                                       fields={"identity": CF(type="line", value="江宁织造之女")}))
    save_card(root, "demo", EntityCard(id="gu_yan", type="character", name="顾岩", aliases=["岩哥"],
                                       extra={"pov_ok": True},
                                       fields={"identity": CF(type="line", value="旧识")}))


# ── 纯函数层：A 组信号 ────────────────────────────────────────────────────

_NAMES = {"lin_wan": ("林晚",), "gu_yan": ("顾岩",), "lao_wang": ("老王",)}


def test_a1_inner_thought_hit_and_pov_self_zero() -> None:
    lines = "顾岩觉得这局输了。\n林晚收起袖中的匕首。"
    hits = pov_core.deterministic_audit(lines, pov="lin_wan", present=("lin_wan", "gu_yan"),
                                        names=_NAMES, cursor=(3, 0))
    a1 = [h for h in hits if h.code == "A1"]
    assert len(a1) == 1
    assert a1[0].line == 1 and a1[0].holder == "顾岩"
    # 同一句在 POV=顾岩 的场景 → 零命中（自己的内心合法）
    hits2 = pov_core.deterministic_audit(lines, pov="gu_yan", present=("lin_wan", "gu_yan"),
                                         names=_NAMES, cursor=(3, 0))
    assert all(h.code != "A1" for h in hits2)


def test_a2_a3_a4_a5_c1_signals() -> None:
    lines = "老王听见门外脚步。\n我提起灯。顾岩居然先到了。"
    hits = pov_core.deterministic_audit(lines, pov="lin_wan", present=("lin_wan",),
                                        names=_NAMES, cursor=(3, 0))
    codes = [h.code for h in hits]
    assert "A2" in codes and "A4" in codes and "A5" in codes
    # 多重内心：两个角色的内心归属 → A3 场景级
    two = "顾岩觉得不妥。\n老王心中一凛。"
    hits2 = pov_core.deterministic_audit(two, pov="lin_wan", present=("lin_wan",),
                                         names=_NAMES, cursor=(3, 0))
    assert any(h.code == "A3" for h in hits2)
    # 对话内的「我」不算（引号内排除）
    dialogue = '林晚说：「我知道了。」'
    hits3 = pov_core.deterministic_audit(dialogue, pov="lin_wan", present=("lin_wan",),
                                         names=_NAMES, cursor=(3, 0))
    assert all(h.code != "A4" for h in hits3)
    # 镜头越界粗筛：不在场角色 + 独处信号
    alone = "老王独自在城门后把剑擦了又擦。"
    hits4 = pov_core.deterministic_audit(alone, pov="lin_wan", present=("lin_wan",),
                                         names=_NAMES, cursor=(3, 0))
    assert any(h.code == "C1" and h.needs_llm for h in hits4)


def test_pov_instruction_and_pov_ok() -> None:
    assert "只写" in pov_core.pov_instruction("林晚") and "内心" in pov_core.pov_instruction("林晚")
    assert pov_core.pov_ok_of({"pov_ok": True}, "character") is True
    assert pov_core.pov_ok_of({"pov_ok": True}, "location") is False
    assert pov_core.pov_ok_of({}, "character") is False


# ── B 组：以账本为唯一数据面 ──────────────────────────────────────────────


def _fact(value: str, *, predicate: str = "", holder: str | None = None):
    return Fact(id="f_" + value, subject="yu_pei", predicate=predicate, value=value,
                scope="character" if holder else "canon", holder=holder,
                effective_from=(0, 0))


def test_b1_acquisition_after_scene() -> None:
    # 顾岩在第 6 章才习得「玄铁令」；第 1 章的场景已在表现 → B1
    fact = _fact("玄铁令", holder="gu_yan")
    events = [KnowledgeEvent(id="e1", kind="learn", fact_id=fact.id, holder="gu_yan",
                             at=(5, 0), scene_ref="n000006/s01", quote="", text_hash="", created_by="author")]
    view = fold(events, (0, 0), [fact])
    acquired = {"f_玄铁令": {"gu_yan": (5, 0)}}
    hits = pov_core.deterministic_audit(
        "顾岩把玩着玄铁令，若有所思。", pov="lin_wan", present=("lin_wan", "gu_yan"),
        names=_NAMES, cursor=(0, 0), view=view, acquired=acquired,
    )
    assert [h.code for h in hits] == ["B1"]
    # 同一事实，场景在习得之后 → 不判
    hits2 = pov_core.deterministic_audit(
        "顾岩把玩着玄铁令，若有所思。", pov="lin_wan", present=("lin_wan", "gu_yan"),
        names=_NAMES, cursor=(5, 0), view=fold(events, (5, 0), [fact]), acquired=acquired,
    )
    assert hits2 == []


def test_b2_false_belief_written_correctly() -> None:
    fact = _fact("父亲是漕帮首领", holder="lin_wan")
    events = [KnowledgeEvent(id="e2", kind="belief_change", fact_id=fact.id, holder="lin_wan",
                             at=(0, 0), scene_ref="n000001/s01", quote="", text_hash="", created_by="author")]
    view = fold(events, (2, 0), [fact])
    hits = pov_core.deterministic_audit(
        "她终于确认：父亲是漕帮首领。", pov="lin_wan", present=("lin_wan",),
        names=_NAMES, cursor=(2, 0), view=view, acquired={},
    )
    assert [h.code for h in hits] == ["B2"]


def test_unrecorded_fact_produces_nothing() -> None:
    # 账本里没有的事实：不判（未定义 ≠ 不知道）
    hits = pov_core.deterministic_audit(
        "顾岩低声念出玄铁令三个字。", pov="lin_wan", present=("lin_wan", "gu_yan"),
        names=_NAMES, cursor=(0, 0), view=KnowledgeView(), acquired={},
    )
    assert all(h.code not in ("B1", "B2", "B3") for h in hits)
    # 有事实声明但无任何持有人的认知记录 → 同样不判
    fact = _fact("玄铁令")
    view = fold([], (0, 0), [fact])
    hits2 = pov_core.deterministic_audit(
        "顾岩低声念出玄铁令三个字。", pov="lin_wan", present=("lin_wan", "gu_yan"),
        names=_NAMES, cursor=(0, 0), view=view, acquired={},
    )
    assert hits2 == []


def test_b3_undisclosed_name() -> None:
    fact = _fact("听雨楼", predicate="name", holder="gu_yan")
    events = [KnowledgeEvent(id="e3", kind="learn", fact_id=fact.id, holder="gu_yan",
                             at=(4, 0), scene_ref="n000005/s01", quote="", text_hash="", created_by="author")]
    view = fold(events, (0, 0), [fact])
    hits = pov_core.deterministic_audit(
        "顾岩随口提起听雨楼的旧事。", pov="lin_wan", present=("lin_wan", "gu_yan"),
        names=_NAMES, cursor=(0, 0), view=view, acquired={"f_听雨楼": {"gu_yan": (4, 0)}},
    )
    assert [h.code for h in hits] == ["B3"]


# ── 服务层：audit_node（#20 / #22）────────────────────────────────────────


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    root = tmp_path / "ws"
    root.mkdir()
    _make_book(root)
    _cards(root)
    from musespiral.studio.security import _StudioContext

    return _StudioContext(root=root)


def test_audit_node_a1_with_line_number(ctx: Path) -> None:
    body = (
        "<!-- ms:scene s01 pov=lin_wan present=\"lin_wan gu_yan\" -->\n"
        "雨夜的江宁城门早已下钥。\n"
        "顾岩觉得这局输了。\n"
        "<!-- /ms:scene -->\n"
    )
    node_id = _scene_node(ctx.root, "demo", "第一章", body)
    out = pov_service.audit_node(ctx.root, "demo", node_id)
    a1 = [a for a in out["annotations"] if a["code"] == "A1"]
    assert len(a1) == 1
    assert a1[0]["line"] == 3  # 场景正文第 2 行 → 节点行号 3（围栏在第 1 行）
    assert a1[0]["role"] == "pov_auditor" and a1[0]["source"] == "deterministic"
    assert out["scenes"][0]["flag"] == "ok"
    assert out["ledger_coverage"]["facts"] == 0  # 账本未养出来，如实显示 0


def test_audit_scene_bad_pov(ctx: Path) -> None:
    body = "<!-- ms:scene s01 pov=jiangning_inn -->\n城门下钥。\n<!-- /ms:scene -->\n"
    from musespiral.services.fiction.codex_service import save_card

    save_card(ctx.root, "demo", EntityCard(id="jiangning_inn", type="location", name="江宁城门"))
    node_id = _scene_node(ctx.root, "demo", "第一章", body)
    out = pov_service.audit_node(ctx.root, "demo", node_id)
    assert any(a["code"] == pov_core.SCENE_BAD_POV and a["severity"] == "error" for a in out["annotations"])


def test_missing_pov_flag_and_assembly_unfiltered(ctx: Path) -> None:
    # #22：场景未设 POV → MISSING_POV（未设防）且装配不做知识过滤
    body = "<!-- ms:scene s01 present=\"lin_wan gu_yan\" -->\n城门下钥。\n<!-- /ms:scene -->\n"
    node_id = _scene_node(ctx.root, "demo", "第一章", body)
    # 账本里放一条 gu_yan 的私有事实
    fs = ctx.root / "demo.book"
    (fs / "state").mkdir(exist_ok=True)
    rows = [
        {"kind": "fact", "fact": {"id": "f_secret", "subject": "gu_yan", "predicate": "", "value": "袖中藏有密信",
                                  "scope": "character", "holder": "gu_yan", "effective_from": [0, 0]}},
    ]
    (fs / "state" / "knowledge.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    out = pov_service.audit_node(ctx.root, "demo", node_id)
    assert out["scenes"][0]["unprotected"] is True
    assert any(a["code"] == pov_core.MISSING_POV for a in out["annotations"])
    # 装配不做知识过滤：秘密不隔离（count=0）
    from musespiral.services.fiction.context_service import SceneRequest, assemble_context

    bundle = assemble_context(ctx.root, SceneRequest(slug="demo", node_id=node_id), available=False)
    assert bundle["manifest"]["excluded_secrets"]["count"] == 0


def test_visibility_filter_scopes(ctx: Path) -> None:
    fact = Fact(id="f1", subject="yu_pei", predicate="", value="玄铁令", scope="character",
                holder="gu_yan", effective_from=(0, 0))
    events = [KnowledgeEvent(id="e", kind="learn", fact_id="f1", holder="gu_yan",
                             at=(0, 0), scene_ref="n000001/s01", quote="", text_hash="", created_by="author")]
    view = fold(events, (0, 0), [fact])
    judge = visibility_filter("lin_wan", view, ("lin_wan",))
    assert judge(fact) == "drop"  # 他人私有认知不进上下文
    judge_pov = visibility_filter("gu_yan", view, ("gu_yan",))
    assert judge_pov(fact) == KEEP
    judge_none = visibility_filter(None, view, ())
    assert judge_none(fact) == KEEP  # 未设防：不做知识过滤


# ── LLM 二遍（chat_fn 桩；锚不上即丢）────────────────────────────────────


def test_audit_llm_second_pass_anchors(ctx: Path) -> None:
    body = (
        "<!-- ms:scene s01 pov=lin_wan present=\"lin_wan gu_yan\" -->\n"
        "雨夜的江宁城门早已下钥。\n"
        "「这话什么意思？」林晚问。\n"
        "<!-- /ms:scene -->\n"
    )
    node_id = _scene_node(ctx.root, "demo", "第一章", body)

    def chat_fn(_messages, **_kwargs) -> str:
        return """```yaml
findings:
  - {code: D, line: 3, snippet: "这话什么意思", comment: "无归属台词按读者惯例归给视角，合理", severity: warning}
  - {code: C2, line: 9, snippet: "不存在的原句", comment: "锚不上应被丢弃", severity: error}
  - {code: B4, line: 99, snippet: "雨夜", comment: "行号越界应被丢弃", severity: error}
```"""

    out = pov_service.audit_llm_now(ctx.root, "demo", node_id, chat_fn=chat_fn)
    assert len(out["annotations"]) == 1
    assert out["annotations"][0]["code"] == "D" and out["annotations"][0]["source"] == "llm"
    assert out["dropped_unanchored"] == 2  # 锚不上 / 行号越界即丢


def test_submit_pov_audit_job(ctx: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from musespiral.studio import fiction_actions

    body = "<!-- ms:scene s01 pov=lin_wan -->\n城门下钥。\n<!-- /ms:scene -->\n"
    node_id = _scene_node(ctx.root, "demo", "第一章", body)
    submitted: dict[str, object] = {}

    class _Runner:
        def submit(self, kind, params, fn):
            submitted["kind"] = kind
            submitted["params"] = params
            return "job_1"

    monkeypatch.setattr(fiction_actions, "_runner", lambda: _Runner())
    out = fiction_actions._action_pov_audit_llm(
        ctx, {"confirm": True, "slug": "demo", "node_id": node_id}
    )
    assert out["ok"] is True and out["job_id"] == "job_1"
    assert submitted["kind"] == "fiction_pov_audit"
    # 漏 confirm → 400
    from musespiral.studio.security import _HttpError

    with pytest.raises(_HttpError) as e:
        fiction_actions._action_pov_audit_llm(ctx, {"slug": "demo", "node_id": node_id})
    assert e.value.code == 400


def test_proposal_source_shape() -> None:
    # ProposalSource / StateProposal 的 round-trip（patches 落盘形状的锁）
    src = ProposalSource(scene="n000001/s01", start=3, end=9, quote="雨夜", text_hash="abc")
    p = StateProposal(id="p_x", kind="timeline", node="n000001", cursor=(0, 0),
                      source=src, payload={"story_time": "第三日夜"}, base_state_hash="s")
    row = p.to_dict()
    assert row["source"]["quote"] == "雨夜" and row["cursor"] == "0/0"
    p2 = StateProposal.from_dict(row)
    assert p2.source == src and p2.status == "pending"
