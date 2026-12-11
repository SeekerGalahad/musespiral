"""D1-M0：样本不足不归因；标题风格按确定性规则分类。"""

from musespiral.core.analytics.attribution import classify_title_style, compute_outlier_attribution


def test_title_style_explicit_style_wins():
    assert classify_title_style("普通标题", "问题式") == "question"
    assert classify_title_style("为什么会这样") == "question"
    assert classify_title_style("3个步骤") == "number"
    assert classify_title_style("千万别再等") == "emotion"
    assert classify_title_style("今天的记录") == "plain"


def test_few_samples_refuse_a_conclusion():
    report = compute_outlier_attribution([
        {"article": "a", "title": "甲", "platform": "wechat", "reads": 10},
    ])
    assert report["sufficient"] is False
    assert report["outliers"] == []
    assert "暂不生成归因结论" in report["reason"]


def test_breakout_uses_platform_median():
    rows = [
        {"article": f"n{i}", "title": "平稳", "platform": "wechat", "reads": 100, "shares": 0, "word_bucket": "1500-3500"}
        for i in range(4)
    ]
    rows.append({
        "article": "hit",
        "title": "为什么火了",
        "platform": "wechat",
        "reads": 1000,
        "shares": 0,
        "word_bucket": ">3500",
    })
    report = compute_outlier_attribution(rows)
    assert report["sufficient"] is True
    top = report["outliers"][0]
    assert top["article"] == "hit"
    assert top["title"] == "为什么火了"
    assert top["band"] == "breakout"
    styles = {item["value"]: item["breakout_count"] for item in report["features"]["title_style"]}
    assert styles["question"] == 1


def test_non_numeric_reads_and_shares_do_not_crash():
    rows = [
        {"article": f"a{i}.md", "title": f"标题{i}", "platform": "wechat", "reads": 100, "shares": 1}
        for i in range(4)
    ]
    rows.append({"article": "dirty1.md", "title": "脏数据一", "platform": "wechat", "reads": "N/A", "shares": 2})
    rows.append({"article": "dirty2.md", "title": "脏数据二", "platform": "wechat", "reads": "bad", "shares": "none"})
    report = compute_outlier_attribution(rows)
    assert report["sufficient"] is True
    assert report["sample_count"] == 5
    by_art = {row["article"]: row for row in report["outliers"]}
    assert by_art["dirty1.md"]["metric_value"] == 10.0
    assert by_art["dirty1.md"]["title"] == "脏数据一"
    assert "dirty2.md" not in by_art
