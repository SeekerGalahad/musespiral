"""提示词视图的前端运行时行为测试（评审第 11 条指出的盲区补口）。

为什么需要它：`tests/test_studio_ui.py` 对前端只有字面量锚与体积断言——那些
断言在「函数写错但字符串还在」时同样全绿。本文件用 node 真实执行
`assets/views/prompts-core.js` 与 `prompts-copilot.js`（构建产物，被测对象就是线上跑的那两份），套一个最小
假 DOM，验证**行为**：

  - `dty()` 对列表投影（无 versions）不返回 true——否则首次输入就亮「未保存」、
    点别的记录必弹放弃确认，且「放弃更改」会把表单清空；
  - `pk()` 返回**完整记录**（含 versions/params），而不是列表投影——否则编辑器
    页脚显示 v0/0 版、脏检查永远误判；
  - 删除入口 `dl()` 存在（设计 §6.1 + 裁决 D6 的「界面二次确认」）；
  - `PM.draft` 标志存在（`ld()` 据此跳过重绘，保护未保存的编辑不被搜索/筛选/
    星标触发的刷新冲掉）。

编辑器状态机（W1 缺陷修复 D1–D6）：`pk()` 是「当前编辑对象」的唯一入口（草稿与
记录同一函数，读取在途给 null，绝不回退到列表投影）；离开当前对象（切记录 / 新建）
只走 `lv()` 一道确认；「取消」真的丢弃草稿；`op()`/`sv()`/`dl()` 在 await 之后核对
导航代际 `PM.gen`，`ld()` 只认最后一次列表响应；新建重置页签区并在页脚给出当前版本。

垫片是**真节点树**（W1 缺陷修复 D10）：`innerHTML` 赋值丢弃旧子树、按新 HTML 重建，
事件沿 parent 链冒泡，骨架直接取 `ui.views/prompts.html`。以前那版复用同 id 元素、
对任意 id 现造节点、重绘只改 value，于是「重绘后应清空/应保留」一类断言恒真——
评审的变异实验 10/11 存活。现在「点芯片」要真的冒泡到 #pm-editor，「重绘后仍是用户
输入」要节点本身没被换掉，才可能通过。

体积：三件产物的分项预算与三档之和的总量口径有真断言（`test_prompts_budget_is_asserted_not_just_commented`），
不是只在注释里写数（D11）。

素材库侧（W2 §4.7 两处入口，2026-11-30）：`_run_material` 把 `material-core.js` 的路由
入口段（`VAPI.material.enter`）与 `material-media.js` 的生成族（gPDrop…gFromLib）按锚
原样切出来、放进同一个函数域执行（真页面里两个子文件本就共享全局），骨架取
`ui.views/material.html` 的 `#gen-panel`。提示词视图挑好一条后只留 `state.gen.fromLib`
再跳转，开面板/填框是素材库自己的事——这里验的就是那一头。

视图两拆（W3 AI 起草，2026-11-30）：单文件 `prompts.js` 在 W2 收官时 21,868B、距分档预算
22,700 只余 832B，AI 起草面板放不下，按注档「下次再超必须拆」拆成 `prompts-core.js`
（库本身：列表/编辑器/使用）+ `prompts-copilot.js`（AI 起草面板）。真页面里两个子文件是
先后装载的经典脚本、共享全局，`_run` 把两段产物拼进**同一个** `new Function` 域执行
（与 `_run_material` 同纪律）——已有的行为用例因此不用逐条改。子文件的装载器
（`pmPart`）在垫片里接成空操作：两段已经在同一个域里，装载本身没有被测的对象。

AI 起草面板的行为断言（设计 §4.6/§6/§7，后端设计 §7.2「三个动作都不写库」）在同文件
末尾：起草的请求形状（idea / 编辑器正文+不满 / reroll / lang / profile）、进行中、失败态
保留输入并可重试、采纳只进编辑器且保存才入库（来源记 AI 起草）、换一批带 reroll、弃用
清空、打磨候选随编辑对象更换作废、过期响应不碰面板、候选单选与方向键、候选文本转义。

node 缺席时 skip（同 tests/test_editor_ui.py 的先例：结构门仍随全量跑）。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

MS = Path(__file__).resolve().parent.parent
# W3 两拆（UIX-3 同款）：库本身在 prompts-core.js，AI 起草面板在 prompts-copilot.js；
# 单文件 prompts.js 已退役（build 清陈旧，下方体积断言里钉住）
VIEW_CORE_JS = MS / "musespiral" / "studio" / "assets" / "views" / "prompts-core.js"
VIEW_COPILOT_JS = MS / "musespiral" / "studio" / "assets" / "views" / "prompts-copilot.js"
# W4 三拆：导入 / 导出 / 载入起步模板的界面入口（点按钮时才装载）
VIEW_IO_JS = MS / "musespiral" / "studio" / "assets" / "views" / "prompts-io.js"
VIEW_CSS = MS / "musespiral" / "studio" / "assets" / "views" / "prompts.css"
VIEW_HTML_JS = MS / "musespiral" / "studio" / "assets" / "views" / "prompts.html.js"
VIEW_HTML = MS / "musespiral" / "studio" / "ui.views" / "prompts.html"
CORE_JS = MS / "musespiral" / "studio" / "assets" / "core.js"
# 素材库侧（W2 §4.7）：路由入口在 -core 子文件、生成族在 -media 子文件
MAT_CORE_JS = MS / "musespiral" / "studio" / "assets" / "views" / "material-core.js"
MAT_MEDIA_JS = MS / "musespiral" / "studio" / "assets" / "views" / "material-media.js"
MAT_DRAWER_JS = MS / "musespiral" / "studio" / "assets" / "views" / "material-drawer.js"
MAT_HTML = MS / "musespiral" / "studio" / "ui.views" / "material.html"
# 设计正典在 monorepo 的 docs/ 下，**不随模块独立仓分发**（模块自带 ci.yml /
# release.yml 都以模块根为仓库根检出）——独立仓里这个文件天然缺席：缺席即 skip
# （同 test_doc_upload_integration.py:52-55、test_arch1_css_split.py:75-83 的惯例），
# 本地 monorepo 工作区在位时断言照常严格执行，不做弱化。
DESIGN_DOC = (MS.parent.parent / "docs" / "项目方案" / "musespiral"
              / "musespiral-提示词中心-前端设计-2026-11-29.md")

# 提示词视图产物的预算（设计 §10.1；D11：以前只在注释里写过数字，没有断言）。
# 2026-11-30 W2 使用面板批按实测定档（纪律三：实测 + 20% 余量）：
#   js  定档时实测 18,882（填值表单含下拉 / 最终文本预览 / 缺值点名+焦点且不清空已填 /
#       生成两态 / 存为素材+重新生成）×1.2 ≈ 22,658 → 22,700。W2 前置重对齐时按
#       当时实测 15,294 定的是 18,400——本批一次落地即超，评估结论与不拆的四条理由
#       写在 test_plugins_ui 的 PROMPTS_JS_MAX 注释档（**下次再超 22,700 必须拆**）。
#   W2 独立评审修正后（2026-11-30，撤桩后的磁盘实测）：js 21,868 / css 5,440 /
#       html.js 2,390，三件合计 29,698——分档余量 832 / 560 / 610。
# 2026-11-30 W3 AI 起草批：触发上面那条「必须拆」——单文件 prompts.js 退役，拆成
#   prompts-core.js（库本身；只加了子文件接线，实测 22,251）+ prompts-copilot.js（AI 起草
#   面板，实测 5,216）。core 沿用 22,700 档不抬；copilot 按纪律三定档 5,216 × 1.2 ≈ 6,259
#   → 6,300。css 实测 6,658（+1,218：右栏两块布局 + 候选卡）→ 7,990 → 8,000；html.js 实测
#   3,479（+1,089：面板骨架）→ 4,175 → 4,200。后两件没有拆分机制（一视图一份），只能按
#   纪律三重定档；仓库硬门 8,192 仍在上面。
# 2026-11-30 W4 体积规划前置步：css 逐块审计无死规则，只合并两组声明块逐字相同的规则（零行为变化
#   的证据与未动的候选见 test_plugins_ui 的 PROMPTS_CSS_MAX 注释档）→ 6,601，档位不动。
# 2026-11-30 W4 导入导出入口（评审第 3 条：设计 §4.1/§六 要求的入口缺失）：界面入口放进第三个
#   子文件 prompts-io.js（点按钮时 pmPart('io') 装载，库本身不背这份字节）——core 22,623、
#   io 3,404（× 1.2 ≈ 4,085 → 4,200）、html.js 4,180（弹窗骨架，仍在 4,200 档内）。
#   五件合计 22,627+5,216+2,785+6,601+4,184 = 41,413（预算 45,400）。
# 四档之和 = BUDGET_TOTAL（不再另设更紧的总量门，否则分档余量用不上）。比 test_build_ui
# 的权威硬门（40,960 / 8,192 / 8,192）窄一档：涨过这里就说明这条视图又开始膨胀，先红再议。
# 改这里要同时改 ui.js @view:prompts 头注释、test_plugins_ui 的 PROMPTS_* 与设计 §10.1。
BUDGET_JS = 23_000             # prompts-core.js：W3 实测 22,251；W4 评审修复后 22,830，档位 22,700→23,000
BUDGET_COPILOT_JS = 6_300      # prompts-copilot.js：W3 实测 5,216（× 1.2 定档），余 1,084
BUDGET_CSS = 8_000             # W4 前置步瘦身后实测 6,601，余 1,399（仓库硬门 8,192；W3 实测 6,658）
BUDGET_HTML_JS = 4_200         # W3 定档 3,479；W4 加导入弹窗骨架与页头动作行后实测 4,184，余 16（档位不动）
BUDGET_IO_JS = 4_200           # W4 新增子文件：定档时 3,404（× 1.2 ≈ 4,085 → 4,200）；单请求导入后实测 2,785，余 1,415
BUDGET_TOTAL = 45_700          # = 五档之和（23,000 + 6,300 + 8,000 + 4,200 + 4,200）；W4 评审修复后实测 41,676


def _skeleton() -> str:
    """视图骨架的内层（ui.views/prompts.html 的 <section> 之间）。

    垫片直接用它建节点树，而不是在 JS 里手抄一份 id 清单：骨架增删元素时测试
    跟着变，而不是悄悄对不上（旧垫片的 `pm-f-*` 就是这样既不在骨架里、又被
    getElementById 凭空造出来的）。
    """
    body = VIEW_HTML.read_text(encoding="utf-8").rstrip("\n")
    match = re.match(r"(?s)<section\b[^>]*>(.*)</section>$", body)
    assert match, "ui.views/prompts.html 不再是 <section …>…</section> 形状"
    return match.group(1)


# 假 DOM 垫片：只实现视图真正用到的 API，但**节点是真节点**——innerHTML 赋值会
# 丢弃旧子树、按新 HTML 重建，事件沿 parent 链冒泡。旧的惰性实现（重绘只改
# value、getElementById 对任意 id 现造元素）让「重绘后应清空/应保留」的断言恒真
# （D10 的变异实验 10/11 存活）。
_FAKE_DOM = r"""
const SKELETON = __SKELETON__;
const byId = new Map();
const VOID = {input:1, br:1, img:1, hr:1, meta:1, link:1};

function createNode(tag, attrsText, parent){
  const n = {tag:String(tag).toLowerCase(), children:[], parent:parent||null, _text:'', _html:'',
             attrs:new Map(), __on:{}, value:'', hidden:false, disabled:false,
             tabIndex:0, __selected:false};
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
  n.remove = () => { const p = n.parent; if (p && p.children) { const i = p.children.indexOf(n); if (i >= 0) p.children.splice(i, 1); } n.parent = null; };
  n.addEventListener = (t,f) => { (n.__on[t] = n.__on[t] || []).push(f); };
  n.removeEventListener = (t,f) => { const a=n.__on[t]||[]; const i=a.indexOf(f); if(i>=0) a.splice(i,1); };
  n.focus = () => { global.document.activeElement = n; };  // 焦点断言面（§4.5 缺值跳焦）
  n.closest = sel => { let x=n; while(x){ if(matchesSimple(x,sel)) return x; x=x.parent; } return null; };
  n.matches = sel => matchesSimple(n, sel);
  n.querySelectorAll = sel => selectFrom(descendants(n).slice(1), sel);
  n.querySelector = sel => { const a=n.querySelectorAll(sel); return a.length ? a[0] : null; };
  Object.defineProperty(n,'innerHTML',{ get(){ return n._html; }, set(html){ replaceChildren(n, String(html)); } });
  Object.defineProperty(n,'textContent',{
    get(){ return n._text + n.children.map(c=>c.textContent).join(''); },
    set(v){ for(const c of n.children) unregisterSubtree(c); n.children=[]; n._text=String(v); },
  });
  Object.defineProperty(n,'dataset',{ get(){
    const out={}; n.attrs.forEach((v,k)=>{ if(k.indexOf('data-')===0) out[k.slice(5).replace(/-([a-z])/g,(_m,c)=>c.toUpperCase())]=v; });
    return out; } });
  if(attrsText) parseAttrs(n, attrsText);
  return n;
}

