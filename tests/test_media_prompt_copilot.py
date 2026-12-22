"""AI 起草 / 打磨 copilot 测试（W3，设计 §九 的 `tests/test_media_prompt_copilot.py` 行）。

覆盖：两个任务键的消息组装、坏 JSON、预算超限、换一批旁路缓存（`chat_fn=` 注入，
沿用 test_ai_gateway.py 的假件做法）、未配置时的可读错误；另把任务书 §三 W3 的两条
验收钉成断言——**草稿不落盘**、**模板过方言守门**。HTTP 面在 test_media_prompt_http.py。

缓存这条线的三个断言互为对照，缺一条都会让「换一批等于没换」的回归静默通过：
  ① 起草首调 `cache=True`——同一想法重放命中、不再调模型（证明缓存确实在路径上）；
  ② 换一批 / 打磨时 gateway 的旁路开关为真（直接证据，不靠推断）；
  ③ 缓存里**已有**同 key 条目时，换一批 / 打磨仍真调模型、拿回的是模型的新稿
     （行为证据：把 `bypass_cache()` 或 `cache=False` 改掉任一处都会红）。

隔离：`MUSESPIRAL_HOME` 指向 tmp_path（ai.json / 缓存 / 台账 / 预算 / 提示词库全部落在
临时目录），用例绝不读写真实 `~/.musespiral`。
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from musespiral.core.prompts import copilot_schema as schema
from musespiral.core.prompts.dialects import negative_policy
from musespiral.infra import media_prompt_store as store
from musespiral.infra.ai import AIError, TASKS, budget, cache, gateway
from musespiral.infra.ai import prompts as ai_prompts
from musespiral.infra.ai import profiles as ai_profiles
from musespiral.infra.ai.gateway import BudgetExceeded
from musespiral.services import media_prompt_copilot as copilot
from musespiral.services.media_prompt_service import MediaPromptError, MediaPromptInputError

IDEA = "一只在窗边晒太阳的橘猫"


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


@pytest.fixture
def ai_on(_isolate_home: Path) -> Path:
    """已配置一个对话档案（两个任务键都没配路由 → 都走 default）。"""
    (_isolate_home / "ai.json").write_text(
        json.dumps({
            "default": "local",
            "profiles": {"local": {"base_url": "http://127.0.0.1:9/v1", "api_key": "", "model": "mock"}},
            "routing": {},
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    return _isolate_home


class Spy:
    """gateway 形态假件（签名=client.chat）：记录每次调用，按序返回预设回复。

    `bypass` 取调用那一刻 gateway 的旁路开关——「换一批走 bypass_cache」的直接证据。
    """

    def __init__(self, *replies: str):
        assert replies, "Spy 至少要一个预设回复"
        self._replies = list(replies)
        self.calls: list[dict] = []

    def __call__(self, messages, *, task, temperature=0.6, timeout=120, profile=None, model=None):
        self.calls.append({
            "task": task,
            "temperature": temperature,
            "roles": [message["role"] for message in messages],
            "content": messages[0]["content"],
            "bypass": gateway._bypass_cache.get(),
        })
        return self._replies[min(len(self.calls) - 1, len(self._replies) - 1)]


def _compose_json(count: int = 3) -> str:
    return json.dumps(
        {"candidates": [
            {"title": f"候选{index}", "body": f"画面{index}：晨光里的小猫", "negative": ""}
            for index in range(1, count + 1)
        ]},
        ensure_ascii=False,
    )


REFINE_JSON = json.dumps({
    "critique": ["没写构图", "光线含糊", "风格不明确"],
    "candidates": [{"title": "改写版", "body": "改写后的画面", "negative": "水印"}],
}, ensure_ascii=False)


def _seed_cache(text: str, **call_kwargs) -> None:
    """按 draft 将要用的同一组 key 分量，预先往缓存里写一条 `text`。"""
    gateway.chat_policed(call_kwargs.pop("messages"), cache=True, chat_fn=lambda *a, **k: text, **call_kwargs)


# ── 任务键与守门登记 ────────────────────────────────────────────────


def test_two_task_keys_are_registered_and_overridable() -> None:
    """两键在 TASKS 白名单内（routing / prompts.d 覆盖 / 预算自动继承），且与方式一一对应。"""
    assert "prompt_compose" in TASKS and "prompt_refine" in TASKS
    assert set(schema.TASKS.values()) == {"prompt_compose", "prompt_refine"}
    assert set(ai_prompts.prompt_tasks()) >= set(schema.TASKS.values())


def test_copilot_file_is_in_dialect_scan_and_clean(tmp_path: Path) -> None:
    """模板过方言守门：服务文件登记在扫描面内、现网零违规；红绿对拍证明登记不是空转。"""
    from test_architecture import DIALECT_SCAN_FILES, dialect_violations, scan_prompt_dialect

    from musespiral.config import DIALECT_FORBIDDEN

    assert "services/media_prompt_copilot.py" in DIALECT_SCAN_FILES
    source = Path(copilot.__file__).read_text(encoding="utf-8")
    assert dialect_violations("services/media_prompt_copilot.py", source) == []
    for task, template in copilot.DEFAULT_PROMPTS.items():
        lowered = template.lower()
        assert not [token for token in DIALECT_FORBIDDEN if token in lowered], task
        assert "{{input}}" in template and "JSON" in template, task  # 协议与插槽都在模板里

    # 红：同一扫描函数对登记路径上的违规样本必须报出来
    pkg = tmp_path / "pkg"
    (pkg / "services").mkdir(parents=True)
    (pkg / "services" / "media_prompt_copilot.py").write_text(
        '_T = "请模仿 gpt 的口吻"\n', encoding="utf-8"
    )
    violations = scan_prompt_dialect(pkg)
    assert any("services/media_prompt_copilot.py" in v and "gpt" in v for v in violations), violations


# ── 消息组装 ────────────────────────────────────────────────────────


def test_compose_message_carries_idea_count_lang_and_dialect_data() -> None:
    """一句话想法 / 候选数 / 语言进消息；模型差异以「目标模型说明」这份数据进消息。"""
    request = schema.normalize_request(mode="compose", idea=IDEA, count=2, lang="en")
    messages, effective = copilot.build_messages(
        request, negative_policy=negative_policy("flux-dev")
    )
    assert [message["role"] for message in messages] == ["user"]  # 单条 user，同 tag_service 形态
    content = messages[0]["content"]
    assert effective == copilot.DEFAULT_PROMPTS["prompt_compose"]
    assert content.startswith("你是图像生成提示词专家")
    assert f"【一句话想法】\n{IDEA}" in content
    assert "【候选数量】2" in content and "【输出语言】English" in content
    # 方言表的 hint 原文（数据）进了消息；服务文件自己不写任何模型名
    assert "【目标模型说明】负向提示：不支持。" in content
    assert negative_policy("flux-dev")["hint"] in content
    assert "{{input}}" not in content


def test_target_note_follows_the_three_states_and_tolerates_bad_input() -> None:
    assert copilot.target_note(None) == ""
    assert copilot.target_note("不是对象") == ""
    assert copilot.target_note({"negative": "supported", "hint": ""}) == "负向提示：支持。"
    assert copilot.target_note({"negative": "unknown", "hint": "尚未核实"}) == "负向提示：未核实。尚未核实"
    assert copilot.target_note({"negative": ["不可哈希"], "hint": None}) == "负向提示：未核实。"


def test_compose_message_without_dialect_data_has_no_target_section() -> None:
    request = schema.normalize_request(mode="compose", idea=IDEA)
    content = copilot.build_messages(request)[0][0]["content"]
    assert "【目标模型说明】" not in content
    assert f"【一句话想法】\n{IDEA}" in content and "【候选数量】3" in content and "【输出语言】中文" in content


def test_refine_message_carries_prompt_and_feedback() -> None:
    request = schema.normalize_request(mode="refine", prompt="一只猫", feedback="太暗了")
    content = copilot.build_messages(request)[0][0]["content"]
    assert "【当前提示词】\n一只猫" in content
    assert "【哪里不满意】\n太暗了" in content
    assert "【候选数量】1" in content and "【输出语言】中文" in content  # 打磨缺省一条改写版
    assert "【换一批】" not in content and "一句话想法" not in content


def test_reroll_note_and_feedback_are_added_only_when_asked() -> None:
    plain = copilot.build_messages(schema.normalize_request(mode="compose", idea=IDEA))[0][0]["content"]
    again = copilot.build_messages(
        schema.normalize_request(mode="compose", idea=IDEA, feedback="太复杂了", reroll=True)
    )[0][0]["content"]
    assert "【换一批】" not in plain and "【用户反馈】" not in plain
    assert "【换一批】用户没有采纳上一批候选" in again
    assert "【用户反馈】\n太复杂了" in again
    refined = copilot.build_messages(
        schema.normalize_request(mode="refine", prompt="一只猫", reroll=True)
    )[0][0]["content"]
    assert "【换一批】用户没有采纳上一版改写" in refined and "【用户反馈】" not in refined


def test_each_mode_ignores_the_other_modes_text() -> None:
    """切换方式后残留的旧值不发 400，也不进消息。"""
    composing = copilot.build_messages(
        schema.normalize_request(mode="compose", idea=IDEA, prompt="残留的旧正文")
    )[0][0]["content"]
    assert "残留的旧正文" not in composing
    refining = copilot.build_messages(
        schema.normalize_request(mode="refine", prompt="一只猫", idea="残留的旧想法")
    )[0][0]["content"]
    assert "残留的旧想法" not in refining


def test_prompts_d_override_replaces_template_and_invalidates_cache(ai_on: Path) -> None:
    """模板可被 prompts.d 覆盖：无槽位时数据块追加在末尾（不丢输入）；生效模板进缓存 key。"""
    request = schema.normalize_request(mode="compose", idea=IDEA)
    ai_prompts.save_override("prompt_compose", "自定义起草模板，不含槽位。")
    messages, effective = copilot.build_messages(request)
    assert effective == "自定义起草模板，不含槽位。"
    assert messages[0]["content"] == f"自定义起草模板，不含槽位。\n\n{copilot._block(request, None)}"

    ai_prompts.save_override("prompt_compose", "头部\n{{input}}\n尾部")
    messages, effective = copilot.build_messages(request)
    assert effective == "头部\n{{input}}\n尾部"
    head, rest = messages[0]["content"].split("\n", 1)
    assert head == "头部" and rest.endswith("\n尾部") and "【一句话想法】" in rest
    assert "{{input}}" not in messages[0]["content"]

    # 覆盖文件一改，同一想法的旧缓存自然失效（F79.1：生效模板进 template_sha）
    spy = Spy(_compose_json())
    copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)
    ai_prompts.save_override("prompt_compose", "再改一版模板")
    copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)
    assert len(spy.calls) == 2

    # 覆盖文件同样受方言守门：两个任务键都可覆盖，带模型名的模板都拒写
    for task in schema.TASKS.values():
        with pytest.raises(ValueError):
            ai_prompts.save_override(task, "请模仿 gpt-4 的口吻")


# ── 起草 / 打磨 ─────────────────────────────────────────────────────


def test_compose_uses_its_task_key_and_returns_normalized_candidates(ai_on: Path) -> None:
    spy = Spy(_compose_json())
    out = copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)
    assert spy.calls[0]["task"] == "prompt_compose" and spy.calls[0]["temperature"] == 0.8
    assert out["ok"] is True and "critique" not in out
    assert out["candidates"] == [
        {"title": f"候选{index}", "body": f"画面{index}：晨光里的小猫", "negative": ""}
        for index in (1, 2, 3)
    ]


def test_refine_uses_its_task_key_and_returns_critique(ai_on: Path) -> None:
    spy = Spy(REFINE_JSON)
    out = copilot.draft(mode="refine", prompt="一只猫", chat_fn=spy)
    assert spy.calls[0]["task"] == "prompt_refine" and spy.calls[0]["temperature"] == 0.5
    assert out == {
        "ok": True,
        "critique": ["没写构图", "光线含糊", "风格不明确"],
        "candidates": [{"title": "改写版", "body": "改写后的画面", "negative": "水印"}],
    }


def test_count_caps_the_result(ai_on: Path) -> None:
    spy = Spy(_compose_json(3))
    out = copilot.draft(mode="compose", idea=IDEA, count=1, chat_fn=spy)
    assert "【候选数量】1" in spy.calls[0]["content"]
    assert [candidate["title"] for candidate in out["candidates"]] == ["候选1"]


def _imports(path: Path) -> set[str]:
    """一个文件 import 到的模块名（相对导入按 `from ..infra import x` → `infra.x` 折算）。"""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names.add(module)
            names.update(f"{module}.{alias.name}" if module else alias.name for alias in node.names)
    return names


def test_drafts_never_touch_the_prompt_library(ai_on: Path) -> None:
    """草稿不落盘：起草、换一批、打磨跑完，提示词库目录都不该出现；服务层也不 import 存储。"""
    spy = Spy(_compose_json(), _compose_json(), REFINE_JSON)
    copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)
    copilot.draft(mode="compose", idea=IDEA, reroll=True, chat_fn=spy)
    copilot.draft(mode="refine", prompt="一只猫", chat_fn=spy)
    assert len(spy.calls) == 3
    assert store.record_paths() == []
    assert not store.prompts_dir().exists()
    imported = _imports(Path(copilot.__file__))
    assert not [name for name in imported if name.endswith(("media_prompt_store", "media_gen_service"))], imported


# ── 坏 JSON ────────────────────────────────────────────────────────


@pytest.mark.parametrize("reply", [
    "抱歉，我无法完成这个请求。",  # 根本不是 JSON
    "```json\n{\"candidates\": [{\"title\": \"截断\", \"body\": \"画面",  # 输出被截断
    "[]",  # 是 JSON 但不是对象
    "{\"result\": {\"candidates\": []}}",  # 缺 candidates
    "{\"candidates\": \"不是列表\"}",
    "{\"candidates\": []}",
    "{\"candidates\": [{\"title\": \"只有标题\", \"negative\": \"水印\"}]}",  # 每条都缺正文
    "{\"candidates\": [{\"prompt\": \"键名写错\"}]}",
])
def test_unusable_reply_is_a_business_failure_not_a_crash(ai_on: Path, reply: str) -> None:
    """坏结构按业务失败处理（200 + ok:false 的服务层形态），不是 5xx，也不落盘。"""
    with pytest.raises(MediaPromptError) as raised:
        copilot.draft(mode="compose", idea=IDEA, chat_fn=Spy(reply))
    assert isinstance(raised.value, ValueError) and not isinstance(raised.value, AIError)
    assert "AI" in str(raised.value) and len(str(raised.value)) <= 200
    assert store.record_paths() == []


def test_refine_without_critique_points_is_a_business_failure(ai_on: Path) -> None:
    for payload in (
        {"candidates": [{"body": "改写后的画面"}]},  # 缺 critique
        {"critique": [], "candidates": [{"body": "改写后的画面"}]},
        {"critique": ["", "  "], "candidates": [{"body": "改写后的画面"}]},
        {"critique": "一句话而不是列表", "candidates": [{"body": "改写后的画面"}]},
    ):
        with pytest.raises(MediaPromptError, match="改进点"):
            copilot.draft(mode="refine", prompt="一只猫", chat_fn=Spy(json.dumps(payload, ensure_ascii=False)))


def test_json_inside_code_fence_or_after_prose_is_accepted(ai_on: Path) -> None:
    """常见的好心包装不算坏 JSON：代码围栏、JSON 前后的说明文字都能取出对象。"""
    fenced = "好的，以下是候选：\n```json\n" + _compose_json(1) + "\n```\n希望有帮助。"
    out = copilot.draft(mode="compose", idea=IDEA, chat_fn=Spy(fenced))
    assert [candidate["title"] for candidate in out["candidates"]] == ["候选1"]
    assert copilot.extract_json("  {\"a\": 1}  ") == {"a": 1}


def test_core_validates_parsed_objects_without_touching_json() -> None:
    """core 侧只认已解析的对象（那一层不许 import json）；服务层负责原文 → 对象。"""
    with pytest.raises(schema.CopilotSchemaError, match="应是一个 JSON 对象"):
        schema.validate_reply([], mode="compose", count=3)
    with pytest.raises(schema.CopilotSchemaError, match="缺少 candidates"):
        schema.validate_reply({"critique": ["只有改进点"]}, mode="refine", count=1)
    parsed = {"candidates": [{"body": "画面甲"}]}
    assert schema.validate_reply(parsed, mode="compose", count=3) == {
        "candidates": [{"title": "", "body": "画面甲", "negative": ""}],
    }
    with pytest.raises(schema.CopilotSchemaError, match="没有返回内容"):
        copilot.extract_json("")
    with pytest.raises(schema.CopilotSchemaError, match="JSON 不完整"):
        copilot.extract_json('{"candidates": [{"body": "画面甲"}')


def test_candidates_are_filtered_deduped_capped_and_stripped_to_three_keys(ai_on: Path) -> None:
    """逐条候选从宽：坏条目跳过、正文重复只留首条、未知键不带出去、标题截到上限。"""
    payload = {
        "candidates": [
            "不是对象",
            {"title": "空正文", "body": "   "},
            {"title": "超长正文", "body": "长" * (schema.model.BODY_MAX_CHARS + 1)},
            {"title": "超长负向", "body": "可用", "negative": "负" * (schema.model.NEGATIVE_MAX_CHARS + 1)},
            {"title": "甲", "body": " 画面甲 ", "negative": "水印", "note": "未知键", "weight": 3},
            {"title": "甲的重复", "body": "画面甲"},
            {"title": "标" * 90, "body": "画面乙", "negative": 7},
            {"body": "画面丙"},
            {"title": "多出来的", "body": "画面丁"},
        ],
        "note": "顶层未知键",
    }
    out = copilot.draft(mode="compose", idea=IDEA, chat_fn=Spy(json.dumps(payload, ensure_ascii=False)))
    assert out["candidates"] == [
        {"title": "甲", "body": "画面甲", "negative": "水印"},
        {"title": "标" * schema.model.TITLE_MAX_CHARS, "body": "画面乙", "negative": ""},
        {"title": "", "body": "画面丙", "negative": ""},
    ]


def test_fewer_candidates_than_asked_are_still_accepted(ai_on: Path) -> None:
    """AI 只给了 1 条而要 3 条：照收（0 条才算失败）。"""
    out = copilot.draft(mode="compose", idea=IDEA, chat_fn=Spy(_compose_json(1)))
    assert len(out["candidates"]) == 1


# ── 预算超限 ────────────────────────────────────────────────────────


def test_budget_exceeded_is_readable_and_does_not_call_the_model(ai_on: Path) -> None:
    budget.save({"daily_calls": 1, "daily_out_chars": 200_000, "per_task": {}})
    spy = Spy(_compose_json())
    copilot.draft(mode="compose", idea="第一个想法", chat_fn=spy)
    with pytest.raises(BudgetExceeded) as raised:
        copilot.draft(mode="compose", idea="第二个想法", chat_fn=spy)
    message = str(raised.value)
    assert "prompt_compose" in message and "今日已用 1/上限 1 次" in message
    assert "musespiral ai budget" in message
    assert len(spy.calls) == 1, "超限时不得再调模型"
    assert store.record_paths() == []


def test_per_task_budget_applies_to_the_new_keys(ai_on: Path) -> None:
    """F79 per_task 预算对两个新键直接生效：起草被单独限额，打磨不受影响。"""
    budget.save({"daily_calls": 200, "daily_out_chars": 200_000,
                 "per_task": {"prompt_compose": {"daily_calls": 1}}})
    spy = Spy(_compose_json(), REFINE_JSON)
    copilot.draft(mode="compose", idea="第一个想法", chat_fn=spy)
    with pytest.raises(BudgetExceeded):
        copilot.draft(mode="compose", idea="第二个想法", chat_fn=spy)
    assert copilot.draft(mode="refine", prompt="一只猫", chat_fn=spy)["ok"] is True


def test_cached_replay_is_free_but_reroll_is_budgeted(ai_on: Path) -> None:
    """缓存排在预算之前：同一想法重放命中缓存不花预算；换一批真调模型，所以要过预算。"""
    spy = Spy(_compose_json())
    copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)
    budget.save({"daily_calls": 1, "daily_out_chars": 200_000, "per_task": {}})  # 今天那一次已用掉
    assert copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)["ok"] is True
    assert len(spy.calls) == 1
    with pytest.raises(BudgetExceeded):
        copilot.draft(mode="compose", idea=IDEA, reroll=True, chat_fn=spy)
    assert len(spy.calls) == 1


# ── 换一批不命中缓存 ────────────────────────────────────────────────


def test_first_compose_call_hits_the_cache_on_replay(ai_on: Path) -> None:
    """对照①：起草首调 cache=True——证明缓存确实在调用的路径上。"""
    spy = Spy(_compose_json())
    first = copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)
    second = copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)
    assert first == second and len(spy.calls) == 1
    assert spy.calls[0]["bypass"] is False
    assert cache.stats()["entries"] == 1


def test_reroll_bypasses_an_existing_matching_cache_entry(ai_on: Path) -> None:
    """对照③：缓存里已有同 key 条目，换一批仍真调模型、拿回的是模型的新稿。"""
    request = schema.normalize_request(mode="compose", idea=IDEA, reroll=True)
    messages, template = copilot.build_messages(request)
    _seed_cache(
        _compose_json(1).replace("候选1", "缓存里的旧批次"),  # 同 key 的旧条目（合法 JSON，命中也不会报错）
        messages=messages, task="prompt_compose", temperature=copilot.TEMPERATURE["compose"],
        template=template,
    )
    assert cache.stats()["entries"] == 1
    spy = Spy(_compose_json(2))
    out = copilot.draft(mode="compose", idea=IDEA, reroll=True, chat_fn=spy)
    assert len(spy.calls) == 1, "换一批必须真调模型"
    assert spy.calls[0]["bypass"] is True, "换一批必须在 bypass_cache 作用域内调用"
    assert [candidate["title"] for candidate in out["candidates"]] == ["候选1", "候选2"]
    assert all("缓存里的旧批次" != candidate["title"] for candidate in out["candidates"])


def test_reroll_never_reads_what_an_earlier_reroll_produced(ai_on: Path) -> None:
    """连点两次换一批：两次都真调模型，第二次不拿第一次的稿。"""
    spy = Spy(_compose_json(1), _compose_json(2))
    first = copilot.draft(mode="compose", idea=IDEA, reroll=True, chat_fn=spy)
    second = copilot.draft(mode="compose", idea=IDEA, reroll=True, chat_fn=spy)
    assert len(spy.calls) == 2 and [call["bypass"] for call in spy.calls] == [True, True]
    assert len(first["candidates"]) == 1 and len(second["candidates"]) == 2


def test_refine_always_bypasses_the_cache(ai_on: Path) -> None:
    """打磨恒不读缓存（§6.3）：哪怕缓存里有同 prompt、同反馈的条目，也再调一次模型。"""
    request = schema.normalize_request(mode="refine", prompt="一只猫", feedback="太暗了")
    messages, template = copilot.build_messages(request)
    _seed_cache(
        json.dumps({"critique": ["缓存里的旧意见"], "candidates": [{"body": "缓存里的旧改写"}]},
                   ensure_ascii=False),
        messages=messages, task="prompt_refine", temperature=copilot.TEMPERATURE["refine"],
        template=template,
    )
    spy = Spy(REFINE_JSON, REFINE_JSON)
    for _ in range(2):
        out = copilot.draft(mode="refine", prompt="一只猫", feedback="太暗了", chat_fn=spy)
        assert out["critique"] == ["没写构图", "光线含糊", "风格不明确"]
    assert len(spy.calls) == 2 and [call["bypass"] for call in spy.calls] == [True, True]


def test_reroll_and_refine_do_not_add_cache_entries(ai_on: Path) -> None:
    """换一批与打磨不读也不写：它们的稿子是一次性的，不在条目上限里占位。"""
    spy = Spy(_compose_json(), _compose_json(), REFINE_JSON)
    copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)      # +1（首调写缓存）
    copilot.draft(mode="compose", idea=IDEA, reroll=True, chat_fn=spy)
    copilot.draft(mode="refine", prompt="一只猫", chat_fn=spy)
    assert cache.stats()["entries"] == 1
    # 但台账照常记：三次都是真实出账（cache_hit=False）
    from musespiral.infra.ai import usage

    assert [row["cache_hit"] for row in usage.read_all()] == [False, False, False]


# ── 未配置时的可读错误 ──────────────────────────────────────────────


def test_not_configured_is_readable_chinese_and_never_calls_the_model(_isolate_home: Path) -> None:
    spy = Spy(_compose_json())
    for mode, fields in (("compose", {"idea": IDEA}), ("refine", {"prompt": "一只猫"})):
        with pytest.raises(AIError) as raised:
            copilot.draft(mode=mode, chat_fn=spy, **fields)
        message = str(raised.value)
        assert message.startswith("AI 未配置"), message
        assert "musespiral ai config" in message, "要说清楚能做什么"
        assert len(message) <= 200, "表现层在 200 字符截断——引导语不能被截掉"
    assert spy.calls == []
    assert store.record_paths() == []


def test_media_profile_alone_does_not_count_as_configured(_isolate_home: Path) -> None:
    """只配了出图档案（media 域）而没配对话档案：起草仍报未配置，且不读 media 档案出网。"""
    ai_profiles.save_media_profile("box", "https://example.invalid/v1", "sk-x", "some-image-model")
    with pytest.raises(AIError, match="^AI 未配置"):
        copilot.draft(mode="compose", idea=IDEA, chat_fn=Spy(_compose_json()))


def test_profile_routed_for_the_task_decides_configured_state(_isolate_home: Path) -> None:
    """任务路由指向的档案可用才算已配置；指向已删档案回退 default，default 也不全则未配置。"""
    (_isolate_home / "ai.json").write_text(json.dumps({
        "default": "half",
        "profiles": {
            "half": {"base_url": "http://127.0.0.1:9/v1", "api_key": "", "model": ""},  # 缺 model
            "good": {"base_url": "http://127.0.0.1:9/v1", "api_key": "", "model": "mock"},
        },
        "routing": {"prompt_compose": "good", "prompt_refine": "gone"},
    }, ensure_ascii=False), encoding="utf-8")
    assert copilot.draft(mode="compose", idea=IDEA, chat_fn=Spy(_compose_json()))["ok"] is True
    with pytest.raises(AIError, match="^AI 未配置"):
        copilot.draft(mode="refine", prompt="一只猫", chat_fn=Spy(REFINE_JSON))


# ── 入参形状错（表现层 400）─────────────────────────────────────────


@pytest.mark.parametrize("kwargs,fragment", [
    (dict(mode=None), "mode"),
    (dict(mode="polish"), "mode"),
    (dict(mode="compose", kind="video"), "图像"),
    (dict(mode="compose", kind="audio"), "kind"),
    (dict(mode="compose"), "idea"),
    (dict(mode="compose", idea="   "), "idea"),
    (dict(mode="compose", idea=["不是字符串"]), "idea"),
    (dict(mode="compose", idea="长" * 2001), "idea"),
    (dict(mode="refine"), "prompt"),
    (dict(mode="refine", prompt="文" * 8001), "prompt"),
    (dict(mode="compose", idea=IDEA, feedback="长" * 2001), "feedback"),
    (dict(mode="compose", idea=IDEA, feedback=7), "feedback"),
    (dict(mode="compose", idea=IDEA, count=0), "count"),
    (dict(mode="compose", idea=IDEA, count=4), "count"),
    (dict(mode="compose", idea=IDEA, count="2"), "count"),
    (dict(mode="compose", idea=IDEA, count=True), "count"),
    (dict(mode="compose", idea=IDEA, lang="fr"), "lang"),
    (dict(mode="compose", idea=IDEA, reroll="yes"), "reroll"),
])
def test_bad_inputs_are_rejected_before_any_call(ai_on: Path, kwargs: dict, fragment: str) -> None:
    spy = Spy(_compose_json())
    with pytest.raises(MediaPromptInputError) as raised:
        copilot.draft(chat_fn=spy, **kwargs)
    assert fragment in str(raised.value)
    assert spy.calls == [], "形参错要在出网前拦住"
    assert cache.stats()["entries"] == 0


# ── 坏稿不被永久缓存（评审 2026-11-30 第 1 条）──────────────────────────────


def test_bad_reply_is_evicted_so_retry_really_calls_the_model(ai_on: Path) -> None:
    """「AI 回了散文」不留在缓存里：界面上的「重试」不带 reroll，若坏稿还在缓存里就恒命中
    同一条、真模型一次都不再调（实测 3 次请求 model_calls 恒为 1）。修后：第一次失败即把
    这条请出缓存，重试真的重问，拿到好稿照常缓存。"""
    from musespiral.infra.ai import cache

    replies = ["抱歉，我没法输出 JSON。", _compose_json(1)]
    spy = Spy(*replies)
    with pytest.raises(MediaPromptError):
        copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)
    assert cache.stats()["entries"] == 0, "坏稿必须立即出列（否则重试永远命中它）"
    out = copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)      # 界面的「重试」：不换一批
    assert len(spy.calls) == 2, "重试必须真调模型"
    assert spy.calls[1]["bypass"] is False, "重试不是换一批（不走旁路，走的是删掉后重算）"
    assert out["candidates"][0]["title"] == "候选1"
    assert cache.stats()["entries"] == 1, "好稿照常进缓存"
    copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)
    assert len(spy.calls) == 2, "好稿命中缓存，不再调模型"


def test_refine_failure_does_not_touch_the_cache(ai_on: Path) -> None:
    """打磨本来就不读不写缓存：失败也不需要出列（没有要删的东西）。"""
    from musespiral.infra.ai import cache

    with pytest.raises(MediaPromptError):
        copilot.draft(mode="refine", prompt="一只猫", chat_fn=Spy("散文"))
    assert cache.stats()["entries"] == 0


def test_drop_bad_reply_skips_reroll_and_refine(ai_on: Path) -> None:
    """`_drop_bad_reply` 只对「首调起草」有意义：换一批 / 打磨的调用不过是另外一条 key
    或根本不写缓存，去删只会删到别人的条目。"""
    from musespiral.core.prompts import copilot_schema as schema

    reroll = schema.normalize_request(mode="compose", idea=IDEA, reroll=True)
    messages, template = copilot.build_messages(reroll)
    spy = Spy(_compose_json())
    copilot.draft(mode="compose", idea=IDEA, chat_fn=spy)        # 首调写好稿（占住缓存）
    assert __import__("musespiral.infra.ai.cache", fromlist=["x"]).stats()["entries"] == 1
    copilot._drop_bad_reply(reroll, messages, template)          # 不删别人的条目
    assert __import__("musespiral.infra.ai.cache", fromlist=["x"]).stats()["entries"] == 1


def test_opt09_cover_target_injects_cover_guard_note() -> None:
    """OPT-09：封面类目标自动附加满幅无边框、无立体书封样机、无文字水印指引。"""
    req_cover = schema.normalize_request(mode="compose", idea="写一本赛博朋克小说的封面")
    content_cover = copilot.build_messages(req_cover)[0][0]["content"]
    assert "满幅无边框" in content_cover and "立体书封样机" in content_cover and "水印" in content_cover

    req_plain = schema.normalize_request(mode="compose", idea="清晨咖啡馆窗边的橘猫")
    content_plain = copilot.build_messages(req_plain)[0][0]["content"]
    assert "【封面构图护栏】" not in content_plain
