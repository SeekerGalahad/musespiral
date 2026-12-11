"""D1-M1：确认闸、样本不足零模型、提案不改文风、勾选后才保存。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from musespiral.jobs.store import JobStore
from musespiral.services import provenance_service, voice_diff_service
from musespiral.services.book.store import create_book
from musespiral.studio.quality_actions import provenance_payload
from musespiral.studio.security import _HttpError, _StudioContext
from musespiral.studio.voice_actions import ROUTES, voice_payload


def _session(root: Path, slug: str, pairs: list[tuple[str, str]]) -> None:
    folder = root / f"{slug}.compose"
    (folder / "rounds").mkdir(parents=True)
    blocks = []
    decisions = []
    for index, (before, after) in enumerate(pairs, start=1):
        block_id = f"b{index}"
        blocks.append({"id": block_id, "kind": "para", "text": before, "origin": "ai"})
        decisions.append({"block": block_id, "action": "adopt_edited", "text": after})
    (folder / "session.json").write_text(
        json.dumps({"rounds": [{"n": 1, "blocks": blocks}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    (folder / "rounds" / "1.decisions.json").write_text(
        json.dumps(decisions, ensure_ascii=False),
        encoding="utf-8",
    )


def _five(root: Path) -> None:
    _session(root, "alpha", [("值得注意", "改过")] * 3)
    _session(root, "beta", [("值得注意", "改过")] * 2)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(folder))
    return folder


def test_distill_requires_confirm(tmp_path: Path, home: Path) -> None:
    del home
    ctx = _StudioContext(root=tmp_path / "articles")
    ctx.root.mkdir()
    with pytest.raises(_HttpError) as caught:
        ROUTES["/api/voice/distill"](ctx, {})
    assert caught.value.code == 400


def test_few_samples_skip_model_and_proposal(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    _session(root, "alpha", [("值得注意", "改过")])
    calls = {"n": 0}

    def _chat(_text: str) -> str:
        calls["n"] += 1
        return "{}"

    preview = voice_diff_service.generate_distill_proposal(root, chat_fn=_chat, home_dir=home)
    assert preview["sufficient"] is False
    assert calls["n"] == 0
    assert not (home / "voice_proposals").exists()
    assert not (home / "VOICE.md").exists()
    ctx = _StudioContext(root=root)
    out = ROUTES["/api/voice/distill"](ctx, {"confirm": True})
    assert out["ok"] is True and out["sufficient"] is False
    assert "job_id" not in out


def test_five_samples_proposal_does_not_touch_voice_until_save(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    _five(root)
    calls = {"n": 0}

    def _chat(_text: str) -> str:
        calls["n"] += 1
        return '{"rhetoric":["另外一句"],"extra_blacklist":[]}'

    made = voice_diff_service.generate_distill_proposal(root, chat_fn=_chat, home_dir=home, use_ai=True)
    assert calls["n"] == 1
    assert made["sufficient"] is True
    assert not (home / "VOICE.md").exists()
    proposal = made["proposal"]
    blacklist = next(item for item in proposal["items"] if item["value"] == "值得注意")
    ctx = _StudioContext(root=root)
    saved = ROUTES["/api/voice/save"](ctx, {
        "confirm": True,
        "proposal_id": proposal["id"],
        "accepted_ids": [blacklist["id"]],
    })
    assert saved["ok"] is True
    text = (home / "VOICE.md").read_text(encoding="utf-8")
    assert "值得注意" in text
    assert "另外一句" not in text


def test_bad_proposal_id_is_400_and_missing_is_soft(tmp_path: Path, home: Path) -> None:
    del home
    ctx = _StudioContext(root=tmp_path)
    with pytest.raises(_HttpError) as caught:
        ROUTES["/api/voice/save"](ctx, {"confirm": True, "proposal_id": "../secret", "accepted_ids": ["bl1"]})
    assert caught.value.code == 400
    missing = ROUTES["/api/voice/save"](ctx, {"confirm": True, "proposal_id": "absent", "accepted_ids": ["bl1"]})
    assert missing["ok"] is False


def test_running_job_is_reused(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    _five(root)
    (home / "jobs.jsonl").write_text(
        json.dumps({"id": "jobexist", "kind": "voice_distill", "status": "queued", "params": {}}) + "\n",
        encoding="utf-8",
    )
    out = ROUTES["/api/voice/distill"](_StudioContext(root=root), {"confirm": True, "use_ai": False})
    assert out["job_id"] == "jobexist"
    assert [job["id"] for job in JobStore().list(limit=None) if job.get("kind") == "voice_distill"] == ["jobexist"]


def test_article_without_compose_has_no_fake_ratio(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    article = root / "plain.md"
    article.write_text("这是一段手写正文。", encoding="utf-8")
    report = provenance_service.build_article_provenance(root, article, home_dir=home)
    assert report["evidence_level"] == "version_only"
    assert report["human_ratio"] is None
    assert "%" not in report["disclosure_footnote"]
    assert "无人机" not in report["disclosure_footnote"]
    assert "人机占比" not in report["disclosure_footnote"]
    ctx = _StudioContext(root=root)
    via = provenance_payload(ctx, {"target_type": ["article"], "target": ["plain.md"]})
    assert via["evidence_level"] == "version_only"


def test_empty_book_provenance(tmp_path: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    create_book(root, "demo", "空书")
    report = provenance_service.build_book_provenance(root, "demo")
    assert report["ok"] is True
    assert report["chapters_total"] == 0
    with pytest.raises(_HttpError) as caught:
        provenance_payload(_StudioContext(root=root), {"target_type": ["nope"], "target": ["demo"]})
    assert caught.value.code == 400


def test_voice_get_includes_preview(tmp_path: Path, home: Path) -> None:
    del home
    root = tmp_path / "articles"
    root.mkdir()
    _session(root, "alpha", [("值得注意", "改过")])
    payload = voice_payload(_StudioContext(root=root), {})
    assert payload["ok"] is True
    assert payload["diff_signals_preview"]["sample_count"] == 1
    assert payload["personas_list"]


def test_provenance_service_edited_length_and_outline_all_rounds(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    article = root / "essay.md"
    article.write_text("终稿正文", encoding="utf-8")
    folder = root / "essay.compose"
    (folder / "rounds").mkdir(parents=True)
    (folder / "outline.json").write_text(
        json.dumps({"sections": [{"id": "s1", "status": "expanded"}, {"id": "s2", "status": "expanded"}]}),
        encoding="utf-8",
    )
    (folder / "session.json").write_text(
        json.dumps({
            "rounds": [
                {"n": 1, "blocks": [{"id": "b1", "origin": "ai", "text": "短"}]},
                {"n": 2, "blocks": [{"id": "b1", "origin": "ai", "text": "保留字数十个字啦啦啦"}]},
            ]
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    edited_text = "人工彻底重写后的第一段内容共二十字呀呀"
    (folder / "rounds" / "1.decisions.json").write_text(
        json.dumps([{"block": "b1", "action": "adopt_edited", "text": edited_text}], ensure_ascii=False),
        encoding="utf-8",
    )
    (folder / "rounds" / "2.decisions.json").write_text(
        json.dumps([{"block": "b1", "action": "keep"}], ensure_ascii=False),
        encoding="utf-8",
    )
    report = provenance_service.build_article_provenance(root, article, home_dir=home)
    bd = report["block_breakdown"]
    assert bd["edited"] == len(edited_text)
    assert bd["ai_kept"] == len("保留字数十个字啦啦啦")
    assert report["human_ratio"] == bd["edited_ratio"]
    assert report["human_ratio"] > 60.0


def test_book_provenance_bad_pov_and_adopted_candidate_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from musespiral.core.tree.model import NodeMeta
    from musespiral.services.book.store import create_node

    root = tmp_path / "articles"
    root.mkdir()
    create_book(root, "novel", "测试长篇")
    node = create_node(root, "novel", None, NodeMeta(id="", kind="chapter", title="第一章"))
    node_id = node["node_id"]
    book_dir = root / "novel.book"
    cand_text = "夜雨拍打在青石板上，他推开了客栈木门。"
    (book_dir / "nodes" / f"{node_id}.md").write_text(f"---\ntitle: 第一章\n---\n\n{cand_text}\n", encoding="utf-8")
    cand_dir = book_dir / "state" / "candidates"
    cand_dir.mkdir(parents=True, exist_ok=True)
    (cand_dir / f"{node_id}-b1-20261210-120000.md").write_text(cand_text, encoding="utf-8")
    (cand_dir / f"{node_id}-b1-20261210-120000.json").write_text(
        json.dumps({"node_id": node_id, "bid": "b1"}), encoding="utf-8",
    )
    disc_dir = cand_dir / "discarded"
    disc_dir.mkdir(parents=True, exist_ok=True)
    (disc_dir / f"{node_id}-b2-20261210-120001.md").write_text(cand_text, encoding="utf-8")
    (disc_dir / f"{node_id}-b2-20261210-120001.json").write_text(
        json.dumps({"node_id": node_id, "bid": "b2"}), encoding="utf-8",
    )
    monkeypatch.setattr(
        provenance_service,
        "audit_node",
        lambda _root, _slug, _nid: {"scenes": [{"sid": "s1", "flag": "SCENE_BAD_POV"}]},
    )
    report = provenance_service.build_book_provenance(root, "novel")
    assert report["adopted_candidate_chars"] == len(cand_text)
    assert report["pov_guarded_chapters"] == 0
    assert report["pov_audit_summary"]["unprotected"] == 1


def test_distill_articles_mode_calls_voice_service(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from musespiral.services import voice_service
    from musespiral.studio import actions as studio_actions

    root = tmp_path / "articles"
    root.mkdir()
    names = []
    for i in range(3):
        p = root / f"art{i}.md"
        p.write_text(f"# 标题{i}\n\n" + "这是一段用于文风蒸馏的测试正文。" * 10, encoding="utf-8")
        names.append(p.name)
    captured: dict[str, object] = {}

    def _fake_distill(article_paths, *, persona_id="custom", use_ai=True, home_dir=None):
        captured["paths"] = [Path(p).name for p in article_paths]
        captured["persona_id"] = persona_id
        captured["use_ai"] = use_ai
        return {"ok": True, "mode": "statistical_only", "markdown": "# VOICE"}

    def _sync_submit(_ctx, kind, params, body):
        result = body("job_sync")
        return {"ok": True, "job_id": "job_sync", "kind": kind, "params": params, "result": result}

    monkeypatch.setattr(voice_service, "distill_voice_from_articles", _fake_distill)
    monkeypatch.setattr(studio_actions, "_submit", _sync_submit)

    ctx = _StudioContext(root=root)
    out = ROUTES["/api/voice/distill"](ctx, {
        "confirm": True,
        "mode": "articles",
        "article_paths": names,
        "use_ai": False,
        "persona_id": "col",
    })
    assert out["ok"] is True and out["sufficient"] is True
    assert captured == {"paths": names, "persona_id": "col", "use_ai": False}

    with pytest.raises(_HttpError) as bad:
        ROUTES["/api/voice/distill"](ctx, {"confirm": True, "mode": "articles", "article_paths": ["art0.md"]})
    assert bad.value.code == 400


def test_save_voice_writes_timestamped_backup_and_rejects_unknown_ids_and_persona(
    tmp_path: Path, home: Path,
) -> None:
    from musespiral.core.style.voice import default_voice_profile, format_voice_markdown
    from musespiral.services import voice_service

    root = tmp_path / "articles"
    root.mkdir()
    _five(root)

    with pytest.raises(ValueError):
        voice_diff_service.generate_distill_proposal(root, persona_id="no_such_persona", use_ai=False, home_dir=home)

    md1 = format_voice_markdown(default_voice_profile())
    voice_service.save_voice_profile(md1, home_dir=home)
    saved2 = voice_service.save_voice_profile(md1 + "\n", home_dir=home)
    assert (home / "VOICE.md.bak").is_file()
    ts_baks = list(home.glob("VOICE.md.bak.*"))
    assert len(ts_baks) >= 1
    assert saved2["timestamped_backup_path"] == str(ts_baks[0])

    made = voice_diff_service.generate_distill_proposal(root, use_ai=False, home_dir=home)
    pid = made["proposal_id"]
    ctx = _StudioContext(root=root)
    with pytest.raises(_HttpError) as caught:
        ROUTES["/api/voice/save"](ctx, {
            "confirm": True,
            "proposal_id": pid,
            "accepted_ids": ["unknown_id_999"],
        })
    assert caught.value.code == 400
    prop_data = json.loads((home / "voice_proposals" / f"{pid}.json").read_text(encoding="utf-8"))
    assert prop_data["status"] == "open"


def test_diff_prompt_injects_context_nested_backups_and_skips_identical_edits(
    tmp_path: Path, home: Path,
) -> None:
    from musespiral.infra.storage.filesystem import backup_article

    root = tmp_path / "articles"
    root.mkdir()
    # Identical adopt_edited should not be counted
    _session(root, "same", [("原样不变", "原样不变"), ("原样不变2", "原样不变2")])
    sig_same = voice_diff_service.collect_diff_signals(root, home_dir=home)
    assert sig_same["sample_count"] == 0

    # Nested markdown backup should be discovered via rglob
    nested_dir = root / "nested" / "sub"
    nested_dir.mkdir(parents=True)
    nested_md = nested_dir / "post.md"
    nested_md.write_text("旧版正文含套话", encoding="utf-8")
    backup_article(nested_md)
    nested_md.write_text("新版正文已改写", encoding="utf-8")
    sig_nested = voice_diff_service.collect_diff_signals(root, home_dir=home)
    assert sig_nested["sample_count"] == 1

    # Add 5 real compose samples + discard note + habits.json and verify prompt injection
    _session(root, "alpha", [("旧词替换 值得注意", "新词替换 改过")] * 3)
    _session(root, "beta", [("旧词替换 值得注意", "新词替换 改过")] * 2)
    (root / "alpha.compose" / "feedback.jsonl").write_text(
        json.dumps({"direction": "少写空话多举例子"}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (home / "habits.json").write_text(
        json.dumps([{"rule": "每段不超过三行"}], ensure_ascii=False),
        encoding="utf-8",
    )
    seen_prompt: dict[str, str] = {}

    def _capture_chat(prompt: str) -> str:
        seen_prompt["text"] = prompt
        return '{"rhetoric":["短句优先"],"extra_blacklist":[]}'

    made = voice_diff_service.generate_distill_proposal(root, use_ai=True, chat_fn=_capture_chat, home_dir=home)
    assert made["sufficient"] is True
    assert "少写空话多举例子" in seen_prompt["text"]
    assert "每段不超过三行" in seen_prompt["text"]
    assert "旧词" in seen_prompt["text"] or "值得注意" in seen_prompt["text"]
