// @view:material
function matPreview(m){
var p=m.payload||{},o=m.origin||{},t=p.text||(o&&o.title)||'';
return String(t).replace(/\s+/g,' ').slice(0,120);
}
// B3 多媒体（2026-11-26）：秒 → mm:ss / h:mm:ss 徽章文案（素材卡/抽屉共用；
// <60s 显示 0:xx 与视频站习惯一致）。core 不放——两消费点都在 material 块。
function fmtDur(s){s=Math.round(+s||0);if(s<=0)return'';var h=Math.floor(s/3600),m=Math.floor((s%3600)/60),x=s%60;
return (h?h+':'+(m<10?'0':'')+m:m)+':'+(x<10?'0':'')+x;}
// fillMatType/matQS/loadMaterials/loadDiscover/loadColls/loadTags 真身已迁 core 段
// 跨视图共享块（消费点=core 路由+sources/compose/insight 多块；A 类专项 2026-11-20）
function hbytes(n){n=+n||0;if(n<1024)return n+' B';if(n<1048576)return(n/1024).toFixed(1)+' KB';return(n/1048576).toFixed(1)+' MB';}
// hl() 真身已迁 core（体积锚）
var MEMPTY_T=$('mat-empty-title').textContent,MEMPTY_X=$('mat-empty-text').textContent;
// mat-row（重构设计 §3.2/§四-4）：类型图标+标题+两行 clamp 预览+源徽+评分微条+license 徽；
// 星标/已读双开关位置恒定（行首/行尾——FreshRSS 肌肉记忆范式）；chevron 展开四维与动作
function matRow(m){
var s=m.score,t=s==null?-1:s,lv=t>=80?'hi':t>=60?'mid':'lo',b=m.score_breakdown||{},h='',g='',i,tri=m.triage||{},o=m.origin||{},p=m.payload||{},meta=p.meta||{},bk=meta.book,st=tri.starred?'取消收藏':'收藏',tg=tri.tags||[];
if(b.depth!=null)for(i=0;i<4;i++){h+='<div class="pbar"><span class="pbar-name">'+DD[i][0]+'</span><span class="pbar-track"><span class="pbar-fill" style="width:'+(b[DD[i][1]]||0)/DD[i][2]*100+'%"></span></span><span class="pbar-n">'+(b[DD[i][1]]||0)+'/'+DD[i][2]+'</span></div>';g+=(g?'·':'')+DD[i][0]+(b[DD[i][1]]||0)+'/'+DD[i][2];}
return '<details class="mat-row"'+(state.mdens==='full'?' open':'')+' data-mid="'+esc(m.id)+'">'+
'<summary class="mat-row-sum" title="展开或收起评分与详情">'+
'<button class="btn btn-ghost btn-icon dstar'+(tri.starred?' on':'')+'" data-mstar="'+esc(m.id)+'" title="'+st+'" aria-label="'+st+'">'+I('star')+'</button>'+
(m.type==='image'?'<img class="mat-thumb" loading="lazy" data-mlight="'+esc(m.id)+'" src="'+esc('/api/materials/file?id='+encodeURIComponent(m.id)+'&variant=thumb')+'" alt="" tabindex="0" role="button" aria-label="查看大图" onerror="this.style.visibility=\'hidden\';this.nextElementSibling.style.display=\'inline-flex\'">':'')+
(m.type==='image'?'<span class="mty-ico mat-thumb-fb" title="'+esc(MTY[m.type]||m.type)+'" style="display:none">'+I('image')+'</span>':'')+
// B3：video 卡缩略——本地登记视频带首帧 poster（/media/ 素材仓域）；URL 登记视频无 poster 时回退类型图标（如实无帧不装图）
(m.type==='video'&&meta.poster?'<img class="mat-thumb" loading="lazy" src="'+esc('/media/'+meta.poster)+'" alt="" onerror="this.style.visibility=\'hidden\';this.nextElementSibling.style.display=\'inline-flex\'">':'')+
(m.type==='video'&&meta.poster?'<span class="mty-ico mat-thumb-fb" title="视频" style="display:none">'+I('video')+'</span>':'')+
'<span class="mty-ico" title="'+esc(MTY[m.type]||m.type)+'">'+I(MTYI[m.type]||'tag')+'</span>'+
'<span class="mat-row-main"><span class="mat-row-title" data-mdrow="'+esc(m.id)+'">'+(tri.read?'':'<i class="unread-dot" title="未读"></i>')+hl(m.title||o.title||o.uri||m.id)+(m.drafted?' <span class="badge pass">已入队</span>'+Z:'')+(tri.enabled?'':' <span class="badge archived">已禁用</span>'+Z)+
// R3.5 T3：「未提炼」琥珀徽（distilled=false 降级标记；AI-GENERATED=来源，两个维度可并存）
(bk&&!bk.synthesis&&bk.distilled===false?' <span class="badge warn" title="AI 提炼失败，此条为原始文本；可在详情重新提炼">未提炼</span>'+Z:'')+'</span>'+
'<span class="mat-row-prev">'+hl(matPreview(m)||o.uri||m.id)+'</span>'+
'<span class="mat-row-meta"><span class="src-badge">'+esc(o.source_id||'—')+'</span>'+simPct(m.similarity)+
(bk?'<a class="bk-line" href="#books?search='+encodeURIComponent(bk.name||'')+'" title="书籍视图：'+esc(bk.name||'')+(bk.chapter_index?' 第 '+bk.chapter_index+' 章':'')+'">《'+esc(String(bk.name||'').slice(0,20))+'》'+(bk.chapter_index?'第 '+bk.chapter_index+' 章':'')+'</a>':'')+
(s==null?'':'<span class="dc-bar '+lv+'" title="评分 '+s+'"><i style="width:'+t+'%"></i>'+Z)+
licBadge(m)+
'<span class="tag">'+esc(MTY[m.type]||m.type)+(meta.line?' · '+esc(meta.line):'')+(m.grade?' · '+esc(m.grade)+' 级':'')+(meta.platform?' · '+esc(meta.platform):'')+(meta.duration_text?' · '+esc(meta.duration_text):(meta.duration?' · ⏱ '+fmtDur(meta.duration):''))+Z+
'</span></span></span>'+
'<button class="btn btn-ghost btn-icon mat-more" data-mmore="'+esc(m.id)+'" title="更多操作（右键同）" aria-label="更多操作">⋯</button>'+
'<button class="btn" data-mread="'+esc(m.id)+'">'+(tri.read?'已读':'未读')+'</button>'+
'</summary>'+
'<div class="mat-row-x">'+h+
'<div class="action-row mat-acts">'+(m.type==='text'?'<button class="btn" data-mdraft="'+esc(o.uri)+'"'+(m.drafted?' disabled':'')+'>生成骨架</button>':'')+((meta.url||p.url)?'<a class="btn" href="'+esc(meta.url||p.url)+'" target="_blank" rel="noopener">查看原文</a>':'')+'<button class="btn" data-mcolladd="'+esc(m.id)+'">+ 集合</button><button class="btn" data-mcm="'+esc(m.id)+'">加入创作</button><button class="btn" data-mdetail="'+esc(m.id)+'">详情</button><button class="btn" data-moff="'+esc(m.id)+'">'+(tri.enabled?'禁用':'启用')+'</button><button class="btn" data-mai="'+esc(m.id)+'">AI 摘要</button><button class="btn mat-del" data-mdel="'+esc(m.id)+'">删除</button></div>'+
'<div class="tag-row" data-tagrow="'+esc(m.id)+'">'+tg.map(function(t2){return '<span class="chip-tag" data-mtagf="'+esc(t2)+'" title="点击按此标签过滤">'+esc(t2)+'<i data-mtagdel="'+esc(m.id)+'|'+esc(t2)+'" title="移除标签" tabindex="0" role="button" aria-label="移除标签 '+esc(t2)+'">×</i></span>';}).join('')+'<input class="input tag-in" maxlength="24" list="tag-dl" placeholder="输入标签，回车添加" data-mtagin="'+esc(m.id)+'"></div>'+
'<p class="action-hint">❝ '+esc(o.uri||m.id)+' · '+esc(o.source_id||'')+' · '+esc(String(m.fetched_at||'').replace('T',' '))+(g?' · '+g:'')+(s==null?'':' · 评分 '+(s==null?'—':s))+'</p></div></details>';
}
function srcGroups(L){
var names={},g={},order=[],out='';
matSrcs().forEach(function(s){names[s.id]=s.label||s.id;});
L.forEach(function(m){var k=(m.origin||{}).source_id||'—';if(!g[k]){g[k]=[];order.push(k);}g[k].push(m);});
order.forEach(function(k){out+='<h3 class="mat-src">'+esc(names[k]||k)+'<span class="chip-count">'+g[k].length+'</span></h3>'+g[k].map(matRow).join('');});
return out;}
// hash 白名单（契约 §2.2）：src/tab/dens/type/m + M3 扩 coll/tag（集合页/标签过滤深链）
function syncMatHash(){
var q=['src='+encodeURIComponent(state.msrc)];
if(state.mtab!=='all')q.push('tab='+state.mtab);
if(state.mdens!=='compact')q.push('dens='+state.mdens);
if(state.mtype)q.push('type='+state.mtype);
if(state.mspark)q.push('spark=1'); // N-2 灵感筛选深链（chip 建于 core.fillMatType）
if(state.mcoll)q.push('coll='+encodeURIComponent(state.mcoll));
if(state.mtag)q.push('tag='+encodeURIComponent(state.mtag));
if(state.mdrawer)q.push('m='+state.mdrawer);
history.replaceState(null,'','#material'+(q.length?'?'+q.join('&'):''));
}
// 列表域三件套：全库搜索（服务端 q，F64）+ 类型/标签筛选 + 排序（评分缺省=API 序）
function matFiltered(){
var L=(state.mats||[]).slice(),tab=state.mtab;
if(state.msrc)L=L.filter(function(m){return ((m.origin||{}).source_id||'')===state.msrc;});
if(state.mtype)L=L.filter(function(m){return m.type===state.mtype;});
if(state.mtag)L=L.filter(function(m){return ((m.triage||{}).tags||[]).indexOf(state.mtag)>=0;});
if(tab==='starred')L=L.filter(function(m){return (m.triage||{}).starred;});
else if(tab==='unread')L=L.filter(function(m){return !(m.triage||{}).read;});
else if(tab==='hiunread')L=L.filter(function(m){return !(m.triage||{}).read&&(m.score||0)>=80;});
else if(tab==='derived')L=L.filter(function(m){return m.type==='derived';});
else if(tab==='revisit')L=L.filter(function(m){return (m.triage||{}).starred;}).sort(function(a,b){return String(b.fetched_at||'').localeCompare(String(a.fetched_at||''));});
if(state.msort==='relevance')L.sort(function(a,b){return (b.similarity||b.score||0)-(a.similarity||a.score||0);});
else if(state.msort==='time')L.sort(function(a,b){return String(b.fetched_at||'').localeCompare(String(a.fetched_at||''));});
else if(state.msort==='title')L.sort(function(a,b){return String(a.title||a.id).localeCompare(String(b.title||b.id),'zh');});
return L;
}
// 左集合轨（重构设计 §3.2）：静态分区 + 智能集合（规则徽）+ 源集合（动态）
function renderMaterials(){
var L=matFiltered(),tab=state.mtab,sn=0,ur=0,df=0;
(state.mats||[]).forEach(function(m){var t2=m.triage||{};if(t2.starred)sn++;if(!t2.read)ur++;if(m.drafted)df++;});
var list=$('mat-list');
list.className='mat-list d-'+state.mdens;
list.innerHTML=state.mdens==='src'?srcGroups(L):L.map(matRow).join('');
var empty=$('mat-empty');
empty.hidden=L.length>0;
if(!L.length){
var filtered=state.msrc!==''||tab!=='all'||!!state.mtype||!!state.mspark||!!state.mquery||!!state.mtag||!!state.mcoll;
$('mat-empty-title').textContent=filtered?'没有符合条件的素材':(tab==='starred'?'暂无收藏':MEMPTY_T);
$('mat-empty-text').textContent=state.mquery?('全库未命中『'+state.mquery+'』——试试 "精确短语"、foo* 前缀，或清除其他筛选。'):(filtered?'当前筛选（来源/分诊/类型/标签/集合/搜索）下没有素材，清除筛选看全部。':(tab==='starred'?'点素材行首星标按钮收藏后，在此按收藏筛看。':MEMPTY_X));
$('mat-empty-action').hidden=!filtered;
}
$('mt-starred').textContent=sn;
$('mt-unread').textContent=ur;
updateNavBadge('nav-badge-material',ur); // §2.1 素材位徽标=未读数（全量口径，非筛选后）
QA('[data-mtab]').forEach(function(el){el.classList.toggle('is-active',el.getAttribute('data-mtab')===tab);});
QA('[data-mdens]').forEach(function(el){el.classList.toggle('is-active',el.getAttribute('data-mdens')===state.mdens);});
var sk=$('mat-spark');if(sk)sk.classList.toggle('is-active',!!state.mspark); // N-2 灵感 chip 激活态（深链/清筛选后同步）
var ag=$('mat-aigen');if(ag)ag.classList.toggle('is-active',state.msrc==='ai_gen'); // C5「AI 生成」芯片同款
$('mat-coll-exit').hidden=!state.mcoll;
var cn='';(state.colls||[]).forEach(function(c){if(c.id===state.mcoll)cn=c.name;});
$('mat-sub').textContent=(state.mquery?'命中 '+(state.mqTotal>state.mats.length&&state.mats.length>=500?'前 '+state.mats.length+' / 共 '+state.mqTotal:state.mqTotal)+' 条':(state.mcoll?'集合「'+(cn||state.mcoll)+'」'+L.length+' 条':'共 '+L.length+' 条素材'))+' · 收藏 '+sn+' · 未读 '+ur+' · 已生成骨架 '+df;
if(!$('mat-drawer').hidden&&state.mdrawer)paintMatDrawer();
}

