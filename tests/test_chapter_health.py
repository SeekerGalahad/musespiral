"""Phase 5B · Slice B3 (HR-03) 零 LLM 章节实时一致性与伏笔体检单测。"""
from __future__ import annotations

from musespiral.core.fiction.chapter_health import check_chapter_health


def test_chapter_health_detects_entities_hooks_and_deceased_reappear():
    cards = [
        {"id": "c1", "name": "林渊", "aliases": ["阿渊"], "status": "active"},
        {"id": "c2", "name": "周明", "aliases": ["老周"], "status": "deceased"},
    ]
    hooks = [
        {"id": "h1", "title": "青铜古镜的来历", "status": "open", "overdue": True, "age_chapters": 9},
        {"id": "h2", "title": "地下密室钥匙", "status": "open", "overdue": False, "age_chapters": 6},
        {"id": "h3", "title": "已回收的旧伏笔", "status": "resolved", "overdue": True, "age_chapters": 12},
    ]
    text = (
        "林渊推开石门，看见沈清歌说道：「这里就是入口。」\n"
        "沈清歌转身看向墙上的壁画，沈清歌低声道：「注意脚下。」\n"
        "周明走上前，递给林渊一把长刀。\n"
        "林渊摸了摸怀里的青铜古镜的来历线索。\n"
    )
    res = check_chapter_health(text, cards=cards, hooks=hooks)

    # 1. Unregistered recurring entity detected; known entity ignored
    ent_names = [e["name"] for e in res["new_entities"]]
    assert "沈清歌" in ent_names
    assert "林渊" not in ent_names

    # 2. Overdue & aged open hooks surfaced; resolved hook ignored
    hook_ids = [h["id"] for h in res["hook_reminders"]]
    assert hook_ids == ["h1", "h2"]
    assert res["hook_reminders"][0]["severity"] == "warn"
    assert res["hook_reminders"][0]["mentioned_in_chapter"] is True
    assert res["hook_reminders"][1]["severity"] == "info"

    # 3. Deceased character reappearing outside flashback triggers alert
    assert len(res["consistency_alerts"]) == 1
    assert res["consistency_alerts"][0]["entity_name"] == "周明"
    assert res["consistency_alerts"][0]["kind"] == "deceased_reappear"
    assert res["summary"]["healthy"] is False


def test_chapter_health_ignores_flashback_mentions_of_deceased():
    cards = [
        {"id": "c2", "name": "周明", "status": "已故"},
    ]
    text = "林渊站在墓碑前，回忆起当年周明留下的遗言，心中一阵酸楚。"
    res = check_chapter_health(text, cards=cards, hooks=[])
    assert res["consistency_alerts"] == []
    assert res["summary"]["healthy"] is True
