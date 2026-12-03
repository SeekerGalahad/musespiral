"""POST /api/article/apply 契约测试（闭环收口 C3，正典=《musespiral-闭环收口-功能与后端设计-
2026-12-01》§6.1/§6.2/§10.1/§十二「应用改写」行）。

覆盖：整篇应用改正文不动 frontmatter；备份存在且可经既有版本池端点恢复；选段应用
唯一命中 / 不唯一 400 / 找不到 400；annotated + selection 400（只支持整篇）；
quality_fix 选段；形状错 400；文章或产物不存在时的可读错误。
真实回环服务器 + tmp_path 与 MUSESPIRAL_HOME 全隔离；全程零网络。
"""
from __future__ import annotations

import http.client
import json
import os
import threading
from pathlib import Path

import pytest

from musespiral import studio

ORIGINAL_HEAD = (
    "---\n"
    "title: 缓存优化三步走\n"
    "status: reviewed\n"
    "---\n"
)
P1 = "缓存失效看似随机，其实有迹可循。\n"
P2 = "先看键的分布，再看过期策略，最后才是内存上限。\n"
P3 = "把三件事放在一起考虑，参数就不再是拍脑袋。\n"
ORIGINAL_BODY = f"\n{P1}\n{P2}\n{P3}"
# 修复稿：P2 改了措辞、P3 后新增一段；P1 原样
FIXED_P2 = "先看键的分布，再看过期策略，最后才是内存上限（按实际流量留余量）。\n"
FIXED_P3 = P3
NEW_PARA = "动手之前，先把命中率量出来。\n"
FIXED_BODY = f"\n{P1}\n{FIXED_P2}\n{FIXED_P3}\n{NEW_PARA}"
ANNOTATED_BODY = "\n这是一篇按批注整篇改写过的正文。\n\n与原文没有逐段对应关系。\n"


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


def _write_product(root: Path, source: str, body: str, stem: str = "demo") -> Path:
    """落一份产物：frontmatter 故意与原文不同（多 ai_model、title 改写）——证明应用时只取正文。"""
    path = root / f"{stem}.{source}.md"
    path.write_text(
        f"---\ntitle: 【改】缓存优化三步走\nstatus: reviewed\nai_model: some-model\n---\n{body}",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def article(studio_root: Path) -> Path:
    path = studio_root / "demo.md"
    path.write_text(ORIGINAL_HEAD + ORIGINAL_BODY, encoding="utf-8")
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
    host, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers: dict[str, str] = {}
    payload = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    data = resp.read()
    ctype = resp.getheader("Content-Type", "")
    conn.close()
    try:
        return resp.status, ctype, json.loads(data)
    except json.JSONDecodeError:
        return resp.status, ctype, data


def _apply(server, **body):
    return _request(server, "POST", "/api/article/apply", {"confirm": True, **body})


def _body_of(path: Path) -> str:
    """按同一刀法取正文（frontmatter 头之后），供断言。"""
    from musespiral.studio.annotations import _read_article_text, _split_head_body

    return _split_head_body(_read_article_text(path))[1]


def test_apply_route_registered() -> None:
    """契约面：article/apply 在动作表、不在 GET 表（增删即红）；方法不符 405。"""
    from musespiral.studio.actions import _ACTION_ROUTES
    from musespiral.studio.routing import _GET_ROUTES

    assert "/api/article/apply" in _ACTION_ROUTES
    assert "/api/article/apply" not in _GET_ROUTES


@pytest.mark.parametrize("source", ["annotated", "quality_fix"])
def test_apply_all_replaces_body_keeps_frontmatter(server, article: Path, studio_root: Path, source: str) -> None:
    """scope=all（缺省）：正文整篇换成产物正文；frontmatter 字节不动（产物的 frontmatter 不带入）。"""
    original = article.read_bytes()
    product_body = ANNOTATED_BODY if source == "annotated" else FIXED_BODY
    _write_product(studio_root, source, product_body)
    code, ctype, payload = _apply(server, article="demo.md", source=source)
    assert code == 200 and ctype.startswith("application/json"), payload
    # applied = 全文改动块数（整篇应用不再是字面 "all"）：修复稿改了 P2、末尾新增一段 = 2 块
    assert payload["ok"] is True and isinstance(payload["applied"], int) and payload["applied"] >= 1
    if source == "quality_fix":
        assert payload["applied"] == 2, payload
    now = article.read_text(encoding="utf-8")
    assert _body_of(article) == product_body  # 正文=产物正文
    assert now.startswith(ORIGINAL_HEAD)  # frontmatter 头字节不动
    assert "ai_model" not in now and "【改】" not in now  # 产物 frontmatter 的差异不带入
    assert article.read_bytes() != original
    # 备份落在版本池：<stem>.md.bak.<时间戳>，内容=应用前整文件
    backup = studio_root / payload["backup"]
    assert backup.name.startswith("demo.md.bak.") and backup.read_bytes() == original


def test_apply_backup_is_restorable_through_version_pool(server, article: Path, studio_root: Path) -> None:
    """回退保障（§6.2）：应用后备份在版本池清单里，经既有 /api/article/restore 恢复成应用前的字节。"""
    original = article.read_bytes()
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(server, article="demo.md", source="quality_fix")
    assert code == 200 and article.read_bytes() != original
    version = payload["backup"].split(".bak.", 1)[1]  # 版本 id = 池内时间戳
    code, _, listing = _request(server, "GET", "/api/article/diff?path=demo.md")
    assert code == 200 and version in [v["id"] for v in listing["versions"]]
    code, _, restored = _request(
        server, "POST", "/api/article/restore",
        {"confirm": True, "article": "demo.md", "version": version},
    )
    assert code == 200 and restored["ok"] is True, restored
    assert article.read_bytes() == original  # 可恢复=字节回到应用前


def test_apply_selection_unique_hit_replaces_only_that_paragraph(server, article: Path, studio_root: Path) -> None:
    """scope=selection（仅 quality_fix）：选段在正文恰好一处 → 只换与选段相交的改动块，
    其余正文原样；applied=命中的改动块数。"""
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected=P2,
    )
    assert code == 200 and payload["ok"] is True, payload
    assert payload["applied"] == 1
    assert _body_of(article) == f"\n{P1}\n{FIXED_P2}\n{P3}"  # P1/P3 与「未选中的新增段」都不动
    assert (studio_root / payload["backup"]).read_text(encoding="utf-8") == ORIGINAL_HEAD + ORIGINAL_BODY


