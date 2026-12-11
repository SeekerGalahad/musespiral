"""全流程集成测试 · 四条端到端链（D4；设计正典=《musespiral-全流程集成测试设计-2026-12-06》）。

本文件补的是**跨模块、跨层、跨轮子的端到端链**——单测按模块横向切、各自都绿，
装起来才暴露的问题（字段对不上、计费口径漂移、防火墙失效、降级炸宿主）在这里抓。

四条链：

  链 1  拆书 → 模板 → 新书（`deconstruct_service` → `beats_service` → 书稿树）
  链 2  写一拍 → 定稿 → 抽取 → 伏笔 → 衍生（Tier C C3/C4/C5 全链闭环）
        核心断言：POV 防火墙端到端有效（A 角色秘密不进 B 角色 POV 的装配上下文）
  链 3  MCP 候选面（stdio JSON-RPC → 候选区 → Studio 提案页 → 采纳 → 真值）
  链 4  三条独立故障注入（LLM 不可用 / Ollama 未运行 / 书源超时）

通过标准（设计 §四）在本文件各处落实：

  - **幂等**：`test_chain1_idempotent_two_isolated_runs`（两次独立跑，产物逐字节一致）
  - **零污染**：`test_zero_pollution_and_zero_egress`（旁路书 / 真实 docs / 真实 home）
  - **零出网零计费**：`lab` 夹具的 `urlopen` 守卫（非回环即 fail）；LLM 只在
    `gateway._real_chat`（唯一 HTTP 出口）处打桩，真实 API 调用数 = 0
  - **降级不崩**：链 4 三条各自给出可读原因，无 500、无栈泄漏

纪律：集成测试**不放宽也不重复**单测已覆盖的断言——这里只测「装配起来才暴露」的
不变量。零污染不哈希真实 `~/.musespiral`（常驻 Studio 守护进程并发写，整树哈希会
假红）；改为结构性隔离证明（`config.home_dir()` 指 tmp）+ 真实 docs 整树 sha + 真实
home 无本测试标记。`__pycache__` / 缓存/计费计数等运行期元数据在幂等对比中按「时间戳
与 run_id 同类」排除（详见各断言注释）。
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from http.client import HTTPConnection
from io import StringIO
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import pytest

from musespiral import config
from musespiral import studio
from musespiral.core.fiction.beats import sheet_from_data, validate_beats
from musespiral.jobs.store import JobStore
from musespiral.services.book import store as book_store

pytestmark = pytest.mark.e2e

# ── 常量：本轮四条链共用的合成语料 ────────────────────────────────────────

PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000a49444154789c6360000002000100ffff030000060005"
    "57bfabd40000000049454e44ae426082"
)

# 最小 MPEG-1 Layer III 帧序列：仅供 TTS 桩写入（不参与真实解码——测试只断「文件已写、
# 行级合成被调用、缓存命中」，不做音频取证）。**不得**改用 generate_silence_mp3：
# 那会 require_binary("ffmpeg")，在无 ffmpeg 的 CI 上让桩自身先崩（2026-12-07 判例）。
_MIN_MP3_FRAMES = (b"\xff\xfb\x10\xc4" + b"\x00" * 100) * 8

# A 角色秘密（账本私有认知：只有持有者本人可知）与 ai:never 字段秘密
SECRET_FACT = "半块玉佩其实是玄铁令的信物"
SECRET_FIELD = "林晚在烛下藏了一张旧部名单"

# 拆书链的 LLM 输出（章节结构抽取；两拍，末拍不悬空）
_DECONSTRUCT_BEATS_YAML = """```yaml
beats:
  - purpose: setup
    summary: 主角在雨夜抵达城门。
    target_chars: 300
    goal: 进城
    conflict: 城门已下钥
    outcome: 另寻门路
  - purpose: hook
    summary: 门缝渗出的血把疑问推向下一拍。
    target_chars: 260
    goal: 查明血迹来源
    conflict: 暗处有人盯着
    outcome: 决定绕到后巷
    evidence_span: [0, 120]
```"""

# 闭环链的 LLM 输出
_SHEET_YAML = """```yaml
schema_version: 1
brief: 雨夜玉佩现世。
beats:
  - id: b01
    title: 雨夜叩门
    purpose: hook
    summary: 林晚把半块玉佩按进烛泪里。
    target_chars: 300
    goal: 藏起玉佩
    conflict: 顾岩忽然推门
    outcome: 二人对坐
    status: todo
```"""

_EXPAND_TEXT = "雨声压着屋瓦。林晚指尖一顿，把半块玉佩按进烛泪里，烛芯轻轻爆了一下。"

# 链 2 主链书（单场）
BOOK2_BODY = (
    '<!-- ms:scene s01 pov=lin_wan present="lin_wan gu_yan" place=loc_room -->\n'
    "雨夜的江宁，林晚把半块玉佩按进烛泪里。\n"
    "顾岩推门进来，袖口带着水汽。\n"
    "<!-- ms:beat b01 -->\n"
    "她把残图摊在灯下。\n"
    "<!-- /ms:scene -->\n"
)

# POV 防火墙书（两场：s01 顾岩 POV（B 视角），s02 林晚 POV（A 视角=秘密持有者））
BOOK_POV_BODY = (
    '<!-- ms:scene s01 pov=gu_yan present="gu_yan lin_wan" place=loc_room -->\n'
    "雨夜的江宁，林晚把半块玉佩按进烛泪里。\n"
    "顾岩推门进来，袖口带着水汽。\n"
    "<!-- ms:beat b01 -->\n"
    "<!-- /ms:scene -->\n"
    '<!-- ms:scene s02 pov=lin_wan present="lin_wan gu_yan" place=loc_room -->\n'
    "林晚在灯下摊开一张残图。\n"
    "<!-- ms:beat b02 -->\n"
    "<!-- /ms:scene -->\n"
)


def _extract_yaml(node_id: str) -> str:
    """抽取输出：与 BOOK2_BODY 的逐字原句锚定（改正文即锚不上）。"""
    return (
        "```yaml\n"
        f"chapter: {node_id}\n"
        "chapter_summary: 雨夜玉佩现世，顾岩察觉残图暗记。\n"
        "entity_changes:\n"
        f"  - {{entity: lin_wan, field: status, mode: addition, value: \"警觉\", "
        f"at: {node_id}/s01, quote: \"林晚把半块玉佩按进烛泪里\"}}\n"
        "knowledge_events:\n"
        f"  - {{kind: learn, fact: \"残图上有玄铁令的暗记\", subject: yu_pei, "
        f"holders: [gu_yan], at: {node_id}/s01, quote: \"顾岩推门进来，袖口带着水汽\"}}\n"
        "hook_events:\n"
        f"  - {{new: true, title: \"烛下的残图\", priority: 1, action: plant, "
        f"at: {node_id}/s01, quote: \"她把残图摊在灯下\"}}\n"
        "timeline:\n"
        f"  - {{at: {node_id}/s01, story_time: \"第三日夜\"}}\n"
        "```"
    )


def _board_yaml(node_id: str) -> str:
    """拆镜输出：单镜、特写（吃主角面面板参考图）、台词留空（不涉锚定）。"""
    return (
        "```yaml\n"
        "project:\n  aspect_ratio: 9:16\n"
        "shots:\n"
        f"  - id: SHOT-{node_id}-001\n"
        "    scene: loc_room\n"
        "    source_span: {start: 0, end: 10}\n"
        "    purpose: 交代环境与人物\n"
        "    shot_size: MCU\n"
        "    angle: eye_level\n"
        "    start: 雨夜的江宁\n"
        "    action: 林晚把玉佩按进烛泪\n"
        "    end: 烛泪里嵌着玉佩\n"
        "    cast:\n"
        "      - {id: lin_wan, expression: 平静, position: 中}\n"
        "    dialogue: []\n"
        "    duration_s: 3\n"
        "```"
    )


# ── 工具 ────────────────────────────────────────────────────────────────


def _dir_sha(path: Path) -> str:
    """目录整体 sha256：相对路径 + 字节内容（含文件名，防改名漏检）。"""
    digest = hashlib.sha256()
    for entry in sorted(p for p in Path(path).rglob("*") if p.is_file()):
        digest.update(entry.relative_to(path).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(entry.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


class _Studio:
    """真起 Studio（`make_server(port=0)`）+ 真 HTTP 客户端。"""

    def __init__(self, root: Path) -> None:
        self.httpd = studio.make_server(root, port=0)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)

    def request(self, method: str, path: str, body: dict[str, Any] | None = None):
        host, port = self.httpd.server_address[:2]
        conn = HTTPConnection("127.0.0.1", int(port), timeout=30)
        headers: dict[str, str] = {}
        payload = None
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
        finally:
            conn.close()
        return resp.status, (json.loads(raw.decode("utf-8")) if raw else None)

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, body: dict[str, Any]):
        return self.request("POST", path, body)

    def wait(self, job_id: str, *, tries: int = 800) -> dict[str, Any]:
        for _ in range(tries):
            code, job = self.get(f"/api/jobs/{job_id}")
            assert code == 200 and isinstance(job, dict), (code, job)
            if job.get("status") in ("done", "failed", "rate_limited"):
                return job
            time.sleep(0.02)
        raise AssertionError(f"job 未在限定时间内终态: {job_id}")


class _LLMStub:
    """`gateway._real_chat`（唯一 LLM HTTP 出口）的确定性桩。

    记录每次调用的 `(task, prompt)`；按 task 分派预置输出；`fail_tasks` 里的
    task 抛 `AIError`（链 4 的 LLM 不可用注入）。真实 API 调用数恒为 0。
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str | None, str]] = []
        self.fail_tasks: set[str] = set()
        self.output_fns: dict[str, Callable[[str], str]] = {}

    def __call__(
        self,
        messages: list[dict[str, Any]],
        *,
        task: str | None = None,
        temperature: float = 0.6,
        timeout: int = 120,
        profile: str | None = None,
        model: str | None = None,
    ) -> str:
        prompt = "\n".join(
            str(m.get("content") or "") for m in messages if isinstance(m, dict)
        )
        self.calls.append((task, prompt))
        if task in self.fail_tasks:
            from musespiral.infra.ai.profiles import AIError

            raise AIError("模拟 LLM 不可用（e2e 桩：连接被拒）")
        fn = self.output_fns.get(task or "")
        if fn is not None:
            return fn(prompt)
        handler = _DEFAULT_OUTPUT.get(task or "")
        if handler is None:
            raise AssertionError(f"e2e LLM 桩未预置 task={task!r} 的输出")
        return handler(prompt)

    def count(self, task: str) -> int:
        return sum(1 for t, _ in self.calls if t == task)

    def prompts(self, task: str) -> list[str]:
        return [p for t, p in self.calls if t == task]