// UIX-3 素材视图三拆（material-core/drawer/media）：core 随 ensureView 首载；抽屉/
// AI 面板/灯箱两子文件按需装载（三步链同款幂等 Promise，失败清缓存可重试）。
// 调用点=matActsClick 委托/VAPI ?m= 深链/mat-drawer-close/coll-new/gen·upload 入口；
// 「抽屉/灯箱可见 ⇒ 子文件已载」不变量成立的调用点免门直呼（renderMaterials 尾绘
// paintMatDrawer/matDelete 关抽屉/data-mrelated·tsg·tso·morig 抽屉内委托/灯箱键序）。
var __matParts={};
function matPart(name){
if(!__matParts[name])__matParts[name]=__loadScript('assets/views/material-'+name+'.js').catch(function(err){delete __matParts[name];throw err;});
return __matParts[name];
}

function matById(id){var i;for(i=0;i<(state.mats||[]).length;i++)if(state.mats[i].id===id)return state.mats[i];return null;}
async function matTriage(id,changes){
try{
var d=await postJSON('/api/materials/triage',Object.assign({id:id,confirm:true},changes));
var m=matById(id);if(m)m.triage=Object.assign({},m.triage||{},(d&&d.triage)||changes);
renderMaterials();toast('分诊已更新（星标/已读/启停'+(changes.tags?'/标签':'')+'）',OK);
}catch(err){toast('分诊更新失败：'+err.message,ER);}
}
async function handleMatDraft(btn){
var p=btn.getAttribute('data-mdraft');
btn.disabled=true;
try{
var d=await postJSON('/api/action/discover_draft',{path:p,confirm:true});
toast('已生成骨架：'+(d.output||p),OK);
	state.mats.forEach(function(c2){if((c2.origin||{}).uri===p)c2.drafted=true;});
renderMaterials();
await loadArticles(true);
viewRepaint('publish');
	}catch(err){toast('生成骨架失败：'+err.message,ER);btn.disabled=false;}
}
async function matDelete(id){
var d,casc,m=matById(id),title=(m&&m.title)||id;
try{d=await getJSON('/api/materials/detail?id='+encodeURIComponent(id));}
catch(err){toast('读取素材详情失败：'+err.message,ER);return;}
casc=d.cascade||[];
var k=(state.collOf[id]||[]).length;
var ok=await askConfirm({title:'删除素材 1/2 · 连坐声明',message:(casc.length?casc.length+' 条衍生素材引用「'+title+'」，删除后引用处显「素材已删」徽章（不级联删）。':'删除「'+title+'」后，引用处（如有）将显「素材已删」徽章。')+(k?'该素材属 '+k+' 个集合，删除后各集合计数将显「含已删」（不自动移除出集）。':''),confirmText:'继续'});
if(!ok)return;
ok=await askConfirm({title:'删除素材 2/2 · 终确认',message:'确认删除「'+title+'」？墓碑落册后重采不复活。',confirmText:'确认删除'});
if(!ok)return;
	try{
		var r=await postJSON('/api/materials/delete',{id:id,confirm:true});
		toast('已删除'+(((r.cascade)||[]).length?'（'+r.cascade.length+' 处引用标「素材已删」）':''),OK);
		if(state.mdrawer===id)closeMatDrawer();
		await Promise.all([loadMaterials(),loadColls()]);renderMaterials();renderCollRail();
	}catch(err){toast('删除失败：'+err.message,ER);}
	}

// 路由入口（原 renderRoute material 分支整体迁入——A 类专项：分支归视图）
VAPI.material={enter:async function(route){
await loadSettings();
var msp=route.params.get('src'),mtp=route.params.get('tab'),mdp=route.params.get('dens'),mty=route.params.get('type'),mid=route.params.get('m'),mcl=route.params.get('coll'),mtg=route.params.get('tag');
if(msp!=null)state.msrc=msp;
if(mtp==='review')mtp='revisit';
if(mtp==='all'||mtp==='starred'||mtp==='unread'||mtp==='hiunread'||mtp==='derived'||mtp==='revisit')state.mtab=mtp;
if(mdp==='compact'||mdp==='src'||mdp==='full')state.mdens=mdp;
if(mty!=null)state.mtype=mty;
var msk=route.params.get('spark');if(msk!=null)state.mspark=msk?'spark':''; // N-2 灵感筛选深链
if(mcl!=null)state.mcoll=mcl;
if(mtg!=null)state.mtag=mtg;
await Promise.all([loadMaterials(),loadColls(),loadTags()]);
fillMatType();
renderCollRail();
renderMaterials();
if(mid){await matPart('drawer');await openMatDrawer(mid);}
// 闭环收口 C5：?focus=<id>（采纳成功的「查看」直达）→ 定位并高亮那一行（matFocus 在媒体子文件）
if(route.params.get('focus')){await matPart('media');await matFocus(route.params.get('focus'));}
},repaint:renderMaterials};

