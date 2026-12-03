"""core/prompts 纯函数测试（W1 提示词库，设计 §九首行 + §4.1/§4.3/§五）。

覆盖：记录校验（写严读宽）、全部长度上限、变量查找与渲染、缺值报告、变量声明
校验、版本追加与出列、恢复为新一版、两版差异（复用 core/version/diff）、
方言判定与负向策略。

另两条结构性守卫：
  - core/prompts 零 I/O（比架构门规则 3 的四库清单更严：整个文件系统/时钟/网络面）；
  - core/prompts **不在**方言守门的扫描面（`dialects` 的模型名前缀是数据，设计 §6.4）。

假件一律就地构造（本层零 I/O、零时钟，`saved_at` 全由用例注入）。
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from musespiral.core.prompts import dialects, model, slots, versions


def _record(**overrides):
    """合法基准记录（覆盖式改键；v1 就位、active=1）。"""
    base = {
        "pid": "article-hero-1",
        "title": "文章头图·概念插画",
        "body": "一张关于{{主题}}的插画，{{风格}}。",
        "slots": {"主题": {"label": "文章主题"}, "风格": {"label": "风格"}},
        "params": {"size": "16:9", "profile": "siliconflow"},
        "saved_at": "2026-11-29T10:00:00",
    }
    base.update(overrides)
    return model.make_record(**base)


def _chained(count: int, start: int = 1):
    """追加到 count 版的记录（版本号连续；正文各异便于区分）。"""
    record = _record()
    for number in range(start, count + 1):
        if number == 1:
            continue
        record = versions.append_version(
            record, body=f"正文 v{number}", saved_at=f"2026-11-29T10:{number:02d}:00"
        ).record
    return record


# ── 构造与 id ────────────────────────────────────────────────────────


def test_make_record_full_shape() -> None:
    row = _record()
    assert row["schema"] == model.SCHEMA
    assert row["kind"] == "image" and row["active"] == 1
    assert row["starred"] is False and row["tags"] == [] and row["notes"] == ""
    assert row["source"] == {"origin": "manual", "ref": ""}
    assert row["stats"] == {"previewed": 0, "adopted": 0, "last_used_at": ""}
    assert row["created_at"] == row["updated_at"] == "2026-11-29T10:00:00"
    assert len(row["versions"]) == 1
    assert row["versions"][0]["v"] == 1
    assert row["versions"][0]["message"] == "创建"
    assert row["versions"][0]["params"] == {"size": "16:9", "profile": "siliconflow"}
    assert not model.validate_record(row)


@pytest.mark.parametrize("pid", ["article-hero", "a", "hero-1-2026", "x9"])
def test_validate_id_accepts_kebab(pid: str) -> None:
    assert not model.validate_id(pid)


@pytest.mark.parametrize(
    "pid",
    ["", "Article-Hero", "-hero", "hero-", "he--ro", "he ro", "he_ro", "中文-id", None, 7],
)
def test_validate_id_rejects_non_kebab(pid) -> None:
    assert model.validate_id(pid), f"应拒收: {pid!r}"


def test_validate_id_rejects_overlong() -> None:
    ok = "a" * model.ID_MAX_CHARS
    assert not model.validate_id(ok)
    assert model.validate_id("a" * (model.ID_MAX_CHARS + 1))


def test_slug_id_falls_back_for_non_ascii() -> None:
    assert model.slug_id("Article Hero") == "article-hero"
    assert model.slug_id("  多 余 空 格  ") == "prompt"  # 中文无 ASCII 字母数字
    assert model.slug_id("封面 2026") == "2026"
    assert model.slug_id(None) == "prompt"


# ── 写严：上限与形状 ────────────────────────────────────────────────


def test_validate_record_rejects_unknown_kind_and_schema() -> None:
    row = _record()
    row["kind"] = "audio"
    row["schema"] = 2
    errors = model.validate_record(row)
    assert any("kind" in e for e in errors)
    assert any("schema" in e for e in errors)


def test_title_boundary() -> None:
    assert not model.validate_record(_record(title="标" * model.TITLE_MAX_CHARS))
    errors = model.validate_record(_record(title="标" * (model.TITLE_MAX_CHARS + 1)))
    assert errors and all("title" in e for e in errors)


def test_body_boundary() -> None:
    ok = "画" * model.BODY_MAX_CHARS
    assert not model.validate_record(_record(body=ok))
    errors = model.validate_record(_record(body=ok + "画"))
    assert any("body" in e and str(model.BODY_MAX_CHARS) in e for e in errors)


def test_body_must_be_non_blank() -> None:
    errors = model.validate_record(_record(body="   "))
    assert any("body" in e for e in errors)


def test_negative_and_notes_boundaries() -> None:
    assert not model.validate_record(_record(negative="水" * model.NEGATIVE_MAX_CHARS))
    assert model.validate_version(
        {"v": 1, "body": "b", "negative": "水" * (model.NEGATIVE_MAX_CHARS + 1),
         "params": {}, "message": "", "saved_at": "t"}, 0,
    )
    assert not model.validate_record(_record(notes="注" * model.NOTES_MAX_CHARS))
    assert model.validate_record(_record(notes="注" * (model.NOTES_MAX_CHARS + 1)))


def test_tags_boundaries_and_duplicates() -> None:
    twenty = [f"标{i}" for i in range(model.TAGS_MAX)]
    assert not model.validate_tags(twenty)
    assert model.validate_tags(twenty + ["溢出"])
    assert len(model.TAGS_MAX and "标" * model.TAG_MAX_CHARS) == model.TAG_MAX_CHARS
    assert not model.validate_tags(["标" * model.TAG_MAX_CHARS])
    assert model.validate_tags(["标" * (model.TAG_MAX_CHARS + 1)])
    assert model.validate_tags(["配图", "配图"])
    assert model.validate_tags(["ok", ""])
    assert model.validate_tags("配图")  # 非列表


def test_params_whitelist_rejects_model_key() -> None:
    """`model` 是方言守门红线：记录只存档案键（设计 §4.1/§6.4）。"""
    errors = model.validate_params({"size": "16:9", "profile": "p", "model": "某模型"})
    assert errors and any("model" in e for e in errors)


@pytest.mark.parametrize("size", ["16:9", "1:1", "9:16", "1024x1024", "512x768"])
def test_params_accepts_ratio_and_pixel_sizes(size: str) -> None:
    assert not model.validate_params({"size": size})


@pytest.mark.parametrize("size", ["16-9", "16:9:1", "big", "", 16])
def test_params_rejects_bad_size(size) -> None:
    assert model.validate_params({"size": size})


def test_versions_must_be_increasing_and_active_must_hit() -> None:
    row = _chained(3)
    assert not model.validate_record(row)
    bad = dict(row)
    bad["active"] = 9
    assert any("active" in e for e in model.validate_record(bad))
    out_of_order = {**row, "versions": list(reversed(row["versions"]))}
    assert any("递增" in e for e in model.validate_record(out_of_order))
    duplicate = {**row, "versions": [row["versions"][0], row["versions"][0]]}
    assert model.validate_record(duplicate)


def test_version_count_is_not_a_write_time_check() -> None:
    """50 版是**追加期**规则（出列并提示），不是读后即写不了的校验。

    读到一个 51 版的文件时，星标/改标题必须仍能存——否则用户只能放弃历史。
    这里直接构造 51 版（走 append 会先触发出列，构造不出这个越界态）。
    """
    row = _record()
    row["versions"] = [
        {"v": number, "body": f"正文 {number}", "negative": "", "params": {},
         "message": "", "saved_at": "t"}
        for number in range(1, model.VERSIONS_MAX + 2)
    ]
    row["active"] = model.VERSIONS_MAX + 1
    assert len(row["versions"]) == model.VERSIONS_MAX + 1
    assert not model.validate_record(row)


def test_starred_must_be_bool_and_timestamps_non_empty() -> None:
    assert model.validate_record({**_record(), "starred": 1})
    assert model.validate_record({**_record(), "created_at": ""})
    assert model.validate_record({**_record(), "updated_at": "  "})


def test_stats_must_be_non_negative_ints() -> None:
    row = _record()
    row["stats"] = {"previewed": -1, "adopted": True, "last_used_at": ""}
    errors = model.validate_record(row)
    assert any("previewed" in e for e in errors) and any("adopted" in e for e in errors)


def test_source_origin_must_be_enum() -> None:
    row = _record()
    row["source"] = {"origin": "一些外部来源", "ref": ""}
    assert any("origin" in e for e in model.validate_record(row))


# ── 读宽：脏记录降级而不是崩 ──────────────────────────────────────


@pytest.mark.parametrize("row", [None, [], "x", 42, {}, {"id": ""}, {"id": "ok"}])
def test_normalize_drops_unusable_rows(row) -> None:
    assert model.normalize_record(row) is None


def test_normalize_drops_unknown_schema_and_empty_versions() -> None:
    good = _record()
    assert model.normalize_record({**good, "schema": 99}) is None
    assert model.normalize_record({**good, "versions": []}) is None
    assert model.normalize_record({**good, "versions": [{"v": 0, "body": "x"}]}) is None


def test_normalize_does_not_truncate_long_body() -> None:
    """读宽：超长正文原样保留（静默截断=丢用户内容），错误留给下次保存报。"""
    long_body = "画" * (model.BODY_MAX_CHARS + 500)
    row = _record()
    row["versions"][0]["body"] = long_body
    normalized = model.normalize_record(row)
    assert normalized is not None
    assert len(normalized["versions"][0]["body"]) == model.BODY_MAX_CHARS + 500
    assert any("body" in e for e in model.validate_record(normalized))


def test_normalize_caps_tags_and_drops_bad_ones() -> None:
    row = _record()
    row["tags"] = [f"标{i}" for i in range(model.TAGS_MAX + 5)] + ["", "长" * 30]
    normalized = model.normalize_record(row)
    assert normalized is not None
    assert normalized["tags"] == [f"标{i}" for i in range(model.TAGS_MAX)]


def test_normalize_drops_unknown_params_and_repairs_active() -> None:
    row = _record()
    row["params"] = {"size": "16:9", "model": "某模型", "profile": 7}
    row["active"] = 42
    row["kind"] = "audio"
    row["starred"] = "yes"
    normalized = model.normalize_record(row)
    assert normalized is not None
    assert normalized["params"] == {"size": "16:9"}  # model 被丢、profile 非串被丢
    assert normalized["active"] == 1  # 指针失配 → 回退最新版
    assert normalized["kind"] == "image"  # 未知枚举回退
    assert normalized["starred"] is False  # 非布尔按 False


def test_normalize_sorts_versions_and_skips_duplicates() -> None:
    row = _record()
    row["versions"] = [
        {"v": 3, "body": "三", "negative": "", "params": {}, "message": "",
         "saved_at": "t3"},
        {"v": 1, "body": "一", "negative": "", "params": {}, "message": "",
         "saved_at": "t1"},
        {"v": 3, "body": "重复号", "negative": "", "params": {}, "message": "",
         "saved_at": "t3b"},
        {"v": 2, "body": 2.5},  # body 非字符串 → 丢弃
        "x",
    ]
    row["active"] = 1
    normalized = model.normalize_record(row)
    assert normalized is not None
    assert [v["v"] for v in normalized["versions"]] == [1, 3]
    assert normalized["versions"][1]["body"] == "三"  # 同号取首个
    assert normalized["active"] == 1  # 命中即保留


def test_normalize_returns_new_object() -> None:
    row = _record()
    before = repr(row)
    normalized = model.normalize_record(row)
    assert normalized is not None and normalized is not row
    assert repr(row) == before  # 入参未被改写


def test_normalize_fills_missing_slot_label_with_empty_string() -> None:
    row = _record()
    row["slots"] = {"主题": {}, "风格": {"label": "风格", "hint": "  ", "choices": ["a", ""]}}
    normalized = model.normalize_record(row)
    assert normalized is not None
    assert normalized["slots"]["主题"] == {"label": ""}
    assert normalized["slots"]["风格"] == {"label": "风格", "choices": ["a"]}


# ── 变量：查找 / 渲染 / 缺值报告 ───────────────────────────────────


def test_find_slots_order_and_dedup() -> None:
    body = "{{主题}} 加 {{风格}}，再来一次 {{主题}} 和 {{ 留白 }}"
    assert slots.find_slots(body) == ["主题", "风格", "留白"]


@pytest.mark.parametrize("body", ["没有变量", "{{}}", "{{ }}", "a{{b", "", None, 7])
def test_find_slots_ignores_non_variables(body) -> None:
    assert not slots.find_slots(body)


def test_find_slots_nested_braces_takes_inner_token() -> None:
    """`{{a{{b}}` 里 `{{a` 不成对（`{` 不算名字字符），命中其后的 `{{b}}`。

    与原型 `原型/提示词中心.html:367` 的 `/[^{}]+/` 同口径——不在括号内做
    嵌套解析，宁可把内层当变量，也不替用户猜「他其实想要一层」。
    """
    assert slots.find_slots("{{a{{b}}") == ["b"]


def test_render_replaces_every_occurrence() -> None:
    body = "{{主题}}：{{ 主题 }}"
    assert slots.render(body, {"主题": "缓存"}) == "缓存：缓存"


def test_render_keeps_no_placeholder_on_success() -> None:
    body = "一张关于{{主题}}的{{风格}}"
    out = slots.render(body, {"主题": "缓存", "风格": "扁平"})
    assert not slots.find_slots(out)


def test_render_reports_all_missing_in_order() -> None:
    with pytest.raises(slots.SlotError) as info:
        slots.render("{{主题}} {{风格}} {{主题}}", {"风格": "  "})
    assert info.value.missing == ["主题", "风格"]
    assert "缺少变量：主题、风格" == str(info.value)


def test_missing_slots_matches_render_decision() -> None:
    body = "{{a}} {{b}} {{c}}"
    values = {"a": "1", "b": "", "c": None, "d": "多余"}
    assert slots.missing_slots(body, values) == ["b", "c"]
    with pytest.raises(slots.SlotError) as info:
        slots.render(body, values)
    assert info.value.missing == slots.missing_slots(body, values)


def test_render_leaves_blank_placeholder_untouched() -> None:
    """空白名 `{{ }}` 不算变量，但要原样保留、不能抛 KeyError。

    判例（2026-11-30 W2 评审）：find_slots 用 `if name` 滤掉空白名、不进 missing，
    而 render 的 sub 回调原先无条件取 provided[name.strip()] —— 空名不在 provided 里，
    抛 KeyError("")，一路漏到 studio/server.py 的兜底变成 500。
    HTTP 面实测：body 含 `{{ }}` 时 generate_image 直接 500 {"error": ""}。
    """
    for body in ("霓虹 {{ }} 城市", "霓虹 {{}} 城市", "{{  }}"):
        assert slots.find_slots(body) == []
        # 不能抛，且占位符原样留着（不是被换成空串）
        assert slots.render(body, {}) == body


def test_render_accepts_numbers() -> None:
    assert slots.render("{{数量}}/{{比例}}", {"数量": 8, "比例": 2.0}) == "8/2"
    assert slots.render("{{比例}}", {"比例": 1.5}) == "1.5"


def test_render_treats_non_text_values_as_missing() -> None:
    """bool/dict/list/None 不是「文本填值」——按缺值处理（绝不当成 "True" 发出去）。"""
    for value in (True, False, {"a": 1}, [1], None, "   "):
        assert slots.missing_slots("{{开关}}", {"开关": value}) == ["开关"]
    with pytest.raises(slots.SlotError):
        slots.render("{{开关}}", {"开关": True})


def test_render_rejects_non_string_body() -> None:
    with pytest.raises(ValueError):
        slots.render(None, {})


def test_slot_views_merge_declarations() -> None:
    body = "{{主题}} {{风格}} {{未声明}}"
    declared = {
        "主题": {"label": "文章主题", "hint": "一句话概括"},
        "风格": {"label": "风格", "choices": ["扁平插画", "等距立体"]},
    }
    views = slots.slot_views(body, declared)
    assert [v.name for v in views] == ["主题", "风格", "未声明"]
    assert views[0].to_dict() == {
        "name": "主题", "label": "文章主题", "hint": "一句话概括", "choices": [],
    }
    assert views[1].choices == ("扁平插画", "等距立体")
    assert views[2].label == "未声明" and views[2].hint == "" and views[2].choices == ()


def test_validate_slots_rules() -> None:
    good = {"主题": {"label": "主题", "hint": "可选提示", "choices": ["甲", "乙"]}}
    assert not slots.validate_slots(good)
    assert not slots.validate_slots({})  # 无变量合法
    cases = {
        "缺 label": {"主题": {"hint": "x"}},
        "label 空白": {"主题": {"label": "  "}},
        "未知声明键": {"主题": {"label": "主题", "default": "x"}},
        "choices 空表": {"主题": {"label": "主题", "choices": []}},
        "choices 含脏值": {"主题": {"label": "主题", "choices": ["甲", 3]}},
        "hint 非字符串": {"主题": {"label": "主题", "hint": 1}},
        "声明非对象": {"主题": "主题"},
        "空变量名": {"  ": {"label": "x"}},
    }
    for label, value in cases.items():
        assert slots.validate_slots(value), f"应拒收: {label}"
    assert slots.validate_slots(["主题"])  # 非对象


def test_validate_slots_rejects_duplicate_names_after_strip() -> None:
    assert slots.validate_slots({"主题": {"label": "a"}, " 主题 ": {"label": "b"}})


def test_record_validation_routes_through_slot_rules() -> None:
    row = _record(slots={"主题": {"label": ""}})
    assert any("label" in e for e in model.validate_record(row))


# ── 版本：追加 / 出列 / 恢复 / 差异 ─────────────────────────────────


def test_append_increments_and_moves_active() -> None:
    record = _chained(2)
    assert record["active"] == 2
    result = versions.append_version(
        record, body="第三版", negative="水印", params={"size": "1:1", "model": "x"},
        message="改画幅", saved_at="2026-11-29T12:00:00",
    )
    assert result.version["v"] == 3
    assert result.version["params"] == {"size": "1:1"}  # model 不进快照
    assert result.version["message"] == "改画幅"
    assert result.record["active"] == 3
    assert result.record["updated_at"] == "2026-11-29T12:00:00"
    assert result.evicted is None
    assert [v["v"] for v in result.record["versions"]] == [1, 2, 3]
    assert model.validate_record(result.record) == []


def test_append_does_not_mutate_input() -> None:
    record = _chained(2)
    before = len(record["versions"]), record["active"]
    versions.append_version(record, body="新的", saved_at="t")
    assert (len(record["versions"]), record["active"]) == before


def test_append_evicts_oldest_at_cap() -> None:
    at_cap = _chained(model.VERSIONS_MAX)
    assert len(at_cap["versions"]) == model.VERSIONS_MAX
    result = versions.append_version(at_cap, body="第 51 版", saved_at="t")
    assert result.evicted == 1  # 最旧一版出列，调用方据此提示
    assert len(result.record["versions"]) == model.VERSIONS_MAX
    assert result.record["versions"][0]["v"] == 2
    assert result.record["active"] == model.VERSIONS_MAX + 1
    # 出列不回收号：下一版继续 +1（号是标签不是下标）
    again = versions.append_version(result.record, body="第 52 版", saved_at="t")
    assert again.version["v"] == model.VERSIONS_MAX + 2 and again.evicted == 2


def test_restore_appends_new_version_with_old_content() -> None:
    record = _chained(3)
    original = versions.find_version(record, 1)
    assert original is not None
    result = versions.restore_version(record, 1, saved_at="2026-11-29T13:00:00")
    assert result.version["v"] == 4
    assert result.version["body"] == original["body"]
    assert result.version["message"] == "恢复到 v1"
    assert result.record["active"] == 4
    assert [v["v"] for v in result.record["versions"]] == [1, 2, 3, 4]  # 历史一字未删


def test_restore_unknown_version_raises() -> None:
    record = _chained(2)
    with pytest.raises(versions.VersionError) as info:
        versions.restore_version(record, 9, saved_at="t")
    assert "版本不存在" in str(info.value)
    assert "9" in str(info.value)  # 点名是哪一版（可读错误，不是泛泛一句）
    assert record["active"] == 2  # 失败无副作用


def test_current_version_prefers_active_then_latest() -> None:
    record = _chained(3)
    record["active"] = 1
    current = versions.current_version(record)
    assert current is not None and current["v"] == 1
    record["active"] = 99
    current = versions.current_version(record)
    assert current is not None and current["v"] == 3
    assert versions.current_version({"versions": []}) is None


def test_version_number_never_treats_bool_as_one() -> None:
    """`True == 1` 在 Python 里成立——版本号判定必须排除 bool，否则脏记录会撞号。

    实际场景：人工编辑 JSON 写成 `"active": true` 或 `"v": true`。若把 True 当成
    v1，`append_version` 会再发一个 v1，`validate_record` 的严格递增校验随即拒收
    整条记录（用户看到「v 必须严格递增」却找不到哪里重复了）。脏版本的处置
    与读侧归一一致：**当它不存在**。
    """
    record = _chained(2)
    assert versions.find_version(record, True) is None
    assert versions.find_version(record, 1.0) is None
    assert versions.find_version(record, "1") is None
    dirty = _record()
    dirty["versions"] = [{"v": True, "body": "脏号", "negative": "", "params": {},
                          "message": "", "saved_at": "t"}]
    result = versions.append_version(dirty, body="新的", saved_at="t2")
    assert result.version["v"] == 1  # 脏号不参与取最大（否则撞号）
    assert [v["v"] for v in result.record["versions"]] == [1]  # 脏版被丢弃
    assert not model.validate_record(result.record)  # 追加结果仍合法（不撞号）


def test_snapshot_matches_covers_three_keys() -> None:
    record = _chained(1)
    current = versions.current_version(record)
    assert current is not None
    same = dict(record)
    same["versions"] = [dict(current)]
    assert versions.snapshot_matches(
        same, body=current["body"], negative="", params={"size": "16:9", "profile": "siliconflow"}
    ) is True
    # 只改负向也算变化（一版是三键快照，不是只有正文）
    assert versions.snapshot_matches(same, body=current["body"], negative="水印",
                                     params=current["params"]) is False
    # 参数只比白名单归一后的值：多余未知键不影响判定
    assert versions.snapshot_matches(
        same, body=current["body"], negative="",
        params={"size": "16:9", "profile": "siliconflow", "model": "x"},
    ) is True
    assert versions.snapshot_matches(same, body="别的正文", params=current["params"]) is False


def test_version_diff_renders_hunks_and_html() -> None:
    record = _chained(2)  # v1 = 基准正文，v2 = "正文 v2"
    diff = versions.version_diff(record, 1, 2)
    assert diff["v1"] == {"v": 1, "chars": len(record["versions"][0]["body"])}
    assert diff["v2"]["v"] == 2
    assert diff["identical"] is False
    assert diff["hunks"] and diff["added"] >= 1 and diff["removed"] >= 1
    assert 'class="ver-diff"' in diff["html"]
    assert "&-" not in diff["html"] and "<script" not in diff["html"]


def test_version_diff_identical_bodies() -> None:
    record = _record()
    record = versions.append_version(record, body=record["versions"][0]["body"],
                                     saved_at="t").record
    diff = versions.version_diff(record, 1, 2)
    assert diff["identical"] is True and not diff["hunks"]


def test_version_diff_escapes_body_html() -> None:
    record = _record(body="<script>alert(1)</script>")
    record = versions.append_version(record, body="<script>alert(2)</script>",
                                     saved_at="t").record
    html = versions.version_diff(record, 1, 2)["html"]
    assert "<script" not in html
    assert "&lt;script&gt;" in html


def test_version_diff_rejects_same_or_missing() -> None:
    record = _chained(2)
    with pytest.raises(versions.VersionError):
        versions.version_diff(record, 1, 1)
    with pytest.raises(versions.VersionError):
        versions.version_diff(record, 1, 7)


def test_version_diff_context_window() -> None:
    long_a = "\n".join(f"行{i}" for i in range(30))
    long_b = long_a.replace("行15", "行十五")
    record = _record(body=long_a)
    record = versions.append_version(record, body=long_b, saved_at="t").record
    narrow = versions.version_diff(record, 1, 2, context=0)
    wide = versions.version_diff(record, 1, 2, context=5)
    narrow_rows = sum(len(h["rows"]) for h in narrow["hunks"])
    wide_rows = sum(len(h["rows"]) for h in wide["hunks"])
    assert narrow_rows < wide_rows  # context 真传给 diff 引擎（而非写死 3）


# ── 方言：表 / 判定 / 负向策略 ─────────────────────────────────────


@pytest.mark.parametrize("name", [
    "flux", "FLUX.1-schnell", "Flux-Dev", "flux-pro",
    # 硅基流动真实档案 ID 带厂商前缀（2026-12-01 修：此前只比整串，这些全落到「未核实」）
    "black-forest-labs/FLUX.1-schnell", "black-forest-labs/FLUX.1-dev",
    "black-forest-labs/FLUX.2-pro", "black-forest-labs/FLUX-1.1-pro",
])
def test_dialect_for_flux_family(name: str) -> None:
    dialect = dialects.dialect_for(name)
    assert dialect.key == "flux"
    assert dialect.negative == dialects.UNSUPPORTED


@pytest.mark.parametrize("name", [
    "Qwen-Image", "QWEN-IMAGE-PLUS", "Qwen/Qwen-Image", "qwen/qwen-image-edit",
])
def test_dialect_for_image_family(name: str) -> None:
    # 2026-12-01 核实：硅基流动官方 OpenAPI 的 Qwen-Image 请求体列出 negative_prompt
    dialect = dialects.dialect_for(name)
    assert dialect.key == "qwen-image"
    assert dialect.negative == dialects.SUPPORTED


@pytest.mark.parametrize("name", ["Z-Image-Turbo", "Tongyi-MAI/Z-Image-Turbo", "tongyi-mai/z-image"])
def test_dialect_for_z_image_family(name: str) -> None:
    """Z-Image（通义）：官方请求体同样列出 negative_prompt。"""
    dialect = dialects.dialect_for(name)
    assert dialect.key == "z-image"
    assert dialect.negative == dialects.SUPPORTED


@pytest.mark.parametrize("name", [
    # 闭环收口 P1-1（2026-12-01，闭环收口功能与后端设计 §7.1）：Kontext 两条**必须排在
    # flux 之前**——dialect_for 按表序做前缀匹配，flux 的前缀会吃掉 flux.1-kontext*，
    # Kontext 会被判成 FLUX 文生图方言（负向结论碰巧相同，方言键错）。
    "black-forest-labs/FLUX.1-Kontext-pro", "FLUX.1-Kontext-pro", "flux.1-kontext-pro",
    "black-forest-labs/FLUX.1-Kontext-max", "flux.1-kontext-max",
])
def test_dialect_for_kontext_family_never_falls_to_flux(name: str) -> None:
    dialect = dialects.dialect_for(name)
    assert dialect.key == "kontext"
    assert dialect.negative == dialects.UNSUPPORTED  # 官方 schema 无 negative_prompt
    assert "Kontext 不支持负向" in dialect.hint  # 「Kontext 不支持负向，改写进指令」


@pytest.mark.parametrize("name", [
    "black-forest-labs/FLUX.1-Kontext-dev", "FLUX.1-Kontext-dev", "flux.1-kontext-dev",
])
def test_dialect_for_kontext_dev(name: str) -> None:
    """dev 是独立一条（前缀更长、表序在 kontext 之前）：图片字段名 image 的那个方言。"""
    dialect = dialects.dialect_for(name)
    assert dialect.key == "kontext-dev"
    assert dialect.negative == dialects.UNSUPPORTED


def test_dialect_table_orders_kontext_before_flux() -> None:
    """表序锁：kontext-dev < kontext < flux（前缀越长越靠前；flux 仍接住其余 FLUX.*）。"""
    keys = [d.key for d in dialects.DIALECTS]
    assert keys.index("kontext-dev") < keys.index("kontext") < keys.index("flux")
    assert dialects.dialect_for("black-forest-labs/FLUX.1-dev").key == "flux"
    assert dialects.dialect_for("black-forest-labs/FLUX.1-schnell").key == "flux"
    # 请求侧纪律不变：Kontext 不发负向，界面拿 hint 解释
    policy = dialects.negative_policy("black-forest-labs/FLUX.1-Kontext-pro")
    assert policy["send"] is False and policy["dialect"] == "kontext" and policy["hint"]


def test_bare_qwen_is_not_the_image_family() -> None:
    """前缀是 `qwen-image` 而不是 `qwen`：对话模型的档案名碎片不该被判成图像方言。"""
    assert dialects.dialect_for("qwen").key == dialects.GENERIC_KEY
    assert dialects.dialect_for("qwen3:8b").key == dialects.GENERIC_KEY


@pytest.mark.parametrize("name", [None, "", "   ", "sd-3.5", "dall-e", 7])
def test_dialect_for_fallback(name) -> None:
    dialect = dialects.dialect_for(name)
    assert dialect.key == dialects.GENERIC_KEY
    assert dialect.negative == dialects.UNKNOWN
    assert dialect.model_prefix == ""


def test_prefix_match_is_anchored_not_substring() -> None:
    """「以 flux 开头」是官方规则原文（§4.3）——中间含 qwen 的档案名不算该族。"""
    assert dialects.dialect_for("my-qwen-box").key == dialects.GENERIC_KEY
    assert dialects.dialect_for("superflux").key == dialects.GENERIC_KEY


def test_every_negative_state_is_one_of_three() -> None:
    states = {d.negative for d in dialects.DIALECTS} | {dialects.GENERIC.negative}
    assert states <= {dialects.SUPPORTED, dialects.UNSUPPORTED, dialects.UNKNOWN}
    assert all(d.key and d.label for d in dialects.DIALECTS)
    # 界面那句说明的数据面：**只有不发负向的方言**才需要（支持的没有可解释的）
    assert all(d.hint for d in dialects.DIALECTS if d.negative != dialects.SUPPORTED)
    assert all(not d.hint for d in dialects.DIALECTS if d.negative == dialects.SUPPORTED)


@pytest.mark.parametrize("name", ["flux-pro", "black-forest-labs/FLUX.2-pro", "sd-3.5", "Kwai-Kolors/Kolors"])
def test_negative_policy_withholds_for_non_supported(name: str) -> None:
    """v1 纪律：只有 supported 才发负向（§4.3「v1 按不支持处理」）。"""
    policy = dialects.negative_policy(name)
    assert policy["send"] is False
    assert policy["negative"] in (dialects.UNSUPPORTED, dialects.UNKNOWN)
    assert policy["hint"]  # 界面要有一句说明
    assert policy["dialect"] == dialects.dialect_for(name).key


def test_negative_policy_sends_when_dialect_supports(monkeypatch) -> None:
    """策略是从表的 `negative` 字段派生的，不是写死 False。

    表里现成的 supported 方言（Qwen-Image / Z-Image）先证一次；再注入一个
    测试族，证明派生物随表动、而不是碰巧对上某个写死的名字。
    """
    assert dialects.negative_policy("Qwen/Qwen-Image")["send"] is True
    assert dialects.negative_policy("Tongyi-MAI/Z-Image-Turbo")["send"] is True
    supported = dialects.Dialect(
        key="test-family", label="测试族", model_prefix="testfamily",
        negative=dialects.SUPPORTED, hint="",
    )
    monkeypatch.setattr(dialects, "DIALECTS", (supported,) + dialects.DIALECTS)
    policy = dialects.negative_policy("TestFamily-2")
    assert policy["send"] is True
    assert policy["negative"] == dialects.SUPPORTED
    assert policy["hint"] == ""
    assert policy["dialect"] == "test-family"


def test_dialect_is_serializable() -> None:
    payload = dialects.dialect_for("FLUX.1-dev").to_dict()
    assert set(payload) == {"key", "label", "model_prefix", "negative", "hint"}
    assert payload["model_prefix"] == "flux"


# ── 结构性守卫 ──────────────────────────────────────────────────────


def test_core_prompts_layer_is_pure() -> None:
    """core/prompts 全模块 import 白名单：包外只许纯计算 stdlib，包内只许相对导入。

    比架构门规则 3 的四库清单更严：pathlib/os/json/io/time 等整个文件系统/时钟/
    序列化面都不许（`saved_at` 由调用方注入；目录读写归 infra/media_prompt_store）。
    **相对导入同样受管**：`level == 0` 走白名单，`level > 0` 只许落在
    `core/prompts` 自己（level 1，如 `.slots`）或同层的 `core.version`（level 2
    且 module=version.*，即 `..version.diff` 这一条复用）。`from ...infra.x`
    （level 3 上探到 infra）会被抓——先前「level>0 一律跳过」等于给整层开了后门。
    另外禁内建 I/O 调用（open/exec/eval），免得绕过 import 白名单直接摸文件。
    """
    allowed = {"__future__", "re", "typing", "dataclasses"}
    pkg = Path(model.__file__).parent
    violations: list[str] = []
    for path in sorted(pkg.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] not in allowed:
                        violations.append(f"{path.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if node.level == 0:
                    if mod.split(".")[0] not in allowed:
                        violations.append(f"{path.name}: from {mod} import …")
                elif node.level == 1:
                    continue  # 包内（.slots / .model …）
                elif node.level == 2:
                    if mod.split(".")[0] != "version":
                        violations.append(
                            f"{path.name}: from ..{mod} import …（只许同层 ..version.*）"
                        )
                else:
                    violations.append(
                        f"{path.name}: from {'.' * node.level}{mod} import …（上探出 core/prompts）"
                    )
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in ("open", "exec", "eval", "compile"):
                    violations.append(f"{path.name}: 调用内建 I/O {node.func.id}()")
    assert not violations, "core/prompts 非纯依赖:\n" + "\n".join(violations)


def test_core_prompts_not_in_dialect_scan() -> None:
    """core/prompts 不得加入方言守门扫描面（设计 §6.4）。

    `dialects` 的模型名前缀是**数据**，天然命中禁用子串表；红线改由「记录只存
    档案键」+「模板不出现模型名」两条守。若有人把它登记进扫描面，守门会因
    这张表恒红——这条断言把「不要加进去」钉成机器可读的约束。
    """
    from test_architecture import DIALECT_SCAN_DIRS, DIALECT_SCAN_FILES

    assert not [d for d in DIALECT_SCAN_DIRS if "prompts" in d], DIALECT_SCAN_DIRS
    assert not [f for f in DIALECT_SCAN_FILES if "prompts" in f], DIALECT_SCAN_FILES


def test_record_params_cannot_carry_model_name() -> None:
    """记录层红线（§6.4 的机器面）：`model` 键既不能写进也不能读出来。"""
    row = _record(params={"size": "1:1", "profile": "p", "model": "x"})
    assert any("model" in e for e in model.validate_record(row))
    normalized = model.normalize_record(row)
    assert normalized is not None and "model" not in normalized["params"]