_DEFAULT_OUTPUT: dict[str, Callable[[str], str]] = {
    "chapter_digest": lambda _p: _DECONSTRUCT_BEATS_YAML,
    "fiction_beats": lambda _p: _SHEET_YAML,
    "fiction_expand": lambda _p: _EXPAND_TEXT,
    "fiction_speaker": lambda _p: "[]",
}


# ── 夹具 ────────────────────────────────────────────────────────────────


@pytest.fixture()
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """隔离工作区 / home + 零出网零计费守卫 + LLM 桩。"""
    home = tmp_path / "home"
    home.mkdir()
    root = tmp_path / "ws"
    root.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    monkeypatch.setenv("MUSESPIRAL_OLLAMA_HOST", "http://127.0.0.1:1")  # Ollama 未运行（确定性）
    monkeypatch.setenv("MUSESPIRAL_ENGINE_MOCK", "1")
    monkeypatch.setenv("MUSESPIRAL_INDEX_HOOK", "off")

    # 零出网守卫：任何非回环 urlopen 立即失败并记账（回环放行，供 Ollama 探测失败路径）
    import urllib.request

    real_urlopen = urllib.request.urlopen
    external: list[str] = []

    def _guard(req: Any, *args: Any, **kwargs: Any):
        url = req.full_url if isinstance(req, urllib.request.Request) else str(req)
        host = urlparse(url).hostname
        if host not in ("127.0.0.1", "localhost", "::1"):
            external.append(url)
            raise AssertionError(f"e2e 测试不得出网: {url}")
        return real_urlopen(req, *args, **kwargs)

    monkeypatch.setattr(urllib.request, "urlopen", _guard)

    # LLM 桩：唯一 HTTP 出口
    from musespiral.infra.ai import gateway

    llm = _LLMStub()
    monkeypatch.setattr(gateway, "_real_chat", llm)

    # 进程内全局占位清空（跨测试隔离）
    from musespiral.services.fiction import (
        deconstruct_service,
        derive_gate,
        expand_service,
        extract_service,
    )

    derive_gate.reset()
    expand_service._ACTIVE.clear()
    extract_service._ACTIVE.clear()
    deconstruct_service._ACTIVE.clear()

    yield {"home": home, "root": root, "llm": llm, "external": external, "monkeypatch": monkeypatch,
           "tmp_path": tmp_path}

    from musespiral.studio.actions import _reset_runner

    _reset_runner()
    derive_gate.reset()


@pytest.fixture()
def studio_session(lab: dict[str, Any]):
    server = _Studio(lab["root"])
    try:
        yield server
    finally:
        server.close()


def _make_book(
    studio_server: _Studio,
    *,
    slug: str,
    title: str,
    body: str,
    cards: list[dict[str, Any]],
) -> str:
    """HTTP 建书 + 建章 + 存正文 + 存卡；返回 node_id。"""
    code, out = studio_server.post("/api/book/create", {"confirm": True, "slug": slug, "title": title})
    assert code == 200 and out["ok"] is True, out
    code, out = studio_server.post(
        "/api/book/node/create",
        {"confirm": True, "slug": slug, "kind": "chapter", "title": "第一章", "status": "drafting"},
    )
    assert code == 200 and out["ok"] is True, out
    node_id = out["node_id"]
    _code, node = studio_server.get(f"/api/book/node?slug={slug}&node={node_id}")
    code, out = studio_server.post(
        "/api/book/node/save",
        {"confirm": True, "slug": slug, "node_id": node_id, "text": body,
         "base_sha256": node["sha256"]},
    )
    assert code == 200 and out["ok"] is True, out
    for card in cards:
        code, out = studio_server.post("/api/book/codex/save", {"confirm": True, "slug": slug, "card": card})
        assert code == 200 and out["ok"] is True, out
    return node_id


def _card(
    cid: str,
    name: str,
    *,
    ctype: str = "character",
    identity: str = "",
    aliases: tuple[str, ...] = (),
    extra: dict[str, Any] | None = None,
    fields: dict[str, Any] | None = None,
    portraits: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": cid,
        "type": ctype,
        "name": name,
        "aliases": list(aliases),
        "include": "detect",
        "fields": {
            "identity": {"type": "line", "ai": "always", "value": identity or name},
            **(fields or {}),
        },
    }
    if extra:
        payload.update(extra)
    if portraits:
        payload["portraits"] = portraits
    return payload


def _write_secret_ledger(lab: dict[str, Any], slug: str) -> Path:
    """把 A（林晚）的私有秘密写进知识账本（角色档事实 + 该持有者的 learn 事件）。

    事实的 holder 是 A：装配时 B 当 POV → `other-holder` → DROP（POV 防火墙）。
    """
    ledger = lab["root"] / f"{slug}.book" / "state" / "knowledge.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "kind": "fact",
            "fact": {
                "id": "f_secret",
                "subject": "yu_pei",
                "predicate": "其实是",
                "value": SECRET_FACT,
                "scope": "character",
                "holder": "lin_wan",
                "effective_from": [0, 0],
            },
        },
        {
            "id": "e_secret",
            "kind": "learn",
            "fact_id": "f_secret",
            "holder": "lin_wan",
            "at": [0, 0],
            "scene_ref": "n000001/s01",
            "quote": "",
            "text_hash": "",
            "created_by": "author",
        },
    ]
    ledger.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    return ledger


