"""Phase 3A：Living / Interactive Essays 单文件可交互长文导出离线单测。"""
from __future__ import annotations

import re
from pathlib import Path

from musespiral.core.content.interactive_essay import (
    INTERACTIVE_JS,
    assert_zero_external_assets,
    render_interactive_essay,
)
from musespiral.core.content.parser import ParsedArticle, parse_blocks
from musespiral.services.publish import site_service
from musespiral.studio.handlers.platform import _action_batch_pack
from musespiral.studio.security import _StudioContext


def _u(scheme: str, host: str, path: str) -> str:
    return f"{scheme}://{host}{path}"


def test_render_interactive_essay_citations_details_toc_and_xss() -> None:
    safe_url = _u("https", "example.org", "/paper/1")
    body = (
        "## 第一节：背景与论据\n\n"
        "核心结论见权威实测 [@src_alpha] 与二段摘录 [@src_alpha#p2]，代码内 `[@src_alpha]` 不转。\n\n"
        ":::details 展开推导 <img src=x onerror=alert(2)>\n"
        "这里是折叠推导正文，包含 **加粗** 与说明。\n"
        ":::\n\n"
        "### 1.1 延伸讨论\n\n"
        "危险来源测试 [@src_xss]。\n"
    )
    parsed = ParsedArticle(
        metadata={
            "title": "深度长文 <script>alert(1)</script>",
            "author": "测试作者",
            "date": "2026-12-17",
            "tags": ["长文", "交互"],
        },
        blocks=parse_blocks(body),
        raw_body=body,
    )
    citations = [
        {
            "src_id": "src_alpha",
            "span": None,
            "resolved": True,
            "title": "实测报告 Alpha",
            "url": safe_url,
            "excerpt": "实测吞吐提升 3.2 倍。",
            "kind": "material",
        },
        {
            "src_id": "src_alpha",
            "span": "p2",
            "resolved": True,
            "title": "实测报告 Alpha",
            "url": safe_url,
            "excerpt": "第二段关键数据。",
            "highlight_note": "核心论据",
            "kind": "material",
        },
        {
            "src_id": "src_xss",
            "span": None,
            "resolved": True,
            "title": "<script>evil()</script>",
            "url": "javascript:alert(9)",
            "excerpt": "<img src=x onerror=alert(3)>",
            "kind": "material",
        },
    ]

    res = render_interactive_essay(parsed, citations=citations, date="2026-12-17")
    html = res.html

    # 1. 零外链与内联 JS < 4 KB
    assert assert_zero_external_assets(html) == []
    assert res.inline_js_bytes == len(INTERACTIVE_JS.encode("utf-8"))
    assert res.inline_js_bytes < 4096

    # 2. 交互引证徽标 + 侧栏引证卡 + 行内代码不误转
    assert res.citations_count == 3
    assert 'data-cite-idx="1"' in html
    assert 'data-cite-idx="2"' in html
    assert 'id="ie-cite-1"' in html
    assert "实测吞吐提升 3.2 倍。" in html
    assert "批注：核心论据" in html
    assert re.search(r"<code\b[^>]*>\[@src_alpha\]</code>", html) is not None

    # 3. 折叠推导块与目录
    assert res.details_count == 1
    assert '<details class="ie-details">' in html
    assert "这里是折叠推导正文" in html
    assert res.toc_count == 2
    assert 'href="#ie-sec-1"' in html
    assert 'href="#ie-sec-2"' in html

    # 4. 严格 XSS 转义与危险协议拦截
    assert "<script>alert(1)</script>" not in html
    assert "<script>evil()</script>" not in html
    assert "<img src=x onerror=alert(2)>" not in html
    assert "<img src=x onerror=alert(3)>" not in html
    assert "javascript:alert(9)" not in html
    assert "&lt;script&gt;evil()&lt;/script&gt;" in html
    # <style> 与 <script> 块内严禁任何 http(s):// 外链
    for block in re.findall(r"<(?:style|script)[^>]*>([\s\S]*?)</(?:style|script)>", html, re.I):
        assert "http://" not in block and "https://" not in block


def test_export_interactive_essay_service_and_batch_pack(tmp_path: Path) -> None:
    safe_url = _u("https", "example.org", "/ref/42")
    art = tmp_path / "demo_essay.md"
    art.write_text(
        "---\n"
        'title: "可交互长文端到端测试"\n'
        'date: "2026-12-17"\n'
        "sources:\n"
        "  - id: ref42\n"
        '    title: "参考资料 42"\n'
        f'    url: "{safe_url}"\n'
        '    excerpt: "原文摘录：断网打开同样可交互。"\n'
        "---\n\n"
        "## 引言\n\n"
        "详见 [@ref42]。\n\n"
        ":::details 补充证明\n"
        "推导一步到位。\n"
        ":::\n",
        encoding="utf-8",
    )

    out = site_service.export_interactive_essay(art)
    assert out["ok"] is True
    assert out["citations"] == 1
    assert out["details_blocks"] == 1
    assert out["toc_items"] == 1
    out_file = Path(out["output"])
    assert out_file.is_file()
    content = out_file.read_text(encoding="utf-8")
    assert assert_zero_external_assets(content) == []
    assert "原文摘录：断网打开同样可交互。" in content

    # 验证 Studio 零新增路由复用：POST /api/action/batch_pack(platform="interactive_essay")
    ctx = _StudioContext(root=tmp_path)
    res = _action_batch_pack(ctx, {"paths": ["demo_essay.md"], "platform": "interactive_essay"})
    assert res["ok"] is True
    assert res["totals"]["ok"] == 1
    assert res["rows"][0]["output"] == "demo_essay.essay.html"


def test_duplicate_headings_and_protocol_relative_css_guard() -> None:
    """对抗审查 P1：同名 H2/H3 标题不产生重复 id 属性；协议相对 CSS url(//...) 被拦截。"""
    body = "## 小结\n\n第一部分。\n\n## 小结\n\n第二部分。\n"
    parsed = ParsedArticle(
        metadata={"title": "同名标题测试"},
        blocks=parse_blocks(body),
        raw_body=body,
    )
    res = render_interactive_essay(parsed)
    assert res.toc_count == 2
    assert 'id="ie-sec-1"' in res.html
    assert 'id="ie-sec-2"' in res.html
    assert 'id="ie-sec-2" id="ie-sec-1"' not in res.html
    assert assert_zero_external_assets('<style>body{background:url(//cdn.example.org/a.png)}</style>') != []
