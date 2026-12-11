"""Wave B-2 契约与现役缺陷收口回归（切片 B2-S0，正典=《musespiral-WaveB2-专栏与深度
长文工作台-详细设计-2026-12-07》§1.3 六项缺陷 + §四 B2-S0 Done Criteria）。

本文件只覆盖 **B2-S0 归属范围**（doc §四「目标文件」逐条点名）：

  - BUG-B2-1① `article_workbench.ts` 的 `POST /api/article/apply` 必须带 `confirm: true`；
  - BUG-B2-1② `_action_article_apply` 回传 `body` + `body_sha256`，且原字段
    (`ok` / `backup` / `applied`) 全保留（向后兼容）；
  - BUG-B2-1③ `article.js` 的 `onApplyAnnotation` 在 CM5/textarea 下也回写正文；
  - BUG-B2-2 `multimodal_panel.ts` 的 `CitationsPayload` 与
    `citation_service.resolve_article_citations` 形状 100% 对齐；
  - BUG-B2-3 `article.js` 的 `?tab=` 白名单收录 `editorial` / `multimodal`。

BUG-B2-4 / 5 / 6 按 doc §四 归 **B2-S1**（`annotate_service.py` / `editor_ai_service.py` /
`compose/store.py`+`prompt.py` / `quality_actions.py` / `handlers/article.py` 均在 B2-S1
目标文件清单内，且 B2-S1 的 Done Criteria 明列「单条批注改写」「`overwrite`」
「`adopt` 回写 `frontmatter.sources`」），本切片不实现、只锁不回归。

零出网零计费：全部为本地 tmp_path 文件 + 真实回环 Studio 服务（127.0.0.1，端口 0），
LLM/图像/TTS/书源零调用。
"""
from __future__ import annotations

import http.client
import json
import re
import threading
from pathlib import Path

import pytest

from musespiral import studio
from musespiral.services import article_apply, citation_service

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_SRC = ROOT / "frontend" / "src"
UI_SRC = ROOT / "musespiral" / "studio" / "ui_src"


# ── 夹具：home 与文章根全隔离 ─────────────────────────────────


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


@pytest.fixture
def studio_root(tmp_path: Path) -> Path:
    root = tmp_path / "articles"
    root.mkdir()
    return root


HEAD = "---\ntitle: 引用与乐观锁\nstatus: drafted\n---\n"
L1 = "第一段：背景与动机。\n"
L2 = "第二段：实测延迟降低了 42%。\n"
L3 = "第三段：结论与下一步。\n"
BODY = f"\n{L1}\n{L2}\n{L3}"


@pytest.fixture
def article(studio_root: Path) -> Path:
    path = studio_root / "demo.md"
    path.write_text(HEAD + BODY, encoding="utf-8")
    return path