def test_apply_selection_spanning_two_hunks_counts_both(server, article: Path, studio_root: Path) -> None:
    """选段跨两个改动块（改过的 P2 + P3 后新增的段落）→ 两处都应用，applied=2。
    （P2 与 P3 之间隔着空行，选段须带上它才与正文逐字一致。）"""
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected=P2 + "\n" + P3,
    )
    assert code == 200 and payload["applied"] == 2, payload
    assert _body_of(article) == f"\n{P1}\n{FIXED_P2}\n{P3}\n{NEW_PARA}"


def test_apply_selection_substring_inside_changed_paragraph_applies_whole_block(
    server, article: Path, studio_root: Path
) -> None:
    """选段落在改动段落内部（只选半句）→ 按段替换：整个改动块换成产物里的对应段，不产生半句拼接。"""
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected="最后才是内存上限。",
    )
    assert code == 200 and payload["applied"] == 1, payload
    assert _body_of(article) == f"\n{P1}\n{FIXED_P2}\n{P3}"


def test_apply_selection_not_unique_is_400_and_writes_nothing(server, article: Path, studio_root: Path) -> None:
    """选段在正文出现多处 → 400「不唯一」；文章字节不动、不进版本池。"""
    original = article.read_bytes()
    repeated = "缓存失效看似随机，其实有迹可循。\n"
    article.write_text(ORIGINAL_HEAD + f"\n{repeated}\n{repeated}", encoding="utf-8")
    original = article.read_bytes()
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(server, article="demo.md", source="quality_fix", scope="selection", selected=repeated)
    assert code == 400 and payload["ok"] is False
    assert "不唯一" in payload["error"]
    assert article.read_bytes() == original
    assert not list(studio_root.glob("demo.md.bak*"))


def test_apply_selection_not_found_is_400(server, article: Path, studio_root: Path) -> None:
    """选段在原文正文里找不到（0 处命中）→ 400「找不到」；文章不动。"""
    original = article.read_bytes()
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected="正文里没有的句子。",
    )
    assert code == 400 and payload["ok"] is False
    assert "找不到" in payload["error"]
    assert article.read_bytes() == original