# ── 链 1：拆书 → 模板 → 新书 ─────────────────────────────────────────────


def test_chain1_deconstruct_template_new_book(studio_session: _Studio, lab: dict[str, Any]) -> None:
    """链 1 主链：plan（零 LLM）→ run（job）→ template/save → 新书灌模板 + 零污染。"""
    llm = lab["llm"]
    root = lab["root"]

    # 旁观书：拆书全程不得写它
    _make_book(
        studio_session, slug="bystander", title="旁观者",
        body="旁观书正文一行。\n",
        cards=[_card("byst", "旁观")],
    )
    bystander_sha = _dir_sha(root / "bystander.book")

    # ① plan：识别 2 章、预计 2 次调用、零 LLM
    before_calls = len(llm.calls)
    code, plan = studio_session.post(
        "/api/deconstruct/plan",
        {"confirm": True, "source": "bookengine",
         "sourceUrl": "https://mock.example/source", "bookUrl": "https://mock.example/book/1",
         "max_chapters": 2},
    )
    assert code == 200 and plan["ok"] is True, plan
    assert plan["chapters"] == 2 and plan["calls"] == 2
    assert len(llm.calls) - before_calls == 0, "计划阶段必须零 LLM 调用"

    # ② run：job 逐章拆解
    code, submitted = studio_session.post("/api/deconstruct/run", {"confirm": True, "run_id": plan["run_id"]})
    assert code == 200 and submitted["ok"] is True, submitted
    job = studio_session.wait(submitted["job_id"])
    assert job["status"] == "done", job.get("error")
    assert job["result"]["counts"] == {"done": 2, "failed": 0, "skipped": 0}

    code, detail = studio_session.get(f"/api/deconstruct?run={plan['run_id']}")
    assert code == 200 and len(detail["chapters"]) == 2
    # 每个拆解产物的拍都能过 validate_beats（跨模块：JSON → BeatSheet → 契约）
    for chapter in detail["chapters"]:
        sheet = sheet_from_data({"beats": chapter["beats"]})
        assert [i for i in validate_beats(sheet) if i.severity == "error"] == []
    assert [b["purpose"] for b in detail["chapters"][0]["beats"]] == ["setup", "hook"]

    # ③ template/save → yaml；逐字段与拆解一致
    code, saved = studio_session.post(
        "/api/deconstruct/template/save",
        {"confirm": True, "run_id": plan["run_id"], "name": "e2e-tpl"},
    )
    assert code == 200 and saved["ok"] is True, saved
    template_path = root / "_deconstruct" / "templates" / "e2e-tpl.yaml"
    assert template_path.is_file()
    from musespiral.core.fiction.beats import sheet_from_yaml

    template = sheet_from_yaml(template_path.read_text(encoding="utf-8"))
    produced = [b for ch in detail["chapters"] for b in ch["beats"]]
    assert [b.purpose for b in template.beats] == [b["purpose"] for b in produced]
    assert [b.target_chars for b in template.beats] == [b["target_chars"] for b in produced]
    assert [b.summary for b in template.beats] == [b["summary"] for b in produced]

    # ④ 新书灌模板：新建书 + 章 → beats/save → 读面零 error、beats/<node>.yaml 合法
    code, out = studio_session.post("/api/book/create", {"confirm": True, "slug": "newbook", "title": "新书"})
    assert code == 200 and out["ok"] is True, out
    code, out = studio_session.post(
        "/api/book/node/create",
        {"confirm": True, "slug": "newbook", "kind": "chapter", "title": "第一章", "status": "drafting"},
    )
    new_node = out["node_id"]
    import yaml as _yaml

    sheet_dict = _yaml.safe_load(template_path.read_text(encoding="utf-8"))
    sheet_dict["chapter"] = new_node
    code, out = studio_session.post(
        "/api/book/beats/save", {"confirm": True, "slug": "newbook", "node_id": new_node, "sheet": sheet_dict}
    )
    assert code == 200 and out["ok"] is True, out
    code, beats = studio_session.get(f"/api/book/beats?slug=newbook&node={new_node}")
    assert code == 200 and beats["sheet"] is not None
    assert [i for i in beats["issues"] if i["severity"] == "error"] == []
    assert [b["purpose"] for b in beats["sheet"]["beats"]] == [b.purpose for b in template.beats]
    assert (root / "newbook.book" / "beats" / f"{new_node}.yaml").is_file()

    # ⑤ 零污染：旁观书目录 sha 全程不变；拆书产物不在任何书目录内
    assert _dir_sha(root / "bystander.book") == bystander_sha
    assert root.joinpath("_deconstruct").is_dir()
    assert not (root / "bystander.book" / "_deconstruct").exists()


def test_chain1_idempotent_two_isolated_runs(lab: dict[str, Any]) -> None:
    """幂等：同一条链在两个独立环境各跑一次，拆解产物 + 模板 yaml 逐字节一致。

    两个环境各有独立 MUSESPIRAL_HOME（各自冷缓存），故 cache_hit 标志一致——
    「除时间戳与 run_id」之外不再需要额外排除（章节 JSON 本就不含时间戳）。
    """
    a = _chain1_artifacts(lab, lab["tmp_path"] / "run-a")
    b = _chain1_artifacts(lab, lab["tmp_path"] / "run-b")

    assert set(a["chapters"]) == set(b["chapters"])
    for rel in sorted(a["chapters"]):
        assert a["chapters"][rel] == b["chapters"][rel], f"章节 JSON 非幂等: {rel}"
    assert a["template"] == b["template"], "模板 yaml 非幂等"
    assert a["plan_calls"] == b["plan_calls"] == 2
    assert a["plan_llm"] == b["plan_llm"] == 0
    assert a["run_calls"] == b["run_calls"] == 2


def _chain1_artifacts(lab: dict[str, Any], base: Path) -> dict[str, Any]:
    """在 `base` 下起独立 workspace + home，跑 plan/run/template，回收产物字节。"""
    root = base / "ws"
    root.mkdir(parents=True)
    home = base / "home"
    home.mkdir()
    lab["monkeypatch"].setenv("MUSESPIRAL_HOME", str(home))
    server = _Studio(root)
    try:
        before = len(lab["llm"].calls)
        code, plan = server.post(
            "/api/deconstruct/plan",
            {"confirm": True, "source": "bookengine",
             "sourceUrl": "https://mock.example/source", "bookUrl": "https://mock.example/book/1",
             "max_chapters": 2},
        )
        assert code == 200 and plan["ok"] is True, plan
        plan_llm = len(lab["llm"].calls) - before
        code, submitted = server.post("/api/deconstruct/run", {"confirm": True, "run_id": plan["run_id"]})
        assert code == 200, submitted
        job = server.wait(submitted["job_id"])
        assert job["status"] == "done", job.get("error")
        code, saved = server.post(
            "/api/deconstruct/template/save",
            {"confirm": True, "run_id": plan["run_id"], "name": "idem"},
        )
        assert code == 200 and saved["ok"] is True, saved
        chapters = {
            p.name: p.read_bytes()
            for p in sorted((root / "_deconstruct" / plan["run_id"] / "chapters").glob("*.json"))
        }
        template = (root / "_deconstruct" / "templates" / "idem.yaml").read_bytes()
    finally:
        server.close()
    return {
        "chapters": chapters,
        "template": template,
        "plan_calls": plan["calls"],
        "plan_llm": plan_llm,
        "run_calls": job["result"]["calls"],
    }


_FUNNEL_MAP_YAML = """```yaml
summary: 主角在宗门试炼中顶住压迫，借底牌完成反击。
characters:
  - 林默
  - 苏婉
conflict_type: 压迫挑衅-隐忍反击
end_hook: 试炼碑浮现异象，引出下一轮危机。
```"""

_FUNNEL_ARC_YAML = """```yaml
arc_title: 宗门试炼与阶梯逆袭
core_conflict: 主角在资源劣势下突破封锁并逆转评价。
payoff_type: 打脸逆袭
progression_summary: 从受压起步经多轮试探与升级，在单元顶点反杀强敌。
key_characters:
  - 林默
  - 苏婉
```"""