function bindMaterial(){
document.addEventListener('click',function(e){
var c=e.target.closest('[data-msrc],[data-mtab],[data-mdens],[data-mcoll],[data-mtag]');
if(!c)return;
if(c.hasAttribute('data-mcoll')){
var cv=c.getAttribute('data-mcoll');
state.mcoll=(cv&&cv!==state.mcoll)?cv:'';
state.mtab='all';
return matRefetch();
}
if(c.hasAttribute('data-mtag')){
var tv=c.getAttribute('data-mtag');
state.mtag=tv!==state.mtag?tv:'';
state.mtab='all';
return matRefetch();
}
if(c.hasAttribute('data-msrc')){   // 「AI 生成」=全库 source=ai_gen 服务端筛（F64 交互流 1：不在截断集上筛）
var sv=c.getAttribute('data-msrc'),was=state.msrc;
state.msrc=sv;state.mtab='all';
if(sv==='ai_gen'||was==='ai_gen')return matRefetch();
}
else if(c.hasAttribute('data-mtab'))state.mtab=c.getAttribute('data-mtab');
else state.mdens=c.getAttribute('data-mdens');
syncMatHash();renderCollRail();renderMaterials();
});
$('mat-empty-action').addEventListener('click',function(){
state.msrc='';state.mtab='all';state.mtype='';state.mspark='';state.mconf='';state.mquery='';state.mtag='';state.mcoll='';
$('mat-search').value='';$('mat-search-x').hidden=true;fillMatType();
syncMatHash();renderCollRail();renderMaterials();loadMaterials().then(renderMaterials);
});
// 素材动作统一委托（行/抽屉/展开区同源同函数——重构设计 §5.4 规则；
// M3 扩：mlight 灯箱/mcolladd 集合面板/mtagdel·mtagf 标签）
function matActsClick(e){
var el=e.target.closest('[data-mrelated],[data-mstar],[data-mdraft],[data-mread],[data-moff],[data-mai],[data-mdel],[data-mdetail],[data-mdrow],[data-mlight],[data-minsert-art],[data-mcover-art],[data-mcolladd],[data-mcm],[data-mtagdel],[data-mtagf],[data-mmore],[data-tsg],[data-tso],[data-miit],[data-morig]');
if(!el)return;
e.preventDefault();
var ma=el.dataset.minsertArt||el.dataset.mcoverArt;if(ma)return matPart('media').then(function(){matPickArticleFor(ma,el.dataset.mcoverArt?'cover':'insert',el);});
if(el.hasAttribute('data-mrelated'))return openMatDrawer(el.getAttribute('data-mrelated')); // 抽屉可见⇒drawer 已载，免门
if(el.hasAttribute('data-morig'))return bkOrigToggle();
// P2 打磨历史 tab（iterations.js 持 tab 态与面板渲染；本块只委托）
if(el.hasAttribute('data-miit'))return window.__mdpubMatIter&&__mdpubMatIter.tab(el.getAttribute('data-miit')==='1',state.mdrawer);
if(el.hasAttribute('data-tsg')){
var tg=el.getAttribute('data-tsg');
return tg==='ok'?tsugAdopt(state.mdrawer):tsugGo(state.mdrawer);
}
if(el.hasAttribute('data-tso')){var ti=el.getAttribute('data-tso');tsug.sel[ti]=!tsug.sel[ti];return paintMatDrawer();}
if(el.hasAttribute('data-mlight'))return matPart('media').then(function(){lbOpen(el.getAttribute('data-mlight'));});
if(el.hasAttribute('data-mcm'))return matPart('drawer').then(function(){matToCompose(el.getAttribute('data-mcm'),e);});
if(el.hasAttribute('data-mmore'))return ctxShow(e,matMenu(el.getAttribute('data-mmore')));
if(el.hasAttribute('data-mcolladd'))return matPart('drawer').then(function(){collMenu(e,el.getAttribute('data-mcolladd'));});
if(el.hasAttribute('data-mtagf')){var tv=el.getAttribute('data-mtagf');state.mtag=(tv===state.mtag)?'':tv;state.mtab='all';return matRefetch();}
if(el.hasAttribute('data-mtagdel')){var kv=el.getAttribute('data-mtagdel').split('|'),m0=matById(kv[0]);return tagSet(kv[0],(((m0||{}).triage||{}).tags||[]).filter(function(t){return t!==kv[1];}));}
if(el.hasAttribute('data-mdraft')){if(!el.disabled)handleMatDraft(el);return;}
var id=el.getAttribute('data-mstar')||el.getAttribute('data-mread')||el.getAttribute('data-moff')||el.getAttribute('data-mai')||el.getAttribute('data-mdel')||el.getAttribute('data-mdetail')||el.getAttribute('data-mdrow'),k=el.hasAttribute('data-mstar')?'starred':el.hasAttribute('data-mread')?'read':el.hasAttribute('data-moff')?'enabled':'',m=matById(id);
if(k)return matTriage(id,(function(){var c={};c[k]=!(m&&(m.triage||{})[k]);return c;})());
if(el.hasAttribute('data-mai'))return matPart('drawer').then(function(){matAI(id);});
if((el.hasAttribute('data-mdetail')||el.hasAttribute('data-mdrow'))&&(e.metaKey||e.ctrlKey))return matPart('media').then(function(){selToggle(id);});
if(el.hasAttribute('data-mdetail')||el.hasAttribute('data-mdrow'))return matPart('drawer').then(function(){openMatDrawer(id);});
matDelete(id);
}
$('mat-list').addEventListener('click',matActsClick);
$('mat-drawer').addEventListener('click',matActsClick);
// #ctx 右键菜单同源委托（A 类专项 2026-11-20）：matActsClick 是 bindMaterial 局部
// 函数，原 core bindCore 直呼全局同名=ReferenceError（右键菜单星标/AI 摘要/删除
// 实际全失效）——素材域动作改由本块自挂（与 data-ctg 集合委托同款同节点）。
$('ctx').addEventListener('click',matActsClick);
$('mat-drawer-close').addEventListener('click',function(){matPart('drawer').then(closeMatDrawer);});
// 三入口合并修（2026-11-17）：下行绑定曾被 E3 批整行覆盖——mat-drawer-close 的 ×
// 按钮失效（真浏览器复验），此处恢复原绑定行
$('mat-gen-btn').onclick=function(){matPart('media').then(function(){matGenOpen();});};   // 媒体子段装载完才有 matGenOpen
function matMenu(id){
return '<button class="cp-item" data-mstar="'+id+'">星标切换</button><button class="cp-item" data-mai="'+id+'">AI 摘要</button><button class="cp-item dg" data-mdel="'+id+'">删除</button>';
}
$('mat-list').addEventListener('contextmenu',function(e){
var row=e.target.closest('[data-mid]');
if(!row)return;
e.preventDefault();
var id=row.getAttribute('data-mid');
ctxShow(e,matMenu(id));
});
// F64 全库搜索：防抖 300ms 服务端 q（全过滤参数正交拼参——state.mats 只持截断集）
// FEAT-1：有 query 时经 matSearch 走三模式统一搜索面；无 query 回原 /api/materials
var sDb=null;
function matRefetch(){syncMatHash();renderCollRail();
if(state.mquery)return matSearch(state.mquery);
return loadMaterials().then(renderMaterials);}
$('mat-search').addEventListener('input',function(){
state.mquery=this.value.trim();$('mat-search-x').hidden=!this.value;
if(sDb)clearTimeout(sDb);sDb=setTimeout(matRefetch,300);
});
$('mat-search').addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Escape'){e.stopPropagation();
if(this.value){this.value='';state.mquery='';$('mat-search-x').hidden=true;hideMatHint();matRefetch();}else this.blur();}
});
on2('mat-search-x',function(){$('mat-search').value='';state.mquery='';this.hidden=true;hideMatHint();matRefetch();$('mat-search').focus();});
// FEAT-1 模式指示器：手动切关键词/语义/自动；切换即按当前 query 重搜
var mm=$('mat-modes');if(mm)mm.addEventListener('click',function(e){
var b=e.target.closest('[data-searchmode]');if(!b)return;
state.searchMode=b.getAttribute('data-searchmode');syncMatModes();hideMatHint();
if(state.mquery)matSearch(state.mquery);
});
$('mat-type').addEventListener('change',function(){state.mtype=this.value;syncMatHash();renderMaterials();});
// 闭环收口 C5：最新/评分是服务端排序（重拉）；相关度/时间/标题仍是客户端重排
$('mat-sort').addEventListener('change',function(){state.msort=this.value;if(this.value==='recent'||this.value==='score')matRefetch();else renderMaterials();});
on2('mat-ingest-btn',function(){matIngest('');});
// ══ M3 多模态（F59-F64）+ B4a 采集入口（前端接线批；体积门 208KiB 纪律下的极简面）══
on2('mat-upload-btn',function(){$('mat-file').click();});
$('mat-file').addEventListener('change',function(){var f=[].slice.call(this.files);this.value='';if(f.length)matPart('media').then(function(){trayAdd(f);});});
var mDrag=0;
$('view-material').addEventListener('dragenter',function(e){if(!dropHasFiles(e))return;e.preventDefault();mDrag++;$('mat-drop').hidden=false;});
$('view-material').addEventListener('dragover',function(e){if(dropHasFiles(e))e.preventDefault();});
$('view-material').addEventListener('dragleave',function(e){if(!dropHasFiles(e))return;mDrag=Math.max(0,mDrag-1);if(!mDrag)$('mat-drop').hidden=true;});
$('view-material').addEventListener('drop',function(e){mDrag=0;$('mat-drop').hidden=true;
if(e.dataTransfer&&e.dataTransfer.files.length){e.preventDefault();var f=[].slice.call(e.dataTransfer.files);matPart('media').then(function(){trayAdd(f);});}});
document.addEventListener('paste',function(e){
if(!$('view-material').hidden&&e.clipboardData&&e.clipboardData.files.length){var f=[].slice.call(e.clipboardData.files);matPart('media').then(function(){trayAdd(f);});}
});
// F63 标签：chips ×移除/点击过滤 + 行内输入（原生 datalist 建议层——频次表 Top 填充；
// 规范化预览/频次徽因体积门降级，记债）+ 12 上限琥珀提示；窄门=POST triage tags 全量替换
function tagN(s){return String(s).toLowerCase().replace(/[^a-z0-9\u4e00-\u9fff-]+/g,'-').replace(/-+/g,'-').replace(/^-+|-+$/g,'');}
async function tagSet(id,tags){
try{
var d=await postJSON('/api/materials/triage',{id:id,tags:tags,confirm:true});
var m=matById(id);
if(m)m.triage=(d&&d.triage)||Object.assign({},m.triage||{},{tags:tags});
renderMaterials();await loadTags();renderCollRail();
toast('标签已更新',OK);
}catch(err){toast('标签更新失败：'+err.message,ER);}
}
async function tagAdd(mid,v){
var m=matById(mid),tags=(((m||{}).triage)||{}).tags||[],nv=tagN(v);
if(!nv)return;
if(tags.indexOf(nv)>=0){toast('标签已存在',WN);return;}
if(tags.length>=12){toast('已达 12 个标签上限，先移除再添加',WN);return;}
await tagSet(mid,tags.concat([nv]));
}
$('mat-list').addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
var inp=e.target.closest('[data-mtagin]');
if(inp&&e.key==='Enter'){e.preventDefault();tagAdd(inp.getAttribute('data-mtagin'),inp.value);inp.value='';return;}
// UIX-3 键盘可达：缩略图/标签 ×（role=button tabindex=0）Enter/Space 激活——
// 走既有 click 委托 matActsClick，键鼠同一代码路径
var kb=e.target.closest('[data-mlight],[data-mtagdel]');
if(kb&&(e.key==='Enter'||e.key===' ')){e.preventDefault();kb.click();}
});
on2('coll-new-btn',function(){matPart('drawer').then(function(){$('cf-name').value='';cfDots();openDlg('coll-form','#cf-name');});});
}
bindMaterial();
// @material-drawer
// 素材详情子文件（UIX-3 三拆；core 载入后经 matPart 抽屉段按需拉取——进抽屉才载）：
// 详情抽屉 openMatDrawer/paintMatDrawer/closeMatDrawer + AI 标签建议 tsug 族 +
// 原始章节 bkOrigToggle + AI 摘要 refine（matAI）+ 手工集合域（CF/collMenu/collTg
// 与 cf-* 绑定——「+ 集合」入口行/抽屉动作排共用，集合委托 data-ctg 在此自挂）。
// 素材详情抽屉（重构设计 §3.2）：预览+四维+license+血统链（provenance 首次渲染）+连坐+动作排
// lineageHtml() 真身已迁 core（体积锚）
async function openMatDrawer(id){
try{
var d=await getJSON('/api/materials/detail?id='+encodeURIComponent(id));
state.mdrawer=id;state.mdrawerData=d;
paintMatDrawer(d);
$('mat-drawer').hidden=false;
syncMatHash();
}catch(err){toast('读取素材详情失败：'+err.message,ER);}
}
function paintMatDrawer(d){
if(!state.mdrawer)return;
if(!d)d=state.mdrawerData;
if(!d){var m0=matById(state.mdrawer);if(!m0)return;d={material:m0,cascade:[]};}
state.mdrawerData=d;
// detail 响应是扁平素材行（references/collections 就地状态）——兼容
// {material,cascade} 包形态（旧/测试双形态宽容读，D12 回归教训）
var m=d.material||((d.id&&d.type)?d:{}),casc=d.cascade||[];
var o=m.origin||{},tri=m.triage||{},p=m.payload||{},meta=p.meta||{},h='',i,b=m.score_breakdown||{};
if(b.depth!=null)for(i=0;i<4;i++)h+='<div class="pbar"><span class="pbar-name">'+DD[i][0]+'</span><span class="pbar-track"><span class="pbar-fill" style="width:'+(b[DD[i][1]]||0)/DD[i][2]*100+'%"></span></span><span class="pbar-n">'+(b[DD[i][1]]||0)+'/'+DD[i][2]+'</span></div>';
var prev=p.text||meta.summary||o.uri||'（无正文预览）';
// F-A（2026-11-18）：媒体本体按 type 分流——image 顶部原图（file full 非 thumb）+灯箱入口；
// video 本地登记（payload.local_path）走 /media/ 静态面（B3：内嵌 <video> 可播可 seek，
// poster 首帧同域引用）；URL 登记视频外链（p.url／o.uri）新窗口；余类型维持 pre 正文。
var media='',full='/api/materials/file?id='+encodeURIComponent(m.id)+'&variant=full';
// 素材查看器批（2026-11-26）：text/crawled → 分型查看器（md 沙箱渲染+大小
// 门控+localbook 现取）；image/video 保留既有内嵌（F-A/B3 已好）。
var isLocalbook=String(o.uri||'').indexOf('localbook:')===0;
var txtView=(m.type==='text'||m.type==='crawled')&&(p.text||p.local_path||isLocalbook); // kb 引用型正文在 local_path（现读）
if(m.type==='image')media='<img class="drawer-media" src="'+esc(full)+'"><div class="action-row mat-img-quick"><button class="btn" data-mlight="'+esc(m.id)+'">灯箱查看</button><button class="btn btn-primary" data-minsert-art="'+esc(m.id)+'">插入文章</button><button class="btn" data-mcover-art="'+esc(m.id)+'">设为封面</button></div>';
else if(m.type==='video'&&p.local_path){
var vp=meta.poster?('/media/'+meta.poster):'';
media='<video class="drawer-media" controls preload="metadata"'+(vp?' poster="'+esc(vp)+'"':'')+' src="'+esc('/media/'+p.local_path)+'"></video>'+
(meta.duration?'<p class="drawer-meta"><span class="tag">⏱ '+fmtDur(meta.duration)+(meta.bytes?' · '+hbytes(meta.bytes):'')+'</span></p>':'')+
'<a class="btn" href="'+esc('/media/'+p.local_path)+'" target="_blank" rel="noopener">新窗口打开</a>';}
else if(m.type==='video'){var vu=p.url||o.uri;media='<video class="drawer-media" controls preload="metadata" src="'+esc(vu)+'"></video><a class="btn" href="'+esc(vu)+'" target="_blank" rel="noopener">新窗口打开</a>';}
$('mat-drawer-title').innerHTML=(tri.starred?'★ ':'')+esc(m.title||o.uri||m.id);
$('mat-drawer-body').innerHTML=
// P2 打磨历史 tab（iterations.js 独立产物驱动；壳零新增，骨架全 JS 渲染）
'<div class="chips" style="margin:0 0 var(--space-sm)"><button class="chip" data-miit="0">内容</button><button class="chip" id="mi-t1" data-miit="1">打磨历史</button></div>'+
'<div id="mi-view">'+
(media||(txtView?'<div id="mat-txt-view">'+matTextSkeleton(m,p,isLocalbook)+'</div>':'<pre class="drawer-preview">'+esc(prev)+'</pre>'))+
h+
'<p class="drawer-meta">'+licBadge(m)+'<span class="tag">'+esc(MTY[m.type]||m.type)+Z+'<span class="src-badge">'+esc(o.source_id||'—')+'</span> · '+esc(String(m.fetched_at||'').replace('T',' '))+'</p>'+
// R3.5 T3：抽屉来源行（book 元数据——书名深链回 #books）
(meta.book?'<p class="drawer-meta bk-line">来源 <a href="#books?search='+encodeURIComponent(meta.book.name||'')+'">《'+esc(meta.book.name||'')+'》</a> · '+esc(meta.book.author||'')+(meta.book.chapter_index?' · 第 '+meta.book.chapter_index+' 章 '+esc(meta.book.chapter_title||''):'')+(meta.book.synthesis?' · 全书综述（'+(meta.book.chapters||0)+' 章）':'')+'</p>':'')+
// W2 §4.5：来自提示词库的生成图——哪条记录的哪一版（深链回提示词库）+ 当时的填值
(meta.prompt_id?'<p class="drawer-meta bk-line">提示词 <a href="#prompts?pick='+encodeURIComponent(meta.prompt_id)+'">'+esc(meta.prompt_id)+(meta.prompt_version?' · v'+meta.prompt_version:'')+'</a>'+Object.keys(meta.values||{}).map(function(k){return ' · '+esc(k)+'：'+esc(meta.values[k]);}).join('')+'</p>':'')+
'<div class="action-title" style="font-size:13px">血统链</div>'+lineageHtml(m)+
(casc.length?'<p class="action-hint">被 '+casc.length+' 条衍生素材引用（删除连坐面）</p>':'')+
matRelatedHtml(d.related)+
tsugBox(m)+
// R3.5 T4：「原始章节」btn-ghost（.mat-acts 前）——按需加载抽屉内 details 就地展开
(meta.original_ref?'<div class="action-row"><button class="btn btn-ghost" data-morig="1" style="font-size:var(--fs-caption)">原始章节</button></div>':'')+
'</div>'+
'<div id="mi-body" hidden></div>'+
'<div class="action-row mat-acts">'+(m.type==='text'?'<button class="btn" data-mdraft="'+esc(o.uri)+'"'+(m.drafted?' disabled':'')+'>生成骨架</button>':'')+((meta.url||p.url)?'<a class="btn" href="'+esc(meta.url||p.url)+'" target="_blank" rel="noopener">查看原文</a>':'')+'<button class="btn" data-mcolladd="'+esc(m.id)+'">+ 集合</button><button class="btn" data-mcm="'+esc(m.id)+'">加入创作</button><button class="btn" data-mstar="'+esc(m.id)+'">'+(tri.starred?'取消收藏':'收藏')+'</button><button class="btn" data-mread="'+esc(m.id)+'">'+(tri.read?'已读':'未读')+'</button><button class="btn" data-moff="'+esc(m.id)+'">'+(tri.enabled?'禁用':'启用')+'</button><button class="btn" data-mai="'+esc(m.id)+'">AI 摘要</button><button class="btn mat-del" data-mdel="'+esc(m.id)+'">删除</button></div>'+
'';
if(txtView)matPaintText(m,p,isLocalbook); // 素材查看器批：骨架渲染后填充四型视图
if(window.__mdpubMatIter)__mdpubMatIter.repaint(state.mdrawer);
if(window.__mdpubMatLineage)__mdpubMatLineage.repaint(state.mdrawer); // N-4 血统 tab（chip/容器由 lineage.js 自注入）
}
// 入口 B（设计 §四）：AI 标签建议——只建议不落库。chips 默认全部未选（「AI 只建议」的
// 字面落实）；[采纳所选] 才走既有 /api/materials/triage 全量替换写面。打开详情不静默调 AI。
var tsug={};
// 入口 B（§四）：AI 标签建议——只建议不落库（chips 默认全未选，[采纳所选] 才写
// triage.tags 全量替换；基准=素材自身 tags 既有优先，超 12 事前告知被弃项）；
// 打开详情不静默调 AI；cache 徽只在服务端真回 cache_hit 时显示
function tsugBase(){var m=matById(state.mdrawer)||((state.mdrawerData||{}).material)||{};return (((m.triage||{}).tags)||[]).slice()}
function tsugBox(m){
if(tsug.id!==m.id)tsug={id:m.id};
var t=tsug,x=t.base||tsugBase(),h='<div class="tag-row" id="tag-suggest"><span class="action-title" style="font-size:var(--fs-caption)">建议标签</span>';
if(t.st==='load')return h+'<div class="skel"><div class="skel-line"></div><div class="skel-line w70"></div><div class="skel-line w90"></div></div></div>';
if(t.st==='no')return h+'<span class="action-hint">无建议</span></div>';
if(t.st!=='ok')return h+'<button class="btn btn-ghost" data-tsg="1" style="color:var(--indigo)">获取建议</button></div>';
var mk=t.ex.length?t.ex:x,p=[];
h+=t.tags.map(function(g,i){
if(mk.indexOf(g)>=0)return '<button class="chip-tag syn-chip off" disabled title="已有该标签">'+esc(g)+'（已有）</button>';
if(t.sel[i])p.push(g);
return '<button class="chip-tag syn-chip'+(t.sel[i]?' on':'')+'" data-tso="'+i+'">'+esc(g)+'</button>';
}).join('')+(t.cue?'<span style="color:var(--indigo);font-size:var(--fs-micro)">（缓存）</span>':'');
var u=x.concat(p);
if(u.length>12)h+='<p class="action-hint" style="color:var(--amber)">超出 12 个上限，将保留前 12（既有优先），被弃：'+esc(u.slice(12).join('、'))+'</p>';
return h+'<button class="btn btn-primary" data-tsg="ok"'+(p.length?'':' disabled title="先勾选要采纳的建议标签"')+'>采纳所选</button></div>'}
async function tsugGo(mid){
tsug={id:mid,st:'load',base:tsugBase()};paintMatDrawer();
try{var d=await postJSON('/api/action/tags_suggest',{id:mid,confirm:true});
tsug={id:mid,st:d.tags&&d.tags.length?'ok':'no',tags:d.tags||[],ex:d.existing||[],sel:{},cue:d.cache_hit,base:tsug.base};}
catch(e){tsug={id:mid,st:'err'};toast('获取建议失败：'+e.message,ER);}
paintMatDrawer()}
async function tsugAdopt(mid){
var b=(tsug.base||[]).slice();
tsug.ex.forEach(function(g){if(b.indexOf(g)<0)b.push(g)});
var p=tsug.tags.filter(function(g,i){return tsug.sel[i]&&b.indexOf(g)<0});
if(!p.length)return;
try{await postJSON('/api/materials/triage',{id:mid,tags:b.concat(p).slice(0,12),confirm:true});
tsug={};toast('标签已更新',OK);
await loadMaterials();renderMaterials();await loadTags();renderCollRail();paintMatDrawer()}
catch(e){toast('采纳失败：'+e.message,ER)}}
function closeMatDrawer(){
state.mdrawer='';
$('mat-drawer').hidden=true;
syncMatHash();
}
// UIX-3 无障碍批：详情抽屉 Esc 收口（走 closeMatDrawer 真身保 hash 同步；抽屉
// 可见 ⇔ 本子文件已载）。综合/生成两面板的 Esc 由 media 段 capture 处理器兼收。
document.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Escape'&&!$('mat-drawer').hidden)closeMatDrawer();
});
// T4：原始章节按需加载（details 就地展开；>50k 折叠两段：首 20k+展开全部）。
// 2026-11-20 A 类专项（台账 A-2）自 @view:books 迁入：按钮由 paintMatDrawer 渲染、
// 点击经 matActsClick 委托、DOM 落点=#mat-drawer-body——消费链与 DOM 全在素材
// 抽屉，books 块真身仅在直入 #books 后被 material 顶到（占位 no-op）才可用。
async function bkOrigToggle(){
var host=$('mat-drawer-body'),dv=host.querySelector('.orig-view');
var m=((state.mdrawerData||{}).material)||{},ref=(((m.payload||{}).meta||{}).original_ref||{}).path;
if(!ref)return toast('无原始章节引用（original_ref 缺失）',WN);
if(dv){dv.hasAttribute('open')?dv.removeAttribute('open'):dv.setAttribute('open','');return;}
dv=document.createElement('details');
dv.className='orig-view';dv.setAttribute('open','');
dv.innerHTML='<summary>原始章节（加载中…）</summary><div class="skel"><div class="skel-line w90"></div><div class="skel-line w70"></div></div>';
var acts=host.querySelector('.mat-acts');
acts?host.insertBefore(dv,acts):host.appendChild(dv);
try{
var d=await getJSON('/api/book/original?ref='+encodeURIComponent(ref));
dv.innerHTML='<summary>原始章节 · '+(d.chars||0)+' 字</summary>';
var pre=document.createElement('pre');
pre.textContent=d.text||'（空）';
dv.appendChild(pre);
if(d.folded){
var more=document.createElement('button');
more.className='btn btn-ghost';more.style.fontSize='var(--fs-caption)';
more.textContent='展开全部（共 '+(d.chars||0)+' 字）';
more.onclick=async function(){
more.disabled=true;
try{var f=await getJSON('/api/book/original?ref='+encodeURIComponent(ref)+'&full=1');
pre.textContent=f.text||'';more.remove();}
catch(err){toast('全文加载失败：'+err.message,ER);more.disabled=false;}};
dv.appendChild(more);}
}catch(err){dv.innerHTML='<summary>原始章节</summary><p class="action-hint" style="color:var(--crimson)">加载失败：'+esc(err.message)+'</p>';}
}

