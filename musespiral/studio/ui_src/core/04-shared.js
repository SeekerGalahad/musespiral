var DNAV=['sources','material','design','compose','publish','insight','settings'];
function dkey(dt){return dt.getFullYear()+'-'+('0'+(dt.getMonth()+1)).slice(-2)+'-'+('0'+dt.getDate()).slice(-2);}
// M3 查询构造（F62/F63/F64 正交 AND 全参上移服务端）：q/集合走服务端，
// 全库检索不在 state.mats 截断集上做（正典 F64 交互流 1）
function matQS(limit){
var p=['limit='+limit];
if(state.msort==='score'||state.msort==='recent')p.push('sort='+state.msort);
if(state.msrc)p.push('source='+encodeURIComponent(state.msrc));
if(state.mtype)p.push('type='+encodeURIComponent(state.mtype));
// N-2：灵感 chip 读 sub_type 非 type（枚举不动裁决）
if(state.mspark)p.push('sub_type='+encodeURIComponent(state.mspark));
// N-4：低置信筛选（服务端 triage.confidence<0.5）
if(state.mconf)p.push('confidence='+state.mconf);
if(state.mtag)p.push('tag='+encodeURIComponent(state.mtag));
if(state.mcoll)p.push('collection='+encodeURIComponent(state.mcoll));
if(state.mquery)p.push('q='+encodeURIComponent(state.mquery));
return '/api/materials?'+p.join('&');
}
async function loadMaterials(){
try{var d=await getJSON(matQS(state.mquery||state.mcoll?500:200));
state.mats=Array.isArray(d.items)?d.items:[];
state.mqTotal=(d&&d.total!=null)?d.total:state.mats.length;
// N-4 chip 激活态（material.js 贴 40KiB 锚，同步归 core——spark chip 判例）
var lc=$('mat-lowconf');if(lc)lc.classList.toggle('is-active',!!state.mconf);}
catch(err){state.mats=[];state.mqTotal=0;toast('加载素材失败：'+err.message,ER);}
}
async function loadDiscover(){
try{var d=await getJSON('/api/discover?limit=60&all=1');state.discover=Array.isArray(d.candidates)?d.candidates:[];}
catch(err){state.discover=[];toast('加载候选失败：'+err.message,ER);}
}
async function loadColls(){
try{var d=await getJSON('/api/materials/collections');state.colls=Array.isArray(d.collections)?d.collections:[];state.collFail='';}
catch(err){state.colls=[];state.collFail=err.message||'服务未响应';}
state.collOf={};
state.colls.forEach(function(c){(c.member_ids||[]).forEach(function(mid){(state.collOf[mid]=state.collOf[mid]||[]).push(c.id);});});
}
async function loadTags(){
try{state.tagList=(await getJSON('/api/materials/tags')).tags||[];state.tagFail='';}
catch(err){state.tagList=[];state.tagFail=err.message||'服务未响应';}
var dl=$('tag-dl');
if(dl)dl.innerHTML=state.tagList.map(function(t){return '<option value="'+esc(t.name)+'">';}).join('');
}
// P0-3：集合/标签读取失败的重试入口（data-loadretry 目标；重载后重绘 rail）
function collFailRetry(){return Promise.all([loadColls(),loadTags()]).then(renderCollRail);}
// F64 结果高亮（自 @view:material 迁 core：view JS 贴 40KiB 体积锚；跨视图消费）
function hl(raw){
var s=String(raw==null?'':raw);
if(!state.mquery)return esc(s);
var toks=(String(state.mquery).match(/"[^"]+"|\S+/g)||[]).map(function(t){return t.replace(/^"|"$/g,'').replace(/\*+$/,'');}).filter(Boolean);
if(!toks.length)return esc(s);
var re;
try{re=new RegExp('('+toks.map(function(t){return t.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');}).join('|')+')','gi');}
catch(err){return esc(s);}
var out='',last=0,m=re.exec(s);
while(m){out+=esc(s.slice(last,m.index))+'<mark>'+esc(m[0])+'</mark>';last=m.index+m[0].length;m=re.exec(s);}
return out+esc(s.slice(last));
}
// ── FEAT-1 语义搜索前端数据面（core 共享块；2026-11-22）────────────────
// 三模式：auto=自然语言（含空格/≥6 字中文描述）走 hybrid，其余走 keyword；
// keyword/semantic 手动锁定。semanticReady=false 时所有模式自动降级 keyword。
function effectiveMode(q){
if(!state.searchMode||state.searchMode==='auto')return looksNatural(q)?'hybrid':'keyword';
// keyword | semantic
return state.searchMode;
}
function looksNatural(q){
q=String(q||'').trim();
// 含空格或多字词描述视为自然语言
return /\s/.test(q)||q.length>=6;
}
function simPct(v){
if(typeof v!=='number'||!(v>0))return '';
return '<span class="sim-badge" title="语义相关度">'+Math.round(v*100)+'%</span>';
}
// 语义搜索结果应用：裁剪面条目直接进 state.mats（排序统一由 matFiltered 处理）
function applySearchResult(items){
state.mats=Array.isArray(items)?items:[];
state.mqTotal=state.mats.length;
}
function syncMatModes(){
QA('[data-searchmode]').forEach(function(el){el.classList.toggle('is-active',el.getAttribute('data-searchmode')===(state.searchMode||'auto'));});
}
function showMatHint(msg){var h=$('mat-mode-hint');if(h){h.textContent=msg;h.hidden=false;}}
function hideMatHint(){var h=$('mat-mode-hint');if(h)h.hidden=true;}
function fillMatType(){
var sel=$('mat-type');
sel.innerHTML='<option value="">全部类型</option>'+Object.keys(MTY).map(function(k){return '<option value="'+k+'"'+(state.mtype===k?' selected':'')+'>'+MTY[k]+'</option>';}).join('');
// FEAT-1：进视图时同步搜索模式激活态（降级切关键词后仍准确）
syncMatModes();
// N-2 灵感 chip（2026-11-21）：挂类型筛选区（#mat-type 旁，与 7 类型筛选并列、
// .chip-spark 虚线边视觉区分）——筛 meta.sub_type=spark 非 type。建在 core 的
// fillMatType 而非 material.js：单视图 40KiB 锚余量仅 326B 装不下（本文件
// core 段余量 110KB）；fillMatType 本就是类型筛选区装配器（A 类专项口径：
// 无视图专属状态依赖的装载工具归 core）。点击=服务端过滤（matQS sub_type）
// + viewRepaint('material') 经 VAPI 重绘，激活态由 renderMaterials 同步（深链）。
var sk=$('mat-spark');
if(!sk){
sk=document.createElement('button');
sk.type='button';sk.id='mat-spark';sk.className='chip chip-spark';
sk.title='只看灵感速记（meta.sub_type=spark；⌘⇧I 随手记）';
sk.textContent='✦ 灵感';
$('mat-type').insertAdjacentElement('afterend',sk);
sk.onclick=function(){
state.mspark=state.mspark?'':'spark';
this.classList.toggle('is-active',!!state.mspark);
loadMaterials().then(function(){renderCollRail();viewRepaint('material');});
};
}
// N-4 低置信 chip（同 spark chip 判例：建在 core 的 fillMatType——material.js
// 贴 40KiB 锚装不下；服务端 confidence=low 筛选，只中「AI 给过低分」条目）
var lc=$('mat-lowconf');
if(!lc){
lc=document.createElement('button');
lc.type='button';lc.id='mat-lowconf';lc.className='chip';
lc.title='只看低置信素材（AI 自评 confidence<0.5，引用前先核对原文）';
lc.textContent='⚠ 低置信';
sk.insertAdjacentElement('afterend',lc);
var ag=$('mat-aigen');
if(!ag){
ag=document.createElement('button');
ag.type='button';ag.id='mat-aigen';ag.className='chip';
ag.setAttribute('data-msrc','ai_gen');ag.setAttribute('data-mtab','all');
ag.title='只看 AI 生成并采纳的图片（来源=ai_gen）';
ag.textContent='AI 生成';
lc.insertAdjacentElement('afterend',ag);
}
lc.onclick=function(){
state.mconf=state.mconf?'':'low';
this.classList.toggle('is-active',!!state.mconf);
loadMaterials().then(function(){renderCollRail();viewRepaint('material');});
};
}
}
async function loadRadar(){try{state.radar=(await getJSON('/api/topic_radar')).snapshot}catch(e){state.radar=null}}
function renderSkeleton(){
var html='';
for(var i=0;i<8;i++){
html+='<div class="article-card qcard skel" aria-hidden="true">' +
'<div class="qcard-cover"><div class="skel-block"></div></div>' +
'<div class="qcard-body"><div class="skel-line w70"></div><div class="skel-line w45"></div><div class="skel-line w90"></div></div></div>';
}
$('article-list').innerHTML=html;
$('queue-empty').hidden=true;
}
// ── FEAT-5 前端交互升级（2026-11-22）────────────────────────────────
// 骨架屏通用件：首屏数据在途时替代空白/空态闪烁。skelCards=卡片墙（复用 qcard
// 结构与 .skel/.skel-line 既有样式），skelRows=行式列表（表格/清单用，样式见
// ui.css .skel-row）。纯字符串模板，调用方 innerHTML 自行覆盖。
function skelCards(n){var h='';for(var i=0;i<(n||4);i++)h+='<div class="article-card qcard skel" aria-hidden="true"><div class="qcard-body"><div class="skel-line w70"></div><div class="skel-line w45"></div><div class="skel-line w90"></div></div></div>';return h;}
function skelRows(n){var h='';for(var i=0;i<(n||3);i++)h+='<div class="skel-row" aria-hidden="true"><div class="skel-line w45"></div><div class="skel-line w70"></div><div class="skel-line w90"></div></div>';return h;}
// 当前生效主题是否深色（三态：light/dark/auto——auto 按 prefers-color-scheme 实测）。
// 供 iframe 类孤岛（live 预览 srcdoc）取色用：iframe 不继承父文档 data-theme。
function themeDark(){
var t=document.documentElement.getAttribute('data-theme');
if(t)return t==='dark';
return !!(window.matchMedia&&matchMedia('(prefers-color-scheme: dark)').matches);
}
// 快捷键速查（? 唤起）：数据驱动一张表，键盘可达（⌘K/⌘1-7/g 序列/⌘⇧I 既有绑定
// 的可发现层——不新增键位只补说明）。组三元组 [路由名, 展示名, 行]：视图专属段
// 仅当该路由在当前 hash 时展示（'全局' 恒展示）。
var SHORTCUTS=[
['全局','全局',[['⌘K / Ctrl+K','命令面板（文章/素材/命令混搜）'],['⌘1-7','按导航序切视图'],['g 然后 s/m/c/p/i/,','跳转 源/素材/工坊/发布/洞察/设置'],['⌘⇧I','灵感速记（任意视图）'],['/','聚焦当前视图搜索框'],['?','本速查'],['Esc','逐层关闭浮层']]],
['article','文章详情',[['⌘1-4','编辑/变体/检查/预览'],['⌘S','保存'],['⌘⏎','主操作（保存/批量/发布）']]],
['compose','创作工坊',[['⌘⏎','按反馈再生成']]],
['material','素材库',[['← →','灯箱上一张/下一张'],['Esc','关灯箱/抽屉']]],
['design','视觉编辑',[['Esc','收行内编辑']]]
];
function kbdPaint(){
var cur=routeInfo().name,h='';
SHORTCUTS.forEach(function(g){
if(g[0]!=='全局'&&g[0]!==cur)return;
h+='<div class="kbd-grp"><div class="kbd-grp-t">'+esc(g[1])+'</div>'+g[2].map(function(r){
return '<div class="kbd-row"><kbd>'+esc(r[0])+'</kbd><span>'+esc(r[1])+'</span></div>';}).join('')+'</div>';
});
$('kbd-body').innerHTML=h;
}
function kbdOpen(){kbdPaint();openDlg('kbd-modal','#kbd-close');}
function kbdClose(){closeDlg('kbd-modal');}
function pPaint(){
var p=state.pipe||{},b=$('pipe-progress');
// ARCH-1：article 未注入时面板 DOM 不在；重进 article 时 renderActions→pPaint 按 state.pipe 重绘，跳过不可观测
if(!b)return;
b.innerHTML=stepRows(p.steps)+(p.err?'<p class="action-hint" style="color:var(--crimson)">'+esc(p.err)+'</p>':'');
}
function hlSeg(t){
return String(t).replace(/^#{1,4}\s.+$/gm,function(m){return '<span class="tk-h">'+m+'</span>';})
.replace(/```[\s\S]*?(?:```|$)/g,function(m){return '<span class="tk-c">'+m+'</span>';})
.replace(/^&gt;.*$/gm,function(m){return '<span class="tk-q">'+m+'</span>';})
.replace(/`[^`\n]+`/g,function(m){return '<span class="tk-c">'+m+'</span>';})
.replace(/\*\*[^*\n]+?\*\*/g,function(m){return '<span class="tk-b">'+m+'</span>';})
.replace(/\[[^\]\n]+\]\([^)\n]*\)/g,function(m){return '<span class="tk-l">'+m+'</span>';})
.replace(/^(\s*)((?:[-*]|\d+\.)\s+(\[[ x]\]\s+)?)/gm,'$1<span class="tk-k">$2</span>');
}
function renderHl(sel){
var v=EA.value;
HL.innerHTML=((sel&&sel.e>sel.s)?hlSeg(esc(v.slice(0,sel.s)))+'<span class="tk-mark">'+hlSeg(esc(v.slice(sel.s,sel.e)))+'</span>'+hlSeg(esc(v.slice(sel.e))):hlSeg(esc(v)))+'\n';
}
function hideBubble(){AB.hidden=true;state.sel=null;renderHl();}
function bindCore(){
window.addEventListener('hashchange',renderRoute);
$('refresh-btn').addEventListener('click',onRefresh);
document.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
// F1：CM5 编辑器已消费的键（⌘K/⌘F…）不再触发全局快捷键
if(e.defaultPrevented)return;
// 确认框打开时全局快捷键一律失效：否则 ⌘K 还能开调色板、⌘2/⌘7 还能切视图，调色板项
// 又能再弹一层确认——「模态」就名存实亡了（真浏览器复现，提示词中心 R3）。
// Escape 不走这里：askConfirm 自己挂了监听，会把它结算成「取消」。
if(!$('modal').hidden)return;
if((e.metaKey||e.ctrlKey)&&(e.key==='k'||e.key==='K')){e.preventDefault();$('cp').hidden?cpOpen():cpClose();return;}
// N-2 灵感速记（2026-11-21）：⌘⇧I/Ctrl+Shift+I 任意视图唤起 spark 浮层
// （零摩擦——按下到存盘两秒内；与 ⌘K 同层绑定，防浏览器 DevTools 抢占尽力拦截）
// 验收项 6 防误触：输入框内（含 CM5 隐藏 textarea / contenteditable）不劫持——
// 与下方 g 序列同款守卫；用户在编辑器里按 Ctrl+Shift+I 是文本操作，不是开浮层。
// 守卫只折进本条件（不用 blanket return），输入框内 ⌘K/⌘1-7/Escape 行为零变更。
if(!(e.target.closest&&e.target.closest('input,select,textarea,[contenteditable]'))&&(e.metaKey||e.ctrlKey)&&e.shiftKey&&(e.key==='i'||e.key==='I')){e.preventDefault();sparkBox?sparkClose():sparkOpen();return;}
// ⌘1-7 分域（深构 §5.1/§八-4 裁决；2026-11-17 集成轮自 design 域修为全局）：
// 视图外管七视图导航；#article 内 ⌘1-4 仍是 Tab 切换（彼视图优先）、⌘5-7 导航。
// ⌘1-4 的 setTab 经 VAPI.article（A 类专项：core 不再直呼 article 视图函数）
if((e.metaKey||e.ctrlKey)&&e.key>='1'&&e.key<='7'){
e.preventDefault();
var a1=VAPI.article;
// #article 内 ⌘1-4 视图装载窗口（ensureView 未完成、VAPI.article 未登记）消费为
// no-op，绝不回落 DNAV 导航——否则窗口期 ⌘2 会被劫持到 #material，违反「彼视图
// 优先」契约（2026-11-22 e2e 实测判例：15s 内 panel-variants 恒 hidden、快照落
// #material 暂无素材）。
if(!$('view-article').hidden&&+e.key<=4){if(a1&&a1.setTab)return a1.setTab(['edit','variants','checks','preview'][+e.key-1],true);return;}
location.hash='#'+DNAV[+e.key-1];return;
}
// P4 g 序列（§5.1）：首键 g 后 600ms 内待次键（g s/m/c/p/i 与 g ,）；输入框内不劫持
if(!e.metaKey&&!e.ctrlKey&&!e.altKey&&!e.target.closest('input,select,textarea')){
if(gSeq){gSeq=0;var gh=e.key===','?'settings':GK[e.key];if(gh){e.preventDefault();location.hash='#'+gh;}return;}
if(e.key==='g'){gSeq=1;setTimeout(function(){gSeq=0;},600);return;}
// FEAT-5 键盘可达：? 唤快捷键速查；/ 聚焦当前视图搜索框（映射见 KFOCUS——
// 各视图主搜索入口统一入口键，零视图块改动）。二者沿用 g 序列同款「输入框外」守卫。
if(e.key==='?'){e.preventDefault();kbdOpen();return;}
if(e.key==='/'){var kf=KFOCUS[routeInfo().name];if(kf){var ke=$(kf);if(ke){e.preventDefault();ke.focus();if(ke.select)ke.select();}}return;}
}
if(e.key==='Escape'){
if(sparkBox){sparkClose();return;}
if(!$('cp').hidden){cpClose();return;}
// FEAT-5：速查弹层与其他浮层同层可关
if(!$('kbd-modal').hidden){kbdClose();return;}
var dEsc=DM_ESC.filter(function(d){var m=$(d);return m&&!m.hidden;});
// UIX-3：登记制弹窗 Esc 兜底（纯 hidden 关闭族；有专属收尾的 im/design 不在此列）
if(dEsc.length){dEsc.forEach(closeDlg);return;}
if(!$('ctx').hidden){ctxHide();return;}
// ARCH-1：article 未注入时 AB 为 null（注入前隐藏态语义等价——跳过）
if(AB&&!AB.hidden)hideBubble();
if(!$('viewer').hidden)closeDlg('viewer');
if(!JM.hidden){JM.hidden=true;jobsPollStop();}
}
});
// FEAT-5：/ 的视图→搜索框映射（无主搜索框的视图不映射，/ 静默——不抢浏览器快捷键）
var KFOCUS={material:'mat-search',books:'bk-search-box',publish:'fetch-url'};
$('kbd-modal').addEventListener('click',function(e){if(e.target===this)kbdClose();});
$('kbd-close').addEventListener('click',kbdClose);
$('cp').addEventListener('click',function(e){if(e.target===this)cpClose();});
$('cp-input').addEventListener('input',function(){CP.cur=0;cpBuild(this.value);});
$('cp-input').addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();if(CP.items.length){CP.cur=(CP.cur+(e.key==='ArrowDown'?1:-1)+CP.items.length)%CP.items.length;cpRender();}}
else if(e.key==='Enter'){e.preventDefault();if(CP.items[CP.cur]){var it=CP.items[CP.cur];cpClose();it.run();}}
else if(e.key==='Escape'){e.stopPropagation();cpClose();}
});
$('cp-list').addEventListener('click',function(e){var row=e.target.closest('[data-cp]');if(!row)return;var it=CP.items[+row.getAttribute('data-cp')];if(it){cpClose();it.run();}});
on2('jobs-btn',async function(){JM.hidden=!JM.hidden;if(!JM.hidden){await refreshJobs();jobsPollStop();jobsPoll=setInterval(refreshJobs,3000);}else jobsPollStop();});
JM.addEventListener('click',function(e){
var b=e.target.closest('[data-resend]');if(b){handleResend(b.getAttribute('data-resend'));return;}
var v=e.target.closest('[data-view-job]');if(v){var j=state.jobs.find(function(x){return x&&x.id===v.getAttribute('data-view-job');});if(j)viewJob(j);return;}
if(e.target.closest('#jobs-clear')){state.jobs.forEach(function(j){if(j&&j.status==='done')jobsDismissed[j.id]=1;});renderJobs();}
});
document.addEventListener('click',function(event){if(!$('ctx').hidden)ctxHide();if(!event.target.closest('#jobs-wrap')){JM.hidden=true;jobsPollStop();}});
on2('settings-btn',function(){location.hash='#settings';});
$('theme-toggle').addEventListener('click',cycleTheme);
// §2.3 徽标深链：未读→素材库未读档、待审→发布中心待审档、失败源→源中枢
function badgeGo(h){if(location.hash===h){renderRoute();return;}location.hash=h;}
on2('nav-badge-material',function(e){e.preventDefault();e.stopPropagation();badgeGo('#material?tab=unread');});
on2('nav-badge-publish',function(e){e.preventDefault();e.stopPropagation();badgeGo('#publish?filter=pending');});
on2('nav-badge-sources',function(e){e.preventDefault();e.stopPropagation();badgeGo('#sources');});
// UIX-3 键盘可达：rail 徽标补 tabindex/role=button + Enter/Space 激活
QA('.nav-badge').forEach(function(b){b.setAttribute('tabindex','0');b.setAttribute('role','button');b.addEventListener('keydown',function(e){if(e.key==='Enter'||e.key===' '){e.preventDefault();b.click();}});});
on2('cp-btn',function(){$('cp').hidden?cpOpen():cpClose();});
on2('rail-fold',function(){var r=document.documentElement,f=r.getAttribute('data-rail')==='min';if(f)r.removeAttribute('data-rail');else r.setAttribute('data-rail','min');try{localStorage.setItem('musespiral-rail',f?'max':'min');}catch(e){}this.title=f?'折叠导航轨':'展开导航轨';this.setAttribute('aria-label',this.title);});
// cred-verify-btn 绑定已迁 @view:settings（按钮属设置 DOM，renderSettings 调用
// 因此视图内闭环——A 类专项 2026-11-20）
}
/*__MDPUB_UI_SPLIT__*/
var ICONS={
file:'<path d="M13.8 3H7.2A1.7 1.7 0 0 0 5.5 4.7v14.6A1.7 1.7 0 0 0 7.2 21h9.6a1.7 1.7 0 0 0 1.7-1.7V7.6L13.8 3z"/><path d="M13.5 3.2v4.6h4.7"/>',
edit:'<path d="M12.4 20h8.1"/><path d="M16.7 3.6a2 2 0 0 1 2.8 2.8L7.5 18.4 3.5 19.5l1.1-4L16.7 3.6z"/>',
eye:'<path d="M2.5 12S6 5.8 12 5.8 21.5 12 21.5 12 18 18.2 12 18.2 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
check:'<path d="M4.5 12.6l4.8 4.8L19.5 6.9"/>',
warning:'<path d="M12 4L2.8 19.6h18.4L12 4z"/><path d="M12 10v4.2"/><path d="M12 17.3h.01"/>',
error:'<circle cx="12" cy="12" r="8.6"/><path d="M12 7.6v5"/><path d="M12 16.4h.01"/>',
refresh:'<path d="M20.9 11.2a9 9 0 1 0-.5 3.9"/><path d="M21 4.5v6.7h-6.7"/>',
download:'<path d="M12 3.5v11.2"/><path d="M7.5 10.6l4.5 4.5 4.5-4.5"/><path d="M4.5 20h15"/>',
upload:'<path d="M12 14.7V3.5"/><path d="M7.5 7.6L12 3.1l4.5 4.5"/><path d="M4.5 20h15"/>',
publish:'<path d="M21 3L10.8 13.2"/><path d="M21 3l-6.6 18-3.6-7.8L3 9.6 21 3z"/>',
star:'<path d="M12 3.4l2.6 5.3 5.8.9-4.2 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8L3.6 9.6l5.8-.9L12 3.4z"/>',
clock:'<circle cx="12" cy="12" r="8.6"/><path d="M12 7.4V12l3.2 1.9"/>',
tag:'<path d="M3.6 11.7V4.4a.8.8 0 0 1 .8-.8h7.3l8.7 8.7a1.2 1.2 0 0 1 0 1.7l-6.4 6.4a1.2 1.2 0 0 1-1.7 0L3.6 11.7z"/><path d="M7.8 7.8h.01"/>',
user:'<circle cx="12" cy="8.2" r="3.9"/><path d="M4.8 20.2a7.2 7.2 0 0 1 14.4 0"/>',
search:'<circle cx="11" cy="11" r="6.6"/><path d="M15.9 15.9L20.5 20.5"/>',
settings:'<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1.5 14h5M9.5 8h5M17.5 16h5"/>',
bell:'<path d="M18 8.4a6 6 0 0 0-12 0c0 6.6-2.7 8.6-2.7 8.6h17.4S18 15 18 8.4z"/><path d="M13.8 20.6a2 2 0 0 1-3.6 0"/>',
close:'<path d="M6 6l12 12M18 6L6 18"/>',
comment:'<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
'arrow-left':'<path d="M20 12H4.4"/><path d="M10.5 5.9L4.4 12l6.1 6.1"/>',
'arrow-right':'<path d="M4 12h15.6"/><path d="M13.5 5.9l6.1 6.1-6.1 6.1"/>',
plus:'<path d="M12 5.5v13M5.5 12h13"/>',
trash:'<path d="M4 7h16"/><path d="M9.5 7V4.6h5V7"/><path d="M6.3 7l.9 13.4h9.6L17.7 7"/><path d="M10.2 10.8v5.8M13.8 10.8v5.8"/>',
'external-link':'<path d="M18 13.5v5.7a1.8 1.8 0 0 1-1.8 1.8H5.8A1.8 1.8 0 0 1 4 19.2V8.8A1.8 1.8 0 0 1 5.8 7h5.7"/><path d="M15 3.5h5.5V9"/><path d="M10 14L20.5 3.5"/>',
docs:'<path d="M9.2 3h5.4l3.9 3.9V17"/><path d="M14.3 3.1v4.2h4.2"/><path d="M5.6 7h5.4l3.9 3.9v9.6a1.5 1.5 0 0 1-1.5 1.5H5.6a1.5 1.5 0 0 1-1.5-1.5V8.5A1.5 1.5 0 0 1 5.6 7z"/><path d="M7.6 13.4h4.4M7.6 16.6h3"/><path d="M18.5 19.6v.01"/>',
sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2.6v2.3M12 19.1v2.3M2.6 12h2.3M19.1 12h2.3M5.4 5.4l1.6 1.6M17 17l1.6 1.6M18.6 5.4L17 7M7 17l-1.6 1.6"/>',
// D2 素材类型图标 6 枚（终评 §三 P1-D2：image/video 原同用 eye 零区分）——
// 矩形+山+日 / 播放三角 / 链两环 / 同心弧+点 / 地球经纬 / 菱形+箭头
image:'<path d="M5.2 4.7h13.6a1.7 1.7 0 0 1 1.7 1.7v11.2a1.7 1.7 0 0 1-1.7 1.7H5.2a1.7 1.7 0 0 1-1.7-1.7V6.4a1.7 1.7 0 0 1 1.7-1.7z"/><circle cx="9" cy="9.6" r="1.5"/><path d="M5.5 17.6l3.7-3.7 3 3 2.7-2.7 4.6 4.6"/>',
video:'<path d="M8.4 5.9v12.2L18.9 12z"/>',
link:'<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
radar:'<circle cx="7.2" cy="12" r="1.3"/><path d="M7.2 7.7a4.3 4.3 0 0 1 0 8.6"/><path d="M7.2 3.7a8.3 8.3 0 0 1 0 16.6"/>',
globe:'<circle cx="12" cy="12" r="8.6"/><path d="M3.4 12h17.2"/><path d="M12 3.4a13.6 13.6 0 0 1 0 17.2a13.6 13.6 0 0 1 0-17.2z"/>',
derived:'<path d="M7.6 13l3.4 3.4-3.4 3.4-3.4-3.4z"/><path d="M12.6 11.9L20.4 4.1"/><path d="M15.4 4.1h5v5"/>',
moon:'<path d="M20.4 14.2A8.6 8.6 0 0 1 9.8 3.6a8.6 8.6 0 1 0 10.6 10.6z"/>',
monitor:'<path d="M4.7 4.5h14.6c.9 0 1.7.8 1.7 1.7v9.6c0 .9-.8 1.7-1.7 1.7H4.7c-.9 0-1.7-.8-1.7-1.7V6.2c0-.9.8-1.7 1.7-1.7z"/><path d="M9.2 21h5.6M12 17.7V21"/>',
command:'<path d="M18 3a3 3 0 0 0-3 3v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3V6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3"/>',
'panel-left':'<path d="M5.2 4.5h13.6c.9 0 1.7.8 1.7 1.7v11.6c0 .9-.8 1.7-1.7 1.7H5.2c-.9 0-1.7-.8-1.7-1.7V6.2c0-.9.8-1.7 1.7-1.7z"/><path d="M9.7 4.5v15"/>',
// PL-3 插件系统 2 枚（2026-11-20）：play=运行按钮/日志行；flow=流水线节点链（导航与画布箭头）
play:'<path d="M8 5.2v13.6L19 12z"/>',
flow:'<path d="M3 9h5v6H3z"/><path d="M16 9h5v6h-5z"/><path d="M8.2 12h4.6"/><path d="m11 9.6 2.4 2.4-2.4 2.4"/>',
// Tier C F0（2026-12-04）：book=摊开的书卷（#book 书稿视图导航项，原型 scroll 图标 24 化）
book:'<path d="M12 6.1C10.7 4.9 8.8 4.2 6 4.2A1.7 1.7 0 0 0 4.3 5.9v10.4a1.7 1.7 0 0 0 1.7 1.7c2.8 0 4.7.7 6 1.8 1.3-1.1 3.2-1.8 6-1.8a1.7 1.7 0 0 0 1.7-1.7V5.9A1.7 1.7 0 0 0 18 4.2c-2.8 0-4.7.7-6 1.9z"/><path d="M12 6.1v13.7"/>'
};
var TAG='<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7">';
function icon(name){return ICONS[name]?TAG+ICONS[name]+'</svg>':'';}
window.mdpubIcon=icon;
function mountChrome(){var nodes=QA('[data-icon]');for(var i=0;i<nodes.length;i++){nodes[i].innerHTML=icon(nodes[i].getAttribute('data-icon'));}var a=$('server-addr');if(a)a.textContent=location.host||'本地文件';}
mountChrome();