_FUNNEL_REDUCE_OUTPUT = """# 百万级长篇结构拆解报告

## 核心套路与节拍配方
黄金五章立强钩子与赌约，每 15–25 章构成一次完整爽点闭环。

```yaml
beats:
  - purpose: hook
    summary: 开局当众受挫立下强情绪锚点。
    target_chars: 600
    goal: 守住底线
    conflict: 强敌施压
    outcome: 约定限期对决
  - purpose: setup
    summary: 盘点隐藏底牌并进入修炼准备。
    target_chars: 500
    goal: 突破当前瓶颈
    conflict: 时间紧迫
    outcome: 完成关键铺垫
  - purpose: escalate
    summary: 试炼途中连环受阻，风险持续攀升。
    target_chars: 700
    goal: 夺取晋级资格
    conflict: 多方围堵
    outcome: 险胜晋级
  - purpose: payoff
    summary: 决战逆转兑现爽点并抛出新悬念。
    target_chars: 800
    goal: 彻底扭转局势
    conflict: 对手底牌尽出
    outcome: 完胜收官并开启新卷
```
"""


def test_chain1_funnel_100_chapters_e2e(studio_session: _Studio, lab: dict[str, Any]) -> None:
    """链 1 扩展（D-M2）：100 章长篇四级漏斗 E2E——云端 <=2 次、二跑 0 LLM、模板灌新书、零污染。"""
    import yaml as _yaml
    from musespiral.core.fiction.beats import sheet_from_yaml
    from musespiral.services import localbook_service

    llm = lab["llm"]
    root = lab["root"]
    llm.output_fns["fiction_deconstruct_map"] = lambda _p: _FUNNEL_MAP_YAML
    llm.output_fns["fiction_deconstruct_arc"] = lambda _p: _FUNNEL_ARC_YAML
    llm.output_fns["fiction_deconstruct_reduce"] = lambda _p: _FUNNEL_REDUCE_OUTPUT

    # 旁观书：全程不得触碰
    _make_book(
        studio_session, slug="bystander-funnel", title="旁观者",
        body="旁观书正文一行。\n",
        cards=[_card("byst_f", "旁观")],
    )
    bystander_sha = _dir_sha(root / "bystander-funnel.book")

    # 合成 100 章中文长篇并导入本地书架
    chapters_text: list[str] = []
    for i in range(1, 101):
        spike = "“住手！竟敢伤我同门？！”长剑出鞘，雷鸣炸响！" if i % 7 == 0 else "山间雾气弥漫，众人稳步推进。"
        chapters_text.append(
            f"第{i}章 风云第{i}回\n\n"
            f"第{i}章伊始，林默立于青石台前，目光沉静。{spike}\n\n"
            f"苏婉轻声道：“此番试炼暗流涌动，须提防暗处之人。”\n\n"
            f"远方钟声再起，第{i}章末尾的变故究竟指向何方？\n\n"
        )
    novel_path = lab["tmp_path"] / "hundred-chapters.txt"
    novel_path.write_text("\n".join(chapters_text), encoding="utf-8")
    book = localbook_service.add_book(str(novel_path), rule="cn-chapter")

    # ① plan（mode="funnel", max_chapters=0）：零 LLM
    before_plan = len(llm.calls)
    code, planned = studio_session.post(
        "/api/deconstruct/plan",
        {"confirm": True, "source": "local", "book_id": book["id"], "mode": "funnel", "max_chapters": 0},
    )
    assert code == 200 and planned["ok"] is True, planned
    assert planned["mode"] == "funnel" and planned["chapters"] == 100
    assert planned["sampling"]["gold_chapters"] == 5
    assert planned["sampling"]["raptor_arcs"] >= 4
    assert len(llm.calls) - before_plan == 0

    # ② run #1：100 章四级漏斗，云端调用 <= 2 次
    code, sub1 = studio_session.post(
        "/api/deconstruct/run", {"confirm": True, "run_id": planned["run_id"]}
    )
    assert code == 200 and sub1["ok"] is True, sub1
    job1 = studio_session.wait(sub1["job_id"])
    assert job1["status"] == "done", job1.get("error")
    assert llm.count("fiction_deconstruct_reduce") <= 2
    assert llm.count("fiction_deconstruct_reduce") == 1

    cand_path = root / "_deconstruct" / planned["run_id"] / "beats_candidate.yaml"
    report_path = root / "_deconstruct" / planned["run_id"] / "report.md"
    assert cand_path.is_file() and report_path.is_file()
    cand_sheet = sheet_from_yaml(cand_path.read_text(encoding="utf-8"))
    assert [i for i in validate_beats(cand_sheet) if i.severity == "error"] == []

    # ③ run #2（同书重跑）：100% 缓存命中，零 LLM 调用
    before_second = len(llm.calls)
    code, planned2 = studio_session.post(
        "/api/deconstruct/plan",
        {"confirm": True, "source": "local", "book_id": book["id"], "mode": "funnel", "max_chapters": 0},
    )
    assert code == 200 and planned2["ok"] is True
    code, sub2 = studio_session.post(
        "/api/deconstruct/run", {"confirm": True, "run_id": planned2["run_id"]}
    )
    assert code == 200 and sub2["ok"] is True
    job2 = studio_session.wait(sub2["job_id"])
    assert job2["status"] == "done", job2.get("error")
    assert len(llm.calls) == before_second, "第二次运行应 100% 命中缓存（0 LLM 调用）"
    assert job2["result"]["calls"] == 0

    # ④ template/save 消费 beats_candidate.yaml → 灌入新书
    code, saved = studio_session.post(
        "/api/deconstruct/template/save",
        {"confirm": True, "run_id": planned["run_id"], "name": "funnel-100-tpl"},
    )
    assert code == 200 and saved["ok"] is True, saved
    tpl_path = root / "_deconstruct" / "templates" / "funnel-100-tpl.yaml"
    assert tpl_path.is_file()

    code, out = studio_session.post("/api/book/create", {"confirm": True, "slug": "funnelbook", "title": "漏斗新书"})
    assert code == 200 and out["ok"] is True, out
    code, out = studio_session.post(
        "/api/book/node/create",
        {"confirm": True, "slug": "funnelbook", "kind": "chapter", "title": "第一章", "status": "drafting"},
    )
    new_node = out["node_id"]
    sheet_dict = _yaml.safe_load(tpl_path.read_text(encoding="utf-8"))
    sheet_dict["chapter"] = new_node
    code, out = studio_session.post(
        "/api/book/beats/save", {"confirm": True, "slug": "funnelbook", "node_id": new_node, "sheet": sheet_dict}
    )
    assert code == 200 and out["ok"] is True, out
    code, beats = studio_session.get(f"/api/book/beats?slug=funnelbook&node={new_node}")
    assert code == 200 and beats["sheet"] is not None
    assert [i for i in beats["issues"] if i["severity"] == "error"] == []

    # ⑤ 零污染：旁观书目录 sha 全程不变，拆书产物不在任何书目录内
    assert _dir_sha(root / "bystander-funnel.book") == bystander_sha
    assert (root / "_deconstruct" / "books" / planned["book_hash"]).is_dir()
    assert not (root / "bystander-funnel.book" / "_deconstruct").exists()


# ── 链 2：POV 防火墙（核心断言） ─────────────────────────────────────────


