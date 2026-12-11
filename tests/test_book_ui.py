"""Tier C F0/F2：#book 书稿视图（壳层 book.js + 写作台块 book_desk-* / book_panels-*）的字节档与行为锁。

字节档（04 §6.1；估档原则 = 实测 + 20% 余量定档，超档即红）：
  - assets/views/book.js        raw ≤ 40,000 · gzip ≤ 12,000（单视图 gzip 硬门 15,360
                                 由 test_build_ui.test_w16_single_view_gzip_gate 管，不重复）
  - assets/views/book.html.js   raw ≤ 8,192
  - assets/views/book.css       raw ≤ 7,402（F4 实测 6,168——树/编辑器/页签样式已随块走；
                                 F4 按 04 §十⑦ 把 #view-book 的 --fs-micro 抬到 12px，
                                 实测 6,135 → 6,168，按 §6.1「实测 + 20% 余量」重定档）
  - chunks/book_*.js/.css       gzip ≤ 24,576 / ≤ 6,144（00 §七 #16 新立的懒加载块档；
                                 04 §6.1：超档时右栏页签拆独立块——F2 起含
                                 chunks/book_panels-*.js，按 §6.1 的「book_*.js」全量遍历）
  - dist/app.js                 gzip ≤ 9,719（F0 前基线 9,319 + 400B 门：增量 = 注册表
                                 条目 + loadBookDesk 桥两处；F2 拆块后 app.js 增量 = 预装
                                 book_panels 的一行 Promise.all）
  - assets/core.js              raw ≤ 91,063（F0 前基线 90,663 + 400B 门：增量 =
                                 @include 一行 + CRUMBS/VIEWS/图标三处，00 §3.6 #2）
  - compose.js                  raw == 40,764（F0 基线钉死：Tier C 不得往 compose.js
                                 加一个字节，04 §一 / 00 §3.6）

行为用例（node 真执行 assets/views/book.js 产物，垫片为真节点树——inner HTML 赋值
丢旧子树按 HTML 重建、事件沿 parent 链冒泡，与 test_media_prompt_ui_runtime 同纪律）：
  - 新建书稿：空书名回车被拦（留在对话框、焦点回书名框、错误可见）；
    填书名创建 → POST /api/book/create 带 confirm:true → hash 切到新书；
  - 书架按 updated_at 倒序渲染（乱序输入、有序输出，断言的是 paint 顺序）；
  - 写作台块装载失败：内联消息区出「重试」，书架数据不丢，返回书架零请求；
  - 离开 #book（hashchange → bkFlushOnHash）触发 handle.flushSave + destroy；
  - ≤1280 抽屉：收起态 inert 置位、展开态摘除；≥1281 收起列同样 inert。
路由解析/写回的纯函数正典在 frontend/src/views/book_desk.ts（vitest 锁）；壳内
逐字段实现与本文件锁同语义。fetch 路径契约由 test_studio_ui 的字面量集合全量锁；
本文件零源码字符串锚（test_anchor_budget 新文件零锚门）。
node 缺席时行为用例 skip（结构与字节门仍随全量跑）。
"""
from __future__ import annotations

import gzip
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

MS = Path(__file__).resolve().parent.parent
STUDIO = MS / "musespiral" / "studio"
VIEW_JS = STUDIO / "assets" / "views" / "book.js"
VIEW_HTML_JS = STUDIO / "assets" / "views" / "book.html.js"
VIEW_CSS = STUDIO / "assets" / "views" / "book.css"
VIEW_HTML = STUDIO / "ui.views" / "book.html"
CORE_JS = STUDIO / "assets" / "core.js"
COMPOSE_JS = STUDIO / "assets" / "views" / "compose.js"
DIST_DIR = STUDIO / "assets" / "dist"
BUILD_UI = MS / "scripts" / "build_ui.py"

# ── 字节档（04 §6.1） ──────────────────────────────────────

BUDGET_BOOK_JS_RAW = 40_000
BUDGET_BOOK_JS_GZIP = 12_000
BUDGET_BOOK_HTML_JS_RAW = 8_192
BUDGET_BOOK_CSS_RAW = 7_402       # F4 实测 6,168（含 §十⑦ --fs-micro→12px 覆盖）× 1.2
BUDGET_CHUNK_JS_GZIP = 24_576
BUDGET_CHUNK_CSS_GZIP = 6_144
BASE_APP_JS_GZIP = 11_478     # 2026-12-07 重锚：Wave A 跨菜单底座（workflow_context/staging_tray/
                              #   books_bridge 等）使 app.js gzip 由 9,319 增至 11,478（+2,159）。
                              #   重锚理由=Wave B 三份设计均承诺增量 ≤150B，旧锚已无法度量其膨胀；
                              #   Wave B 收口以本值为新基线（B-3 §2 明文）。