def test_apply_selection_on_unchanged_text_is_400(server, article: Path, studio_root: Path) -> None:
    """选段落在修复稿没改的段落 → 400「没有对应改动」（不是静默成功、不入版本池）。
    本条用手写夹具选首段；末段的同一断言必须走真实产出路径（产物没有文件尾换行），
    见下方 test_apply_selection_unchanged_last_paragraph_real_producer_is_400。"""
    original = article.read_bytes()
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected=P1,
    )
    assert code == 400 and payload["ok"] is False
    assert "没有对应改动" in payload["error"]
    assert article.read_bytes() == original and not list(studio_root.glob("demo.md.bak*"))


# ── 评审修复（独立评审 2026-12-01）：产物的真实形态没有文件尾换行 ──────────────────────
#
# 两种产物都经 frontmatter.dumps 落盘：模板在 `---` 与正文之间恒放一个空行、整篇再 .strip()
# ——产物正文至少以 \n 开头、**没有尾换行**。质量环的正文还先 .strip()（quality_loop.py:128
# `content = _strip_code_fence(…).strip()`，恰一个首行空行）；批注改写只在 _strip_code_fence 的
# 围栏分支 strip（rewrite_service.py:80-85），未带围栏的回文原样落盘（annotate_service.py:93 无
# .strip()）——首部空行保留、可以不止一个，尾换行仍被 dumps 去掉。
# 上面的手写夹具产物以 \n 结尾，掩盖了尾换行这一点：按带行尾符的整行对齐时原文末段 `…。\n` ≠
# 产物 `…。`，末段被当成改动块——选中未改动的末段会 200 applied=1（只掉了文件尾换行、
# 白入一次版本池）；末段与上一行相邻（列表、无空行）时还会把相邻行的改动一并写进正文。
# 下面的用例改走真实产出路径（chat 替身，零网络；MUSESPIRAL_HOME 已隔离）。


def _real_quality_fix(monkeypatch: pytest.MonkeyPatch, article: Path, ai_text: str) -> Path:
    """经真实 quality_loop._ai_fix 产出 <stem>.quality_fix.md：AI 回文 → .strip() → frontmatter.dumps
    落盘（chat_policed 替身，零网络）。"""
    from musespiral.services import quality_loop

    monkeypatch.setattr(quality_loop, "chat_policed", lambda messages, **kwargs: {"text": ai_text})
    preview = quality_loop.fix_preview_path(article)
    quality_loop._ai_fix(article, preview, [("FAIL", "示意：有一项未过")], chat_fn=None)
    return preview


def _real_annotated(monkeypatch: pytest.MonkeyPatch, article: Path, ai_text: str) -> Path:
    """经真实 annotate_service.annotate_rewrite 产出 <stem>.annotated.md（chat 替身，零网络）：
    回文原样经 _strip_code_fence（只有围栏分支 strip）交给 frontmatter.dumps。"""
    from musespiral.services import annotate_service

    monkeypatch.setattr(annotate_service, "chat", lambda messages, **kwargs: ai_text)
    notes = [{"line_start": 1, "line_end": 1, "comment": "结尾改稳一点"}]
    return annotate_service.annotate_rewrite(article, notes)


# 真实产出路径的修复稿：只改 P2 的措辞，P1 / P3 原样，**不带尾换行**（.strip() 的结果）
REAL_FIX_BODY = f"\n{P1}\n{FIXED_P2}\n{P3}".rstrip("\n")
# 带围栏的 AI 回文（_strip_code_fence 的 .strip() 分支）
FENCED = f"```markdown\n{REAL_FIX_BODY}\n```"
# 未带围栏、首尾都带换行的 AI 回文：两条产出路径对它的正文形态并不相同（见下一条用例）
UNFENCED_REPLY = "\n\n改写后的正文。\n\n"


def test_real_producer_products_end_without_newline(monkeypatch, article: Path) -> None:
    """夹具自证：真实产出路径的两种产物正文都没有文件尾换行（这是缺陷现场的前提）；
    带围栏的回文两条路径都 .strip()，正文恰为「一个首行空行 + 内容」。"""
    fix = _real_quality_fix(monkeypatch, article, FENCED)
    assert _body_of(fix) == REAL_FIX_BODY and not _body_of(fix).endswith("\n")
    annotated = _real_annotated(monkeypatch, article, f"```\n{ANNOTATED_BODY.strip()}\n```")
    assert _body_of(annotated) == "\n" + ANNOTATED_BODY.strip()  # 恰一个首行空行、无尾换行