def test_chain2_pov_firewall_end_to_end(studio_session: _Studio, lab: dict[str, Any]) -> None:
    """链 2 核心：A 角色秘密写进 Codex，B 角色当 POV → 装配出的上下文（含扩写 prompt）不含秘密。

    秘密载体两处：① 知识账本的角色档事实（holder=lin_wan=A）；② A 卡上 `ai: never` 字段。
    对照（正控）：A 自己当 POV 时同一事实**必须出现**——否则「不含」可能只是因为事实
    压根没进装配，防火墙是否生效无从分辨。两向都要成立才算端到端验过。
    """
    llm = lab["llm"]
    slug = "povbook"
    node_id = _make_book(
        studio_server=studio_session, slug=slug, title="视角书", body=BOOK_POV_BODY,
        cards=[
            _card("lin_wan", "林晚", identity="江宁织造之女",
                  fields={"plan": {"type": "text", "ai": "never", "value": SECRET_FIELD}}),
            _card("gu_yan", "顾岩", identity="锦衣卫百户"),
            _card("yu_pei", "半块玉佩", ctype="object", identity="凡品"),
        ],
    )
    _write_secret_ledger(lab, slug)

    # 用扩写 job 走真装配路径：b01 在 s01（顾岩 POV）、b02 在 s02（林晚 POV）
    sheet_dict = {
        "schema_version": 1,
        "chapter": node_id,
        "brief": "视角对照。",
        "beats": [
            {"id": "b01", "title": "夜雨", "purpose": "hook", "summary": "顾岩进门。",
             "target_chars": 200, "status": "todo"},
            {"id": "b02", "title": "残图", "purpose": "reveal", "summary": "林晚摊开残图。",
             "target_chars": 200, "status": "todo"},
        ],
    }
    code, out = studio_session.post(
        "/api/book/beats/save", {"confirm": True, "slug": slug, "node_id": node_id, "sheet": sheet_dict}
    )
    assert code == 200 and out["ok"] is True, out
    code, out = studio_session.post(
        "/api/book/expand", {"confirm": True, "slug": slug, "node_id": node_id, "bids": ["b01", "b02"]}
    )
    assert code == 200 and out["ok"] is True, out
    job = studio_session.wait(out["job_id"])
    assert job["status"] == "done", job.get("error")
    prompts = llm.prompts("fiction_expand")
    assert len(prompts) == 2
    # 按节拍契约认领两拍（b01 在顾岩 POV 场、b02 在林晚 POV 场；不依赖调用顺序）
    prompt_b = next(p for p in prompts if "节拍 b01" in p)
    prompt_a = next(p for p in prompts if "节拍 b02" in p)
    # 两拍的 POV 卡分别是 B 与 A 的卡（端到端证据：装配器确实按场取视角）
    assert "锦衣卫百户" in prompt_b and "江宁织造之女" in prompt_a

    # ① 扩写用了 C2 装配器：prompt 里出现装配器各层标题与 POV 卡的正文
    #    （设计原文要求「prompt 里含装配器 manifest 指纹」——实现把各层正文整体拼进
    #      prompt、指纹只落 state/last_context.json，故改为断言「prompt==装配器输出」+
    #      「last_context.json 有指纹」，见设计稿 §八 实施回写）
    for prompt in (prompt_a, prompt_b):
        assert "### pov_card" in prompt and "### recent" in prompt
    # s02 POV=林晚 → pov_card 是 A 的卡；s01 POV=顾岩 → pov_card 是 B 的卡（认领依据本身）
    assert "### facts" in prompt_a  # 事实层在场（正控前提：事实确实进了装配）
    assert (lab["root"] / f"{slug}.book" / "state" / "last_context.json").is_file()
    manifest = json.loads(
        (lab["root"] / f"{slug}.book" / "state" / "last_context.json").read_text(encoding="utf-8")
    )
    assert str(manifest["fingerprint"]).startswith("sha256:")
    assert manifest["layer_status"]["pov_card"] == "present"

    # ② 防火墙（负向）：顾岩 POV 的 prompt 不含 A 的秘密（事实与 ai:never 字段都不含）
    assert SECRET_FACT not in prompt_b
    assert SECRET_FIELD not in prompt_b
    # ③ 正控：林晚 POV 的 prompt 含该事实（证明事实确实进了装配、是 POV 过滤把它挡住了）
    assert SECRET_FACT in prompt_a
    assert SECRET_FIELD not in prompt_a  # ai:never 字段对任何 POV 都不可见

    # ④ 装配读面（HTTP）与 manifest 的 excluded_secrets 也一致
    code, ctx_b = studio_session.get(f"/api/book/context?slug={slug}&node={node_id}&scene=s01")
    assert code == 200 and ctx_b["ok"] is True, ctx_b
    assert SECRET_FACT not in json.dumps(ctx_b["layers"], ensure_ascii=False)
    assert SECRET_FIELD not in json.dumps(ctx_b["layers"], ensure_ascii=False)
    assert ctx_b["manifest"]["excluded_secrets"]["count"] >= 1
    assert "lin_wan" in ctx_b["manifest"]["excluded_secrets"]["holders"]

    code, ctx_a = studio_session.get(f"/api/book/context?slug={slug}&node={node_id}&scene=s02")
    assert code == 200 and ctx_a["ok"] is True, ctx_a
    assert SECRET_FACT in json.dumps(ctx_a["layers"], ensure_ascii=False)
    assert ctx_a["manifest"]["excluded_secrets"]["count"] == 0


# ── 链 2：写一拍 → 定稿 → 抽取 → 伏笔 → 衍生（完整闭环） ─────────────────