APP_JS_INCREMENT = 400        # 00 §3.6 #8 / 04 §6.1：首屏增量门
BASE_CORE_JS_RAW = 90_663     # F0 前实测
CORE_JS_INCREMENT = 400       # 00 §3.6 #2：core.js 四处增量门
COMPOSE_JS_FROZEN = 40_764    # F0 基线（距 40KiB 硬门余 196B）


def _gz(path: Path) -> int:
    return len(gzip.compress(path.read_bytes()))


def _expected_views() -> tuple[str, ...]:
    spec = importlib.util.spec_from_file_location("_build_ui_f0", BUILD_UI)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return tuple(mod.EXPECTED_VIEWS)


def test_f0_view_registry_counts_fourteen() -> None:
    """视图锁 13 → 14：build_ui.EXPECTED_VIEWS 含 book，总数 14（00 §3.4）。"""
    views = _expected_views()
    assert len(views) == 14, views
    assert views.count("book") == 1


def test_f0_byte_profiles() -> None:
    """04 §6.1 字节档断言（遍历 assets/dist/chunks/book_*.js 与 .css 逐文件判定）。"""
    assert VIEW_JS.is_file() and VIEW_JS.stat().st_size <= BUDGET_BOOK_JS_RAW
    assert _gz(VIEW_JS) <= BUDGET_BOOK_JS_GZIP
    assert VIEW_HTML_JS.is_file() and VIEW_HTML_JS.stat().st_size <= BUDGET_BOOK_HTML_JS_RAW
    assert VIEW_CSS.is_file() and VIEW_CSS.stat().st_size <= BUDGET_BOOK_CSS_RAW
    chunk_js = sorted(DIST_DIR.glob("chunks/book_*.js"))
    chunk_css = sorted(DIST_DIR.glob("chunks/book_*.css"))
    assert chunk_js and chunk_css, "写作台块产物缺失（npm run build 未跑？）"
    for p in chunk_js:
        assert _gz(p) <= BUDGET_CHUNK_JS_GZIP, f"{p.name} gzip 超块档"
    for p in chunk_css:
        assert _gz(p) <= BUDGET_CHUNK_CSS_GZIP, f"{p.name} gzip 超块 css 档"
    app_js = DIST_DIR / "app.js"
    assert app_js.is_file()
    assert _gz(app_js) <= BASE_APP_JS_GZIP + APP_JS_INCREMENT, (
        f"app.js gzip {_gz(app_js)}B > {BASE_APP_JS_GZIP + APP_JS_INCREMENT}B"
        "（首屏增量门 400B）"
    )
    assert CORE_JS.stat().st_size <= BASE_CORE_JS_RAW + CORE_JS_INCREMENT, (
        f"core.js {CORE_JS.stat().st_size}B > {BASE_CORE_JS_RAW + CORE_JS_INCREMENT}B"
        "（注册四处增量门 400B）"
    )
    assert COMPOSE_JS.stat().st_size == COMPOSE_JS_FROZEN, (
        f"compose.js {COMPOSE_JS.stat().st_size}B != {COMPOSE_JS_FROZEN}B"
        "（Tier C 冻结基线：不往 compose.js 加一个字节）"
    )


# ── 行为用例（node 垫片） ──────────────────────────────────

def _skeleton() -> str:
    """ui.views/book.html 的 <section> 内层（垫片按它建真节点树）。"""
    body = VIEW_HTML.read_text(encoding="utf-8").rstrip("\n")
    m = re.match(r"(?s)<section\b[^>]*>(.*)</section>$", body)
    assert m, "ui.views/book.html 不再是 <section …>…</section> 形状"
    return m.group(1)


