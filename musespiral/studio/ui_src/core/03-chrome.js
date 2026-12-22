var CP={items:[],cur:0};
var gSeq=0,GK={h:'home',s:'sources',m:'material',b:'books',c:'compose',p:'publish',i:'insight'};
function cpClose(){closeDlg('cp');CP.items=[];CP.cur=0;}
function cpOpen(){
openDlg('cp','#cp-input');$('cp-input').value='';cpBuild('');
if(!state.articlesLoaded)loadArticles().then(function(){if(!$('cp').hidden)cpBuild($('cp-input').value);});}
function cpArts(q){
q=q.toLowerCase();
return state.articles.filter(function(a){var t=String(a.title||a.path).toLowerCase(),p=String(a.path||'').toLowerCase();return !q||t.indexOf(q)>=0||p.indexOf(q)>=0;}).slice(0,8);}
function cpFire(act){
if(act==='batch')handleBatch($('variants-batch-btn'));
if(act==='publish')handlePublish(PB);}
function cpGo(path,tab,act){
cpClose();
var aa=VAPI.article;
if(routeInfo().name==='article'&&state.detailPath===path){if(aa&&aa.setTab)aa.setTab(tab,true);cpFire(act);}
else{state.pendAct=act||'';location.hash='#article?path='+encodeURIComponent(path)+'&tab='+tab;}}
function cpBuild(q){
q=String(q||'');
var pre=q.charAt(0);
if(pre==='>'||pre==='@'||pre==='#')q=q.slice(1);
q=q.toLowerCase();
function hit(s){return !q||s.indexOf(q)>=0;}
// P4 前缀模式：# 素材（本地 state 线性扫，Enter=开详情抽屉）；@ 文章+文章操作；> 命令（跳转/操作）
if(pre==='#'){
if(!(state.mats||[]).length)loadMaterials().then(function(){if(!$('cp').hidden)cpBuild($('cp-input').value);});
CP.items=(state.mats||[]).filter(function(m){var o=m.origin||{};return hit(String(m.title||o.title||o.uri||m.id)+' '+String(o.source_id||''));}).slice(0,8).map(function(m){return{g:'素材',icon:MTYI[m.type]||'tag',t:String(m.title||((m.origin||{}).title)||((m.origin||{}).uri)||m.id),run:function(){cpClose();location.hash='#material?m='+encodeURIComponent(m.id);}};});
CP.cur=0;cpRender();return;
}
var arts=pre==='>'?[]:cpArts(q),items=[],t='';
if(!$('view-article').hidden&&state.detailPath)t=state.detailPath;
else if(arts.length)t=arts[0].path;
arts.forEach(function(a){items.push({g:'文章',icon:'file',t:String(a.title||a.path),s:STATUS_LABELS[articleStatus(a)]||'草稿',run:function(){cpClose();location.hash='#article?path='+encodeURIComponent(a.path)+'&tab=edit';}});});
if(t&&pre!=='>'){var nm=detailTitle(t);
[{g:'操作',icon:'edit',t:'生成变体',run:function(){cpGo(t,'variants','batch');}},{g:'操作',icon:'publish',t:'创建草稿（发布）',run:function(){cpGo(t,'actions','publish');}},{g:'操作',icon:'check',t:'检查',run:function(){cpGo(t,'checks','');}}].forEach(function(o){if(hit(o.t))items.push(Object.assign({s:nm},o));});}
if(pre!=='@')[['home','今日工作台','clock'],['sources','源中枢','settings'],['material','素材库','search'],['books','书籍','docs'],['design','视觉编辑','image'],['compose','创作工坊','edit'],['book','长篇书稿','book'],['prompts','提示词','derived'],['publish','发布中心','file'],['insight','洞察','star'],['plugin-run','流水线','flow'],['plugins','插件','play'],['settings','设置','settings']].forEach(function(n){if(hit('跳转：'+n[1]))items.push({g:'跳转',icon:n[2],t:'跳转：'+n[1],run:function(){cpClose();location.hash='#'+n[0];}});});
if(pre!=='@'&&hit('刷新数据'))items.push({g:'跳转',icon:'refresh',t:'刷新数据',run:function(){cpClose();onRefresh();}});
CP.items=items;CP.cur=0;cpRender();}
function cpRender(){
var html='',last='',i,it;
if(!CP.items.length)html='<div class="cp-empty">没有匹配的文章或操作</div>';
for(i=0;i<CP.items.length;i++){it=CP.items[i];
if(it.g!==last){last=it.g;html+='<div class="cp-group">'+it.g+D;}
html+='<div class="cp-item'+(i===CP.cur?' is-cursor':'')+'" data-cp="'+i+'" role="option">'+I(it.icon)+'<span class="cp-t">'+esc(it.t)+Z+(it.s?'<span class="cp-s">'+esc(it.s)+Z:'')+D;}
$('cp-list').innerHTML=html;
var c=$('cp-list').querySelector('.is-cursor');
if(c)c.scrollIntoView({block:'nearest'});}
// cpMain 已随 ⌘⏎ 绑定迁 @view:article（唯一消费点=article 域键处理器；A 类专项）
// 三态主题（重构设计 §1.2/§六 P1）：light→dark→auto 轮换；auto=移除 data-theme，
// 暗色变量仍由 @media prefers-color-scheme:dark 的 html:not data-theme=light 提供；
// 选择存 localStorage 键 musespiral-theme（裁决 §八-6 缺省 localStorage）。
var THEME_ORDER=['light','dark','auto'];
function applyTheme(mode){
if(THEME_ORDER.indexOf(mode)<0)mode='auto';
if(mode==='auto')document.documentElement.removeAttribute('data-theme');
else document.documentElement.setAttribute('data-theme',mode);
try{localStorage.setItem('musespiral-theme',mode);}catch(e){}
var ic=mode==='light'?'sun':(mode==='dark'?'moon':'monitor');
var t=$('theme-icon');
if(t){t.setAttribute('data-icon',ic);t.innerHTML=I(ic);}
var b=$('theme-toggle');
if(b){var dk=mode==='dark'||(mode==='auto'&&window.matchMedia&&matchMedia('(prefers-color-scheme: dark)').matches);
b.title='主题：'+(mode==='auto'?'跟随系统（当前：'+(dk?'深色':'浅色')+'）':(dk?'深色':'浅色'))+'（点击切换）';
b.setAttribute('aria-pressed',dk?'true':'false');}
// FEAT-5 暗色补全：live 预览是独立 iframe（srcdoc 一次性注入，不随父文档 data-theme
// 变化）——切主题后若文章预览可见即重注。视图函数经 VAPI 触达（跨视图治理契约），
// article 块登记 live=renderLive；视图未注入时 VAPI.article 未登记即自然跳过。
var va=VAPI.article;
if(va&&va.live&&!$('view-article').hidden)va.live();
}
function cycleTheme(){
// 基于已应用态轮换：applyTheme 后 DOM 属性即真值（auto=无属性）
var cur=document.documentElement.getAttribute('data-theme')||'auto';
applyTheme(THEME_ORDER[(THEME_ORDER.indexOf(cur)+1)%THEME_ORDER.length]);
}
// v1.1.x G-04：无 hash 首载统一落地 #home（今日工作台自身已含空态引导与快捷入口）；
// 同时预热 state.articles 缓存，避免切入发布中心重复请求。
async function bootLand(){
try{
var d=await getJSON(articlesPath());
state.articles=Array.isArray(d.articles)?d.articles:[];
state.articlesLoaded=true;
}catch(err){}
return history.replaceState(null,'','#home');
}
function init(){
// 切换先置 data-theme 再渲染（不闪）——主题恢复必须先于任何绘制
var savedTheme=null;
try{savedTheme=localStorage.getItem('musespiral-theme');}catch(e){}
applyTheme(savedTheme||'auto');
try{if(localStorage.getItem('musespiral-rail')==='min')document.documentElement.setAttribute('data-rail','min');}catch(e){}
renderRoot();
// meta 到达后显示真实 root
loadMeta().then(renderRoot);
bindCore();
// P1-4：首载无 hash 走空库判路（见 bootLand），路由延后一拍
if(!location.hash)bootLand().then(renderRoute);
else renderRoute();
// R4：任务角标初始装载
refreshJobs();
// 档A：静默徽章磁盘/凭证信号
probeHealth();
// 独立产物懒加载（quickstart E-4 §3.4 / outline G-T2 §三 / rolling G-T4 §五 / dual G-T3 §四 / tts G-T5 §六 / versions E-6 §3.7）：
// core.js 贴 M3 拆分线，合并为单循环避免触线；字面量保留供各装载门断言
// lineage.js=N-4 血统 tab（material.js 贴 40KiB 锚，同 iterations.js 判例独立产物）
// novel.js=FEAT-4 小说双件套（人物关系力导向图 + 伏笔账本；compose.js 贴 40KiB 锚同判例）
['assets/quickstart.js','assets/outline.js','assets/rolling.js','assets/dual.js','assets/tts.js','assets/versions.js','assets/iterations.js','assets/lineage.js','assets/novel.js'].forEach(function(s){var e=document.createElement('script');e.src=s;document.head.appendChild(e);});
}
init();

