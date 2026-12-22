"""Living / Interactive Essays 单文件可交互长文渲染器（Phase 3A，L1 纯层，零 I/O）。

职责：
  - 将 `ParsedArticle` + 解析后的 `citations` 列表编译为单个自包含 `.html` 文件；
  - 零外链 CDN/脚本/样式，暖纸浅/深双主题自适应（支持手动切换）；
  - 行内 `[@src_id]` / `[@src_id#span]` 编译为可点击/悬停交互徽标，桌面端右侧溯源侧栏，窄屏底部抽屉；
  - 支持 `:::details 标题 ... :::` 可折叠推导/补充块；自动提取 H2/H3 悬浮目录与阅读进度条；
  - 严格 HTML 转义与协议白名单（仅允许 `http://`/`https://`），防 XSS；内联 JS < 4 KB。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from html import escape as html_escape
from typing import Any, Mapping, Sequence

from ... import config
from .citations import CITATION_RE
from .parser import ParsedArticle, parse_blocks
from .renderer import Renderer

_BODY_RE = re.compile(r"<body[^>]*>(.*?)</body>", re.DOTALL | re.IGNORECASE)
_HTML_SKIP_RE = re.compile(r"(<pre\b[^>]*>.*?</pre>|<code\b[^>]*>.*?</code>)", re.IGNORECASE | re.DOTALL)
_DETAILS_RE = re.compile(
    r"(?m)^[ \t]*:::details(?:[ \t]+([^\n]*))?[ \t]*\n([\s\S]*?)^[ \t]*:::[ \t]*$"
)

# 外部资源探针：禁止外部 <script src=...>、<link ...>、@import、CSS url(http...)
_EXT_SCRIPT_SRC_RE = re.compile(r"<script\b[^>]*\bsrc\s*=", re.IGNORECASE)
_EXT_LINK_RE = re.compile(r"<link\b[^>]*>", re.IGNORECASE)
_EXT_IMPORT_RE = re.compile(r"@import\s+[^;]+;", re.IGNORECASE)
_EXT_CSS_URL_RE = re.compile(r"url\(\s*['\"]?(?:https?:|//)", re.IGNORECASE)

INTERACTIVE_CSS = (
    ':root{color-scheme:light dark;--bg:#faf9f7;--surface:#fff;--surface-2:#f3f0ea;'
    '--ink:#1a1917;--ink-2:#5f5b55;--ink-3:#8c867e;--line:#e7e2d9;--accent:#b83b2a;'
    '--accent-soft:rgba(184,59,42,.12);--shadow:0 8px 28px rgba(26,25,23,.08);'
    '--font-body:-apple-system,"SF Pro Text","PingFang SC","Noto Sans SC","Microsoft YaHei",sans-serif;'
    '--font-mono:"SF Mono","JetBrains Mono",ui-monospace,Menlo,monospace}'
    '@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#161513;--surface:#1f1d1a;'
    '--surface-2:#282521;--ink:#ece7df;--ink-2:#b5aea4;--ink-3:#847d73;--line:#332f29;--accent:#e06c58;'
    '--accent-soft:rgba(224,108,88,.18);--shadow:0 8px 28px rgba(0,0,0,.35)}}'
    ':root[data-theme="dark"]{--bg:#161513;--surface:#1f1d1a;--surface-2:#282521;--ink:#ece7df;'
    '--ink-2:#b5aea4;--ink-3:#847d73;--line:#332f29;--accent:#e06c58;'
    '--accent-soft:rgba(224,108,88,.18);--shadow:0 8px 28px rgba(0,0,0,.35)}'
    '*{box-sizing:border-box}'
    'body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--font-body);font-size:16px;line-height:1.8}'
    '.ie-prog{position:fixed;top:0;left:0;height:3px;width:0;background:var(--accent);z-index:50;transition:width .08s linear}'
    '.ie-top{position:sticky;top:0;z-index:30;backdrop-filter:blur(10px);background:color-mix(in srgb,var(--bg) 88%,transparent);'
    'border-bottom:1px solid var(--line);padding:10px 20px;display:flex;align-items:center;justify-content:space-between;gap:12px}'
    '.ie-brand{font-size:13px;color:var(--ink-2);letter-spacing:.05em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}'
    '.ie-btn{border:1px solid var(--line);background:var(--surface);color:var(--ink);border-radius:999px;padding:4px 12px;font-size:12px;cursor:pointer}'
    '.ie-btn:hover{border-color:var(--accent);color:var(--accent)}'
    '.ie-shell{max-width:1180px;margin:0 auto;padding:28px 20px 80px;display:grid;grid-template-columns:minmax(0,1fr) 310px;gap:28px;align-items:start}'
    '.ie-article{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:32px 36px;box-shadow:var(--shadow)}'
    '.ie-title{margin:0 0 10px;font-size:30px;line-height:1.3;letter-spacing:.01em}'
    '.ie-meta{font-size:13px;color:var(--ink-2);margin-bottom:14px}'
    '.ie-tags{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:22px}'
    '.ie-tags span{font-size:12px;color:var(--ink-2);background:var(--surface-2);border:1px solid var(--line);border-radius:999px;padding:2px 10px}'
    '.ie-body{color:var(--ink)}.ie-body img{max-width:100%;height:auto;border-radius:8px}'
    '.ie-body pre{overflow:auto;padding:12px 14px;border-radius:8px;background:var(--surface-2);font-family:var(--font-mono);font-size:13px}'
    '.ie-cite{display:inline-flex;align-items:center;justify-content:center;border:1px solid var(--accent);background:var(--accent-soft);'
    'color:var(--accent);border-radius:999px;font-size:11px;font-weight:600;padding:0 6px;margin:0 2px;cursor:pointer;vertical-align:super;line-height:1.45}'
    '.ie-cite.is-active,.ie-cite:hover{background:var(--accent);color:#fff}'
    '.ie-details{margin:18px 0;border:1px solid var(--line);border-radius:10px;background:var(--surface-2);overflow:hidden}'
    '.ie-details summary{cursor:pointer;padding:10px 14px;font-weight:600;font-size:14px;color:var(--ink);list-style:none}'
    '.ie-details summary::before{content:"▸ ";color:var(--accent)}.ie-details[open] summary::before{content:"▾ "}'
    '.ie-details-body{padding:4px 16px 14px;border-top:1px solid var(--line);font-size:14px}'
    '.ie-side{position:sticky;top:58px;display:flex;flex-direction:column;gap:14px;max-height:calc(100vh - 76px);overflow:auto}'
    '.ie-card{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:14px 16px}'
    '.ie-card h2{margin:0 0 10px;font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--ink-3)}'
    '.ie-toc{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px;font-size:13px}'
    '.ie-toc a{color:var(--ink-2);text-decoration:none;display:block;line-height:1.4}'
    '.ie-toc a:hover,.ie-toc a.is-active{color:var(--accent);font-weight:600}'
    '.ie-toc .lvl-3{padding-left:14px;font-size:12px}'
    '.ie-cite-card{border-left:3px solid var(--accent);padding:8px 10px;background:var(--surface-2);border-radius:6px;margin-bottom:8px;font-size:13px}'
    '.ie-cite-card:last-child{margin-bottom:0}.ie-cite-card.is-focus{outline:2px solid var(--accent)}'
    '.ie-cite-head{font-weight:600;margin-bottom:4px}.ie-cite-excerpt{color:var(--ink-2);margin:4px 0;line-height:1.55}'
    '.ie-cite-note{color:var(--accent);font-size:12px;margin:4px 0}.ie-cite-link{font-size:12px;color:var(--accent);word-break:break-all}'
    '.ie-drawer{display:none}'
    '@media(max-width:960px){.ie-shell{grid-template-columns:1fr;padding:16px 12px 96px}.ie-article{padding:20px 18px}'
    '.ie-side{position:static;max-height:none}.ie-drawer{position:fixed;left:0;right:0;bottom:0;z-index:60;background:var(--surface);'
    'border-top:2px solid var(--accent);box-shadow:0 -8px 28px rgba(0,0,0,.22);padding:14px 16px 20px;max-height:52vh;overflow:auto}'
    '.ie-drawer.is-open{display:block}}'
)

# 精简内联脚本（严格 < 4 KB，零外链）
INTERACTIVE_JS = """
(function(){
var d=document,r=d.documentElement,p=d.getElementById('ie-prog'),
dr=d.getElementById('ie-drawer'),db=d.getElementById('ie-drawer-body'),
dc=d.getElementById('ie-drawer-close'),tb=d.getElementById('ie-theme-btn'),
tocLinks=[].slice.call(d.querySelectorAll('.ie-toc a')),
heads=tocLinks.map(function(a){return d.getElementById(a.getAttribute('href').slice(1));}).filter(Boolean);
function onScroll(){
  var h=r.scrollHeight-r.clientHeight;
  if(p&&h>0)p.style.width=Math.min(100,Math.max(0,(r.scrollTop/h)*100)).toFixed(1)+'%';
  var cur='';for(var i=0;i<heads.length;i++){if(heads[i].getBoundingClientRect().top<=96)cur=heads[i].id;}
  tocLinks.forEach(function(a){a.classList.toggle('is-active',cur&&a.getAttribute('href')==='#'+cur);});
}
window.addEventListener('scroll',onScroll,{passive:true});onScroll();
function focusCite(idx,openDrawer){
  d.querySelectorAll('.ie-cite').forEach(function(b){b.classList.toggle('is-active',b.dataset.citeIdx===idx);});
  var card=d.getElementById('ie-cite-'+idx);
  d.querySelectorAll('.ie-cite-card').forEach(function(c){c.classList.toggle('is-focus',c===card);});
  if(card&&window.innerWidth>960){card.scrollIntoView({block:'nearest',behavior:'smooth'});}
  if(card&&dr&&db&&(openDrawer||window.innerWidth<=960)){db.innerHTML=card.innerHTML;dr.classList.add('is-open');}
}
d.addEventListener('click',function(e){
  var b=e.target.closest&&e.target.closest('.ie-cite');
  if(b){focusCite(b.dataset.citeIdx,window.innerWidth<=960);}
});
d.addEventListener('mouseover',function(e){
  var b=e.target.closest&&e.target.closest('.ie-cite');
  if(b&&window.innerWidth>960){focusCite(b.dataset.citeIdx,false);}
});
if(dc&&dr){dc.addEventListener('click',function(){dr.classList.remove('is-open');});}
if(tb){tb.addEventListener('click',function(){
  var nxt=r.getAttribute('data-theme')==='dark'?'light':'dark';
  r.setAttribute('data-theme',nxt);tb.textContent=nxt==='dark'?'☀ 暖纸':'☾ 暗墨';
});}
})();
""".strip()


@dataclass(frozen=True)
class EssayRenderResult:
    """可交互长文渲染产出。"""

    html: str
    title: str
    citations_count: int
    details_count: int
    toc_count: int
    inline_js_bytes: int


def _safe_http_url(raw: str) -> str:
    url = str(raw or "").strip()
    return url if url.lower().startswith(("http://", "https://")) else ""


def _render_md_fragment(raw_md: str, *, theme: str, code_theme: str) -> str:
    parsed = ParsedArticle(metadata={}, blocks=parse_blocks(raw_md), raw_body=raw_md)
    doc = Renderer(theme_name=theme, code_theme=code_theme, dark=False).render(parsed)
    m = _BODY_RE.search(doc)
    if not m:
        raise RuntimeError("可交互长文渲染异常：找不到 <body>...</body>")
    return m.group(1)


def _extract_details_blocks(raw_body: str) -> tuple[str, list[tuple[str, str]]]:
    blocks: list[tuple[str, str]] = []

    def _repl(m: re.Match[str]) -> str:
        idx = len(blocks)
        summary = (m.group(1) or "展开推导与补充说明").strip() or "展开推导与补充说明"
        blocks.append((summary, (m.group(2) or "").strip()))
        return f"\n\nIE_DETAILS_SENTINEL_{idx}\n\n"

    return _DETAILS_RE.sub(_repl, raw_body.replace("\r\n", "\n")), blocks


def _inject_details_html(
    body_html: str, blocks: Sequence[tuple[str, str]], *, theme: str, code_theme: str,
) -> str:
    out = body_html
    for idx, (summary, inner_md) in enumerate(blocks):
        inner_html = _render_md_fragment(inner_md, theme=theme, code_theme=code_theme) if inner_md else ""
        details_html = (
            f'<details class="ie-details"><summary>{html_escape(summary)}</summary>'
            f'<div class="ie-details-body">{inner_html}</div></details>'
        )
        token = f"IE_DETAILS_SENTINEL_{idx}"
        out = re.sub(rf"<p[^>]*>\s*{re.escape(token)}\s*</p>", lambda _: details_html, out, count=1)
        out = out.replace(token, details_html, 1)
    return out


def _inject_toc(
    body_html: str, blocks: Sequence[Mapping[str, Any]],
) -> tuple[str, list[tuple[int, str, str]]]:
    toc: list[tuple[int, str, str]] = []
    out = body_html
    for blk in blocks:
        if blk.get("type") != "heading":
            continue
        level = int(blk.get("level") or 0)
        text = str(blk.get("text") or "").strip()
        if level not in (2, 3) or not text:
            continue
        sec_id = f"ie-sec-{len(toc) + 1}"
        toc.append((level, sec_id, text))
        esc = html_escape(text)
        for tag in ("section", f"h{level}"):
            pat = re.compile(rf"<{tag}\b(?![^>]*\bid=)([^>]*)>\s*{re.escape(esc)}\s*</{tag}>", re.IGNORECASE)
            if pat.search(out):
                out = pat.sub(lambda m: f'<h{level}{m.group(1)} id="{sec_id}">{esc}</h{level}>', out, count=1)
                break
    return out, toc


def _compile_interactive_citations(
    body_html: str, citations: Sequence[Mapping[str, Any]] | None,
) -> tuple[str, list[dict[str, Any]]]:
    if not body_html or not citations:
        return body_html, []
    lookup: dict[tuple[str, str | None], Mapping[str, Any]] = {}
    by_id: dict[str, Mapping[str, Any]] = {}
    for row in citations:
        if not isinstance(row, Mapping) or not row.get("resolved"):
            continue
        sid = str(row.get("src_id") or "").strip()
        span_key = str(row["span"]).strip() if row.get("span") else None
        if sid:
            lookup[(sid, span_key)] = row
            by_id.setdefault(sid, row)
    if not by_id:
        return body_html, []

    assigned: dict[tuple[str, str | None], int] = {}
    cards: list[dict[str, Any]] = []

    def _replace_segment(seg: str) -> str:
        def _repl(m: re.Match[str]) -> str:
            sid, span = m.group(1), m.group(2)
            info = lookup.get((sid, span)) or by_id.get(sid)
            if info is None:
                return m.group(0)
            key = (sid, span)
            idx = assigned.get(key)
            if idx is None:
                idx = len(cards) + 1
                assigned[key] = idx
                cards.append({
                    "idx": idx, "src_id": sid, "span": span or "",
                    "title": str(info.get("title") or sid),
                    "url": _safe_http_url(str(info.get("url") or "")),
                    "excerpt": str(info.get("excerpt") or ""),
                    "highlight_note": str(info.get("highlight_note") or ""),
                    "kind": str(info.get("kind") or "material"),
                })
            return f'<button type="button" class="ie-cite" data-cite-idx="{idx}" aria-label="查看引证 {idx}">[{idx}]</button>'

        return CITATION_RE.sub(_repl, seg)

    parts = _HTML_SKIP_RE.split(body_html)
    return "".join(part if i % 2 == 1 else _replace_segment(part) for i, part in enumerate(parts)), cards


def _render_cite_cards(cards: Sequence[Mapping[str, Any]]) -> str:
    if not cards:
        return '<p class="ie-cite-excerpt">本文暂无绑定的行内引证（可使用 [@src_id] 添加）。</p>'
    rows: list[str] = []
    for c in cards:
        idx = int(c["idx"])
        title = html_escape(str(c.get("title") or c.get("src_id") or ""))
        span_html = f" · #{html_escape(str(c['span']))}" if c.get("span") else ""
        excerpt_html = f'<p class="ie-cite-excerpt">{html_escape(str(c["excerpt"]).strip())}</p>' if str(c.get("excerpt") or "").strip() else ""
        note_html = f'<p class="ie-cite-note">批注：{html_escape(str(c["highlight_note"]).strip())}</p>' if str(c.get("highlight_note") or "").strip() else ""
        url = _safe_http_url(str(c.get("url") or ""))
        link_html = f'<a class="ie-cite-link" href="{html_escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">查看原始来源 ↗</a>' if url else ""
        rows.append(f'<div class="ie-cite-card" id="ie-cite-{idx}"><div class="ie-cite-head">[{idx}] {title}{span_html}</div>{excerpt_html}{note_html}{link_html}</div>')
    return "".join(rows)


def assert_zero_external_assets(html: str) -> list[str]:
    """检测 HTML 中是否存在外部脚本/样式资源引用；空列表表示 100% 离线自包含。"""
    refs: list[str] = []
    for pat in (_EXT_SCRIPT_SRC_RE, _EXT_LINK_RE, _EXT_IMPORT_RE, _EXT_CSS_URL_RE):
        refs.extend(m.group(0) for m in pat.finditer(html))
    return refs


def render_interactive_essay(
    parsed: ParsedArticle,
    *,
    citations: Sequence[Mapping[str, Any]] | None = None,
    date: str = "",
) -> EssayRenderResult:
    """将 ParsedArticle 与解析引证编译为单文件可交互长文 HTML。"""
    meta = parsed.metadata or {}
    title = str(meta.get("title") or "无标题长文")
    author = str(meta.get("author") or "")
    digest = str(meta.get("digest") or "")
    tags = [str(t).strip() for t in (meta.get("tags") or ()) if str(t).strip()]
    theme = str(meta.get("theme") or config.DEFAULT_THEME)
    code_theme = str(meta.get("code_theme") or config.DEFAULT_CODE_THEME)

    clean_body, details_blocks = _extract_details_blocks(parsed.raw_body)
    clean_blocks = parse_blocks(clean_body)
    body_html = _render_md_fragment(clean_body, theme=theme, code_theme=code_theme)
    body_html = _inject_details_html(body_html, details_blocks, theme=theme, code_theme=code_theme)
    body_html, toc_items = _inject_toc(body_html, clean_blocks)
    body_html, cite_cards = _compile_interactive_citations(body_html, citations)

    meta_parts = [p for p in (date, author) if p]
    meta_html = f'<div class="ie-meta">{" · ".join(html_escape(p) for p in meta_parts)}</div>' if meta_parts else ""
    tags_html = '<div class="ie-tags">' + "".join(f"<span>{html_escape(t)}</span>" for t in tags) + "</div>" if tags else ""
    toc_html = (
        '<ul class="ie-toc">'
        + "".join(f'<li class="lvl-{lvl}"><a href="#{html_escape(sid, quote=True)}">{html_escape(text)}</a></li>' for lvl, sid, text in toc_items)
        + "</ul>"
        if toc_items else '<p class="ie-cite-excerpt">无章节目录</p>'
    )
    js_bytes = len(INTERACTIVE_JS.encode("utf-8"))
    if js_bytes >= 4096:
        raise RuntimeError(f"内联交互脚本超限：{js_bytes} B >= 4096 B")

    html = (
        '<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{html_escape(title)}</title><meta name="description" content="{html_escape(digest, quote=True)}">'
        f'<style>{INTERACTIVE_CSS}</style></head><body><div class="ie-prog" id="ie-prog" aria-hidden="true"></div>'
        f'<header class="ie-top"><span class="ie-brand">{html_escape(title)} · Interactive Essay</span>'
        '<button type="button" class="ie-btn" id="ie-theme-btn">☾ 暗墨</button></header>'
        f'<div class="ie-shell"><main class="ie-article"><h1 class="ie-title">{html_escape(title)}</h1>'
        f'{meta_html}{tags_html}<article class="ie-body">{body_html}</article></main>'
        f'<aside class="ie-side" aria-label="目录与引证溯源">'
        f'<section class="ie-card"><h2>目录（{len(toc_items)}）</h2>{toc_html}</section>'
        f'<section class="ie-card"><h2>原文引证（{len(cite_cards)}）</h2>{_render_cite_cards(cite_cards)}</section>'
        '</aside></div>'
        '<div class="ie-drawer" id="ie-drawer" role="dialog" aria-label="引证详情">'
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">'
        '<strong style="font-size:13px">原文引证溯源</strong><button type="button" class="ie-btn" id="ie-drawer-close">关闭</button>'
        f'</div><div id="ie-drawer-body"></div></div><script>{INTERACTIVE_JS}</script></body></html>\n'
    )
    return EssayRenderResult(
        html=html, title=title, citations_count=len(cite_cards),
        details_count=len(details_blocks), toc_count=len(toc_items), inline_js_bytes=js_bytes,
    )


__all__ = [
    "EssayRenderResult",
    "INTERACTIVE_CSS",
    "INTERACTIVE_JS",
    "assert_zero_external_assets",
    "render_interactive_essay",
]