@pytest.mark.parametrize(
    "source, product_body",
    [
        ("quality_fix", "\n改写后的正文。"),  # quality_loop.py:128 先 .strip()：恰一个首行空行
        ("annotated", "\n\n\n改写后的正文。"),  # annotate_service.py:93 无 .strip()：首部空行原样保留
    ],
    ids=["quality_fix", "annotated"],
)
def test_apply_all_unfenced_reply_edges_follow_original(
    server, article: Path, monkeypatch: pytest.MonkeyPatch, source: str, product_body: str
) -> None:
    """未带围栏、首尾都带换行的模型回文：批注改写稿的原样路径让首部空行保留（dumps 只去掉整篇
    尾部的换行），质量环则先 .strip()——两种产物正文的首行空行数不同、都没有尾换行。经「首尾
    换行以原文为准」后结果一致：原文的首行空行 + 内容 + 原文的尾换行（不因产物多出的首行空行
    而在正文开头多出空行）。"""
    if source == "quality_fix":
        product = _real_quality_fix(monkeypatch, article, UNFENCED_REPLY)
    else:
        product = _real_annotated(monkeypatch, article, UNFENCED_REPLY)
    assert _body_of(product) == product_body  # 产物形态自证（与评审实测一致）
    code, _, payload = _apply(server, article="demo.md", source=source)
    assert code == 200 and payload["applied"] == 1, payload   # 全文改动块数：正文三段整体换掉
    assert _body_of(article) == "\n改写后的正文。\n"
    assert article.read_text(encoding="utf-8").startswith(ORIGINAL_HEAD)


@pytest.mark.parametrize("selected", [P1, P3], ids=["first-paragraph", "last-paragraph"])
def test_apply_selection_unchanged_paragraph_real_producer_is_400(
    server, article: Path, studio_root: Path, monkeypatch: pytest.MonkeyPatch, selected: str
) -> None:
    """评审实证①：产物经 dumps 落盘没有尾换行，原文末段 `…。\n` 曾被当成改动块——选中未改动的
    末段返回 200 applied=1（正文只掉了文件尾换行、白入一次版本池）。修复后：首段 / 末段一样
    400「没有对应改动」，文章字节不动、不进版本池。"""
    fix = _real_quality_fix(monkeypatch, article, FENCED)
    assert not _body_of(fix).endswith("\n")  # 产物形态自证
    original = article.read_bytes()
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected=selected,
    )
    assert code == 400 and payload["ok"] is False, payload
    assert "没有对应改动" in payload["error"]
    assert article.read_bytes() == original and not list(studio_root.glob("demo.md.bak*"))


def test_apply_selection_on_changed_paragraph_with_real_producer_keeps_trailing_newline(
    server, article: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """真实产物下选段命中真正改动的 P2：只换 P2；产物没有的文件尾换行不被带进正文。"""
    _real_quality_fix(monkeypatch, article, FENCED)
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected=P2,
    )
    assert code == 200 and payload["applied"] == 1, payload
    assert _body_of(article) == f"\n{P1}\n{FIXED_P2}\n{P3}"  # 以 \n 结尾：原文尾换行保持


def test_apply_selection_last_list_line_does_not_pull_in_neighbour_change(
    server, article: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """评审实证②：原文末三行是无空行列表，修复稿只改了上一行（也无尾换行）。按带行尾符整行对齐时
    末行自成改动块并与上一行连成一块——只选未改动的末行曾把上一行的改动一并写进正文。
    修复后：选末行 → 400；选真正改动的上一行 → 只换那一行。"""
    body = "\n- 第一项保持不变\n- 第二项修复了错别字\n- 第三项没有被改动\n"
    fixed = "\n- 第一项保持不变\n- 第二项修复了错别字。\n- 第三项没有被改动"
    article.write_text(ORIGINAL_HEAD + body, encoding="utf-8")
    _real_quality_fix(monkeypatch, article, fixed)
    original = article.read_bytes()
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected="- 第三项没有被改动",
    )
    assert code == 400 and "没有对应改动" in payload["error"], payload
    assert article.read_bytes() == original and not list(article.parent.glob("demo.md.bak*"))
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected="- 第二项修复了错别字",
    )
    assert code == 200 and payload["applied"] == 1, payload
    assert _body_of(article) == "\n- 第一项保持不变\n- 第二项修复了错别字。\n- 第三项没有被改动\n"