def test_chain2_writing_loop_to_derivatives(studio_session: _Studio, lab: dict[str, Any]) -> None:
    """链 2 主线闭环保真：起节拍 → 扩写采纳 → 定稿 → 抽取采纳 → 伏笔 → 拆镜/关键帧/台词/有声书。

    只断装配起来才暴露的跨模块不变量：三处真值（Codex / 知识账本 / 伏笔）在**一次采纳**
    里一致落账；定稿不改原文；衍生物只吃定稿章；计费累计等于各 job 声明之和。
    """
    llm = lab["llm"]
    monkeypatch = lab["monkeypatch"]
    slug = "loop"
    node_id = _make_book(
        studio_server=studio_session, slug=slug, title="闭环书", body=BOOK2_BODY,
        cards=[
            _card("lin_wan", "林晚", identity="江宁织造之女",
                  portraits=[{"kind": "face", "material_id": "m_face"}]),
            _card("gu_yan", "顾岩", identity="锦衣卫百户"),
            _card("yu_pei", "半块玉佩", ctype="object", identity="凡品"),
            _card("loc_room", "小院", ctype="location", identity="江宁小院",
                  extra={"views": [{"kind": "master", "material_id": "m_master"}]}),
        ],
    )
    llm.output_fns["fiction_extract"] = lambda _p: _extract_yaml(node_id)
    llm.output_fns["fiction_storyboard"] = lambda _p: _board_yaml(node_id)

    # 图像 / 素材参考 / TTS：全部传输层桩（零出网零计费）
    from musespiral.infra import media_gen, video_encode
    from musespiral.services.fiction import audiobook_service, keyframe_service

    image_calls: list[dict[str, Any]] = []

    def _image_stub(**kwargs: Any) -> dict[str, Any]:
        image_calls.append(kwargs)
        return {"data": PNG_BYTES, "format": "png"}

    monkeypatch.setattr(media_gen, "edit_image", _image_stub)
    monkeypatch.setattr(keyframe_service, "default_asset_resolver", lambda _mid: PNG_BYTES)

    tts_calls: list[str] = []

    def _tts_stub(text: str, *, voice: str, rate: str, pitch: str, volume: str, out_path: Path):
        # 零外部工具：直接写一段 MPEG-1 Layer III 帧同步字节（0.2s @32kbps 的最小合法帧序列）。
        # **不得**调 video_encode.generate_silence_mp3——那会 require_binary("ffmpeg")，
        # 在 CI（ubuntu，无 ffmpeg）上让桩自身先崩，异常溢出成 job failed 且无 result
        # （2026-12-07 CI 判例：本地 mac 有 ffmpeg 永远发现不了）。
        tts_calls.append(text)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(_MIN_MP3_FRAMES)
        return {"duration_s": 0.2}

    monkeypatch.setattr(audiobook_service, "_default_synth", _tts_stub)

    # ① 起节拍（AI job）→ beats/<node>.yaml，正文 sha 不变
    before = studio_session.get(f"/api/book/node?slug={slug}&node={node_id}")[1]
    code, out = studio_session.post(
        "/api/book/beats/generate", {"confirm": True, "slug": slug, "node_id": node_id,
                                     "brief": "雨夜玉佩现世。"}
    )
    assert code == 200 and out["ok"] is True, out
    job = studio_session.wait(out["job_id"])
    assert job["status"] == "done", job.get("error")
    after = studio_session.get(f"/api/book/node?slug={slug}&node={node_id}")[1]
    assert after["sha256"] == before["sha256"], "起节拍不得改正文"
    assert (lab["root"] / f"{slug}.book" / "beats" / f"{node_id}.yaml").is_file()

    # ② 按拍扩写（job）→ 候选稿；正文 sha 不变、候选落 state/candidates/
    code, out = studio_session.post(
        "/api/book/expand", {"confirm": True, "slug": slug, "node_id": node_id, "bids": ["b01"]}
    )
    assert code == 200 and out["ok"] is True, out
    job = studio_session.wait(out["job_id"])
    assert job["status"] == "done", job.get("error")
    assert len(job["result"]["landed"]) == 1
    node = studio_session.get(f"/api/book/node?slug={slug}&node={node_id}")[1]
    assert node["sha256"] == before["sha256"]
    assert len(node["candidates"]) == 1
    candidate = node["candidates"][0]
    assert candidate["text"].strip() == _EXPAND_TEXT

    # ③ [人工] node/apply 采纳候选（hunk 追加到文末）
    line_count = len(node["text"].splitlines())
    hunks = [{"old_start": line_count, "old_end": line_count,
              "new_lines": candidate["text"].splitlines()}]
    code, out = studio_session.post(
        "/api/book/node/apply",
        {"confirm": True, "slug": slug, "node_id": node_id, "hunks": hunks,
         "base_sha256": node["sha256"]},
    )
    assert code == 200 and out["ok"] is True, out
    adopted = studio_session.get(f"/api/book/node?slug={slug}&node={node_id}")[1]
    assert adopted["sha256"] != node["sha256"]
    assert "烛芯轻轻爆了一下" in adopted["text"]

    # ④ 定稿 → 锁 + 入队 fiction_extract job；定稿不改原文
    locked_sha = adopted["sha256"]
    code, out = studio_session.post(
        "/api/book/finalize", {"confirm": True, "slug": slug, "node_id": node_id}
    )
    assert code == 200 and out["ok"] is True, out
    assert out["status"] == "locked" and out["sha256"] == locked_sha
    extract_job = studio_session.wait(out["job_id"])
    assert extract_job["status"] == "done", extract_job.get("error")
    assert extract_job["result"]["body_sha256"] == locked_sha, "定稿不改原文"
    assert studio_session.get(f"/api/book/node?slug={slug}&node={node_id}")[1]["sha256"] == locked_sha

    # ⑤ [人工] patch/adopt → Codex / 知识账本 / 伏笔 三处一致落账
    code, patches = studio_session.get(f"/api/book/patches?slug={slug}&node={node_id}&status=pending")
    assert code == 200 and patches["ok"] is True, patches
    kinds = sorted(p["kind"] for p in patches["proposals"])
    assert kinds == ["entity_change", "hook_event", "knowledge_event", "timeline"]
    ids = [p["id"] for p in patches["proposals"]]
    code, out = studio_session.post("/api/book/patch/adopt", {"confirm": True, "slug": slug, "ids": ids})
    assert code == 200 and out["ok"] is True, out
    assert sorted(out["adopted"]) == sorted(ids) and out["stale"] == []

    code, codex = studio_session.get(f"/api/book/codex?slug={slug}")
    card = next(c for c in codex["cards"] if c["id"] == "lin_wan")
    assert any(p.get("value") == "警觉" for p in card["progressions"]), card["progressions"]

    ledger = (lab["root"] / f"{slug}.book" / "state" / "knowledge.jsonl").read_text(encoding="utf-8")
    assert "残图上有玄铁令的暗记" in ledger
    assert "玄铁令" in ledger

    code, hooks = studio_session.get(f"/api/book/hooks?slug={slug}")
    assert code == 200 and hooks["ok"] is True, hooks
    hook = next(h for h in hooks["hooks"] if h["title"] == "烛下的残图")
    assert hook["status"] == "open"
    nine = {
        "dropped", "resolved", "mis_resolved", "planned", "abandoned",
        "overdue", "advanced", "reinforced", "planted",
    }
    assert hook["derived"] in nine

    # 三处落账指向同一章同一场（同一次采纳的致性证据）
    scene_ref = f"{node_id}/s01"
    assert any(p.get("scene") == scene_ref for p in card["progressions"])
    assert scene_ref in ledger
    assert hook["planted"]["scene"] == scene_ref

    # ⑥ 定稿章可进衍生：拆镜（job）→ 关键帧 dry_run 计划 + 真跑（图像桩）
    code, out = studio_session.post(
        "/api/book/storyboard/build", {"confirm": True, "slug": slug, "node_id": node_id}
    )
    assert code == 200 and out["ok"] is True, out
    job = studio_session.wait(out["job_id"])
    assert job["status"] == "done", job.get("error")
    assert image_calls == [], "拆镜不得产生图像调用"

    code, plan = studio_session.post(
        "/api/book/storyboard/render",
        # 所有 POST 动作都必须带 confirm（server 层统一闸门）；dry_run 仍零费用
        {"confirm": True, "slug": slug, "node_id": node_id, "dry_run": True},
    )
    assert code == 200 and plan["ok"] is True, plan
    assert plan["shots"] == 1 and plan["calls"] == 1 and plan["missing_assets"] == []
    code, out = studio_session.post(
        "/api/book/storyboard/render", {"confirm": True, "slug": slug, "node_id": node_id}
    )
    assert code == 200 and out["ok"] is True, out
    job = studio_session.wait(out["job_id"])
    assert job["status"] == "done", job.get("error")
    assert len(image_calls) == 1
    shot_id = f"SHOT-{node_id}-001"
    code, out = studio_session.post(
        "/api/book/storyboard/approve",
        {"confirm": True, "slug": slug, "node_id": node_id, "shot_id": shot_id, "action": "approve"},
    )
    assert code == 200 and out["ok"] is True and out["status"] == "approved", out
    assert (lab["root"] / f"{slug}.book" / "derive" / node_id / "assets" / f"{shot_id}.png").is_file()

    # ⑦ 台词归属（确定性先行：本场仅旁白 → 不发起 LLM）
    code, out = studio_session.post(
        "/api/book/audiobook/speakers", {"confirm": True, "slug": slug, "node_id": node_id}
    )
    assert code == 200 and out["ok"] is True, out
    job = studio_session.wait(out["job_id"])
    assert job["status"] == "done", job.get("error")
    assert job["result"]["llm_calls"] == 0, "全确定性归属不得发起 LLM 调用"

    # ⑧ 有声书（job，TTS 桩 + 本机 ffmpeg）
    from musespiral.infra import video_encode as _ve

    code, out = studio_session.post("/api/book/audiobook/render", {"confirm": True, "slug": slug})
    assert code == 200 and out["ok"] is True, out
    job = studio_session.wait(out["job_id"])
    m4b = lab["root"] / f"{slug}.book" / "derive" / "audiobook" / f"{slug}.m4b"
    if _ve.find_binary("ffmpeg"):
        assert job["status"] == "done", job.get("error")
        assert m4b.is_file() and job["result"]["output"]
        assert tts_calls, "有声书必须经行级合成（桩被调用）"
    else:
        # 无 ffmpeg：缺工具是可读终态（MISSING_TOOL），行级合成与缓存仍可用
        assert job["status"] == "failed" and job["result"]["error_code"] == "MISSING_TOOL"
        assert tts_calls

    # ⑨ 重开 → 旧衍生物标 stale + 零自动入队
    jobs_before = len(studio_session.get("/api/jobs")[1]["jobs"])
    code, out = studio_session.post("/api/book/reopen", {"confirm": True, "slug": slug, "node_id": node_id})
    assert code == 200 and out["ok"] is True, out
    code, derive = studio_session.get(f"/api/book/derive?slug={slug}")
    row = next(n for n in derive["nodes"] if n["node_id"] == node_id)
    assert row["locked"] is False and row["derive"]["storyboard"]["stale"] is True
    assert len(studio_session.get("/api/jobs")[1]["jobs"]) == jobs_before, "重开不得自动入队衍生 job"

    # ⑩ 重开后改一行再定稿 → 第二次抽取的 prompt 与第一次不同（差量提示生效）
    first_prompt = llm.prompts("fiction_extract")[0]
    code, node = studio_session.get(f"/api/book/node?slug={slug}&node={node_id}")
    edited = node["text"].replace("顾岩推门进来，袖口带着水汽。", "顾岩推门进来，袖口滴着雨水。")
    assert edited != node["text"]
    code, out = studio_session.post(
        "/api/book/node/save",
        {"confirm": True, "slug": slug, "node_id": node_id, "text": edited,
         "base_sha256": node["sha256"]},
    )
    assert code == 200 and out["ok"] is True, out
    code, out = studio_session.post(
        "/api/book/finalize", {"confirm": True, "slug": slug, "node_id": node_id}
    )
    assert code == 200 and out["ok"] is True, out
    job = studio_session.wait(out["job_id"])
    assert job["status"] == "done", job.get("error")
    prompts = llm.prompts("fiction_extract")
    assert len(prompts) == 2
    second_prompt = prompts[1]
    assert second_prompt != first_prompt, "重开后再抽取必须带差量（否则同一 prompt 白花钱）"
    assert "残图上有玄铁令的暗记" in second_prompt, "已入账事实应进「勿重复」提示"
    assert "袖口滴着雨水" in second_prompt

    # ⑪ 计费累计：LLM 调用数 == 各 job 声明之和，无隐性重复
    assert llm.count("fiction_beats") == 1
    assert llm.count("fiction_expand") == 1
    assert llm.count("fiction_extract") == 2  # 两次定稿各一次（第二次是差量重抽）
    assert llm.count("fiction_storyboard") == 1
    assert llm.count("fiction_speaker") == 0
    assert not [t for t, _ in llm.calls if t not in {
        "fiction_beats", "fiction_expand", "fiction_extract", "fiction_storyboard",
    }]
    assert lab["external"] == [], lab["external"]