// P3 refine 真流（契约 §2.2-5）：preview 零落盘→预览卡（可编辑）→人工「存为素材」
// adopt 落 derived；放弃零 API（面板即焚，AI 只标记不否决红线）。
var refineBusy=false;
async function matAI(id){
if(refineBusy)return;
refineBusy=true;
var was=state.mdrawer;
$('mat-drawer').hidden=false;
$('mat-drawer-title').textContent='AI 摘要';
$('mat-drawer-body').innerHTML='<p class="action-hint">AI 起草中（preview 零落盘，拒绝即消失不留痕）…</p>';
try{
var d=await postJSON('/api/action/refine',{action:'preview',id:id,confirm:true});
state.mdrawer=id;
$('mat-drawer-body').innerHTML='<p class="action-hint">预览（可编辑后采纳；放弃不调 API）：</p>'+
'<textarea id="refine-area" class="set-area" rows="9"></textarea>'+
'<div class="action-row"><button class="btn btn-primary" id="refine-adopt">存为素材</button><button class="btn" id="refine-drop">放弃</button></div>';
$('refine-area').value=d.text||'';
var ad=$('refine-adopt');
ad.onclick=async function(){
ad.disabled=true;
try{var r=await postJSON('/api/action/refine',{action:'adopt',id:id,text:$('refine-area').value,confirm:true});
toast('已存为衍生素材',OK);
await loadMaterials();renderMaterials();
paintMatDrawer({material:r.material,cascade:[]});
}catch(err){toast('采纳失败：'+err.message,ER);ad.disabled=false;}
};
$('refine-drop').onclick=function(){paintMatDrawer();toast('已放弃（零落盘零痕迹）',OK);};
}catch(err){
toast('AI 摘要失败：'+err.message,ER);
if(was)paintMatDrawer();else{$('mat-drawer').hidden=true;}
}
finally{refineBusy=false;}
}