// 实体解码（浏览器行为）：属性值与文本节点里的 &amp; &lt; &gt; &quot; &#39; 要还原成原字符。
// 以前 esc 直通、getAttribute 不解码，于是「在转义后的 HTML 上匹配变量名」这类缺陷
// 测不出：视图把「R&D team」转义成「R&amp;D team」再去匹配，垫片照样让它对得上
// （评审 2026-11-30）。现在 esc 是真转义、读回是真解码，与浏览器同一口径。
const ENTITIES={amp:'&', lt:'<', gt:'>', quot:'"', '#39':"'"};
function decodeEntities(s){ return String(s).replace(/&(amp|lt|gt|quot|#39);/g, (_m, name) => ENTITIES[name]); }

function parseAttrs(n, text){
  const re=/([^\s=\/]+)(?:\s*=\s*"([^"]*)")?/g; let m;
  while((m = re.exec(text))){
    const k=m[1].toLowerCase(), v=(m[2]!==undefined) ? decodeEntities(m[2]) : '';
    n.setAttribute(k, v);
    if(k==='value') n.value=v;
    else if(k==='disabled') n.disabled=true;
    else if(k==='selected') n.__selected=true;
    else if(k==='hidden') n.hidden=true;
    else if(k==='tabindex') n.tabIndex=parseInt(v,10)||0;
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
// 浏览器行为补齐：textarea 的 value 是文本内容；option 没写 value 时 value=文本；
// select 没写 value 时取选中项，没有选中项就取**第一项**（「档案下拉缺空值项会让
// 未触碰的记录立刻被判成有改动」这条判例依赖它）。
function fixValues(root){
  for(const c of root.children) fixValues(c);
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
  for(const c of n.children) out.push.apply(out, descendants(c));
  return out;
}
function matchesSimple(n, sel){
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

// 事件派发：从触发节点沿 parent 链冒泡（视图的编辑器处理器就挂在 #pm-editor 上，
// 所以「点芯片」必须真的经过这条链，直接调处理器函数不算）。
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
global.document = {
  getElementById: id => byId.get(id) || null,
  querySelectorAll: sel => selectFrom(descendants(docRoot), sel),
  createElement: tag => createNode(tag,'',null),
  // askConfirm 用 document.addEventListener('keydown', …) 挂 Esc；收成节点上的监听，
  // 这样 fire(document,'keydown') 能派到（视图侧不用这条）
  __on: {},
  addEventListener: (t,f) => { (global.document.__on[t] = global.document.__on[t] || []).push(f); },
  removeEventListener: (t,f) => { const a=global.document.__on[t]||[]; const i=a.indexOf(f); if(i>=0) a.splice(i,1); },
  activeElement: null,
  // 导出用 document.body.appendChild(a) + a.remove()（真浏览器存在）：垫片给两个真节点，
  // 否则「导出」在测试里会静默走 catch，盖住整条路径
  body: (function(){ const b=createNode('body','',null); b.appendChild=n=>{b.children.push(n);n.parent=b;return n;}; return b; })(),
  head: createNode('head','',null),
};
global.window = { mdpubIcon: ()=>'' };
global.$ = id => byId.get(id) || null;
global.QA = sel => document.querySelectorAll(sel);
// 与真件逐字相同（core.js:1036 `function on2(i,f){$(i).addEventListener('click',f);}`）：
// 以前这里带 `if(n)` 守卫，把「on2 绑了骨架里不存在的 id」吞成了静默跳过——本轮评审
// 第 1 条正是这样在全绿下进库的。垫片必须与真件口径一致，否则它就是一道假门。
global.on2 = (id,f) => { $(id).addEventListener('click', f); };
global.I = ()=>'';
// 与 core.js 的 esc 同一实现（不是直通）：视图里 E()/esc() 的转义要在垫片里真的发生
global.esc = v => String(v==null?'':v).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
global.toast = ()=>{};
global.skelRows = ()=>'';
global.OK='success'; global.WN='warning'; global.ER='error';
global.askConfirm = async ()=>true;
global.state = {settings:{ai:{media:{profiles:{}}}}};
global.loadSettings = async ()=>{};
// 子文件装载器（core 的 __loadScript）：两段产物已经拼在同一个域里，装载没有对象——
// 记下调用次数/自变量，供「进视图只装一次」「装载失败不拖垮库本身」两条用例断言
global.__loadCalls=[];
global.__loadScript = src => { global.__loadCalls.push(src); return Promise.resolve(); };
global.getJSON = async ()=>({items:[]});
global.postJSON = async ()=>({ok:true});
global.VAPI = {};
// 平台级 shell 引用（confirm-settlement 用例直接跑 core.js 里的真 closeOverlays）：
// 这些在真实页面由壳/core 提供，垫片给 no-op，避免「被测函数缺依赖」变成假红。
global.cpClose = ()=>{};
global.ctxHide = ()=>{};
global.jobsPollStop = ()=>{};
global.sparkClose = ()=>{};
global.sparkBox = null;
global.JM = {hidden:true};
global.MC = null;                 // 壳里的 #modal-confirm；confirm-settlement 用例自己接
"""

# 断言脚本共用的小工具（每个用例各起一个 node 进程，所以经 _run 统一前置）。
_JS_HELPERS = r"""
// 一条完整记录（含 versions）：服务端 /api/prompt 的 record 形状
function mkRec(id,title,body,extra){return Object.assign({id:id,kind:'image',title:title,starred:false,tags:[],notes:'',slots:{},params:{},created_at:'2026-11-20T10:00:00',versions:[{v:1,body:body,negative:''}],source:{origin:'manual'},stats:{previewed:0,adopted:0,last_used_at:''}},extra||{});}
function el(id){return document.getElementById(id);}
function type(id,v){el(id).value=v;}   // 用户在某个输入框里键入
// 把宏任务前的微任务全部跑完（让 await 链走到下一个真正的挂起点）
function tick(){return new Promise(r=>setImmediate(r));}
// 点一个真实节点：事件从它沿 parent 链冒泡（视图的委托处理器就在 #pm-editor 上）
function click(node){return fire(node,'click');}
// 记录一次 toast（视图用它报「出列」「保存失败」这类结果）
function toastLog(){
  const seen=[]; global.toast=(m,k)=>seen.push({m:m,k:k}); return seen;
}
"""


def _run(body: str) -> dict:
    """视图产物 + 假 DOM + 断言脚本交 node 执行；失败即红，末行 JSON 为观测值。

    视图产物 = prompts-core.js + prompts-copilot.js + prompts-io.js 三段拼进同一个
    `new Function` 域（真页面里三个子文件是先后装载的经典脚本、共享全局，等价）。
    W4 三拆起 io 段也拼进来：导入 / 导出 / 载入模板三条入口与空态出口都要有行为面
    （评审 2026-11-30 第 4 条：只拼 core+copilot 时 io 段一行都没被测过）。
    """
    node = shutil.which("node")
    if not node:
        pytest.skip("node 不可用——前端行为断言需真实执行（结构与体积门仍随全量跑）")
    view = "\n".join(path.read_text(encoding="utf-8") for path in (VIEW_CORE_JS, VIEW_COPILOT_JS, VIEW_IO_JS))
    script = (
        _FAKE_DOM.replace("__SKELETON__", json.dumps(_skeleton(), ensure_ascii=False))
        + "\nconst api = new Function(" + json.dumps(view)
        + " + '\\nreturn {pk,pe,dty,nw,dl,ld,sv,st,pl,pt,ph,pd,PM,cu,op,sw,rs,un,lv,pmEditClick,pmProfOpts,PM_RS_GUARD_MS,PV,pu,pvRender,pvTake,pvTyped,pg,padr,pmUseClick,psub,applyFromLib,PM_SIZES,PVSZ,tb,prf,"
          "PA,pa,aiGo,aiTake,aiDrop,aiSync,aiClick,aiKey,aiMode,pmPart,pmExport,pmImportOpen,pmImportGo,pmSeed,pmIoFail};')();\n"
        + _JS_HELPERS
        + body
    )
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "probe.cjs"
        path.write_text(script, encoding="utf-8")
        proc = subprocess.run([node, str(path)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"node 行为断言失败:\n{proc.stdout}\n{proc.stderr}"
    tail = proc.stdout.strip().splitlines()[-1]
    return json.loads(tail)


def _mat_gen_skeleton() -> str:
    """`ui.views/material.html` 里 `#gen-panel` 那个 <aside> 的原文。

    外加会与它叠放（同一 grid 列）的抽屉/综合面板两个空壳——只看 hidden 有没有被
    收掉。面板原文自带 hidden：没有交接时它必须还是关着的。
    """
    html = MAT_HTML.read_text(encoding="utf-8")
    match = re.search(r'<aside class="drawer" id="gen-panel".*?</aside>', html, re.S)
    assert match, "ui.views/material.html 里找不到 #gen-panel"
    return (
        match.group(0)
        + '<aside class="drawer" id="mat-drawer"></aside>'
        + '<aside class="drawer" id="syn-panel"></aside>'
    )


# 素材库路由入口会调的同段函数（数据面载入 / 列表与栏位重绘 / ?m= 深链开抽屉）：
# 这里只测「入口 → 生成族」这一段交接，它们给 no-op；matPart 由用例接成记录器
_MAT_STUBS = r"""
['loadSettings','loadMaterials','loadColls','loadTags','fillMatType','renderCollRail','renderMaterials','openMatDrawer']
  .forEach(k=>{global[k]=async()=>{};});
global.matPart=()=>Promise.resolve();
"""


def _run_material(body: str) -> dict:
    """素材库侧的真产物 + 假 DOM：路由入口段（material-core）+ 生成族（material-media）。

    与 `_run_core` 同纪律：从构建产物按起止锚原样切出被测代码（产物是压缩的，没有
    行号可用），锚失配即 fail。两段放进同一个 `new Function` 域——真页面里两个子文件
    都是经典脚本、共享全局，`enter` 里对 `gFromLib` 的调用正是靠这一层才成立。
    """
    node = shutil.which("node")
    if not node:
        pytest.skip("node 不可用——前端行为断言需真实执行（结构与体积门仍随全量跑）")
    core = MAT_CORE_JS.read_text(encoding="utf-8")
    a = core.index("VAPI.material={enter:async function(route){")
    end_marker = "},repaint:renderMaterials};"
    enter_src = core[a:core.index(end_marker, a) + len(end_marker)]
    media = MAT_MEDIA_JS.read_text(encoding="utf-8")
    g = media.index("var gAb=null,gN=0;")
    gen_src = media[g:media.index("function selSync(){", g)]
    script = (
        _FAKE_DOM.replace("__SKELETON__", json.dumps(_mat_gen_skeleton(), ensure_ascii=False))
        + _MAT_STUBS
        + "\nconst api = new Function(" + json.dumps(gen_src + "\n" + enter_src)
        + " + '\\nreturn {gFromLib,gToLib,gGo,gAdopt,gPaint,enter:VAPI.material.enter,"
          "arm:function(){gAb=new AbortController();},gen:function(){return {n:gN,ab:gAb};}};')();\n"
        + _JS_HELPERS
        + body
    )
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "probe.cjs"
        path.write_text(script, encoding="utf-8")
        proc = subprocess.run([node, str(path)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"node 行为断言失败:\n{proc.stdout}\n{proc.stderr}"
    tail = proc.stdout.strip().splitlines()[-1]
    return json.loads(tail)


# 抽屉渲染函数依赖的同段/跨段工具（徽标/血统链/相关素材/标签建议盒）：这里只看
# 「来源行」那一行 HTML，其余给空串
_DRAWER_STUBS = r"""
global.state={mdrawer:'m1',mdrawerData:null};
global.DD=[]; global.MTY={image:'图片'}; global.Z='</span>';
global.licBadge=()=>'徽标'; global.lineageHtml=()=>'链'; global.matRelatedHtml=()=>'';
global.tsugBox=()=>'';
"""


def _run_drawer(body: str) -> dict:
    """素材详情抽屉的 `paintMatDrawer`（material-drawer 产物按锚切出）+ 假 DOM。"""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 不可用——前端行为断言需真实执行（结构与体积门仍随全量跑）")
    drawer = MAT_DRAWER_JS.read_text(encoding="utf-8")
    a = drawer.index("function paintMatDrawer(d){")
    paint_src = drawer[a:drawer.index("\n}\n", a) + len("\n}\n")]
    script = (
        _FAKE_DOM.replace(
            "__SKELETON__",
            json.dumps('<h3 id="mat-drawer-title"></h3><div id="mat-drawer-body"></div>'),
        )
        + _DRAWER_STUBS
        + "\nconst api = new Function(" + json.dumps(paint_src)
        + " + '\\nreturn {paint:paintMatDrawer};')();\n"
        + _JS_HELPERS
        + body
    )
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "probe.cjs"
        path.write_text(script, encoding="utf-8")
        proc = subprocess.run([node, str(path)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"node 行为断言失败:\n{proc.stdout}\n{proc.stderr}"
    tail = proc.stdout.strip().splitlines()[-1]
    return json.loads(tail)


def _run_core(body: str) -> dict:
    """同 `_run`，但被执行的代码是**构建产物 core.js 里的真函数**（askConfirm /
    closeOverlays），而不是视图脚本。

    平台级行为（确认框收口）复刻一份实现来测等于没测：这里把 core.js 里
    `_confirmAbort`/`askConfirm` 段与 `OVERLAY_DLGS`/`closeOverlays` 段原样切出来，
    放进同一个垫片里跑。切段用起止锚（产物是压缩的，没有行号可用）；锚失配即
    fail，避免「切错了还绿」。
    """
    node = shutil.which("node")
    if not node:
        pytest.skip("node 不可用——前端行为断言需真实执行（结构与体积门仍随全量跑）")
    core = CORE_JS.read_text(encoding="utf-8")
    start = core.index("var _confirmAbort=null;")
    end = core.index("function detailTitle(path){")
    confirm_src = core[start:end]
    # 收口用到的 closeDlg（真身也在 core）一并切出来：它只置 hidden 并还焦，
    # 正是「只隐藏不结算」的那一半行为，换成桩就把被测语义换掉了。
    d_start = core.index("function closeDlg(id){")
    d_end = core.index("// Esc 兜底登记表")
    dlg_src = core[d_start:d_end]
    o_start = core.index("var OVERLAY_DLGS=[")
    o_end = core.index("function viewRepaint(view){")
    overlay_src = core[o_start:o_end]
    script = (
        _FAKE_DOM.replace("__SKELETON__", json.dumps(_skeleton(), ensure_ascii=False))
        + "\n" + dlg_src + "\n" + confirm_src + "\n" + overlay_src + "\n"
        + r"""
// 壳里 #modal / #modal-confirm / #modal-cancel 与两行文案节点由用例自建：垫片只按 id
// 索引节点，不会凭空造；这里给一个「造节点并挂到文档根 + 登记 id」的小工具。
function shellEl(id){
  let node = document.getElementById(id);
  if(!node){ node = document.createElement('div'); node.setAttribute('id', id); docRoot.children.push(node); node.parent = docRoot; }
  return node;
}
"""
        + body
    )
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "probe_core.cjs"
        path.write_text(script, encoding="utf-8")
        proc = subprocess.run([node, str(path)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"node 平台行为断言失败:\n{proc.stdout}\n{proc.stderr}"
    tail = proc.stdout.strip().splitlines()[-1]
    return json.loads(tail)


def test_prompts_budget_is_asserted_not_just_commented() -> None:
    """D11：四件产物的分项预算与四档之和的总量口径都要有**真断言**（以前只有注释）。

    这四条以前只存在于注释里：`ui.js` 写「目标 14,400」而实测已 15,037（超 637B），
    `test_plugins_ui.TOTAL_MAX` 的注释写着 14,772/20,542 而实测是 14,724/20,494。
    现在按实测定档（见文件头的 BUDGET_*；W2 使用面板批为 22,700/6,000/3,000，W3 两拆
    后为 core 22,700 / copilot 6,300 / css 8,000 / html.js 4,200），任何一件涨过它就红。
    """
    sizes = {
        "prompts-core.js": VIEW_CORE_JS.stat().st_size,
        "prompts-copilot.js": VIEW_COPILOT_JS.stat().st_size,
        "prompts-io.js": VIEW_IO_JS.stat().st_size,
        "prompts.css": VIEW_CSS.stat().st_size,
        "prompts.html.js": VIEW_HTML_JS.stat().st_size,
    }
    assert sizes["prompts-core.js"] <= BUDGET_JS, \
        f"prompts-core.js {sizes['prompts-core.js']}B > {BUDGET_JS}B"
    assert sizes["prompts-copilot.js"] <= BUDGET_COPILOT_JS, \
        f"prompts-copilot.js {sizes['prompts-copilot.js']}B > {BUDGET_COPILOT_JS}B"
    assert sizes["prompts.css"] <= BUDGET_CSS, f"prompts.css {sizes['prompts.css']}B > {BUDGET_CSS}B"
    assert sizes["prompts.html.js"] <= BUDGET_HTML_JS, \
        f"prompts.html.js {sizes['prompts.html.js']}B > {BUDGET_HTML_JS}B"
    assert sizes["prompts-io.js"] <= BUDGET_IO_JS, \
        f"prompts-io.js {sizes['prompts-io.js']}B > {BUDGET_IO_JS}B"
    total = sum(sizes.values())
    assert total <= BUDGET_TOTAL, f"五件合计 {total}B > {BUDGET_TOTAL}B（= 五档之和）"
    # 断言消费的是磁盘字节而不是自报值：四份产物都在，且头注释写的是同一档预算
    assert all(size > 0 for size in sizes.values())
    # W3 两拆的物理证据：单文件 prompts.js 已退役（build 清陈旧——防旧产物被误引，
    # 那 21,868B 的旧文件里没有 AI 起草面板）
    assert not (VIEW_CORE_JS.parent / "prompts.js").exists(), "两拆后单文件 prompts.js 应已退役"
    source = (MS / "musespiral" / "studio" / "ui.js").read_text(encoding="utf-8")
    assert f"// 体积：预算 {BUDGET_JS:,}" in source, \
        "ui.js 的 @view:prompts 头注释要写明同一档预算（两份数字不许各写各的）"
    assert f"prompts-copilot.js 预算 {BUDGET_COPILOT_JS:,}" in source
    assert f"prompts-io.js 预算 {BUDGET_IO_JS:,}" in source
    assert "// 体积：目标 14,400" not in source, "旧注释（目标 14,400）已被实测超 637B，不得留着"
    # 设计正典与代码同档（评审 D11 遗留：设计 §10.1 曾停在与代码不一致的 14,400）。
    # 设计文档是 monorepo 资产，独立仓检出里缺席 → skip 这一段（同仓既有惯例），
    # 其余断言（读的都是模块内产物）照常执行。
    if DESIGN_DOC.is_file():
        design = DESIGN_DOC.read_text(encoding="utf-8")
        assert f"≤ {BUDGET_JS:,}" in design, "设计 §10.1 的 prompts-core.js 预算要与这条断言同档"
        assert f"≤ {BUDGET_COPILOT_JS:,}" in design, "设计 §10.1 的 prompts-copilot.js 预算要与这条断言同档"
        assert f"≤ {BUDGET_CSS:,}" in design and f"≤ {BUDGET_HTML_JS:,}" in design
        assert f"≤ {BUDGET_IO_JS:,}" in design


def test_dty_does_not_misjudge_list_projection() -> None:
    """列表投影（无 versions）不得被判成「有未保存改动」。

    判例：旧实现 `pk()` 返回 PM.items 里的投影，`dty()` 拿它比当前版得到
    `{v:0,body:''}`，于是任何已有记录首次 input 就亮「未保存」，点别的记录
    必弹「放弃未保存的更改」。
    """
    out = _run(r"""
const proj = {id:'a', title:'T', starred:false, tags:[], stats:{}, version:1, excerpt:'x'};
console.log(JSON.stringify({
  projection: api.dty(proj),
  nul: api.dty(null),
  emptyObj: api.dty({}),
}));
""")
    assert out["projection"] is False, "无 versions 的投影不得被判成有改动"
    assert out["nul"] is False
    assert out["emptyObj"] is False


def test_pk_returns_full_record_not_projection() -> None:
    """`pk()` 必须给完整记录（含 versions）——编辑器与脏检查都读它。"""
    out = _run(r"""
const full = {id:'a', title:'T', tags:[], notes:'', slots:{}, params:{size:'1:1'},
  versions:[{v:1, body:'B', negative:''}], source:{origin:'manual'}, stats:{}};
api.PM.sel = 'a';
api.PM.rec = full;
api.PM.items = [{id:'a', title:'T', excerpt:'x'}];   // 列表投影（无 versions）
const got = api.pk();
console.log(JSON.stringify({
  hasVersions: !!(got && got.versions),
  versionCount: got && got.versions ? got.versions.length : 0,
  hasParams: !!(got && got.params),
}));
""")
    assert out["hasVersions"] is True, "pk() 应优先返回完整记录"
    assert out["versionCount"] == 1
    assert out["hasParams"] is True


def test_delete_entry_exists_and_confirms() -> None:
    """删除入口存在（设计 §6.1 + 裁决 D6），且走 askConfirm 二次确认。"""
    out = _run(r"""
const full = {id:'del-1', title:'T', tags:[], notes:'', slots:{}, params:{},
  versions:[{v:1, body:'B', negative:''}], source:{origin:'manual'}, stats:{}};
api.PM.sel = 'del-1'; api.PM.rec = full;
let confirmed = 0, deleted = null;
global.askConfirm = async () => { confirmed++; return true; };
global.postJSON = async (p, b) => { deleted = {path:p, body:b}; return {ok:true}; };
(async () => {
  await api.dl();
  console.log(JSON.stringify({isFn: typeof api.dl === 'function', confirmed, deleted}));
})();
""")
    assert out["isFn"] is True
    assert out["confirmed"] == 1, "删除前必须弹一次确认"
    assert out["deleted"]["path"] == "/api/action/prompt_delete"
    assert out["deleted"]["body"]["confirm"] is True
    assert out["deleted"]["body"]["id"] == "del-1"


def test_ld_keeps_unsaved_edits() -> None:
    """有未保存改动时 `ld()` 不重绘编辑器（搜索/筛选/星标都会走它）。

    「保留」的判据是**重绘后输入框还在、值还是用户的**：垫片现在会在重绘时真的
    重建节点，所以这张表单若被 pe() 重画过，两个 id 都会换成新节点、值回到服务端
    （草稿态则是整块变成「未选中」）。旧测试靠「复用同 id 元素、重绘不重置 value」
    恒真（D10）。
    """
    out = _run(r"""
api.PM.draft = true; api.PM.sel = ''; api.PM.rec = null;
api.pe(api.pk(), true);                            // 草稿表单（真节点）
type('pm-f-title','用户改的标题'); type('pm-f-body','用户正在写');
const titleNode = el('pm-f-title'), bodyNode = el('pm-f-body');
global.getJSON = async () => ({items:[{id:'a',title:'T',excerpt:'x'}]});
(async () => {
  await api.ld();
  console.log(JSON.stringify({
    draft: api.PM.draft,
    sameNodes: el('pm-f-title') === titleNode && el('pm-f-body') === bodyNode,  // 没被重画
    body: el('pm-f-body').value,
    title: el('pm-f-title').value,
    sel: api.PM.sel,
  }));
})();
""")
    assert out["draft"] is True and out["sel"] == ""
    assert out["sameNodes"] is True, "有草稿时 ld() 不得重绘编辑器（节点换了就是重画过）"
    assert out["body"] == "用户正在写", "用户输入不得被服务端内容覆盖"
    assert out["title"] == "用户改的标题"


def test_save_refreshes_record_after_persist() -> None:
    """保存成功后 PM.rec 必须失效重取——否则界面停在旧版本。

    判例：`sv()` 只置 `PM.draft=false` 就 `ld()`，而 `PM.rec` 还是存前旧快照，
    `ld()` 判 `editing=true` 提前返回 → toast 说「已保存为 v2」，但「未保存」仍亮、
    版本页仍显示 v1。
    """
    out = _run(r"""
const v1 = {v:1, body:'old', negative:''};
const rec = mkRec('p1','T','old',{params:{size:'1:1'},versions:[v1]});
const v2 = {v:2, body:'new', negative:''};
api.PM.sel = 'p1'; api.PM.rec = rec; api.pe(rec);   // 真实记录表单（真节点）
api.PM.items = [{id:'p1', title:'T', excerpt:'old', version:1, slots:[]}];
type('pm-f-body','new');
global.postJSON = async () => ({ok:true, id:'p1', version:2});
global.getJSON = async (path) => path.indexOf('/api/prompt?') === 0
  ? {record: {...rec, versions:[v1, v2], active:2}}
  : {items:[{id:'p1', title:'T', excerpt:'new', version:2, slots:[]}]};
(async () => {
  await api.sv();
  const r = api.PM.rec;
  console.log(JSON.stringify({
    versionsAfterSave: r && r.versions ? r.versions.length : 0,
    draftCleared: api.PM.draft === false,
    bodyShown: el('pm-f-body').value,
  }));
})();
""")
    assert out["versionsAfterSave"] == 2, "保存后 PM.rec 应重取到 v2（旧快照会让版本页停住）"
    assert out["draftCleared"] is True
    assert out["bodyShown"] == "new", "重取后的表单应显示刚保存的正文"


def test_size_chip_click_marks_dirty() -> None:
    """点画幅芯片：走真实点击（冒泡到 #pm-editor 的委托处理器），断言隐藏域写入、
    芯片 aria-pressed 切换、脏标记与保存键由禁用变可用（D10 重写）。

    旧测试只改隐藏域再直调 dty()——既不经过处理器也不调 prMark，处理器整段删掉
    也照样绿。
    """
    out = _run(r"""
const rec = mkRec('p1','T','B',{params:{size:'1:1'}});
api.PM.sel = 'p1'; api.PM.rec = rec; api.pe(rec);
type('pm-f-title','T'); type('pm-f-body','B');
type('pm-f-neg',''); type('pm-f-tags',''); type('pm-f-notes',''); type('pm-f-prof','');
const before = {dirty: el('pm-f-dirty').hidden, save: el('pm-f-save').disabled,
                pressed: QA('#pm-ebody [data-pmsize]').map(x=>x.getAttribute('aria-pressed'))};
const chip169 = QA('#pm-ebody [data-pmsize]')[1];        // 16:9（顺序 1:1 / 16:9 / 9:16）
click(chip169);
const after = {dirty: el('pm-f-dirty').hidden, save: el('pm-f-save').disabled,
               pressed: QA('#pm-ebody [data-pmsize]').map(x=>x.getAttribute('aria-pressed'))};
click(QA('#pm-ebody [data-pmsize]')[0]);                  // 点回 1:1：恢复干净
console.log(JSON.stringify({
  before, after, hiddenSize: el('pm-f-size').value,
  backDirty: el('pm-f-dirty').hidden, backSave: el('pm-f-save').disabled,
  backPressed: QA('#pm-ebody [data-pmsize]').map(x=>x.getAttribute('aria-pressed')),
}));
""")
    assert out["before"] == {"dirty": True, "save": True, "pressed": ["true", "false", "false"]}, \
        "前提：未改动时「未保存」隐藏、保存键禁用、当前画幅高亮"
    assert out["after"] == {"dirty": False, "save": False, "pressed": ["false", "true", "false"]}, \
        "点 16:9 后：未保存亮起、保存键可用、高亮切到 16:9"
    assert out["hiddenSize"] == "1:1", "隐藏域里记的是最后一次点过的画幅（点回 1:1）"
    assert out["backDirty"] is True and out["backSave"] is True, "点回原值时脏标记与保存键都要复位"
    assert out["backPressed"] == ["true", "false", "false"]


def test_list_row_uses_projection_version_and_slots() -> None:
    """列表行取投影的 version/slots——对投影调 cu() 会显示 v0 且芯片不渲染。"""
    out = _run(r"""
api.PM.loaded = true;
api.PM.items = [
  {id:'p1', title:'T1', excerpt:'a {{主题}}', version:3, slots:['主题','风格'], starred:false},
  {id:'p2', title:'T2', excerpt:'b', version:0, slots:[], starred:true},
];
api.pl();
const html = el('pm-list').innerHTML;
console.log(JSON.stringify({
  hasV3: html.indexOf('v3') >= 0,
  noV0ForFirst: html.indexOf('v0') < 0 || html.indexOf('v0') > html.indexOf('v3'),
  slotChips: (html.match(/pm-slot/g) || []).length,
}));
""")
    assert out["hasV3"] is True, "列表行应显示记录的真实版本号"
    assert out["slotChips"] == 2, "投影里的变量名应渲染成芯片"


# ── 编辑器各零件的真门（D10 ④：评审列的变异点逐个覆盖）─────────────────


def test_profile_select_always_offers_empty_option() -> None:
    """档案下拉恒有空值项：没有它，浏览器默认选中第一个档案 → 未触碰的记录立刻被
    判成「有改动」，一保存还把用户没选过的 profile 写进去（变异点：删掉空选项）。"""
    out = _run(r"""
global.state={settings:{ai:{media:{profiles:{siliconflow:{model:'某模型'},local:{}}}}}};
const A = mkRec('a','A','body',{params:{}});
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
const opts=[].slice.call(el('pm-f-prof').children).map(o=>o.getAttribute('value'));
const dirty=api.dty(api.pk());
const withUnknown=api.pmProfOpts('已删档案');
console.log(JSON.stringify({opts, selected:el('pm-f-prof').value, dirty,
  unknownFirst:withUnknown.indexOf('value="已删档案"')>=0}));
""")
    assert out["opts"] == ["", "siliconflow", "local"]
    assert out["selected"] == "", "记录没写 profile 时下拉必须停在空值项"
    assert out["dirty"] is False, "未触碰的记录不得被判成有改动"
    assert out["unknownFirst"] is True, "记录里的档案名不在下拉里时要补进选项（否则会被静默清掉）"


def test_pe_null_hides_tabs_and_clears_both_panels() -> None:
    """pe(null)：未选中态必须隐藏页签并清空版本/用法两个面板（变异点：不清页签会让
    上一条的「恢复」键留在空表单下面）。"""
    out = _run(r"""
const A = mkRec('a','A','A v2',{versions:[{v:1,body:'A v1',negative:''},{v:2,body:'A v2',negative:''}]});
api.PM.sel='a'; api.PM.rec=A; api.pe(A); api.pd();
const before={tabs:el('pm-tabs').hidden, ver:el('pm-tp-ver').innerHTML.length>0,
              kind:el('pm-kind').hidden};
api.pe(null);
console.log(JSON.stringify({before, tabs:el('pm-tabs').hidden, ver:el('pm-tp-ver').innerHTML,
  use:el('pm-tp-use').innerHTML, kind:el('pm-kind').hidden,
  none:el('pm-ebody').innerHTML.indexOf('pm-none')>=0, rec:api.PM.rec}));
""")
    assert out["before"] == {"tabs": False, "ver": True, "kind": False}
    assert out == {"before": {"tabs": False, "ver": True, "kind": False}, "tabs": True,
                   "ver": "", "use": "", "kind": True, "none": True, "rec": None}


def test_tab_keys_set_tabindex_and_roving_focus() -> None:
    """页签是 roving tabindex：选中项 tabIndex=0、另一项 -1；左右方向键切换，别的键
    不动（变异点：去掉 tabindex 会让读屏/键盘用户停在两个都可聚焦的页签上）。"""
    out = _run(r"""
const A = mkRec('a','A','A v2',{versions:[{v:1,body:'A v1',negative:''},{v:2,body:'A v2',negative:''}]});
api.PM.sel='a'; api.PM.rec=A; api.pe(A); api.PM.tab='ver'; api.pd();
const first={ver:el('pm-tb-ver').tabIndex, use:el('pm-tb-use').tabIndex,
             selected:el('pm-tb-ver').getAttribute('aria-selected')};
fire(el('pm-tabs'),'keydown',{key:'ArrowRight'});
const after={tab:api.PM.tab, ver:el('pm-tb-ver').tabIndex, use:el('pm-tb-use').tabIndex,
             verSel:el('pm-tb-ver').getAttribute('aria-selected'),
             useSel:el('pm-tb-use').getAttribute('aria-selected'),
             verPanel:el('pm-tp-ver').hidden, usePanel:el('pm-tp-use').hidden};
fire(el('pm-tabs'),'keydown',{key:'Enter'});        // 非方向键：不得切换
console.log(JSON.stringify({first, after, tabAfterEnter:api.PM.tab}));
""")
    assert out["first"] == {"ver": 0, "use": -1, "selected": "true"}
    assert out["after"] == {"tab": "use", "ver": -1, "use": 0, "verSel": "false", "useSel": "true",
                            "verPanel": True, "usePanel": False}
    assert out["tabAfterEnter"] == "use", "非方向键不得切换页签"


def test_save_and_restore_report_evicted_version() -> None:
    """出列提示：服务端回报 evicted 时 toast 要带「vN 已出列」（变异点：吞掉提示让
    用户以为历史还在）。保存与恢复两条路径各一次。"""
    out = _run(r"""
const seen=toastLog();
const A=mkRec('a','A','A body');
global.postJSON=async(p,b)=>({ok:true,id:'a',version:51,evicted:1});
global.getJSON=async p=>p.indexOf('/api/prompt?')===0?{record:A}:{items:[{id:'a',title:'A',excerpt:'',version:51,slots:[]}]};
(async () => {
  api.PM.sel='a'; api.PM.rec=A; api.pe(A); type('pm-f-body','A 改');
  await api.sv();
  const saveMsg=seen[seen.length-1];
  global.postJSON=async()=>({ok:true,version:52,evicted:2});
  await api.rs(1);
  console.log(JSON.stringify({saveMsg, restoreMsg:seen[seen.length-1]}));
})();
""")
    assert out["saveMsg"]["m"] == "已保存为 v51（v1 已出列）"
    assert out["restoreMsg"]["m"] == "已恢复到 v52（v2 已出列）"


def test_save_always_sends_params_so_they_can_be_cleared() -> None:
    """params 必须总是显式发（含空对象）：服务层把「省略 params」当沿用当前版，
    不发就没法清空画幅/档案（变异点：去掉 payload.params 后清空动作静默失效）。

    断言落在**请求体**上（发给服务端的载荷），并在同一次调用里用磁盘/服务端口径
    对照：清空后服务端收到的 params 是空对象 —— 不依赖任何「自报值」。
    """
    out = _run(r"""
const seen=[];
global.postJSON=async(p,b)=>{seen.push(b);return {ok:true,id:'a',version:2};};
const rec=mkRec('a','A','A body',{params:{size:'16:9',profile:'siliconflow'}});
global.getJSON=async p=>p.indexOf('/api/prompt?')===0?{record:rec}
  :{items:[{id:'a',title:'A',excerpt:'',version:2,slots:[]}]};
(async () => {
  await api.op('a');                    // 载入完整记录（下拉里有档案项）
  type('pm-f-body','A 改');
  await api.sv();                       // 原样提交：params 带记录当前的 16:9 + 档案
  await api.op('a');                    // 重新载回
  type('pm-f-body','A 再改');
  el('pm-f-size').value=''; el('pm-f-prof').value='';
  await api.sv();                       // 清空画幅与档案：params 必须是空对象而不是缺席
  console.log(JSON.stringify({withValues:seen[0].params, cleared:seen[1].params,
    hasKey:Object.prototype.hasOwnProperty.call(seen[1],'params')}));
})();
""")
    assert out["withValues"] == {"size": "16:9", "profile": "siliconflow"}
    assert out["cleared"] == {} and out["hasKey"] is True, "清空后要发空对象（省略 = 沿用，就清不掉）"


# ── 编辑器状态机（D1–D6）────────────────────────────────────────────
# 下列断言尽量落在**状态**（PM.sel/rec/draft）与**重绘出的 HTML** 上，而不是输入框的
# value：旧垫片重绘不重置 value，拿 value 断言「重绘后变回服务端内容」是空门（D10）。


def test_nw_asks_before_clearing_dirty_record() -> None:
    """D1：有未保存改动时点「新建」必须先问；拒绝则原样保留，同意才清空成草稿。"""
    out = _run(r"""
const A = mkRec('a','A','A body');
api.PM.sel='a'; api.PM.rec=A; api.pe(A); type('pm-f-title','改过的标题');
let asks=0; global.askConfirm=async()=>{asks++;return false;};
(async () => {
  await api.nw();                                   // 拒绝「放弃更改」
  const html=el('pm-ebody').innerHTML;
  const kept={asks, sel:api.PM.sel, draft:api.PM.draft, title:el('pm-f-title').value, del:html.indexOf('pm-f-del')>=0};
  global.askConfirm=async()=>{asks++;return true;};
  await api.nw();                                   // 同意丢弃
  const h2=el('pm-ebody').innerHTML;
  console.log(JSON.stringify({kept, asks, sel:api.PM.sel, draft:api.PM.draft,
    blank:/id="pm-f-title"[^>]*value=""/.test(h2), save:h2.indexOf('新建提示词')>=0,
    noDel:h2.indexOf('pm-f-del')<0, cancel:h2.indexOf('>取消</button>')>=0}));
})();
""")
    assert out["kept"] == {"asks": 1, "sel": "a", "draft": False, "title": "改过的标题", "del": True}, \
        "拒绝确认时必须留在原记录上，输入一字不动"
    assert out["asks"] == 2, "同意那次也要经过同一道确认"
    assert out["sel"] == "" and out["draft"] is True, "同意后才进入草稿态"
    assert out["blank"] and out["save"] and out["cancel"], "草稿表单：标题为空、键文「新建提示词」「取消」"
    assert out["noDel"] is True, "草稿不该有删除键"


def test_nw_asks_before_replacing_draft() -> None:
    """D1：已有草稿时再点「新建」也要问；拒绝则草稿原样保留。"""
    out = _run(r"""
let asks=0; global.askConfirm=async()=>{asks++;return false;};
(async () => {
  await api.nw();                                   // 没有草稿也没有改动：不问，直接开草稿
  const first=asks;
  await api.nw();                                   // 空草稿上再点「新建」：必须问
  type('pm-f-title','第一份草稿');
  await api.nw();                                   // 填过字的草稿上再点「新建」：同样要问
  console.log(JSON.stringify({first, asks, draft:api.PM.draft, sel:api.PM.sel, title:el('pm-f-title').value}));
})();
""")
    assert out["first"] == 0, "空编辑器上点「新建」不该多问一句"
    assert out["asks"] == 2, "已有草稿时点「新建」必须问一次（空草稿也要问、填过字的也要问）"
    assert out["draft"] is True and out["sel"] == ""
    assert out["title"] == "第一份草稿", "拒绝后草稿内容不能丢"


def test_blank_draft_still_asks_before_switching_record() -> None:
    """「有草稿就要问」不以草稿是否填过字为前提：空草稿上点新建/切记录同样要问。"""
    out = _run(r"""
let askN=0, answered=true;
global.askConfirm=async()=>{askN++;return answered;};
global.getJSON=async()=>({record:mkRec('b','B','B body')});
(async () => {
  await api.nw();                      // 开一张空草稿（不问）
  const opened=askN;
  answered=false;
  await api.sw('b');                   // 空草稿上切记录：必须问；拒绝则仍是草稿
  const afterSw={askN, draft:api.PM.draft, sel:api.PM.sel};
  await api.nw();                      // 空草稿上再点新建：必须问
  console.log(JSON.stringify({opened, afterSw, finalAsks:askN, draft:api.PM.draft}));
})();
""")
    assert out["opened"] == 0
    assert out["afterSw"] == {"askN": 1, "draft": True, "sel": ""}
    assert out["finalAsks"] == 2 and out["draft"] is True


def test_cancel_discards_draft_and_later_switch_does_not_ask() -> None:
    """D2：草稿态点「取消」=真的丢弃（draft/rec/sel 复位、重绘为未选中、页签清空），
    之后点记录不再对空表单弹「放弃更改」。"""
    out = _run(r"""
const A = mkRec('a','A','A body');
let askN=0, answered=true;
global.askConfirm=async()=>{askN++;return answered;};
global.getJSON=async p=>p.indexOf('/api/prompt?')===0?{record:A}:{items:[{id:'a',title:'A',excerpt:'A body',version:1,slots:[]}]};
(async () => {
  await api.nw(); type('pm-f-title','草稿'); type('pm-f-body','草稿正文');
  click(el('pm-f-reset'));                          // 点「取消」（真实按钮，冒泡到 #pm-editor）
  const after={draft:api.PM.draft, rec:api.PM.rec, sel:api.PM.sel,
    none:el('pm-ebody').innerHTML.indexOf('pm-none')>=0, tabsHidden:el('pm-tabs').hidden};
  answered=false;                                   // 之后的确认一律拒绝
  await api.sw('a');                                // 再点一条记录：不该再问
  console.log(JSON.stringify({after, askN, sel:api.PM.sel, rec:api.PM.rec&&api.PM.rec.id,
    aShown:el('pm-ebody').innerHTML.indexOf('A body')>=0}));
})();
""")
    assert out["after"] == {"draft": False, "rec": None, "sel": "", "none": True, "tabsHidden": True}, \
        "取消后必须回到未选中态，而不是把草稿对象再画一遍"
    assert out["askN"] == 0, "草稿已丢弃，之后切记录不该再弹「放弃更改」"
    assert out["sel"] == "a" and out["rec"] == "a" and out["aShown"] is True


def test_reset_on_record_rerenders_from_record() -> None:
    """「放弃更改」在记录态的行为不变：从完整记录重绘（丢掉输入）。

    断言必须是「**节点被换掉** + 新节点 value 回到记录值」，不能只看 innerHTML 里的
    `value="A"` 属性：用户的输入只改节点的 value 属性、不改 HTML 串，所以「重绘」与
    「没重绘」两种情况下正则都成立（变异体 M24c 只删 `else if(pk())pe(pk());` 时，
    这正是它存活的原因）。节点引用是身份断言——重绘必然重建子树，不重绘引用不变。
    """
    out = _run(r"""
const A = mkRec('a','A','A body');
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
const beforeNode = el('pm-f-title');
type('pm-f-title','改过的标题');
const typed = el('pm-f-title');
click(el('pm-f-reset'));
const afterNode = el('pm-f-title');
console.log(JSON.stringify({sel:api.PM.sel, rec:api.PM.rec&&api.PM.rec.id, draft:api.PM.draft,
  typingSameNode:typed===beforeNode, rebuilt:afterNode!==beforeNode,
  value:afterNode.value, htmlRestored:/id="pm-f-title"[^>]*value="A"/.test(el('pm-ebody').innerHTML)}));
""")
    assert out["typingSameNode"] is True, "键入不该换节点（否则下面的 rebuilt 恒真）"
    assert out["rebuilt"] is True, "点「放弃更改」必须重绘表单：节点对象要被换掉"
    assert out["value"] == "A", "新节点的 value 必须回到记录里的值（丢掉用户输入）"
    assert out["htmlRestored"] is True, "落盘的记录值也要在 HTML 里（读回即记录值）"
    assert out == {"sel": "a", "rec": "a", "draft": False, "typingSameNode": True,
                   "rebuilt": True, "value": "A", "htmlRestored": True}


def test_op_discards_out_of_order_detail_response() -> None:
    """D3：先点 A 再点 B，B 的详情先到、A 的后到——A 是过期响应，必须丢弃。
    否则编辑器显示 A 而列表高亮 B，pk() 指向的就不是正在显示的那条。"""
    out = _run(r"""
const A = mkRec('a','A','A body'), B = mkRec('b','B','B body'); let pend={};
global.getJSON=p=>new Promise(r=>{pend[p.split('id=')[1]]=r;});
(async () => {
  const pa=api.op('a'), pb=api.op('b');
  pend.b({record:B}); await pb;
  pend.a({record:A}); await pa;
  const got=api.pk(), html=el('pm-ebody').innerHTML;
  console.log(JSON.stringify({sel:api.PM.sel, rec:api.PM.rec&&api.PM.rec.id, pk:got&&got.id,
    bShown:html.indexOf('B body')>=0, aShown:html.indexOf('A body')>=0}));
})();
""")
    assert out == {"sel": "b", "rec": "b", "pk": "b", "bShown": True, "aShown": False}


def test_stale_detail_response_after_discarded_draft_is_dropped() -> None:
    """D3×D6：详情在途时点「新建」再点「取消」——草稿标志已经落下，这条过期响应仍须
    丢弃（靠的是新建时推进代际，而不是只看 draft 标志）。"""
    out = _run(r"""
const A = mkRec('a','A','A body'); let res;
global.askConfirm=async()=>true;
global.getJSON=()=>new Promise(r=>{res=r;});
(async () => {
  const p=api.op('a');
  await api.nw();
  click(el('pm-f-reset'));
  res({record:A}); await p;
  console.log(JSON.stringify({sel:api.PM.sel, rec:api.PM.rec, draft:api.PM.draft,
    none:el('pm-ebody').innerHTML.indexOf('pm-none')>=0}));
})();
""")
    assert out == {"sel": "", "rec": None, "draft": False, "none": True}


def test_op_failure_returns_to_unselected() -> None:
    """D3 同根：详情读取失败后不能留下「sel 指向 B、表单还是 A」的不一致态。"""
    out = _run(r"""
const A = mkRec('a','A','A body'); const toasts=[];
global.getJSON=async p=>{if(p.indexOf('id=b')>0)throw new Error('boom');return {record:A};};
global.toast=(m,k)=>toasts.push(m);
(async () => {
  await api.op('a');
  await api.op('b');
  console.log(JSON.stringify({sel:api.PM.sel, rec:api.PM.rec, pk:api.pk(),
    none:el('pm-ebody').innerHTML.indexOf('pm-none')>=0, toast:toasts[toasts.length-1]}));
})();
""")
    assert out == {"sel": "", "rec": None, "pk": None, "none": True, "toast": "读取失败：boom"}


def test_new_draft_resets_tabs_and_restore_sends_nothing() -> None:
    """D4：停在多版本记录上点「新建」，页签区隐藏并清空；草稿态的「恢复」不再发空 id。"""
    out = _run(r"""
const A = mkRec('a','A','A v2',{versions:[{v:1,body:'A v1',negative:''},{v:2,body:'A v2',negative:''}]});
global.askConfirm=async()=>true;
const posts=[]; global.postJSON=async(p,b)=>{posts.push(b);return {ok:true};};
(async () => {
  api.PM.items=[{id:'a',title:'A',excerpt:'A v2',version:2,slots:[]}];
  api.PM.sel='a'; api.PM.rec=A; api.pe(A);
  api.PM.tab='use'; api.pd(); const usePainted=el('pm-tp-use').innerHTML.indexOf('pm-stats')>=0;
  api.PM.tab='ver'; api.pd();
  const before={restore:el('pm-tp-ver').innerHTML.indexOf('data-pmrestore="1"')>=0, tabsHidden:el('pm-tabs').hidden};
  await api.nw();
  await api.rs(1);
  console.log(JSON.stringify({before, usePainted, tabsHidden:el('pm-tabs').hidden,
    ver:el('pm-tp-ver').innerHTML, use:el('pm-tp-use').innerHTML, posts:posts.length, draft:api.PM.draft}));
})();
""")
    assert out["before"] == {"restore": True, "tabsHidden": False}, "前提：新建前版本页确有「恢复」键"
    assert out["usePainted"] is True, "前提：用法页画过内容"
    assert out["tabsHidden"] is True and out["ver"] == "" and out["use"] == "", "新建后页签区须与未选中态一致"
    assert out["posts"] == 0, "草稿态不得再发 prompt_restore"
    assert out["draft"] is True


def test_footer_shows_current_version_for_record_only() -> None:
    """D4：页脚「来源 · 创建日期 · 当前版本」（前端设计 §4.3 底栏）；草稿没有版本。"""
    out = _run(r"""
const A = mkRec('a','A','A v2',{versions:[{v:1,body:'A v1',negative:''},{v:2,body:'A v2',negative:''}]});
global.askConfirm=async()=>true;
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
const rec=el('pm-ebody').innerHTML;
(async () => {
  await api.nw();
  const dr=el('pm-ebody').innerHTML;
  console.log(JSON.stringify({recV:rec.indexOf(' · 当前 v2')>=0, recDate:rec.indexOf('2026-11-20')>=0,
    recOrigin:rec.indexOf('手写')>=0, drV:dr.indexOf('当前 v')>=0, drOrigin:dr.indexOf('手写')>=0}));
})();
""")
    assert out["recV"] is True and out["recDate"] is True and out["recOrigin"] is True
    assert out["drV"] is False, "草稿还没入库，不该显示版本"
    assert out["drOrigin"] is True


def test_save_after_new_omits_id_and_message() -> None:
    """D5：草稿保存按「新建」走——不带 id、不带 message（首版说明由服务层缺省为「创建」）；
    已有记录的保存照旧带 id 与「手动修改」。"""
    out = _run(r"""
global.askConfirm=async()=>true;
const payloads=[]; global.postJSON=async(p,b)=>{payloads.push(b);return {ok:true,id:'new1',version:1};};
const A = mkRec('a','A','A body');
global.getJSON=async p=>p.indexOf('/api/prompt?')===0?{record:A}:{items:[]};
(async () => {
  await api.nw(); type('pm-f-title','新'); type('pm-f-body','新正文');
  await api.sv();
  api.PM.sel='a'; api.PM.rec=A; api.PM.draft=false; api.pe(A); type('pm-f-body','A 改');
  await api.sv();
  const d=payloads[0]||{}, u=payloads[1]||{};
  console.log(JSON.stringify({n:payloads.length, keys:Object.keys(d).sort().join(','),
    upd:Object.keys(u).sort().join(',')}));
})();
""")
    assert out["n"] == 2
    assert out["keys"] == "body,confirm,negative,notes,params,tags,title", "新建保存的载荷不得带 id / message"
    assert out["upd"] == "body,confirm,id,message,negative,notes,params,tags,title"


def test_op_response_does_not_clobber_draft() -> None:
    """D6：详情在途时点了「新建」并输入，这条响应回来后不得换掉草稿。"""
    out = _run(r"""
const A = mkRec('a','A','A body'); let res;
global.askConfirm=async()=>true;
global.getJSON=()=>new Promise(r=>{res=r;});
(async () => {
  const p=api.op('a');
  await api.nw();
  type('pm-f-title','草稿标题'); type('pm-f-body','草稿正文');
  const before=el('pm-ebody').innerHTML;
  res({record:A}); await p;
  console.log(JSON.stringify({draft:api.PM.draft, sel:api.PM.sel, rec:api.PM.rec,
    sameHtml:el('pm-ebody').innerHTML===before, title:el('pm-f-title').value,
    aShown:el('pm-ebody').innerHTML.indexOf('A body')>=0}));
})();
""")
    assert out == {"draft": True, "sel": "", "rec": None, "sameHtml": True,
                   "title": "草稿标题", "aShown": False}


def test_save_response_does_not_reclaim_draft_started_meanwhile() -> None:
    """D6 同类（sv）：保存请求在途时点了「新建」并输入，保存回来后不得夺回编辑器。"""
    out = _run(r"""
const A = mkRec('a','A','A body'); let res;
global.askConfirm=async()=>true;
global.postJSON=()=>new Promise(r=>{res=r;});
(async () => {
  api.PM.sel='a'; api.PM.rec=A; api.pe(A); type('pm-f-title','A'); type('pm-f-body','A 改');
  const p=api.sv();
  await tick();                                      // 保存请求已发出、在途
  await api.nw();                                    // 期间点「新建」（有改动→确认通过）
  type('pm-f-title','第二份草稿');
  res({ok:true,id:'a',version:2}); await p;
  console.log(JSON.stringify({draft:api.PM.draft, sel:api.PM.sel, rec:api.PM.rec,
    title:el('pm-f-title').value, none:el('pm-ebody').innerHTML.indexOf('pm-none')>=0}));
})();
""")
    assert out == {"draft": True, "sel": "", "rec": None, "title": "第二份草稿", "none": False}


def test_delete_response_does_not_reclaim_draft_started_meanwhile() -> None:
    """D6 同类（dl）：删除请求在途时点了「新建」并输入，删除回来后不得夺回编辑器。"""
    out = _run(r"""
const A = mkRec('a','A','A body'); let res;
global.askConfirm=async()=>true;
global.postJSON=()=>new Promise(r=>{res=r;});
(async () => {
  api.PM.sel='a'; api.PM.rec=A; api.pe(A);
  const p=api.dl();
  await tick();                                      // 确认（垫片恒 true）→ 删除请求已发出
  await api.nw();
  type('pm-f-title','删除期间的新草稿');
  res({ok:true}); await p;
  console.log(JSON.stringify({draft:api.PM.draft, sel:api.PM.sel, rec:api.PM.rec,
    title:el('pm-f-title').value, none:el('pm-ebody').innerHTML.indexOf('pm-none')>=0}));
})();
""")
    assert out == {"draft": True, "sel": "", "rec": None, "title": "删除期间的新草稿", "none": False}


def test_ld_keeps_only_latest_list_response() -> None:
    """D3 同类（列表）：两次列表请求乱序到达，只认最后一次的响应。旧响应会把列表换回
    旧数据，并按旧列表把当前选中项判成「不存在」而跳到别的记录。"""
    out = _run(r"""
let pend={};
global.getJSON=p=>p.indexOf('/api/prompt?')===0
  ? Promise.resolve({record:mkRec(p.split('id=')[1],'T','B')})
  : new Promise(r=>{pend.n=(pend.n||0)+1;pend['r'+pend.n]=r;});
(async () => {
  const p1=api.ld(), p2=api.ld();
  pend.r2({items:[{id:'b',title:'B',excerpt:'',version:1,slots:[]}]}); await p2;
  const afterLatest=api.PM.sel;
  pend.r1({items:[{id:'a',title:'A',excerpt:'',version:1,slots:[]}]}); await p1;
  console.log(JSON.stringify({afterLatest, ids:api.PM.items.map(function(r){return r.id;}).join(','), sel:api.PM.sel}));
})();
""")
    assert out == {"afterLatest": "b", "ids": "b", "sel": "b"}


def test_ld_ignores_stale_list_failure() -> None:
    """D3 同类（列表）：旧列表请求迟到的失败也不算数——否则刚刷好的列表会被换成错误面板。"""
    out = _run(r"""
let pend={};
global.getJSON=p=>p.indexOf('/api/prompt?')===0
  ? Promise.resolve({record:mkRec(p.split('id=')[1],'T','B')})
  : new Promise((res,rej)=>{pend.n=(pend.n||0)+1;pend['r'+pend.n]=res;pend['j'+pend.n]=rej;});
(async () => {
  const p1=api.ld(), p2=api.ld();
  pend.r2({items:[{id:'b',title:'B',excerpt:'',version:1,slots:[]}]}); await p2;
  pend.j1(new Error('旧请求迟到的失败')); await p1;
  console.log(JSON.stringify({fail:api.PM.fail, loaded:api.PM.loaded,
    ids:api.PM.items.map(function(r){return r.id;}).join(','), listHtml:el('pm-list').innerHTML.indexOf('pm-et')>=0}));
})();
""")
    assert out == {"fail": "", "loaded": True, "ids": "b", "listHtml": False}


def test_sw_asks_and_keeps_edits_when_declined() -> None:
    """切记录与新建共用同一道确认（lv）：有改动必问，拒绝则输入不动，同意才切走。"""
    out = _run(r"""
const A = mkRec('a','A','A body'), B = mkRec('b','B','B body');
api.PM.sel='a'; api.PM.rec=A; api.pe(A); type('pm-f-title','改过的标题');
let asks=0; global.askConfirm=async()=>{asks++;return false;};
global.getJSON=async()=>({record:B});
(async () => {
  await api.sw('b');
  const kept={asks, sel:api.PM.sel, title:el('pm-f-title').value};
  global.askConfirm=async()=>{asks++;return true;};
  await api.sw('b');
  console.log(JSON.stringify({kept, asks, sel:api.PM.sel, rec:api.PM.rec&&api.PM.rec.id,
    bShown:el('pm-ebody').innerHTML.indexOf('B body')>=0}));
})();
""")
    assert out["kept"] == {"asks": 1, "sel": "a", "title": "改过的标题"}
    assert out["asks"] == 2
    assert out["sel"] == "b" and out["rec"] == "b" and out["bShown"] is True


def test_pk_never_falls_back_to_list_projection() -> None:
    """①：读取在途（sel 已指向新记录、rec 还是旧的）与未选中态，pk() 一律 null——
    不回退到列表投影；草稿态给空白草稿。"""
    out = _run(r"""
const A = mkRec('a','A','A body');
api.PM.items=[{id:'a',title:'A',excerpt:'A body',version:1,slots:[]},{id:'b',title:'B',excerpt:'B body',version:1,slots:[]}];
api.PM.sel='a'; api.PM.rec=A;
const loaded=api.pk()===A;
api.PM.sel='b';                                      // 点了 B，详情还没回来
const inFlight=api.pk();
api.PM.sel=''; api.PM.rec=null;                     // 未选中
const none=api.pk();
api.PM.draft=true;                                   // 草稿
const d=api.pk();
console.log(JSON.stringify({loaded, inFlight, none, dId:d&&d.id, dVer:d&&d.versions&&d.versions.length,
  dBody:d&&d.versions[0].body, dirty:d?api.dty(d):null}));
""")
    assert out["loaded"] is True
    assert out["inFlight"] is None, "读取在途时不得把列表投影当成当前编辑对象"
    assert out["none"] is None
    assert out["dId"] == "" and out["dVer"] == 1 and out["dBody"] == "" and out["dirty"] is False


def test_save_and_delete_do_nothing_while_detail_in_flight() -> None:
    """①的后果：读取在途时编辑器还是旧记录的样子——此时点保存/删除必须什么都不做，
    绝不能落到列表高亮的那条上（旧实现会拿投影当对象：把旧表单存进新记录）。"""
    out = _run(r"""
const A = mkRec('a','A','A body'), B = mkRec('b','B','B body'); let res;
api.PM.items=[{id:'a',title:'A',excerpt:'A body',version:1,slots:[]},{id:'b',title:'B',excerpt:'B body',version:1,slots:[]}];
api.PM.loaded=true;
global.getJSON=async p=>p.indexOf('id=b')>0?new Promise(r=>{res=r;}):p.indexOf('/api/prompt?')===0?{record:A}:{items:api.PM.items};
const posts=[]; global.postJSON=async(p,b)=>{posts.push(p);return {ok:true}};
(async () => {
  await api.op('a');
  type('pm-f-title','A'); type('pm-f-body','A 改');
  const p=api.op('b');                 // 点了 B，详情还没回来；表单仍是 A 的
  await api.sv();                      // 此时点保存
  await api.dl();                      // 此时点删除
  res({record:B}); await p;
  console.log(JSON.stringify({posts, rec:api.PM.rec&&api.PM.rec.id, sel:api.PM.sel}));
})();
""")
    assert out["posts"] == [], "读取在途时保存/删除都不得发请求"
    assert out["rec"] == "b" and out["sel"] == "b"


def test_save_click_after_response_does_not_resubmit() -> None:
    """连点保存的第二下若落在「响应已回、尚未重绘」的窗口：不得再发一次请求
    （旧实现 pk() 回退到列表投影，这一下会把同一份内容再建成一条记录）。"""
    out = _run(r"""
global.askConfirm=async()=>true;
const posts=[]; let resolveSave, resolveList;
global.postJSON=(p,b)=>{posts.push(p);return new Promise(r=>{resolveSave=r;});};
global.getJSON=()=>new Promise(r=>{resolveList=r;});
(async () => {
  await api.nw(); type('pm-f-title','新'); type('pm-f-body','新正文');
  const p=api.sv();                                   // 第一下：保存请求在途
  const inFlight=posts.length;
  resolveSave({ok:true,id:'new1',version:1}); await tick();   // 响应已回，重绘还挂着
  await api.sv();                                     // 第二下落在这里
  const afterResponse=posts.length;
  resolveList({items:[]}); await p;
  console.log(JSON.stringify({inFlight, afterResponse}));
})();
""")
    assert out == {"inFlight": 1, "afterResponse": 1}


def test_double_click_save_posts_once() -> None:
    """同一 tick 连点两次保存只发一次请求（评审 D7 遗留：服务端 20 路并发写已串行，
    但 UI 会把一次连点变成两次保存，落成两条同名记录 prompt-x 与 prompt-x-2）。"""
    out = _run(r"""
global.askConfirm=async()=>true;
const posts=[]; let resolveSave;
global.postJSON=(p,b)=>{posts.push(p);return new Promise(r=>{resolveSave=r;});};
global.getJSON=async()=>({items:[]});
(async () => {
  await api.nw(); type('pm-f-title','连点'); type('pm-f-body','正文');
  const p1=api.sv(), p2=api.sv();                     // 同一 tick 两下
  const posted=posts.length;
  resolveSave({ok:true,id:'x1',version:1}); await p1; await p2;
  console.log(JSON.stringify({posted, total:posts.length, draft:api.PM.draft}));
})();
""")
    assert out == {"posted": 1, "total": 1, "draft": False}


def test_double_click_restore_posts_once() -> None:
    """同一 tick 连点两次「恢复」只发一次（否则同一旧版被追加两次，v4/v5 内容相同）。"""
    out = _run(r"""
const A = mkRec('a','A','A v2',{versions:[{v:1,body:'A v1',negative:''},{v:2,body:'A v2',negative:''}]});
api.PM.items=[{id:'a',title:'A',excerpt:'A v2',version:2,slots:[]}];
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
const posts=[]; let resolveRestore;
global.postJSON=(p,b)=>{posts.push(b);return new Promise(r=>{resolveRestore=r;});};
global.getJSON=async()=>({record:A});
global.askConfirm=async()=>true;
(async () => {
  const p1=api.rs(1), p2=api.rs(1);                   // 同一 tick 两下
  await tick();                                       // 第一下过完确认、请求已发出
  const posted=posts.length;
  resolveRestore({ok:true,version:3}); await p1; await p2;
  console.log(JSON.stringify({posted, total:posts.length}));
})();
""")
    assert out == {"posted": 1, "total": 1}


def test_restore_asks_before_discarding_unsaved_edits() -> None:
    """评审新发现：有未保存改动时点「恢复」必须先问——旧实现直接成功后重绘，刚写的
    半句被旧版内容换掉且无确认（与 D1 同类）。拒绝则不发请求、输入保留。"""
    out = _run(r"""
const A = mkRec('a','A','A v2',{versions:[{v:1,body:'A v1',negative:''},{v:2,body:'A v2',negative:''}]});
api.PM.items=[{id:'a',title:'A',excerpt:'A v2',version:2,slots:[]}];
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
type('pm-f-body','用户改了一半的正文');
const posts=[]; global.postJSON=async(p,b)=>{posts.push(b);return {ok:true,version:3};};
global.getJSON=async()=>({record:A});
let asks=0; global.askConfirm=async()=>{asks++;return false;};
(async () => {
  await api.rs(1);                                    // 拒绝
  const kept={asks, posts:posts.length, body:el('pm-f-body').value};
  global.askConfirm=async()=>{asks++;return true;};
  await api.rs(1);                                    // 同意
  console.log(JSON.stringify({kept, asks, posts:posts.length}));
})();
""")
    assert out["kept"] == {"asks": 1, "posts": 0, "body": "用户改了一半的正文"}, \
        "拒绝时必须什么都不发、输入一字不动"
    assert out["asks"] == 2 and out["posts"] == 1


def test_empty_draft_cancel_stays_enabled() -> None:
    """评审 D2 遗留：草稿里输入后又删光（脏检查变回 false），「取消」不能被置灰——
    否则空表单的取消键点不了，只能靠确认框离开，与刚新建的空草稿表现不同。"""
    out = _run(r"""
global.askConfirm=async()=>true;
(async () => {
  await api.nw();
  const fresh={reset:el('pm-f-reset').disabled, save:el('pm-f-save').disabled};
  type('pm-f-title','写了一半');
  fire(el('pm-f-title'),'input');
  const typed={reset:el('pm-f-reset').disabled, save:el('pm-f-save').disabled};
  type('pm-f-title','');                              // 又删光
  fire(el('pm-f-title'),'input');
  const cleared={reset:el('pm-f-reset').disabled, save:el('pm-f-save').disabled,
                 dirty:el('pm-f-dirty').hidden};
  console.log(JSON.stringify({fresh, typed, cleared, draft:api.PM.draft}));
})();
""")
    assert out["fresh"] == {"reset": False, "save": False}, \
        "刚新建的草稿：取消与保存都可用（保存空表单会就近报「标题不能为空」）"
    assert out["typed"] == {"reset": False, "save": False}
    assert out["cleared"] == {"reset": False, "save": True, "dirty": True}, \
        "删光后取消键仍可用（草稿随时可丢），保存键回到禁用、未保存标记隐藏"


def test_dirty_record_enables_abandon_button() -> None:
    """prMark 要把记录态的「放弃更改」解禁，改回去再置灰（旧代码只解禁保存键；
    没有断言守着，删掉这行也测不出——评审测试缺口 ⑥）。"""
    out = _run(r"""
const A = mkRec('a','A','A body');
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
const clean={reset:el('pm-f-reset').disabled, save:el('pm-f-save').disabled};
type('pm-f-title','改了');
fire(el('pm-f-title'),'input');
const dirty={reset:el('pm-f-reset').disabled, save:el('pm-f-save').disabled};
type('pm-f-title','A');                              // 改回原值
fire(el('pm-f-title'),'input');
const back={reset:el('pm-f-reset').disabled, save:el('pm-f-save').disabled};
console.log(JSON.stringify({clean, dirty, back}));
""")
    assert out["clean"] == {"reset": True, "save": True}
    assert out["dirty"] == {"reset": False, "save": False}
    assert out["back"] == {"reset": True, "save": True}, "改回原值后「放弃更改」必须重新置灰"


def test_dty_detects_body_negative_and_notes_edits() -> None:
    """dty 要比正文/负向/备注三个多行/单行字段（评审测试缺口 ③：只改正文时「未保存」
    不亮、保存键不启用，就等于正文改了存不了）。"""
    out = _run(r"""
const A = mkRec('a','A','服务端正文',{notes:'原备注',versions:[{v:1,body:'服务端正文',negative:'原负向'}]});
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
const clean=api.dty(api.pk());
type('pm-f-body','改过的正文');
const bodyDirty=api.dty(api.pk());
type('pm-f-body','服务端正文'); type('pm-f-neg','新的负向');
const negDirty=api.dty(api.pk());
type('pm-f-neg','原负向'); type('pm-f-notes','新备注');
const notesDirty=api.dty(api.pk());
console.log(JSON.stringify({clean, bodyDirty, negDirty, notesDirty}));
""")
    assert out == {"clean": False, "bodyDirty": True, "negDirty": True, "notesDirty": True}


def test_body_edit_marks_dirty_and_saves() -> None:
    """正文改动要走完整链：input 后「未保存」亮、保存键可用，点击保存发出的 body 是新值。"""
    out = _run(r"""
const A = mkRec('a','A','旧正文');
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
api.PM.items=[{id:'a',title:'A',excerpt:'旧正文',version:1,slots:[]}];
const sent=[]; global.postJSON=async(p,b)=>{sent.push(b);return {ok:true,id:'a',version:2};};
global.getJSON=async p=>p.indexOf('/api/prompt?')===0?{record:mkRec('a','A',b)}:{items:api.PM.items};
type('pm-f-body','新正文'); fire(el('pm-f-body'),'input');
const marked={dirty:el('pm-f-dirty').hidden, save:el('pm-f-save').disabled};
(async () => {
  click(el('pm-f-save'));
  await tick(); await tick();
  console.log(JSON.stringify({marked, body:sent[0] && sent[0].body}));
})();
""")
    assert out["marked"] == {"dirty": False, "save": False}
    assert out["body"] == "新正文"


def test_ld_recomputes_editing_after_await() -> None:
    """评审测试缺口 ②：`ld()` 的 editing 必须在 await 之后重算。列表在途时点「新建」，
    旧实现会按 await 前的 editing=false 把 sel 自动指到首条，与草稿态并存。"""
    out = _run(r"""
let resolveList;
global.getJSON=()=>new Promise(r=>{resolveList=r;});
global.askConfirm=async()=>true;
(async () => {
  const p=api.ld();                                   // 列表在途
  await api.nw();                                     // 期间点「新建」并输入
  type('pm-f-title','草稿标题');
  resolveList({items:[{id:'b',title:'B',excerpt:'',version:1,slots:[]}]});
  await p;
  console.log(JSON.stringify({sel:api.PM.sel, draft:api.PM.draft, listIds:api.PM.items.length,
    formTitle:el('pm-f-title').value, none:el('pm-ebody').innerHTML.indexOf('pm-none')>=0}));
})();
""")
    assert out == {"sel": "", "draft": True, "listIds": 1, "formTitle": "草稿标题", "none": False}


def test_ld_keeps_selection_when_filtered_out_while_dirty() -> None:
    """评审测试缺口 ⑤：筛选把当前记录滤掉时，有未保存改动就必须留着 sel——否则 pk()
    变 null、dty 恒 false，切记录不再确认（输入静默丢失）。"""
    out = _run(r"""
const A = mkRec('a','A','A body');
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
type('pm-f-title','改过的标题');
global.getJSON=async()=>({items:[{id:'b',title:'B',excerpt:'',version:1,slots:[]}]});  // A 被筛掉
let asks=0; global.askConfirm=async()=>{asks++;return false;};
(async () => {
  await api.ld();
  const after={sel:api.PM.sel, title:el('pm-f-title').value, pk:api.pk()&&api.pk().id};
  await api.sw('b');
  console.log(JSON.stringify({after, asks, sel:api.PM.sel}));
})();
""")
    assert out["after"] == {"sel": "a", "title": "改过的标题", "pk": "a"}, \
        "记录被筛掉也不能把 sel 清空（否则脏检查与确认都失效）"
    assert out["asks"] == 1 and out["sel"] == "a", "切记录必须先问；拒绝则仍停在原记录"


def test_sw_clears_draft_before_loading() -> None:
    """评审测试缺口 ④：sw() 必须先清 draft 再 op()——否则 op() 的代际/草稿守卫把这次
    加载当成过期响应丢掉，出现「列表高亮 B、编辑器还是草稿」。"""
    out = _run(r"""
const B = mkRec('b','B','B body');
global.getJSON=async()=>({record:B});
global.askConfirm=async()=>true;
(async () => {
  await api.nw(); type('pm-f-title','草稿');
  await api.sw('b');
  console.log(JSON.stringify({sel:api.PM.sel, rec:api.PM.rec&&api.PM.rec.id, draft:api.PM.draft,
    bShown:el('pm-ebody').innerHTML.indexOf('B body')>=0, none:el('pm-ebody').innerHTML.indexOf('pm-none')>=0}));
})();
""")
    assert out == {"sel": "b", "rec": "b", "draft": False, "bShown": True, "none": False}


def test_detail_failure_while_draft_in_flight_keeps_draft() -> None:
    """评审测试缺口 ①：详情在途时点「新建」并输入，旧请求**失败**迟到——草稿必须留着
    （op 的 catch 分支也有代际/草稿守卫；只盖成功分支的话这条守不住）。"""
    out = _run(r"""
let rejectDetail;
global.getJSON=()=>new Promise((res,rej)=>{rejectDetail=rej;});
global.askConfirm=async()=>true;
const toasts=toastLog();
(async () => {
  const p=api.op('a');
  await api.nw(); type('pm-f-title','草稿标题');
  rejectDetail(new Error('boom'));
  await p;
  console.log(JSON.stringify({draft:api.PM.draft, sel:api.PM.sel, rec:api.PM.rec,
    title:el('pm-f-title').value, none:el('pm-ebody').innerHTML.indexOf('pm-none')>=0,
    toast:toasts.length}));
})();
""")
    assert out == {"draft": True, "sel": "", "rec": None, "title": "草稿标题",
                   "none": False, "toast": 0}, "过期失败不得清掉草稿、不得报错"


def test_tab_arrow_left_goes_back() -> None:
    """评审测试缺口 ⑦：← 方向键也要切页签（只测了 →）。"""
    out = _run(r"""
const A = mkRec('a','A','A v2',{versions:[{v:1,body:'A v1',negative:''},{v:2,body:'A v2',negative:''}]});
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
fire(el('pm-tb-use'),'click');                        // 切到「用法」
const mid={tab:api.PM.tab, use:el('pm-tb-use').tabIndex, ver:el('pm-tb-ver').tabIndex};
fire(el('pm-tabs'),'keydown',{key:'ArrowLeft'});
console.log(JSON.stringify({mid, tab:api.PM.tab, ver:el('pm-tb-ver').tabIndex,
  use:el('pm-tb-use').tabIndex, usePanel:el('pm-tp-use').hidden}));
""")
    assert out["mid"] == {"tab": "use", "use": 0, "ver": -1}
    assert out == {"mid": {"tab": "use", "use": 0, "ver": -1}, "tab": "ver", "ver": 0,
                   "use": -1, "usePanel": True}


def test_restore_response_rerenders_the_restored_version() -> None:
    """评审新发现（rs 两处未守护之一）：恢复成功后 PM.rec 必须失效重取——否则 toast 说
    「已恢复到 v3」，编辑器还显示被放弃的输入、「未保存」仍亮、版本数停在旧值。"""
    out = _run(r"""
const v1 = {v:1, body:'v1 正文', negative:''};
const v2 = {v:2, body:'v2 正文', negative:''};
const v3 = {v:3, body:'v1 正文', negative:'', message:'恢复到 v1'};
const A = mkRec('a','A','v2 正文',{versions:[v1,v2],active:2});
api.PM.items=[{id:'a',title:'A',excerpt:'v2 正文',version:2,slots:[]}];
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
type('pm-f-body','用户改了一半的正文');
let detailRec = A;
let resolveRestore;
global.postJSON=()=>new Promise(r=>{resolveRestore=r;});
global.getJSON=async p=>p.indexOf('/api/prompt?')===0
  ? {record:detailRec}
  : {items:[{id:'a',title:'A',excerpt:'v1 正文',version:3,slots:[]}]};
global.askConfirm=async()=>true;
(async () => {
  const p=api.rs(1);
  await tick();                                        // 确认通过、恢复请求已发出（在途）
  detailRec = {...A, versions:[v1,v2,v3], active:3};   // 服务端此刻已是 v3
  resolveRestore({ok:true,version:3});                 // 恢复成功 → ld() 取列表与详情
  await p; await tick();
  const html=el('pm-ebody').innerHTML;
  console.log(JSON.stringify({body:el('pm-f-body').value, ver:api.PM.rec&&api.PM.rec.versions.length,
    dirty:el('pm-f-dirty').hidden, foot:/当前 v(\d+)/.exec(html)&&/当前 v(\d+)/.exec(html)[1]}));
})();
""")
    assert out["body"] == "v1 正文", "恢复后表单必须显示恢复到的版本，而不是被放弃的输入"
    assert out["ver"] == 3, "版本数要跟到 v3（PM.rec 没有失效就会停在 2）"
    assert out["dirty"] is True, "重取后不得再亮「未保存」"
    assert out["foot"] == "3", "页脚也要是「当前 v3」"


def test_stale_restore_response_does_not_clobber_edits() -> None:
    """评审新发现（rs 两处未守护之二）：恢复在途时切到另一条并输入，响应回来不得把
    它的未保存改动冲回服务端内容（rs 的 await 之后也要核对代际）。"""
    out = _run(r"""
const A = mkRec('a','A','A v2',{versions:[{v:1,body:'A v1',negative:''},{v:2,body:'A v2',negative:''}]});
const B = mkRec('b','B','B body');
api.PM.items=[{id:'a',title:'A',excerpt:'',version:2,slots:[]},{id:'b',title:'B',excerpt:'',version:1,slots:[]}];
api.PM.sel='a'; api.PM.rec=A; api.pe(A);
let resolveRestore;
global.postJSON=()=>new Promise(r=>{resolveRestore=r;});
global.getJSON=async p=>p.indexOf('/api/prompt?')===0?{record:B}:{items:api.PM.items};
global.askConfirm=async()=>true;
(async () => {
  const p=api.rs(1);
  await tick();                                        // 恢复请求已发出
  await api.sw('b');                                   // 期间切到乙
  type('pm-f-title','乙上写了一半');
  resolveRestore({ok:true,version:3}); await p; await tick();
  console.log(JSON.stringify({sel:api.PM.sel, rec:api.PM.rec&&api.PM.rec.id,
    title:el('pm-f-title').value, aShown:el('pm-ebody').innerHTML.indexOf('A v2')>=0}));
})();
""")
    assert out == {"sel": "b", "rec": "b", "title": "乙上写了一半", "aShown": False}, \
        "过期的恢复响应不得夺回编辑器、不得冲掉乙的输入"


def test_restore_double_click_after_repaint_is_debounced() -> None:
    """评审新发现：恢复成功后版本页整体下移一行，双击的第二下会落在**上一版**的恢复键
    上。同一位置（新渲染出的 [data-pmrestore]）在防抖窗口内不得再发请求。"""
    out = _run(r"""
const A = mkRec('a','A','A v3',{versions:[{v:1,body:'v1',negative:''},{v:2,body:'v2',negative:''},{v:3,body:'v3',negative:''}]});
api.PM.items=[{id:'a',title:'A',excerpt:'',version:3,slots:[]}];
api.PM.sel='a'; api.PM.rec=A; api.pe(A); api.PM.tab='ver'; api.pd();
const posts=[]; global.postJSON=async(p,b)=>{posts.push(b);return {ok:true,version:4};};
global.getJSON=async p=>p.indexOf('/api/prompt?')===0?{record:A}:{items:api.PM.items};
global.askConfirm=async()=>true;
(async () => {
  const p=api.rs(1); await p; await tick();             // 第一下：恢复完成、重绘
  const first=posts.length;
  const restores=QA('#pm-tp-ver [data-pmrestore]');
  click(restores[0]);                                  // 第二下：落在同一屏幕位置的新键上
  await tick();
  console.log(JSON.stringify({first, afterSecond:posts.length, locked:api.PM.rsLock}));
})();
""")
    assert out == {"first": 1, "afterSecond": 1, "locked": 1}, \
        "防抖窗口内第二下不得再发恢复请求"


def test_switch_view_settles_pending_confirm_as_cancel() -> None:
    """评审新发现（中，既有平台行为）：确认框开着时切视图，必须先按「取消」结算——
    否则悬挂的 true 会被**之后任意一个无关确认框**的「确认」触发，执行已离开上下文
    的动作（判例：「删除提示词」确认框开着时切走，回来确认「放弃更改」却真发了删除）。

    直接跑构建产物 core.js 里真的 askConfirm / closeOverlays 源码（不是复刻实现）。
    """
    out = _run_core(r"""
const modal = shellEl('modal'), confirmBtn = shellEl('modal-confirm'), cancelBtn = shellEl('modal-cancel');
shellEl('modal-title'); shellEl('modal-message');
modal.hidden = true;
MC = confirmBtn;                                       // core 的 MC 引用（壳在 core 装载时接）
let settled = null;
(async () => {
  const pending = askConfirm({title:'删除提示词', message:'全部版本将被删除。', confirmText:'删除'});
  const open={ hidden: modal.hidden, abort: typeof _confirmAbort, clicks: (confirmBtn.__on['click']||[]).length };
  closeOverlays();                                     // 视图切换的收口
  const chosen = await pending;
  const after={ hidden: modal.hidden, abort: _confirmAbort,
                clicks: (confirmBtn.__on['click']||[]).length };
  // 之后无关确认框点「确认」：已结算的那个 value 不得再被执行
  const second = askConfirm({title:'放弃更改', message:'x', confirmText:'切走'});
  fire(confirmBtn,'click');                            // 此刻 MC 上只该有第二框的 onOk
  const secondValue = await second;
  console.log(JSON.stringify({open, chosen, after, secondValue,
    titleAfter: shellEl('modal-title').textContent}));
})();
""")
    assert out["open"] == {"hidden": False, "abort": "function", "clicks": 1}
    assert out["chosen"] is False, "收口必须按「取消」结算，不得把 true 留给后续确认"
    assert out["after"] == {"hidden": True, "abort": None, "clicks": 0}
    assert out["secondValue"] is True, "无关确认框自己的「确认」照常生效"
    assert out["titleAfter"] == "放弃更改"


# ── W2 使用面板（2026-11-30，设计 §4.5 / §五 / §六）──────────────────


def test_use_panel_renders_inputs_and_empty_state() -> None:
    """§4.5：有变量→逐个填值框（声明了选项的用下拉）；无变量→「可以直接生成」。"""
    out = _run(r"""
const rec={id:'a',kind:'image',title:'A',starred:false,tags:[],notes:'',params:{},
  slots:{'主题':{label:'文章主题',hint:'一句话概括'},'风格':{label:'风格',choices:['扁平插画','单线稿']}},
  created_at:'2026-11-20T10:00:00',source:{origin:'manual'},stats:{previewed:0,adopted:0,last_used_at:''},
  versions:[{v:1,body:'一张关于{{主题}}的{{风格}}插画',negative:''}]};
api.PM.sel='a';api.pe(rec);
const first=el('pm-use-body').innerHTML;
const slots=QA('#pm-use-body [data-pvslot]').map(x=>x.getAttribute('data-pvslot'));
const tags=QA('#pm-use-body .pm-slotf').map(x=>x.tag);
const nsel=QA('#pm-use-body select[data-pvslot]').length;
const hasGen=first.indexOf('pm-gen')>=0;
const labelWrap=QA('#pm-use-body label .input').length;
api.PM.sel='b';api.pe(mkRec('b','B','没有变量的正文'));
const plain=el('pm-use-body').innerHTML;
console.log(JSON.stringify({slots:slots,tags:tags,
  hasHint:first.indexOf('一句话概括')>=0,
  selectCount:nsel, hasGen:hasGen,
  noVar:plain.indexOf('可以直接生成')>=0, noVarGen:plain.indexOf('pm-gen')>=0,
  noSlotCtl:QA('#pm-use-body [data-pvslot]').length,
  noEmptySlots:plain.indexOf('pm-slots')<0,
  /* §八：每个输入都有可见 label（label 包控件，免 id/for 也保可关联） */
  labelWrap:labelWrap,
  previewAria:first.indexOf('aria-label="最终发给模型的文本"')>=0}));
""")
    assert out["slots"] == ["主题", "风格"], out
    assert out["tags"] == ["label", "label"], "填值控件用 label 包（免 id/for）"
    assert out["hasHint"] is True, "声明的 hint 要显示"
    assert out["selectCount"] == 1, "声明了 choices 的那个用下拉，另一个用文本框"
    assert out["hasGen"] is True, "有变量时也有生成按钮"
    assert out["noVar"] is True and out["noVarGen"] is True, "无变量：一句说明 + 照样能直接生成"
    assert out["noSlotCtl"] == 0, "无变量时不该画出填值控件"
    assert out["noEmptySlots"] is True, "无变量时也不该留一个空的 .pm-slots 外壳"
    assert out["labelWrap"] == 2, "§八：每个填值控件都在可见 label 里"
    assert out["previewAria"] is True, "预览块有 aria-label（读屏能说出这块是什么）"


def test_use_panel_preview_updates_live_and_marks_missing() -> None:
    """§4.5：预览块实时反映填值；未填的变量保持 `{{}}` 原文（不填占位符）。"""
    out = _run(r"""
const rec=mkRec('a','A','一张关于{{主题}}的{{风格}}插画',{slots:{'主题':{label:'文章主题'},'风格':{label:'风格'}}});
api.PM.sel='a';api.pe(rec);
const rd=()=>QA('#pm-render')[0];
const before=(rd()||{}).textContent||'';
const t1=QA('#pm-use-body [data-pvslot]')[0]; t1.value='山影';
api.pvTyped({target:t1});
const afterTheme=rd().textContent;
const t2=QA('#pm-use-body [data-pvslot]')[1]; t2.value='扁平插画';
api.pvTyped({target:t2});
const afterBoth=rd().textContent;
console.log(JSON.stringify({before:before,afterTheme:afterTheme,afterBoth:afterBoth,
  inputValues:QA('#pm-use-body [data-pvslot]').map(x=>x.value)}));
""")
    assert "{{主题}}" in out["before"] and "{{风格}}" in out["before"], "没填时保留原文"
    assert "山影" in out["afterTheme"] and "{{风格}}" in out["afterTheme"], \
        "填一个就换一个，另一个仍保留原文"
    assert "山影" in out["afterBoth"] and "扁平插画" in out["afterBoth"] and "{{" not in out["afterBoth"]
    assert out["inputValues"] == ["山影", "扁平插画"], "重绘后两个输入框仍带用户填的值"


def test_use_panel_missing_points_name_and_keeps_filled_values() -> None:
    """§4.5/§6 边界：留空提交 → 「缺少变量：…」逐个点名 + 焦点到位 + 已填内容不丢。"""
    out = _run(r"""
const rec=mkRec('a','A','一张关于{{主题}}的{{风格}}插画');
rec.slots={'主题':{label:'文章主题'},'风格':{label:'风格'}};
api.PM.sel='a';api.pe(rec);
let posted=0; global.postJSON=async()=>{posted++;return {ok:true};};
const t1=QA('#pm-use-body [data-pvslot]')[0]; t1.value='山影';
api.pg().then(()=>{
  const err=el('pm-use-body').querySelector('.pm-err');
  console.log(JSON.stringify({posted:posted, err:err?err.textContent:'',
    filled:QA('#pm-use-body [data-pvslot]')[0].value,
    focusId:document.activeElement&&document.activeElement.getAttribute
      ?document.activeElement.getAttribute('data-pvslot'):null,
    inputStillHasValue:QA('#pm-use-body [data-pvslot]')[0].value}));
});
""")
    assert out["posted"] == 0, "缺值不该发请求"
    assert "缺少变量" in out["err"] and "风格" in out["err"], out
    assert "主题" not in out["err"].split("：")[1], "已填的那个不点名"
    assert out["filled"] == "山影", "已填内容在输入框里（不清空）"
    assert out["focusId"] == "风格", "焦点跳到第一个缺项"
    assert out["inputStillHasValue"] == "山影", "重绘后已填的那个仍在输入框里"


def test_use_panel_generate_busy_then_result_then_adopt() -> None:
    """§4.5：生成两态（进行中「正在生成…」→ 完成出图 + 存为素材/重新生成）。"""
    out = _run(r"""
const rec=mkRec('a','A','没有变量');
api.PM.sel='a';api.pe(rec);
let release=null;
global.postJSON=(path,body)=>{
  if(path==='/api/action/generate_image')return new Promise(r=>{
    release=()=>r({url:'/api/media/preview?id=0123456789abcdef',model:'M',size:'1024x1024'});});
  if(path==='/api/action/adopt_generated')return Promise.resolve({ok:true,dedup:false});
  return Promise.resolve({});
};
const p=api.pg();
setTimeout(()=>{
  const busy=el('pm-use-body').innerHTML;
  release();
  p.then(()=>{
    const done=el('pm-use-body').innerHTML;
    console.log(JSON.stringify({busy:busy, done:done}));
  });
},10);
""")
    assert "正在生成" in out["busy"] and "3–30 秒" in out["busy"], "进行中态有可读等待文案"
    assert "正在生成" not in out["done"], "完成后等待文案消失"
    assert "pm-adopt" in out["done"] and "pm-regen" in out["done"], "完成态：存为素材 + 重新生成"
    assert "0123456789abcdef" in out["done"], "出图 URL 进 <img src>"


def test_use_panel_adopt_posts_preview_id_from_url() -> None:
    """「存为素材」把预览 id（URL 的 id 段）发给 adopt_generated，成功后清预览。"""
    out = _run(r"""
const rec=mkRec('a','A','没有变量');
api.PM.sel='a';api.pe(rec);
let seen=null;
global.postJSON=async(path,body)=>{
  if(path==='/api/action/generate_image')
    return {url:'/api/media/preview?id=fedcba9876543210',model:'M',size:'1:1'};
  if(path==='/api/action/adopt_generated'){seen=body;return {ok:true,dedup:true};}
  return {};
};
(async()=>{
  await api.pg();                       // 先出预览（真链路：生成 → 完成态）
  const done=el('pm-use-body').innerHTML;
  await api.padr();                     // 再「存为素材」
  console.log(JSON.stringify({seen:seen,done:done,after:el('pm-use-body').innerHTML}));
})();
""")
    assert out["seen"]["preview_id"] == "fedcba9876543210", "从预览 URL 取 id"
    assert out["seen"]["confirm"] is True, "写动作恒带 confirm（人审闸门）"
    assert "pm-adopt" in out["done"], "生成完成态先出「存为素材」"
    assert "pm-adopt" not in out["after"], "采纳后清掉预览（避免重复采纳同一个）"


# ── W2 §4.7 素材库两处入口（2026-11-30）：挑选模式 + 从预览存为提示词 ──────


def test_pick_mode_banner_and_click_applies_instead_of_selecting() -> None:
    """§4.7 入口一：?gen=1 进挑选模式——横幅显式，点整行走「用这条」而非切记录。"""
    out = _run(r"""
api.PM.pick='1'; api.psub();
const bar=el('pm-pick');
const shown=!bar.hidden;
let applied=null, opened=0;
global.getJSON=async(p)=>{
  if(p.indexOf('/api/prompt?id=')===0)return {record:mkRec(decodeURIComponent(p.split('id=')[1]),'T','无变量的正文')};
  return {items:[]};
};
api.applyFromLib=async(id)=>{applied=id;};
api.sw=async()=>{opened++;};
// 列表点整行（#pm-list 的委托处理器在开启挑选后才读 PM.pick）
api.PM.pick='1';
fire(QA('#pm-list [data-pid]')[0]||document.createElement('button'),'click');
console.log(JSON.stringify({shown:shown,txt:bar.querySelector('span').textContent,applied:applied,opened:opened}));
""")
    assert out["shown"] is True, "挑选模式要有显式横幅"
    assert "挑一条" in out["txt"], "横幅要说明此刻点一条会发生什么"


def test_apply_from_lib_refuses_variable_prompt_and_passes_plain_one() -> None:
    """§4.7/§5：带未填变量 → 可读提示（先去「使用」填值）；无变量 → 交给素材库生成面板。

    「交给」= 待用位 `state.gen.fromLib={id, body, size, profile}` + 跳转，**不调素材库的
    函数、也不替它写面板状态**（画幅/档案由素材库自己的入口落进面板）：上一版在这里
    直调 `matPart`/`gPaint`（material 视图的函数），架构门
    `test_rule_v1_no_cross_view_function_misplacement` 变红，且首访时素材库骨架
    未注入、直调会落在空 DOM 上。开面板/填框归 `VAPI.material.enter → gFromLib`
    （见 test_material_enter_consumes_carrier_and_fills_gen_panel）。带 id 是为了让
    素材库按记录路径发（统计/溯源/负向挂在记录上，评审 2026-11-30）。
    """
    out = _run(r"""
let toasts=[]; global.toast=(m)=>toasts.push(m);
if(!global.state.gen)global.state.gen={size:'1024x1024',profile:''};   // 素材库生成面板的状态面
let hash='';
global.location={set hash(v){hash=v;},get hash(){return hash;}};
let matCalls=[]; global.matPart=(n)=>{matCalls.push(n);return Promise.resolve();};   // 间谍：本视图不该调它
global.getJSON=async(p)=>{
  const id=decodeURIComponent(String(p).split('id=')[1]||'');
  if(id==='v')return {record:mkRec('v','V','带{{主题}}的正文')};
  return {record:mkRec('p','P','无变量的正文',{params:{size:'16:9',profile:'fluxbox'}})};
};
api.PM.pick='1';
(async()=>{
  // 1) 带变量 → 拒绝并给出可读原因，不改跳转
  await api.applyFromLib('v');
  const refuse={toasts:toasts.slice(),hash:hash};
  // 2) 无变量 → 留下 {id, 正文, 画幅, 档案} 并跳素材库
  await api.applyFromLib('p');
  console.log(JSON.stringify({refuse:refuse,hash2:hash,size:state.gen.size,
    body:state.gen.fromLib,profile:state.gen.profile,matCalls:matCalls,pick:api.PM.pick}));
})();
""")
    assert out["refuse"]["hash"] == "", "带变量时不跳转（先让用户填值）"
    assert any("变量" in m and "使用" in m for m in out["refuse"]["toasts"]), out["refuse"]
    assert out["hash2"] == "#material", "无变量时跳回素材库"
    assert out["body"] == {"id": "p", "body": "无变量的正文", "size": "1536x864",
                           "profile": "fluxbox"}, \
        "待用位带记录 id、正文、画幅（比例 → 像素档）与档案"
    assert out["size"] == "1024x1024" and out["profile"] == "", \
        "提示词视图不替素材库写面板状态（落面板归素材库路由入口）"
    assert out["pick"] == "", "挑中即退出挑选模式（下次进提示词视图不再「点整行=用这条」）"
    assert out["matCalls"] == [], "提示词视图不调素材库的函数（开面板/填框归素材库路由入口）"


def test_material_enter_consumes_carrier_and_fills_gen_panel() -> None:
    """§4.7 入口一的另一半（素材库侧）：路由入口读到待用位 → 载媒体子文件 → 开面板填框。

    走的是真 `VAPI.material.enter`：prompts 跳 `#material` 后就是它（此时骨架已注入）。
    顺带验两件容易漏的：旧预览与在途请求作废（换了正文，上一张图不再对应）；
    叠放同列的抽屉/综合面板收掉（与「AI 生成图」入口同一手势）。记下记录 id/原文与
    画幅/档案（记录没指定档案时置空 → 落到 media_default，不沿用面板上次选的）。
    """
    out = _run_material(r"""
const parts=[]; global.matPart=(n)=>{parts.push(n);return Promise.resolve();};
global.state={settings:{ai:{media:{profiles:{fluxbox:{model:'M',configured:true},pencil:{model:'P',configured:true}},default:'pencil'}}},
  gen:{size:'1024x1024',profile:'pencil',st:'',err:'',
       pv:{preview_id:'fedcba9876543210',url:'/api/media/preview?id=fedcba9876543210',model:'M',provider:'P'}}};
global.state.gen.fromLib={id:'shan-shui',body:'一条挑来的正文',size:'1536x1024',profile:'fluxbox'};
el('mat-drawer').hidden=false; el('syn-panel').hidden=false;   // 离开素材库前留着开的
api.arm(); const n0=api.gen().n;                               // 一条在途的旧请求
(async()=>{
  await api.enter({params:new Map()});                         // #material 的路由入口
  const first={pid:state.gen.pid,pbody:state.gen.pbody,profile:state.gen.profile,size:state.gen.size,
    chips:QA('.gen-cfg .chip').map(c=>c.classList.contains('is-active'))};
  // 记录没指定档案/画幅：面板不沿用上次的（fluxbox / 1536x1024），落到 media_default 与缺省档
  state.gen.fromLib={id:'no-prof',body:'没指定档案的正文',size:'',profile:''};
  await api.enter({params:new Map()});
  const g=api.gen();
  console.log(JSON.stringify({parts:parts,body:el('gen-prompt').value,fromLib:state.gen.fromLib,
    panel:el('gen-panel').hidden,drawer:el('mat-drawer').hidden,syn:el('syn-panel').hidden,
    result:el('gen-result').innerHTML,st:state.gen.st,pv:state.gen.pv,
    chips:QA('.gen-cfg .chip').map(c=>c.classList.contains('is-active')),
    profile:state.gen.profile,options:el('gen-profile').innerHTML,first:first,
    second:{pid:state.gen.pid,pbody:state.gen.pbody,profile:state.gen.profile,size:state.gen.size},
    nBumped:g.n===n0+2,aborted:g.ab.signal.aborted}));
})();
""")
    assert out["parts"] == ["media", "media"], "入口自己经 matPart 载媒体子文件（gFromLib 在那里）"
    assert out["first"] == {"pid": "shan-shui", "pbody": "一条挑来的正文", "profile": "fluxbox",
                            "size": "1536x1024", "chips": [False, True]}, \
        "记下记录 id/原文；记录的档案与画幅落到面板（3:2 芯片亮）"
    assert out["body"] == "没指定档案的正文", "挑来的正文填进画面描述"
    assert out["fromLib"] is None, "待用位用完即清（下次进素材库不再重放）"
    assert out["second"]["profile"] == "pencil" and out["second"]["size"] == "1024x1024", \
        "记录没指定档案 → 落到 media_default（与「使用」同口径）；没给画幅 → 面板原值"
    assert out["panel"] is False, "生成面板打开"
    assert out["drawer"] is True and out["syn"] is True, "叠放同列的抽屉/综合面板收掉"
    assert out["result"] == "" and out["pv"] is None and out["st"] == "", \
        "换了正文，旧预览不再挂着（否则「存为素材」存的是上一条提示词的图）"
    assert out["chips"] == [True, False], "画幅芯片跟着记录没给画幅时的面板原值（1:1）走"
    assert out["profile"] == "pencil" and 'value="pencil" selected' in out["options"], \
        "档案下拉选中落到的 media_default"
    assert out["nBumped"] is True and out["aborted"] is True, \
        "在途的旧请求作废（序号守卫 + 取消），迟到响应不会盖掉新正文"


def test_material_enter_without_carrier_keeps_panel_closed_and_media_lazy() -> None:
    """没有待用位时路由入口不多做事：不载媒体子文件（首触才载的不变量）、面板仍关。"""
    out = _run_material(r"""
const parts=[]; global.matPart=(n)=>{parts.push(n);return Promise.resolve();};
global.state={settings:{ai:{media:{profiles:{}}}},gen:{size:'1024x1024',profile:''}};
(async()=>{
  await api.enter({params:new Map()});
  console.log(JSON.stringify({parts:parts,panel:el('gen-panel').hidden,body:el('gen-prompt').value}));
})();
""")
    assert out["parts"] == [], "普通进入素材库不该为了生成面板预载媒体子文件"
    assert out["panel"] is True and out["body"] == "", "面板照旧关着，描述框不被改写"


def test_gen_to_lib_posts_preview_and_offers_jump_to_new_prompt() -> None:
    """§4.7 入口二：预览图下「存为提示词」→ prompt_from_preview → 可跳转的成功提示。

    在途防重（按钮置灰到请求结束）；失败给可读原因且不带跳转。
    """
    out = _run_material(r"""
let posts=[],toasts=[],hash='';
global.postJSON=async(p,b)=>{posts.push([p,b]);return {ok:true,id:'shan-shui-7f3a',version:1};};
global.toast=(m,k,a)=>toasts.push({m:m,k:k,label:a?a.label:null,fn:a?a.fn:null});
global.location={set hash(v){hash=v;},get hash(){return hash;}};
global.state={settings:{ai:{media:{profiles:{fluxbox:{model:'M',configured:true}},default:'fluxbox'}}},
  gen:{size:'1024x1024',profile:'fluxbox',st:'',pv:{preview_id:'0123456789abcdef',
    url:'/api/media/preview?id=0123456789abcdef',model:'M',provider:'P'}}};
(async()=>{
  api.gPaint();
  const btn=el('gen-tolib');
  const underPreview=!!el('gen-result').querySelector('img')&&btn.textContent==='存为提示词';
  btn.onclick();                       // 浏览器里置灰的按钮不再派发，所以只点一次
  const midDisabled=btn.disabled;
  await tick(); await tick();
  const ok=toasts[toasts.length-1]; ok.fn();          // 点「去提示词库」
  const after=hash;
  global.postJSON=async()=>{throw Error('预览已过期，请重新生成');};
  el('gen-tolib').onclick(); await tick(); await tick();
  const bad=toasts[toasts.length-1];
  console.log(JSON.stringify({underPreview:underPreview,posts:posts,midDisabled:midDisabled,
    ok:{m:ok.m,k:ok.k,label:ok.label},jump:after,
    bad:{m:bad.m,k:bad.k,label:bad.label},reEnabled:el('gen-tolib').disabled===false}));
})();
""")
    assert out["underPreview"] is True, "「存为提示词」挂在预览图下（与存为素材/重新生成同排）"
    assert out["posts"] == [["/api/action/prompt_from_preview",
                             {"preview_id": "0123456789abcdef", "confirm": True}]], out["posts"]
    assert out["midDisabled"] is True, "在途防重：请求结束前按钮置灰"
    assert out["ok"]["k"] == "success" and "shan-shui-7f3a" in out["ok"]["m"], out["ok"]
    assert out["ok"]["label"] == "去提示词库", "成功提示带跳转动作"
    assert out["jump"] == "#prompts?pick=shan-shui-7f3a", "跳过去落在刚存的那条上"
    assert out["bad"]["k"] == "error" and "预览已过期" in out["bad"]["m"], out["bad"]
    assert out["bad"]["label"] is None, "失败提示不带跳转"
    assert out["reEnabled"] is True, "失败后按钮恢复可点"


# ── W2 评审修正（2026-11-30，端到端场景 6）：负向提示的一句说明 ──────


def test_use_panel_shows_negative_hint_from_backend_policy() -> None:
    """场景 6：当前版带负向文本且后端判定「不支持」→ 使用面板显示后端的 hint 原文。

    前端不拼文案（dialects.py 的话原样显示）；判定「支持」或记录没有负向时不显示——
    没有取舍就不该有解释。
    """
    out = _run(r"""
const HINT='当前模型不支持负向提示：负向内容会保存，但不会随请求发送。请把不想要的东西改写成正向描述。';
const rec=mkRec('a','A','没有变量的正文'); rec.versions[0].negative='水印, 模糊';
rec._neg={send:false,dialect:'flux',negative:'unsupported',hint:HINT};
api.PM.sel='a'; api.pe(rec);
const shown=el('pm-neg-hint')?el('pm-neg-hint').textContent:null;
rec._neg={send:true,dialect:'x',negative:'supported',hint:''}; api.pe(rec);
const whenSent=!!el('pm-neg-hint');
rec._neg={send:false,dialect:'flux',negative:'unsupported',hint:HINT};
rec.versions[0].negative='  ';
api.pe(rec);
console.log(JSON.stringify({shown:shown,whenSent:whenSent,noNegative:!!el('pm-neg-hint')}));
""")
    assert out["shown"] == (
        "当前模型不支持负向提示：负向内容会保存，但不会随请求发送。请把不想要的东西改写成正向描述。"
    ), "说明文案=后端 hint 原文"
    assert out["whenSent"] is False, "方言判定支持时不显示（负向会随请求发出去）"
    assert out["noNegative"] is False, "记录没有负向文本时不显示"


def test_op_carries_negative_policy_from_detail() -> None:
    """读详情时把 `negative_policy` 挂在记录上（内存字段，不随保存载荷回传）。"""
    out = _run(r"""
const full=mkRec('x','X','正文');
global.getJSON=async(p)=>({record:full,negative_policy:{send:false,dialect:'flux',negative:'unsupported',hint:'H'}});
(async()=>{ await api.op('x');
  console.log(JSON.stringify({sel:api.PM.sel,neg:api.PM.rec&&api.PM.rec._neg})); })();
""")
    assert out["sel"] == "x"
    assert out["neg"] == {"send": False, "dialect": "flux", "negative": "unsupported", "hint": "H"}


# ── 独立评审修正（2026-11-30）：统计不重复 / 变量名含特殊字符 / 挑词走记录路径 ──────


def test_use_panel_slot_names_with_html_special_chars_work() -> None:
    """评审：变量名含 & < > " ' 时使用面板永远报缺值——pvRender 曾在转义后的 HTML 上匹配。

    缺陷现场：`E(body)` 先把正文转义，「R&D team」成了「R&amp;D team」，与 ss()/
    data-pvslot 的原名永远对不上。现在在原文上切分；垫片也换成真 esc + 实体解码。
    """
    names = ["R&D team", "Q&A", "a<b", 'say "hi"', "it's"]
    out = _run(r"""
const names=["R&D team","Q&A","a<b",'say "hi"',"it's"];
const body=names.map(n=>'{{'+n+'}}').join('，');
const rec=mkRec('a','A',body); rec.slots={}; names.forEach(n=>{rec.slots[n]={label:n};});
api.PM.sel='a'; api.pe(rec);
const fieldNames=QA('#pm-use-body [data-pvslot]').map(x=>x.getAttribute('data-pvslot'));
let posted=0,lastBody=null;
global.postJSON=async(p,b)=>{posted++;lastBody=b;
  return {url:'/api/media/preview?id=0123456789abcdef',model:'M'};};
global.getJSON=async(p)=>({record:rec,negative_policy:{send:false,hint:''}});
(async()=>{
  await api.pg();                       // 留空提交
  const errTxt=el('pm-use-body').querySelector('.pm-err').textContent;
  const invalid=QA('#pm-use-body [data-pvslot]').map(x=>x.getAttribute('aria-invalid'));
  const focus=document.activeElement&&document.activeElement.getAttribute('data-pvslot');
  QA('#pm-use-body [data-pvslot]').forEach((x,i)=>{x.value='值'+i;api.pvTyped({target:x});});
  // 顺序取 innerHTML（垫片的 textContent 把文本节点排在子元素之前，不保留交错顺序）
  const rendered=el('pm-render').innerHTML;
  await api.pg();                       // 填值后提交
  console.log(JSON.stringify({fieldNames:fieldNames,errTxt:errTxt,invalid:invalid,focus:focus,
    rendered:rendered,posted:posted,values:lastBody.values,
    stillInvalid:QA('#pm-use-body [aria-invalid]').length}));
})();
""")
    assert out["fieldNames"] == names, "填值框按原变量名寻址"
    assert out["errTxt"] == "缺少变量：" + "、".join(names), "缺值文案是原名（不是 &amp; 实体）"
    assert out["invalid"] == ["true"] * 5, "缺值的框全部标 aria-invalid（§4.5 红框）"
    assert out["focus"] == names[0], "焦点落到第一个缺项"
    assert out["rendered"] == "".join(
        f'<span class="pm-slot">值{i}</span>' + ("，" if i < 4 else "") for i in range(5)
    ), "预览块按原名替换，文本段原位保留"
    assert out["posted"] == 1 and out["values"] == {n: f"值{i}" for i, n in enumerate(names)}, \
        "第一次留空不发请求；填值后 values 的键是原名"
    assert out["stillInvalid"] == 0, "通过后红框清掉"


def test_missing_slot_name_is_reported_once_for_repeated_placeholder() -> None:
    """同一变量重复出现时缺值只点名一次（列表按出现序去重）。"""
    out = _run(r"""
const rec=mkRec('a','A','{{主题}} 和 {{主题}}');
rec.slots={'主题':{label:'文章主题'}};
api.PM.sel='a'; api.pe(rec);
let posted=0; global.postJSON=async()=>{posted++;return {};};
(async()=>{
  await api.pg();
  const err=el('pm-use-body').querySelector('.pm-err');
  console.log(JSON.stringify({posted:posted,err:err?err.textContent:'',
    fields:QA('#pm-use-body [data-pvslot]').length}));
})();
""")
    assert out == {"posted": 0, "err": "缺少变量：文章主题", "fields": 1}


def test_use_panel_shows_profile_model_in_title() -> None:
    """§4.5：标题旁显示当前档案对应的模型名（记录的档案 → media_default → 未配置）。"""
    out = _run(r"""
global.state={settings:{ai:{media:{profiles:{fluxbox:{model:'FLUX.1-schnell'},pencil:{model:'P'}},default:'pencil'}}}};
const rec=mkRec('a','A','正文',{params:{profile:'fluxbox'}}); api.PM.sel='a'; api.pe(rec);
const m1=el('pm-use-model').textContent;
rec.params={}; api.pe(rec); const m2=el('pm-use-model').textContent;
global.state.settings.ai.media.profiles={}; api.pe(rec); const m3=el('pm-use-model').textContent;
console.log(JSON.stringify({m1:m1,m2:m2,m3:m3}));
""")
    assert out == {"m1": "FLUX.1-schnell", "m2": "P", "m3": "未配置媒体档案"}


def test_use_panel_preview_caption_has_model_and_size() -> None:
    """§4.5：图下一行标注模型与画幅——画幅来自 generate_image 出参（此前恒为空）。"""
    out = _run(r"""
let n=0; global.postJSON=async()=>{n++;return n===1
  ?{url:'/api/media/preview?id=0123456789abcdef',model:'M',size:'1536x864'}
  :{url:'/api/media/preview?id=0123456789abcdef',model:'M'};};
global.getJSON=async(p)=>({record:api.PM.rec,negative_policy:{send:false,hint:''}});
const rec=mkRec('a','A','没有变量'); api.PM.sel='a'; api.pe(rec);
(async()=>{
  await api.pg(); const c1=el('pm-use-body').querySelector('figcaption');
  const first={tag:c1.tag,txt:c1.textContent};
  api.PV.img=null; await api.pg();
  console.log(JSON.stringify({first:first,second:el('pm-use-body').querySelector('figcaption').textContent}));
})();
""")
    assert out["first"] == {"tag": "figcaption", "txt": "M · 1536x864"}
    assert out["second"] == "M", "出参没有 size 时不留悬空的分隔符"


def test_padr_in_flight_guard_blocks_double_submit() -> None:
    """评审：提示词视图「存为素材」无在途防重——连点只发一次，在途时按钮置灰。"""
    out = _run(r"""
let posts=[],release=null;
global.postJSON=(p,b)=>{
  if(p==='/api/action/adopt_generated'){posts.push(b);
    return new Promise(r=>{release=()=>r({ok:true,dedup:false});});}
  return Promise.resolve({url:'/api/media/preview?id=0123456789abcdef',model:'M',size:''});};
global.getJSON=async(p)=>({record:api.PM.rec,negative_policy:{send:false,hint:''}});
const rec=mkRec('a','A','没有变量'); api.PM.sel='a'; api.pe(rec);
(async()=>{
  await api.pg();                          // 先出预览（走真链路）
  const p1=api.padr(),p2=api.padr();      // 连点
  const mid={posts:posts.length,disabled:el('pm-adopt').disabled};
  release(); await p1; await p2; await tick();
  console.log(JSON.stringify({mid:mid,total:posts.length,
    adoptBtnGone:!el('pm-adopt'),genBtnBack:!!el('pm-gen')}));
})();
""")
    assert out["mid"] == {"posts": 1, "disabled": True}, "第二次点击被挡下；在途时按钮置灰"
    assert out["total"] == 1
    assert out["adoptBtnGone"] is True and out["genBtnBack"] is True, \
        "成功后清预览（回到「生成预览」）"


def test_usage_tab_refreshes_after_generate_and_adopt() -> None:
    """§4.4：生成/采纳后重拉记录——用法页数字、按版本拆行与最近使用时间跟着动；
    编辑器表单不重绘（未保存的改动还在）。"""
    out = _run(r"""
let gets=[];
const rec=mkRec('a','A','没有变量',{stats:{previewed:0,adopted:0,last_used_at:'',versions:{}}});
let fresh=null;
global.getJSON=async(p)=>{gets.push(p);return {record:fresh,negative_policy:{send:false,hint:''}};};
global.postJSON=async(p)=>p==='/api/action/generate_image'
  ?{url:'/api/media/preview?id=0123456789abcdef',model:'M',size:'1024x1024'}:{ok:true};
api.PM.sel='a'; api.pe(rec); api.tb('use');
(async()=>{
  const before=el('pm-tp-use').textContent;
  type('pm-f-body','还没保存的改动'); const bodyNode=el('pm-f-body');
  fresh=JSON.parse(JSON.stringify(rec));
  fresh.stats={previewed:1,adopted:0,last_used_at:'2026-11-30T12:00:00',
    versions:{'1':{previewed:1,adopted:0}}};
  await api.pg();
  const afterGen=el('pm-tp-use').textContent;
  fresh=JSON.parse(JSON.stringify(rec));
  fresh.stats={previewed:1,adopted:1,last_used_at:'2026-11-30T12:01:00',
    versions:{'1':{previewed:1,adopted:1}}};
  await api.padr();
  console.log(JSON.stringify({before:before,afterGen:afterGen,
    afterAdopt:el('pm-tp-use').textContent,gets:gets.length,
    formKept:el('pm-f-body')===bodyNode&&el('pm-f-body').value,adopted:api.PM.rec.stats.adopted}));
})();
""")
    assert "还没用过" in out["before"] and "按版本" not in out["before"]
    assert "预览 1 · 采纳 0" in out["afterGen"] and "2026-11-30 12:00:00" in out["afterGen"], out
    assert "预览 1 · 采纳 1" in out["afterAdopt"] and "2026-11-30 12:01:00" in out["afterAdopt"]
    assert out["gets"] == 2, "生成与采纳后各重拉一次记录详情"
    assert out["formKept"] == "还没保存的改动", "重拉不重绘编辑器表单（未保存的改动还在）"
    assert out["adopted"] == 1, "内存里的记录换成了新统计"


def test_usage_tab_lists_per_version_breakdown_newest_first() -> None:
    """§4.4「按版本的预览/采纳拆行」：只列有计数过的版本，新—旧。"""
    out = _run(r"""
const rec=mkRec('a','A','v3 正文');
rec.versions=[{v:1,body:'v1'},{v:2,body:'v2'},{v:3,body:'v3 正文'}]; rec.active=3;
rec.stats={previewed:5,adopted:2,last_used_at:'2026-11-30T12:00:00',
  versions:{'1':{previewed:4,adopted:2},'3':{previewed:1,adopted:0}}};
api.PM.sel='a'; api.pe(rec); api.tb('use');
console.log(JSON.stringify({rows:QA('#pm-tp-use .pm-vrow').map(r=>r.textContent)}));
""")
    assert out["rows"] == ["v3预览 1 · 采纳 0", "v1预览 4 · 采纳 2"], "v2 没用过不列；新版本在前"


def test_gen_go_uses_record_path_until_text_is_edited() -> None:
    """评审：素材库挑自库里的提示词 → 带 prompt_id 发（统计/溯源/负向挂在记录上）；
    改过正文就是手写生成；空文本不发。"""
    out = _run_material(r"""
let sent=[];
global.fetch=(url,opt)=>{sent.push(JSON.parse(opt.body));return new Promise(()=>{});};   // 挂起：只看请求体
global.state={settings:{ai:{media:{profiles:{fluxbox:{model:'M',configured:true}},default:'fluxbox'}}},
  gen:{size:'1536x1024',profile:'fluxbox',st:'',pid:'shan-shui',pbody:'一条挑来的正文'}};
el('gen-prompt').value='一条挑来的正文'; api.gGo();
el('gen-prompt').value='改过的正文'; api.gGo();
el('gen-prompt').value=''; const before=sent.length; api.gGo();
console.log(JSON.stringify({sent:sent,emptyNoPost:sent.length===before}));
""")
    assert out["sent"][0] == {"prompt_id": "shan-shui", "values": {}, "size": "1536x1024",
                              "confirm": True, "profile": "fluxbox"}
    assert out["sent"][1] == {"prompt": "改过的正文", "size": "1536x1024",
                              "confirm": True, "profile": "fluxbox"}
    assert out["emptyNoPost"] is True and len(out["sent"]) == 2


def test_gen_adopt_in_flight_guard_blocks_double_submit() -> None:
    """评审：素材库「存为素材」连点只发一次；在途时按钮置灰；成功后清预览。"""
    out = _run_material(r"""
let posts=[],release=null;
global.postJSON=(p,b)=>{posts.push([p,b]);
  return new Promise(r=>{release=()=>r({ok:true,dedup:false});});};
global.toast=()=>{};
global.state={settings:{ai:{media:{profiles:{fluxbox:{model:'M',configured:true}},default:'fluxbox'}}},
  gen:{size:'1024x1024',profile:'fluxbox',st:'',pv:{preview_id:'0123456789abcdef',url:'/x',model:'M',provider:'P'}}};
api.gPaint();
(async()=>{
  el('gen-ok').onclick(); el('gen-ok').onclick();        // 连点
  const mid={posts:posts.length,disabled:el('gen-ok').disabled};
  release(); await tick(); await tick();
  console.log(JSON.stringify({mid:mid,total:posts.length,pv:state.gen.pv,ad:state.gen.ad||0}));
})();
""")
    assert out["mid"] == {"posts": 1, "disabled": True}, out
    assert out["total"] == 1 and out["pv"] is None and out["ad"] == 0


def test_gen_to_lib_existing_prompt_is_not_duplicated() -> None:
    """评审：预览来自库里的记录时，「存为提示词」回已有记录（existing）——不建重复的 history。"""
    out = _run_material(r"""
let posts=[],toasts=[],hash='';
global.postJSON=async(p,b)=>{posts.push(b);
  return {ok:true,id:'shan-shui',version:2,title:'山水',existing:true};};
global.toast=(m,k,a)=>toasts.push({m:m,k:k,label:a?a.label:null,fn:a?a.fn:null});
global.location={set hash(v){hash=v;},get hash(){return hash;}};
global.state={settings:{ai:{media:{profiles:{fluxbox:{model:'M',configured:true}},default:'fluxbox'}}},
  gen:{size:'1024x1024',profile:'fluxbox',st:'',pv:{preview_id:'0123456789abcdef',
    url:'/api/media/preview?id=0123456789abcdef',model:'M',provider:'P'}}};
(async()=>{
  api.gPaint(); el('gen-tolib').onclick(); await tick(); await tick();
  toasts[0].fn();
  console.log(JSON.stringify({m:toasts[0].m,k:toasts[0].k,label:toasts[0].label,jump:hash,posts:posts}));
})();
""")
    assert out["m"] == "已在提示词库里：山水" and out["k"] == "success"
    assert out["label"] == "去提示词库" and out["jump"] == "#prompts?pick=shan-shui"


def test_material_drawer_shows_prompt_provenance_for_library_generated_image() -> None:
    """评审：场景 3 末步「素材详情能看到 prompt_id」要在抽屉里看得到——记录 id（深链回
    提示词库）+ 版本 + 当时的填值；手写生成的图没有这一行。"""
    out = _run_drawer(r"""
const mat={id:'m1',type:'image',title:'青黛山影',license:'AI-GENERATED',origin:{},triage:{},
  fetched_at:'2026-11-30T10:00:00',
  payload:{meta:{ai_generated:true,prompt:'一张关于{{主题}}的插画',provider:'fluxbox',model:'M',
    generated_at:'2026-11-30T10:00:00',prompt_id:'shan-shui',prompt_version:2,values:{'主题':'远山与晨雾'}}}};
api.paint({material:mat,cascade:[]});
const link=QA('#mat-drawer-body .bk-line a')[0];
const fromLib={href:link.getAttribute('href'),txt:link.textContent,
  html:el('mat-drawer-body').innerHTML};
api.paint({material:{id:'m2',type:'image',title:'手写',origin:{},triage:{},
  payload:{meta:{ai_generated:true,prompt:'x'}}},cascade:[]});
console.log(JSON.stringify({fromLib:fromLib,
  handwrittenLines:QA('#mat-drawer-body .bk-line').length}));
""")
    assert out["fromLib"]["href"] == "#prompts?pick=shan-shui", "记录 id 是深链，点了回提示词库那一条"
    assert out["fromLib"]["txt"] == "shan-shui · v2"
    assert ('<p class="drawer-meta bk-line">提示词 <a href="#prompts?pick=shan-shui">'
            'shan-shui · v2</a> · 主题：远山与晨雾</p>') in out["fromLib"]["html"], out["fromLib"]
    assert out["handwrittenLines"] == 0, "手写生成的图不显示提示词来源行"


# ── 第二轮独立评审修正（2026-11-30）：注入面 / 画幅 / busy 卡死 / 尾空白 / 取消选中 / 原型键 ──


def test_list_aria_label_escapes_title_in_both_modes() -> None:
    """列表项的 aria-label 两个分支都转义标题（评审 R2-1）。

    缺陷现场：非挑选模式直接拼未转义的 r.title，标题 `x"><img …>` 会让列表里真的
    出现一个 <img> 节点（标题可来自「存为提示词」对 AI 生成预览的回填）。
    """
    payload = 'x"><img src=x onerror=alert(1)>'
    out = _run(r"""
const title=%s;
api.PM.loaded=true; api.PM.fail=''; api.PM.pick='';
api.PM.items=[{id:'t1',kind:'image',title:title,starred:false,tags:[],version:1,stats:{},updated_at:'',excerpt:''}];
api.pl();
const browse={html:el('pm-list').innerHTML,
  label:el('pm-list').querySelector('[data-pid]').getAttribute('aria-label')};
api.PM.pick='1'; api.pl();
const pick={html:el('pm-list').innerHTML,
  label:el('pm-list').querySelector('[data-pid]').getAttribute('aria-label')};
api.PM.pick='';
console.log(JSON.stringify({browse:browse,pick:pick,title:title}));
""" % json.dumps(payload, ensure_ascii=False))
    esc = (payload.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
           .replace('"', "&quot;"))
    for mode, expect in (("browse", payload), ("pick", f"用「{payload}」生成")):
        assert "<img" not in out[mode]["html"], f"{mode} 分支把标题当标签解析了"
        assert out[mode]["label"] == expect, out[mode]["label"]
    assert 'aria-label="' + esc + '"' in out["browse"]["html"], "普通模式：label 转义后写进属性"
    assert 'aria-label="用「' + esc + '」生成"' in out["pick"]["html"], "挑选模式：同一份转义"


def test_lib_pixel_size_is_kept_not_forced_to_default() -> None:
    """评审 R2-2：回填记录的 params.size 是像素串——挑进素材库不能被静默改成 1:1。"""
    out = _run(r"""
if(!global.state.gen)global.state.gen={size:'1024x1024',profile:''};
let hash='';
global.location={set hash(v){hash=v;},get hash(){return hash;}};
global.getJSON=async(p)=>({record:mkRec('px','PX','像素画幅',{params:{size:'1536x1024',profile:'qwen-box'}})});
api.PM.pick='1';
(async()=>{ await api.applyFromLib('px');
  const px=JSON.parse(JSON.stringify(state.gen.fromLib));
  global.getJSON=async(p)=>({record:mkRec('ratio','R','比例画幅',{params:{size:'16:9'}})});
  await api.applyFromLib('ratio');
  const ratio=JSON.parse(JSON.stringify(state.gen.fromLib));
  global.getJSON=async(p)=>({record:mkRec('junk','J','表外',{params:{size:'4:3'}})});
  await api.applyFromLib('junk');
  const junk=JSON.parse(JSON.stringify(state.gen.fromLib));
  console.log(JSON.stringify({px:px,ratio:ratio,junk:junk}));
})();
""")
    assert out["px"]["size"] == "1536x1024", "像素画幅原样带过（否则请求 size 覆盖记录默认）"
    assert out["ratio"]["size"] == "1536x864", "比例仍查表"
    assert out["junk"]["size"] == "", "表外取值置空（由素材库入口落到缺省档），不原样发"


def test_generate_busy_clears_when_list_reload_advances_nav_generation() -> None:
    """评审 R2-3：生成在途时列表重载/星标推进 PM.gen，响应到达仍要收尾（busy 不能卡死）。

    缺陷现场：守卫用 PM.gen（记录导航代际），点一次星标就会让本记录的有效响应早退、
    PV.busy 停在 1，面板永远「正在生成」且后续点击零请求。
    """
    out = _run(r"""
const rec=mkRec('a','A','没有变量的正文');
const items=[{id:'a',kind:'image',title:'A',starred:false,tags:[],version:1,
  stats:{},updated_at:'',excerpt:'x',slots:[]}];
global.getJSON=async function(p){
  if(p.indexOf('/api/prompts?')===0)return {items:items,total:1};
  return {record:rec,negative_policy:{send:false,hint:''}};
};
let release=null, posts=0;
global.postJSON=function(p,b){
  if(p==='/api/action/generate_image'){posts++;
    return new Promise(function(r){release=function(){
      r({url:'/api/media/preview?id=0123456789abcdef',model:'M',size:'1024x1024'});};});}
  return Promise.resolve({ok:true});
};
const guard=setTimeout(function(){      // 兜底：不让用例无声挂死（没跑到末尾就显式报错）
  console.log(JSON.stringify({stalled:true,busy:api.PV.busy,
    stars:QA('#pm-list [data-pstar]').length}));
},3000);
(async function(){
  await VAPI.prompts.enter({params:new URLSearchParams('')});
  const p=api.pg();
  fire(QA('#pm-list [data-pstar]')[0],'click');            // 星标 → ld → op → ++PM.gen
  await tick(); await tick(); await tick();
  const mid={busy:api.PV.busy,html:el('pm-use-body').innerHTML.indexOf('正在生成')>=0};
  release(); await p; await tick(); await tick();
  const done={busy:api.PV.busy,img:el('pm-use-body').innerHTML.indexOf('<img')>=0,
    gen:el('pm-use-body').innerHTML.indexOf('pm-gen')>=0};
  const before=posts; api.pg();   // 不 await：请求体同步发出，响应由替身挂着
  clearTimeout(guard);            // 最后那次请求故意挂着（只验「又能发出去」）
  console.log(JSON.stringify({mid:mid,done:done,regen:posts-before}));
})().catch(function(e){clearTimeout(guard);console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "stalled" not in out and "threw" not in out, out
    assert out["mid"]["busy"] == 1 and out["mid"]["html"] is True, "在途时确实是进行中态"
    assert out["done"] == {"busy": 0, "img": True, "gen": False}, (
        "响应到达就收尾：busy 复位、出图、回到存为素材/重新生成"
    )
    assert out["regen"] == 1, "之后还能再生成（不被 busy 挡住）"


def test_gen_go_uses_record_path_for_body_with_trailing_whitespace() -> None:
    """评审 R2-4：保存路径不 strip 正文，带尾空白的记录挑进素材库后必须仍走记录路径。

    缺陷现场：textarea 读回的值是 trim 过的，与记录正文原文直接比较永不相等 → 静默
    落回手写路径（不计统计、无溯源、绕过记录级负向）。
    """
    out = _run_material(r"""
let sent=[];
global.fetch=(url,opt)=>{sent.push(JSON.parse(opt.body));return new Promise(()=>{});};
global.state={settings:{ai:{media:{profiles:{q:{model:'Q'}},default:'q'}}},
  gen:{size:'1024x1024',profile:'',st:''}};
global.state.gen.fromLib={id:'nl',body:'霓虹城市夜景\n',size:'1536x1024',profile:'q'};
(async()=>{
  await api.enter({params:new Map()});
  const shown=el('gen-prompt').value;
  api.gGo();
  console.log(JSON.stringify({shown:shown,sent:sent[0]}));
})();
""")
    assert out["sent"]["prompt_id"] == "nl", "尾空白不影响「没改过」的判定"
    assert out["sent"] == {"prompt_id": "nl", "values": {}, "size": "1536x1024",
                           "confirm": True, "profile": "q"}


def test_deselect_clears_use_panel_and_model_name() -> None:
    """评审 R2-5：取消选中/删除后右栏要重绘成空态（否则停在上一条的填值表单与模型名）。"""
    out = _run(r"""
global.state={settings:{ai:{media:{profiles:{fluxbox:{model:'FLUX-1'}},default:'fluxbox'}}}};
const rec=mkRec('a','A','{{主题}}的插画',{slots:{'主题':{label:'主题'}},params:{profile:'fluxbox'}});
api.PM.sel='a'; api.pe(rec);
const before={slots:QA('#pm-use-body [data-pvslot]').length,model:el('pm-use-model').textContent};
api.un();
console.log(JSON.stringify({before:before,after:{slots:QA('#pm-use-body [data-pvslot]').length,
  model:el('pm-use-model').textContent,todo:el('pm-use-body').innerHTML.indexOf('选中一条')>=0}}));
""")
    assert out["before"] == {"slots": 1, "model": "FLUX-1"}
    assert out["after"] == {"slots": 0, "model": "", "todo": True}, \
        "取消选中：填值控件与模型名都清掉，右栏回到空态"


def test_pv_vals_prototype_keys_are_not_treated_as_filled() -> None:
    """评审 R2-9：变量名撞 Object.prototype 成员时不能被当成「已填」。"""
    names = ["constructor", "toString", "valueOf"]
    out = _run(r"""
const names=%s;
const body=names.map(function(n){return '{{'+n+'}}';}).join('|');
const rec=mkRec('a','A',body);
api.PM.sel='a'; api.pe(rec);
let posted=0; global.postJSON=async()=>{posted++;
  return {url:'/api/media/preview?id=0123456789abcdef',model:'M'};};
(async()=>{
  const miss=api.pvRender().miss;
  const rendered=api.pvRender().h;
  await api.pg();
  console.log(JSON.stringify({miss:miss,rendered:rendered,posted:posted,
    err:(el('pm-use-body').querySelector('.pm-err')||{}).textContent||''}));
})();
""" % json.dumps(names))
    assert out["miss"] == names, "原型链成员当变量时同样报缺值"
    assert "native code" not in out["rendered"], "预览块不得渲染出 Object.prototype 成员"
    assert out["posted"] == 0, "缺值不发请求"
    assert "constructor" in out["err"], "缺值文案点名"


# ── AI 起草面板（W3，前端设计 §4.6/§5/§6/§7/§8；后端设计 §7.2）──────────────────────
#
# 面板的代码在子文件 prompts-copilot.js，但被测的是「两段拼起来的真产物」：采纳要写进
# 编辑器表单（core 段的 pe()/prMark()）、保存要带上来源（core 段的 sv()）、换了编辑对象
# 要作废打磨候选（core 段的 pe() 调 aiSync）——这些都跨子文件，拆开测等于没测。
# 「草稿不落盘」在这里的形态：点「采纳」只动编辑器表单，prompt_save 要等用户自己点保存；
# 换一批 / 弃用 / 起草都不发任何写库请求。


def test_ai_panel_initial_state_and_mode_switch() -> None:
    """§4.6：两种方式切换，输入框标签与空态引导随方式变化；芯片 aria-pressed 跟着走。

    空态的两句话按 §7「说话的人是产品自己」；加载/提示节点（role=status）在内容注入前
    就存在于骨架里（§8），错误节点（role=alert）平时藏着。
    """
    out = _run(r"""
const out0={label:el('pm-ai-lbl').textContent,status:el('pm-ai-status').textContent,
  statusHidden:el('pm-ai-status').hidden,alert:el('pm-ai-alert').textContent,
  alertHidden:el('pm-ai-alert').hidden,out:el('pm-ai-out').innerHTML,
  pressed:QA('#pm-ai-mode [data-mode]').map(x=>x.getAttribute('aria-pressed')),
  goDisabled:el('pm-ai-go').disabled,sel:api.PA.sel};
api.aiMode('refine');
const out1={label:el('pm-ai-lbl').textContent,status:el('pm-ai-status').textContent,
  pressed:QA('#pm-ai-mode [data-mode]').map(x=>x.getAttribute('aria-pressed'))};
click(QA('#pm-ai-mode [data-mode="compose"]')[0]);        // 真实点击：冒泡到 #pm-ai 的委托
const out2={mode:api.PA.mode,label:el('pm-ai-lbl').textContent};
const n2=api.PA.n;
api.aiMode('compose');                                    // 点已选中的方式：无操作
const out3={mode:api.PA.mode,n:api.PA.n,n2:n2};
console.log(JSON.stringify({out0:out0,out1:out1,out2:out2,out3:out3}));
""")
    assert out["out0"] == {
        "label": "一句话想法", "status": "写一句话，得到 2–3 条候选。结果只是草稿，不会自动保存。",
        "statusHidden": False, "alert": "", "alertHidden": True, "out": "",
        "pressed": ["true", "false"], "goDisabled": False, "sel": -1,
    }, out
    assert out["out1"]["label"] == "对当前版本哪里不满意", out
    assert out["out1"]["status"] == "打磨的是编辑器里的正文：先列改进点，再给改写版。结果只是草稿，不会自动保存。", out
    assert out["out1"]["pressed"] == ["false", "true"], out
    assert out["out2"] == {"mode": "compose", "label": "一句话想法"}, "点芯片要真的经委托切回起草"
    assert out["out3"]["n"] == out["out3"]["n2"], "重复点当前方式不推进代际（无操作）"


def test_ai_compose_request_shape_busy_state_and_candidate_cards() -> None:
    """起草：请求形状（mode/idea/lang，未选记录时不带 profile、不带 reroll）；进行中
    「正在起草」+ 按钮禁用 + 在途连点不重复发；候选卡带「AI 建议」徽章、单选组、首条默认
    选中、三件套齐备。"""
    out = _run(r"""
let sent=[],release=null;
global.postJSON=function(p,b){sent.push({p:p,b:b});return new Promise(function(r){release=function(){r({ok:true,candidates:[
  {title:'窗边午睡',body:'晨光里趴在窗台的橘猫',negative:''},
  {title:'稿纸堆里',body:'钻进稿纸堆的猫爪特写',negative:'文字'}]});};});};
const seen=toastLog();
type('pm-ai-in','  一只在窗边晒太阳的橘猫 ');      // 首尾空白：按去空白后的想法发
el('pm-ai-lang').value='en';
click(el('pm-ai-go'));
const mid={busy:api.PA.busy,status:el('pm-ai-status').textContent,statusHidden:el('pm-ai-status').hidden,
  goDisabled:el('pm-ai-go').disabled,out:el('pm-ai-out').innerHTML};
click(el('pm-ai-go'));                            // 在途再点：不重复发
(async()=>{
  release();await tick();await tick();
  const cards=QA('#pm-ai-out [data-pmc]'),group=QA('#pm-ai-out [role="radiogroup"]');
  console.log(JSON.stringify({sent:sent,mid:mid,
    cards:cards.length,checked:cards.map(x=>x.getAttribute('aria-checked')),
    tab:cards.map(x=>x.getAttribute('tabindex')),
    badges:QA('#pm-ai-out .pm-card-t .badge').map(x=>x.textContent),
    group:group.length?(group[0].getAttribute('aria-label')):'',
    acts:QA('#pm-ai-out .pm-acts button').map(x=>x.textContent),
    takeDisabled:el('pm-ai-take').disabled,
    negative:QA('#pm-ai-out .pm-card-n').map(x=>x.textContent),
    status:el('pm-ai-status').textContent,statusHidden:el('pm-ai-status').hidden,
    alertHidden:el('pm-ai-alert').hidden,toasts:seen,busy:api.PA.busy,
    editorUntouched:{draft:api.PM.draft,sel:api.PM.sel}}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["sent"] == [{"p": "/api/action/prompt_copilot", "b": {
        "confirm": True, "mode": "compose", "lang": "en", "idea": "一只在窗边晒太阳的橘猫",
    }}], out
    assert out["mid"] == {"busy": 1, "status": "正在起草，通常 2–10 秒…", "statusHidden": False,
                          "goDisabled": True, "out": ""}, "进行中：状态行可见、起草键禁用、旧候选不显示"
    assert out["cards"] == 2 and out["checked"] == ["true", "false"], out
    assert out["tab"] == ["0", "-1"], "单选组漫游 tabindex：只有选中项在 Tab 序里"
    assert out["badges"] == ["AI 建议", "AI 建议"] and out["group"] == "起草候选", out
    assert out["acts"] == ["采纳到编辑器", "换一批", "弃用"] and out["takeDisabled"] is False, out
    assert out["negative"] == ["负向：文字"], "改写版带负向时显示；没有就不留空行"
    assert out["status"] == "" and out["statusHidden"] is True, "候选已出：状态行收起"
    assert out["alertHidden"] is True, out
    assert out["toasts"] == [] and out["busy"] == 0, out
    assert out["editorUntouched"] == {"draft": False, "sel": ""}, "起草只出候选，不碰编辑器"


def test_ai_compose_requires_idea_and_failure_keeps_input_for_retry() -> None:
    """端到端场景 7 的前端半边：失败态保留输入并可重试——错误原文进 role=alert，附一句
    「你填的内容还在，可以重试」；重试原样重发（不带 reroll）。空想法不发请求。"""
    out = _run(r"""
let sent=[],fail=true;
global.postJSON=async function(p,b){sent.push(b);if(fail)throw new Error('AI 未配置：起草与打磨用的是对话模型。');
  return {ok:true,candidates:[{title:'T',body:'B',negative:''}]};};
const seen=toastLog();
click(el('pm-ai-go'));                                  // 空想法
const empty={posts:sent.length,toasts:seen.slice(),focus:document.activeElement===el('pm-ai-in')};
type('pm-ai-in','一只橘猫');el('pm-ai-lang').value='en';
click(el('pm-ai-go'));
(async()=>{
  await tick();await tick();
  const failed={alert:el('pm-ai-alert').textContent,alertHidden:el('pm-ai-alert').hidden,
    retry:!!el('pm-ai-re'),cards:QA('#pm-ai-out [data-pmc]').length,input:el('pm-ai-in').value,
    lang:el('pm-ai-lang').value,status:el('pm-ai-status').textContent,busy:api.PA.busy,goDisabled:el('pm-ai-go').disabled};
  fail=false;click(el('pm-ai-re'));                    // 重试
  await tick();await tick();
  console.log(JSON.stringify({empty:empty,failed:failed,after:{posts:sent.length,bodies:sent,
    cards:QA('#pm-ai-out [data-pmc]').length,alertHidden:el('pm-ai-alert').hidden,input:el('pm-ai-in').value}}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["empty"]["posts"] == 0 and out["empty"]["focus"] is True, "空想法：不发请求、焦点回到输入框"
    assert [t["m"] for t in out["empty"]["toasts"]] == ["先写一句话想法"], out
    failed = out["failed"]
    assert failed["alert"] == ("起草失败：AI 未配置：起草与打磨用的是对话模型。 你填的内容还在，可以重试。"), out
    assert failed["alertHidden"] is False and failed["retry"] is True and failed["cards"] == 0, out
    assert failed["input"] == "一只橘猫" and failed["lang"] == "en", "输入与语言选择都还在"
    assert failed["busy"] == 0 and failed["goDisabled"] is False, "失败后恢复可操作"
    assert failed["status"] == "", "失败态不叠一句空态引导（原因已在 alert 里）"
    assert out["after"]["posts"] == 2 and all("reroll" not in b for b in out["after"]["bodies"]), out
    assert out["after"]["cards"] == 1 and out["after"]["alertHidden"] is True, out


def test_ai_reroll_sends_reroll_and_retry_repeats_the_reroll() -> None:
    """换一批带 reroll:true（服务端据此旁路缓存——不带就会原样拿回上一批）；换一批失败后
    的「重试」仍是换一批。上一批候选在失败时保留，不清空。"""
    out = _run(r"""
let sent=[],batch=0;
global.postJSON=async function(p,b){sent.push(b);if(sent.length===2)throw new Error('今日已用 1/上限 1 次');
  batch++;return {ok:true,candidates:[{title:'第'+batch+'批',body:'B'+batch,negative:''}]};};
(async()=>{
  type('pm-ai-in','橘猫');await api.aiGo(0);
  const first=(QA('#pm-ai-out .pm-card-t span')[0]||{}).textContent;
  await api.aiGo(1);                                   // 换一批：这次失败
  const mid={alert:el('pm-ai-alert').textContent,card:(QA('#pm-ai-out .pm-card-t span')[0]||{}).textContent,
    retry:!!el('pm-ai-re'),again:api.PA.again};
  await api.aiGo(api.PA.again);                        // 「重试」按钮发的就是这个
  console.log(JSON.stringify({first:first,mid:mid,rerolls:sent.map(b=>b.reroll===true),ideas:sent.map(b=>b.idea),
    after:{card:(QA('#pm-ai-out .pm-card-t span')[0]||{}).textContent,alertHidden:el('pm-ai-alert').hidden,again:api.PA.again}}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["first"] == "第1批", out
    assert out["rerolls"] == [False, True, True] and out["ideas"] == ["橘猫"] * 3, out
    assert out["mid"]["alert"].startswith("起草失败：今日已用 1/上限 1 次"), out
    assert out["mid"]["card"] == "第1批", "换一批失败：上一批候选保留，还能采纳"
    assert out["mid"]["retry"] is True and out["mid"]["again"] == 1, out
    assert out["after"] == {"card": "第2批", "alertHidden": True, "again": 1}, out


def test_ai_take_into_unselected_editor_makes_unsaved_draft_and_save_records_ai_origin() -> None:
    """采纳只进编辑器（§7.2「三个动作都不写库」）：未选中时先开一份**未保存**草稿，表单
    填好、「未保存」亮起；点保存才发 prompt_save，且来源记 AI 起草。"""
    out = _run(r"""
let saved=null;
global.getJSON=async function(p){return p.indexOf('/api/prompts')===0?{items:[]}:
  {record:mkRec('window-cat','窗边午睡','晨光里趴在窗台的橘猫'),negative_policy:{send:false,hint:''}};};
global.postJSON=async function(p,b){
  if(p==='/api/action/prompt_copilot')return {ok:true,candidates:[{title:'窗边午睡',body:'晨光里趴在窗台的橘猫',negative:'水印'}]};
  if(p==='/api/action/prompt_save'){saved=b;return {ok:true,id:'window-cat',version:1,created:true};}
  return {ok:true};};
const seen=toastLog();
(async()=>{
  type('pm-ai-in','橘猫');await api.aiGo(0);
  const before={draft:api.PM.draft,sel:api.PM.sel,titleBox:!!el('pm-f-title')};
  click(el('pm-ai-take'));
  const taken={draft:api.PM.draft,sel:api.PM.sel,ai:api.PM.ai,title:el('pm-f-title').value,
    body:el('pm-f-body').value,neg:el('pm-f-neg').value,dirty:!el('pm-f-dirty').hidden,
    saveDisabled:el('pm-f-save').disabled,saveLabel:el('pm-f-save').textContent,
    cands:api.PA.cands.length,out:el('pm-ai-out').innerHTML,toasts:seen.slice(),saved:saved};
  await api.sv();                                      // 用户自己点保存
  console.log(JSON.stringify({before:before,taken:taken,saved:saved,after:{draft:api.PM.draft,sel:api.PM.sel}}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["before"] == {"draft": False, "sel": "", "titleBox": False}, "采纳前没有编辑对象"
    taken = out["taken"]
    assert taken["draft"] is True and taken["sel"] == "" and taken["ai"] == 1, taken
    assert (taken["title"], taken["body"], taken["neg"]) == ("窗边午睡", "晨光里趴在窗台的橘猫", "水印"), taken
    assert taken["dirty"] is True and taken["saveDisabled"] is False and taken["saveLabel"] == "新建提示词", taken
    assert taken["cands"] == 0 and taken["out"] == "", "采纳后候选清空"
    assert [t["m"] for t in taken["toasts"]] == ["已放进编辑器，记得保存"], taken
    assert taken["saved"] is None, "采纳不写库：prompt_save 还没发"
    assert out["saved"] == {"confirm": True, "title": "窗边午睡", "body": "晨光里趴在窗台的橘猫",
                            "negative": "水印", "tags": [], "notes": "", "params": {}, "origin": "ai"}, out
    assert "id" not in out["saved"] and "message" not in out["saved"], "新建：不带 id 与版本说明"


def test_ai_take_asks_before_overwriting_unsaved_edits() -> None:
    """编辑器里有未保存的改动时，采纳会覆盖它们——先问（与切记录同一道确认）；拒绝则
    编辑器与候选都原样保留。干净的记录不问。"""
    out = _run(r"""
let asks=0,answer=false,opts=[];
global.askConfirm=async function(o){asks++;opts.push(o);return answer;};
global.postJSON=async function(p,b){return {ok:true,candidates:[{title:'新标题',body:'新正文',negative:''}]};};
const A=mkRec('a','A','原来的正文',{versions:[{v:1,body:'原来的正文',negative:'原负向'}]});
(async()=>{
  api.PM.sel='a';api.pe(A);
  type('pm-f-body','用户改了一半的正文');
  fire(el('pm-f-body'),'input');                     // 未保存改动（真实键入会派 input）
  type('pm-ai-in','橘猫');await api.aiGo(0);
  click(el('pm-ai-take'));await tick();
  const declined={asks:asks,body:el('pm-f-body').value,title:el('pm-f-title').value,
    cands:api.PA.cands.length,dirty:!el('pm-f-dirty').hidden};
  answer=true;click(el('pm-ai-take'));await tick();await tick();
  const accepted={asks:asks,title:el('pm-f-title').value,body:el('pm-f-body').value,neg:el('pm-f-neg').value,
    ai:api.PM.ai,cands:api.PA.cands.length,sel:api.PM.sel};
  api.PM.sel='b';api.pe(mkRec('b','B','干净的正文')); // 干净记录：直接采纳，不问
  await api.aiGo(0);click(el('pm-ai-take'));await tick();await tick();
  console.log(JSON.stringify({declined:declined,askTitle:opts.map(o=>o.title),accepted:accepted,
    clean:{asks:asks,body:el('pm-f-body').value}}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["declined"] == {"asks": 1, "body": "用户改了一半的正文", "title": "A", "cands": 1, "dirty": True}, out
    assert out["askTitle"] == ["采纳草稿"] * 2, "有未保存改动的两次采纳各问一次（两次都动了正文）"
    assert out["accepted"] == {"asks": 2, "title": "新标题", "body": "新正文", "neg": "", "ai": 0,
                               "cands": 0, "sel": "a"}, out
    assert out["clean"] == {"asks": 2, "body": "新正文"}, "干净的记录不问（问的次数没再涨）"


def test_ai_refine_posts_editor_body_with_feedback_and_lists_critique() -> None:
    """打磨：请求 = 编辑器里的正文（含未保存改动）+ 不满 + 档案；结果先列改进点再出候选；
    采纳只换改写出来的部分——标题不动，改写版负向为空时保留原负向。"""
    out = _run(r"""
let sent=[],neg='';
global.postJSON=async function(p,b){sent.push(b);return {ok:true,critique:['没写构图','光线含糊','风格不明确'],
  candidates:[{title:'不该被用到的标题',body:'改写后的画面',negative:neg}]};};
const A=mkRec('a','A','原来的正文',{params:{profile:'fluxbox'},versions:[{v:1,body:'原来的正文',negative:'水印'}]});
(async()=>{
  api.PM.sel='a';api.pe(A);api.aiMode('refine');
  type('pm-f-body','用户改过的正文');type('pm-ai-in','太暗了');
  await api.aiGo(0);
  const html=el('pm-ai-out').innerHTML,crit=QA('#pm-ai-out .pm-crit li').map(x=>x.textContent);
  click(el('pm-ai-take'));await tick();await tick();   // 有未保存改动 → 先过一道确认（异步）
  const first={title:el('pm-f-title').value,body:el('pm-f-body').value,neg:el('pm-f-neg').value,ai:api.PM.ai};
  type('pm-ai-in','');
  neg='模糊';
  await api.aiGo(1);                                   // 换一批：不满留空、改写版自带负向
  click(el('pm-ai-take'));await tick();await tick();
  console.log(JSON.stringify({sent:sent,crit:crit,orderOk:html.indexOf('pm-crit')<html.indexOf('pm-cards'),
    first:first,second:{body:el('pm-f-body').value,neg:el('pm-f-neg').value,title:el('pm-f-title').value}}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["sent"][0] == {"confirm": True, "mode": "refine", "lang": "zh", "prompt": "用户改过的正文",
                              "feedback": "太暗了", "profile": "fluxbox"}, out
    assert "feedback" not in out["sent"][1] and out["sent"][1]["reroll"] is True, "不满留空就不带 feedback；换一批带 reroll"
    assert out["crit"] == ["没写构图", "光线含糊", "风格不明确"] and out["orderOk"] is True, "打磨模式先列改进点"
    assert out["first"] == {"title": "A", "body": "改写后的画面", "neg": "水印", "ai": 0}, \
        "打磨采纳：标题不动、负向为空时保留原负向、已有记录不改来源"
    assert out["second"] == {"body": "改写后的画面", "neg": "模糊", "title": "A"}, \
        "改写版自带负向时才替换；标题仍不动"


def test_ai_refine_needs_an_editor_body() -> None:
    """打磨的对象是编辑器里的正文：未选中 / 空白草稿都不发请求并说明怎么办；写了正文
    的草稿可以打磨，采纳进草稿不记 AI 来源（正文不是从空白采纳来的）。"""
    out = _run(r"""
let posts=0;
global.postJSON=async function(p,b){posts++;return {ok:true,critique:['c'],candidates:[{title:'t',body:'改写草稿',negative:''}]};};
const seen=toastLog();
(async()=>{
  api.aiMode('refine');type('pm-ai-in','太暗了');
  await api.aiGo(0);
  const unselected={posts:posts,toasts:seen.slice()};
  await api.nw();                                      // 新建一份空白草稿
  await api.aiGo(0);
  const blank={posts:posts,toasts:seen.slice().slice(1)};
  type('pm-f-body','草稿里写的正文');await api.aiGo(0);
  click(el('pm-ai-take'));await tick();await tick();
  console.log(JSON.stringify({unselected:unselected,blank:blank,after:{posts:posts,body:el('pm-f-body').value,ai:api.PM.ai}}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["unselected"]["posts"] == 0 and out["blank"]["posts"] == 0, out
    assert [t["m"] for t in out["unselected"]["toasts"]] == ["打磨需要编辑器里有正文：先选一条，或新建一份"], out
    assert [t["m"] for t in out["blank"]["toasts"]] == ["打磨需要编辑器里有正文：先选一条，或新建一份"], out
    assert out["after"] == {"posts": 1, "body": "改写草稿", "ai": 0}, out


def test_ai_refine_candidates_are_dropped_when_the_edited_prompt_changes() -> None:
    """打磨候选是从某一条的正文来的：换了编辑对象（切记录 / 取消选中）就作废并说明；
    同一条重绘不作废。起草候选来自想法，与编辑对象无关，换记录后仍在。"""
    out = _run(r"""
global.postJSON=async function(p,b){return {ok:true,critique:['c1'],candidates:[{title:'T',body:'B',negative:''}]};};
const A=mkRec('a','A','A 的正文'),B=mkRec('b','B','B 的正文');
(async()=>{
  api.PM.sel='a';api.pe(A);api.aiMode('refine');await api.aiGo(0);
  const seen=toastLog();
  api.pe(A);                                           // 同一条重绘（星标/搜索都会走到）
  const same={cands:api.PA.cands.length,toasts:seen.length};
  api.PM.sel='b';api.pe(B);                            // 切到另一条
  const switched={cands:api.PA.cands.length,out:el('pm-ai-out').innerHTML,oid:api.PA.oid,toasts:seen.slice()};
  await api.aiGo(0);api.un();                          // 再打磨 B，然后取消选中
  const deselected={cands:api.PA.cands.length,toasts:seen.length};
  api.aiMode('compose');type('pm-ai-in','橘猫');await api.aiGo(0);
  api.PM.sel='a';api.pe(A);                            // 起草候选：换记录不受影响
  console.log(JSON.stringify({same:same,switched:switched,deselected:deselected,
    composeKept:{cands:api.PA.cands.length,cards:QA('#pm-ai-out [data-pmc]').length}}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["same"] == {"cands": 1, "toasts": 0}, "同一条重绘不作废、不提示"
    assert out["switched"]["cands"] == 0 and out["switched"]["out"] == "" and out["switched"]["oid"] == "b", out
    assert [t["m"] for t in out["switched"]["toasts"]] == ["换了一条提示词，上一条的打磨候选已清空"], out
    assert out["deselected"] == {"cands": 0, "toasts": 2}, "取消选中也算换对象"
    assert out["composeKept"] == {"cands": 1, "cards": 1}, out


def test_ai_stale_response_after_mode_switch_is_ignored() -> None:
    """在途时换方式：进行中态立刻结束、旧方式的响应到达后不碰面板（否则起草的候选会
    显示在打磨模式下面，采纳时按打磨的规则写进编辑器）。"""
    out = _run(r"""
let release=null;
global.postJSON=function(){return new Promise(function(r){release=function(){r({ok:true,candidates:[{title:'迟到的',body:'B',negative:''}]});};});};
type('pm-ai-in','橘猫');click(el('pm-ai-go'));
const mid={busy:api.PA.busy,n:api.PA.n};
click(QA('#pm-ai-mode [data-mode="refine"]')[0]);
const switched={busy:api.PA.busy,status:el('pm-ai-status').textContent,label:el('pm-ai-lbl').textContent,goDisabled:el('pm-ai-go').disabled};
(async()=>{
  release();await tick();await tick();
  console.log(JSON.stringify({mid:mid,switched:switched,late:{cands:api.PA.cands.length,
    cards:QA('#pm-ai-out [data-pmc]').length,busy:api.PA.busy,mode:api.PA.mode}}));
})();
""")
    assert out["mid"]["busy"] == 1, out
    assert out["switched"] == {"busy": 0, "label": "对当前版本哪里不满意", "goDisabled": False,
                               "status": "打磨的是编辑器里的正文：先列改进点，再给改写版。结果只是草稿，不会自动保存。"}, out
    assert out["late"] == {"cands": 0, "cards": 0, "busy": 0, "mode": "refine"}, "过期响应被丢弃"


def test_ai_candidate_selection_by_click_and_arrow_keys_then_drop() -> None:
    """§8：候选用 radiogroup/radio，支持上下方向键（环绕、焦点跟着选中项走）；点卡即
    选中高亮。弃用清空候选、不写库。"""
    out = _run(r"""
let posts=0;
global.postJSON=async function(){posts++;return {ok:true,candidates:[{title:'甲',body:'A',negative:''},{title:'乙',body:'B',negative:''},{title:'丙',body:'C',negative:''}]};};
(async()=>{
  type('pm-ai-in','橘猫');await api.aiGo(0);
  click(QA('#pm-ai-out [data-pmc]')[2]);
  const c1={sel:api.PA.sel,checked:QA('#pm-ai-out [data-pmc]').map(x=>x.getAttribute('aria-checked')),
    tab:QA('#pm-ai-out [data-pmc]').map(x=>x.getAttribute('tabindex'))};
  api.aiKey({key:'ArrowDown',target:QA('#pm-ai-out [data-pmc]')[2],preventDefault(){}});
  const k1={sel:api.PA.sel,focus:QA('#pm-ai-out [data-pmc]').indexOf(document.activeElement)};
  api.aiKey({key:' ',target:QA('#pm-ai-out [data-pmc]')[0],preventDefault(){}});
  const k2={sel:api.PA.sel,focus:QA('#pm-ai-out [data-pmc]').indexOf(document.activeElement)};
  api.aiKey({key:'ArrowUp',target:QA('#pm-ai-out [data-pmc]')[0],preventDefault(){}});
  const k3={sel:api.PA.sel,focus:QA('#pm-ai-out [data-pmc]').indexOf(document.activeElement)};
  api.PA.sel=-1;api.pa();                              // 没有选中项：采纳键禁用，Tab 落在第一张
  const none={tab:QA('#pm-ai-out [data-pmc]').map(x=>x.getAttribute('tabindex')),takeDisabled:el('pm-ai-take').disabled};
  const seen=toastLog();click(el('pm-ai-drop'));
  console.log(JSON.stringify({c1:c1,k1:k1,k2:k2,k3:k3,none:none,
    dropped:{cands:api.PA.cands.length,out:el('pm-ai-out').innerHTML,toasts:seen,posts:posts,
      status:el('pm-ai-status').textContent}}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["c1"] == {"sel": 2, "checked": ["false", "false", "true"], "tab": ["-1", "-1", "0"]}, out
    assert out["k1"] == {"sel": 0, "focus": 0}, "↓ 在最后一张上绕回第一张，焦点跟过去"
    assert out["k2"] == {"sel": 0, "focus": 0}, "空格选中当前聚焦的那张"
    assert out["k3"] == {"sel": 2, "focus": 2}, "↑ 在第一张上绕到最后一张"
    assert out["none"] == {"tab": ["0", "-1", "-1"], "takeDisabled": True}, \
        "没有选中项时采纳键禁用、Tab 仍落在第一张"
    assert out["dropped"]["cands"] == 0 and out["dropped"]["out"] == "" and out["dropped"]["posts"] == 1, out
    assert out["dropped"]["toasts"] == [{"m": "已弃用，库里没有新增", "k": "success"}], out
    assert out["dropped"]["status"] == "写一句话，得到 2–3 条候选。结果只是草稿，不会自动保存。", out


def test_ai_candidate_and_critique_text_are_escaped() -> None:
    """候选标题/正文/负向与改进点都来自模型输出：一律转义后再进 DOM，读回是原文。"""
    out = _run(r"""
global.postJSON=async function(){return {ok:true,critique:['<b>粗</b> & 更 <script>'],
  candidates:[{title:'<img src=x onerror=alert(1)>',body:"R&D <script>alert('x')</script>",negative:'a "b" <c>'}]};};
(async()=>{
  api.PM.sel='a';api.pe(mkRec('a','A','正文'));api.aiMode('refine');await api.aiGo(0);
  const html=el('pm-ai-out').innerHTML;
  console.log(JSON.stringify({html:html,
    title:(QA('#pm-ai-out .pm-card-t span')[0]||{}).textContent,
    body:(QA('#pm-ai-out .pm-card p')[0]||{}).textContent,
    negative:(QA('#pm-ai-out .pm-card-n')[0]||{}).textContent,
    critique:(QA('#pm-ai-out .pm-crit li')[0]||{}).textContent,
    rawTags:QA('#pm-ai-out img, #pm-ai-out script, #pm-ai-out b').length}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    html = out["html"]
    assert "<script>" not in html and "<img" not in html and "<b>" not in html, html
    assert "&lt;script&gt;" in html and "R&amp;D" in html and "&lt;b&gt;" in html, html
    assert out["title"] == "<img src=x onerror=alert(1)>" and out["body"] == "R&D <script>alert('x')</script>", out
    assert out["negative"] == "负向：a \"b\" <c>" and out["critique"] == "<b>粗</b> & 更 <script>", out
    assert out["rawTags"] == 0, "模型输出不得变成真的标签"


def test_ai_enter_loads_the_copilot_part_once_and_survives_load_failure() -> None:
    """子文件装载：两次进视图只装一次（幂等 Promise，第二闪不重复拉文件）。"""
    out = _run(r"""
global.__loadCalls.length=0;
global.getJSON=async function(p){return p.indexOf('/api/prompts')===0?{items:[]}:
  {record:mkRec('x','X','b'),negative_policy:{send:false,hint:''}};};
(async()=>{
  await VAPI.prompts.enter({params:new URLSearchParams('')});
  await VAPI.prompts.enter({params:new URLSearchParams('')});
  console.log(JSON.stringify({calls:global.__loadCalls.slice(),sub:el('pm-sub').textContent,
    bodyAfter:api.PM.items.length}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["calls"] == ["assets/views/prompts-copilot.js"], "两次进视图只拉一次子文件"
    assert out["sub"] == "把一个好写法存下来，下次改两个词就能用。", "空库的副题仍是那句引导语"


def test_ai_enter_survives_copilot_load_failure() -> None:
    """子文件装载失败只提示一句，库本身照常——进视图不抛、列表照常重建、编辑器重绘
    （会调 aiSync）不炸。失败不清掉「已装载」以外的状态，下一次进视图还会重试。"""
    out = _run(r"""
global.__loadCalls.length=0;
global.__loadScript=function(src){global.__loadCalls.push(src);return Promise.reject(new Error('脚本加载失败'));};
global.getJSON=async function(p){return p.indexOf('/api/prompts')===0?{items:[]}:
  {record:mkRec('x','X','b'),negative_policy:{send:false,hint:''}};};
const seen=toastLog();
(async()=>{
  await VAPI.prompts.enter({params:new URLSearchParams('')});
  api.PM.sel='x';api.pe(mkRec('x','X','b'));           // 编辑器照常能用（重绘会调 aiSync）
  const edited=el('pm-f-body').value;
  api.un();                                            // 取消选中也走 aiSync
  await VAPI.prompts.enter({params:new URLSearchParams('')});
  console.log(JSON.stringify({calls:global.__loadCalls.slice(),toasts:seen,edited:edited,
    placeholder:el('pm-ebody').innerHTML.indexOf('从左边选一条')>=0}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["calls"] == ["assets/views/prompts-copilot.js"] * 2, "失败后清缓存：下次进视图重试"
    assert out["toasts"] == [{"m": "AI 起草面板加载失败，请刷新页面重试", "k": "error"}] * 2, out
    assert out["edited"] == "b" and out["placeholder"] is True, "装载失败不拖垮库本身"


def test_ai_origin_marker_resets_on_a_manual_new_draft() -> None:
    """来源记「AI 起草」只对「空白草稿里采纳了候选」成立：之后点「新建提示词」另起的一份
    是手写的，保存时不带 origin。"""
    out = _run(r"""
let saved=[];
global.askConfirm=async function(){return true;};
global.postJSON=async function(p,b){if(p==='/api/action/prompt_save'){saved.push(b);return {ok:true,id:'d',version:1,created:true};}
  return {ok:true,candidates:[{title:'T',body:'B',negative:''}]};};
(async()=>{
  type('pm-ai-in','橘猫');await api.aiGo(0);click(el('pm-ai-take'));
  const afterTake=api.PM.ai;
  await api.nw();
  type('pm-f-title','手写');type('pm-f-body','自己写的正文');await api.sv();
  console.log(JSON.stringify({afterTake:afterTake,afterNew:api.PM.ai===0,saved:saved}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["afterTake"] == 1 and out["afterNew"] is True, out
    assert len(out["saved"]) == 1 and "origin" not in out["saved"][0], out


def test_ai_refine_candidates_vanish_when_a_second_new_draft_starts() -> None:
    """评审 2026-11-30 第 2 条：草稿的身份不能一律折成同一个值。「草稿 → 点新建提示词
    → 另一份空草稿」在旧实现里不算换编辑对象（aiOid 都给 '@'），aiSync 提前 return、
    候选不清、提示也不出现，点采纳会把上一份已丢弃草稿正文的改写版写进新草稿。
    修后：草稿按 PM.gen 区分，两份草稿是不同的编辑对象。"""
    out = _run(r"""
global.askConfirm=async function(){return true;};
global.postJSON=async function(p,b){return {ok:true,critique:['c1'],candidates:[{title:'T',body:'上一份草稿的改写版',negative:''}]};};
(async()=>{
  await api.nw();                                       // 第一份草稿
  type('pm-f-body','第一份草稿的正文');
  api.aiMode('refine');await api.aiGo(0);
  const first={cards:QA('#pm-ai-out [data-pmc]').length,oid:api.PA.oid,gen:api.PM.gen};
  const seen=toastLog();
  await api.nw();                                       // 第二份草稿（上一份被丢弃）
  const second={cards:QA('#pm-ai-out [data-pmc]').length,oid:api.PA.oid,gen:api.PM.gen,
    out:el('pm-ai-out').innerHTML,toasts:seen.slice()};
  type('pm-f-body','第二份草稿自己的正文');
  console.log(JSON.stringify({first:first,second:second,
    distinct:first.oid!==second.oid,
    sameDraftRedraw:(api.pe(api.pk(),true),api.PA.cands.length)}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["first"]["cards"] == 1 and out["first"]["oid"] == "@" + str(out["first"]["gen"]), out
    assert out["second"]["cards"] == 0 and out["second"]["out"] == "", "第二份草稿开局：旧候选已作废"
    assert out["second"]["gen"] != out["first"]["gen"], "新建推进 PM.gen（草稿实例的序号）"
    assert out["distinct"] is True, "两份草稿是不同的编辑对象（这是本条修复的核心）"
    assert [t["m"] for t in out["second"]["toasts"]] == ["换了一条提示词，上一条的打磨候选已清空"], out


# ── W4 导入 / 导出 / 载入模板入口（评审 2026-11-30 第 1–4 条的行为面）─────────


def test_view_boot_binds_only_existing_elements() -> None:
    """第 1 条回归锚：视图块顶层 `bp()` 只能用骨架里真的存在的 id。

    判例：`on2('pm-seed', …)` 绑了一个骨架里不存在的元素，而真 `on2` 不带 null 守卫
    （`core.js:1036`），于是 `bp()` 抛 TypeError、整个视图块中断、`VAPI.prompts` 根本不
    注册——进「提示词」视图后列表/编辑器/AI 起草全哑。全套 4000+ 测试当年全绿，是因为
    垫片的 `on2` 带了 `if(n)` 守卫。现在垫片与真件逐字一致，所以这条用例能直接抓住它。

    做法：跑完全部三段产物（顶层即执行 bp()），不抛错且 VAPI.prompts 已注册。
    """
    out = _run(r"""
console.log(JSON.stringify({ok:true, hasEnter: typeof api !== 'undefined' && typeof VAPI.prompts === 'object' && typeof VAPI.prompts.enter === 'function'}));
""")
    assert out["ok"] is True and out["hasEnter"] is True, out


def test_empty_state_offers_seed_button_and_it_survives_repaints() -> None:
    """第 3 条：空库的空态要有「载入起步模板」出口，且重绘后仍在（曾只在 io 装载时
    填一次空占位，任何一次 `pl()` 就抹掉）。"""
    out = _run(r"""
global.getJSON=async function(){return {items:[],total:0};};
(async()=>{
  api.PM.items=[];api.PM.sel='';api.PM.rec=null;api.PM.q='';api.PM.kind='all';api.PM.star=false;api.PM.tag='';
  api.PM.fail='';api.PM.loaded=true;api.pl();
  const first=el('pm-list').innerHTML.indexOf('载入起步模板')>=0;
  api.pl();                                   // 再画一次（用户清筛选 / 刷新列表都会走这里）
  const second=el('pm-list').innerHTML.indexOf('载入起步模板')>=0;
  // 筛选无结果时空态不该出现这个按钮（那是「清除筛选」的位置）
  api.PM.q='找不到的词';api.pl();
  const filtered=el('pm-list').innerHTML.indexOf('载入起步模板')>=0;
  console.log(JSON.stringify({first:first,second:second,filtered:filtered}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["first"] is True and out["second"] is True, out
    assert out["filtered"] is False, "筛选无结果时空态只给「清除筛选」"


def test_import_sends_one_request_with_the_chosen_policy() -> None:
    """导入的两段确认：**取消 = 不导入**（零请求）；同意后只发一次请求，冲突策略在发送前定死。

    判例一（第 2 条回归锚）：旧实现「先 skip 再对同一批 items 发 rename」——第一次已把
    无冲突项落盘，第二次用同一批再导一遍，于是那些记录被改名复制一份。
    判例二（W4 评审，真 Chromium 复现）：旧实现把 askConfirm 的返回值直接当冲突策略，
    「取消」= false = skip，而 skip 只跳过同名、其余照写——用户点了取消却照样入库。
    真实 askConfirm 取消是 resolve(false)，不是抛错，所以这里必须用 false 来测。
    """
    out = _run(r"""
const calls=[];
global.getJSON=async function(){return {items:[],total:0};};
global.postJSON=async function(p,b){calls.push({p:p,items:(b.items||[]).length,conflict:b.on_conflict});return {ok:true,imported:2,skipped:1};};
global.closeDlg=function(){};
function pick(items){document.getElementById('pm-imp-file').files=[{text:async()=>JSON.stringify({schema:1,items:items})}];}
function answers(list){var i=0;global.askConfirm=async function(){return i<list.length?list[i++]:list[list.length-1];};}
(async()=>{
  api.PM.items=[{id:'a'},{id:'b'},{id:'c'}];
  // ① 无同名：只问一段「导入 3 条」，同意 → 一次请求，on_conflict=skip（没有同名可改）
  answers([true]);calls.length=0;pick([{id:'x'},{id:'y'}]);await api.pmImportGo();
  const plain=calls.slice();
  // ② 有同名且第二段选「改名导入」：两次确认，仍只发一次请求，on_conflict=rename
  api.PM.items=[{id:'a'},{id:'b'},{id:'c'}];  // ① 的 ld() 用空列表覆盖了，重置
  answers([true,true]);calls.length=0;pick([{id:'a'},{id:'x'}]);await api.pmImportGo();
  const rename=calls.slice();
  // ③ 有同名但第二段取消：保持跳过同名，其余照导（用户上一段已同意导入）
  api.PM.items=[{id:'a'},{id:'b'},{id:'c'}];
  answers([true,false]);calls.length=0;pick([{id:'a'},{id:'x'}]);await api.pmImportGo();
  const skip=calls.slice();
  // ④ 第一段就取消：**一条请求都不发**（真实取消 = resolve(false)）
  api.PM.items=[{id:'a'},{id:'b'},{id:'c'}];
  answers([false]);calls.length=0;pick([{id:'x'},{id:'y'}]);await api.pmImportGo();
  const cancelled=calls.slice();
  console.log(JSON.stringify({plain:plain,rename:rename,skip:skip,cancelled:cancelled}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["plain"] == [
        {"p": "/api/action/prompt_import", "items": 2, "conflict": "skip"}
    ], out["plain"]
    assert out["rename"] == [
        {"p": "/api/action/prompt_import", "items": 2, "conflict": "rename"}
    ], out["rename"]
    assert out["skip"] == [
        {"p": "/api/action/prompt_import", "items": 2, "conflict": "skip"}
    ], out["skip"]
    assert out["cancelled"] == [], "用户在第一段确认框取消时一条请求都不发"


def test_export_downloads_the_envelope_and_seed_asks_first() -> None:
    """导出 = 拿信封、生成 JSON 下载、提示条数；载入模板 = 先确认再发一次带 confirm 的请求。"""
    out = _run(r"""
const calls=[],downloads=[];
global.getJSON=async function(p){return {data:{schema:1,exported_at:'2026-11-30T10:20:30',items:[{id:'a'},{id:'b'}]}};};
global.postJSON=async function(p,b){calls.push({p:p,confirm:b.confirm});return {ok:true,added:['x','y']};};
global.closeDlg=function(){};
const realCreate=document.createElement.bind(document);
document.createElement=function(tag){const n=realCreate(tag);if(tag==='a'){n.click=function(){downloads.push({href:String(n.href||''),name:n.download});};}return n;};
global.URL={createObjectURL:function(b){return 'blob:test';},revokeObjectURL:function(){}};
global.Blob=function(parts,opts){this.parts=parts;this.type=opts&&opts.type;};
(async()=>{
  const seen=toastLog();
  await api.pmExport();
  const exportToasts=seen.slice();
  global.askConfirm=async function(){return true;};
  await api.pmSeed();
  const seedCalls=calls.slice();
  downloads.length=0; calls.length=0;
  global.askConfirm=async function(){return false;};      // 用户取消
  await api.pmSeed();
  console.log(JSON.stringify({exportToasts:exportToasts,downloads:downloads,
    seedCalls:seedCalls,afterCancel:calls.slice(),nDownloads:downloads.length}));
})().catch(function(e){console.log(JSON.stringify({threw:String(e)}));});
""")
    assert "threw" not in out, out
    assert out["exportToasts"] == [{"m": "已导出 2 条", "k": "success"}], out
    assert out["seedCalls"] == [{"p": "/api/action/prompt_seed", "confirm": True}], out
    assert out["nDownloads"] == 0 and out["afterCancel"] == [], "取消后不发请求"