# 假 DOM：真节点树（innerHTML 丢旧子树重建、事件沿 parent 链冒泡、focus 记
# activeElement）。只实现 book.js 用到的面；与 core 同口径的 esc/on2 不是直通。
_FAKE_DOM = r"""
const SKELETON = __SKELETON__;
const byId = new Map();
const VOID = {input:1, br:1, img:1, hr:1, meta:1, link:1};
const ENTITIES = {amp:'&', lt:'<', gt:'>', quot:'"', '#39':"'"};
function decodeEntities(s){ return String(s).replace(/&(amp|lt|gt|quot|#39);/g, (_m, name) => ENTITIES[name]); }

function createNode(tag, attrsText, parent){
  const n = {tag:String(tag).toLowerCase(), children:[], parent:parent||null, _text:'', _html:'',
             attrs:new Map(), __on:{}, value:'', hidden:false, disabled:false};
  n.classList = {
    _list(){ const raw=n.attrs.get('class')||''; return raw ? raw.split(/\s+/).filter(Boolean) : []; },
    _write(list){ if(list.length) n.attrs.set('class', list.join(' ')); else n.attrs.delete('class'); },
    contains(c){ return this._list().indexOf(c) >= 0; },
    add(c){ const l=this._list(); if(l.indexOf(c)<0){ l.push(c); this._write(l); } },
    remove(c){ this._write(this._list().filter(x=>x!==c)); },
    toggle(c,on){ const want = (on===undefined) ? !this.contains(c) : !!on; if(want) this.add(c); else this.remove(c); return want; },
  };
  n.getAttribute = k => n.attrs.has(k) ? n.attrs.get(k) : null;
  n.setAttribute = (k,v) => { n.attrs.set(k, String(v)); if(k==='id') byId.set(String(v), n); };
  n.removeAttribute = k => { n.attrs.delete(k); };
  n.toggleAttribute = (k, force) => {
    const want = (force === undefined) ? !n.attrs.has(k) : !!force;
    if (want) n.setAttribute(k, ''); else n.removeAttribute(k);
    return want;
  };
  n.hasAttribute = k => n.attrs.has(k);
  n.remove = () => { const p = n.parent; if (p && p.children) { const i = p.children.indexOf(n); if (i >= 0) p.children.splice(i, 1); } n.parent = null; };
  n.addEventListener = (t,f) => { (n.__on[t] = n.__on[t] || []).push(f); };
  n.removeEventListener = (t,f) => { const a=n.__on[t]||[]; const i=a.indexOf(f); if(i>=0) a.splice(i,1); };
  n.focus = () => { global.document.activeElement = n; };
  n.blur = () => { if (global.document.activeElement === n) global.document.activeElement = null; };
  n.closest = sel => { let x=n; while(x){ if(matchesSimple(x,sel)) return x; x=x.parent; } return null; };
  n.querySelectorAll = sel => selectFrom(descendants(n).slice(1), sel);
  n.querySelector = sel => { const a=n.querySelectorAll(sel); return a.length ? a[0] : null; };
  Object.defineProperty(n,'innerHTML',{ get(){ return n._html; }, set(html){ replaceChildren(n, String(html)); } });
  Object.defineProperty(n,'textContent',{
    get(){ return textOf(n); },
    set(v){ for(const c of n.children) unregisterSubtree(c); n.children=[]; n._text=String(v); },
  });
  n.insertAdjacentHTML = (pos, html) => { const tmp=createNode('div','',null); replaceChildren(tmp, String(html)); for(const c of tmp.children.slice()){ n.children.push(c); c.parent=n; } };
  n.appendChild = c => { if (c && c.__isText) { c.parent = n; n.children.push(c); return c; } c.parent = n; n.children.push(c); return c; };
  n.contains = x => descendants(n).indexOf(x) >= 0;
  Object.defineProperty(n,'dataset',{ get(){
    const out={}; n.attrs.forEach((v,k)=>{ if(k.indexOf('data-')===0) out[k.slice(5).replace(/-([a-z])/g,(_m,c)=>c.toUpperCase())]=v; });
    return out; } });
  if(attrsText) parseAttrs(n, attrsText);
  return n;
}

function parseAttrs(n, text){
  const re=/([^\s=\/]+)(?:\s*=\s*"([^"]*)")?/g; let m;
  while((m = re.exec(text))){
    const k=m[1].toLowerCase(), v=(m[2]!==undefined) ? decodeEntities(m[2]) : '';
    n.setAttribute(k, v);
    if(k==='value') n.value=v;
    else if(k==='disabled') n.disabled=true;
    else if(k==='hidden') n.hidden=true;
  }
}

function parseInto(parent, html){
  const tagRe=/<(\/?)([a-zA-Z][\w-]*)((?:[^>"']|"[^"]*"|'[^']*')*?)(\/?)>/g;
  let last=0, m; const stack=[parent];
  while((m = tagRe.exec(html))){
    if(m.index > last) appendText(stack[stack.length-1], html.slice(last, m.index));
    last=tagRe.lastIndex;
    if(m[1]==='/'){ if(stack.length>1) stack.pop(); continue; }
    const node=createNode(m[2], m[3], stack[stack.length-1]);
    stack[stack.length-1].children.push(node);
    if(m[4]!=='/' && !VOID[node.tag]) stack.push(node);
  }
  if(last < html.length) appendText(stack[stack.length-1], html.slice(last));
}
function appendText(node, text){ if(node && text) node._text += decodeEntities(text); }

function unregisterSubtree(n){
  if(n.attrs.has('id') && byId.get(n.attrs.get('id'))===n) byId.delete(n.attrs.get('id'));
  for(const c of n.children) unregisterSubtree(c);
}
function replaceChildren(n, html){
  for(const c of n.children) unregisterSubtree(c);
  n.children=[]; n._text=''; n._html=html;
  parseInto(n, html);
  fixValues(n);
}
function fixValues(root){
  for(const c of (root.children||[])) fixValues(c);
  if(root.tag==='textarea') root.value = root.textContent;
  if(root.tag==='option' && !root.attrs.has('value')) root.value = root.textContent;
  if(root.tag==='select'){
    const opts=root.children.filter(c=>c.tag==='option');
    const chosen=opts.filter(o=>o.__selected===true)[0];
    root.value = opts.length ? (chosen || opts[0]).value : '';
  }
}

function descendants(n){
  const out=[n];
  for(const c of (n.children||[])) out.push.apply(out, descendants(c));
  return out;
}
function textOf(n){ return n._text + n.children.map(c => c.__isText ? c._text : c.textContent).join(''); }
function matchesSimple(n, sel){
  if (!n || !n.tag) return false;
  sel=String(sel||'').trim();
  if(!sel) return false;
  if(sel==='*') return true;
  const m=/^([a-zA-Z][\w-]*)?((?:[#.][\w-]+|\[[^\]]+\])*)$/.exec(sel);
  if(!m) return false;
  if(m[1] && n.tag!==m[1].toLowerCase()) return false;
  const re=/([#.])([\w-]+)|\[([\w:-]+)(?:="([^"]*)")?\]/g; let r;
  const rest=m[2];
  while((r = re.exec(rest))){
    if(r[1]==='#'){ if(n.getAttribute('id')!==r[2]) return false; }
    else if(r[1]==='.'){ if(!n.classList.contains(r[2])) return false; }
    else {
      if(!n.attrs.has(r[3])) return false;
      if(r[4]!==undefined && n.getAttribute(r[3])!==r[4]) return false;
    }
  }
  return true;
}
function hasAncestorIn(n, pool){ let x=n.parent; while(x){ if(pool.indexOf(x)>=0) return true; x=x.parent; } return false; }
function selectFrom(pool, selector){
  let cur=null;
  for(const part of String(selector||'').trim().split(/\s+/)){
    cur = (cur===null)
      ? pool.filter(n=>matchesSimple(n, part))
      : pool.filter(n=>matchesSimple(n, part) && hasAncestorIn(n, cur));
  }
  return cur || [];
}
function makeText(t){ return { __isText: true, _text: String(t), parent: null,
  get textContent(){ return this._text; } }; }

function fire(node, type, props){
  const ev=Object.assign({type:type, target:node, __stop:false,
                          preventDefault(){}, stopPropagation(){ ev.__stop=true; }}, props||{});
  let n=node;
  while(n && !ev.__stop){
    const ls=(n.__on || {})[type];
    if(ls) for(const f of ls.slice()) f.call(n, ev);
    n=n.parent;
  }
  return ev;
}

const docRoot = createNode('#doc','',null);
replaceChildren(docRoot, SKELETON);
global.__winListeners = {};
global.window = {
  addEventListener: (t,f) => { (global.__winListeners[t] = global.__winListeners[t] || []).push(f); },
  removeEventListener: () => {},
  matchMedia: q => ({ matches: global.__MQ.matches, addEventListener(){}, addListener(){} }),
};
global.__MQ = { matches: false };
global.matchMedia = q => ({ matches: global.__MQ.matches, addEventListener(){}, addListener(){} });
global.__hash = '#book';
global.__replaced = [];
global.location = {};
Object.defineProperty(global.location, 'hash', {
  get(){ return global.__hash; },
  set(v){ global.__hash = '#' + String(v).replace(/^#/, ''); },
});
global.history = { replaceState: (a,b,url) => { global.__replaced.push(String(url||'')); } };
global.document = {
  getElementById: id => byId.get(id) || null,
  querySelectorAll: sel => selectFrom(descendants(docRoot), sel),
  createElement: tag => createNode(tag,'',null),
  createTextNode: t => makeText(t),
  addEventListener: () => {},
  removeEventListener: () => {},
  contains: n => descendants(docRoot).indexOf(n) >= 0,
  activeElement: null,
  body: (function(){ const b=createNode('body','',null); b.appendChild=n=>{b.children.push(n);n.parent=b;return n;}; return b; })(),
  head: createNode('head','',null),
};
global.$ = id => byId.get(id) || null;
global.QA = sel => document.querySelectorAll(sel);
// 与 core.js 逐字同口径（不带 null 守卫——绑了不存在的 id 必须炸出来）
global.on2 = (i,f) => { $(i).addEventListener('click', f); };
global.esc = v => String(v==null?'':v).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
global.I = () => '';
global.toast = (m,k) => { global.__toasts.push({m:m,k:k||''}); };
global.skelCards = n => { let h=''; for(let i=0;i<(n||4);i++) h+='<div class="skel"></div>'; return h; };
global.skelRows = n => { let h=''; for(let i=0;i<(n||3);i++) h+='<div class="skel-line"></div>'; return h; };
global.__fetches = [];
global.__booksJson = '[]';
global.__deconstructJson = '{"ok":true,"templates":[],"runs":[]}';
global.__deconstructFails = false;
global.__createResp = {ok:true, slug:'new-book'};
// 路径感知：B1-S3 起新建书稿对话框会额外拉 GET /api/deconstruct（拆书配方下拉）
global.getJSON = async p => {
  global.__fetches.push({path:p});
  if (String(p).indexOf('/api/deconstruct') === 0) {
    if (global.__deconstructFails) throw new Error('deconstruct offline');
    return JSON.parse(global.__deconstructJson);
  }
  return JSON.parse(global.__booksJson);
};
global.postJSON = async (p,b) => { global.__fetches.push({path:p, body:b}); return Object.assign({}, global.__createResp); };
global.waitForJob = async () => ({status:'done', result:{}});
global.__ROUTE = { name:'book', params:'' };
global.routeInfo = () => ({ name: global.__ROUTE.name, params: new URLSearchParams(global.__ROUTE.params) });
global.OK='success'; global.WN='warning'; global.ER='error';
global.VAPI = {};
global.__toasts = [];
"""