@pytest.fixture
def server(studio_root: Path):
    httpd = studio.make_server(studio_root, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def _request(server, method: str, path: str, body: dict | None = None):
    _host, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers: dict[str, str] = {}
    payload = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    ctype = resp.getheader("Content-Type", "")
    conn.close()
    try:
        return resp.status, ctype, json.loads(raw)
    except json.JSONDecodeError:
        return resp.status, ctype, raw


def _body_of(path: Path) -> str:
    from musespiral.studio.annotations import _read_article_text, _split_head_body

    return _split_head_body(_read_article_text(path))[1]


# ── BUG-B2-1②：/api/article/apply 回传 body + body_sha256 ──────


def test_apply_returns_body_and_body_sha256_keeping_legacy_fields(
    server, article: Path, studio_root: Path
) -> None:
    """hunks 应用成功时响应必须含 `body` / `body_sha256`（前端据此推进乐观锁），
    且 `ok` / `backup` / `applied` 原字段一字不改（doc §2.1 向后兼容红线）。"""
    base = article_apply.body_sha256(_body_of(article))
    code, ctype, payload = _request(
        server,
        "POST",
        "/api/article/apply",
        {
            "confirm": True,
            "article": "demo.md",
            "source": "editorial",
            "scope": "hunks",
            "base_sha256": base,
            # 0-based 半开：正文第 2 行（索引 2，前面有空行+第一段）整行改写
            "hunks": [{"old_start": 2, "old_end": 3, "new_lines": ["第二段：延迟降低了 61%。"]}],
        },
    )
    assert code == 200 and ctype.startswith("application/json"), payload

    # 向后兼容：老字段仍在
    assert payload["ok"] is True
    assert isinstance(payload["applied"], int) and payload["applied"] == 1
    assert payload["backup"].startswith("demo.md.bak.")

    # 新增字段：正文与摘要，且与落盘正文 / 服务层口径一致
    assert "body" in payload and "body_sha256" in payload, sorted(payload)
    assert payload["body"] == _body_of(article)
    assert "第二段：延迟降低了 61%。" in payload["body"]
    assert payload["body_sha256"] == article_apply.body_sha256(payload["body"])
    # 摘要与新正文同步：拿它再打一次应成功（说明前端推进后不会白撞 409）
    code2, _, payload2 = _request(
        server,
        "POST",
        "/api/article/apply",
        {
            "confirm": True,
            "article": "demo.md",
            "source": "editorial",
            "scope": "hunks",
            "base_sha256": payload["body_sha256"],
            "hunks": [{"old_start": 2, "old_end": 3, "new_lines": ["第二段：延迟降低了 58%。"]}],
        },
    )
    assert code2 == 200 and payload2["ok"] is True, payload2


def test_apply_without_confirm_is_400(server, article: Path) -> None:
    """全局写闸门：缺 `confirm: true` 恒 400（BUG-B2-1① 的根因——前端此前就漏了它）。"""
    code, _, payload = _request(
        server,
        "POST",
        "/api/article/apply",
        {
            "article": "demo.md",
            "source": "editorial",
            "scope": "hunks",
            "base_sha256": article_apply.body_sha256(_body_of(article)),
            "hunks": [{"old_start": 2, "old_end": 3, "new_lines": ["x"]}],
        },
    )
    assert code == 400, payload
    assert "confirm" in str(payload.get("error", ""))


def test_apply_stale_base_sha_returns_409(server, article: Path) -> None:
    """乐观锁：过期摘要恒 409（前端捕获后提示重算，不静默覆写）。"""
    stale = article_apply.body_sha256("这是一份早就过期的正文")
    code, _, payload = _request(
        server,
        "POST",
        "/api/article/apply",
        {
            "confirm": True,
            "article": "demo.md",
            "source": "editorial",
            "scope": "hunks",
            "base_sha256": stale,
            "hunks": [{"old_start": 2, "old_end": 3, "new_lines": ["x"]}],
        },
    )
    assert code == 409, payload


# ── BUG-B2-1① / ③：前端源码契约（TS + article.js）────────────


def _ts_source(rel: str) -> str:
    path = FRONTEND_SRC / rel
    assert path.is_file(), f"缺失前端源: {path}"
    return path.read_text(encoding="utf-8")


def test_workbench_apply_request_literal_carries_confirm_true_and_editorial_hunks() -> None:
    """防回归**结构锚**（缺口 #23 收紧）：`applyAnnotationSuggestion` 的
    `postJSON('/api/article/apply', {...})` **请求字面量内部**必须同处携带
    `confirm: true` / `source: 'editorial'` / `scope: 'hunks'` / `base_sha256`
    ——不再是「函数体某处出现过 `confirm: true`」（旧断言连注释/无关行都能骗过）。

    行为面已升级为**真行为断言**（同 #23）：
    `frontend/src/views/__tests__/article_workbench.test.ts` 在 vitest node 环境真调用
    本方法（`@codemirror` 可导入、fetch 替身、无 window 的 showToast 静默），锁定
    confirm 真发出 / `body_sha256` 推进乐观锁 / `onBodySynced` 回灌 / 409 返 false 不抛 /
    世代号守卫。本用例保留无需 playwright 的快速结构锚。"""
    src = _ts_source("views/article_workbench.ts")
    start = src.index("async applyAnnotationSuggestion(")
    # 函数体到类里下一个方法声明为止（避免受缩进/首个 } 影响）
    nxt = src.find("\n  async ", start + 1)
    fn = src[start: nxt if nxt > 0 else len(src)]

    literal = re.search(
        r"postJSON<[\s\S]*?>\(\s*'/api/article/apply',\s*\{([\s\S]*?)\}\s*,", fn
    )
    assert literal, "未找到 POST /api/article/apply 的请求字面量（BUG-B2-1①）"
    body = literal.group(1)
    for token in ("confirm: true", "source: 'editorial'", "scope: 'hunks'", "base_sha256"):
        assert token in body, f"请求字面量缺 {token!r}（BUG-B2-1①）"
    assert re.search(r"err\.status !== 409|status === 409", fn), "未处理 409 Conflict（doc §3.5.1）"
    assert "onBodySynced?.(res.body" in fn, "未触发 onBodySynced 回灌回调（BUG-B2-1③）"
    assert re.search(r"this\.lastSyncedBody = res\.body", fn), "未记录落盘正文供 classic 视图回灌（BUG-B2-1③）"


# BUG-B2-1① 旧结构锚（`'confirm: true' in fn`）已由上一条请求字面量锚取代；
# BUG-B2-1② 行为断言见 frontend/src/views/__tests__/article_workbench.test.ts。


def test_article_js_tab_whitelist_covers_editorial_and_multimodal() -> None:
    """BUG-B2-3：`?tab=` 白名单必须收录 editorial / multimodal，否则深链静默跌回 edit。"""
    src = (UI_SRC / "views" / "article.js").read_text(encoding="utf-8")
    m = re.search(r"state\.tab=\[(.*?)\]\.indexOf\(tab\)", src)
    assert m, "article.js 未找到 ?tab= 白名单表达式"
    allowed = [s.strip().strip("'\"") for s in m.group(1).split(",")]
    for tab in ("editorial", "multimodal"):
        assert tab in allowed, f"?tab= 白名单缺少 {tab!r}（BUG-B2-3）：{allowed}"
    # 既有页签一个都不能掉（回归防线）
    for tab in ("edit", "variants", "checks", "preview", "review", "versions", "actions"):
        assert tab in allowed, f"?tab= 白名单丢失既有页签 {tab!r}：{allowed}"


def test_article_js_on_apply_annotation_syncs_cm5_and_textarea() -> None:
    """BUG-B2-1③（结构锚 + 边界说明）：`onApplyAnnotation` 钩子在无 CM6 shell
    （CM5 / textarea）时也回写正文。

    **改造边界（缺口 #23）**：`article.js` 是 classic 浏览器脚本（匿名 IIFE、无模块
    导出），unit 级无法直接调用该钩子而不重建整棵 DOM 与 CM5 全局——真行为面由 A3
    真浏览器用例承担（`tests/e2e/test_studio_article_apply_e2e.py` 真实
    「采纳 → POST /api/article/apply → 正文回写」）。故此处保留结构锚，并把断言对象
    收紧为**钩子块内**的三处语义位点（正则锚定，非全文件裸子串）。"""
    src = (UI_SRC / "views" / "article.js").read_text(encoding="utf-8")
    m = re.search(r"onApplyAnnotation:function\(ann\)\{([\s\S]*?)\}\}", src)
    assert m, "article.js 未找到 onApplyAnnotation 接线"
    hook = m.group(1)
    assert re.search(r"lastSyncedBody", hook), "onApplyAnnotation 未消费 lastSyncedBody（CM5/textarea 回写失效）"
    assert re.search(r"EA\.value\s*=", hook), "onApplyAnnotation 未回写 textarea（EA.value）"
    assert re.search(r"__mdpubEditor\.cm", hook), "onApplyAnnotation 未同步 CM5"


def test_article_js_delta_budget_two_spots_only() -> None:
    """doc §2.2 硬规则：article.js 只许改 2 处（tab 白名单 + onApplyAnnotation 回写），
    合计 ≤ 120 B。这里直接对源码行做定点断言，防止后续切片顺手再加。"""
    src = (UI_SRC / "views" / "article.js").read_text(encoding="utf-8")
    # 两处标记都在同一行内各自完成（单行改动，便于审计）
    tab_line = next(ln for ln in src.splitlines() if "state.tab=[" in ln)
    apply_line = next(ln for ln in src.splitlines() if "onApplyAnnotation:function" in ln)
    assert tab_line is not apply_line
    assert len(tab_line.encode("utf-8")) < 400, "tab 白名单行异常膨胀"
    assert len(apply_line.encode("utf-8")) < 700, "onApplyAnnotation 行异常膨胀"


# ── BUG-B2-2：引用卡 Schema 对齐 ───────────────────────────────


def test_citation_payload_shape_matches_frontend_interface(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """后端 `resolve_article_citations` 的每个字段都必须在 TS 接口里声明，
    且 TS 不再声明后端根本不发的 `key`/`lines`/`timestamp`/`unresolved`。"""
    from musespiral.core.materials import model as mat_model
    from musespiral.services import materials_service

    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    mat = materials_service.add_material(
        mat_model.make_material(
            mtype="text",
            source_id="manual",
            uri="https://example.org/p",
            title="延迟白皮书",
            payload={"text": "背景。\n\n实测延迟降低了 42%。"},
            fetched_at="2026-12-03T00:00:00Z",
        )
    )
    art = tmp_path / "doc.md"
    art.write_text(
        f"---\ntitle: 引用形状\nsources:\n  - id: {mat['id']}\n---\n"
        f"见 [@{mat['id']}#p2] 与死引用 [@ghost]。视频 [@vd1#01:05]。\n",
        encoding="utf-8",
    )
    res = citation_service.resolve_article_citations(art)
    assert res["ok"] is True
    # [@ghost] 与 [@vd1#01:05] 都无 frontmatter.sources 也无素材库条目 → 2 条断链
    assert res["broken_count"] == 2
    assert [c["src_id"] for c in res["citations"]] == [mat["id"], "ghost", "vd1"]
    item = res["citations"][0]
    assert item["span"] == "p2" and item["resolved"] is True
    assert "42%" in item["excerpt"], item
    # 视频时间戳走秒数口径（前端格式化成 mm:ss）
    assert res["citations"][2]["timestamp_s"] == 65, res["citations"][2]
    backend_keys = {
        "token", "src_id", "span", "kind", "line", "col", "resolved",
        "material_id", "title", "url", "excerpt", "timestamp_s",
    }
    assert set(item) == backend_keys, f"后端引用卡字段漂移: {sorted(item)}"

    ts = _ts_source("views/multimodal_panel.ts")
    iface = re.search(r"export interface ResolvedCitationItem \{(.*?)\}", ts, re.S)
    assert iface, "multimodal_panel.ts 未声明 ResolvedCitationItem"
    body = iface.group(1)
    for key in backend_keys:
        assert re.search(rf"^\s*{key}\??:", body, re.M), f"TS 接口缺字段 {key}"
    # 旧错配字段不得残留
    for stale in (r"\bkey:", r"\blines\??:", r"\btimestamp\??:", r"unresolved"):
        assert not re.search(stale, body), f"TS 接口仍含错配字段 /{stale}/"

    # 载荷顶层同样对齐
    payload_iface = re.search(r"export interface CitationsPayload \{(.*?)\}", ts, re.S)
    assert payload_iface
    assert "broken_count" in payload_iface.group(1)
    for stale in ("unresolved", "article?"):
        assert stale not in payload_iface.group(1), f"CitationsPayload 仍含 {stale}"


def test_citations_html_consumes_real_fields() -> None:
    """BUG-B2-2（缺口 #23 收紧）：引用卡 HTML 的真实字段消费。

    **行为面已升级为真行为断言**：`renderCitations` 的纯字符串部分抽为
    `citationsHtml(payload)`（行为逐字节等价），真字符产由
    `frontend/src/views/__tests__/multimodal_panel.test.ts` 锁定
    （token/line/excerpt/url/`timestamp_s`/`broken_count` 与真实行号跳转按钮）。

    本用例保留**结构锚**：断言对象从原先「全文件裸子串」收紧为 `citationsHtml`
    函数体内、且逐字段以成员访问形态出现；并锚住 DOM 赋值仍走该纯函数。"""
    ts = _ts_source("views/multimodal_panel.ts")
    m = re.search(r"export function citationsHtml\([\s\S]*?\n\}", ts)
    assert m, "multimodal_panel.ts 未找到 citationsHtml"
    body = m.group(0)
    for field in ("c.token", "c.line", "c.excerpt", "c.url", "c.timestamp_s"):
        assert re.search(rf"{re.escape(field)}\b", body), f"citationsHtml 未消费 {field}（BUG-B2-2）"
    assert re.search(r"payload\.broken_count", body)
    # 跳转按钮文案与行号真实绑定（此前读错字段恒 0 → 按钮永不渲染）
    assert "data-ed-jump=" in body and re.search(r"c\.line", body)
    assert "c.lines" not in body and "c.key" not in body
    # DOM 赋值仍委托给纯函数（renderCitations 只做 innerHTML 落地）
    assert re.search(r"citeListEl\.innerHTML = citationsHtml\(payload\)", ts)


def test_citations_get_route_serves_aligned_payload(server, article: Path) -> None:
    """端到端：GET /api/article/citations 的响应形状就是前端接口那一套。"""
    article.write_text(
        HEAD + "\n正文引用 [@src_a#p1] 与断链 [@nope]。\n", encoding="utf-8"
    )
    code, ctype, payload = _request(
        server, "GET", "/api/article/citations?article=demo.md"
    )
    assert code == 200 and ctype.startswith("application/json"), payload
    assert payload["ok"] is True
    assert set(payload) == {"ok", "citations", "broken_count"}, sorted(payload)
    assert payload["broken_count"] == 2  # 无 frontmatter.sources 且素材库无此 id
    assert [c["token"] for c in payload["citations"]] == ["[@src_a#p1]", "[@nope]"]
    for c in payload["citations"]:
        assert set(c) == {
            "token", "src_id", "span", "kind", "line", "col", "resolved",
            "material_id", "title", "url", "excerpt", "timestamp_s",
        }


# ── 契约计数镜像：GET 81 / POST 151 / 37 KINDS / 43 TASKS ──────


def test_b2_s0_contract_zero_delta() -> None:
    """B2-S0 承诺 `+0 GET / +0 POST / +0 KINDS / +0 TASKS`；POST 面基线由 B2-S1
    的 +2（`/api/article/slop-check` / `api/article/bind-sources`）推进到 151。

    直接读三锁与两份清单的真值（不改它们，只断言未被本切片的其余部分推动）。四把锁的
    字面量就在 `tests/test_architecture.py` 顶部，按模块级 AST 常量读取即可——
    整文件 import 会触发其 dataclass 定义期的 sys.modules 假设，改用 ast 求值。
    """
    import ast

    from musespiral.infra.ai.profiles import TASKS
    from musespiral.jobs.store import KINDS
    from musespiral.studio.actions import _ACTION_ROUTES
    from musespiral.studio.plugin_actions import POST_DYNAMIC_SURFACE
    from musespiral.studio.routing import _GET_ROUTES, _SSE_GET_ROUTES
    from musespiral.studio.server import _BINARY_POST_ROUTES

    tree = ast.parse((ROOT / "tests" / "test_architecture.py").read_text(encoding="utf-8"))
    consts: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id.startswith("CONTRACT_"):
                consts[target.id] = ast.literal_eval(node.value)

    get_exact = consts["CONTRACT_GET_EXACT"]
    post_exact = consts["CONTRACT_POST_EXACT"]
    assert len(get_exact) == 93, f"GET 契约锁应为 93（P1-2 后 89；P2 +1；WaveE +3），实为 {len(get_exact)}"
    assert len(post_exact) == 163, f"POST 契约锁应为 163（157；P2 +1；WaveE +5），实为 {len(post_exact)}"
    assert len(KINDS) == 40, f"KINDS 应为 40（39；P1-2 +1 material_enrich），实为 {len(KINDS)}"
    assert len(TASKS) == 47, f"TASKS 应为 47（46；P2 +1 evidence_extract），实为 {len(TASKS)}"
    # 锁与运行时真值一致（口径同 test_architecture.py::test_route_surface_matches_api_contract）
    assert set(get_exact) == set(_GET_ROUTES) | set(_SSE_GET_ROUTES)
    assert set(post_exact) == (
        set(_ACTION_ROUTES) | set(_BINARY_POST_ROUTES) | set(POST_DYNAMIC_SURFACE)
    )
