"""D1-M0：人设列举与改稿差分。同一篇文章内重复删除只计 1 篇。"""

from musespiral.core.style.diff_habits import EditDiffSample, apply_proposal_to_profile, extract_diff_signals
from musespiral.core.style.voice import default_voice_profile, list_personas


def _sample(key: str, before: str, after: str) -> EditDiffSample:
    return EditDiffSample(f"{key}:r1", key, before, after, "compose_edit")


def test_list_personas_marks_the_active_one():
    profile = default_voice_profile()
    rows = list_personas(profile)
    assert rows[0]["id"] == "default"
    assert rows[0]["is_active"] is True


def test_deleted_phrase_needs_two_articles_and_five_samples():
    phrase = "值得注意"
    samples = [
        _sample("a", f"开头{phrase}结尾", "开头结尾"),
        _sample("a", f"再来{phrase}一次", "再来一次"),
        _sample("b", f"另一篇{phrase}出现", "另一篇出现"),
        _sample("c", "没有目标短语", "没有目标短语"),
        _sample("d", "赋能全场", "全场"),
    ]
    summary = extract_diff_signals(
        samples,
        [("d", "少用套话"), ("a", "少用套话")],
        existing_blacklist={"赋能"},
        habits_rules=("短句",),
    )
    phrases = {item["phrase"]: item for item in summary.deleted_phrases}
    assert summary.sufficient is True
    assert summary.unique_articles == 4
    assert summary.existing_habits_count == 1
    assert phrases["值得注意"]["count"] == 2
    assert "赋能" not in phrases
    assert summary.discard_directions[0] == "少用套话"
    four = extract_diff_signals(samples[:4], [])
    assert four.sufficient is False


def test_apply_proposal_only_keeps_accepted_items():
    profile = default_voice_profile()
    proposal = {
        "items": [
            {"id": "bl", "kind": "blacklist", "value": "赋能"},
            {"id": "rh", "kind": "rhetoric", "persona_id": "default", "value": "少用感叹号"},
            {"id": "no", "kind": "rhetoric", "persona_id": "default", "value": "不要这条"},
        ]
    }
    updated = apply_proposal_to_profile(profile, proposal, {"bl", "rh"})
    assert "赋能" in updated.blacklist["custom"]
    assert "少用感叹号" in updated.personas["default"].rhetoric_rules
    assert "不要这条" not in updated.personas["default"].rhetoric_rules
    assert profile.blacklist.get("custom", ()) == ()


def test_deleted_phrases_and_pairs_sorted_by_frequency_desc():
    samples = [
        _sample("a1", "甲甲开始 乙乙开始 丙丙开始", "开始 开始 开始"),
        _sample("a2", "甲甲继续 乙乙继续 丙丙继续", "继续 继续 继续"),
        _sample("a3", "丙丙结尾 乙乙结尾", "结尾 结尾"),
        _sample("a4", "丙丙最后", "最后"),
        _sample("p1", "foo 和 baz", "bar 和 qux"),
        _sample("p2", "foo 和 baz", "bar 和 qux"),
        _sample("p3", "baz", "qux"),
    ]
    summary = extract_diff_signals(samples, [])
    phrase_order = [(row["phrase"], row["count"]) for row in summary.deleted_phrases]
    assert phrase_order[:3] == [("丙丙", 4), ("乙乙", 3), ("甲甲", 2)]
    pair_order = [(row["from"], row["to"], row["count"]) for row in summary.replacement_pairs]
    assert pair_order[:2] == [("baz", "qux", 3), ("foo", "bar", 2)]