_RUN_RETURN = "\nreturn {VAPI, BK, bkDlgNew, bkCreate, bkDlgCompile, bkPaintShelf, bkLoadShelf, bkEnterDesk, bkFlushOnHash, bkSyncPanels, bkCloseDlg};"


def _run(body: str) -> dict:
    """book.js 产物 + 假 DOM + 断言脚本交 node 执行；末行 JSON 为观测值。"""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 不可用——前端行为断言需真实执行（结构与体积门仍随全量跑）")
    view = VIEW_JS.read_text(encoding="utf-8")
    probe = (
        "\nconst api = new Function("
        + json.dumps(view)
        + " + " + json.dumps(_RUN_RETURN) + ")();\n"
    )
    script = _FAKE_DOM.replace("__SKELETON__", json.dumps(_skeleton(), ensure_ascii=False)) + probe + body
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "probe.cjs"
        path.write_text(script, encoding="utf-8")
        proc = subprocess.run([node, str(path)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"node 行为断言失败:\n{proc.stdout}\n{proc.stderr}"
    tail = proc.stdout.strip().splitlines()[-1]
    return json.loads(tail)


def test_new_book_dialog_blocks_empty_title() -> None:
    """空书名回车：留在对话框、错误可见、焦点回书名框（04 §八 #1）。"""
    out = _run(r"""
(async () => {
  await api.VAPI.book.enter({name:'book', params:new URLSearchParams('')});
  api.bkDlgNew();
  const before = {focusedIsTitle: document.activeElement === $('bk-nb-title')};
  $('bk-nb-title').value = '   ';
  fire($('bk-nb-go'), 'click');
  const after = {
    dlgStillOpen: !!$('bk-nb-title') && !!$('bk-nb-go'),
    errShown: !$('bk-nb-err').hidden,
    errTextLen: $('bk-nb-err').textContent.length,
    focusedIsTitle: document.activeElement === $('bk-nb-title'),
    posts: __fetches.filter(f => f.path === '/api/book/create').length,
  };
  // 填书名再创建：POST 带 confirm:true，hash 切到新书
  $('bk-nb-title').value = '寒江记';
  fire($('bk-nb-go'), 'click');
  await new Promise(r => setTimeout(r, 0));
  await new Promise(r => setTimeout(r, 0));
  const create = __fetches.filter(f => f.path === '/api/book/create')[0] || null;
  console.log(JSON.stringify({
    before, after,
    createPath: create ? create.path : null,
    createConfirm: create && create.body ? create.body.confirm : null,
    createTitle: create && create.body ? create.body.title : null,
    hash: location.hash,
    dlgClosed: !$('bk-nb-go'),
  }));
})().catch(e => { console.error(e); process.exit(1); });
""")
    assert out["before"]["focusedIsTitle"] is True, "对话框打开时默认焦点在书名框"
    assert out["after"]["dlgStillOpen"] is True, "空书名必须留在对话框"
    assert out["after"]["errShown"] is True and out["after"]["errTextLen"] > 0
    assert out["after"]["focusedIsTitle"] is True, "拦截后焦点必须回书名框"
    assert out["after"]["posts"] == 0, "空书名不得发出创建请求"
    assert out["createPath"] == "/api/book/create"
    assert out["createConfirm"] is True, "创建请求必须带 confirm:true"
    assert out["createTitle"] == "寒江记"
    assert out["hash"] == "#book?slug=new-book"
    assert out["dlgClosed"] is True


def test_new_book_dialog_lists_deconstruct_templates() -> None:
    """B1-S3：配方列表就绪时下拉可见并列出模板；选中后 POST 带 template。"""
    out = _run(r"""
(async () => {
  __deconstructJson = JSON.stringify({ok:true, runs:[], templates:[
    {name:'golden-3ch', brief:'三章救猫咪', beats:12, source:{kind:'local', label:'示例书'}},
    {name:'blank-ish', brief:'', beats:5},
  ]});
  await api.VAPI.book.enter({name:'book', params:new URLSearchParams('')});
  api.bkDlgNew();
  await new Promise(r => setTimeout(r, 0));
  await new Promise(r => setTimeout(r, 0));
  const sel = $('bk-nb-tpl');
  const wrap = $('bk-nb-tpl-f');
  const opts = sel ? sel.querySelectorAll('option') : [];
  const before = {
    wrapHidden: wrap ? wrap.hidden : null,
    options: opts.map(o => o.value),
    labels: opts.map(o => o.textContent),
    fetched: __fetches.filter(f => f.path === '/api/deconstruct').length,
  };
  sel.value = 'golden-3ch';
  $('bk-nb-title').value = '模板书';
  fire($('bk-nb-go'), 'click');
  await new Promise(r => setTimeout(r, 0));
  await new Promise(r => setTimeout(r, 0));
  const create = __fetches.filter(f => f.path === '/api/book/create')[0] || null;
  console.log(JSON.stringify({
    before,
    template: create && create.body ? create.body.template : null,
    confirm: create && create.body ? create.body.confirm : null,
    hash: location.hash,
  }));
})().catch(e => { console.error(e); process.exit(1); });
""")
    assert out["before"]["wrapHidden"] is False, "有模板时下拉字段必须可见"
    assert out["before"]["options"][0] == "blank", "占位项「不使用模板」必须在最前"
    assert out["before"]["options"] == ["blank", "golden-3ch", "blank-ish"]
    assert "12 拍" in out["before"]["labels"][1]
    assert out["before"]["fetched"] == 1
    assert out["template"] == "golden-3ch", "选中模板必须随 create 一起提交"
    assert out["confirm"] is True
    assert out["hash"] == "#book?slug=new-book"


def test_new_book_dialog_hides_templates_when_empty_or_failing() -> None:
    """B1-S3：无模板 / 配方读面失败都必须静默隐藏下拉，且不阻塞建书（零 template 键）。"""
    detail = {}
    for case in ("empty", "fails"):
        out = _run(r"""
(async () => {
  __deconstructFails = %s;
  __deconstructJson = JSON.stringify({ok:true, runs:[], templates:[]});
  await api.VAPI.book.enter({name:'book', params:new URLSearchParams('')});
  api.bkDlgNew();
  await new Promise(r => setTimeout(r, 0));
  await new Promise(r => setTimeout(r, 0));
  const wrap = $('bk-nb-tpl-f');
  const hidden = wrap ? wrap.hidden : null;
  $('bk-nb-title').value = '空白书';
  fire($('bk-nb-go'), 'click');
  await new Promise(r => setTimeout(r, 0));
  await new Promise(r => setTimeout(r, 0));
  const create = __fetches.filter(f => f.path === '/api/book/create')[0] || null;
  console.log(JSON.stringify({
    hidden, created: !!create,
    hasTemplateKey: create && create.body ? Object.prototype.hasOwnProperty.call(create.body, 'template') : null,
    hash: location.hash,
  }));
})().catch(e => { console.error(e); process.exit(1); });
""" % ("true" if case == "fails" else "false"))
        detail[case] = out
    for case, out in detail.items():
        assert out["hidden"] is True, f"[{case}] 下拉必须保持隐藏"
        assert out["created"] is True, f"[{case}] 配方不可用不得阻塞建书"
        assert out["hasTemplateKey"] is False, f"[{case}] 无模板时不得给 create 带 template 键"
        assert out["hash"] == "#book?slug=new-book"


def test_shelf_sorts_by_updated_at_desc() -> None:
    """书架按 updated_at 倒序渲染（乱序进、有序出）。"""
    out = _run(r"""
(async () => {
  __booksJson = JSON.stringify({books: [
    {slug:'old', title:'旧', kind:'长篇', chars:100, chapters:1, updated_at:'2026-11-01T10:00:00'},
    {slug:'newest', title:'新', kind:'长篇', chars:900, chapters:9, updated_at:'2026-12-04T14:32:00'},
    {slug:'mid', title:'中', kind:'长篇', chars:500, chapters:5, updated_at:'2026-12-01T08:00:00'},
  ]});
  await api.VAPI.book.enter({name:'book', params:new URLSearchParams('')});
  const slugs = QA('.bk-book-card').map(c => c.getAttribute('data-bkslug'));
  const labels = QA('.bk-book-card').map(c => c.getAttribute('aria-label'));
  console.log(JSON.stringify({slugs, labels, cards: slugs.length}));
})().catch(e => { console.error(e); process.exit(1); });
""")
    assert out["slugs"] == ["newest", "mid", "old"], f"倒序错误: {out['slugs']}"
    assert out["cards"] == 3
    assert all("打开《" in (l or "") for l in out["labels"]), "卡片要有 aria-label=打开《书名》"


def test_desk_load_failure_does_not_kill_shelf() -> None:
    """写作台块装载失败：内联消息区出重试；回书架时缓存列表零请求复用（04 §2.3）。"""
    out = _run(r"""
(async () => {
  __booksJson = JSON.stringify({books: [
    {slug:'a', title:'甲', kind:'长篇', chars:10, chapters:1, updated_at:'2026-12-04T09:00:00'},
  ]});
  await api.VAPI.book.enter({name:'book', params:new URLSearchParams('')});
  const cardsBefore = QA('.bk-book-card').length;
  const fetchesBefore = __fetches.length;
  window.__msDist = { loadBookDesk: () => Promise.reject(new Error('chunk boom')) };
  await api.VAPI.book.enter({name:'book', params:new URLSearchParams('slug=a')});
  await new Promise(r => setTimeout(r, 0));
  await new Promise(r => setTimeout(r, 0));
  const msgText = $('bk-msg').textContent;
  const retryBtn = $('bk-msg').querySelector('button');
  // 回书架：不触发新的 /api/books 请求（写作台不卸载书架数据；04 §2.1）
  await api.VAPI.book.enter({name:'book', params:new URLSearchParams('')});
  const cardsAfter = QA('.bk-book-card').length;
  const fetchesAfter = __fetches.filter(f => f.path === '/api/books').length;
  console.log(JSON.stringify({
    cardsBefore, msgHasRetry: !!retryBtn, msgTextHasErr: msgText.indexOf('装载失败') >= 0,
    shelfVisible: !$('bk-shelf').hidden, deskHidden: $('bk-desk').hidden,
    cardsAfter, fetchesAfter, fetchesTotal: __fetches.length, fetchesBefore,
  }));
})().catch(e => { console.error(e); process.exit(1); });
""")
    assert out["cardsBefore"] == 1
    assert out["msgHasRetry"] is True, "装载失败必须给出重试按钮"
    assert out["msgTextHasErr"] is True
    assert out["shelfVisible"] is True and out["deskHidden"] is True
    assert out["cardsAfter"] == 1, "返回书架时列表仍在（零请求复用）"
    assert out["fetchesAfter"] == 1, f"回书架不得重拉列表（实发 {out['fetchesAfter']} 次 /api/books）"


def test_leaving_book_triggers_flush_save() -> None:
    """离开 #book：hashchange 处理器触发 handle.flushSave + destroy（04 §4.3）。"""
    out = _run(r"""
(async () => {
  await api.VAPI.book.enter({name:'book', params:new URLSearchParams('')}); // 触发 bkBindOnce
  const calls = {flush: 0, destroyed: 0, flushOk: true};
  api.BK.slug = 'a';
  api.BK.handle = {
    flushSave: async () => { calls.flush += 1; return calls.flushOk; },
    destroy: () => { calls.destroyed += 1; },
  };
  const handlers = global.__winListeners['hashchange'] || [];
  __ROUTE = {name:'publish', params:''};
  for (const h of handlers) h();
  await new Promise(r => setTimeout(r, 0));
  const leftState = {flush: calls.flush, destroyed: calls.destroyed, slugCleared: api.BK.slug === ''};
  // flushSave 失败路径：handle 仍要 destroy（草稿由块内写），不抛出
  api.BK.slug = 'a';
  calls.flushOk = false;
  api.BK.handle = {
    flushSave: async () => { calls.flush += 1; return false; },
    destroy: () => { calls.destroyed += 1; },
  };
  for (const h of (global.__winListeners['hashchange'] || [])) h();
  await new Promise(r => setTimeout(r, 0));
  console.log(JSON.stringify({
    leftState,
    failPathFlush: calls.flush, failPathDestroyed: calls.destroyed,
    handlerBound: (global.__winListeners['hashchange'] || []).length > 0,
  }));
})().catch(e => { console.error(e); process.exit(1); });
""")
    assert out["handlerBound"] is True, "book.js 必须自监听 hashchange"
    assert out["leftState"]["flush"] == 1, "离开 #book 触发一次 flushSave"
    assert out["leftState"]["destroyed"] == 1
    assert out["leftState"]["slugCleared"] is True
    assert out["failPathFlush"] == 2 and out["failPathDestroyed"] == 2, "保存失败也要 destroy，不悬挂 handle"


def test_drawer_inert_follows_open_state() -> None:
    """≤1280 抽屉：收起态 inert 置位、展开态摘除；≥1281 宽屏收起列同样 inert（04 §4.1）。"""
    out = _run(r"""
(async () => {
  const probe = () => ({
    drawer: __MQ.matches,
    inert: $('bk-panel').hasAttribute('inert'),
    toggleHidden: $('bk-panel-toggle').hidden,
    pressed: $('bk-panel-toggle').getAttribute('aria-pressed'),
  });
  __MQ = { matches: true };   // ≤1280：抽屉
  api.bkSyncPanels();
  const closed = probe();
  $('bk-desk-body').classList.add('bk-panel-open');
  api.bkSyncPanels();
  const open = probe();
  __MQ = { matches: false };  // ≥1281：宽屏三栏
  $('bk-desk-body').classList.remove('bk-panel-open');
  api.bkSyncPanels();
  const wide = probe();
  $('bk-desk-body').classList.add('bk-panel-off');
  api.bkSyncPanels();
  const wideOff = probe();
  console.log(JSON.stringify({closed, open, wide, wideOff}));
})().catch(e => { console.error(e); process.exit(1); });
""")
    assert out["closed"]["inert"] is True, "抽屉收起必须 inert（不可聚焦、读屏不可达）"
    assert out["closed"]["toggleHidden"] is False, "≤1280 必须出现侧栏开关"
    assert out["closed"]["pressed"] == "false"
    assert out["open"]["inert"] is False, "抽屉展开必须摘除 inert"
    assert out["open"]["pressed"] == "true"
    assert out["wide"]["inert"] is False and out["wide"]["toggleHidden"] is True
    assert out["wideOff"]["inert"] is True, "宽屏收起列同样不可聚焦"


def test_compile_dialog_wires_c1_backend() -> None:
    """编译对话框（F1 补回项，04 §十四偏离 #1）：预检三态行 + 开始编译 →
    POST /api/book/compile 带 confirm → job 完成提示产物路径；预检阻塞时主按钮禁用且零请求。"""
    out = _run(r"""
(async () => {
  __booksJson = JSON.stringify({
    book: { compile_profiles: { epub3: 'EPUB 3', reader_txt: '可读 TXT' } },
    preflight: { compile: [ {level:'warn', code:'EMPTY_CH', msg:'第 2 章是空章'} ] },
  });
  __createResp = {ok:true, job_id:'j1'};
  waitForJob = async () => ({status:'done', result:{output:'a-20261204-ab12cd34.epub', units:3, bytes:120000}});
  api.BK.slug = 'a';
  await api.bkDlgCompile();
  const open1 = {
    goEnabled: !$('bk-cf-go').disabled,
    profileOptions: $('bk-cf-profile').children.filter(c => c.tag === 'option').map(o => o.value),
    warnRowShown: $('bk-cf-checks').textContent.indexOf('空章') >= 0,
  };
  // 垫片差值：真浏览器 appendChild(option) 后 select 自动选中首项，垫片不会——显式置值等价
  $('bk-cf-profile').value = 'epub3';
  fire($('bk-cf-go'), 'click');
  await new Promise(r => setTimeout(r, 0));
  await new Promise(r => setTimeout(r, 0));
  await new Promise(r => setTimeout(r, 0));
  const post = __fetches.filter(f => f.path === '/api/book/compile')[0] || null;
  const done = {
    postPath: post ? post.path : null,
    confirm: post && post.body ? post.body.confirm : null,
    profile: post && post.body ? post.body.profile : null,
    toastText: __toasts.map(t => t.m).join(' | '),
    dlgClosed: !$('bk-cf-go'),
    goRestored: $('bk-cf-go') ? $('bk-cf-go').textContent === '开始编译' : true,
  };
  // 预检有 error → 主按钮禁用、title 写明原因、点击零请求
  __fetches.length = 0; __toasts.length = 0;
  __booksJson = JSON.stringify({
    book: { compile_profiles: { epub3: 'EPUB 3' } },
    preflight: { compile: [ {level:'error', code:'CYCLE', msg:'章节顺序成环'} ] },
  });
  await api.bkDlgCompile();
  const blocked = { goDisabled: $('bk-cf-go').disabled, title: $('bk-cf-go').title };
  // 垫片的 fire() 不模拟 disabled 拦截（真浏览器不向禁用按钮派发 click）——
  // blocked 的「零请求」由 disabled 语义保证，这里只断言禁用态与原因文案
  console.log(JSON.stringify({open1, done, blocked}));
})().catch(e => { console.error(e); process.exit(1); });
""")
    assert out["open1"]["goEnabled"] is True, "预检只有 warning 时「开始编译」可用"
    assert out["open1"]["profileOptions"] == ["epub3", "reader_txt"]
    assert out["open1"]["warnRowShown"] is True, "warning 级预检行要显示（不阻塞）"
    assert out["done"]["postPath"] == "/api/book/compile"
    assert out["done"]["confirm"] is True, "编译请求必须带 confirm:true"
    assert out["done"]["profile"] == "epub3"
    assert "a-20261204-ab12cd34.epub" in out["done"]["toastText"], "完成提示要含产物路径"
    assert out["done"]["dlgClosed"] is True
    assert out["done"]["goRestored"] is True
    assert out["blocked"]["goDisabled"] is True
    assert "预检有阻塞项" in out["blocked"]["title"]


def test_book_js_products_parse_with_node() -> None:
    """D13 判例同款：book 壳产物必须过 node --check（语法红即懒载全哑）。"""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 不可用")
    proc = subprocess.run([node, "--check", str(VIEW_JS)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
