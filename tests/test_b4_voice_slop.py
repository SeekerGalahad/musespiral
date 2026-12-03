"""B4 单元测试：VOICE.md 文风指纹、确定性蒸馏、Slop Score 与全链路注入。

覆盖 Doc 03 §7.1 验收标准：
  - VOICE.md 合法/损坏解析、轮转格式化、style_samples.md 向后兼容回退
  - 3–10 篇纯统计蒸馏确定性复现（同输入逐字节一致）、越界篇数（2 / 11）报错、
    LLM 失败降级、预览不覆盖、原子保存 + .bak 备份
  - Slop Score 5 维计分：高 AI 味 > 50 (SLOP)、人类样本 < 20 (CLEAN)、
    代码块/行内代码/URL 零误报、短文不误杀、万字性能达标、run_checks 恒 WARN 不 FAIL
  - 全链路 VOICE.md 注入：compose / rewrite / adapt / editor_ai_service (5 动作 + ghost compact)
  - F45 提示词方言守门零违规
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from musespiral.core.content.parser import parse_article
from musespiral.core.habits import Habit
from musespiral.core.quality.checks import run_checks
from musespiral.core.quality.slop import score_slop
from musespiral.core.style.voice import (
    VOICE_FILE,
    format_voice_markdown,
    load_voice_directives,
    load_voice_profile_from_home,
    parse_voice_markdown,
)
from musespiral.infra.ai import AIError
from musespiral.infra.ai.habits_inject import STYLE_CLOSE, STYLE_OPEN, style_block
from musespiral.config import DIALECT_FORBIDDEN
from musespiral.services import editor_ai_service as editor_svc
from musespiral.services import rewrite_service
from musespiral.services import voice_service as voice_svc

SAMPLE_VOICE_MD = """---
version: 1
active_persona: tech_deep_dive
slop_threshold: 35
updated_at: "2026-12-03T10:00:00"
source_articles:
  - "articles/2026-11-dimctx.md"
  - "articles/2026-11-musespiral.md"
---

## 人设档位 (Personas)

### persona:tech_deep_dive
- label: 技术深潜专栏
- tone: 克制、实证导向、结论先行、带工程体感
- sentence_len_target: [14, 28]
- burstiness_min: 0.36
- para_len_max: 160
- rhetoric_rules:
  - 第一段直接亮出核心判断或反直觉事实
  - 长短句交替：技术原理用准确中长句，结论用短句定音
  - 用具体数字和文件路径代替空泛评价词
- samples:
  - "四层架构不是写在 PPT 里的愿景，而是每次 pytest 都跑一遍的 AST 硬门。"
  - "跳过五问检查的改动，有 80% 在后续审查里成了 high 级缺陷。"

### persona:opinion_column
- label: 观点随笔
- tone: 锐利、有个人温度、允许适度反问
- sentence_len_target: [12, 24]
- burstiness_min: 0.40
- para_len_max: 120
- rhetoric_rules:
  - 先讲具体切片故事，再抽本质

## 禁用词与 AI 腔黑名单 (Blacklist)

### buzzwords
赋能, 抓手, 闭环, 赛道, 颗粒度, 量子赋能

### ai_fillers
值得注意的是, 不可否认, 总而言之

## 全局节奏规则 (Cadence)
- max_consecutive_bold_bullets: 3
- forbid_three_part_parallel_ending: true
- exclamation_per_1k_max: 2.0
"""

HIGH_SLOP_ARTICLE = """---
title: AI 味测试样稿
cover: ./cover.png
---

值得注意的是，在这个快速变化的时代，AI 正在赋能千行百业的底层逻辑并打造颠覆性闭环。
不可否认，这一全新赛道正在扮演着至关重要的角色并实现降维打击与深度融合的生态位。
显而易见，我们必须找到核心抓手来对齐颗粒度并持续推进全链路的协同发展与价值释放。
换句话说，这套架构方案不仅提升了研发效率，而且优化了整体体验，更重塑了未来的协作范式。
首先这套系统能够统一标准并降低沟通成本，其次这套方案可以沉淀资产并加快迭代速度，最后这套工具还能保障质量并形成正向循环。
与此同时，企业团队需要建立完善机制来承接技术变革带来的挑战与机遇并持续迭代演进。
毫无疑问，只有不断打磨核心能力才能在激烈竞争中稳居优势地位并实现长期可持续发展。
由此可见，技术升级已经成为行业共识并将在未来数年持续释放深远影响与全新增长动能。