@pytest.mark.parametrize("source", ["quality_fix", "annotated"])
def test_apply_all_real_producer_keeps_trailing_newline(
    server, article: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    """scope=all 的同一根因：产物没有文件尾换行，整篇应用曾把原文的尾换行一并丢掉
    （产物形态不是改动）。修复后正文=产物正文+原文的文件尾换行。"""
    if source == "quality_fix":
        product = _real_quality_fix(monkeypatch, article, REAL_FIX_BODY)
    else:
        product = _real_annotated(monkeypatch, article, ANNOTATED_BODY.strip())
    product_body = _body_of(product)
    assert not product_body.endswith("\n")  # 产物形态自证：没有文件尾换行
    code, _, payload = _apply(server, article="demo.md", source=source)
    assert code == 200 and payload["applied"] >= 1, payload  # 全文改动块数（annotated 中段的空行与原文对齐 → 2）
    assert _body_of(article) == product_body + "\n"  # 原文的尾换行保持
    assert article.read_text(encoding="utf-8").startswith(ORIGINAL_HEAD)


def test_apply_edges_match_original_when_body_glues_to_frontmatter(
    server, article: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同一产物形态的另一半（镜像）：frontmatter.dumps 恒在头与正文之间放一个空行，产物正文以
    `\\n` 开头；原文正文若紧接 frontmatter（无空行），首行空行就成了假改动块——选中未改动的
    首段会「应用」出 200（多出一个空行），整篇应用也会平白多出首行空行。产物两端换行须对齐
    原文：首段未改 → 400；首段真改了 → 只换首段、仍无首行空行；整篇应用不增不减。"""
    fixed = "首段改得更稳了。\n\n第二段保持原样。"
    article.write_text(ORIGINAL_HEAD + "首段没有被改动。\n\n第二段保持原样。\n", encoding="utf-8")
    product = _real_quality_fix(monkeypatch, article, "首段没有被改动。\n\n第二段保持原样。")
    assert _body_of(product) == "\n首段没有被改动。\n\n第二段保持原样。"  # 产物形态自证
    original = article.read_bytes()
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected="首段没有被改动。",
    )
    assert code == 400 and "没有对应改动" in payload["error"], payload
    assert article.read_bytes() == original and not list(article.parent.glob("demo.md.bak*"))
    _real_quality_fix(monkeypatch, article, fixed)
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected="首段没有被改动。",
    )
    assert code == 200 and payload["applied"] == 1, payload
    assert _body_of(article) == fixed + "\n"  # 只换首段；无首行空行、尾换行保持
    # 选段应用之后正文已与修复稿一致：再整篇应用 = 没有可应用的改动（400，不白入版本池）
    code, _, payload = _apply(server, article="demo.md", source="quality_fix")
    assert code == 400 and "没有可应用的改动" in payload["error"], payload
    assert _body_of(article) == fixed + "\n"


def test_apply_selection_picks_up_pure_insertion_at_paragraph_boundary(
    server, article: Path, studio_root: Path
) -> None:
    """修复稿在 P3 之后新增一段：选段=P3（新增段落在选段行区间的末端）→ 纯插入块一并应用，
    applied=1；选段=P1（离插入点隔着一个改动块）→ 仍是「没有对应改动」400（见上一条）。"""
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected=P3,
    )
    assert code == 200 and payload["applied"] == 1, payload
    assert _body_of(article) == f"\n{P1}\n{P2}\n{P3}\n{NEW_PARA}"  # P2 的改动不带进来


def test_apply_annotated_selection_is_400_saying_whole_article_only(server, article: Path, studio_root: Path) -> None:
    """裁决②：annotated 是整篇改写，不支持 scope=selection → 400，文案写明只支持整篇。"""
    original = article.read_bytes()
    _write_product(studio_root, "annotated", ANNOTATED_BODY)
    code, _, payload = _apply(
        server, article="demo.md", source="annotated", scope="selection", selected=P1,
    )
    assert code == 400 and payload["ok"] is False
    assert "整篇" in payload["error"] and "quality_fix" in payload["error"]
    assert article.read_bytes() == original


@pytest.mark.parametrize(
    "body, hint",
    [
        ({"source": "quality_fix"}, "article"),
        ({"article": "demo.md"}, "source"),
        ({"article": "demo.md", "source": "rewrite"}, "source"),
        ({"article": "demo.md", "source": "quality_fix", "scope": "paragraph"}, "scope"),
        ({"article": "demo.md", "source": "quality_fix", "scope": "selection"}, "selected"),
        ({"article": "demo.md", "source": "quality_fix", "scope": "selection", "selected": "   "}, "selected"),
        ({"article": "demo.md", "source": "quality_fix", "scope": "selection", "selected": 7}, "selected"),
        ({"article": "demo.md", "source": 7}, "source"),
        ({"article": "demo.md", "source": ["quality_fix"]}, "source"),  # 不可哈希类型同样 400，不 500
        ({"article": "demo.md", "source": "quality_fix", "scope": None}, "scope"),
    ],
)
def test_apply_shape_errors_are_400(server, article: Path, studio_root: Path, body: dict, hint: str) -> None:
    """形状/入参错 → 400 可读（缺字段 / 枚举外 / selected 类型或空值）；一次都不落盘。"""
    original = article.read_bytes()
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(server, **body)
    assert code == 400 and payload["ok"] is False, payload
    assert hint in payload["error"]
    assert article.read_bytes() == original and not list(studio_root.glob("demo.md.bak*"))


def test_apply_requires_confirm(server, article: Path, studio_root: Path) -> None:
    """confirm 全局闸门：缺省 → 400（先于一切）。"""
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _request(server, "POST", "/api/article/apply", {"article": "demo.md", "source": "quality_fix"})
    assert code == 400 and "confirm" in payload["error"]


def test_apply_missing_article_or_product_is_readable_404(server, article: Path, studio_root: Path) -> None:
    """文章不存在 → 404「文件不存在」；文章在、产物不在 → 404「产物不存在」并点名产物与生成方式；
    两者都不落盘、不 500。"""
    original = article.read_bytes()
    code, _, payload = _apply(server, article="nope.md", source="quality_fix")
    assert code == 404 and "文件不存在" in payload["error"], payload
    code, _, payload = _apply(server, article="demo.md", source="annotated")
    assert code == 404 and payload["ok"] is False, payload
    assert "demo.annotated.md" in payload["error"]
    code, _, payload = _apply(server, article="demo.md", source="quality_fix", scope="selection", selected=P2)
    assert code == 404 and "demo.quality_fix.md" in payload["error"]
    assert article.read_bytes() == original and not list(studio_root.glob("demo.md.bak*"))


def test_apply_rejects_path_escape_and_wrong_method(server, article: Path, studio_root: Path) -> None:
    """article 越界 → 400（既有 _resolve_inside 门）；GET 该路径 → 405（动作只接 POST）。"""
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, _ = _apply(server, article="../etc/passwd", source="quality_fix")
    assert code == 400
    assert _request(server, "GET", "/api/article/apply?article=demo.md")[0] == 405


def test_service_edge_newlines_match_original(tmp_path: Path) -> None:
    """产物首尾换行序列以原文为准的服务层契约（直调 `_match_original_edges`，逐形态钉死）：
    尾——原文有文件尾换行（单个 / 多个尾空行 / CRLF）而产物没有 → 补回；首——产物开头的一个
    或多个空行（dumps 模板给的；批注改写稿未带围栏时可以不止一个）换成原文的首行空行序列；
    产物自带的尾换行与原文不同时同样以原文为准；产物正文中间的内容一个字节不碰；没有内容的
    产物原样返回。"""
    from musespiral.services.article_apply import _match_original_edges as match

    assert match("A。\n\nB。\n", "A。\n\nB（改）。") == "A。\n\nB（改）。\n"  # 补回单个尾换行
    assert match("A。\n\nB。\n\n\n", "A。\n\nB（改）。") == "A。\n\nB（改）。\n\n\n"  # 尾空行序列原样补回
    assert match("A。\n\nB。\r\n", "A。\n\nB（改）。") == "A。\n\nB（改）。\r\n"  # CRLF 尾换行
    assert match("A。\n\nB。", "A。\n\nB（改）。") == "A。\n\nB（改）。"  # 原文无尾换行：不补
    assert match("A。\n\nB。\n", "A。\n\nB（改）。\n\n\n") == "A。\n\nB（改）。\n"  # 产物自带尾换行：以原文为准
    assert match("\nA。\n", "\nA（改）。") == "\nA（改）。\n"  # 原文一个首行空行：不动
    assert match("A。\n\nB。\n", "\nA（改）。") == "A（改）。\n"  # 原文紧接 frontmatter：去掉产物多出的首行空行
    assert match("\n\nA。\n", "\nA（改）。") == "\n\nA（改）。\n"  # 原文两个首行空行：补齐
    assert match("\nA。\n", "\n\n\nA（改）。") == "\nA（改）。\n"  # 批注改写稿未带围栏：多出的首行空行同样抹平
    assert match("A。\n", "") == "" and match("A。\n", "\n") == "\n"  # 没有内容的产物原样返回
    assert match("A。\n", "\n\n B。\n\n") == " B。\n"  # 中间内容一个字节不碰（连行首空格）
    assert match("A。\n", " B。") == " B。\n"


def test_service_new_body_contract_without_http(tmp_path: Path) -> None:
    """服务层直调口径（不经 HTTP；Studio 之外的调用方同此契约）：all → (产物正文, 全文改动块数)；
    selection → (新正文, 命中的改动块数)；annotated + selection / 选段不唯一 → ValueError；
    scope / source 枚举外 → ValueError；产物缺失 → FileNotFoundError；原文零触碰。"""
    from musespiral.services import article_apply

    article = tmp_path / "a.md"
    article.write_text(ORIGINAL_HEAD + ORIGINAL_BODY, encoding="utf-8")
    original = article.read_bytes()
    with pytest.raises(FileNotFoundError):
        article_apply.new_body(article, source="quality_fix")
    _write_product(tmp_path, "quality_fix", FIXED_BODY, stem="a")
    _write_product(tmp_path, "annotated", ANNOTATED_BODY, stem="a")
    assert article_apply.new_body(article, source="annotated")[1] >= 1  # 整篇改写：改动块数
    assert article_apply.new_body(article, source="quality_fix") == (FIXED_BODY, 2)  # P2 改写 + 末尾新增
    assert article_apply.new_body(article, source="quality_fix", scope="selection", selected=P2) == (
        f"\n{P1}\n{FIXED_P2}\n{P3}", 1,
    )
    with pytest.raises(ValueError, match="整篇"):
        article_apply.new_body(article, source="annotated", scope="selection", selected=P1)
    with pytest.raises(ValueError, match="不唯一"):
        duplicated = ORIGINAL_BODY + P1
        article.write_text(ORIGINAL_HEAD + duplicated, encoding="utf-8")
        # 选段应用要求修复稿不早于原文（过期门见下方用例）：改过原文后重落产物
        _write_product(tmp_path, "quality_fix", FIXED_BODY, stem="a")
        article_apply.new_body(article, source="quality_fix", scope="selection", selected=P1)
    with pytest.raises(ValueError, match="scope"):
        article_apply.new_body(article, source="quality_fix", scope="paragraph")
    with pytest.raises(ValueError, match="source"):
        article_apply.product_path(article, "rewrite")
    assert article_apply.product_path(article, "quality_fix").name == "a.quality_fix.md"
    # 服务层只算不写：以上无论成败，盘上正文只动过测试自己写的那一次
    assert article.read_text(encoding="utf-8") == ORIGINAL_HEAD + duplicated
    assert not list(tmp_path.glob("a.md.bak*")) and original != article.read_bytes()


# ── 验收加固（2026-12-02）：整篇应用的处数 / 过期修复稿门 / 换行风格 ─────────────────


def test_apply_all_identical_product_is_400_and_writes_nothing(server, article: Path, studio_root: Path) -> None:
    """整篇应用的 applied 是全文改动块数；产物与正文一致（0 块）→ 400「没有可应用的改动」，
    不写盘、版本池不多出备份（白入一次版本池是假应用）。"""
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(server, article="demo.md", source="quality_fix")
    assert code == 200 and payload["applied"] == 2, payload  # P2 改写 + 末尾新增一段
    pools = len(list(studio_root.glob("demo.md.bak*")))
    before = article.read_bytes()  # 正文已与修复稿一致（上一步刚应用过）
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(server, article="demo.md", source="quality_fix")
    assert code == 400 and payload["ok"] is False, payload
    assert "没有可应用的改动" in payload["error"]
    assert article.read_bytes() == before and len(list(studio_root.glob("demo.md.bak*"))) == pools


def test_apply_selection_rejects_stale_product_then_works_after_rerun(
    server, article: Path, studio_root: Path
) -> None:
    """选段应用防护：修复稿生成后原文又被改过（原文 mtime 更晚）→ 400 并点名重新运行质量环，
    正文与版本池零触碰——否则会把用户后来的手工编辑换成基于旧稿的修复文本。整篇应用不受此门
    约束（整篇替换本就不依赖原文与修复稿的逐段对应）；修复稿重新生成（新于原文）后恢复可用。"""
    edited_body = "\n" + P1 + "用户后来手改的一段。\n" + P3
    article.write_text(ORIGINAL_HEAD + edited_body, encoding="utf-8")
    product = _write_product(studio_root, "quality_fix", FIXED_BODY)
    earlier = article.stat().st_mtime - 5  # 修复稿停在 5 秒前：原文此后被改过
    os.utime(product, (earlier, earlier))
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected=P2,
    )
    assert code == 400 and payload["ok"] is False, payload
    assert "重新运行质量环" in payload["error"], payload
    assert article.read_text(encoding="utf-8") == ORIGINAL_HEAD + edited_body
    assert not list(studio_root.glob("demo.md.bak*"))
    code, _, payload = _apply(server, article="demo.md", source="quality_fix")  # 整篇：不受此门约束
    assert code == 200 and payload["applied"] == 2, payload
    # 重新运行质量环 = 产物新于原文：选段应用恢复可用（选中手改的那一段 → 换成修复稿对应段）
    article.write_text(ORIGINAL_HEAD + edited_body, encoding="utf-8")
    _write_product(studio_root, "quality_fix", FIXED_BODY)
    code, _, payload = _apply(
        server, article="demo.md", source="quality_fix", scope="selection", selected="用户后来手改的一段。",
    )
    assert code == 200 and payload["applied"] == 1, payload
    assert _body_of(article) == f"\n{P1}\n{FIXED_P2}\n{P3}"


def _crlf(text: str) -> str:
    return text.replace("\n", "\r\n")


def test_apply_keeps_crlf_style_for_selection_and_all(server, studio_root: Path) -> None:
    """换行风格：原文 CRLF、产物 LF（产物经 frontmatter.dumps 落盘，换行与原文无关）时，
    逐行 diff 曾全不相同——选段应用退化成整篇替换，多行选段（textarea 的选区文本恒为 LF）
    直接「找不到」400。现在定位 / 对齐在 LF 归一化文本上做，写回保持原文的 CRLF。"""
    crlf_article = studio_root / "crlf.md"
    crlf_article.write_bytes(_crlf(ORIGINAL_HEAD + ORIGINAL_BODY).encode("utf-8"))
    _write_product(studio_root, "quality_fix", FIXED_BODY, stem="crlf")  # LF 产物
    # 选段 = P2 + 空行 + P3（三行，LF 分隔——浏览器选区的形态）
    code, _, payload = _apply(
        server, article="crlf.md", source="quality_fix", scope="selection", selected=P2 + "\n" + P3,
    )
    assert code == 200 and payload["applied"] == 2, payload
    body = _body_of(crlf_article)
    assert body == _crlf(f"\n{P1}\n{FIXED_P2}\n{P3}\n{NEW_PARA}"), body
    assert body.count("\n") == body.count("\r\n"), "不得混入裸 LF"
    assert crlf_article.read_bytes().startswith(_crlf(ORIGINAL_HEAD).encode("utf-8"))  # 头字节不动
    # 整篇：同样保持 CRLF（此前整篇换成 LF 产物 → frontmatter CRLF + 正文 LF 的混合文件）
    crlf_article.write_bytes(_crlf(ORIGINAL_HEAD + ORIGINAL_BODY).encode("utf-8"))
    _write_product(studio_root, "quality_fix", FIXED_BODY, stem="crlf")
    code, _, payload = _apply(server, article="crlf.md", source="quality_fix")
    assert code == 200 and payload["applied"] == 2, payload
    body = _body_of(crlf_article)
    assert body == _crlf(FIXED_BODY) and body.count("\n") == body.count("\r\n"), body
    # LF 原文不受影响（纯 LF 文件照旧）
    lf_article = studio_root / "lf.md"
    lf_article.write_text(ORIGINAL_HEAD + ORIGINAL_BODY, encoding="utf-8")
    _write_product(studio_root, "quality_fix", FIXED_BODY, stem="lf")
    code, _, payload = _apply(server, article="lf.md", source="quality_fix", scope="selection", selected=P2)
    assert code == 200 and _body_of(lf_article) == f"\n{P1}\n{FIXED_P2}\n{P3}" and "\r" not in _body_of(lf_article)


def test_service_eol_detection() -> None:
    """换行风格判定：纯 CRLF / CRLF 占多数 → CRLF；纯 LF / LF 占多数 / 无换行 → LF。"""
    from musespiral.services import article_apply

    assert article_apply._eol_of("a\r\nb\r\n") == "\r\n"
    assert article_apply._eol_of("a\r\nb\n") == "\r\n"
    assert article_apply._eol_of("a\nb\n") == "\n"
    assert article_apply._eol_of("a\r\nb\nc\n") == "\n"
    assert article_apply._eol_of("a\nb\r\nc\n") == "\n"
    assert article_apply._eol_of("") == "\n"

