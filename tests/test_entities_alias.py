"""实体卡模型 / 别名命中 / Progressions（Tier C 02 §7.2 验收 #1、#2、#3、#6）。

纯函数行为断言，零源码字符串锚（test_anchor_budget 新文件零锚门）；零出网。
"""
from __future__ import annotations

from musespiral.core.entities import (
    AMBIGUOUS_ALIAS,
    ENTITY_TYPES,
    AliasIndex,
    CardField,
    EntityCard,
    Progression,
    card_from_yaml,
    card_to_yaml,
    dump_card,
    fold_fields,
    load_card,
    parse_cursor,
    scan,
)
from musespiral.core.entities.progressions import ORPHAN_PROGRESSION

# ── 夹具 ──────────────────────────────────────────────────────────────────

QINGLIAN_CHARACTER = EntityCard(
    id="qinglian_ren",
    type="character",
    name="青莲道人",
    aliases=("青莲",),
)
QINGLIAN_SWORD = EntityCard(
    id="qinglian_jian",
    type="object",
    name="青莲剑",
    aliases=("青莲",),
)


# ── #1 歧义别名：未配 exclusions → AMBIGUOUS_ALIAS；配置后只命中物品 ──────

def test_ambiguous_alias_is_flagged_without_exclusions() -> None:
    index = AliasIndex.build([QINGLIAN_CHARACTER, QINGLIAN_SWORD])
    assert index.ambiguous == ("青莲",)
    result = scan(index, "他使出青莲剑法")
    assert result.ambiguous == ("青莲",)  # 未配 exclusions → AMBIGUOUS_ALIAS
    # 歧义的「青莲」本身不归任何一方（要求作者拆别名），不被武断归给某张卡。
    # 「青莲剑法」里命中的是物品卡**自己无歧义的** name「青莲剑」（最长匹配）——
    # 那不是歧义别名的归属。
    assert all(s.alias != "青莲" for s in result.spans)


def test_exclusions_resolve_ambiguity_to_the_object() -> None:
    character = EntityCard(
        id="qinglian_ren", type="character", name="青莲道人", aliases=("青莲",), exclusions=("青莲剑法",)
    )
    index = AliasIndex.build([character, QINGLIAN_SWORD])
    assert index.ambiguous == ("青莲",)  # 表层面仍是歧义别名
    result = scan(index, "他使出青莲剑法")
    assert result.ambiguous == ()
    assert result.mentions == {"qinglian_jian": 1}


# ── #2 最长匹配（无空格中文）与拉丁名大小写 ────────────────────────────────

def test_longest_match_in_unspaced_chinese() -> None:
    card = EntityCard(id="lin_wan", type="character", name="林晚", aliases=("林家丫头", "丫头"))
    index = AliasIndex.build([card])
    result = scan(index, "那林家丫头笑了笑")
    # 「林家丫头」整段只记一次命中（最长者优先，不被「丫头」重复计数）
    assert result.mentions == {"lin_wan": 1}
    assert [(s.start, s.end, s.alias) for s in result.spans] == [(1, 4, "林家丫头")]


def test_latin_name_is_case_sensitive_when_configured() -> None:
    will = EntityCard(id="will", type="character", name="Will", case_sensitive=True)
    index = AliasIndex.build([will])
    assert scan(index, "will does it").mentions == {}
    assert scan(index, "Will does it").mentions == {"will": 1}


def test_latin_name_word_boundary() -> None:
    will = EntityCard(id="will", type="character", name="Will")
    index = AliasIndex.build([will])
    # 拉丁别名须两侧都不是词字符：willing / Willpower 都不算
    assert scan(index, "willing Willpower").mentions == {}


# ── #3 确定性 ──────────────────────────────────────────────────────────────

def test_scan_is_deterministic() -> None:
    cards = [QINGLIAN_SWORD, EntityCard(id="a1", type="character", name="顾岩", aliases=("老顾",))]
    text = "顾岩把青莲剑递给老顾。青莲剑法，老顾认得。"
    index = AliasIndex.build(cards)
    first = scan(index, text)
    second = scan(index, text)
    assert first.mentions == second.mentions
    assert first.spans == second.spans
    assert first == second