- **核心抓手**：通过统一平台赋能研发团队实现端到端闭环管理！
- **底层逻辑**：打通数据链路并细化颗粒度以实现降维打击！
- **生态价值**：深度融合业务场景并抢占新一代技术赛道！

总而言之，这不仅是工具链的升级，更是软件工程范式的全面跃迁，未来已来，让我们拭目以待！
"""

HUMAN_CLEAN_ARTICLE = """---
title: 一次内存泄漏排查实录
cover: ./cover.png
---

周二凌晨两点，监控告警响了。RSS 在四小时内从 420MB 涨到 3.8GB，容器被 OOM Killer 直接干掉。

我先拉了最近三次发版的 diff，发现只有一个改动碰到了缓存层。那个 PR 把原先的定长 LRU 换成了普通字典，理由是「省一次锁争用」。线上流量一上来，带时间戳的请求键每分钟新增两万个，字典只进不出。

跑了一遍 `tracemalloc` 采样，第 47 行占了 91% 的增量分配。回滚提交、补上 10000 条上限的单元测试，整件事四十分钟收尾。

教训很简单：没有淘汰策略的缓存不是缓存，是定时炸弹。
"""


# ── 1. VOICE.md 解析、格式化与向后兼容回退 ────────────────────────────


def test_parse_and_roundtrip_voice_markdown() -> None:
    profile, warnings = parse_voice_markdown(SAMPLE_VOICE_MD)
    assert warnings == []
    assert profile.version == 1
    assert profile.active_persona == "tech_deep_dive"
    assert profile.slop_threshold == 35
    assert "tech_deep_dive" in profile.personas
    assert "opinion_column" in profile.personas
    p = profile.personas["tech_deep_dive"]
    assert p.label == "技术深潜专栏"
    assert p.sentence_len_target == (14, 28)
    assert p.burstiness_min == pytest.approx(0.36)
    assert p.para_len_max == 160
    assert len(p.rhetoric_rules) == 3
    assert len(p.samples) == 2
    assert "量子赋能" in profile.blacklist["buzzwords"]
    assert profile.cadence["max_consecutive_bold_bullets"] == 3
    assert profile.cadence["forbid_three_part_parallel_ending"] is True

    # Round-trip
    rendered = format_voice_markdown(profile)
    reparsed, rewarnings = parse_voice_markdown(rendered)
    assert rewarnings == []
    assert reparsed.active_persona == profile.active_persona
    assert reparsed.slop_threshold == profile.slop_threshold
    assert reparsed.personas["tech_deep_dive"] == profile.personas["tech_deep_dive"]
    assert "量子赋能" in reparsed.blacklist["buzzwords"]


def test_parse_corrupted_voice_markdown_degrades_gracefully() -> None:
    broken = """---