# ── 链 3：MCP 候选面（stdio ↔ Studio 跨客户端） ──────────────────────────


def test_chain3_mcp_candidate_surface(studio_session: _Studio, lab: dict[str, Any]) -> None:
    """链 3：真 stdio JSON-RPC 写候选 → Studio HTTP 读到 → HTTP 采纳 → MCP 读面见真值。"""
    from musespiral.commands.mcp.server import McpStdioServer

    slug = "mcpbook"
    node_id = _make_book(
        studio_server=studio_session, slug=slug, title="候选书", body=BOOK2_BODY,
        cards=[_card("lin_wan", "林晚", identity="江宁织造之女"),
               _card("yu_pei", "半块玉佩", ctype="object", identity="凡品")],
    )
    truth = _truth_snapshot(lab["root"], slug)

    def _run_mcp(*, allow_candidates: bool, read_only: bool = False, client: str = "e2e-client"):
        lines = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05", "clientInfo": {"name": client}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "propose_state", "arguments": {
                 "slug": slug, "node_id": node_id, "kind": "entity_change", "confirm": True,
                 "entry": {"entity": "lin_wan", "field": "mood", "mode": "addition",
                           "value": "警觉", "at": f"{node_id}/s01",
                           "quote": "林晚把半块玉佩按进烛泪里"}}}},
        ]
        in_stream = StringIO("\n".join(json.dumps(m) for m in lines) + "\n")
        out_stream = StringIO()
        server = McpStdioServer(
            root=lab["root"], allow_candidates=allow_candidates, read_only=read_only,
            in_stream=in_stream, out_stream=out_stream,
        )
        server.run()
        return [json.loads(ln) for ln in out_stream.getvalue().splitlines() if ln.strip()]

    responses = _run_mcp(allow_candidates=True)
    assert len(responses) == 3
    assert responses[0]["result"]["serverInfo"]["name"] == "musespiral"
    names = {t["name"] for t in responses[1]["result"]["tools"]}
    assert {"propose_state", "stage_draft"} <= names
    assert not [n for n in names if n.startswith(("save_", "write_", "adopt_", "delete_"))]
    tool_result = responses[2]["result"]
    assert tool_result["isError"] is False, tool_result
    payload = json.loads(tool_result["content"][0]["text"])
    assert payload["channel"] == "propose_state"
    assert payload["origin"] == "mcp:e2e-client"

    # ① A 档合规：候选只落候选区，真值（Codex/账本/伏笔/树/正文）sha 全不变
    assert _truth_snapshot(lab["root"], slug) == truth
    patch_files = sorted((lab["root"] / f"{slug}.book" / "state" / "patches").glob("*.json"))
    assert len(patch_files) == 1
    on_disk = json.loads(patch_files[0].read_text(encoding="utf-8"))
    assert on_disk["origin"] == "mcp:e2e-client" and on_disk["channel"] == "mcp"

    # ② 候选跨客户端可见：Studio GET /api/book/patches 读到同一条
    code, patches = studio_session.get(f"/api/book/patches?slug={slug}&node={node_id}&status=pending")
    assert code == 200 and patches["ok"] is True, patches
    row = next(p for p in patches["proposals"] if p["kind"] == "entity_change")
    assert row["created_by"] == "mcp:e2e-client"

    # ③ 未采纳候选不进下一次装配上下文
    code, ctx = studio_session.get(f"/api/book/context?slug={slug}&node={node_id}&scene=s01")
    assert code == 200 and "警觉" not in json.dumps(ctx["layers"], ensure_ascii=False)

    # ④ [人工] Studio HTTP 采纳 → 真值变更；origin 审计标记随记录留存
    ids = [p["id"] for p in patches["proposals"]]
    code, out = studio_session.post("/api/book/patch/adopt", {"confirm": True, "slug": slug, "ids": ids})
    assert code == 200 and out["ok"] is True, out
    code, applied = studio_session.get(f"/api/book/patches?slug={slug}&node={node_id}&status=applied")
    applied_row = next(p for p in applied["proposals"] if p["id"] == ids[0])
    assert applied_row["created_by"] == "mcp:e2e-client"

    # ⑤ 跨客户端回读：MCP 的 codex_query 看得到刚采纳的真值
    cli_lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2024-11-05", "clientInfo": {"name": "e2e-reader"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "codex_query", "arguments": {"slug": slug, "entity_id": "lin_wan"}}},
    ]
    out_stream = StringIO()
    McpStdioServer(
        root=lab["root"], read_only=True,
        in_stream=StringIO("\n".join(json.dumps(m) for m in cli_lines) + "\n"),
        out_stream=out_stream,
    ).run()
    read_back = [json.loads(ln) for ln in out_stream.getvalue().splitlines() if ln.strip()]
    card_text = json.dumps(json.loads(read_back[1]["result"]["content"][0]["text"]), ensure_ascii=False)
    assert "警觉" in card_text

    # ⑥ 只读实例：propose_state 整工具被拒（含预览）
    ro = _run_mcp(allow_candidates=True, read_only=True)
    assert ro[2]["result"]["isError"] is True
    assert "read-only" in ro[2]["result"]["content"][0]["text"]
    assert len(sorted((lab["root"] / f"{slug}.book" / "state" / "patches").glob("*.json"))) == 1


_TRUTH_PREFIXES = ("codex/", "nodes/")
_TRUTH_FILES = (
    "tree.yaml",
    "book.yaml",
    "state/knowledge.jsonl",
    "state/hooks.json",
    "state/timeline.jsonl",
)