// F62 手工集合：新建模态（五色点）+ ctx 菜单勾选（add=全量替换/remove=差集，服务端语义）
var CF={color:'indigo'},CFC=['vermilion','indigo','jade','amber','slate'];
function cfDots(){$('cf-dots').innerHTML=CFC.map(function(c){return '<button type="button" class="cf-dot'+(CF.color===c?' on':'')+'" data-cfcol="'+c+'" style="background:var(--'+c+',var(--ink-2))" aria-label="集合颜色 '+c+'"></button>';}).join('');}
on2('cf-cancel',function(){closeDlg('coll-form');});
$('coll-form').addEventListener('click',function(e){if(e.target===this)closeDlg('coll-form');});
$('cf-dots').addEventListener('click',function(e){var d=e.target.closest('[data-cfcol]');if(d){CF.color=d.getAttribute('data-cfcol');cfDots();}});
$('cf-ok').addEventListener('click',async function(){
var n=$('cf-name').value.trim();
if(!n){toast('名称不能为空',ER);return;}
this.disabled=true;
try{await postJSON('/api/materials/collections',{action:'create',name:n,color:CF.color,confirm:true});
closeDlg('coll-form');await loadColls();renderCollRail();renderMaterials();toast('集合已创建',OK);
}catch(err){toast('创建失败：'+err.message,ER);}
this.disabled=false;
});
function collMenu(e,mid){
e.preventDefault();
ctxShow(e,(state.colls.length?state.colls.map(function(c){
return '<button class="cp-item" data-ctg="'+esc(c.id)+'|'+esc(mid)+'">'+((state.collOf[mid]||[]).indexOf(c.id)>=0?'✓ ':'＋ ')+esc(c.name)+' · '+c.active_member_count+'</button>';
}).join(''):'<span class="cp-item">先在左轨「+ 新建」建集合</span>'));
}
// R3-1 素材→创作直通（2026-11-25）：读真实会话清单（GET /api/compose 的
// sessions[status]，composing=创作中，见 core/composition/session.py）——
// 单会话直入池（同 cmAddMaterial 的 POST /api/compose/add material_id 路径）；
// 多会话弹 #mat-cm-pick 下拉（复用 coll-form 弹壳族，不新造 UI）；无会话引导
// 去 #compose 建。入池/切会话后跳工坊，块区同步该会话源池。
async function matToCompose(mid,e){
if(e)e.preventDefault();
await loadCompose(true);
var L=(state.cs||[]).filter(function(s2){return s2.status==='composing';});
if(!L.length){location.hash='#compose';toast('新建会话后，在素材池「我的素材」里找到它',WN);return;}
if(L.length===1)return matComposeAdd(L[0].slug,mid);
state.mcpMid=mid;
var sel=$('mcp-sel');sel.innerHTML=L.map(function(s2){return '<option value="'+esc(s2.slug)+'">'+esc(s2.title||s2.slug)+'</option>';}).join('');
openDlg('mat-cm-pick','#mcp-sel');
}
// 入池封装（material_id 三选一形态同 cmAddMaterial）：成功后跳工坊并提示池位
async function matComposeAdd(slug,mid){
try{var d=await postJSON('/api/compose/add',{slug:slug,material_id:mid,confirm:true});
state.cslug=slug;location.hash='#compose?s='+encodeURIComponent(slug);
toast('已入创作池：'+(d.path||mid)+'（在「我的素材」tab 可见）',OK);}
catch(err){toast('加入创作失败：'+err.message,ER);}
}
$('mcp-ok')&&$('mcp-ok').addEventListener('click',function(){
var v=$('mcp-sel').value;if(!v)return;
var mid=state.mcpMid;closeDlg('mat-cm-pick');matComposeAdd(v,mid);
});
$('mcp-x')&&$('mcp-x').addEventListener('click',function(){closeDlg('mat-cm-pick');});
async function collTg(cid,mid){
var has=(state.collOf[mid]||[]).indexOf(cid)>=0,c=null;
state.colls.forEach(function(x){if(x.id===cid)c=x;});
if(!c)return;
try{
await postJSON('/api/materials/collections',has?{action:'remove',id:cid,member_ids:[mid],confirm:true}:{action:'add',id:cid,member_ids:(c.member_ids||[]).concat([mid]),confirm:true});
await loadColls();renderCollRail();renderMaterials();
}catch(err){toast('集合更新失败：'+err.message,ER);}
}
$('ctx').addEventListener('click',function(e){
var t=e.target.closest('[data-ctg]');
if(t){ctxHide();var kv=t.getAttribute('data-ctg').split('|');collTg(kv[0],kv[1]);}
});

