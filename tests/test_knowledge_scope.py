"""知识作用域（Tier C 02 §7.2 验收 #4、#5）+ 装配期可见性过滤（§2.6）。

纯函数行为断言，零源码字符串锚；零出网。
"""
from __future__ import annotations

from musespiral.core.entities import (
    UNDEFINED,
    Fact,
    KnowledgeEvent,
    actionable_known,
    fold,
    known_by,
    reader_knows,
)
from musespiral.core.fiction.context_layers import DROP, KEEP, KEEP_WITH_BAN, visibility_filter

# ── 夹具：三档四态 ────────────────────────────────────────────────────────

FACT_CANON = Fact(
    id="f_jade", subject="林晚", predicate="持有", value="半块玉佩",
    scope="canon", holder=None, effective_from=(0, 1),
)
FACT_SECRET = Fact(  # 顾岩的私有认知：林晚是林家之女
    id="f_lineage", subject="林晚", predicate="身世", value="林家之女",
    scope="character", holder="gu_yan", effective_from=(0, 1),
)
FACT_SPOILER = Fact(  # 作者层：结局剧透
    id="f_ending", subject="林晚", predicate="结局", value="远走塞北",
    scope="author", holder=None, effective_from=(0, 0),
)
FACTS = (FACT_CANON, FACT_SECRET, FACT_SPOILER)


def _ev(eid: str, kind: str, fact_id: str, holder: str | None, at: tuple[int, int]) -> KnowledgeEvent:
    return KnowledgeEvent(
        id=eid, kind=kind, fact_id=fact_id, holder=holder, at=at,
        scene_ref="", quote="", text_hash="", created_by="author",
    )


# ── #4 游标折叠 + false_belief ─────────────────────────────────────────────

def test_fold_excludes_facts_revealed_after_the_cursor() -> None:
    late = Fact(id="f_late", subject="x", predicate="p", value="v", scope="character",
                holder="lin_wan", effective_from=(12, 1))
    events = [_ev("e1", "learn", "f_late", "lin_wan", (12, 1))]
    view = fold(events, (5, 2), [late])
    assert "f_late" not in actionable_known(view, "lin_wan", (5, 2))["actionable"]
    # 同一日志在 (12,1) 处就包含它
    later = fold(events, (12, 1), [late])
    assert "f_late" in actionable_known(later, "lin_wan", (12, 1))["actionable"]


def test_false_belief_lands_in_must_stay_wrong_not_actionable() -> None:
    fact = Fact(id="f_murder", subject="顾岩", predicate="凶手是", value="林晚",
                scope="character", holder="gu_yan", effective_from=(0, 0))
    events = [_ev("e1", "belief_change", "f_murder", "gu_yan", (3, 0))]
    judged = actionable_known(fold(events, (5, 0), [fact]), "gu_yan", (5, 0))
    assert judged["must_stay_wrong"] == ["f_murder"]
    assert judged["actionable"] == []
    assert judged["probe_only"] == []


# ── #5 未定义 ≠ 不知道 ────────────────────────────────────────────────────

def test_unrecorded_fact_is_undefined_and_not_unknown() -> None:
    view = fold([], (5, 0), [FACT_SECRET])
    assert view.state_of("f_lineage", "lin_wan") == UNDEFINED
    # 「未记录」不算进任何一档——既不可行动，也不是「明确不知道」
    judged = actionable_known(view, "lin_wan", (5, 0))
    assert judged == {"actionable": [], "probe_only": [], "must_stay_wrong": []}


def test_other_characters_private_knowledge_is_not_actionable() -> None:
    events = [_ev("e1", "learn", "f_lineage", "gu_yan", (1, 0))]
    view = fold(events, (5, 0), [FACT_SECRET])
    assert actionable_known(view, "gu_yan", (5, 0))["actionable"] == ["f_lineage"]
    # 对林晚而言，顾岩的私有认知视同秘密
    assert actionable_known(view, "lin_wan", (5, 0))["actionable"] == []


def test_author_scope_is_never_actionable() -> None:
    events = [_ev("e1", "reveal", "f_ending", None, (0, 0))]
    view = fold(events, (9, 0), [FACT_SPOILER])
    for holder in ("lin_wan", "gu_yan", None):
        assert "f_ending" not in actionable_known(view, holder, (9, 0))["actionable"]
    assert known_by(view, "f_ending", (9, 0)) == frozenset()


# ── known_by / reader_knows ───────────────────────────────────────────────

def test_known_by_lists_only_holders_who_learned_it() -> None:
    events = [_ev("e1", "learn", "f_lineage", "gu_yan", (2, 0))]
    view = fold(events, (5, 0), [FACT_SECRET])
    assert known_by(view, "f_lineage", (5, 0)) == frozenset({"gu_yan"})


def test_reader_knows_only_canon_stated_by_narrator() -> None:
    events = [
        _ev("e1", "reveal", "f_jade", None, (0, 1)),     # 叙述者直接写出
        _ev("e2", "learn", "f_lineage", "gu_yan", (1, 0)),  # 角色私有认知
    ]
    view = fold(events, (5, 0), FACTS)
    assert reader_knows(view, (5, 0)) == frozenset({"f_jade"})


# ── §2.6 可见性过滤（装配期执行）────────────────────────────────────────

def _view_with_all() -> object:
    events = [
        _ev("e1", "reveal", "f_jade", None, (0, 1)),
        _ev("e2", "learn", "f_lineage", "gu_yan", (1, 0)),
        _ev("e3", "belief_change", "f_belief", "lin_wan", (2, 0)),
    ]
    belief = Fact(id="f_belief", subject="顾岩", predicate="是", value="内奸",
                  scope="character", holder="lin_wan", effective_from=(0, 0))
    return fold(events, (5, 0), [*FACTS, belief])


def test_visibility_filter_strict_mode() -> None:
    view = _view_with_all()
    judge = visibility_filter("lin_wan", view, ["lin_wan", "gu_yan"])  # type: ignore[arg-type]
    facts = {f.id: f for f in view.facts.values()}  # type: ignore[attr-defined]
    assert judge(facts["f_jade"]) == KEEP           # canon：叙述者需要客观连续性
    assert judge(facts["f_lineage"]) == DROP        # 他人的私有认知
    assert judge(facts["f_belief"]) == KEEP_WITH_BAN  # 自己的错误信念：进但带禁令
    assert judge(facts["f_ending"]) == DROP         # author 档


def test_visibility_filter_annotated_mode_keeps_others_secrets_with_ban() -> None:
    view = _view_with_all()
    judge = visibility_filter("lin_wan", view, ["lin_wan", "gu_yan"], mode="annotated")  # type: ignore[arg-type]
    facts = {f.id: f for f in view.facts.values()}  # type: ignore[attr-defined]
    assert judge(facts["f_lineage"]) == KEEP_WITH_BAN


def test_visibility_filter_without_holder_does_no_knowledge_filtering() -> None:
    """场景未设视角 → 不做知识过滤（验收 #22 的装配面；界面须显示「未设防」）。"""
    view = _view_with_all()
    judge = visibility_filter(None, view, ["lin_wan"])  # type: ignore[arg-type]
    for fact in view.facts.values():  # type: ignore[attr-defined]
        assert judge(fact) == KEEP


def test_visibility_filter_keeps_only_present_cards() -> None:
    from musespiral.core.entities import EntityCard

    judge = visibility_filter("lin_wan", fold([], (0, 0)), ["lin_wan", "gu_yan"])
    assert judge(EntityCard(id="gu_yan", type="character", name="顾岩")) == KEEP
    assert judge(EntityCard(id="old_wang", type="character", name="老王")) == DROP