# ── 模型：卡片 round-trip、字段级可见性、notes ────────────────────────────

def _sample_card() -> EntityCard:
    return EntityCard(
        id="lin_wan",
        type="character",
        name="林晚",
        aliases=("晚娘",),
        include="detect",
        importance=3,
        notes="第三卷才揭露身世",
        fields={
            "identity": CardField(type="line", ai="always", value="江宁织造之女，十九岁"),
            "gender": CardField(type="enum", ai="always", value="female", values=("female", "male", "other")),
            "draft_ideas": CardField(type="text", ai="never", value="给她安排一场雪夜戏"),
            "faction": CardField(type="ref", ai="always", value="han_yi_men"),
        },
        progressions=(
            Progression(at="4/1", scene="n000005/s02", field="status", mode="replace", value="左肩中箭"),
        ),
        revision=7,
        body="外柔内韧。",
    )


def test_card_text_round_trip_preserves_everything() -> None:
    card = _sample_card()
    again = load_card(dump_card(card))
    assert again == card


def test_card_rejects_bad_shapes() -> None:
    for bad in (
        {"id": "Bad-Id", "type": "character"},
        {"id": "ok_id", "type": "spaceship"},
        {"id": "ok_id", "type": "character", "importance": 9},
        {"id": "ok_id", "type": "character", "fields": {"x": {"type": "enum"}}},
    ):
        try:
            card_from_yaml(bad)
        except ValueError:
            continue
        raise AssertionError(f"应当拒绝: {bad}")


def test_entity_types_are_the_fixed_seven() -> None:
    assert ENTITY_TYPES == (
        "character", "location", "object", "faction", "lore", "subplot", "other",
    )


# ── #6 Progressions：时间维折叠 ───────────────────────────────────────────

def _status_card() -> EntityCard:
    return EntityCard(
        id="lin_wan",
        type="character",
        name="林晚",
        fields={"status": CardField(type="text", value="左肩有伤，未愈")},
        progressions=(
            Progression(at="4/1", scene="n000005/s02", field="status", mode="replace", value="左肩中箭，伤未愈"),
            Progression(at="11/0", scene="n000012/s01", field="status", mode="addition", value="开始咳嗽，寒毒发作。"),
        ),
    )


def test_progressions_fold_differently_per_chapter() -> None:
    card = _status_card()
    ch5, warn5 = fold_fields(card, (4, 1))
    ch13, warn13 = fold_fields(card, (13, 0))
    assert ch5["status"] == "左肩中箭，伤未愈"
    assert ch13["status"] == "左肩中箭，伤未愈开始咳嗽，寒毒发作。"
    assert ch5["status"] != ch13["status"]
    assert warn5 == [] and warn13 == []


def test_progression_before_its_cursor_is_invisible() -> None:
    values, _ = fold_fields(_status_card(), (4, 0))
    assert values["status"] == "左肩有伤，未愈"


def test_orphan_progression_is_flagged_not_guessed() -> None:
    card = _status_card()
    # 只有第一条 progression 的场景还在；第二条（n000012/s01）引用的场景已删
    values, warnings = fold_fields(card, (13, 0), scene_exists={"n000005/s02": True})
    assert warnings == [ORPHAN_PROGRESSION]
    # 孤儿那一条不生效、也不猜位置：第 13 章的 status 只含第一条 replace
    assert values["status"] == "左肩中箭，伤未愈"


def test_progression_with_unparseable_cursor_is_skipped() -> None:
    card = EntityCard(
        id="x", type="character", name="X",
        fields={"status": CardField(type="text", value="初值")},
        progressions=(Progression(at="bad", scene="n000001/s01", field="status", mode="replace", value="坏游标"),),
    )
    values, warnings = fold_fields(card, (99, 0))
    assert values["status"] == "初值"
    assert warnings == []  # 游标无法解析 → 直接不参与（不产生孤儿告警）


def test_parse_cursor_rejects_malformed() -> None:
    assert parse_cursor("5/3") == (5, 3)
    assert parse_cursor("5") is None
    assert parse_cursor("a/b") is None
    assert parse_cursor("") is None