// B4a 剪藏/爬取/登记三态入口模态（F66 preview→人工 adopt / F67 手动粘贴→pending /
// F61 视频——URL+标题+描述三字段共用一壳，提交按模式分派）
var CM='clip';
function clipOpen(m){
CM=m;
$('clip-title').textContent=m==='clip'?'剪藏 URL':(m==='crawl'?'手动爬取':'登记视频');
$('clip-ok').textContent=m==='clip'?'抓取预览':(m==='crawl'?'抓取入待决区':'登记');
$('clip-sub').hidden=$('clip-note').hidden=m!=='video';
// B3：视频登记双入口——URL（F61 零出网）或本地文件路径（读盘落仓+元数据探测）；
// 占位符随模式切换（剪藏/爬取仍是纯 URL 门）
$('clip-url').placeholder=m==='video'?'视频 URL（http/https）或本地路径（/… 或 ~/…，mp4/webm/mov）':'URL（http(s) 开头；SSRF/robots 门生效）';
$('clip-url').value='';$('clip-sub').value='';$('clip-note').value='';$('clip-err').textContent='';
openDlg('clip-form','#clip-url');
}
function clipSubmit0(){
var u=$('clip-url').value.trim();
// B3：本地路径形态走 register-local
if(CM==='video'&&(/^~\//.test(u)||/^\//.test(u)))return u;
if(!/^https:\/\/|^http:\/\//i.test(u)){$('clip-err').textContent='URL 须 http(s):// 开头';return;}
return u;
}
// ARCH-1：src-clip-btn/src-crawl-btn/mat-reg-btn 三入口属懒视图骨架——原 top-level
// on2 绑定迁 __onViewHtml（boot 时元素未到会抛 TypeError 中断 core 尾段执行）
on2('clip-cancel',function(){closeDlg('clip-form');});
$('clip-form').addEventListener('click',function(e){if(e.target===this)closeDlg('clip-form');});
$('clip-ok').addEventListener('click',async function(){
var u=clipSubmit0();
if(!u)return;
this.disabled=true;$('clip-err').textContent='';
try{
if(CM==='video'&&/^~?\//.test(u)){
// B3：本地视频文件登记（读盘→硬链接/复制落仓→ffprobe 时长+ffmpeg 首帧——
// 缺席如实置空）；文件不存在 404、格式/路径门 400 均可读
var dl=await postJSON('/api/materials/register-local',{path:u,title:$('clip-sub').value.trim(),note:$('clip-note').value.trim(),confirm:true});
closeDlg('clip-form');
toast(dl.dedup?'已登记过（幂等命中）':'本地视频已登记'+(dl.material&&((dl.material.payload||{}).meta||{}).poster?'（含首帧封面）':''),dl.dedup?WN:OK);
await sM('register-local','material',1);
}
else if(CM==='video'){
var d=await postJSON('/api/materials/register',{url:u,title:$('clip-sub').value.trim(),note:$('clip-note').value.trim(),confirm:true});
closeDlg('clip-form');
toast(d.dedup?'已登记过（幂等命中）':'视频已登记',d.dedup?WN:OK);
await sM('register','material',1);
}else if(CM==='crawl'){
var dc=await postJSON('/api/ingest/crawl',{url:u,confirm:true});
closeDlg('clip-form');
await queued(dc.job_id);
await sM('crawl','sources',0);
}else{
var d2=await postJSON('/api/ingest/clip',{action:'preview',url:u,confirm:true});
closeDlg('clip-form');
var j=await waitForJob(d2.job_id);
if(j.status==='failed'){toast('抓取失败：'+(j.error||'未知错误'),ER);return;}
clipCard(j.result||{},u);
}
}catch(err){$('clip-err').textContent=err.message;}
this.disabled=false;
});
function clipCard(pv,u){
var rb={allowed:['pass','robots 允许'],disallowed:['warn','robots 不允许（手动不阻断）'],unknown:['queued','robots 未知']}[(pv.robots||{}).state]||['queued','robots 未知'];
$('viewer-title').textContent='剪藏预览（可编辑后存为素材；放弃零 API）';
$('viewer-body').innerHTML='<p class="action-hint"><span class="badge '+rb[0]+'">'+rb[1]+'</span> · 置信 '+(pv.confidence!=null?pv.confidence:'—')+' · 词数 '+(pv.word_count||0)+' · '+esc(pv.url||u)+(pv.mode==='link'?' · <span style="color:var(--amber)">置信度低于 0.5，降级为链接模式</span>':'')+'</p>'+
'<input id="cpv-t" class="input" value="'+esc(pv.title||'')+'">'+
'<select id="cpv-l" class="input"><option>UNKNOWN</option><option'+(pv.license==='CC-BY'?' selected':'')+'>CC-BY</option><option'+(pv.license==='ALL-RIGHTS'?' selected':'')+'>ALL-RIGHTS</option></select>'+
'<textarea id="cpv-x" class="set-area" rows="10"></textarea>'+
'<div class="action-row"><button class="btn btn-primary" id="cpv-a">'+(pv.mode==='link'?'存为链接':'存为素材')+'</button><button class="btn" id="cpv-d">放弃</button></div>';
$('cpv-x').value=pv.text||'';
$('cpv-a').onclick=async function(){
this.disabled=true;
try{
var r=await postJSON('/api/ingest/clip',{action:'adopt',url:pv.url||u,title:$('cpv-t').value,text:$('cpv-x').value,mode:pv.mode||'crawled',confidence:pv.confidence||0,word_count:pv.word_count||0,license:$('cpv-l').value,license_note:pv.license_note||'',confirm:true});
	toast('已存为'+(r.mode==='link'?'链接':'抓取')+'素材',OK);
	$('viewer').hidden=true;
	await sM('clip','sources',0);
}catch(err){toast('采纳失败：'+err.message,ER);this.disabled=false;}
};
$('cpv-d').onclick=function(){$('viewer').hidden=true;toast('已放弃（零落盘零痕迹）',OK);};
$('viewer').hidden=false;
}
// ── N-2 灵感速记 spark 浮层（2026-11-21，设计 §五 P-1）──────────────────
// ⌘⇧I/Ctrl+Shift+I 任意视图唤起（绑定在 bindCore 全局 keydown）。壳余量 73B
// 裁决=零 HTML 新增：DOM 全 JS 动态建，样式 .spark-* 落 ui.css。交互契约：
// Enter 保存 / Shift+Enter 换行（单行多行混合输入框）/ Esc 关闭（浮层自身
// keydown stopPropagation + 全局 Escape 链首项双保险）。保存 POST
// /api/materials/spark {text,confirm}——type=text+meta.sub_type=spark+origin=
// manual 全自动（裁决：不新增 MATERIAL_TYPES），同句幂等 dedup；成功后刷
// 素材数据面（renderCollRail 归 core，当前非 material 视图时 viewRepaint
// 是 VAPI no-op，零越权直呼）。
var sparkBox=null;
function sparkClose(){if(sparkBox){sparkBox.remove();sparkBox=null;}}
function sparkOpen(){
if(sparkBox)return;
sparkBox=document.createElement('div');
sparkBox.className='spark-ov';
sparkBox.innerHTML='<div class="spark-panel" role="dialog" aria-label="灵感速记">'+
'<div class="spark-head">✦ 灵感速记<span class="spark-hint">Enter 保存 · Shift+Enter 换行 · Esc 关闭</span></div>'+
'<textarea class="spark-in input" rows="3" placeholder="一句话记下，回车即入素材库…"></textarea>'+
'<div class="spark-foot"><span class="spark-err"></span><button class="btn btn-primary spark-go" type="button">存入素材库</button></div></div>';
sparkBox.addEventListener('mousedown',function(e){if(e.target===this)sparkClose();});
var ta=sparkBox.querySelector('.spark-in');
sparkBox.querySelector('.spark-go').onclick=function(){sparkSave(this);};
ta.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Escape'){e.preventDefault();e.stopPropagation();sparkClose();return;}
if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();sparkSave(sparkBox.querySelector('.spark-go'));}
});
document.body.appendChild(sparkBox);
ta.focus();
}
async function sparkSave(btn){
var ta=sparkBox?sparkBox.querySelector('.spark-in'):null,err=sparkBox?sparkBox.querySelector('.spark-err'):null;
var text=ta?ta.value.trim():'';
if(!text){if(err)err.textContent='灵感内容不能为空';return;}
btn.disabled=true;
if(err)err.textContent='';
try{
var d=await postJSON('/api/materials/spark',{text:text,confirm:true});
toast(d.dedup?'灵感已存过（幂等命中，未重复入库）':'灵感已入素材库（未读，素材库「✦ 灵感」chip 可筛）',d.dedup?WN:OK);
sparkClose();
void sM('spark','material',1);
}catch(e2){if(err)err.textContent=e2.message;btn.disabled=false;}
}
// P4 右键菜单（§5.4 规则）：菜单项=行内按钮同源——同一 data 属性复用同一委托处理器
// （素材=matActsClick / 块=cmBlocksClick / 文章卡=深链锚点），危险项恒 .dg 绛色。
// A 类专项（2026-11-20）：#ctx 委托改由各视图块自绑（matActsClick 原是 bindMaterial
// 局部函数，core 直呼即 ReferenceError——右键菜单动作实打实失效；现 material/compose
// 各自在 bind 里挂 #ctx 监听，data 属性两族互斥）。
// D6 集成修复（2026-11-17）：左键 ⋯/+集合 打开菜单的同一 click 会冒泡到 document
// 级 click-away（ctxHide）闪开即关——ctxShow 停止传播；菜单项点击仍照常关闭
function ctxShow(e,html){
e.stopPropagation();
var m=$('ctx');
m.innerHTML=html;m.hidden=false;
m.style.left=Math.min(e.clientX,innerWidth-190)+'px';
m.style.top=Math.min(e.clientY,innerHeight-230)+'px';
}
function ctxHide(){$('ctx').hidden=true;}
function on2(i,f){var el=$(i);if(el)el.addEventListener('click',f);}
// ── 跨视图共享真身（2026-11-20 A 类专项，取代原 no-op 占位符块）──────
// 原 M3 占位符整族退役：无视图专属状态依赖的装载器/渲染工具真身归 core——
// 调用点横跨 core+多视图（sources 素材计数、compose 选题池、insight 创作节奏
// 等在视图未注入时被占位符静默吞掉，台账 A-1/A-3/A-4/A-5）。各函数体自原
// 视图块逐字迁移，行为零变化；视图专属 render*/bind* 仍归各 @view 块。
// ⌘1-7 导航序由 core 持有（2026-11-19 修红：M3 后原定义随 design 块懒加载，未访 #design 前 DNAV undefined → 视图外 ⌘1-7 全失效）