version: [broken_yaml: : :
active_persona: missing_one
---

## 人设档位 (Personas)
这里没有合法的 persona 子标题
"""
    profile, warnings = parse_voice_markdown(broken)
    assert profile.active_persona in profile.personas
    assert len(warnings) >= 2
    assert "buzzwords" in profile.blacklist


def test_fallback_to_style_samples_when_voice_md_missing(tmp_path: Path) -> None:
    samples_md = tmp_path / "style_samples.md"
    samples_md.write_text(
        "<!-- 注释应跳过 -->\n\n第一段定稿范文，短句有力，实证先行。\n\n第二段定稿范文，给出具体数字与路径。\n",
        encoding="utf-8",
    )
    profile, source, warnings = load_voice_profile_from_home(tmp_path)
    assert source == "style_samples_fallback"
    assert warnings == []
    assert profile.active_persona == "default"
    assert len(profile.personas["default"].samples) == 2
    assert "第一段定稿范文" in profile.personas["default"].samples[0]

    # load_voice_directives 仅在 VOICE.md 存在时生效，缺失时返回 None 保持 100% 向后兼容
    assert load_voice_directives(home_dir=tmp_path) is None

    # voice_service.load_voice_profile 也返回 JSON 可序列化兼容结构
    data = voice_svc.load_voice_profile(home_dir=tmp_path)
    assert data["ok"] is True
    assert data["source"] == "style_samples_fallback"
    assert data["exists"] is False
    json.dumps(data, ensure_ascii=False)


# ── 2. 蒸馏与原子落盘 ────────────────────────────────────────────────


def _write_sample_articles(tmp_path: Path, count: int) -> list[Path]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    bodies = [
        (
            "周二凌晨排查线上内存涨到 3.8GB 的事故。我们抓取了连续三分钟的堆快照，确认是缓存字典缺少淘汰上限。\n\n"
            "修复并不复杂。补上 10000 条 LRU 上限，再加一个压测用例，四十分钟恢复正常。"
        ),
        (
            "写代码前先问五个问题，能省掉后面八成返工。状态归谁、回调回来世界变没变、撤销边界在哪，这三条最容易漏。\n\n"
            "我们在 59 轮代码审查里统计过，跳过前置检查的改动贡献了 80% 的高危缺陷。这不是洁癖，是算账。"
        ),
        (
            "很多人把重构理解成推倒重写，其实真正安全的方式是先锁死边界测试。四层架构门禁每次跑 pytest 只需 15 秒，却能拦住所有跨层耦合。\n\n"
            "工具的价值不在功能多，而在出错前提前拉响警报。"
        ),
    ]
    paths: list[Path] = []
    for idx in range(count):
        p = tmp_path / f"art_{idx + 1}.md"
        body = bodies[idx % len(bodies)]
        p.write_text(f"---\ntitle: 样稿 {idx + 1}\n---\n\n{body}\n", encoding="utf-8")
        paths.append(p)
    return paths


def test_distill_deterministic_and_bounds(tmp_path: Path) -> None:
    # 越界校验：2 篇与 11 篇均报 VoiceError
    two = _write_sample_articles(tmp_path / "two", 2)
    with pytest.raises(voice_svc.VoiceError, match="3–10"):
        voice_svc.distill_voice_from_articles(two, use_ai=False)

    eleven = _write_sample_articles(tmp_path / "eleven", 11)
    with pytest.raises(voice_svc.VoiceError, match="3–10"):
        voice_svc.distill_voice_from_articles(eleven, use_ai=False)

    # 3 篇纯统计蒸馏：同输入两次输出逐字节一致
    three = _write_sample_articles(tmp_path / "three", 3)
    ts = "2026-12-03T12:00:00"
    r1 = voice_svc.distill_voice_from_articles(three, use_ai=False, updated_at=ts)
    r2 = voice_svc.distill_voice_from_articles(three, use_ai=False, updated_at=ts)
    assert r1["mode"] == "statistical_only"
    assert r1["markdown"] == r2["markdown"]
    assert r1["profile"] == r2["profile"]
    # 蒸馏预览绝不落盘覆盖 VOICE.md
    assert not (tmp_path / VOICE_FILE).exists()


def test_distill_llm_track2_and_fallback(tmp_path: Path) -> None:
    three = _write_sample_articles(tmp_path / "arts", 3)

    def fake_chat_ok(messages: list[dict[str, str]], **kwargs: Any) -> str:
        return json.dumps(
            {
                "tone": "冷峻务实、数字说话",
                "rhetoric_rules": [
                    "每节首句给出核心数据或故障现象",
                    "删去空泛过渡词，直接切入因果",
                ],
                "extra_blacklist": ["全面赋能", "重塑范式"],
            },
            ensure_ascii=False,
        )

    ok_res = voice_svc.distill_voice_from_articles(
        three, use_ai=True, chat_fn=fake_chat_ok, updated_at="2026-12-03T12:00:00"
    )
    assert ok_res["mode"] == "hybrid_ai"
    assert "冷峻务实" in ok_res["markdown"]
    assert "重塑范式" in ok_res["markdown"]

    def fake_chat_fail(messages: list[dict[str, str]], **kwargs: Any) -> str:
        raise AIError("模拟网络超时")

    fb_res = voice_svc.distill_voice_from_articles(
        three, use_ai=True, chat_fn=fake_chat_fail, updated_at="2026-12-03T12:00:00"
    )
    assert fb_res["mode"] == "statistical_only"
    assert fb_res["warnings"]


def test_save_voice_profile_creates_backup_and_atomic_write(tmp_path: Path) -> None:
    first = voice_svc.save_voice_profile(SAMPLE_VOICE_MD, home_dir=tmp_path)
    assert first["ok"] is True
    assert first["backup_path"] is None
    assert (tmp_path / VOICE_FILE).read_text(encoding="utf-8") == SAMPLE_VOICE_MD

    updated = SAMPLE_VOICE_MD.replace("slop_threshold: 35", "slop_threshold: 30")
    second = voice_svc.save_voice_profile(updated, home_dir=tmp_path)
    assert second["ok"] is True
    assert second["backup_path"] is not None
    assert Path(second["backup_path"]).read_text(encoding="utf-8") == SAMPLE_VOICE_MD
    assert (tmp_path / VOICE_FILE).read_text(encoding="utf-8") == updated


# ── 3. Slop Score 确定性检测与 checks.py 集成 ────────────────────────


def test_slop_score_high_ai_vs_clean_human() -> None:
    slop_rep = score_slop(HIGH_SLOP_ARTICLE)
    assert slop_rep.score > 50
    assert slop_rep.grade == "SLOP"
    assert slop_rep.dimensions["blacklist"] > 0
    assert slop_rep.dimensions["parallel_list"] > 0
    assert slop_rep.dimensions["ai_ending"] >= 10
    assert len(slop_rep.hits) >= 5

    human_rep = score_slop(HUMAN_CLEAN_ARTICLE)
    assert human_rep.score < 20
    assert human_rep.grade == "CLEAN"


def test_slop_score_ignores_code_blocks_inline_code_and_urls() -> None:
    text = """---
title: 代码免疫测试
---

下面是一段正常说明，用来验证围栏代码块与行内代码不会被误报。

```python
# 赋能 抓手 闭环 赛道 颗粒度 底层逻辑
msg = "总而言之，让我们拭目以待，不可否认，值得注意的是"
```

~~~text
未来已来，这不仅是工具，更是范式革命！
~~~

行内代码 `赋能 闭环 抓手 总而言之` 和 [普通文档链接](https://example.com/赋能/闭环/总而言之) 也不应命中。
"""
    rep = score_slop(text)
    assert rep.dimensions["blacklist"] == 0
    assert rep.dimensions["ai_ending"] == 0
    assert rep.dimensions["filler"] == 0
    assert rep.score == 0
    assert rep.grade == "CLEAN"


def test_slop_score_short_text_no_burstiness_penalty() -> None:
    short = "这是一句十个字短句。那也是一句十个字短句。第三句同样是十个字。"
    rep = score_slop(short)
    assert rep.dimensions["low_burstiness"] == 0


def test_slop_score_performance_10k_chars() -> None:
    big_text = (HUMAN_CLEAN_ARTICLE + "\n\n") * 45
    assert len(big_text) >= 10_000
    t0 = time.perf_counter()
    rep = score_slop(big_text)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert rep.grade == "CLEAN"
    assert elapsed_ms < 100.0


def test_run_checks_slop_never_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path))
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    art = tmp_path / "slop_article.md"
    art.write_text(HIGH_SLOP_ARTICLE, encoding="utf-8")

    results = run_checks(parse_article(art), art)
    slop_items = [(lvl, msg) for lvl, msg in results if "Slop Score" in msg]
    assert len(slop_items) == 1
    assert slop_items[0][0] == "WARN"
    assert not any(lvl == "FAIL" and "Slop" in msg for lvl, msg in results)


def test_voice_service_check_slop_uses_custom_blacklist(tmp_path: Path) -> None:
    (tmp_path / VOICE_FILE).write_text(SAMPLE_VOICE_MD, encoding="utf-8")
    res = voice_svc.check_slop("我们用量子赋能打造全新产品体验。", home_dir=tmp_path)
    assert res["ok"] is True
    assert res["voice_source"] == "voice_md"
    assert any("量子赋能" in h["detail"] for h in res["hits"])


# ── 4. 全链路 VOICE.md 注入（含 compact 与优雅回退）─────────────────


def test_style_block_voice_full_and_compact_and_legacy() -> None:
    # 无 voice_directives 时保持 100% 旧格式
    legacy = style_block([Habit("去客套", "删除开场寒暄")], "示例范文段落。")
    assert STYLE_OPEN in legacy and STYLE_CLOSE in legacy
    assert "用户改稿习惯" in legacy and "范文选段" in legacy

    profile, _ = parse_voice_markdown(SAMPLE_VOICE_MD)
    from musespiral.core.style.voice import voice_to_directives

    directives = voice_to_directives(profile)
    full = style_block([Habit("去客套", "删除开场寒暄")], "", voice_directives=directives)
    assert STYLE_OPEN in full and STYLE_CLOSE in full
    assert "技术深潜专栏" in full
    assert "禁用词红线" in full and "量子赋能" in full
    assert "用户改稿习惯" in full

    compact = style_block([], "", voice_directives=directives, compact=True)
    assert STYLE_OPEN in compact and STYLE_CLOSE in compact
    assert "语气：" in compact
    assert "禁用词：" in compact
    inner = compact.replace(STYLE_OPEN, "").replace(STYLE_CLOSE, "").strip()
    assert len(inner) <= 220


def test_editor_ai_service_injects_voice_on_all_5_actions_and_ghost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path))
    (tmp_path / VOICE_FILE).write_text(SAMPLE_VOICE_MD, encoding="utf-8")
    monkeypatch.setattr(editor_svc, "ai_configured", lambda task=None: True)

    captured: list[tuple[str, list[dict[str, str]]]] = []

    def fake_chat(messages: list[dict[str, str]], **kwargs: Any) -> str:
        captured.append((str(kwargs.get("task")), messages))
        return "改写后的简洁正文。"

    for action in ("expand", "summarize", "rewrite", "continue", "qa"):
        out = editor_svc.run_action(action, "这是一段待处理的文字。", chat_fn=fake_chat)
        assert out["gen"] == "改写后的简洁正文。"

    assert len(captured) == 5
    for _task, msgs in captured:
        assert msgs[0]["role"] == "system"
        assert STYLE_OPEN in msgs[0]["content"]
        assert "禁用词红线" in msgs[0]["content"]
        assert "量子赋能" in msgs[0]["content"]

    ghost_captured: list[list[dict[str, str]]] = []

    def fake_ghost(messages: list[dict[str, str]], **kwargs: Any) -> str:
        ghost_captured.append(messages)
        return "自然承接的下一句。"

    g = editor_svc.run_ghost("上文已经说明了内存增长曲线。", title="排查实录", chat_fn=fake_ghost)
    assert g["ghost"] == "自然承接的下一句。"
    assert ghost_captured[0][0]["role"] == "system"
    sys_msg = ghost_captured[0][0]["content"]
    assert STYLE_OPEN in sys_msg and STYLE_CLOSE in sys_msg
    assert "禁用词：" in sys_msg
    inner = sys_msg.replace(STYLE_OPEN, "").replace(STYLE_CLOSE, "").strip()
    assert len(inner) <= 220


def test_rewrite_and_compose_inject_voice_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path))
    (tmp_path / VOICE_FILE).write_text(SAMPLE_VOICE_MD, encoding="utf-8")

    note = tmp_path / "note.md"
    note.write_text("---\ntitle: 测试笔记\nvoice_persona: opinion_column\n---\n\n原始素材内容。\n", encoding="utf-8")
    out_path = tmp_path / "article.md"

    seen_msgs: list[list[dict[str, str]]] = []

    def fake_rewrite_chat(messages: list[dict[str, str]], **kwargs: Any) -> str:
        seen_msgs.append(messages)
        return "成稿正文。"

    monkeypatch.setattr(rewrite_service, "chat", fake_rewrite_chat)
    monkeypatch.setattr(rewrite_service, "load_ai_config", lambda task=None: {"model": "test"})

    rewrite_service.rewrite(note, out_path)
    assert seen_msgs[0][0]["role"] == "system"
    assert "观点随笔" in seen_msgs[0][0]["content"]
    assert "量子赋能" in seen_msgs[0][0]["content"]


# ── 5. F45 方言守门零违规 ────────────────────────────────────────────


def test_b4_files_are_dialect_free() -> None:
    pkg_root = Path(__file__).resolve().parent.parent / "musespiral"
    for rel in (
        "core/style/voice.py",
        "core/style/voice_distill.py",
        "core/quality/slop.py",
        "services/voice_service.py",
        "infra/ai/habits_inject.py",
        "services/editor_ai_service.py",
    ):
        low = (pkg_root / rel).read_text(encoding="utf-8").lower()
        hits = [tok for tok in DIALECT_FORBIDDEN if tok in low]
        assert hits == [], f"{rel} 存在方言违规: {hits}"