// ── 素材查看器（2026-11-26 批）──────────────────────────────────────
// 文本：≤3 万字直接出（md 启发→沙箱 iframe 渲染 / 原文 pre 切换）；
// >3 万截断+「加载全部」；localbook：excerpt 起步+「读取本章全文」现取
// （render API 内现取章节，§五不复制红线不破）。image/video 保留 F-A/B3。
var MAT_TXT_CAP=30000;
function matLooksMd(s){return /^#{1,3}\s|\*\*|^>\s|```|^\|/m.test(s||'');}
function matTextSkeleton(m,p,isLocalbook){
var chars=p.chars||String(p.text||'').length||(isLocalbook?(p.excerpt||'').length:0);
var big=chars>MAT_TXT_CAP;
var lb=isLocalbook&&!p.text;
return '<p class="action-hint" id="mat-txt-loading">'+(lb?'正在准备本章内容…':(big?'正在渲染（截取前 3 万字，共 '+chars.toLocaleString()+' 字）…':'正在渲染 '+chars.toLocaleString()+' 字…'))+'</p>';
}
function matPaintText(m,p,isLocalbook){
var host=document.getElementById('mat-txt-view');
if(!host)return;
var chars=p.chars||String(p.text||'').length||(isLocalbook?(p.excerpt||'').length:0);
var big=chars>MAT_TXT_CAP,lb=isLocalbook&&!p.text;
var isMd=matLooksMd(p.text||'')||matLooksMd(p.excerpt||'')||!p.text; // 引用型正文在文件（现读必渲染）
var chips='<div class="chips" style="margin:0 0 8px">'+
(lb?'':'<span class="chip">'+(chars?chars.toLocaleString()+' 字':'—')+'</span>')+
(big?'<span class="chip" style="color:var(--amber);border-color:rgba(217,119,6,.4)">已截取前 3 万字</span>':'')+
(lb?'<span class="chip">本地书 · 现取</span>':'')+
(isMd?'<button class="chip" id="mat-txt-md">渲染视图</button><button class="chip" id="mat-txt-raw">原文</button>':'')+
'</div>';
if(lb){
host.innerHTML=chips+'<pre class="drawer-preview">'+esc(p.excerpt||'（本章摘录为空）')+'</pre>'+
'<div style="text-align:center;padding:10px 0"><button class="btn btn-primary" id="mat-lb-full" data-id="'+esc(m.id)+'">读取本章全文（现取'+(chars?' '+chars.toLocaleString()+' 字':'')+'）</button><p class="action-hint" style="margin-top:4px">本地书正文永远读磁盘原文件，按需现取不复制</p></div>';
matBindLbFull(m);
return;
}
host.innerHTML=chips+'<div id="mat-txt-mdv" class="mat-mdframe"><p class="action-hint">渲染中…</p></div><pre class="drawer-preview" id="mat-txt-pre"'+(isMd?' hidden':'')+'>'+esc(String(p.text||'').slice(0,big?MAT_TXT_CAP:undefined))+((big)?'\n\n（……已截取，点下方加载全部……）':'')+'</pre>'+
(big?'<div style="text-align:center;padding:9px 0 3px"><button class="btn btn-primary" id="mat-txt-all">加载全部（共 '+chars.toLocaleString()+' 字）</button></div>':'');
if(isMd){matLoadRender(m,false);matBindView();}
matBindAll(m,big);
}
function matBindLbFull(m){
var b=document.getElementById('mat-lb-full');
if(!b)return;
b.addEventListener('click',function(){
b.disabled=true;b.textContent='正在读取本章…';
getJSON('/api/materials/render?id='+encodeURIComponent(m.id)).then(function(d){
if(!d||d.ok===false){b.textContent='读取失败：'+esc((d||{}).error||'服务未响应');b.disabled=false;return;}
var host=document.getElementById('mat-txt-view');
var n=(d.chars||0).toLocaleString();
host.innerHTML='<div class="chips" style="margin:0 0 8px"><span class="chip">'+n+' 字</span>'+(d.truncated?'<span class="chip" style="color:var(--amber)">已截取</span>':'')+'</div>'+
'<div class="mat-mdframe" id="mat-txt-mdv"></div>';
var f=document.getElementById('mat-txt-mdv');
if(f)f.innerHTML='<iframe sandbox style="width:100%;height:360px;border:0;display:block" srcdoc="'+esc(d.html)+'"></iframe>';
}).catch(function(err){b.textContent='读取失败：'+esc(err.message);b.disabled=false;});
});
}
function matLoadRender(m,isFull){
var v=document.getElementById('mat-txt-mdv');
if(!v)return;
v.innerHTML='<p class="action-hint">渲染中…</p>';
getJSON('/api/materials/render?id='+encodeURIComponent(m.id)+(isFull?'&full=1':'')).then(function(d){
if(!d||d.ok===false){v.innerHTML='<p class="action-hint">渲染失败：'+esc((d||{}).error||'服务未响应')+'</p>';return;}
v.innerHTML='<iframe sandbox style="width:100%;height:360px;border:0;display:block" srcdoc="'+esc(d.html)+'"></iframe>';
}).catch(function(err){v.innerHTML='<p class="action-hint">渲染失败：'+esc(err.message)+'</p>';});
}
function matBindView(){
var md=document.getElementById('mat-txt-md'),pre=document.getElementById('mat-txt-pre'),mdv=document.getElementById('mat-txt-mdv');
if(!md||!pre||!mdv)return;
md.addEventListener('click',function(){md.classList.add('is-active');document.getElementById('mat-txt-raw').classList.remove('is-active');mdv.hidden=false;pre.hidden=true;});
document.getElementById('mat-txt-raw').addEventListener('click',function(){
this.classList.add('is-active');md.classList.remove('is-active');mdv.hidden=true;pre.hidden=false;
// 引用型素材（kb/localbook）payload 无 text——原文视图经 file 端点现读
if(!pre.textContent.trim()||pre.textContent.indexOf('已截取')>=0){
var mid=(state.mdrawerData&&state.mdrawerData.id)||(state.mdrawerData&&state.mdrawerData.material&&state.mdrawerData.material.id)||'';
getJSON('/api/materials/render?id='+encodeURIComponent(mid)+'&full=1').then(function(d){
if(d&&d.html){pre.textContent='（正文见渲染视图；原文长度 '+(d.chars||0).toLocaleString()+' 字）\n'+(d.plain||'');}
}).catch(function(){});
}
});
}
function matBindAll(m,big){
var b=document.getElementById('mat-txt-all');
if(!b)return;
b.addEventListener('click',function(){
b.disabled=true;b.textContent='加载中…';
var pre=document.getElementById('mat-txt-pre');
if(pre){var p=(state.mdrawerData&&state.mdrawerData.material&&state.mdrawerData.material.payload)||{};pre.textContent=String(p.text||'');pre.hidden=pre.hidden;}
matLoadRender(m,true);
b.textContent='已加载全部';
});
}

// @material-media
// 素材媒体·AI 面板子文件（UIX-3 三拆；经 matPart 媒体段按需拉取——首触才载）：
// AI 综合 syn 族（多选→步级面板→采纳）/ 上传 tray 族 / 灯箱 LB 族；面板与灯箱绑定收口 bindMatMedia。
// C5（前端设计 §5.1）：生成面板交给共享块 assets/imagegen.js，本段只留接线——开面板 / 采纳后的列表反馈 / ?focus 定位
var MGI=null;
function matGenOpen(){
var p=$('gen-panel');
$('mat-drawer').hidden=$('syn-panel').hidden=true;
var a=$('mat-adopted');if(a)a.remove();
mgLoad().then(function(){MGI=MG.mount(p,{context:'material',onAdopt:matGenAdopted});$('gen-panel').hidden=false;}).catch(function(err){toast(err.message,ER);});
}
function matHi(id){return $('mat-list').querySelector('[data-mid="'+id+'"]');}
// 定位并高亮 2 秒（采纳后插行 / ?focus 直达共用）
function matHi2(el){el.classList.add('is-new');el.scrollIntoView({block:'nearest'});setTimeout(function(){el.classList.remove('is-new');},2000);}
// 采纳后：抽屉不关；重拉列表，该行被筛选/排序挡住就插到顶部；副标题下出现「已存入《标题》· 查看」
function matGenAdopted(d){
var a=$('mat-adopted');
if(!a){a=document.createElement('p');a.id='mat-adopted';a.className='action-hint';$('mat-sub').insertAdjacentElement('afterend',a);}
var m=d.material||{};   // 素材行标题在 origin.title（model.make_material），顶层 title 可空
a.innerHTML='已存入《'+esc(m.title||(m.origin||{}).title||'')+'》 · <a href="#material?focus='+esc(d.id)+'">查看</a>';
return loadMaterials().then(renderCollRail).then(renderMaterials).then(function(){
var el=matHi(d.id);
if(!el&&d.material){$('mat-list').insertAdjacentHTML('afterbegin',matRow(d.material));el=matHi(d.id);}
if(el)matHi2(el);
});
}
// ?focus=<id>（采纳成功的「查看」直达）：被筛掉就清筛选重拉，再定位
function matFocus(id){
function go(){var el=matHi(id);if(!el)return toast('这条素材不在当前列表里（可能已删除）',WN);matHi2(el);}
if(matHi(id))return go();
$('mat-empty-action').click();   // 复用空态「清除筛选」按钮的处理器：清全部筛选并重拉
return loadMaterials().then(renderMaterials).then(go);
}
function selSync(){var n=state.msel.length,ok=n>1&&n<9,b=$('syn-btn');$('sel-bar').hidden=!n;
$('sel-n').textContent=n;b.disabled=!ok;b.title=ok?'':'需选 2-8 篇有正文面的素材'}
function selToggle(id){if(state.syn.busy)return;var i=state.msel.indexOf(id);
i<0?state.msel.push(id):state.msel.splice(i,1);selSync();
try{if(!localStorage.mdpubSynTip){localStorage.mdpubSynTip=1;toast('已进入多选，选中 2-8 篇后点 AI 综合',OK)}}catch(e){}}
function synSteps(r){var S=(r||{}).steps||[],u=(r||{}).budget||{},mx=((r||{}).limits||{}).steps||'—',h=S.length?'':'<p class="action-hint">等待步级进度…</p>';
S.forEach(function(x,i){var f=x.status||'';
h+='<div class="syn-step'+(f==='done'?' done':f==='running'?' running':'')+'"><i></i><span>['+(i+1)+'/'+(S.length||mx)+'] '+esc(x.id||'')+' · <code>'+(x.chars_in||0)+'→'+(x.chars_out||0)+' 字</code>'+(x.cache_hit?' <em>cache✓</em>':'')+'</span></div>'});
return h+'<p class="action-hint" style="color:var(--ink-3);font-size:var(--fs-micro)">已用 '+(u.in_chars||0)+'/'+(u.out_chars||0)+' 字 · 步 '+S.length+'/'+mx+'</p>'}
function renderSyn(){var S=state.syn,st=S.st;$('syn-n').textContent=state.msel.length+' 篇';
$('syn-body').innerHTML=st==='failed'?'<p class="action-hint" style="color:var(--crimson)">'+esc(S.err||'运行失败')+'</p><div class="action-row"><button class="btn" id="syn-retry">重试</button><button class="btn btn-ghost" id="syn-shut">关闭</button></div>'
:st==='budget_stopped'?'<p class="action-hint" style="color:var(--amber)">预算已触顶，已完成 '+(S.done||0)+'/'+(S.max||0)+' 步</p><a class="btn" href="#settings">去调整预算</a>'
:st==='done'?synSteps(S.run)+'<div class="syn-doc">'+mdToHtml(S.text||'','')+'</div><div class="action-row"><button class="btn btn-primary" id="syn-mat">存为素材</button><button class="btn" id="syn-cs">发起创作会话</button></div>'
:st==='running'?synSteps(S.run):'<p class="action-hint">'+(st==='submitting'?'提交中…':'选中 2-8 篇素材后点「AI 综合」开始。')+'</p>'}
async function synPoll(id){for(var i=0;i<600;i++){var S=state.syn;
try{var r=(await getJSON('/api/agent/runs?id='+encodeURIComponent(id))).run||{},t=String(r.status||'');
S.run=r;S.done=(r.steps||[]).length;S.max=(r.limits||{}).steps||'—';
if(t==='done'){S.st='done';(r.steps||[]).forEach(function(x){if(x.task==='agent_synthesize')S.text=x.out_text||''})}
else if(t==='budget_stopped'||t==='failed'||t==='interrupted'){S.st=t==='budget_stopped'?'budget_stopped':'failed';S.err=String(r.error||(t==='interrupted'?'任务被中断':'运行失败'))}
else{S.st='running';renderSyn();await new Promise(function(z){setTimeout(z,900)});continue}
S.busy=0;selSync();return renderSyn()}
catch(e){S.st='failed';S.err=e.message;S.busy=0;selSync();return renderSyn()}}}
async function synRun(){var n=state.msel.length;if(n<2||n>8)return;
state.syn={st:'submitting',busy:1};$('syn-panel').hidden=false;renderSyn();selSync();
try{var d=await postJSON('/api/agent/run',{plan:'synthesis_v1',material_ids:state.msel,confirm:true});
state.syn.runId=d.run_id;state.syn.st='running';renderSyn();synPoll(d.run_id)}
catch(e){state.syn={st:'failed',err:e.message};renderSyn();selSync();toast('综合失败：'+e.message,ER)}}
async function synAdopt(t){try{var d=await postJSON('/api/agent/adopt',{run_id:state.syn.runId,target:t,confirm:true});
if(t==='compose'){toast('已建会话：'+(d.slug||''),OK);location.hash='#compose'}
else{toast('已存为素材，去素材库查看',OK);await loadMaterials();renderMaterials()}
$('syn-panel').hidden=true}catch(e){toast('采纳失败：'+e.message,ER)}}

// F59 上传三入口（按钮/拖放/粘贴）→ 预检（扩展名/8MiB）→ 顺序 POST 二进制旁路；
// tray 行三态点（license 缺省 UNKNOWN——选项 UI 因体积门降级，正典 F59 交互流 4 记债）
var TR=[],trT=null,UPX=/\.(png|jpe?g|gif|webp|pdf|docx|epub|md|markdown|txt)$/i;
function trayAdd(fs){
var n=0;
[].slice.call(fs).forEach(function(f){var bad=!UPX.test(f.name),big=f.size>8388608;
TR.push({f:f,st:bad?'bad':big?'big':'ok',msg:bad?'仅图片/PDF/DOCX/EPUB/MD/TXT':(big?'超 8MiB 上限':'')});n++;});
if(!n)return;
if(trT){clearTimeout(trT);trT=null;}
$('mat-tray').hidden=false;trayPaint();
}
function trayPaint(){
$('mat-tray').innerHTML='<div class="mat-tray-head">上传 '+TR.length+' 张<button class="btn btn-primary" id="tray-go"'+(TR.some(function(r){return r.st==='ok'||r.st==='fail';})?'':' disabled')+'>上传</button><button class="btn" id="tray-x">收起</button></div>'+TR.map(function(r){
return '<div class="mat-uprow"><span class="up-dot '+r.st+'"></span><span class="up-name">'+esc(r.f.name)+' · '+hbytes(r.f.size)+'</span>'+(r.msg?'<span class="up-msg">'+esc(r.msg)+'</span>':'')+'<button class="coll-new" data-trm="0">✕</button></div>';
}).join('');
}
async function trayGo(){
for(var i=0;i<TR.length;i++){var r=TR[i];
if(r.st!=='ok'&&r.st!=='fail')continue;
r.st='send';r.msg='';trayPaint();
try{
var res=await fetch('/api/materials/upload?confirm=1&name='+encodeURIComponent(r.f.name),{method:'POST',body:r.f});
var d={};try{d=await res.json();}catch(e2){}
if(!res.ok)throw new Error(d.error||'HTTP '+res.status);
r.st='done';r.msg=d.dedup?'幂等命中':'';
}catch(err){r.st='fail';r.msg=err.message;}
trayPaint();
}
var bad=TR.filter(function(x){return x.st==='fail';}).length;
await Promise.all([loadMaterials(),loadTags()]);
renderCollRail();renderMaterials();
toast(bad?'上传完成，'+bad+' 张失败（可重传）':'上传完成',bad?WN:OK);
if(!bad)trT=setTimeout(function(){TR=[];$('mat-tray').hidden=true;},3000);
}
// F60 灯箱：matFiltered 可见集 image 子序键盘导航（←/→/Esc）；信息条常驻
var LB={ids:[],i:0};
function lbOpen(id){
LB.ids=matFiltered().filter(function(m){return m.type==='image';}).map(function(m){return m.id;});
LB.i=LB.ids.indexOf(id);if(LB.i<0){LB.ids.push(id);LB.i=LB.ids.length-1;}
$('lightbox').hidden=false;lbPaint();
}
function lbGo(d){var n=LB.i+d;if(n<0||n>=LB.ids.length)return;LB.i=n;lbPaint();}
function lbClose(){$('lightbox').hidden=true;$('lb-img').removeAttribute('src');}
function lbPaint(){
var id=LB.ids[LB.i],m=id?matById(id):null;
if(!m)return lbClose();
var im=$('lb-img'),meta=(m.payload||{}).meta||{};
im.classList.remove('lb-on');
im.onload=function(){im.classList.add('lb-on');};
im.onerror=function(){im.classList.remove('lb-on');$('lb-bar').innerHTML='<span style="color:var(--crimson)">图片缺失或已删（←→ 仍可导航）</span>';};
im.src='/api/materials/file?id='+encodeURIComponent(id)+'&variant=full';
$('lb-bar').innerHTML=esc(m.title||id)+(meta.width?' · '+meta.width+'×'+meta.height:'')+(meta.bytes?' · '+hbytes(meta.bytes):'')+' · '+licBadge(m)+' · 标签 '+esc(((m.triage||{}).tags||[]).join('、')||'无');
}
function bindMatMedia(){
// 入口 A 绑定（关闭不取消任务：任务在 jobs 层继续，重开面板可续看）；
$('syn-btn').onclick=synRun;
$('sel-clear').onclick=function(){state.msel=[];selSync()};
$('syn-close').onclick=function(){$('syn-panel').hidden=true;if(state.syn.busy)toast('任务在后台继续，完成后可重开面板查看',WN)};
$('syn-body').onclick=function(e){var t=e.target;
if(t.closest('#syn-retry'))synRun();
else if(t.closest('#syn-shut'))$('syn-panel').hidden=true;
else if(t.closest('#syn-mat'))synAdopt('material');
else if(t.closest('#syn-cs'))synAdopt('compose')};
$('mat-tray').addEventListener('click',function(e){
if(e.target.id==='tray-go')return trayGo();
if(e.target.id==='tray-x'){TR=[];this.hidden=true;return;}
var row=e.target.closest('.mat-uprow');
if(row&&e.target.closest('[data-trm]')){TR.splice([].indexOf.call(this.querySelectorAll('.mat-uprow'),row),1);TR.length?trayPaint():this.hidden=true;}
});
$('lightbox').addEventListener('click',function(e){if(e.target===this)lbClose();});
// F60 灯箱键盘（Esc/←/→，开启即吞全部单键）——原居 core bindCore，对 lbClose/lbGo
// 的调用属跨视图直呼（A 类专项 2026-11-20 下沉本块；capture 先于 core 的 bubble
// 处理器，stopPropagation 保持「灯箱开启即吞 g 序列/⌘K」原语义）。
// UIX-3 无障碍批：灯箱关闭态同处理器兼收本段两面板（生成 gen / 综合 syn）的
// Esc——面板可见 ⇔ 本文件已载，函数域内 MGI（生成面板实例）直引安全；不吞传播，其余 Esc 链照走。
document.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.defaultPrevented)return;
if($('lightbox').hidden){
if(e.key==='Escape'){
// 生成面板（共享块）开着：焦点在面板内时由它自己的 Esc 处理器收（容器级 keydown），这里让渡
if(!$('gen-panel').hidden){if(e.target.closest&&e.target.closest('#gen-panel'))return;if(MGI)MGI.close();else $('gen-panel').hidden=true;}
else if(!$('syn-panel').hidden)$('syn-panel').hidden=true;
}
return;
}
e.preventDefault();
e.stopPropagation();
if(e.key==='Escape')lbClose();
else if(e.key==='ArrowLeft')lbGo(-1);
else if(e.key==='ArrowRight')lbGo(1);
},true);
}
// A2.3：#material 图片抽屉「插入文章 / 设为封面」快捷动作（落 material-media 享 6KB 余量）
var __ccP=null;
function matLoadCropper(){
if(!__ccP)__ccP=__loadCss('assets/cover-cropper.css').then(function(){return __loadScript('assets/cover-cropper.js');}).catch(function(err){__ccP=null;throw new Error('裁切组件装载失败（'+err.message+'）');});
return __ccP;
}
function matSafeAlt(s){return String(s||'插图').replace(/[\[\]\r\n]/g,' ').trim().slice(0,60)||'插图';}
var __matArtPend=null;
async function matPickArticleFor(mid,mode,btn){
await loadArticles();
var arts=state.articles||[];
if(!arts.length){toast('暂无文章，先去创作工坊或发布中心新建',WN);return;}
__matArtPend={mid:mid,mode:mode,btn:btn||null};
var sel=$('map-sel');
sel.innerHTML=arts.map(function(a){return '<option value="'+esc(a.path)+'">'+esc(a.title||a.path)+'</option>';}).join('');
if(state.detailPath&&arts.some(function(a){return a.path===state.detailPath;}))sel.value=state.detailPath;
$('map-title').textContent=mode==='cover'?'设为封面 · 选择目标文章':'插入文章 · 选择目标文章';
openDlg('mat-art-pick','#map-sel');
}
async function matDoInsertArticle(mid,targetPath,btn){
if(btn)btn.disabled=true;
try{
var d=await postJSON('/api/action/insert_media',{id:mid,path:targetPath,confirm:true});
var m=matById(mid)||((state.mdrawerData||{}).material)||{};
var art=(state.articles||[]).find(function(a){return a.path===targetPath;});
var artName=(art&&art.title)||targetPath;
var md='\n!['+matSafeAlt(m.title)+']('+(d.rel||'')+')\n';
if(state.editLoaded&&state.editPath===targetPath&&window.__mdpubEditor&&typeof window.__mdpubEditor.insertText==='function'){
window.__mdpubEditor.insertText(md);
toast('已插入《'+artName+'》',OK,{label:'去编辑',fn:function(){location.hash='#article?path='+encodeURIComponent(targetPath)+'&tab=edit';}});
}else{
state.pendInsert={path:targetPath,md:md};
location.hash='#article?path='+encodeURIComponent(targetPath)+'&tab=edit';
toast('正在打开《'+artName+'》并插入图片…',OK);
}
}catch(err){toast('插入文章失败：'+err.message,ER);}
finally{if(btn)btn.disabled=false;}
}
async function matDoSetCover(mid,targetPath,btn){
if(btn)btn.disabled=true;
try{
await matLoadCropper();
var m=matById(mid)||((state.mdrawerData||{}).material)||{};
var full='/api/materials/file?id='+encodeURIComponent(mid)+'&variant=full';
window.CoverCropper.open({
imageUrl:full,
platform:'mp',
title:m.title||mid,
onConfirm:async function(crop){
try{
var ins=await postJSON('/api/action/insert_media',{id:mid,path:targetPath,confirm:true});
var cov=await postJSON('/api/action/cover',{path:targetPath,route:'from-image',image:ins.rel,crop:crop,write_back:true,confirm:true});
if(cov&&cov.ok===false)throw new Error(cov.error||'封面生成失败');
if(state.detailPath===targetPath&&typeof AS!=='undefined'&&AS){AS.bust=Date.now();if(typeof viewRepaint==='function')viewRepaint('article');}
toast('封面已更新（900×383）',OK,{label:'查看文章',fn:function(){location.hash='#article?path='+encodeURIComponent(targetPath);}});
}catch(err){toast('设为封面失败：'+err.message,ER);throw err;}
}
});
}catch(err){toast('打开封面裁切失败：'+err.message,ER);}
finally{if(btn)btn.disabled=false;}
}
$('map-ok')&&$('map-ok').addEventListener('click',function(){
var p=__matArtPend,v=$('map-sel').value;
__matArtPend=null;closeDlg('mat-art-pick');
if(!p||!v)return;
if(p.mode==='cover')matDoSetCover(p.mid,v,p.btn);
else matDoInsertArticle(p.mid,v,p.btn);
});
$('map-x')&&$('map-x').addEventListener('click',function(){__matArtPend=null;closeDlg('mat-art-pick');});
$('map-sel')&&$('map-sel').addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();$('map-ok').click();}});
bindMatMedia();
// @endview
