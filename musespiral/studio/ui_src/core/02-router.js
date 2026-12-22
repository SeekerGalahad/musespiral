function detailTitle(path){
if(state.detail&&state.detail.title) return String(state.detail.title);
var item=state.articles.find(function(a){ return a.path===path;});
return item&&item.title?String(item.title) :path;
}
async function loadArticles(force){
if(state.articlesLoaded&&!force) return;
if(!state.articlesLoaded) renderSkeleton();
try{
var data=await getJSON(articlesPath());
state.articles=Array.isArray(data.articles)?data.articles :[];
state.articlesLoaded=true;
}catch(err){
state.articles=[];
toast('加载文章队列失败：'+err.message,ER);
}
renderRoot();
}
async function loadPlatforms(force){
if(state.platforms.length&&!force) return;
try{
var data=await getJSON('/api/platforms');
state.platforms=Array.isArray(data)?data :[];
state.platFail='';
}catch(err){
state.platforms=[];
state.platFail=err.message||'服务未响应';
}
}
// FEAT-P1B：写作节奏读面（纯读）；真身归 core 段（A 类专项：load* 工具归 core，
// 消费点=@view:insight 的 renderWriting；失败置 null 由视图走空态引导不报错）。
async function loadWriting(force){
if(state.writing&&!force) return;
try{
state.writing=await getJSON('/api/writing_stats');
}catch(err){
state.writing=null;
}
}
async function loadDetail(path,force){
if(!force&&state.detail&&state.detailPath===path) return state.detail;
try{
state.detail=await getJSON(articlePath(path));
state.detailPath=path;
}catch(err){
state.detail=null;
state.detailPath=path;
toast('加载文章详情失败：'+err.message,ER);
}
return state.detail;
}
function renderRoot(){
var label=(state.meta&&state.meta.root)||rootLabel();
$('root-path').textContent=label;
}
// 视图标题（重构设计 §2.1 顶栏 breadcrumb；v1.1 轨道 A1：6 域一级导航 + 域内子标签）
var CRUMBS={home:'今日工作台',sources:'源中枢',material:'素材库',books:'书籍',compose:'创作工坊',design:'视觉编辑',publish:'发布中心',insight:'洞察',settings:'设置',article:'文章详情',plugins:'插件','plugin-run':'流水线',prompts:'提示词',book:'书稿',reader:'阅读'};
var DOMAIN_OF={sources:'material',books:'material',reader:'material',article:'compose',book:'compose',prompts:'compose',plugins:'insight','plugin-run':'insight'};
var DOMAIN_TABS={material:[['material','素材库','#material'],['sources','源中枢','#sources'],['books','书籍与书源','#books']],compose:[['compose','创作工坊','#compose'],['book','长篇书稿','#book'],['prompts','提示词','#prompts']],insight:[['insight','洞察复盘','#insight'],['plugin-run','流水线','#plugin-run'],['plugins','插件','#plugins']]};
function renderNav(view){
var dom=DOMAIN_OF[view]||view;
QA('[data-nav]').forEach(function(el){
var on=el.getAttribute('data-nav')===dom;
el.classList.toggle('is-active',on);
// UIX-3 无障碍：当前视图导航项标 aria-current=page（读屏/键盘用户的「你在哪」）
if(on)el.setAttribute('aria-current','page');else el.removeAttribute('aria-current');
});
var c=$('crumb-title');if(c)c.textContent=CRUMBS[view]||view;
var st=$('domain-subtabs');
if(st){
var tabs=DOMAIN_TABS[dom];
if(tabs){st.hidden=false;st.innerHTML=tabs.map(function(t){var act=(t[0]===view||(view==='article'&&t[0]==='compose')||(view==='reader'&&t[0]==='books'));return '<a class="domain-subtab'+(act?' is-active':'')+'" href="'+t[2]+'"'+(act?' aria-current="page"':'')+'>'+t[1]+'</a>';}).join('');}
else{st.hidden=true;st.innerHTML='';}
}
}
var VIEWS=['home','sources','material','books','compose','design','publish','insight','article','settings','plugins','plugin-run','prompts','book','reader'];
// 旧 hash 别名（P1 视图重命名，深链兼容）：queue→publish / dashboard→insight / discover→material
// PL-3：plugin-pipeline（画布按流水线定义打开）别名到 plugin-run 视图（插件系统设计 §八/评审 §2.3 拆分）
var HALIAS={queue:'publish',dashboard:'insight',discover:'material','plugin-pipeline':'plugin-run',manuscript:'book'};
function showView(view){
// P1-1 浮层统一收口（2026-11-25 R2 交互批）：视图**切换**（CURVIEW 变化）即
// 离开当前上下文——壳级浮层与阅读面板一并关净（⌘K 面板跨视图残留遮挡页面
// 判例：切走再切回视图不残留打开的弹层）；同视图 hash 变化（深链/参数筛选）
// 不触发，不误伤用户开着的弹层。closeOverlays 见 VAPI 声明后定义块。
if(CURVIEW!==view){CURVIEW=view;closeOverlays();}
VIEWS.forEach(function(name){
var el=$('view-'+name);
if(el) el.hidden=name!==view;
});
renderNav(view);
}
// M3 视图懒加载（幂等 Promise；失败清缓存可重试）。视图用顶层函数声明，注入即定义。
// ARCH-1 壳 HTML 外移 + ② CSS 拆分：非 publish 视图的 HTML 骨架与专属样式都不在
// 首屏（壳内是空占位 <section id="view-<name>" hidden>）——装载三步走：先
// assets/views/<view>.css（<link> 样式先于骨架注入，进视图零裸闪）再
// assets/views/<view>.html.js（innerHTML 填充占位 + __onViewHtml 补装钩子）最后
// assets/views/<view>.js（行为脚本）；首屏 publish 的 HTML/CSS 都在壳+core.css，
// 跳过前两步不触发懒加载。样式/骨架产物由 build_ui.py 每懒视图一份（缺文件即
// 装载失败走 catch 清缓存可重试，与脚本缺文件同语义）。
var __viewPromises={};
// UIX-3 视图子拆分首载映射：material 三拆后首载 -core（drawer/media 由视图内 matPart 按需拉取）；
// 提示词中心 W3 两拆后同理（prompts 首载 -core，copilot 由 VAPI.prompts.enter 里 pmPart 拉取）
var VJS={material:'material-core.js',prompts:'prompts-core.js'};
function __loadScript(src){return new Promise(function(res,rej){
var s=document.createElement("script");s.src=src;
s.onload=res;s.onerror=function(){rej(new Error("脚本加载失败: "+src));};
document.head.appendChild(s);});}
function __loadCss(src){return new Promise(function(res,rej){
var l=document.createElement("link");l.rel="stylesheet";l.href=src;
l.onload=res;l.onerror=function(){rej(new Error("样式加载失败: "+src));};
document.head.appendChild(l);});}
// 闭环收口 C4（2026-12-01）共享块装载器：assets/imagegen.{css,js}（生成面板，不属于任何视图——不进
// EXPECTED_SUBVIEWS、不进壳：壳引用清单被锁为 core.css/core.js/src/main.js 三条，首屏不背共享块字节）。
// 幂等 Promise、失败清缓存可重试（pmPart/matPart 同款）；样式先于脚本（与 ensureView 同序，面板首绘
// 不裸闪）。装载顺序契约=core.js（壳首屏）→ 本函数 → 调用点视图块里的接线代码（.then 之后才碰 MG）。
var __mgP=null;
function mgLoad(){
if(!__mgP)__mgP=__loadCss("assets/imagegen.css").then(function(){return __loadScript("assets/imagegen.js");}).catch(function(err){__mgP=null;throw new Error("生成面板装载失败（"+err.message+"）");});
return __mgP;}
var RATIO_PX=[['1:1','1024x1024'],['3:4','768x1024'],['3:2','1536x1024'],['16:9','1536x864'],['9:16','864x1536']];
var SLOT_RE=/\{\{([^{}]+)\}\}/g;
function toPx(z){z=String(z||'');return RATIO_PX.filter(function(a){return a[0]===z||a[1]===z;}).map(function(a){return a[1];})[0]||'';}
function slotsOf(b){var out=[],m;SLOT_RE.lastIndex=0;while((m=SLOT_RE.exec(String(b||'')))){var k=m[1].trim();if(k&&out.indexOf(k)<0)out.push(k);}return out;}
function renderSlots(b,v){return String(b||'').replace(SLOT_RE,function(w,k){k=k.trim();return v[k]?v[k]:w;});}
var MG_COVER={mp:[900,383,'公众号','2.35:1'],xhs:[1242,1656,'小红书','3:4'],channels:[1080,1080,'视频号','1:1'],douyin:[1080,1440,'抖音','3:4']};
function coverSpec(p){var c=MG_COVER[p];return c?{r:c[0]/c[1],t:c[2]+'封面 '+c[0]+'×'+c[1]+'（'+c[3]+'）'}:{r:16/9,t:'封面按 16:9（平台未知或无固定规格）'};}
function cropStyle(n,p){var c=coverSpec(p),r=n.w&&n.h?n.w/n.h:c.r,w=r>c.r,x=(w?1-c.r/r:1-r/c.r)/2*100,a=(w?0:x).toFixed(1),b=(w?x:0).toFixed(1);return '--t:'+a+'%;--b:'+a+'%;--l:'+b+'%;--r:'+b+'%';}
function parentIdx(L,n){var k=n.parent_preview_id?'preview_id':(n.parent_material_id?'material_id':'');return k?L.findIndex(function(m){return m[k]===n['parent_'+k];}):-1;}
function node(s){return s.nodes.filter(function(n){return n.preview_id===s.cur;})[0]||null;}
function idle(s){s.st=s.nodes.length?'ok':'idle';}
function src(n,s){return n.adopted&&n.material_id?'/api/materials/file?id='+n.material_id+'&variant=full':((s.meta[n.preview_id]||{}).url||'');}
// 共享生成面板的三个无闭包渲染函数（闭环收口验收 2026-12-02 自 imagegen.js 迁入以守其 24,000 档：只用 esc 与实例状态 s，
// 不碰闭包；与上方 node/idle/src 同类）。填值表单 / 集合下拉 / 标签 chip 的 innerHTML 全在这里算，行为零变化。
var MG_COLORS=['vermilion','indigo','jade','amber','slate'];
function mgSlots(s){
var q=s.q('slots');q.hidden=!s.slots.length;
q.innerHTML=s.slots.map(function(k){var o=s.slotDef[k]||{},v=s.vals[k]||'',at=` data-slot="${esc(k)}"${s.miss.indexOf(k)>=0?' aria-invalid="true"':''}`,c=o.choices&&o.choices.length?`<select class="input"${at}><option value="">请选择</option>${o.choices.map(function(x){return `<option${x===v?' selected':''}>${esc(x)}</option>`;}).join('')}</select>`:`<input class="input"${at} value="${esc(v)}">`;
return `<label class="field"><span>${esc(o.label||k)}</span>${c}${o.hint?`<small>${esc(o.hint)}</small>`:''}</label>`;}).join('');
}
function mgColl(s){
var c=s.coll==='__new'?s.nc.color:((s.colls.filter(function(x){return x.id===s.coll;})[0]||{}).color||''),d=s.q('dot');
s.q('coll').innerHTML='<option value="">不加入集合</option>'+s.colls.map(function(x){return `<option value="${esc(x.id)}"${x.id===s.coll?' selected':''}>${esc(x.name)}（${x.active_member_count||0}）</option>`;}).join('')+'<option value="__new"'+(s.coll==='__new'?' selected':'')+'>新建集合…</option>';
d.hidden=!c;d.style.background=`var(--${c},var(--ink-2))`;
s.q('newc').hidden=s.coll!=='__new';
s.q('ncd').innerHTML=MG_COLORS.map(function(k){return `<button class="cf-dot${k===s.nc.color?' on':''}" data-mg="nc" data-v="${k}" style="background:var(--${k},var(--ink-2))" aria-label="集合颜色 ${k}" aria-pressed="${k===s.nc.color}"></button>`;}).join('');
}
function mgTags(s){s.q('tags').innerHTML=s.tags.map(function(t){return `<span class="badge mg-tag">${esc(t)}<button data-mg="rmtag" data-v="${esc(t)}" aria-label="移除标签 ${esc(t)}">×</button></span>`;}).join('');}
// HTML 注入后的补装钩子：①mountChrome 重跑（[data-icon] 图标装配在 core 装载时
// 只覆盖壳，懒视图的图标在此补）；②article 编辑器全局重抓取；③绑定型独立产物
// （outline/rolling/dual/tts/versions/quickstart）boot 时目标 DOM 未到即早退，
// 在此重调（各文件自带幂等门，重复调用零副作用）。
var VSTANDALONE={compose:['__mdpubOutline','__mdpubRolling','__mdpubDual','__mdpubNovel'],article:['__mdpubTts','__mdpubVersions'],insight:['__mdpubQuickstart']};
function __onViewHtml(view){
mountChrome();
if(view==='article')bindEditorRefs();
// W2 重设计（2026-11-24）：src-clip-btn/src-crawl-btn 退役——剪藏/爬取入口
// 并入统一搜索流（粘贴网址 → reader 视图网页阅读 → adopt/crawl），无骨架按钮可绑。
if(view==='material')on2('mat-reg-btn',function(){clipOpen('video');});
// FEAT-5 骨架屏（首访窗口）：HTML 已注入、enter 的数据在途——列表区先画骨架，
// 免「空白/空态误闪」（renderMaterials 首轮 state.mats=[] 时 mat-empty 会闪「暂无素材」）。
// 只在首访走这段（ensureView 缓存后 __onViewHtml 不再执行；回访旧列表保持不闪）。
if(view==='material'&&!(state.mats||[]).length){var ml=$('mat-list');if(ml)ml.innerHTML=skelCards(4);}
if(view==='sources'&&!matSrcs().length){var sr=$('src-rows');if(sr)sr.innerHTML='<tr><td colspan="9"><div class="skel">'+skelRows(4)+'</div></td></tr>';}
var xs=VSTANDALONE[view];
if(xs)xs.forEach(function(g){var w=window[g];if(w&&w.boot)w.boot();});
}
function ensureView(view){
if(!__viewPromises[view]){__viewPromises[view]=(view==='publish'?Promise.resolve():__loadCss("assets/views/"+view+".css").then(function(){return __loadScript("assets/views/"+view+".html.js");}).then(function(){__onViewHtml(view);})).then(function(){return __loadScript("assets/views/"+(VJS[view]||view+".js"));}).catch(function(err){delete __viewPromises[view];throw new Error("视图装载失败: "+view+"（"+err.message+"）");});}
return __viewPromises[view];}
// ── 跨视图调用治理（2026-11-20 台账 A 类专项）──────────────────────────
// M3 拆分初期靠「core 预置 no-op 占位符 + 视图顶层同名函数覆盖」兜底跨块调用——
// 视图未注入时调用被静默吞掉（台账 A-1~A-5），且 matActsClick 一类局部函数在
// core 侧根本不可达（ctx 菜单点击即 ReferenceError）。治理后契约：
//   1. core 只经 VAPI 注册表触达视图函数（enter=路由入口 / repaint=任务后台
//      完成后的当前视图重绘 / article.setTab=⌘1-4·cpGo 快路径）；
//   2. 各视图脚本注入时顶层登记（ensureView 完成即就绪，消费必在注入后）；
//   3. 无视图状态依赖的装载/渲染工具（load*/dkey/renderSkeleton/pPaint 等）
//      真身归 core 段，占位符整族退役（检测器=scripts/audit_cross_view_deps.py）。
// repaint 只登记原 refreshArticleState 会重绘的五视图（books/compose/design/
// plugins/plugin-run 维持原「后台任务不触发重绘」语义，未登记即 no-op）。
var VAPI={};
// ── P1-1 浮层统一收口（2026-11-25 R2 交互批）──────────────────────────────
// 视图切换时关净「壳级浮层 + 阅读面板 + 视图内弹窗」，复用既有关闭函数不新写
// 关闭逻辑：cpClose（⌘K 残留判例）/ ctxHide / jobs-menu 收起停轮询 / sparkClose /
// closeDlg 族（壳 modal·clip-form·viewer·kbd-modal + 视图内 src-form/src-aicfg/
// coll-form/cv-pm/sc-modal/cm-ch-modal/im/dv-sw/dv-ex + 两抽屉 src-drawer/mat-drawer
// + material 两面板 syn-panel/gen-panel——懒视图未注入时 closeDlg 自带 null 守卫
// 即 no-op）；阅读面板经 VAPI.reader.close（跨视图治理契约：rdClose 真身在
// reader 视图块内，core 不直呼）。#modal（askConfirm）先按「取消」结算再收口：
// 悬挂的确认一旦被后续无关确认的「确认」点触发，就会执行已离开上下文的动作
// （判例见 _confirmAbort 注释）；结算后 onOk/onCancel 已摘除，之后点不到。
// im 有状态机但 imOpen 首态自清（§3.3），纯 hidden 复位安全。
// mg-drawer=闭环收口 C4 生成面板抽屉（imagegen.js 自建，切视图只 hidden；mountDrawer 复用同元素）
var OVERLAY_DLGS=['modal','clip-form','viewer','kbd-modal','src-form','src-aicfg','coll-form','mat-cm-pick','cv-pm','sc-modal','cm-ch-modal','im','dv-sw','dv-ex','src-drawer','mat-drawer','syn-panel','gen-panel','mg-drawer'];
var CURVIEW='';
function closeOverlays(){
cpClose();
var rp=$('reader-pane'),vr=VAPI.reader;
if(rp&&!rp.hidden&&vr&&vr.close)vr.close();
if(sparkBox)sparkClose();
ctxHide();
if(!JM.hidden){JM.hidden=true;jobsPollStop();}
if(_confirmAbort)_confirmAbort(false);
OVERLAY_DLGS.forEach(closeDlg);
}
// 返回 repaint 结果（Promise 或同步返回值）——调用方可 await（refreshArticleState
// 原语义即等待重绘完成），也可不 await（matIngest 等原同步触发点）。
function viewRepaint(view){var a=VAPI[view];return a&&a.repaint?a.repaint():undefined;}
function articleStatus(a){return String(a.status||'draft');}
function I(n){return typeof mdpubIcon==='function'?mdpubIcon(n):'';}
var PN={xhs:'小红书',channels:'视频号',douyin:'抖音',zhihu:'知乎'};
function routeInfo(){
var raw=(location.hash||'#home').replace(/^#/,'');
var at=raw.indexOf('?');
return{
name:(at>=0?raw.slice(0,at) :raw)||'home',
params:new URLSearchParams(at>=0?raw.slice(at+1):'')
};
}
var MV='home material books sources compose publish insight prompts plugins plugin-run settings design article book reader'.split(' ');
function isMV(v,r){var k=v=='material'?'mat':v=='plugin-run'?'plugin_run':v;return MV.indexOf(v)>=0&&!(r&&r.params&&r.params.get('legacy_'+k))&&!!(window.__msDist||document.querySelector('script[src*="assets/src/main.js"]'));}
function nvc(v,s){dispatchEvent(new CustomEvent('ms:'+(v=='material'?'materials':v)+'-changed',{detail:{source:s||'core'}}));}
async function sM(s,v,r){nvc('material',s);if(VAPI.material){await loadMaterials();if(r)renderCollRail();}if(v)viewRepaint(v);}
async function renderRoute(){
var route=routeInfo();
// hash 路由白名单（v1.1 轨道 A1）：6 域 + #home 默认落点 + 14 旧 hash 100% 兼容
var view=HALIAS[route.name]||route.name;
if(VIEWS.indexOf(view)<0)view='home';
showView(view);
if(isMV(view,route)){dispatchEvent(new CustomEvent('ms:view-enter',{detail:{view:view,route:route}}));renderRoot();return;}
// M3：脚本注入完成后再渲染视图
await ensureView(view);
// 各视图登记的路由入口（分支体见各 @view 块 VAPI.<view>=…）
var va=VAPI[view];
if(va&&va.enter)await va.enter(route);
window.dispatchEvent(new CustomEvent('ms:view-enter',{detail:{view:view,route:route}}));
renderRoot();
}
var DD=[['深度','depth',40],['独特','uniqueness',30],['可读','readability',20],['适配','adaptability',10]];
async function loadSettings(){
try{
state.settings=await getJSON('/api/settings');
state.setFail='';
}catch(err){state.settings=null;state.setFail=err.message||'服务未响应';}
}
function matSrcs(){return (state.settings&&state.settings.sources&&state.settings.sources.list)||[];}
// 源中枢数据面（契约 §2.1-1）：GET /api/sources 与 settings.sources 同源同形，取其权威行
async function loadSources(){
try{var d=await getJSON('/api/sources');
if(state.settings)state.settings.sources=d;else state.settings={sources:d};
state.srcFail='';
}catch(err){state.srcFail=err.message||'服务未响应';}
}
async function refreshSrcData(){await Promise.all([loadSettings(),loadSources()]);}
// 源采集（跨视图共享，归 core 段）：消费点在 @view:sources 两处（源行刷新/全部采集）
// 与 @view:material 一处（素材页头）——2026-11-20 修红：原在 @view:material，M3 懒
// 加载后直入 #sources 时占位 no-op → 源中枢两采集入口失灵；归 core 后三处消费同真身
// （loadMaterials/renderSources/renderMaterials 仍为视图占位，运行期求值，语义不变）
async function matIngest(sid){
	try{
	var d=await postJSON('/api/action/ingest',sid?{source_id:sid,confirm:true}:{all:true,confirm:true});
	await queued(d.job_id);
	nvc('material','ingest');
	await Promise.all([loadMaterials(),refreshSrcData()]);
	if(!$('view-sources').hidden)viewRepaint('sources');
	viewRepaint('material');
	}catch(err){toast('刷新任务提交失败：'+err.message,ER);}
	}
// 7 类型全量映射（重构设计 §3.2：补齐 image/video）+ 类型图标 + license 三态徽（对齐 model.py 枚举）
var MTY={text:'文档',image:'图片',video:'视频',link:'链接',radar_signal:'雷达信号',crawled:'抓取',derived:'衍生'};
var MTYI={text:'docs',image:'image',video:'video',link:'link',radar_signal:'radar',crawled:'globe',derived:'derived'};
var LIC={'CC-BY':['lic-ok','CC-BY · 可用'],'ALL-RIGHTS':['lic-warn','版权 · 注意']};
// N-4 置信度三态徽（正典=《总体方案》§二 N-4）：✓ 已核验（verified=true，人工判定）
// / ? 待核验（有 AI 自评未人工核验）/ ⚠ 低置信（confidence<0.5）。无自评且未核验
// 的原始素材不显徽（无信号不噪声）。threshold 单一权威=core（lineage.js 复用）。
var CONF_LOW=0.5;
function confBadge(m){
var t=m.triage||{},c=t.confidence;
if(t.verified)return '<span class="badge pass" title="人工核验通过（verified）">✓ 已核验'+Z;
if(c==null)return '';
return c<CONF_LOW?'<span class="badge warn" title="AI 自评置信度 '+c+'（低于 0.5），引用前先核对原文">⚠ 低置信 '+c+Z:'<span class="badge" title="AI 自评置信度 '+c+'，尚未人工核验（详情「血统」tab 可标记核验）">? 待核验 '+c+Z;
}
function licBadge(m){
var l=String(m.license||'UNKNOWN'),x=(m.payload||{}).meta||{};
if(l==='AI-GENERATED')return '<span class="lic-badge lic-ai">AI-GENERATED'+Z+(x.ai_generated?'<span class="gen-src">'+esc(x.provider)+' · '+esc(x.model)+' · '+esc(String(x.generated_at||'').replace('T',' '))+Z:'')+confBadge(m);
var v=LIC[l]||['lic-unk','许可未知'];
return '<span class="lic-badge '+v[0]+'" title="license 枚举">'+v[1]+Z+confBadge(m);
}
function renderCollRail(){
// ARCH-1：material HTML 未注入时 rail DOM 不在——维持 VAPI 同款「未注入即 no-op」语义（注入后 enter 必重绘）
if(!$('coll-static'))return;
var L=state.mats||[],sn=0,ur=0,hi=0,de=0;
L.forEach(function(m){var t=m.triage||{};if(t.starred)sn++;if(!t.read){ur++;if((m.score||0)>=80)hi++;}if(m.type==='derived')de++;});
function ci(act,attrs,label,n){return '<button class="coll-item'+(act?' act':'')+'" '+attrs+'>'+label+(n==null?'':' <span class="coll-n">'+n+'</span>')+'</button>';}
$('coll-static').innerHTML=
ci(state.msrc===''&&state.mtab==='all','data-msrc="" data-mtab="all"','全部',L.length)+
ci(state.mtab==='starred','data-mtab="starred"','收藏',sn)+
ci(state.mtab==='unread','data-mtab="unread"','未读',ur);
$('coll-smart').innerHTML=
ci(state.mtab==='hiunread','data-mtab="hiunread"','◈ 高分未读',hi)+
ci(state.mtab==='derived','data-mtab="derived"','◈ 衍生素材',de)+
ci(state.mtab==='revisit','data-mtab="revisit"','◈ 待重温',null);
var srcs=matSrcs(),names={};
srcs.forEach(function(s){names[s.id]=s;});
$('coll-srcs').innerHTML=srcs.length?srcs.map(function(s){
var n=L.filter(function(m){return ((m.origin||{}).source_id||'')===s.id;}).length;
return ci(state.msrc===s.id,'data-msrc="'+esc(s.id)+'" data-mtab="all"',esc(s.label||s.id),n);
}).join(''):'<p class="action-hint">暂无源（在源中枢注册）</p>';
// M3 手工集合（F62）：色点+名+双计数（「含 m 已删」琥珀——墓碑非静默）；
// 空段整隐；双击重命名、右键重命名/删除集合
var cols=state.colls||[];
$('coll-manual-sec').hidden=!cols.length&&!state.collFail;
$('coll-manual').innerHTML=cols.length?cols.map(function(c){
var n=c.active_member_count,d=c.member_count-n;
return '<button class="coll-item'+(state.mcoll===c.id?' act':'')+'" data-mcoll="'+esc(c.id)+'" title="查看集合成员（双击重命名；右键更多）"><span><i class="coll-dot" style="background:var(--'+esc(c.color)+',var(--ink-2))"></i>'+esc(c.name)+(d?' <span style="color:var(--amber)">（含 '+d+' 已删）</span>':'')+'</span><span class="coll-n">'+n+'</span></button>';
}).join(''):(state.collFail?loadFailHTML('手工集合',state.collFail,'collFailRetry'):'');
// M3 按标签（F63）：全库频次降序全量；空段整隐；点击过滤/再点退出
var tl=state.tagList||[];
$('coll-tags-sec').hidden=!tl.length&&!state.tagFail;
$('coll-tags').innerHTML=tl.length?tl.map(function(t2){
return ci(state.mtag===t2.name,'data-mtag="'+esc(t2.name)+'"','#'+esc(t2.name),t2.count);
}).join(''):(state.tagFail?loadFailHTML('标签',state.tagFail,'collFailRetry'):'');
}
// 入口 A（§三）：多选→AI 综合（零模式开关；AI 永不自动落库；三态点；amber 无重试）
var CK=[['channels','视频号'],['douyin','抖音'],['xhs','小红书'],['kuaishou','快手']];
// aiPost/handleKbSave 已迁 @view:settings（唯一消费点=bindSettings；原居 core 时其
// renderSettings 调用构成跨视图直呼——A 类专项 2026-11-20）
async function refreshArticleState(){
state.nonce += 1;
state.vraw={};
await loadArticles(true);
if(state.detailPath) await loadDetail(state.detailPath,true);
// 原四视图定点重绘改经 VAPI.repaint（books/compose/design/plugins/plugin-run
// 未登记=维持原「后台任务不触发重绘」语义；A 类专项前此四处直呼视图函数）
nvc('publish','article-state');nvc('insight','article-state');
await viewRepaint(HALIAS[routeInfo().name]||routeInfo().name);
}
async function handleAdapt(platform,button){
var path=state.detailPath;if(!path)return;
if(!(await askConfirm({title:'生成平台变体',message:'将「'+detailTitle(path)+'」改写为 '+platform+' 变体；同名已存在拒绝覆盖。',confirmText:'生成变体'})))return;
button.disabled=true;try{var data=await postJSON('/api/action/adapt', {article: path, platform: platform, confirm: true});await queued(data.job_id);}catch(err){toast('生成变体失败：'+err.message,ER);}finally{button.disabled=false;}
}
async function handlePack(platform,variant,button){
var path=state.detailPath;if(!path||!platform)return;
if(!(await askConfirm({title:'生成物料包',message:'为「'+detailTitle(path)+'」生成 '+platform+' 物料包四件套'+(variant?'（变体 '+variant+'）':'')+'；已存在拒绝覆盖。',confirmText:'生成物料包'})))return;
button.disabled=true;try{var data=await postJSON('/api/action/pack', {article: path, platform: platform, variant: variant, confirm: true});await queued(data.job_id);}catch(err){toast('生成物料包失败：'+err.message,ER);}finally{button.disabled=false;}
}
async function handlePublish(button){
var path=state.detailPath;if(!path)return;
if(!(await askConfirm({title:'创建草稿',message:'为「'+detailTitle(path)+'」创建公众号草稿（不提交发表）；需已配置凭证与封面。',confirmText:'创建草稿'})))return;
button.disabled=true;try{var data=await postJSON('/api/action/publish', {article: path, confirm: true});await queued(data.job_id);}catch(err){toast('创建草稿失败：'+err.message,ER);}finally{button.disabled=false;}
}
async function handleBatch(button){
var path=state.detailPath;if(!path)return;
if(!(await askConfirm({title:'四平台一键生成变体',message:'为「'+detailTitle(path)+'」批量生成 xhs/channels/douyin/zhihu 四平台变体（已存在跳过）',confirmText:'生成'})))return;
button.disabled=true;try{var data=await postJSON('/api/action/batch_adapt', {article: path, platforms: ['xhs','channels','douyin','zhihu'], confirm: true});await queued(data.job_id);}catch(err){toast('批量生成失败：'+err.message,ER);}finally{button.disabled=false;}
}
async function onRefresh(){
var button=$('refresh-btn');
button.disabled=true;
try{
state.articlesLoaded=false;
state.detail=null;
state.stats=null;
state.vraw={};
state.nonce += 1;
await renderRoute();
var curView=HALIAS[routeInfo().name]||routeInfo().name;
if(MV.indexOf(curView)>=0)nvc(curView,'refresh');
toast('已刷新',OK);
}catch(err){
toast('刷新失败：'+err.message,ER);
}finally{
button.disabled=false;
}
}