def _truth_snapshot(root: Path, slug: str) -> dict[str, str]:
    """书稿真值面的 sha256（候选写入不得触碰）。"""
    base = root / f"{slug}.book"
    out: dict[str, str] = {}
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(base).as_posix()
        if rel.startswith(_TRUTH_PREFIXES) or rel in _TRUTH_FILES:
            out[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


# ── 链 4：三条独立故障注入 ───────────────────────────────────────────────


def test_chain4_llm_unavailable_expand_fails_body_unchanged(
    studio_session: _Studio, lab: dict[str, Any]
) -> None:
    """链 4-a：LLM 不可用 → 扩写 job failed、正文 sha 不变、原因是可读中文。"""
    llm = lab["llm"]
    slug = "degrade-llm"
    node_id = _make_book(
        studio_server=studio_session, slug=slug, title="降级书", body=BOOK2_BODY,
        cards=[_card("lin_wan", "林晚")],
    )
    code, out = studio_session.post(
        "/api/book/beats/save",
        {"confirm": True, "slug": slug, "node_id": node_id, "sheet": {
            "schema_version": 1, "chapter": node_id, "brief": "x",
            "beats": [{"id": "b01", "title": "x", "purpose": "hook", "summary": "x",
                       "target_chars": 200, "status": "todo"}]}},
    )
    assert code == 200 and out["ok"] is True, out
    before = studio_session.get(f"/api/book/node?slug={slug}&node={node_id}")[1]

    llm.fail_tasks.add("fiction_expand")
    code, out = studio_session.post(
        "/api/book/expand", {"confirm": True, "slug": slug, "node_id": node_id, "bids": ["b01"]}
    )
    assert code == 200 and out["ok"] is True, out
    job = studio_session.wait(out["job_id"])
    assert job["status"] == "failed", job
    assert "模拟 LLM 不可用" in job["error"]
    assert "Traceback" not in job["error"]
    after = studio_session.get(f"/api/book/node?slug={slug}&node={node_id}")[1]
    assert after["sha256"] == before["sha256"] and after["candidates"] == []


def test_chain4_ollama_absent_recall_layer_explicitly_absent(
    studio_session: _Studio, lab: dict[str, Any]
) -> None:
    """链 4-b：Ollama 未运行 → 语义召回层显式缺席，其余层正常，不 500。"""
    monkeypatch = lab["monkeypatch"]
    monkeypatch.setenv("MUSESPIRAL_OLLAMA_HOST", "http://127.0.0.1:1")  # 关闭端口 = 未运行
    slug = "degrade-ollama"
    node_id = _make_book(
        studio_server=studio_session, slug=slug, title="降级书", body=BOOK2_BODY,
        cards=[
            _card("lin_wan", "林晚", identity="江宁织造之女"),
            _card("gu_yan", "顾岩", identity="锦衣卫百户"),
            # lore 卡提供召回候选块——没有块时 recall 走 empty（层在场但空），
            # 探测根本不会发生；要有块才走到「Ollama 探测失败 → unavailable」
            _card("lore_world", "江宁旧事", ctype="lore", identity="设定集"),
        ],
    )
    # lore 卡的正文是召回候选块来源（按段落切块）
    code, out = studio_session.post(
        "/api/book/codex/save",
        {"confirm": True, "slug": slug, "card": {
            **_card("lore_world", "江宁旧事", ctype="lore", identity="设定集"),
            "body": "江宁织造曾有旧案，牵扯玄铁令。\n雨夜常有更夫过城门。"}},
    )
    assert code == 200 and out["ok"] is True, out
    code, ctx = studio_session.get(f"/api/book/context?slug={slug}&node={node_id}&scene=s01")
    assert code == 200 and ctx["ok"] is True, ctx  # 不 500
    assert ctx["manifest"]["recalled"] == "unavailable"
    assert ctx["manifest"]["layer_status"]["recalled"] == "absent"
    assert ctx["manifest"]["layer_status"]["pov_card"] == "present"
    assert ctx["layers"]["pov_card"].strip()


def test_chain4_booksource_timeout_plan_fails_without_job(
    studio_session: _Studio, lab: dict[str, Any]
) -> None:
    """链 4-c：书源超时 → plan 阶段就失败（不进 job），原因是可读中文。"""
    monkeypatch = lab["monkeypatch"]
    from musespiral.infra import bookengine

    monkeypatch.delenv("MUSESPIRAL_ENGINE_MOCK", raising=False)

    def _boom(*_args: Any, **_kwargs: Any):
        raise bookengine.BookEngineUnavailable(
            "bookengine 未就绪（http://127.0.0.1:8792 不可达: timed out）"
        )

    monkeypatch.setattr(bookengine, "_request_json", _boom)
    monkeypatch.setattr(bookengine, "_get", _boom)

    # 零 job：先塞一条哨兵行，跑完只剩它——证明「没有新增 job」而非「本来就没读过目录」
    sentinel = JobStore().create("status", {"probe": "chain4-booksource-timeout"})
    code, out = studio_session.post(
        "/api/deconstruct/plan",
        {"confirm": True, "source": "bookengine",
         "sourceUrl": "https://mock.example/source", "bookUrl": "https://mock.example/book/1"},
    )
    assert code == 400 and out["ok"] is False, out
    assert "书源不可达" in out["error"] and "timed out" in out["error"]
    assert "Traceback" not in out["error"]
    jobs = JobStore().list(limit=None)
    assert [j["id"] for j in jobs] == [sentinel["id"]], jobs


# ── 通过标准：零污染 + 零出网 ────────────────────────────────────────────


def test_zero_pollution_and_zero_egress(lab: dict[str, Any]) -> None:
    """零污染 + 零出网零计费：跑一条真链，不该动的目录 sha 不变、外部网络 0 次。

    `~/.musespiral` 用结构性证明（`config.home_dir()` 指 tmp）而非整树哈希——该目录
    有常驻 Studio 守护进程并发写，整树哈希会假红（见本文件 docstring）。
    """
    llm = lab["llm"]
    docs_ai = Path(__file__).resolve().parents[3] / "docs" / "ai-knowledge-base"
    docs_before = _dir_sha(docs_ai)

    root = lab["root"]
    server = _Studio(root)
    try:
        slug = "pollution"
        node_id = _make_book(
            studio_server=server, slug=slug, title="零污染书", body=BOOK2_BODY,
            cards=[_card("lin_wan", "林晚")],
        )
        code, out = server.post(
            "/api/book/beats/save",
            {"confirm": True, "slug": slug, "node_id": node_id, "sheet": {
                "schema_version": 1, "chapter": node_id, "brief": "x",
                "beats": [{"id": "b01", "title": "x", "purpose": "hook", "summary": "x",
                           "target_chars": 200, "status": "todo"}]}},
        )
        assert code == 200 and out["ok"] is True, out
        code, out = server.post(
            "/api/book/expand", {"confirm": True, "slug": slug, "node_id": node_id, "bids": ["b01"]}
        )
        assert code == 200 and out["ok"] is True, out
        assert server.wait(out["job_id"])["status"] == "done"
    finally:
        server.close()

    # 隔离：home 指 tmp（真实 ~/.musespiral 无路径可达）
    assert config.home_dir() == lab["home"]
    assert config.home_dir() != Path.home() / ".musespiral"
    # 真实 docs 整树 sha 不变
    assert _dir_sha(docs_ai) == docs_before
    # 真实 home 无本测试标记
    assert not (Path.home() / ".musespiral" / f"{slug}.book").exists()
    # 零出网：无任何非回环 urlopen
    assert lab["external"] == []
    # 零计费：LLM 桩被调用（链确实发起了 LLM 路径），且真实入口从未触网
    assert llm.count("fiction_expand") == 1

    # 旁路书零污染（同一 root 内另建一本书，链不得碰它）
    server2 = _Studio(root)
    try:
        _make_book(server2, slug="bystander2", title="旁观2", body="旁观。\n",
                   cards=[_card("b", "旁观")])
        sha = _dir_sha(root / "bystander2.book")
        code, out = server2.post(
            "/api/book/beats/save",
            {"confirm": True, "slug": "pollution", "node_id": node_id, "sheet": {
                "schema_version": 1, "chapter": node_id, "brief": "x",
                "beats": [{"id": "b01", "title": "x", "purpose": "hook", "summary": "x",
                           "target_chars": 200, "status": "todo"}]}},
        )
        assert code == 200 and out["ok"] is True, out
        assert _dir_sha(root / "bystander2.book") == sha
    finally:
        server2.close()
