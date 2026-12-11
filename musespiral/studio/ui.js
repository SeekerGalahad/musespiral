// M3 手写 core 源（扁平全局，视图脚本注入后按全局名互访，零 import）
var ROOT=new URLSearchParams(location.search).get('root')||'';
var state={
articles:[],
articlesLoaded:false,
filter:'all',
detail:null,
detailPath:'',
tab:'preview',
platforms:[],
stats:null,
writing:null,
meta:null,
jobs:[],
nonce: 0,
editLoaded:false,
editPath:'',
savedAt:'',
saveSt:'saved',
saveErr:'',
aiModel:null,
vbody:{},
vraw:{},
sel:null,
annotations:[],
discover:null,
mats:[],
msrc:'',
mtab:'all',
mdens:'compact',
mtype:'',
mspark:'',
mconf:'', // N-4 低置信筛选（'low'=confidence<0.5；服务端 confidence 参数同值）
mquery:'',
searchMode:'auto', // FEAT-1：auto|keyword|语义搜索模式（auto 按输入形态自动选 hybrid/keyword）
searchReady:null, // FEAT-1：语义路是否就绪（null=未探测；false=降级关键词）
msort:'recent',
mdrawer:'',
mcoll:'',
mtag:'',
colls:[],
collOf:{},
tagList:[],
// P0-3（审查 §3 2026-11-25）：读取类失败旗（各 load* catch 写入、渲染层以
// loadFailHTML 显形）——失败≠空态，用户须能区分「服务坏了」与「没有数据」
srcFail:'',setFail:'',platFail:'',statsFail:'',collFail:'',tagFail:'',jobsFail:'',
mqTotal:0,
sview:'grid',
irange:30,
srange:'week',
radar:null,
syn:{},msel:[],
srctype:'',
ssrc:'',
settings:null,
cs:null,
csd:null,
cslug:'',
cround:0,
cmPaths:{},
cmKnown:{},
cmWork:null,
offline:false,
diskLow:false,
rfail:'',
credsOK:null
};
var toastTimer=null,toastLeft=0,toastHover=false,toastBound=false,toastAct=null;
function $(id){ return document.getElementById(id);}
function esc(value){
return String(value==null?'' :value).replace(/[&<>"']/g,function(ch){
return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[ch];
});
}
function rootLabel(){
return ROOT||'默认（服务 --root）';
}
async function loadMeta(){
try{
state.meta=await getJSON('/api/meta');
}catch(err){
state.meta=null;
}
}
function articlesPath(){
return '/api/articles'+(ROOT?'?root='+encodeURIComponent(ROOT):'');
}
function articlePath(path){
return '/api/article?path='+encodeURIComponent(path);
}
function htmlPath(path){
return '/api/article/html?path='+encodeURIComponent(path)+(state.nonce?'&v=' + state.nonce:'');
}
function reviewPath(path,note){
return '/api/article/review?path='+encodeURIComponent(path)+'&note='+encodeURIComponent(note) +
(state.nonce?'&v=' + state.nonce:'');
}
function variantFile(article,code){
var slash=article.lastIndexOf('/');
var dir=slash>=0?article.slice(0,slash+1):'';
var name=article.slice(dir.length);
var stem=name.replace(/\.md$/i,'');
return dir+stem+'.'+code+'.md';
}
async function request(method,path,body){
var options={method:method,headers:{}};
if(body!==undefined){
options.headers['Content-Type']='application/json';
options.body=JSON.stringify(body);
}
var res;
try{res=await fetch(path, options);}catch(err){if(!state.offline){state.offline=true;renderSys();}throw err;}
if(state.offline){state.offline=false;renderSys();}
var data={};
try{ data=await res.json();}catch(err){ data={};}
if(!res.ok) throw new Error(data.error||data.message||'HTTP '+res.status);
if(data&&data.ok===false) throw new Error(data.error||data.message||'操作失败');
return data;
}
function getJSON(path){ return request('GET',path,undefined);}
function postJSON(path,body){ return request('POST',path,body);}
var QUEUED='已入队（进度见右上任务中心）',ER='error',WN='warning',OK='success',Z='</span>',D='</div>',QA=document.querySelectorAll.bind(document),JM=$('jobs-menu'),MC=$('modal-confirm');
// ARCH-1 壳 HTML 外移：EA/HL/LF/AB/AA/PB/EG/ES 属 #view-article 骨架（壳里只剩空
// 占位 section），装载期抓取改惰性——bindEditorRefs 在 article HTML 注入后由
// __onViewHtml 回填（注入前 null；Esc 链/pPaint 已加 null 守卫，编辑器函数族
// 消费必在注入后——A 类专项「消费必在注入后」契约不变）。JM/MC 属壳，照旧抓取。
var EA=null,HL=null,LF=null,AB=null,AA=null,PB=null,EG=null,ES=null;
function bindEditorRefs(){EA=$('edit-area');HL=$('edit-hl');LF=$('live-frame');AB=$('annot-bubble');AA=$('edit-annotate-ai');PB=$('publish-btn');EG=$('edit-gutter');ES=$('edit-save-btn');}
var STATUS_LABELS={draft:'草稿',reviewed:'已审',published:'已发布',archived:'已归档'};
function statusBadge(s){if(!STATUS_LABELS[s])s='draft';return '<span class="badge stamp '+s+'">'+STATUS_LABELS[s]+Z;}
// UIX #6：卡片状态徽标区分草稿/待审/已审/已发布——头部统计四段齐全但卡片原只按
// frontmatter.status 出「草稿」，认不出哪几篇在待审。口径与 pubCounts/filterArticles
// 完全一致：published 标记 > status=reviewed > 无 FAIL/WARN 的 draft=待审 > 草稿。
function cardStatusBadge(item){
var c=item.checks||{},f=item.flags||{},s=item.status||'draft';
var st=(f.published?'published':s==='reviewed'?'reviewed':s==='draft'&&(c.fail||0)===0&&(c.warn||0)===0?'pending':STATUS_LABELS[s]?s:'draft');
var lb=st==='pending'?'待审':STATUS_LABELS[st];
return '<span class="badge stamp '+st+'" title="阶段：'+lb+'（待审=检查全通过且未发布的草稿）">'+lb+Z;}
async function waitForJob(id){
for(var i=0;i<900;i++){var j=await getJSON(`/api/jobs/${id}`);
if(j.kind==='pipeline'){state.pipe={steps:(j.result||{}).steps||[]};pPaint();}
if(j.status==='done'||j.status==='failed')return j;await new Promise(function(r){setTimeout(r,800);});}
throw new Error('等待任务超时');
}
async function trackJob(id){
var j=null;
try{
j=await waitForJob(id);
if(j.status==='failed')toast('任务失败：'+(j.error||'未知错误'),ER);
else{var r=j.result||{},SS2=r.steps||[],aa=[],i2;
if(SS2.length)for(i2=0;i2<SS2.length;i2++)aa=aa.concat(SS2[i2].artifacts||[]);
var d=r.output||r.dir||(r.outputs&&r.outputs.join('、'))||(r.media_id?'media_id '+r.media_id:'')||aa.join('、');
toast('任务完成'+(d?'：'+d:''),OK);}
}catch(err){toast('任务状态未知：'+err.message,ER);}
await refreshJobs();await refreshArticleState();
return j;
}
function queued(id){toast(QUEUED,OK);return trackJob(id);}
// ── P0-3 读取失败诚实化（审查 §3 2026-11-25）──────────────────────────
// loadFailHTML：统一的「⚠ 加载失败：<原因> + 重试」警示卡（复用 .notice-card
// is-error 既有 token，零新增颜色；窄容器由 core.css 的 .chips>.notice-card
// 上下文规则收窄）。重试经 data-loadretry 携带目标函数名、document 级委托按
// window 全局名回呼（视图脚本注入即挂全局，点击发生时必已就绪——动态名解析，
// 不构成 core→视图的解析期直呼，VAPI 治理契约不破）。
function loadFailHTML(what,err,retry){
return '<div class="notice-card is-error" role="alert"><span class="n-ic">'+I('warning')+'</span><div class="n-body"><h3>⚠ 加载失败：'+esc(what)+'</h3><p>'+esc(err||'服务未响应')+'。这不是「没有数据」——服务端或网络出了问题。</p><div class="n-act"><button class="btn" type="button" data-loadretry="'+esc(retry||'')+'">'+I('refresh')+'重试</button></div></div></div>';
}
document.addEventListener('click',function(e){
var b=e.target.closest('[data-loadretry]');
if(!b)return;
var fn=window[b.getAttribute('data-loadretry')];
if(typeof fn!=='function')return;
b.disabled=true;
Promise.resolve(fn()).catch(function(){}).then(function(){b.disabled=false;});
});
// 静默即正常徽章（沉淀·18/17）：三态数据表+hover 细分文案，正常态零渲染
var SYSB=[
['offline','error','后端离线','后端 8766 不可达：数据可能过期，恢复后自动消失'],
['diskLow','warning','磁盘将满','磁盘剩余不足 5GB：保存/物料包/发布写入可能失败'],
['rfail','error','渲染失败','当前文章渲染失败：预览与上传不可用，先跑 musespiral check --render 排查']];
function renderSys(){
var b=$('sys-badge'),act=SYSB.filter(function(s){return s[0]==='rfail'?!!state.rfail:!!state[s[0]];});
if(!act.length){b.hidden=true;return;}
b.hidden=false;
b.innerHTML=I(act[0][1])+'<span>'+act[0][2]+'</span>';
b.title=act.map(function(s){return s[3];}).join('；');
}
function applyHealth(h){state.diskLow=(h.disk_free_gb||99)<5;state.credsOK=!!(h.credentials&&h.credentials.configured);renderSys();}
function probeHealth(){getJSON('/api/health').then(applyHealth).catch(function(){});}
async function refreshJobs(){
try{state.jobs=(await getJSON(`/api/jobs`)).jobs||[];state.jobsFail='';}catch(err){state.jobs=[];state.jobsFail=err.message||'服务未响应';}
var n=state.jobs.filter(function(j){return j&&(j.status==='queued'||j.status==='running');}).length;
$('jobs-badge').textContent=n;$('jobs-badge').hidden=!n;
if(!JM.hidden)renderJobs();
}
var JSTAT={queued:'排队',running:'运行中',done:'完成',failed:'失败'};
var JN={adapt:'生成变体',pack:'生成物料包',publish:'创建草稿',batch_adapt:'批量生成变体',fetch:'URL 抓取',status:'标记已审',annotate_rewrite:'批注 AI 修改',sync_stats:'数据回采',compose_generate:'创作再生成',ingest:'源刷新',clip:'网页剪藏',visual_export:'导出图片',pipeline:'一键金路径',book_search:'书籍搜索',book_fetch:'取文入素材库',book_export_txt:'导出整书TXT',tts_generate:'朗读合成',plugin_pipeline:'插件流水线',agent_run:'智能体编排',topic_radar:'选题雷达',quality_loop:'质量循环',editorial_review:'对抗编审',xhs_deck_render:'小红书图卡',video_render:'讲解视频'};
(function(){var bt=0,on=0;function wire(d){if(on||!d||!d.sse)return;on=1;d.sse.on('job.*',function(){clearTimeout(bt);bt=setTimeout(refreshJobs,120);});}if(window.__msDist)wire(window.__msDist);else window.addEventListener('ms:dist-ready',function(e){wire(e.detail||window.__msDist);},{once:true});})();
var jobsDismissed={};
function jobAgo(t){var d=new Date(String(t||'').replace(' ','T')),s;
if(isNaN(d))return String(t||'').slice(5,16);
s=(Date.now()-d.getTime())/1000;
return s<60?'刚刚':s<3600?Math.floor(s/60)+' 分钟前':s<86400?Math.floor(s/3600)+' 小时前':('0'+(d.getMonth()+1)).slice(-2)+'-'+('0'+d.getDate()).slice(-2)+' '+('0'+d.getHours()).slice(-2)+':'+('0'+d.getMinutes()).slice(-2);}
function jobTarget(j){var p=j.params||{};return p.article?String(p.article).split('/').pop():(p.book&&p.book.name?'《'+p.book.name+'》':((p.url||(p.source_id?'源 '+p.source_id:(p.all?'全部源':'')))||j.id));}
function jobPct(j){var m=String(j.phase||'').match(/^(\d+)\/(\d+)$/);return m?Math.round(m[1]/m[2]*100):null;}
var SUBX='';
// E1 步级行（{step,status,detail,artifacts}）：任务面板与操作 Tab 同源同形
function stepRows(S){
var h='',i,x;S=S||[];
for(i=0;i<S.length;i++){x=S[i];
h+='<div class="syn-step'+(x.status==='done'?' done':x.status==='running'?' running':'')+'"><i></i><span>['+(i+1)+'/'+(S.length||5)+'] '+esc(x.step)+(x.detail?' · '+esc(x.detail):'')+'</span>'+(x.artifacts&&x.artifacts.length?'<span class="pipe-arts">'+esc(x.artifacts.join('、'))+'</span>':'')+'</div>'}
return h;
}
function jobRow(j){
SUBX='';
var ic={queued:'clock',running:'refresh',done:'check',failed:'error'}[j.status]||'clock',pct=jobPct(j),ops='',sub,prog='';
if(j.status==='failed')ops='<button class="btn" data-resend="'+esc(j.id)+'">重试</button>';
if(j.status==='done'||j.status==='failed')ops+='<button class="btn" data-view-job="'+esc(j.id)+'">查看</button>';
if(j.status==='running')prog='<div class="job-prog'+(pct==null?' indet':'')+'"><i'+(pct==null?'':' style="width:'+pct+'%"')+'></i></div>';
sub=j.status==='failed'?(j.error||'未知错误'):[j.phase?'进度 '+j.phase:'',((j.result&&j.result.output)?String(j.result.output).split('/').pop():'')].filter(function(x){return x;}).join(' · ');
if(j.kind==='pipeline')SUBX=stepRows((j.result||{}).steps);
return '<div class="job-row"><div class="job-top"><span class="job-st s-'+esc(j.status)+'">'+I(ic)+'</span><span class="badge '+esc(j.status)+'">'+(JSTAT[j.status]||esc(j.status))+Z+'<span class="job-desc">'+esc((JN[j.kind]||j.kind)+'（'+j.kind+'）· '+jobTarget(j))+Z+'<span class="job-time">'+jobAgo(j.created)+Z+D+(sub?'<div class="job-sub">'+esc(sub)+D:'')+(SUBX?'<div class="job-sub">'+SUBX+D:'')+prog+(ops?'<div class="job-ops">'+ops+D:'')+D;}
function renderJobs(){
var live=state.jobs.filter(function(j){return j&&(j.status==='queued'||j.status==='running');});
var shown=state.jobs.filter(function(j){return j&&!jobsDismissed[j.id];});
var done=shown.filter(function(j){return j&&j.status==='done';}).length;
JM.innerHTML='<div class="jobs-head">后台任务（'+live.length+' 进行中）<button class="jobs-clear" id="jobs-clear" type="button"'+(done?'':' disabled')+'>清空已完成</button></div>'+(shown.length?shown.map(jobRow).join(''):(state.jobsFail?loadFailHTML('后台任务列表',state.jobsFail,'refreshJobs'):'<div class="job-sub" style="padding:10px 4px;">暂无任务</div>'));}
var jobsPoll=null;
function jobsPollStop(){if(jobsPoll){clearInterval(jobsPoll);jobsPoll=null;}}
function viewJob(j){
$('viewer-title').textContent='任务 '+j.kind+' · '+(JSTAT[j.status]||j.status)+' · '+jobAgo(j.created);
$('viewer-body').textContent=JSON.stringify({id:j.id,kind:j.kind,status:j.status,params:j.params||{},phase:j.phase||'',error:j.error||'',result:j.result||'',created:j.created||'',finished:j.finished||''},null,2);
openDlg('viewer','#viewer-close');}
async function handleResend(id){
var j=state.jobs.find(function(x){return x&&x.id===id;});
if(!j)return;
if(j.kind==='status'){toast('该任务类型不支持重发',ER);return;}
if(j.kind==='compose_generate'){toast('请在创作台重新发起再生成',ER);return;}
var p=j.params||{},b={article:p.article,confirm:true};
if(j.kind==='adapt')b.platform=p.platform;
if(j.kind==='pack'){b.platform=p.platform;b.variant=p.variant||null;}
if(j.kind==='batch_adapt')b.platforms=p.platforms||[];
if(j.kind==='fetch')b={url:p.url,confirm:true};
var u={adapt:'/api/action/adapt',pack:'/api/action/pack',publish:'/api/action/publish',fetch:'/api/action/fetch'}[j.kind]||`/api/action/batch_adapt`;
try{var d=await postJSON(u,b);toast('已重新入队',OK);await trackJob(d.job_id);}
catch(err){toast('重发失败：'+err.message,ER);await refreshJobs();}
}
async function handleMarkReviewed(){
try{await postJSON(`/api/action/status`,{article:state.detailPath,status:'reviewed',confirm:true});
var w=Array.isArray(state.detail&&state.detail.checks)?state.detail.checks.filter(function(x){return x&&x.level==='WARN';}).length:0;
toast(w?'已标记为已审（reviewed）；仍有 '+w+' 项 WARN 未处理':'已标记为已审（reviewed）',w?WN:OK);await refreshArticleState();}
catch(err){toast('标记已审失败：'+err.message,ER);}
}
function dirOf(p){var i=String(p||'').lastIndexOf('/');return i>=0?p.slice(0,i+1):'';}
function safeSrc(u,dir,img){ 
if(img?/^(https?:|data:)/i.test(u):/^(https?:|#)/i.test(u))return u;
// UIX #3：本地图片路径规范化——mdInl 捕获的 URL 可能带 ./ 前缀、查询/锚点片段
// 或百分号编码（如 scene.png?v=2 / %E6%B5%B7.png），直拼进 /asset?path= 会 404
// 裂图。此处在信任边界做规范化；解码失败（非法 %）保留原串不抛错。
u=String(u).replace(/[?#].*$/,'').replace(/^\.\//,'');
try{u=decodeURIComponent(u);}catch(e2){}
return img?'/asset?path='+encodeURIComponent(dir+u):'#';}
function mdInl(s,dir){return s.replace(/!\[([^\]]*)\]\(([^)\s]+)[^)]*\)/g,function(m,a,u){return '<img alt="'+a+'" src="'+safeSrc(u,dir,true)+'">';}).replace(/\[([^\]]+)\]\(([^)\s]+)[^)]*\)/g,function(m,t,u){return '<a href="'+safeSrc(u,dir,false)+'">'+t+'</a>';}).replace(/\*\*([^*]+)\*\*/g,'<b>$1</b>').replace(/`([^`\n]+)`/g,'<code>$1</code>');}
// B3 视频块（2026-11-26）：:::video{src="…" poster="…"} 容器 → <figure class="md-video">
// 内嵌播放器。src/poster 走 /media/（服务端 assets._rewrite_local_videos 同域：
// 预览 iframe 与这里都指静态路由）；外链 http(s)/data 原样保留。属性解析与服务端
// parser._VIDEO_ATTR_RE 同形（带引号值可含空格、裸值止于空白/}）。
var BANCHOR=/^<!--b:[A-Za-z0-9_-]+-->[ \t]*$/;
var MVID_OPEN=/^:::video[ \t]*\{(.*)\}[ \t]*$/,MVID_ATTR=/([a-zA-Z_][\w-]*)\s*=\s*(?:"([^"]*)"|([^\s"}]+))/g;
function vidAttr(raw){
var o={},m;
MVID_ATTR.lastIndex=0;
while((m=MVID_ATTR.exec(raw)))o[m[1]]=m[2]!==undefined?m[2]:m[3];
return o;}
function vidSrc(u,dir){
u=String(u==null?'':u).trim();
if(!u)return '';
if(/^(https?:|data:)/i.test(u))return u;
u=u.replace(/[?#].*$/,'').replace(/^\.\//,'');
try{u=decodeURIComponent(u);}catch(e2){}
return '/media/'+encodeURI(dir+u);}
function mdToHtml(md,dir){
var ls=String(md).replace(/\r/g,'').split('\n'),o=[],p=[],i=0;
function fl(){if(p.length){o.push('<p>'+mdInl(p.join('<br>'),dir)+'</p>');p=[];}}
while(i<ls.length){var L=ls[i];
if(BANCHOR.test(L)){i++;continue;}
var vm=MVID_OPEN.exec(L);
if(vm){
fl();var attrs=vidAttr(vm[1]),cap=[],j=i+1;
while(j<ls.length&&!/^:::[ \t]*$/.test(ls[j]))cap.push(ls[j++].replace(/^\s+|\s+$/g,''));
if(j<ls.length){i=j+1;}else{i=ls.length;}  // 未闭合：到文末（服务端同「不吞正文」）
var src=vidSrc(attrs.src,dir),po=attrs.poster?vidSrc(attrs.poster,dir):'',ct=cap.filter(function(x){return x;}).join(' ');
o.push('<figure class="md-video"><video controls'+(src?' src="'+esc(src)+'"':'')+(po?' poster="'+esc(po)+'"':'')+'></video>'+(ct?'<figcaption>'+esc(ct)+'</figcaption>':'')+'</figure>');
continue;}
if(/^```/.test(L)){fl();var b=[];i++;while(i<ls.length&&!/^```/.test(ls[i]))b.push(ls[i++]);o.push('<pre><code>'+esc(b.join('\n'))+'</code></pre>');i++;continue;}
var h=L.match(/^(#{1,4})\s+(.*)$/);
if(h){fl();o.push('<h'+h[1].length+'>'+mdInl(esc(h[2]),dir)+'</h'+h[1].length+'>');i++;continue;}
if(/^>\s?/.test(L)){fl();var q=[];while(i<ls.length&&/^>\s?/.test(ls[i]))q.push(ls[i++].replace(/^>\s?/,''));o.push('<blockquote>'+mdInl(q.map(esc).join('<br>'),dir)+'</blockquote>');continue;}
if(/^\s*(?:[-*]|\d+\.)\s+/.test(L)){fl();var it=[];while(i<ls.length){var m2=ls[i].match(/^\s*(?:[-*]|\d+\.)\s+(.*)$/);if(!m2)break;it.push('<li>'+mdInl(esc(m2[1]),dir)+'</li>');i++;}o.push('<ul>'+it.join('')+'</ul>');continue;}
var e=esc(L);if(!e.trim()){fl();i++;continue;}p.push(e.trim());i++;}
fl();return o.join('\n');
}
function toast(message,kind,action){
var el=$('toast');
$('toast-text').textContent=message;
el.className='toast '+(kind==='error'||kind==='warning'?kind:'success');
var ab=$('toast-action');
toastAct=null;
if(action&&action.label){ab.hidden=false;ab.textContent=action.label;toastAct=action.fn||null;}
else ab.hidden=true;
el.hidden=false;
toastLeft=action?8000:(kind==='error'||kind==='warning')?5000:3000;
if(!toastBound){
toastBound=true;
el.addEventListener('mouseenter',function(){toastHover=true;if(toastTimer)clearTimeout(toastTimer);toastTimer=null;});
el.addEventListener('mouseleave',function(){toastHover=false;if(!$('toast').hidden)toastArm();});
ab.addEventListener('click',function(){var f=toastAct;toastHide();if(f)f();});
}
if(!toastHover)toastArm();
}
function toastArm(){if(toastTimer)clearTimeout(toastTimer);toastTimer=setTimeout(toastHide,toastLeft);}
function toastHide(){var el=$('toast');el.hidden=true;toastTimer=null;}
// ── UIX-3 无障碍批（2026-11-23）：弹窗焦点管理对 ──────────────────────────
// openDlg：记触发元素（data-dlg-from，仅当可寻址）→ 显弹 → 焦点移入弹内首个交互
// 元素（focusSel 可指定，缺省查 input/select/textarea/button——[hidden] 输入跳过）。
// closeDlg：关弹 → 焦点还给触发元素（触发元素已随视图隐藏/不可聚焦时 focus() 静默
// 无操作，无害）。壳/视图弹窗共用；已开着再 openDlg 为幂等 no-op（不覆盖 from）。
function openDlg(id,focusSel){var el=$(id);if(!el||!el.hidden)return;var p=document.activeElement;if(p&&p.id&&p!==document.body)el.setAttribute('data-dlg-from','#'+p.id);el.hidden=false;var f=focusSel?el.querySelector(focusSel):el.querySelector('input:not([hidden]),select,textarea,button:not([disabled])');if(f)f.focus({preventScroll:true});}
function closeDlg(id){var el=$(id);if(!el||el.hidden)return;el.hidden=true;if(el._mgHide)el._mgHide();var s=el.getAttribute('data-dlg-from'),b=s&&document.querySelector(s);if(b)b.focus({preventScroll:true});}
// Esc 兜底登记表：只收「纯 hidden 关闭」的弹窗（壳 clip-form + 视图 src-form/
// src-aicfg/coll-form/cv-pm/sc-modal/cm-ch-modal）；有专属收尾态的（#im 状态机、
// design 双层、askConfirm、cp/kbd）由各自处理器收口，不进登记——防 Esc 双关或漏状态复位。
var DM_ESC=['clip-form','src-form','src-aicfg','coll-form','mat-cm-pick','cv-pm','sc-modal','cm-ch-modal','pm-imp-dlg'];
// 当前挂起的确认框结算函数（askConfirm 登记，finish 摘除）。**收口弹层时必须先按
// 「取消」结算**：只把 #modal 置 hidden 会把 onOk 留在共用的 #modal-confirm 上，
// 之后任意一个无关确认框点「确认」，这个悬挂的 true 就会执行已离开上下文的动作
// （判例：确认「删除提示词」时切视图→确认框消失→回来点「新建」→「放弃更改」→
// 「切走」，结果真发了 prompt_delete 把记录删掉——用户确认的从来不是删除）。
var _confirmAbort=null;
function askConfirm(options){
return new Promise(function(resolve){
// 确认框是单值槽位（_confirmAbort）：上一个还没结算就再开一个，两个 onOk 会同时挂在
// #modal-confirm 上——点一次「确认」触发两个回调（真浏览器复现，提示词中心 R3）。
// 与 closeOverlays 同款处置：先把未决的那个按「取消」结算，它自己的 finish 会摘掉全部监听。
if(_confirmAbort)_confirmAbort(false);
var modal=$('modal'),from=document.activeElement;
$('modal-title').textContent=options.title||'确认操作';
$('modal-message').textContent=options.message||'';
MC.textContent=options.confirmText||'确认';
modal.hidden=false;
MC.focus();
function finish(value){
modal.hidden=true;
_confirmAbort=null;
if(from&&from.focus&&from!==MC)from.focus({preventScroll:true}); // UIX-3：焦点还给触发者
MC.removeEventListener('click',onOk);
$('modal-cancel').removeEventListener('click',onCancel);
modal.removeEventListener('click',onOverlay);
document.removeEventListener('keydown',onKey);
resolve(value);
}
_confirmAbort=finish;
function onOk(){ finish(true);}
function onCancel(){ finish(false);}
function onOverlay(event){ if(event.target===modal) finish(false);}
function onKey(e){ if(e.isComposing||e.keyCode===229)return; if(e.key==='Escape') finish(false);}
MC.addEventListener('click',onOk);
$('modal-cancel').addEventListener('click',onCancel);
modal.addEventListener('click',onOverlay);
document.addEventListener('keydown',onKey);
});
}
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
function readMdFile(file){
return new Promise(function(resolve,reject){
var r=new FileReader();
r.onload=function(){resolve(String(r.result||''));};
r.onerror=function(){reject(r.error||new Error('读取失败'));};
r.readAsText(file);
});
}
async function handleDropFiles(files){
for(var i=0;i<files.length;i++){
var f=files[i];
try{
var content=await readMdFile(f);
var d=await postJSON(`/api/article/save`,{article:f.name,content:content,confirm:true});
toast('已保存文章：'+(d.article||f.name),OK);
}catch(err){
toast('保存失败（'+f.name+'）：'+err.message,ER);
}
}
await loadArticles(true);
viewRepaint('publish');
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
async function loadStats(force){
if(state.stats&&!force) return;
try{
state.stats=await getJSON('/api/stats');
state.statsFail='';
}catch(err){
state.stats=null;
state.statsFail=err.message||'服务未响应';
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
// 视图标题（重构设计 §2.1 顶栏 breadcrumb；与各视图 h1.view-title 同名）
var CRUMBS={sources:'源中枢',material:'素材库',books:'书籍',compose:'创作工坊',design:'视觉编辑',publish:'发布中心',insight:'洞察',settings:'设置',article:'文章详情',plugins:'插件','plugin-run':'流水线',prompts:'提示词',book:'书稿'};
function renderNav(view){
QA('[data-nav]').forEach(function(el){
var on=el.getAttribute('data-nav')===view;
el.classList.toggle('is-active',on);
// UIX-3 无障碍：当前视图导航项标 aria-current=page（读屏/键盘用户的「你在哪」）
if(on)el.setAttribute('aria-current','page');else el.removeAttribute('aria-current');
});
var c=$('crumb-title');if(c)c.textContent=CRUMBS[view]||view;
}
// rail 徽标（重构设计 §2.1）：>0 显数、0 隐藏；数据由各 render 顺带回填（零新请求）
function updateNavBadge(id,count){
var el=$(id);if(!el)return;
el.hidden=!(count>0);
el.textContent=count>0?count:'';
}
var VIEWS=['sources','material','books','compose','design','publish','insight','article','settings','plugins','plugin-run','prompts','book'];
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
var OVERLAY_DLGS=['modal','clip-form','viewer','kbd-modal','src-form','src-aicfg','coll-form','mat-cm-pick','cv-pm','sc-modal','cm-ch-modal','im','dv-sw','dv-ex','src-drawer','mat-drawer','syn-panel','gen-panel','mg-drawer']; // mg-drawer=闭环收口 C4 生成面板抽屉（imagegen.js 自建，切视图只 hidden；mountDrawer 复用同元素）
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
var raw=(location.hash||'#publish').replace(/^#/,'');
var at=raw.indexOf('?');
return{
name:(at>=0?raw.slice(0,at) :raw)||'publish',
params:new URLSearchParams(at>=0?raw.slice(at+1):'')
};
}
async function renderRoute(){
var route=routeInfo();
// hash 路由白名单（重构设计 §2.2）：六视图 + #article 深链；旧名别名映射；未知回落 #publish
var view=HALIAS[route.name]||route.name;
if(VIEWS.indexOf(view)<0)view='publish';
showView(view);
await ensureView(view); // M3：脚本注入完成后再渲染视图
var va=VAPI[view]; // 各视图登记的路由入口（分支体见各 @view 块 VAPI.<view>=…）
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
if(!$('coll-static'))return; // ARCH-1：material HTML 未注入时 rail DOM 不在——维持 VAPI 同款「未注入即 no-op」语义（注入后 enter 必重绘）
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
await viewRepaint(HALIAS[routeInfo().name]||routeInfo().name);
}
async function handleAdapt(platform,button){
var path=state.detailPath;
if(!path) return;
var title=detailTitle(path);
var ok=await askConfirm({
title:'生成平台变体',
message:'将「'+title+'」改写为 '+platform+' 变体；同名已存在拒绝覆盖。',
confirmText:'生成变体'
});
if(!ok) return;
button.disabled=true;
try{
var data=await postJSON('/api/action/adapt', {article: path, platform: platform, confirm: true});
await queued(data.job_id);
}catch(err){
toast('生成变体失败：'+err.message,ER);
}finally{
button.disabled=false;
}
}
async function handlePack(platform,variant,button){
var path=state.detailPath;
if(!path||!platform) return;
var ok=await askConfirm({
title:'生成物料包',
message:'为「'+detailTitle(path)+'」生成 '+platform+' 物料包四件套'+(variant?'（变体 '+variant+'）':'')+'；已存在拒绝覆盖。',
confirmText:'生成物料包'
});
if(!ok) return;
button.disabled=true;
try{
var data=await postJSON('/api/action/pack', {article: path, platform: platform, variant: variant, confirm: true});
await queued(data.job_id);
}catch(err){
toast('生成物料包失败：'+err.message,ER);
}finally{
button.disabled=false;
}
}
async function handlePublish(button){
var path=state.detailPath;
if(!path) return;
var ok=await askConfirm({
title:'创建草稿',
message:'为「'+detailTitle(path)+'」创建公众号草稿（不提交发表）；需已配置凭证与封面。',
confirmText:'创建草稿'
});
if(!ok) return;
button.disabled=true;
try{
var data=await postJSON('/api/action/publish', {article: path, confirm: true});
await queued(data.job_id);
}catch(err){
toast('创建草稿失败：'+err.message,ER);
}finally{
button.disabled=false;
}
}
async function handleBatch(button){
var path=state.detailPath;
if(!path) return;
var ok=await askConfirm({title:'四平台一键生成变体',message:'为「'+detailTitle(path)+'」批量生成 xhs/channels/douyin/zhihu 四平台变体（已存在跳过）',confirmText:'生成'});
if(!ok) return;
button.disabled=true;
try{
var data=await postJSON('/api/action/batch_adapt', {article: path, platforms: ['xhs','channels','douyin','zhihu'], confirm: true});
await queued(data.job_id);
}catch(err){
toast('批量生成失败：'+err.message,ER);
}finally{
button.disabled=false;
}
}
async function handleFetch(btn){
var url=$('fetch-url').value.trim();
if(!url){toast('请输入微信文章链接',ER);return;}
btn.disabled=true;
try{var d=await postJSON('/api/action/fetch', {url: url, confirm: true});await queued(d.job_id);}
catch(err){toast('抓取失败：'+err.message,ER);}
finally{btn.disabled=false;}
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
toast('已刷新',OK);
}catch(err){
toast('刷新失败：'+err.message,ER);
}finally{
button.disabled=false;
}
}
var CP={items:[],cur:0};
var gSeq=0,GK={s:'sources',m:'material',b:'books',c:'compose',p:'publish',i:'insight'};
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
if(pre!=='@')[['sources','源中枢','settings'],['material','素材库','search'],['books','书籍','docs'],['design','视觉编辑','image'],['compose','创作工坊','edit'],['publish','发布中心','file'],['insight','洞察','star'],['settings','设置','settings']].forEach(function(n){if(hit('跳转：'+n[1]))items.push({g:'跳转',icon:n[2],t:'跳转：'+n[1],run:function(){cpClose();location.hash='#'+n[0];}});});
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
// P1-4 空库首落地（2026-11-25 R2 交互批）：无 hash 首载按库状态选落点——文章与
// 素材都空=全新流程，落地 #sources（流程起点：接源→攒素材→写成稿）；任一非空
// 维持 #publish（老用户零变化）。读取失败按「非空」保守处理（不因网络抖动改变
// 默认落点）；articles 结果回填 state 缓存（loadArticles 同口径，进发布中心零
// 重复请求——素材只探空不缓存，loadMaterials 的列表口径留给素材视图自己拉）。
async function bootLand(){
try{
var d=await getJSON(articlesPath());
state.articles=Array.isArray(d.articles)?d.articles:[];
state.articlesLoaded=true;
if(state.articles.length)return history.replaceState(null,'','#publish');
var md=await getJSON(matQS(1));
var mats=(md&&md.items)||[],total=(md&&md.total)||0;
return history.replaceState(null,'',(mats.length||total)?'#publish':'#sources');
}catch(err){return history.replaceState(null,'','#publish');}
}
function init(){
// 切换先置 data-theme 再渲染（不闪）——主题恢复必须先于任何绘制
var savedTheme=null;
try{savedTheme=localStorage.getItem('musespiral-theme');}catch(e){}
applyTheme(savedTheme||'auto');
try{if(localStorage.getItem('musespiral-rail')==='min')document.documentElement.setAttribute('data-rail','min');}catch(e){}
renderRoot();
loadMeta().then(renderRoot); // meta 到达后显示真实 root
bindCore();
if(!location.hash)bootLand().then(renderRoute); // P1-4：首载无 hash 走空库判路（见 bootLand），路由延后一拍
else renderRoute();
refreshJobs(); // R4：任务角标初始装载
probeHealth(); // 档A：静默徽章磁盘/凭证信号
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
if(CM==='video'&&(/^~\//.test(u)||/^\//.test(u)))return u;  // B3：本地路径形态走 register-local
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
await loadMaterials();renderCollRail();viewRepaint('material');
}
else if(CM==='video'){
var d=await postJSON('/api/materials/register',{url:u,title:$('clip-sub').value.trim(),note:$('clip-note').value.trim(),confirm:true});
closeDlg('clip-form');
	toast(d.dedup?'已登记过（幂等命中）':'视频已登记',d.dedup?WN:OK);
	await loadMaterials();renderCollRail();viewRepaint('material');
	}else if(CM==='crawl'){
	var dc=await postJSON('/api/ingest/crawl',{url:u,confirm:true});
	closeDlg('clip-form');
	await queued(dc.job_id);
	await loadMaterials();viewRepaint('sources');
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
	await loadMaterials();viewRepaint('sources');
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
loadMaterials().then(function(){renderCollRail();viewRepaint('material');});
}catch(e2){if(err)err.textContent=e2.message;btn.disabled=false;}
}
// 跨视图共享助手（原 bindEvents 内嵌，M3 提升为全局）：拖拽判定/上下文菜单/点击绑定
function dropHasFiles(e){
return Boolean(e.dataTransfer&&[].slice.call(e.dataTransfer.types||[]).indexOf('Files')>=0);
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
function on2(i,f){$(i).addEventListener('click',f);}
// ── 跨视图共享真身（2026-11-20 A 类专项，取代原 no-op 占位符块）──────
// 原 M3 占位符整族退役：无视图专属状态依赖的装载器/渲染工具真身归 core——
// 调用点横跨 core+多视图（sources 素材计数、compose 选题池、insight 创作节奏
// 等在视图未注入时被占位符静默吞掉，台账 A-1/A-3/A-4/A-5）。各函数体自原
// 视图块逐字迁移，行为零变化；视图专属 render*/bind* 仍归各 @view 块。
var DNAV=['sources','material','design','compose','publish','insight','settings']; // ⌘1-7 导航序由 core 持有（2026-11-19 修红：M3 后原定义随 design 块懒加载，未访 #design 前 DNAV undefined → 视图外 ⌘1-7 全失效）
function dkey(dt){return dt.getFullYear()+'-'+('0'+(dt.getMonth()+1)).slice(-2)+'-'+('0'+dt.getDate()).slice(-2);}
// M3 查询构造（F62/F63/F64 正交 AND 全参上移服务端）：q/集合走服务端，
// 全库检索不在 state.mats 截断集上做（正典 F64 交互流 1）
function matQS(limit){
var p=['limit='+limit];
if(state.msort==='score'||state.msort==='recent')p.push('sort='+state.msort);
if(state.msrc)p.push('source='+encodeURIComponent(state.msrc));
if(state.mtype)p.push('type='+encodeURIComponent(state.mtype));
if(state.mspark)p.push('sub_type='+encodeURIComponent(state.mspark)); // N-2：灵感 chip 读 sub_type 非 type（枚举不动裁决）
if(state.mconf)p.push('confidence='+state.mconf); // N-4：低置信筛选（服务端 triage.confidence<0.5）
if(state.mtag)p.push('tag='+encodeURIComponent(state.mtag));
if(state.mcoll)p.push('collection='+encodeURIComponent(state.mcoll));
if(state.mquery)p.push('q='+encodeURIComponent(state.mquery));
return '/api/materials?'+p.join('&');
}
async function loadMaterials(){
try{var d=await getJSON(matQS(state.mquery||state.mcoll?500:200));
state.mats=Array.isArray(d.items)?d.items:[];
state.mqTotal=(d&&d.total!=null)?d.total:state.mats.length;
var lc=$('mat-lowconf');if(lc)lc.classList.toggle('is-active',!!state.mconf);} // N-4 chip 激活态（material.js 贴 40KiB 锚，同步归 core——spark chip 判例）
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
return state.searchMode; // keyword | semantic
}
function looksNatural(q){
q=String(q||'').trim();
return /\s/.test(q)||q.length>=6; // 含空格或多字词描述视为自然语言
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
async function matSearch(q){
if(!q){state.mats=[];state.mqTotal=0;state.searchReady=null;viewRepaint('material');return;}
var mode=effectiveMode(q);
try{
var d=await getJSON('/api/materials/search?q='+encodeURIComponent(q)+'&mode='+mode+'&limit=100');
state.searchReady=(d&&typeof d.semantic_ready==='boolean')?d.semantic_ready:null;
// 降级：显式语义但 embedding 不可用→自动切关键词并重搜 + 提示（不打扰）
if(d&&d.ok===false&&mode==='semantic'&&state.searchReady===false){
state.searchMode='keyword';syncMatModes();
showMatHint('语义检索暂不可用（需本地 embedding 服务），已自动切换为关键词搜索');
return matSearchBy('keyword',q);
}
hideMatHint();applySearchResult(d.items);
}catch(err){state.mats=[];state.mqTotal=0;toast('搜索失败：'+err.message,ER);}
viewRepaint('material');
}
async function matSearchBy(mode,q){
try{var d=await getJSON('/api/materials/search?q='+encodeURIComponent(q)+'&mode='+mode+'&limit=100');
applySearchResult(d.items);}catch(err){state.mats=[];state.mqTotal=0;toast('搜索失败：'+err.message,ER);}
viewRepaint('material');
}
function syncMatModes(){
QA('[data-searchmode]').forEach(function(el){el.classList.toggle('is-active',el.getAttribute('data-searchmode')===(state.searchMode||'auto'));});
}
function showMatHint(msg){var h=$('mat-mode-hint');if(h){h.textContent=msg;h.hidden=false;}}
function hideMatHint(){var h=$('mat-mode-hint');if(h)h.hidden=true;}
function lineageHtml(m){
var refs=m.references||[];
if(!refs.length)return '<p class="action-hint">血统：原始素材（provenance 空）</p>';
return '<div class="lineage-chain"><span class="lineage-node self">'+I(MTYI[m.type]||'tag')+esc(m.id)+'</span>'+refs.map(function(r){
var nid=esc(r.from_id);
return '<span class="lineage-op">'+esc(r.op||'ref')+Z+(r.deleted?'<span class="badge fail" title="原料已删（墓碑），链接不跳转">素材已删</span>':'<a class="lineage-node" href="#material?m='+nid+'" title="跳到原料详情">'+nid+'</a>');
}).join('')+'</div>';
}
// 语义相关摘要（详情抽屉 top-5 已随 detail 载荷下发，点击跳详情）
function matRelatedHtml(related){
if(!Array.isArray(related)||!related.length)return '';
return '<div class="sim-related"><span class="action-title" style="font-size:var(--fs-caption)">语义相关</span>'+
related.map(function(r){return '<div class="sim-rel" data-mrelated="'+esc(r.id)+'"><span class="sim-rel-t">'+esc(r.title||r.id)+'</span>'+simPct(r.similarity)+'</div>';}).join('')+'</div>';
}
function fillMatType(){
var sel=$('mat-type');
sel.innerHTML='<option value="">全部类型</option>'+Object.keys(MTY).map(function(k){return '<option value="'+k+'"'+(state.mtype===k?' selected':'')+'>'+MTY[k]+'</option>';}).join('');
syncMatModes(); // FEAT-1：进视图时同步搜索模式激活态（降级切关键词后仍准确）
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
async function loadCompose(force){
if(state.cs&&!force)return;
try{var d=await getJSON('/api/compose');state.cs=Array.isArray(d.sessions)?d.sessions:[];}
catch(err){state.cs=[];toast('加载创作会话失败：'+err.message,ER);}
}
async function loadComposeDetail(slug,force){
if(!slug){state.csd=null;state.cslug='';state.cround=0;return;}
if(!force&&state.csd&&state.cslug===slug)return;
try{state.csd=await getJSON('/api/compose/session?slug='+encodeURIComponent(slug));state.cslug=slug;}
catch(err){state.csd=null;state.cslug='';toast('加载会话失败：'+err.message,ER);}
}
// C5：自 @view:compose 迁入的装载工具（load* 归 core；compose.js 贴 40KiB 锚）。两处显式 sort=score=C1 之前的「取分最高的 N 条」
function loadCmMine(){
var dirs=getJSON('/api/sources').then(function(ss){
return Promise.all((ss.list||ss.sources||ss.items||[]).filter(function(s){return s.enabled!==false&&(s.type==='dir'||s.type==='localbook');}).map(function(s){return getJSON('/api/materials?source='+encodeURIComponent(s.id)+'&limit=100&sort=score').catch(function(){return {items:[]};});})).then(function(ds){return ds.reduce(function(a,d){return a.concat((d&&d.items)||[]);},[]);});
}).catch(function(){return [];});
return Promise.all([getJSON('/api/materials?limit=200&sort=score'),dirs]).then(function(r){var seen={},rows=[];(r[0].items||[]).concat(r[1]).forEach(function(m){if(m&&m.id&&!seen[m.id]){seen[m.id]=1;rows.push(m);}});return rows;});
}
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
if(!b)return; // ARCH-1：article 未注入时面板 DOM 不在；重进 article 时 renderActions→pPaint 按 state.pipe 重绘，跳过不可观测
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
if(e.defaultPrevented)return; // F1：CM5 编辑器已消费的键（⌘K/⌘F…）不再触发全局快捷键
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
if(!$('kbd-modal').hidden){kbdClose();return;} // FEAT-5：速查弹层与其他浮层同层可关
var dEsc=DM_ESC.filter(function(d){var m=$(d);return m&&!m.hidden;});
if(dEsc.length){dEsc.forEach(closeDlg);return;} // UIX-3：登记制弹窗 Esc 兜底（纯 hidden 关闭族；有专属收尾的 im/design 不在此列）
if(!$('ctx').hidden){ctxHide();return;}
if(AB&&!AB.hidden)hideBubble(); // ARCH-1：article 未注入时 AB 为 null（注入前隐藏态语义等价——跳过）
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
if(e.key==='ArrowDown'||e.key==='ArrowUp'){
e.preventDefault();
if(CP.items.length){CP.cur=(CP.cur+(e.key==='ArrowDown'?1:-1)+CP.items.length)%CP.items.length;cpRender();}
}else if(e.key==='Enter'){
e.preventDefault();
if(CP.items[CP.cur]){var it=CP.items[CP.cur];cpClose();it.run();}
}else if(e.key==='Escape'){e.stopPropagation();cpClose();}
});
$('cp-list').addEventListener('click',function(e){
var row=e.target.closest('[data-cp]');
if(!row)return;
var it=CP.items[+row.getAttribute('data-cp')];
if(it){cpClose();it.run();}
});
$('jobs-btn').addEventListener('click',async function(){
var menu=JM;
menu.hidden=!menu.hidden;
if(!menu.hidden){await refreshJobs();jobsPollStop();jobsPoll=setInterval(refreshJobs,3000);}
else jobsPollStop();
});
JM.addEventListener('click',function(event){
var button=event.target.closest('[data-resend]');
if(button){handleResend(button.getAttribute('data-resend'));return;}
var view=event.target.closest('[data-view-job]');
if(view){var j=state.jobs.find(function(x){return x&&x.id===view.getAttribute('data-view-job');});if(j)viewJob(j);return;}
if(event.target.closest('#jobs-clear')){
state.jobs.forEach(function(j){if(j&&j.status==='done')jobsDismissed[j.id]=1;});
renderJobs();}
});
document.addEventListener('click',function(event){
if(!$('ctx').hidden)ctxHide();
if(!event.target.closest('#jobs-wrap')){JM.hidden=true;jobsPollStop();}
});
$('settings-btn').addEventListener('click',function(){location.hash='#settings';});
$('theme-toggle').addEventListener('click',cycleTheme);
// §2.3 徽标深链：未读→素材库未读档、待审→发布中心待审档、失败源→源中枢（源总表健康灯/
// 近 7 次失败列可见；sources 的 tab=health 暂无消费端——源总表无 health/subs Tab，记视图层待办）
function badgeGo(hash){
if(location.hash===hash){renderRoute();return;} // 同 hash 不触发 hashchange，手动重跑
location.hash=hash;
}
$('nav-badge-material').addEventListener('click',function(e){e.preventDefault();e.stopPropagation();badgeGo('#material?tab=unread');});
$('nav-badge-publish').addEventListener('click',function(e){e.preventDefault();e.stopPropagation();badgeGo('#publish?filter=pending');});
$('nav-badge-sources').addEventListener('click',function(e){e.preventDefault();e.stopPropagation();badgeGo('#sources');});
// UIX-3 键盘可达：rail 徽标是带点击行为的 span——补 tabindex/role=button + Enter/Space
// 激活（Tab 序不跳过深链入口；焦点环样式见 core.css .nav-badge:focus-visible）
QA('.nav-badge').forEach(function(b){
b.setAttribute('tabindex','0');b.setAttribute('role','button');
b.addEventListener('keydown',function(e){if(e.key==='Enter'||e.key===' '){e.preventDefault();b.click();}});
});
$('cp-btn').addEventListener('click',function(){$('cp').hidden?cpOpen():cpClose();});
$('rail-fold').addEventListener('click',function(){
var root=document.documentElement;
var fold=root.getAttribute('data-rail')==='min';
if(fold)root.removeAttribute('data-rail');else root.setAttribute('data-rail','min');
try{localStorage.setItem('musespiral-rail',fold?'max':'min');}catch(e){}
this.title=fold?'折叠导航轨':'展开导航轨';
this.setAttribute('aria-label',this.title);
});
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
function mountChrome(){
var nodes=document.querySelectorAll('[data-icon]');
for(var i=0;i<nodes.length;i++){nodes[i].innerHTML=icon(nodes[i].getAttribute('data-icon'));}
var addr=document.getElementById('server-addr');
if(addr){addr.textContent=location.host||'本地文件';}
}
mountChrome();
// ── 本地书展示工具（B1 2026-11-26，归 core：books 书架与 reader 本地书详情
// 两视图共消费——跨视图门 V1「无状态工具函数归 core」的判例）──────────────
function lbEncClass(charset){
// 编码徽章配色：UTF-8 竹绿 / GB 系琥珀 / Big5 青黛 / 其余灰——只是视觉分组，
// 徽章文字恒为探测出的真实 charset（不美化、不省略 gb18030 的族名）
var c=String(charset||'').toLowerCase();
if(!c)return '';
if(c.indexOf('utf')===0)return 'jade';
if(c.indexOf('gb')===0)return 'amber';
if(c.indexOf('big5')===0)return 'indigo';
return '';
}
function lbWan(chars){
// 字数「万」进位（中文书籍习惯）：≥1 万显示 X.X 万字，否则原数
var n=Number(chars)||0;
return n>=10000?(n/10000).toFixed(1)+' 万字':(n?n.toLocaleString()+' 字':'');
}
// 封面渐变色块（设计 §1.4「封面=自动生成文字封面」）：按 id 稳定取色——
// 同一本书每次打开同一配色（随机色会让书架每次刷新都换相貌，认不出书）
var LB_GRAD=['linear-gradient(135deg,#3b5bdb,#8b5cf6)','linear-gradient(135deg,#2f9e6e,#0d9488)','linear-gradient(135deg,#d97706,#c9452c)','linear-gradient(135deg,#c9452c,#e07a4f)','linear-gradient(135deg,#5b3bbd,#3b5bdb)'];
function lbCoverStyle(id){
var h=0,i;var s=String(id||'');
for(i=0;i<s.length;i++)h=(h*31+s.charCodeAt(i))%1000;
return LB_GRAD[h%LB_GRAD.length];
}

// @view:sources
// 源中枢（2026-11-24 重设计批）：把「源」讲成流水线输入端——位置条 + 源卡片
// （读什么→得什么 / 本机或外网）+ 还能接什么目录 + 统一搜索 + 阅读面板。
// 数据面零新增：/api/sources、/api/action/ingest、/api/sources/verify 全复用；
// 新增只用 W1 后端三件：/api/sources/probe（测试连接）、自动 id、/api/book/chapter。
var SRC_TYPES={
rss:{name:'RSS 订阅',icon:'radar',name2:'订阅地址',gets:'文章链接',net:true,mtype:'link',
hint:'填一个 RSS 或 Atom 地址，每次刷新取回新文章的链接。'},
radar_hub:{name:'雷达枢纽',icon:'radar',gets:'开源仓库信号',net:false,mtype:'radar_signal',
hint:'读你本机的雷达枢纽，按筛选条件把值得关注的仓库登记成素材。'},
kb:{name:'知识库',icon:'docs',gets:'文档条目',net:false,mtype:'text',
hint:'把知识库目录里的文档登记成素材。正文不复制，只记引用。'},
dir:{name:'本地目录',icon:'file',gets:'文档条目',net:false,mtype:'text',
hint:'扫一个本地文件夹里的 .md 文档，记成素材（只记路径，不复制正文）。'},
booksource:{name:'书源',icon:'file',gets:'可搜索的书',net:true,mtype:'text',
hint:'订阅书源包后，用书名搜索、挑章节，再选章入素材库。'},
web:{name:'网页',icon:'globe',gets:'网页正文',net:true,mtype:'text',
hint:'粘贴网址，读完再决定存不存。不点确认就不会入库。'}
};
var SRC_ADD_TYPES=['rss','radar_hub','kb','dir'];
var SRC_CATALOG=['web','booksource','rss','radar_hub','kb','dir'];
var SRC_FIELDS={
rss:[{k:'url',label:'订阅地址',req:true,ph:'博客的 feed 地址（https 开头）',help:'RSS 或 Atom 地址。博客页面上的「订阅」链接就是它。'}],
radar_hub:[{k:'base',label:'雷达服务地址',req:true,value:'http://127.0.0.1:8787',help:'只认本机地址（localhost 回环），不接受外网地址。'},
{k:'subs',label:'订阅筛选',ta:true,help:'每行一条筛选条件；留空就全部拉取。'}],
kb:[{k:'root',label:'知识库文件夹',req:true,ph:'/Users/你/Documents/notes',help:'填文件夹的完整路径。目录里的文档会登记成素材，正文不复制。'}],
dir:[{k:'path',label:'本地文件夹',req:true,ph:'/Users/你/Documents/写的东西',help:'填文件夹的完整路径。扫描其中的 .md 文档，只记路径不复制正文。'}]
};

function srcStatusText(s){
if(s.enabled===false)return '已停用 · 不参与刷新';
var h=(s.health||{}).status||'unknown';
return h==='ok'?'正常':h==='down'?'异常':'还没验证';
}
function srcScopeTag(t){
var c=SRC_TYPES[t]||{};return c.net?'<span class="tag accent">会访问外网</span>':'<span class="tag">只在本机</span>';
}
function srcGives(s){
var cfg=s.config||{},c=SRC_TYPES[s.type]||{};
if(s.type==='radar_hub'){var n=(s.subscriptions||[]).length;return n?n+' 条订阅筛选':'雷达服务';}
if(s.type==='kb'){var r=cfg.root?String(cfg.root).split('/').filter(Boolean).pop():null;return r?'文件夹 '+esc(r):'未配置目录';}
if(s.type==='dir'){var d=cfg.path?String(cfg.path).split('/').filter(Boolean).pop():null;return d?'文件夹 '+esc(d):'未配置目录';}
if(s.type==='rss'){try{if(cfg.url)return esc(new (URL)(cfg.url).host);}catch(e){}return '订阅地址';}
if(s.type==='internal'){return '文章目录';}
return esc(c.name||s.type);
}
function srcStatsChips(list){
var on=list.filter(function(s){return s.enabled!==false;});
var bad=on.filter(function(s){return (s.health||{}).status==='down';}).length;
var unk=on.filter(function(s){return ((s.health||{}).status||'unknown')==='unknown';}).length;
var mats=(state.mats||[]).length, unread=(state.mats||[]).filter(function(m){return !(m.triage||{}).read;}).length;
if(!list.length)return '';
var h='<span class="st-chip">'+on.length+'/'+list.length+' 个源在用</span>';
if(bad)h+='<button class="st-chip bad" data-srcscope="attention" aria-label="只看需要处理的源">'+bad+' 个需要处理'+I('arrow-right')+'</button>';
else if(unk)h+='<span class="st-chip warn"><span class="st-dot warn"></span>'+unk+' 个还没验证</span>';
else h+='<span class="st-chip"><span class="st-dot ok"></span>全部正常</span>';
h+='<span class="st-chip">素材库 <b>'+mats+'</b> 条</span>';
if(unread)h+='<a class="st-chip" href="#material?tab=unread">未读 <b>'+unread+'</b>'+I('arrow-right')+'</a>';
return h;
}
function srcCard(s){
var c=SRC_TYPES[s.type]||{name:s.type,icon:'settings',gets:'内容'},off=s.enabled===false;
var h=(s.health||{}).status||'unknown',down=!off&&h==='down';
var busy=state.srcBusy&&state.srcBusy[s.id];
var cfg=s.config||{},d=s._failLast||{};
var acts='';
if(off)acts='<button class="btn" data-srcenable="'+esc(s.id)+'">'+I('play')+'启用</button>';
else{
acts='<button class="btn" data-srcrefresh="'+esc(s.id)+'"'+(busy?' disabled':'')+'>'+'<span class="hx'+(busy?' spin':'')+'" data-icon="refresh"></span>'+(busy?'处理中':'刷新')+'</button>';
if(s.type==='booksource')acts+='<button class="btn" data-srcsearch="1">'+I('search')+'去搜索</button>';
else acts+='<button class="btn btn-ghost" data-srcmats="'+esc(s.id)+'"'+((s._count||0)?'':' disabled')+'>看素材'+I('arrow-right')+'</button>';
}
return '<article class="src-card'+(off?' is-off':'')+'" data-card="'+esc(s.id)+'">'+
'<div class="src-top"><span class="src-glyph">'+I(c.icon)+'</span><div class="src-id">'+
'<h3 class="src-name">'+esc(s.label||s.id)+'</h3>'+
'<p class="src-meta'+(down?' is-down':'')+'"><span class="st-dot '+(off?'':h)+'"></span><span>'+srcStatusText(s)+'</span><span>·</span><span>'+esc(c.name)+'</span>'+srcScopeTag(s.type)+'</p>'+
'</div><button class="btn btn-ghost btn-icon" data-srcmenu="'+esc(s.id)+'" aria-label="「'+esc(s.label||s.id)+'」的更多操作" aria-haspopup="menu">'+I('settings')+'</button></div>'+
'<p class="src-io"><span class="io-k">读</span><b>'+srcGives(s)+'</b>'+I('arrow-right')+'<span class="io-k">得</span><b>'+esc(c.gets||'')+'</b></p>'+
(down?'<p class="src-alert">'+I('warning')+' '+esc((s.health||{}).last_error||'连接失败，点「验证」看原因')+'</p>':'')+
'<dl class="src-stats-row"><div><dt>素材</dt><dd>'+(s._count||0)+'</dd></div>'+
((s._unread||0)?'<div><dt>未读</dt><dd><button data-srcunread="'+esc(s.id)+'" aria-label="查看未读素材 '+(s._unread)+' 条">'+(s._unread)+'</button></dd></div>':'')+
(s.type==='booksource'&&s._books?'<div><dt>书源</dt><dd>'+s._books+'</dd></div>':'')+
'<div><dt>'+((s.health||{}).last_refresh?'上次刷新':'上次正常')+'</dt><dd>'+esc((s.health||{}).last_refresh||(s.health||{}).last_ok||'从未')+'</dd></div></dl>'+
'<div class="src-acts">'+acts+'</div></article>';
}
function srcNotice(kind,icon,title,text,acts){
return '<div class="notice-card'+(kind?' is-'+kind:'')+'"><span class="n-ic">'+I(icon)+'</span><div class="n-body"><h3>'+title+'</h3><p>'+text+'</p>'+(acts?'<div class="n-act">'+acts+'</div>':'')+'</div></div>';
}
function srcCountsDecor(list){
var mats=state.mats||[],cnt={},unread={};
mats.forEach(function(m){var k=(m.origin||{}).source_id;if(!k)return;cnt[k]=(cnt[k]||0)+1;if(!(m.triage||{}).read)unread[k]=(unread[k]||0)+1;});
var sc=((state.settings||{}).sources||{}).counts||{};
list.forEach(function(s){s._count=cnt[s.id]||sc[s.id]||0;s._unread=unread[s.id]||0;});
}
function srcInScope(s){
if(state.srcscope==='local')return !(SRC_TYPES[s.type]||{}).net;
if(state.srcscope==='net')return !!(SRC_TYPES[s.type]||{}).net;
if(state.srcscope==='attention')return (s.health||{}).status==='down'||s.enabled===false;
return true;
}
function renderSources(){
var list=matSrcs();
srcCountsDecor(list);
$('src-stats').innerHTML=srcStatsChips(list);
// R2 三步走横幅：文章数为 0（且已确认读到位——loadArticles 失败时 articlesLoaded
// 留 false，横幅不亮，不为读取失败亮误导横幅）才显示；enter 强刷文章计数保证
// 写出第一篇稿后回源中枢横幅即灭。
var gd=$('src-guide');
if(gd)gd.hidden=!(state.articlesLoaded&&!(state.articles||[]).length);
$('sources-sub' in window?'':''); // no-op 保持老 id 兼容
var sub=$('src-mine-sub');
var shown=list.filter(srcInScope);
if(sub)sub.textContent=(list.length?list.length+' 个'+(state.srcscope!=='all'?'，当前显示 '+shown.length+' 个':''):'');
var f=$('src-filters');
if(list.length>6){
f.hidden=false;
f.innerHTML=[['all','全部'],['local','只在本机'],['net','会访问外网'],['attention','需要处理']].map(function(p){
return '<button class="chip'+(state.srcscope===p[0]?' is-active':'')+'" data-srcscope="'+p[0]+'" aria-pressed="'+(state.srcscope===p[0])+'">'+p[1]+'</button>';
}).join('');
}else{f.hidden=true;f.innerHTML='';}
var body=$('src-mine-body');
if(state.srcLoading){
body.innerHTML='<div class="src-grid" role="status" aria-label="正在读取源清单">'+[0,1,2].map(function(){return '<div class="src-card"><div class="skel skel-line w45"></div><div class="skel skel-line w90"></div><div class="skel skel-line w70"></div><div class="skel skel-line w45"></div></div>';}).join('')+'</div>';
}else if(!list.length&&(state.srcFail||state.setFail)){
// P0-3：读取失败≠还没接源——源清单读不出来时用户须看到「服务故障」而非「空库」
body.innerHTML=loadFailHTML('源清单',state.srcFail||state.setFail,'srcFailRetry');
}else if(!list.length){
body.innerHTML=srcNotice('empty','download','还没有接上任何源','源是内容的进水口。从下面挑一种，告诉它去哪里取内容，点「刷新」后素材就会出现在素材库。','<button class="btn btn-primary" data-srcadd="rss">'+I('plus')+'添加源</button>');
}else if(!shown.length){
body.innerHTML=srcNotice('','settings','这个范围内没有源','换一个范围看看。','<button class="btn" data-srcscope="all">看全部源</button>');
}else{
body.innerHTML='<div class="src-grid">'+shown.map(srcCard).join('')+'</div>';
}
renderSrcCatalogue();
updateNavBadge('nav-badge-sources',list.filter(function(s){return s.enabled!==false&&(s.health||{}).status==='down';}).length);
}
// P0-3：源清单读取失败的重试入口（重载 settings+sources 后重绘本视图两真身）
function srcFailRetry(){return refreshSrcData().then(function(){renderSources();renderSrcEngine();});}
function renderSrcCatalogue(){
var have={};matSrcs().forEach(function(s){have[s.type]=s;});
$('src-con-grid').innerHTML=SRC_CATALOG.map(function(t){
var c=SRC_TYPES[t],has=have[t],off=t==='dir'&&false;
var tag=off?'<span class="tag">暂不可用</span>':(has?'<span class="tag done">已接</span>':'');
var note=esc(c.hint),act='';
if(t==='web')act='<button class="btn btn-sm" data-srcwebread="1">'+I('file')+'读一篇</button>';
else if(t==='booksource')act=has?'<button class="btn btn-sm" data-srcsearch="1">'+I('search')+'去搜索</button><a class="btn btn-ghost btn-sm" href="#books?tab=subs">管理</a>':'<a class="btn btn-sm" href="#books?tab=subs">去订阅</a>';
else if(has)act='<button class="btn btn-ghost btn-sm" data-srcjump="'+esc(has.id)+'">查看</button>';
else act='<button class="btn btn-sm" data-srcadd="'+t+'">接上</button>';
return '<article class="con-tile"><div class="con-top"><span class="src-glyph">'+I(c.icon)+'</span><span class="con-name">'+esc(c.name)+'</span>'+tag+srcScopeTag(t)+'</div>'+
'<p class="con-io"><span>给「'+esc(c.name2||c.name)+'」</span>'+I('arrow-right')+'<span>得「'+esc(c.gets)+'」</span></p>'+
'<p class="con-note">'+note+'</p><div class="con-act">'+act+'</div></article>';
}).join('');
}
function renderSrcEngine(){
var el=$('src-engine-line');
if(!el)return;
// P1-3 搜索失败联动（2026-11-25 R2）：上次搜索的引擎侧失败优先显示——引擎灯
// 只反映 bookengine 在线与否，搜索 job 失败（超时/上游书源挂）须在此显形，
// 不让「引擎在线」绿灯掩盖「上次搜索失败」。清空搜索（state.srcResults=null）
// 或下次搜索成功即回落常态灯。素材腿失败（matsFail）属素材服务、已在结果区
// 显形（P0-2），不占引擎灯位。
var R=state.srcResults;
if(R&&(R.engineOff||R.booksFail)){
el.innerHTML='<span class="st-dot warn"></span><span>'+(R.engineOff?'上次搜索：bookengine 未启动，书籍腿不可用（素材/网页不受影响）':'上次书籍搜索失败：'+esc(R.booksFail))+'</span>'+(R.engineOff?'<button class="link" data-srcenginehelp="1" aria-expanded="false">启动方法</button><span id="src-eng-more" hidden>在终端执行 <code>~/GLMProjects/bookengine-jvm/scripts/ctl.sh start</code>，然后刷新本页。</span>':'<button class="btn btn-sm" data-srcretry="1" style="margin-left:8px">重试搜索</button>');
return;
}
var eng=(state.settings||{}).booksource_engine||{};
try{
getJSON('/api/booksource/engine').then(function(d){
if(d&&d.ok){el.innerHTML='<span class="st-dot '+(d.mock?'warn':'ok')+'"></span><span>'+(d.mock?'书籍搜索处于体验模式：用假数据跑通全流程（musespiral bookengine demo off 关闭）':'书籍搜索由 bookengine 提供 · '+esc(d.version||'引擎')+' · '+((d.sources_loaded||0).toLocaleString())+' 个书源可搜')+'</span>';}
else{el.innerHTML='<span class="st-dot warn"></span><span>书籍搜索暂不可用：bookengine 未启动。素材和网页搜索不受影响。</span><button class="link" data-srcenginehelp="1" aria-expanded="false">启动方法</button><span id="src-eng-more" hidden>在终端执行 <code>~/GLMProjects/bookengine-jvm/scripts/ctl.sh start</code>，然后刷新本页。</span>';}
}).catch(function(){el.innerHTML='<span class="st-dot warn"></span><span>引擎状态读取失败，书籍搜索可能不可用。</span>';});
}catch(e){}
}

// —— 源操作 ——
async function srcCustomToggle(id,en){
try{await postJSON('/api/sources/enabled',{id:id,enabled:en,confirm:true});await refreshSrcData();if(!$('view-sources').hidden)viewRepaint('sources');toast(en?'源已启用（进采集循环）':'源已停用（不进采集循环，素材保留）',OK);}
catch(err){toast('启停失败：'+err.message,ER);}
}
async function srcCustomVerify(id){
try{var d=await postJSON('/api/sources/verify',{id:id,confirm:true});var st=(d.health&&d.health.status)==='ok';
await refreshSrcData();if(!$('view-sources').hidden)viewRepaint('sources');
toast('「'+id+'」探测：'+(st?'正常':'down/未配置（灰灯非失败）'),st?OK:WN);}
catch(err){toast('验证失败：'+err.message,ER);}
}
async function srcCustomVerifyAll(){
var list=matSrcs(),okc=0;
for(var i=0;i<list.length;i++){
try{var d=await postJSON('/api/sources/verify',{id:list[i].id,confirm:true});if((d.health&&d.health.status)==='ok')okc++;}
catch(err){}
}
await refreshSrcData();if(!$('view-sources').hidden)viewRepaint('sources');
toast('全部源探测完成：'+okc+'/'+list.length+' 正常（结果见状态灯）',OK);
}

// —— 添加源（左选类型 → 右填一件事 → 测试连接 → 接上）——
function srcAddOpen(type){
state.srcAddType=(type&&SRC_FIELDS[type])?type:'rss';
state.srcAddTest=null;
renderSrcAdd();
openDlg('src-form','#sf-fields .input');
}
function renderSrcAdd(){
var t=state.srcAddType;
$('sf-types').innerHTML=SRC_ADD_TYPES.map(function(k){
var c=SRC_TYPES[k],has=matSrcs().some(function(s){return s.type===k;});
return '<button type="button" class="sf-type" role="radio" data-srcpick="'+k+'" aria-checked="'+(t===k)+'">'+
'<span class="src-glyph">'+I(c.icon)+'</span><span><span class="t">'+esc(c.name)+(has?' · 已接':'')+'</span><span class="d">得「'+esc(c.gets)+'」</span></span></button>';
}).join('');
$('sf-fields').innerHTML='<div class="sf-field"><label for="sf-label">起个名字（可不填）</label><input class="input" id="sf-label" placeholder="'+esc(SRC_TYPES[t].name)+'" autocomplete="off"><p class="help">留空就叫「'+esc(SRC_TYPES[t].name)+'」，源 id 会自动生成。</p></div>'+
(SRC_FIELDS[t]||[]).map(function(x){
return '<div class="sf-field"><label for="sf-'+x.k+'">'+x.label+(x.req?' <span class="req" aria-hidden="true">*</span>':'')+'</label>'+
(x.ta?'<textarea class="input" id="sf-'+x.k+'" rows="3"></textarea>':'<input class="input" id="sf-'+x.k+'" value="'+esc(x.value||'')+'" placeholder="'+esc(x.ph||'')+'" autocomplete="off">')+
'<p class="help">'+x.help+'</p><p class="err" id="sf-'+x.k+'-err" aria-live="polite"></p></div>';
}).join('');
$('sf-test').innerHTML='';
$('sf-fields').querySelectorAll('.input').forEach(function(inp){inp.addEventListener('blur',function(){srcAddValidate(inp);});});
}
function srcFieldDef(id){
var k=id.slice(3).replace(/-err$/,'');
return (SRC_FIELDS[state.srcAddType]||[]).find(function(x){return x.k===k;});
}
function srcAddValidate(inp){
var d=srcFieldDef(inp.id);if(!d)return true;
var v=inp.value.trim(),err=$('sf-'+d.k+'-err'),msg='';
if(d.req&&!v)msg='这一项要填。';
else if(v&&d.k==='url'&&!/^https?:\/\/[^\s]+\.[^\s]+/.test(v))msg='请填完整网址，以 http 或 https 开头。';
else if(v&&d.k==='base'&&!/^https?:\/\/127\.0\.0\.1(:\d+)?/.test(v))msg='只认本机地址：应以 http 冒双斜杠 127.0.0.1 开头。';
else if(v&&(d.k==='root'||d.k==='path')&&v[0]!=='/')msg='请填以 / 开头的完整路径。';
if(msg)inp.setAttribute('aria-invalid','true');else inp.removeAttribute('aria-invalid');
if(err)err.textContent=msg;
return !msg;
}
function srcAddValidateAll(){
var first=null;
$('sf-fields').querySelectorAll('.input').forEach(function(inp){if(!srcAddValidate(inp)&&!first)first=inp;});
if(first)first.focus();
return !first;
}
function srcAddConfig(){
var t=state.srcAddType,val=function(k){var el=$('sf-'+k);return el?el.value.trim():'';};
if(t==='rss')return {url:val('url')};
if(t==='radar_hub')return {base:val('base')};
if(t==='kb')return {root:val('root')};
if(t==='dir')return {path:val('path')};
return {};
}
async function srcAddTest(){
if(!srcAddValidateAll()){$('sf-test').innerHTML='';return;}
$('sf-test').innerHTML='<p class="sf-test-result">'+I('clock')+'<span>正在探测…</span></p>';
try{
var d=await postJSON('/api/sources/probe',{type:state.srcAddType,config:srcAddConfig(),confirm:true});
var ok=d.state==='ok';
$('sf-test').innerHTML='<p class="sf-test-result '+(ok?'ok':'bad')+'" role="status">'+I(ok?'check':'warning')+'<span>'+esc(d.detail||'')+'</span></p>';
}catch(err){$('sf-test').innerHTML='<p class="sf-test-result bad" role="status">'+I('warning')+'<span>探测失败：'+esc(err.message)+'</span></p>';}
}
async function srcAddSubmit(){
if(!srcAddValidateAll()){toast('先补全标了 * 的必填项。',ER);return;}
var t=state.srcAddType,c=SRC_TYPES[t],cfg=srcAddConfig();
var label=$('sf-label').value.trim()||c.name;
var subs=t==='radar_hub'?($('sf-subs')&&$('sf-subs').value||'').split('\n').map(function(s){return s.trim();}).filter(Boolean):[];
try{
var d=await postJSON('/api/sources',{type:t,label:label,config:cfg,subscriptions:subs,enabled:true,confirm:true});
closeDlg('src-form');
state.srcscope='all';
await refreshSrcData();if(!$('view-sources').hidden)viewRepaint('sources');renderCollRail();
var newId=(d&&d.source&&d.source.id)||(d&&d.id)||'';
toast('已接上「'+label+'」'+(newId?'（id '+newId+'）':'')+'。点「刷新」开始取内容。',OK);
}catch(err){toast('接入失败：'+err.message,ER);}
}

// —— 源设置（抽屉：读什么/得什么/边界/AI 加工）——
function srcById(id){return matSrcs().filter(function(s){return s.id===id;})[0]||null;}
function srcDrawerOpen(id){
var s=srcById(id);if(!s)return;
var cfg=s.config||{},h=s.health||{},c=SRC_TYPES[s.type]||{},one=function(k,label,val,help){
return '<div class="sf-field"><label for="sd-'+k+'">'+label+'</label><input class="input" id="sd-'+k+'" value="'+esc(val||'')+'"><p class="help">'+help+'</p></div>';
};
var readFields='';
if(s.type==='radar_hub')readFields=one('base','雷达服务地址',cfg.base,'只认本机地址（127.0.0.1）。')+
'<div class="sf-field"><label for="sd-subs">订阅筛选</label><textarea class="input" id="sd-subs" rows="2">'+esc((s.subscriptions||[]).join('\n'))+'</textarea><p class="help">每行一条；留空就全部拉取。</p></div>';
else if(s.type==='kb')readFields=one('root','知识库文件夹',cfg.root,'目录里的文档会登记成素材；正文不复制，只记引用。');
else if(s.type==='dir')readFields=one('path','本地文件夹',cfg.path,'扫描其中的 .md 文档；只记路径，不复制正文。');
else if(s.type==='rss')readFields=one('url','订阅地址',cfg.url,'RSS 或 Atom 地址。');
else if(s.type==='booksource')readFields='<p class="action-hint">订阅在「书籍 → 订阅管理」里增删。</p>';
else readFields='<p class="action-hint">这个源不需要配置。</p>';
$('src-drawer-title').textContent=s.label||s.id;
$('src-drawer-body').innerHTML=
'<dl class="kv"><dt>类型</dt><dd>'+esc(c.name||s.type)+'</dd><dt>状态</dt><dd>'+esc(srcStatusText(s))+'</dd><dt>边界</dt><dd>'+(c.net?'会访问外网（只在你点刷新或搜索时请求）':'只读本机内容，不出网')+'</dd></dl>'+
'<div class="action-title" style="font-size:13px;margin-top:12px">读什么</div>'+readFields+
'<div class="action-title" style="font-size:13px;margin-top:12px">得什么</div><p class="action-hint">'+esc(c.gets||'')+(c.mtype?'（素材类型 '+esc(c.mtype)+'）':'')+'</p>'+
(s.type==='booksource'||s.type==='web'?'':'<div class="action-title" style="font-size:13px;margin-top:12px">AI 加工</div><button class="btn" data-srcai="'+esc(s.id)+'">源级 AI 配置（只影响该源素材）</button>')+
'<div class="action-row" style="margin-top:14px"><button class="btn" data-srcverifyin="'+esc(s.id)+'">验证</button><button class="btn" data-srcenable="'+esc(s.id)+'">'+(s.enabled===false?'启用':'停用')+'</button><button class="btn btn-primary" data-srcsave="'+esc(s.id)+'">保存配置</button></div>';
$('src-drawer').hidden=false;
}
async function srcDrawerSave(id){
var s=srcById(id);if(!s){toast('源已失效',ER);return;}
var cfg=Object.assign({},s.config||{}),g=function(k){var el=$('sd-'+k);return el?el.value.trim():null;};
if(g('base')!==null)cfg.base=g('base');
if(g('root')!==null)cfg.root=g('root');
if(g('path')!==null)cfg.path=g('path');
if(g('url')!==null)cfg.url=g('url');
var subs=g('subs')!==null?g('subs').split('\n').map(function(x){return x.trim();}).filter(Boolean):(s.subscriptions||[]);
try{await postJSON('/api/sources',{id:s.id,type:s.type,label:s.label,config:cfg,enabled:s.enabled!==false,subscriptions:subs,ai_config:s.ai_config||{},confirm:true});
await refreshSrcData();if(!$('view-sources').hidden)viewRepaint('sources');toast('已保存「'+(s.label||s.id)+'」的配置',OK);}
catch(err){toast('保存失败：'+err.message,ER);}
}
// 源级 AI 配置（复用原 srcAiOpen/srcAiSave 的弹窗）
function srcAiOpen(id){
var s=srcById(id);if(!s)return;
var cfg=s.ai_config||{};
var ap=(((state.settings||{}).ai||{}).profiles||{}).profiles||{};
$('sac-sub').textContent='源 '+(s.label||s.id)+' · '+esc(s.id);
$('sac-profile').innerHTML='<option value="">（全局路由）</option>'+Object.keys(ap).map(function(n){return '<option'+(n===cfg.profile?' selected':'')+'>'+esc(n)+'</option>';}).join('');
$('sac-model').value=cfg.model||'';
$('sac-temp').value=(cfg.temperature==null?'':cfg.temperature);
$('sac-prompt').value=cfg.prompt_override||'';
$('src-aicfg').setAttribute('data-id',id);
openDlg('src-aicfg','#sac-profile');
}
async function srcAiSave(){
var id=$('src-aicfg').getAttribute('data-id'),s=srcById(id);if(!s){toast('源已失效',ER);return;}
var cfg={},p=$('sac-profile').value,m=$('sac-model').value.trim(),t=$('sac-temp').value.trim(),po=$('sac-prompt').value;
if(p)cfg.profile=p;if(m)cfg.model=m;
if(t!==''){var tv=Number(t);if(!isFinite(tv)||tv<0||tv>2){toast('temperature 必须是 0-2 之间',ER);return;}cfg.temperature=tv;}
if(po.trim())cfg.prompt_override=po;
try{await postJSON('/api/sources',{id:s.id,type:s.type,label:s.label,config:s.config,enabled:s.enabled!==false,subscriptions:s.subscriptions||[],ai_config:cfg,confirm:true});
toast('「'+id+'」AI 配置已保存（只影响该源素材加工）',OK);closeDlg('src-aicfg');await refreshSrcData();if(!$('view-sources').hidden)viewRepaint('sources');}
catch(err){toast('保存失败：'+err.message,ER);}
}

// —— 统一搜索（书籍 + 素材 + 网址）——
function srcIsUrl(q){return /^(https?:\/\/)?([\w-]+\.)+[a-z]{2,}(:\d+)?([/?#]\S*)?$/i.test(q);}
function srcIsSymbolOnly(q){return /^[\s\p{P}\p{S}]+$/u.test(q);}
// P1-2 搜索等待反馈（2026-11-25 R2）：书籍搜索是异步 job（数秒级），骨架屏无声
// 会让用户以为死了——加「已等待 Ns」计时文案，每 5s 更新；srcSearchRender 双分支
// 收口（loading 起表 / 非 loading 停表 / 清空停表）——所有状态变化都过本渲染器，
// 零漏停；srcDoSearch 起跑重置计时起点（防抖期不算搜索时长）。
var srcWaitTimer=null,srcWaitT0=0;
function srcWaitStop(){if(srcWaitTimer){clearInterval(srcWaitTimer);srcWaitTimer=null;}}
function srcWaitTick(){var w=$('src-wait');if(w)w.textContent='已等待 '+Math.max(0,Math.round((Date.now()-srcWaitT0)/1000))+'s';}
function srcWaitStart(){if(!srcWaitTimer){srcWaitT0=Date.now();srcWaitTimer=setInterval(srcWaitTick,5000);}}
// 去重分页批（2026-11-25）：跨源同名同作者归并（后端 dedupe_search_items）后，
// 一本书一张卡 + 「N 个源可供」展开变体——替代早期按源名分组的渲染（17 源各出
// 一卡的噪声）。分批显示：每批 SRC_PAGE_SIZE 本，「显示更多」翻页（不重绘全量）。
var SRC_PAGE_SIZE=30;
function srcBookCard(b,idx,expanded){
var sc=b.sourceCount||((b.variants&&b.variants.length)||1);
var cover='<span class="rg-cover" style="background:var(--indigo)">'+esc((b.name||'?').slice(0,2))+'</span>';
var body='<span class="rg-body"><span class="rg-title">'+esc(b.name||'(无题)')+'</span><span class="rg-meta">'+esc([b.author,b.wordCount,b.lastChapter].filter(Boolean).join(' · '))+'</span></span>';
var h='<div class="src-book">';
h+='<button class="rg-row" data-srcbook="'+idx+'">'+cover+body+'<span class="rg-go">阅读'+I('arrow-right')+'</span></button>';
if(sc>1){
h+='<button class="src-vars-btn" data-srcvars="'+idx+'" aria-expanded="'+(expanded?'true':'false')+'">'+I('globe')+sc+' 个源可供'+I('arrow-right')+'</button>';
if(expanded){
h+='<div class="src-vars">'+(b.variants||[]).map(function(v,vi){
return '<button class="src-var-row" data-srcvar="'+idx+':'+vi+'"><span class="src-var-name">'+esc(v.originName||v.origin||'源')+'</span><span class="rg-go">阅读'+I('arrow-right')+'</span></button>';
}).join('')+'</div>';
}
}
return h+'</div>';
}
function srcRenderBooks(books,shown,expanded){
var list=books||[];
var n=Math.min(shown,list.length);
var h='<div>'+list.slice(0,n).map(function(b,i){return srcBookCard(b,i,!!(expanded&&expanded[i]));}).join('')+'</div>';
if(list.length>n){
h+='<div class="src-more"><button class="btn" data-srcmore="1">显示更多（还有 '+(list.length-n)+' 本）</button></div>';
}
return h;
}
function srcSearchRender(){
var q=state.srcQ.trim(),box=$('src-results');
if(!q){srcWaitStop();box.hidden=true;$('src-overview').hidden=false;$('src-q-clear').hidden=true;$('src-q-kbd').textContent='/';renderSrcEngine();return;} // 清空即回落引擎常态灯（P1-3 联动的另一半）
box.hidden=false;$('src-overview').hidden=true;$('src-q-clear').hidden=false;$('src-q-kbd').textContent='Esc';
var R=state.srcResults,loading=state.srcSearching;
var head='<div class="results-head"><h2>“'+esc(q)+'”</h2>'+(R&&!loading?'<span class="results-sum">'+[R.url?'网页 1':'',R.books?'书籍 '+R.books.length:'',R.mats?'素材 '+R.mats.length:''].filter(Boolean).join(' · ')+'</span>':'')+
'<button class="btn btn-ghost btn-sm" data-srcclear="1">'+I('close')+'返回源总览</button></div>';
if(!R||(loading&&!R.searching)){srcWaitStart();box.innerHTML=head+'<div role="status" aria-label="正在搜索"><p class="muted" id="src-wait" style="font-size:12px;margin:0 0 10px">已等待 0s</p>'+[0,1,2].map(function(){return '<div class="skel skel-line w90" style="margin-bottom:12px"></div>';}).join('')+'</div>';return;}
srcWaitStop(); // 渐进态自带进度行（源计数+已找到 N 本），外部计时停
if(srcIsSymbolOnly(q)){box.innerHTML=head+srcNotice('','search','这个关键词没法搜','「'+esc(q)+'」里只有符号。试试书名、作者名，或直接粘贴网址。','');return;}
var h=head;
if(R.url){h+='<section class="rgroup"><h3 class="rg-h">'+I('globe')+'网页 <span class="cnt">1</span><span class="rg-src">读完再决定存不存</span></h3><button class="rg-row" data-srcweb="'+esc(R.url)+'">'+
'<span class="rg-glyph">'+I('globe')+'</span><span class="rg-body"><span class="rg-title">'+esc(R.urlHost)+'</span><span class="rg-meta">'+esc(R.urlPath)+'</span></span><span class="rg-go">打开阅读'+I('arrow-right')+'</span></button></section>';}
var shownN=R.books?Math.min(state.srcShown||SRC_PAGE_SIZE,R.books.length):0;
// 计数三态诚实：失败=✕ / 有去重数=「去重 N · 命中 M」（M>N 才带命中）/ 未知=条数
var cntTxt=R.booksFail?'✕':(R.unique!=null?('去重 '+R.unique+(R.total!=null&&R.total>R.unique?' · 命中 '+R.total:'')):(R.books?R.books.length:0));
h+='<section class="rgroup"><h3 class="rg-h">'+I('file')+'书籍 <span class="cnt">'+cntTxt+'</span><span class="rg-src">'+(R.engineOff?'bookengine 未启动':'bookengine · 引擎在线')+(R.books&&R.books.length>shownN?' · 已显示 '+shownN:'')+'</span></h3>';
// 渐进进行态：进度行（已返回 N 源 · 已找到 M 本 · 模式 · 停止）——阅读 app 式
// 「看着一个个源把结果送回来」，45s 引擎 deadline 兜底不必等全量。
if(R.searching){
var total=R.srcsTotal||2554,pct=Math.min(96,Math.round((R.searched||0)/total*100));
h+='<div class="src-prog"><div class="src-prog-line"><span><span class="st-dot ok src-pulse"></span>正在搜索 · <b>'+(R.searched||0)+'</b> / '+total.toLocaleString()+' 个源已返回</span><span>已找到 <b>'+(R.books?R.books.length:0)+'</b> 本</span></div>'+
'<div class="src-prog-bar"><i style="width:'+pct+'%"></i></div>'+
'<div class="src-prog-foot"><span class="muted">'+(R.mode==='serial'?'串行观察模式 · 逐源慢搜':'并行模式 · 45 秒后带回已收集的部分结果')+'</span><button class="btn btn-sm" data-srcstop="1">停止搜索</button></div></div>';
}
if(R.booksFail){h+='<p class="rg-note is-warn">'+I('warning')+'<span>引擎读取失败：'+esc(R.booksFail)+'。这不是「没有找到」——引擎侧出了问题，重试一次或稍后再试。</span></p><div style="padding:6px 8px 4px"><button class="btn btn-sm" data-srcretry="1">'+I('refresh')+'重试搜索</button></div>';}
else if(R.engineOff){h+='<p class="rg-note is-warn">'+I('warning')+'<span>书籍搜索暂不可用：bookengine 未启动。上面的素材和网页结果不受影响。</span></p>';}
else if(!R.books||!R.books.length){h+='<p class="rg-note"><span class="st-dot"></span><span>'+(R.stopped?'已停止搜索，尚无源返回结果。':'书籍里没找到「'+esc(q)+'」。试试更短的书名，或只输作者名。')+'</span></p>';}
else{h+=srcRenderBooks(R.books,state.srcShown||SRC_PAGE_SIZE,state.srcExpanded)+(R.stopped?'<p class="rg-note"><span class="st-dot warn"></span><span>已停止——上面是停止前已收集的部分。</span></p>':'');}
h+='</section>';
h+='<section class="rgroup"><h3 class="rg-h">'+I('docs')+'素材 <span class="cnt">'+(R.matsFail?'✕':(R.mats?R.mats.length:0))+'</span><span class="rg-src">来自素材库</span></h3>';
if(R.matsFail)h+='<p class="rg-note is-warn">'+I('warning')+'<span>素材库读取失败：'+esc(R.matsFail)+'。这不是「没有匹配」——素材服务没响应。</span></p><div style="padding:6px 8px 4px"><button class="btn btn-sm" data-srcretry="1">'+I('refresh')+'重试搜索</button></div>';
else if(!R.mats||!R.mats.length)h+='<p class="rg-note"><span class="st-dot"></span><span>素材里没有匹配「'+esc(q)+'」的内容。</span></p>';
else h+='<div>'+R.mats.map(function(m,idx){return '<a class="rg-row" href="#material"><span class="rg-glyph">'+I('file')+'</span><span class="rg-body"><span class="rg-title">'+esc(m.title||'(无题)')+'</span><span class="rg-meta">'+esc(((m.origin||{}).source_id||'')+' · '+(m.fetched_at||'').slice(0,10))+'</span></span><span class="rg-go">查看</span></a>';}).join('')+'</div>';
h+='</section>';
box.innerHTML=h;
}
async function srcDoSearch(){
var q=state.srcQ.trim();if(!q)return;
var tok=++state.srcTok;
state.srcStop=false;
state.srcSearching=true;srcSearchRender();
srcWaitT0=Date.now(); // P1-2：起跑重置计时（防抖 380ms 不计入搜索时长）
state.srcShown=SRC_PAGE_SIZE;state.srcExpanded={};
var R={url:null,urlHost:'',urlPath:'',books:[],mats:[],engineOff:false,booksFail:'',matsFail:'',searching:false,searched:0,srcsTotal:0,mode:state.srcMode||'parallel',stopped:false,total:null,unique:null};
if(srcIsUrl(q)){
var full=/^https?:\/\//i.test(q)?q:('https'+':'+'//'+q);
try{var u=new (URL)(full);R.url=full;R.urlHost=u.host;R.urlPath=u.pathname+u.search;}catch(e){}
}
// 素材搜索（同步）——P0-2（审查 §3 2026-11-25）：失败不再静默吞成「素材 0」，
// matsFail 与「素材里没有匹配」在渲染层严格分开
try{var md=await getJSON('/api/materials?q='+encodeURIComponent(q)+'&limit=20');R.mats=(md.list||[]).slice(0,20);}
catch(err){R.matsFail=err.message||'服务未响应';}
// 书籍搜索（异步 job · 渐进轮询——阅读 app 式「源逐个返回」，partial result
// 在 running 期间逐批写回，见 run_search_stream；停止=前端旗标，引擎 45s 自然收）
if(!R.url&&!srcIsSymbolOnly(q)){
try{
var eng=await getJSON('/api/booksource/engine');
if(!(eng&&eng.ok)){R.engineOff=true;} // mock 体验模式可用——与真引擎同走搜索链
else{
R.srcsTotal=eng.sources_loaded||2554;
var sub=await postJSON('/api/book/search',{key:q,mode:R.mode,confirm:true});
R.searching=true;state.srcResults=R;srcSearchRender(); // 立即进入渐进态（进度行可见）
while(tok===state.srcTok){
var job=await getJSON(`/api/jobs/${sub.job_id}`);
if(tok!==state.srcTok)return;
var r=(job&&job.result)||{};
if(r&&r.items){R.books=r.items;R.searched=r.searched||R.searched;R.total=r.total;R.unique=r.unique;}
if(job&&job.status==='running'){
state.srcResults=R;srcSearchRender();
if(state.srcStop){R.stopped=true;R.searching=false;break;}
await new Promise(function(res){setTimeout(res,800);});
continue;
}
R.searching=false;
// P0-2：job failed 必须显形（对齐 books 视图 bkSearch 的失败样板）
if(job&&job.status==='failed')R.booksFail=(job.error||'引擎读取失败');
break;
}
if(state.srcStop){R.stopped=true;R.searching=false;state.srcStop=false;}
}
}catch(err){R.booksFail=err.message||'引擎读取失败';R.searching=false;}
}
if(tok!==state.srcTok)return;
state.srcResults=R;state.srcSearching=false;srcSearchRender();
renderSrcEngine(); // P1-3：搜索成败联动引擎灯（失败态优先显示，见 renderSrcEngine 首分支）
}

// —— 阅读面板（W3 落地；此处先留占位调用，避免未定义）——
async function srcOpenReaderWeb(url){
try{await ensureView('reader');VAPI.reader.openWeb(url);}catch(err){toast('阅读面板装载失败：'+err.message,ER);}
}
async function srcOpenReaderBook(idx){
var b=state.srcResults&&state.srcResults.books&&state.srcResults.books[idx];
if(!b){toast('书籍结果已失效，请重新搜索',ER);return;}
try{await ensureView('reader');VAPI.reader.openBook(b);}catch(err){toast('阅读面板装载失败：'+err.message,ER);}
}

// 变体源阅读：复用组元数据（名称/作者）+ 覆盖 source/bookUrl 三件套（详情与
// 取章都按所选源走——本地学习可见不同源规则差异）
async function srcOpenReaderVariant(gi,vi){
var g=state.srcResults&&state.srcResults.books&&state.srcResults.books[gi];
var v=g&&g.variants&&g.variants[vi];
if(!g||!v){toast('书源变体已失效，请重新展开',ER);return;}
var b=Object.assign({},g,{origin:v.origin,originName:v.originName,bookUrl:v.bookUrl});
delete b.variants;
try{await ensureView('reader');VAPI.reader.openBook(b);}catch(err){toast('阅读面板装载失败：'+err.message,ER);}
}

// 路由入口
VAPI.sources={enter:async function(route){
var sp=route.params.get('src');
if(sp!=null)state.ssrc=sp;
// loadArticles(true) 强刷：三步走横幅的渲染条件=当前文章数（缓存会是空库首载
// 时的旧值——写出第一篇稿后回源中枢须见到横幅熄灭）；失败时 articlesLoaded
// 留 false，横幅不亮（见 renderSources gd 分支）。
await Promise.all([refreshSrcData(),loadMaterials(),refreshJobs(),loadArticles(true)]);
renderSources();renderSrcEngine();
},repaint:async function(){await loadMaterials();renderSources();}};
function bindSources(){
if(!state.srcInit){
state.srcscope='all';state.srcQ='';state.srcResults=null;state.srcSearching=false;state.srcTok=0;state.srcBusy={};state.srcLoading=false;
state.srcInit=true;
}
var body=$('src-mine-body');
body.addEventListener('click',function(e){
// data-srcadd：JS 内联空态（srcNotice 的 empty 态）与目录瓦片的「接上」同走此委托
// ——R2 清理判例：空态按钮原只渲染无消费（绑定在 #src-con-grid），静态 #src-empty
// 退役后此为空态 CTA 唯一通路。
var add=e.target.closest('[data-srcadd]');if(add){srcAddOpen(add.getAttribute('data-srcadd'));return;}
var v=e.target.closest('[data-srcverify]');if(v){srcCustomVerify(v.getAttribute('data-srcverify'));return;}
var r=e.target.closest('[data-srcrefresh]');if(r){matIngest(r.getAttribute('data-srcrefresh'));return;}
var en=e.target.closest('[data-srcenable]');if(en){var s=srcById(en.getAttribute('data-srcenable'));srcCustomToggle(en.getAttribute('data-srcenable'),!(s&&s.enabled!==false));return;}
var mn=e.target.closest('[data-srcmenu]');if(mn){srcDrawerOpen(mn.getAttribute('data-srcmenu'));return;}
var mt=e.target.closest('[data-srcmats]');if(mt){state.msrc=mt.getAttribute('data-srcmats');state.mtab='all';location.hash='#material?src='+encodeURIComponent(state.msrc);return;}
var ur=e.target.closest('[data-srcunread]');if(ur){state.msrc=ur.getAttribute('data-srcunread');state.mtab='unread';location.hash='#material?src='+encodeURIComponent(state.msrc)+'&tab=unread';return;}
var card=e.target.closest('[data-card]');if(card&&!e.target.closest('button,a')){srcDrawerOpen(card.getAttribute('data-card'));return;}
});
body.addEventListener('change',function(e){
var t=e.target;if(t&&t.getAttribute&&t.getAttribute('data-srcen'))srcCustomToggle(t.getAttribute('data-srcen'),t.checked);
});
$('src-cat-grid' in window?'src-con-grid':'src-con-grid').addEventListener('click',function(e){
var add=e.target.closest('[data-srcadd]');if(add){srcAddOpen(add.getAttribute('data-srcadd'));return;}
var jump=e.target.closest('[data-srcjump]');if(jump){srcDrawerOpen(jump.getAttribute('data-srcjump'));return;}
var srch=e.target.closest('[data-srcsearch]');if(srch){$('src-q').focus();return;}
var web=e.target.closest('[data-srcwebread]');if(web){srcOpenReaderWeb('http'+'s:'+'//'+'example.org/notes/rule-engine');return;}
});
$('src-filters').addEventListener('click',function(e){
var c=e.target.closest('[data-srcscope]');if(!c)return;state.srcscope=c.getAttribute('data-srcscope');renderSources();
});
// P1-3 配套：引擎灯行内按钮委托——「启动方法」折叠既有隐藏段（原按钮渲染了但
// 无消费，顺修接线）；失败态「重试搜索」与结果区 data-srcretry 同走 srcDoSearch。
$('src-engine-line').addEventListener('click',function(e){
var h=e.target.closest('[data-srcenginehelp]');
if(h){var more=$('src-eng-more');if(more){more.hidden=!more.hidden;h.setAttribute('aria-expanded',String(!more.hidden));}return;}
var rt=e.target.closest('[data-srcretry]');if(rt)srcDoSearch();
});
$('src-stats').addEventListener('click',function(e){
var c=e.target.closest('[data-srcscope]');if(!c)return;state.srcscope=c.getAttribute('data-srcscope');renderSources();
});
$('src-drawer').addEventListener('click',function(e){
if(e.target.closest('#src-drawer-close')){this.hidden=true;return;}
var v=e.target.closest('[data-srcverifyin]');if(v){srcCustomVerify(v.getAttribute('data-srcverifyin'));return;}
var en=e.target.closest('[data-srcenable]');if(en){srcCustomToggle(en.getAttribute('data-srcenable'));return;}
var sv=e.target.closest('[data-srcsave]');if(sv){srcDrawerSave(sv.getAttribute('data-srcsave'));return;}
var ai=e.target.closest('[data-srcai]');if(ai){srcAiOpen(ai.getAttribute('data-srcai'));return;}
});
document.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Escape'&&!$('src-drawer').hidden)$('src-drawer').hidden=true;
});
$('src-add-btn').addEventListener('click',function(){srcAddOpen('rss');});
$('src-verify-all-btn').addEventListener('click',srcCustomVerifyAll);
$('src-ingest-all-btn').addEventListener('click',function(){matIngest('');});
$('src-pl-fold').addEventListener('click',function(){
var f=$('src-pipeline');var folded=!f.classList.contains('folded');f.classList.toggle('folded',folded);
this.setAttribute('aria-expanded',String(folded));this.textContent=folded?'展开说明':'精简';
});
// 添加源对话框
$('sf-types').addEventListener('click',function(e){
var p=e.target.closest('[data-srcpick]');if(!p)return;state.srcAddType=p.getAttribute('data-srcpick');renderSrcAdd();
});
$('src-form').addEventListener('click',function(e){if(e.target===this||e.target.id==='sf-cancel')closeDlg('src-form');});
$('sf-test-btn').addEventListener('click',srcAddTest);
$('sf-ok').addEventListener('click',srcAddSubmit);
$('sf-fields').addEventListener('keydown',function(e){if(e.key==='Enter'&&e.target.tagName!=='TEXTAREA'){e.preventDefault();srcAddSubmit();}});
$('src-aicfg').addEventListener('click',function(e){if(e.target===this||e.target.id==='sac-cancel')closeDlg('src-aicfg');});
$('sac-ok').addEventListener('click',srcAiSave);
// 统一搜索
var srcDeb=null;
$('src-q').addEventListener('input',function(){
state.srcQ=this.value;clearTimeout(srcDeb);
if(!state.srcQ.trim()){state.srcResults=null;state.srcSearching=false;srcSearchRender();return;}
srcDeb=setTimeout(srcDoSearch,380);
});
// 渐进搜索批（2026-11-25）：模式 segmented（并行/串行，localStorage 记忆）+
// 搜索按钮直发 + 停止旗标（data-srcstop）
(function(){
var mp=$('src-mode-parallel'),ms=$('src-mode-serial');
function setMode(m){
state.srcMode=m;try{localStorage.setItem('musespiral-src-mode',m);}catch(e){}
if(mp)mp.classList.toggle('on',m==='parallel');
if(ms)ms.classList.toggle('on',m==='serial');
}
try{state.srcMode=localStorage.getItem('musespiral-src-mode')||'parallel';}catch(e){state.srcMode='parallel';}
setMode(state.srcMode);
if(mp)mp.addEventListener('click',function(){setMode('parallel');});
if(ms)ms.addEventListener('click',function(){setMode('serial');});
var go=$('src-go-btn');if(go)go.addEventListener('click',function(){clearTimeout(srcDeb);srcDoSearch();});
})();
$('src-q-clear').addEventListener('click',function(){state.srcQ='';$('src-q').value='';state.srcResults=null;srcSearchRender();$('src-q').focus();});
$('src-results').addEventListener('click',function(e){
var rt=e.target.closest('[data-srcretry]');if(rt){srcDoSearch();return;} // P0-2：引擎/素材失败的重试入口
var sp=e.target.closest('[data-srcstop]');if(sp){state.srcStop=true;sp.disabled=true;sp.textContent='正在停止…';return;} // 渐进搜索停止（引擎 45s 自然收）
var c=e.target.closest('[data-srcclear]');if(c){state.srcQ='';$('src-q').value='';state.srcResults=null;srcSearchRender();return;}
var w=e.target.closest('[data-srcweb]');if(w){srcOpenReaderWeb(w.getAttribute('data-srcweb'));return;}
// 去重分页批：显示更多 / 变体展开 / 变体选中（三者都在书籍卡容器内，先于书卡判定）
var bk=e.target.closest('[data-srcvartoggle]'),vb;
var mb=e.target.closest('[data-srcmore]');if(mb){state.srcShown=(state.srcShown||SRC_PAGE_SIZE)+SRC_PAGE_SIZE;srcSearchRender();return;}
var vv=e.target.closest('[data-srcvars]');if(vv){var vi=vv.getAttribute('data-srcvars');state.srcExpanded=state.srcExpanded||{};state.srcExpanded[vi]=!state.srcExpanded[vi];srcSearchRender();return;}
var vr=e.target.closest('[data-srcvar]');if(vr){vb=vr.getAttribute('data-srcvar').split(':');srcOpenReaderVariant(+vb[0],+vb[1]);return;}
var b=e.target.closest('[data-srcbook]');if(b){srcOpenReaderBook(b.getAttribute('data-srcbook'));return;}
});
document.addEventListener('keydown',function(e){
if(e.key==='/'&&!e.isComposing){
var a=document.activeElement,typing=a&&(/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)||a.isContentEditable);
if(!typing&&!$('view-sources').hidden){e.preventDefault();$('src-q').focus();}
}
if(e.key==='Escape'&&!$('view-sources').hidden&&$('src-results')&&!$('src-results').hidden){
state.srcQ='';$('src-q').value='';state.srcResults=null;srcSearchRender();
}
});
}
bindSources();
// @endview
// @view:reader
// 阅读面板（W3 2026-11-24）：独立视图，源中枢统一搜索 → 书籍/网页阅读
/* ── 阅读面板（W3）：右侧滑出，书籍/网页两种模式，零新增后端端点 ── */
var RD={pane:null,fs:1,mode:'paper',focus:false,phase:'',url:'',book:null,n:1,range:'one',opener:null};
function rdScroll(){return $('rd-scroll');}
function rdFoot(){return $('rd-foot');}
function rdOpen(kind,data){
var p=$('reader-pane');RD.opener=document.activeElement;
// 阅读面板是 fixed 定位的浮层，但 DOM 挂在 #view-reader 里——该 section 的
// [hidden] 由 showView 管（VIEWS 不含 reader），不解除则 [hidden]{display:none
// !important} 把面板连同整棵子树吃掉（实测：面板 hidden=false 仍不可见）。
// 打开即解除祖先 hidden，关闭时复原（见 rdClose）——面板不占路由视图位。
var host=$('view-reader');if(host)host.hidden=false;
if(RD.pane===null){RD.mode=document.documentElement.getAttribute('data-theme')==='dark'?'night':'paper';}
RD.pane=kind;RD.book=(data&&data.book)||null;RD.url=(data&&data.url)||'';RD.n=(data&&data.n)||1;RD.range='one';
p.hidden=false;$('rd-scrim').hidden=false;
p.setAttribute('aria-label',kind==='book'?'书籍阅读':'网页阅读');
var bk=$('rd-back');if(bk)bk.hidden=(kind!=='book'); // 渐进搜索批：书模式显式「← 返回列表」（列表原样保留）
if(kind==='web'){
RD.phase='loading';rdRenderWeb();
var tok=(RD.webTok||0)+1;RD.webTok=tok;
setTimeout(async function(){
if(RD.pane!=='web'||RD.webTok!==tok)return;
try{
var d=await postJSON('/api/ingest/clip',{action:'preview',url:RD.url,confirm:true});
var j=await waitForJob(d.job_id);
var r=(j&&j.result)||{};
// 失败/无正文态：preview job 失败或 mode=link（readability 没抽到正文）
if(j.status==='failed'){RD.phase='fail';RD.err=(j.error||'读取失败');}
else if(r.mode!=='crawled'||!r.text){RD.phase='empty';}
else{RD.phase='ok';RD.article={title:r.title||'(无题)',text:r.text,chars:r.word_count||r.text.length,url:RD.url};}
}catch(err){RD.phase='fail';RD.err=err.message;}
rdRenderWeb();
var c=$('reader-pane [data-rd="close"]');if(c)c.focus();
},60);
}else{
$('rd-title').textContent=(RD.book&&RD.book.name)||'书籍';
rdRenderBookDetail();
var c=$('reader-pane [data-rd="close"]');if(c)c.focus();
}
void p.offsetWidth;p.classList.add('open'); // 强制回流后加类，过渡不依赖 rAF
}
function rdClose(now){
var p=$('reader-pane');RD.pane=null;RD.webTok=(RD.webTok||0)+1;
p.classList.remove('open');$('rd-scrim').hidden=true;
// 面板关闭后复原祖先 #view-reader 的 hidden（rdOpen 打开时解除）——浮层不常驻
// 占位，避免影响 showView 的视图显隐语义
var host=$('view-reader'),hideHost=function(){if(host)host.hidden=true;};
if(now){p.hidden=true;hideHost();rdScroll().innerHTML='';rdFoot().innerHTML='';return;}
setTimeout(function(){if(!RD.pane){p.hidden=true;hideHost();rdScroll().innerHTML='';rdFoot().innerHTML='';}},260);
var o=RD.opener;if(o&&o.focus&&document.contains(o)&&o.offsetParent!==null)o.focus();
}
function rdApply(){
var p=$('reader-pane');p.dataset.mode=RD.mode;p.classList.toggle('focus',RD.focus);
p.style.setProperty('--read-scale',RD.fs);
rdScroll().classList.toggle('plain',RD.mode==='paper'&&RD.pane==='book');
}
// B1 本地书（2026-11-26）：origin 前缀 `localbook:` 是分派锚——详情/目录/取章
// 三处请求按它分流到 /api/localbook/*，网络书路径一字不动（设计 §1.4「阅读面板
// 零重构复用」：面板 DOM/交互/样式全复用，只换数据面）。
function rdIsLocal(b){return String((b||{}).origin||'').indexOf('localbook:')===0;}
function rdLocalId(b){var s=String((b||{}).origin||'');return s.indexOf('localbook:')===0?s.slice('localbook:'.length):'';}
function rdRenderBookDetail(){
// 详情懒加载（渐进搜索重设计批 2026-11-25）：点书卡才取详情——骨架 +
// 「正在获取」提示 → GET /api/book/info 填充 → 成败有话；目录同样按需
// （「开始阅读 · 取目录」按钮触发，不再进面板即拉）。
var b=RD.book||{};
rdApply();
if(rdIsLocal(b)){rdRenderLocalDetail(b);return;}
var t0=Date.now();
rdScroll().innerHTML='<div class="rd-body">'+
'<p class="rd-fetch" role="status"><span class="st-dot ok src-pulse"></span>正在从「'+esc(b.originName||b.origin||'源')+'」获取详情…（点开时才取，列表不预载）</p>'+
'<div class="bk-head"><span class="bk-cover">'+esc((b.name||'?').slice(0,2))+'</span><div class="bk-info">'+
'<div class="skel skel-line" style="width:72%;height:15px;margin-bottom:8px"></div>'+
'<div class="skel skel-line" style="width:52%;margin-bottom:8px"></div>'+
'<div class="skel skel-line" style="width:38%"></div></div></div>'+
'<div class="skel skel-line" style="width:100%;height:56px;margin-top:14px"></div></div>';
rdFoot().innerHTML='<span class="muted" style="font-size:12px">详情获取后可取目录阅读。</span>';
var src=b.origin||'',bu=b.bookUrl||'';
getJSON('/api/book/info?sourceUrl='+encodeURIComponent(src)+'&bookUrl='+encodeURIComponent(bu)).then(function(d){
if(RD.pane!=='book')return;
var info=(d&&d.ok&&d.info)||null;
if(!info){rdDetailFail(b,'该源没返回详情（可能规则失效或超时）');return;}
var ms=Math.max(0,Date.now()-t0);
var m={name:info.name||b.name,author:info.author||b.author,kind:info.kind||b.kind,wordCount:info.wordCount||b.wordCount,lastChapter:info.lastChapter||'',intro:info.intro||b.intro||''};
RD.book=Object.assign({},b,m); // 合并详情（后续取章用）
rdApply();
rdScroll().innerHTML='<div class="rd-body">'+
'<p class="rd-fetch ok"><span class="st-dot ok"></span>详情已获取（耗时 '+(ms/1000).toFixed(1)+'s · 来自「'+esc(b.originName||b.origin||'源')+'」）</p>'+
'<div class="bk-head"><span class="bk-cover">'+esc((m.name||'?').slice(0,2))+'</span><div class="bk-info"><h1>'+esc(m.name||'(无题)')+'</h1>'+
'<p class="bk-author">'+esc([m.author,m.kind,m.wordCount].filter(Boolean).join(' · '))+(m.lastChapter?'<br>最新：'+esc(m.lastChapter):'')+'</p>'+
'<button class="bk-origin" data-rd="swap" aria-label="换源（当前 '+esc(b.originName||b.origin||'')+'）">来源：'+esc(b.originName||b.origin||'—')+'</button></div></div>'+
(m.intro?'<p class="bk-intro">'+esc(m.intro)+'</p>':'')+
'<div class="rd-sec-head"><h2>目录</h2><span class="muted" style="font-size:12px">点击时才取</span></div>'+
'<div class="bk-toc" id="rd-toc"><button class="btn btn-primary" data-rd="loadtoc">'+I('docs')+'开始阅读 · 取目录</button></div></div>';
rdFoot().innerHTML='<span class="muted" style="font-size:12px">点章节先读，再决定入不入素材库。</span>';
}).catch(function(err){
if(RD.pane!=='book')return;
rdDetailFail(b,err.message||'服务未响应');
});
}
function rdRenderLocalDetail(b){
// 本地书详情（B1）：info 面只有 meta（路径/编码/章节数/规则/文件状态），
// 如实陈列——不伪造 intro/wordCount（设计 §五的诚实性纪律）；文件 vanished
// 时直接说明并保留「重试」，不冒充「没有这本书」。
var id=rdLocalId(b);
rdScroll().innerHTML='<div class="rd-body"><p class="rd-fetch" role="status"><span class="st-dot ok src-pulse"></span>正在读取本地书元数据…</p>'+
'<div class="skel skel-line" style="width:70%;height:15px;margin-bottom:8px"></div><div class="skel skel-line" style="width:45%"></div></div>';
rdFoot().innerHTML='<span class="muted" style="font-size:12px">本地书只读取你磁盘上的原文件。</span>';
getJSON('/api/localbook/info?id='+encodeURIComponent(id)).then(function(d){
if(RD.pane!=='book')return;
if(!d||d.ok===false||!d.book){rdDetailFail(b,(d&&d.error)||'本地书不存在');return;}
var bk=d.book||{};
var un=d.unstructured||bk.structure==='fixed';
var bits=['本地文件',un?'未识别章节结构':(d.chapters||0)+' 章',bk.charset||'',lbWan(bk.chars||0),'规则 '+(bk.rule_name||bk.rule||'—')].filter(Boolean);
RD.book=Object.assign({},b,{name:bk.title||b.name,author:bk.author||b.author,localRule:bk.rule||''});
rdScroll().innerHTML='<div class="rd-body">'+
(d.file_ok===false?'<p class="rd-fetch err" role="alert">'+I('warning')+'<span>原文件已不可读（可能被移动或删除）：'+esc(bk.path||'')+'。放回原位后点「重试」。</span></p>':'')+
'<div class="bk-head"><span class="bk-cover" style="background:'+esc(lbCoverStyle(String(bk.id||id)))+'">'+esc(String(bk.title||'?').slice(0,2))+'</span><div class="bk-info"><h1>'+esc(bk.title||'(无题)')+'</h1>'+
'<p class="bk-author">'+esc(bits.join(' · '))+(bk.author?'<br>作者：'+esc(bk.author):'')+'</p>'+
'<p class="lb-path-line" title="'+esc(bk.path||'')+'">'+esc(bk.path||'')+'</p></div></div>'+
(un?'<p class="action-hint">这本书没识别出章节结构（正文按定长切块）。可换一条规则重解析，或继续按块阅读。</p>':'')+
'<div class="rd-sec-head"><h2>目录</h2><span class="lb-rule-wrap"><select class="input rd-rule" id="rd-rule" aria-label="章节规则">'+
['cn-novel-standard','cn-classic','plain-split'].map(function(r){return '<option value="'+r+'"'+(r===(bk.rule||'')?' selected':'')+'>'+r+'</option>';}).join('')+
'</select><button class="btn btn-sm" data-rd="reparse">换规则重解析</button></span></div>'+
'<div class="bk-toc" id="rd-toc"><button class="btn btn-primary" data-rd="loadtoc">'+I('docs')+'开始阅读 · 取目录</button></div></div>';
rdFoot().innerHTML='<span class="muted" style="font-size:12px">点章节先读；入素材库只记摘录，全文留在你的文件里。</span>';
}).catch(function(err){
if(RD.pane!=='book')return;
rdDetailFail(b,err.message||'服务未响应');
});
}
function rdDetailFail(b,msg){
rdApply();
rdScroll().innerHTML='<div class="rd-body">'+
'<p class="rd-fetch err" role="alert">'+I('warning')+'<span>详情获取失败：'+esc(msg)+'。可以重试，或换一个源。</span></p>'+
'<div class="n-act"><button class="btn" data-rd="retryinfo">'+I('refresh')+'重试获取</button></div>'+
'<div class="bk-head" style="margin-top:14px"><span class="bk-cover">'+esc((b.name||'?').slice(0,2))+'</span><div class="bk-info"><h1>'+esc(b.name||'(无题)')+'</h1>'+
'<p class="bk-author">'+esc([b.author,b.kind,b.wordCount].filter(Boolean).join(' · '))+'</p>'+
'<button class="bk-origin" data-rd="swap" aria-label="换源">换源试试</button></div></div>'+
'<div class="rd-sec-head"><h2>目录</h2><span class="muted" style="font-size:12px">详情未取到，目录暂不可用</span></div></div>';
rdFoot().innerHTML='';
}
function rdLoadToc(){
// 目录按需（渐进搜索重设计批）：点「开始阅读 · 取目录」才拉
// B1：本地书走 /api/localbook/toc（同形 {title,index,url}，url=localbook:<id>#<n>）
var b=RD.book||{},src=b.origin||'',bu=b.bookUrl||'';
var box=$('rd-toc');if(box)box.innerHTML='<p class="action-hint">正在取目录…</p>';
var local=rdIsLocal(b);
var req=local?getJSON('/api/localbook/toc?id='+encodeURIComponent(rdLocalId(b))):getJSON('/api/book/toc?sourceUrl='+encodeURIComponent(src)+'&bookUrl='+encodeURIComponent(bu));
req.then(function(d){
var bx=$('rd-toc');if(!bx||RD.pane!=='book')return;
if(!d||d.status==='absent'){bx.innerHTML='<p class="action-hint">引擎未就绪，目录读取失败。<button class="btn btn-sm" data-rd="loadtoc" style="margin-left:8px">重试</button></p>';return;}
var ch=(d.chapters||[]).slice(0,200);
if(!ch.length){bx.innerHTML='<p class="action-hint">这本书没解析出目录。</p>';return;}
RD.chapters=ch;  // 供 rdRenderChapter/选章入库取真实 chapterUrl
bx.innerHTML=ch.map(function(c,i){return '<button data-rd="chapter" data-n="'+(i+1)+'"><span class="n">'+(i+1)+'</span><span>'+esc(c.title||'(无题)')+'</span></button>';}).join('');
}).catch(function(err){var bx=$('rd-toc');if(bx)bx.innerHTML='<p class="action-hint">目录读取失败：'+esc(err.message)+' <button class="btn btn-sm" data-rd="loadtoc" style="margin-left:8px">重试</button></p>';});
}
async function rdRenderChapter(n){
try{
var b=RD.book||{},src=b.origin||'',bu=b.bookUrl||'';
// chapterUrl 必须来自目录条目（RD.chapters 由 rdRenderBookDetail 的 toc 回调存）
var ch=(RD.chapters||[])[n-1];
if(!ch||!ch.url){toast('缺章节地址，请回目录重选',ER);return;}
// B1：本地书按 url 里的 #<n> 取章（真实章号，不是目录位次——剔除空章后两者会
// 错开；见 core/localbook/toc.py 的 index/url 分工）
var d,local=rdIsLocal(b);
if(local){
var realN=+(String(ch.url).split('#')[1]||n);
d=await getJSON('/api/localbook/chapter?id='+encodeURIComponent(rdLocalId(b))+'&n='+realN);
if(!d||d.ok===false){toast('取章失败：'+((d&&d.error)||'原文件不可读'),ER);return;}
}else{
d=await getJSON('/api/book/chapter?sourceUrl='+encodeURIComponent(src)+'&bookUrl='+encodeURIComponent(bu)+'&chapterUrl='+encodeURIComponent(ch.url));
if(!d||d.status==='absent'){toast('引擎未就绪，取章失败',ER);return;}
}
RD.n=n;RD.title=(ch&&ch.title)||d.title||('第 '+n+' 章');
rdApply();
rdScroll().innerHTML='<article class="rd-article"><p class="ch-kicker">'+esc((b.name||'')+' · 第 '+n+' 章')+'</p>'+
'<h1>'+esc(RD.title)+'</h1>'+String(d.content||'').split(/\n\s*\n/).map(function(p){return '<p>'+esc(p)+'</p>';}).join('')+
(d.truncated?'<p class="demo-flag">正文过长，已截断至 '+((d.chars||0).toLocaleString())+' 字。</p>':'')+'</article>';
rdScroll().scrollTop=0;
rdFoot().innerHTML='<button class="btn" data-rd="prev"'+(n<=1?' disabled':'')+'>上一章</button>'+
'<button class="btn" data-rd="next">下一章</button><span class="spacer"></span>'+
'<div class="seg" role="group" aria-label="入库范围"><button data-rd="range" data-v="one" aria-pressed="'+(RD.range==='one')+'">本章</button><button data-rd="range" data-v="l5" aria-pressed="'+(RD.range==='l5')+'">最新 5 章</button><button data-rd="range" data-v="l10" aria-pressed="'+(RD.range==='l10')+'">最新 10 章</button></div>'+
'<button class="btn btn-primary" data-rd="ingest">'+I('download')+'选章入素材库</button>';
}catch(err){toast('取章失败：'+err.message,ER);}
}
function rdRenderWeb(){
rdApply();
if(RD.phase==='loading'){
// 渐进重设计批：三步骤条（请求页面→抽取正文→渲染阅读）——抓取过程可见
rdScroll().innerHTML='<div class="rd-article" role="status" aria-label="正在读取网页">'+
'<div class="rd-web-steps"><span class="w-step doing"><i></i>请求页面</span><span class="w-step"><i></i>抽取正文</span><span class="w-step"><i></i>渲染阅读</span></div>'+
[14,26,13,15,15,15,15].map(function(h,i){return '<div class="skel skel-line" style="height:'+h+'px;width:'+[38,82,28,100,96,100,62][i]+'%;margin-bottom:12px"></div>';}).join('')+'</div>';
setTimeout(function(){var s=document.querySelector('.rd-web-steps');if(s){s.children[0].className='w-step done';s.children[1].className='w-step doing';}},900);
rdFoot().innerHTML='';
return;
}
if(RD.phase==='fail'||RD.phase==='empty'){
var fail=RD.phase==='fail';
rdScroll().innerHTML='<div class="rd-state" role="'+(fail?'alert':'status')+'"><h2>'+(fail?'没能读出这个网页':'这个网页里没找到正文')+'</h2>'+
'<p>'+(fail?esc(RD.err||'对方拒绝了请求（需要登录或防爬限制）。'):'可能是视频页、PDF，或需要登录才能看的内容。')+'</p>'+
'<div class="n-act"><button class="btn" data-rd="again">重试</button><button class="btn" data-rd="ext">打开原网页</button><button class="btn" data-rd="inbox">存入待决区</button></div></div>';
rdFoot().innerHTML='';
return;
}
var a=RD.article||{};
rdScroll().innerHTML='<article class="rd-article"><p class="rd-src">'+I('globe')+'<span>'+esc((function(){try{return new (URL)(RD.url).host;}catch(e){return RD.url;}})())+'</span>'+
'<button class="link" data-rd="ext">打开原网页'+I('external-link')+'</button></p>'+
'<h1>'+esc(a.title||'(无题)')+'</h1><p class="rd-byline">约 '+Math.max(1,Math.round((a.chars||0)/400))+' 分钟 · 提取 '+(a.chars||0).toLocaleString()+' 字（演示数据）</p>'+
String(a.text||'').split(/\n\s*\n/).map(function(p){return '<p>'+esc(p)+'</p>';}).join('')+'</article>';
rdFoot().innerHTML='<button class="btn btn-primary" data-rd="save">'+I('download')+'存入素材库</button>'+
'<button class="btn" data-rd="inbox">存入待决区</button><button class="btn btn-ghost" data-rd="copy">'+I('copy')+'复制正文</button>';
}
async function rdSave(){
var a=RD.article||{};
var ok=await askConfirm({title:'存入素材库？',message:'「'+(a.title||'(无题)')+'」· 来自 '+(function(){try{return new (URL)(RD.url).host;}catch(e){return RD.url;}})()+' · 约 '+(a.chars||0)+' 字。存入后可在素材库找到它。',confirmText:'存入'});
if(!ok)return;
try{
await postJSON('/api/ingest/clip',{action:'adopt',url:RD.url,title:a.title,text:a.text,mode:'crawled',confidence:0.9,word_count:a.chars,license:'UNKNOWN',confirm:true});
closeDlg('rd-confirm');rdClose();await loadMaterials();toast('已存入素材库',OK);
}catch(err){toast('入库失败：'+err.message,ER);}
}
function readerOpenWeb(url){rdOpen('web',{url:url});}
function readerOpenBook(book){rdOpen('book',{book:book});}

// 阅读面板事件（委托在 container 上——面板是 sources 视图内动态存在）
function bindReader(){
// 阅读面板是 fixed 定位的独立视图（reader）——事件绑 document（面板不在
// view-sources 内，绑视图节点收不到面板按钮的 click，这是 W3 实测抓出的
// 兄弟节点不冒泡问题）
document.addEventListener('click',function(e){
if(!RD.pane||$('reader-pane').hidden)return; // 面板未开时不处理（防误触）
var t=e.target.closest('[data-rd]');if(!t)return;
var act=t.getAttribute('data-rd');
if(act==='close'){rdClose();return;}
if(act==='loadtoc'){rdLoadToc();return;} // 目录按需（渐进搜索重设计批）
if(act==='retryinfo'){rdRenderBookDetail();return;} // 详情懒加载重试
if(act==='fs'){RD.fs=Math.min(1.4,Math.max(.8,Math.round((RD.fs+ +t.getAttribute('data-d')*.1)*10)/10));rdApply();return;}
if(act==='mode'){RD.mode=t.getAttribute('data-v');rdApply();return;}
if(act==='focus'){RD.focus=!RD.focus;rdApply();return;}
if(act==='chapter'){rdRenderChapter(+t.getAttribute('data-n'));return;}
if(act==='prev'){rdRenderChapter(Math.max(1,RD.n-1));return;}
if(act==='next'){rdRenderChapter(RD.n+1);return;}
if(act==='range'){RD.range=t.getAttribute('data-v');rdRenderChapter(RD.n);return;}
if(act==='ingest'){
var range={one:1,l5:5,l10:10}[RD.range]||1;
var win=(RD.chapters||[]).slice(RD.n-1,RD.n-1+range);
var b=RD.book||{};
// B1：本地书走 /api/materials/from-local-chapters（章号数组；job=localbook_fetch
// ——只记摘录，全文留在用户文件；同章重采同 id 幂等 skip）
if(rdIsLocal(b)){
var nums=win.map(function(c){return +(String(c.url).split('#')[1]||0);}).filter(function(x){return x>=1;});
if(!nums.length){toast('缺章节号，请回目录重选',ER);return;}
postJSON('/api/materials/from-local-chapters',{confirm:true,id:rdLocalId(b),chapters:nums,book:{name:b.name||''}})
.then(function(d){queued(d.job_id);rdClose();})
.catch(function(err){toast('提交失败：'+err.message,ER);});
return;
}
var list=win.map(function(c,i){return {url:c.url,index:RD.n+i,title:c.title};});
postJSON('/api/materials/from-chapters',{confirm:true,sourceUrl:b.origin||'',bookUrl:b.bookUrl||'',book:{name:b.name||'',author:b.author||''},chapters:list,digest:false})
.then(function(d){queued(d.job_id);rdClose();})
.catch(function(err){toast('提交失败：'+err.message,ER);});
return;
}
if(act==='reparse'){
// 本地书换规则重解析（设计 §1.3 文本处理插件入口）：写 meta → 重取详情与目录
var lb=RD.book||{};
var sel=$('rd-rule');var rule=sel?sel.value:'';
postJSON('/api/localbook/reparse',{id:rdLocalId(lb),rule:rule,confirm:true}).then(function(d){
var bk=(d&&d.book)||{};
toast('已按 '+(bk.rule_name||rule)+' 重解析 · '+(bk.structure==='fixed'?'未识别章节结构':(bk.chapters||0)+' 章'),OK);
RD.chapters=null;rdRenderLocalDetail(RD.book);}).catch(function(err){toast('重解析失败：'+err.message,ER);});
return;
}
if(act==='swap'){
var opts=['笔趣阁','天域小说网','00小说网'];
var cur=(RD.book&&(RD.book.originName||RD.book.origin))||opts[0];
var next=opts[(opts.indexOf(cur)+1)%opts.length]||opts[0];
RD.book.originName=next;rdRenderBookDetail();toast('已换到「'+next+'」（演示，目录将按新源重取）',OK);return;
}
if(act==='ext'){var w=window.open(RD.url,'_blank','noopener,noreferrer');if(!w)toast('浏览器拦截了新窗口',WN);return;}
if(act==='again'){rdOpen('web',{url:RD.url});return;}
if(act==='inbox'){
postJSON('/api/ingest/crawl',{url:RD.url,confirm:true}).then(function(){rdClose();toast('已放入待决区，稍后在素材库确认',OK);})
.catch(function(err){toast('失败：'+err.message,ER);});return;
}
if(act==='save'){rdSave();return;}
if(act==='copy'){
var text=(RD.article||{}).title+'\n\n'+((RD.article||{}).text||'');
if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(text).then(function(){toast('已复制正文',OK);}).catch(function(){toast('复制失败：浏览器未授权',ER);});
else toast('复制失败：浏览器未授权',ER);
return;
}
});
$('rd-scrim').addEventListener('click',function(){rdClose();});
document.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Escape'&&RD.pane&&!$('reader-pane').hidden){
var top=dlgStack&&dlgStack.length?dlgStack[dlgStack.length-1]:null;
if(top)return; // 对话框优先收起
rdClose();return;
}
});
}
bindReader();
VAPI.reader={openWeb:readerOpenWeb,openBook:readerOpenBook,close:rdClose}; // P1-1：core 视图切换收口经此触达（跨视图治理契约）
// @endview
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
// @view:books

// ── 订阅管理（W17，2026-11-24）：消费 5 个 booksource 端点 ─────────
async function bsLoad(){
var el=$('bs-list');if(!el)return;
el.innerHTML='<div class="skel"><div class="skel-line w90"></div></div>';
try{var d=await getJSON('/api/booksource/subs');
var subs=d.subs||[];
if(!subs.length){el.innerHTML='<div class="empty"><div class="empty-text">暂无订阅。在上方填入书源包 URL 后点「新增/更新」。</div></div>';return;}
var h='';
subs.forEach(function(s){
var st=s.fetch_state==='ok'?'<span class="bs-st ok">正常</span>':
  s.fetch_state==='failed'?'<span class="bs-st failed" title="'+esc(s.error||'')+'">失败</span>':
  '<span class="bs-st pending">待确认</span>';
var last=s.last_fetch?new Date(s.last_fetch*1000).toLocaleString():'从未';
h+='<div class="bs-row"><span class="bs-url" title="'+esc(s.url)+'">'+esc(s.url)+'</span>'
+'<span>'+esc(String(s.update_interval_h||24))+'h</span>'
+'<span>'+(s.silent_update?'静默':'确认')+'</span>'
+st
+'<span title="上次刷新：'+esc(last)+'">'+esc(last.slice(5,16))+'</span>'
+'<span><button class="btn btn-ghost" data-bsrefresh="'+esc(s.url)+'" aria-label="刷新此订阅">刷新</button> '
+'<button class="btn btn-ghost" data-bsdel="'+esc(s.url)+'" aria-label="删除订阅">删除</button></span></div>';
});
el.innerHTML=h;
}catch(err){el.innerHTML='<div class="empty"><div class="empty-text">加载失败：'+esc(err.message)+'</div></div>';}}
async function bsAdd(){
var url=$('bs-url').value.trim();if(!url)return toast('填入订阅 URL',WN);
var iv=parseInt($('bs-interval').value)||24;
var silent=$('bs-silent').checked;
try{
await postJSON('/api/booksource/subs/add',{confirm:true,url:url,update_interval_h:iv,silent_update:silent});
toast('订阅已保存：'+url.slice(0,50),OK);
$('bs-url').value='';bsLoad();
}catch(err){toast('保存失败：'+err.message,ER);}}
async function bsRefresh(url){
try{
await postJSON('/api/booksource/refresh',{confirm:true,url:url});
toast('刷新已触发'+(url?'：'+url.slice(0,40):'（全部）'),OK);
setTimeout(bsLoad,1500);
}catch(err){toast('刷新失败：'+err.message,ER);}}
function bindBookSubs(){
['bs-add','bs-refresh-all'].forEach(function(id){
var b=$(id);if(!b)return;
b.addEventListener('click',function(){
if(id==='bs-add')bsAdd();
else if(id==='bs-refresh-all')bsRefresh('');
});});
$('bs-list').addEventListener('click',function(e){
var r=e.target.closest('[data-bsrefresh]');if(r){bsRefresh(r.getAttribute('data-bsrefresh'));return;}
var d=e.target.closest('[data-bsdel]');if(!d)return;
var u=d.getAttribute('data-bsdel');
askConfirm({title:'删除订阅',body:u.slice(0,80),confirmText:'删除'}).then(function(ok){
if(!ok)return;
postJSON('/api/booksource/subs/del',{confirm:true,url:u})
.then(function(){toast('已删除',OK);bsLoad();})
.catch(function(err){toast('删除失败：'+err.message,ER);});
});});
// 进入订阅态时加载
var origBkSub=bkSub;
bkSub=function(m){origBkSub(m);if(m==='subs')bsLoad();};
}


// ── R4 #books 书籍视图 + R3.5 提炼四触点（2026-11-18）───────────────
// 详情态=GET /api/book/info|toc（引擎代理，absent→灰灯卡）；入库=POST
// /api/materials/from-chapters（confirm 闸在端点，提交零落盘）→job
// book_fetch 步级轮询（jobs phase + agent runs 步明细双源）。
var BK={bookUrl:'',sourceUrl:'',name:'',info:null,toc:[],gs:[],sel:{},filter:'',spec:'all',job:null,pid:0};
// T1：AI 提炼 switch 默认开；localStorage musespiral-book-digest 记忆上次选择
function bkDigestInit(){try{BK.digest=localStorage.getItem('musespiral-book-digest')!=='0'}catch(e){BK.digest=true}
var b=$('bk-digest');if(b){b.checked=BK.digest;$('bk-digest-off').hidden=BK.digest;}}
// 四子态（B1 2026-11-26）：search（网络搜索）/ local（本地书架）/ subs（订阅管理）
// / detail（网络书详情）。tabs 行恒在 view-head 下，选中态随子态走（detail 归 search）。
function bkSub(m){
$('bk-search').hidden=m!=='search';$('bk-detail').hidden=m!=='detail';$('bk-subs').hidden=m!=='subs';
var lc=$('bk-local');if(lc)lc.hidden=m!=='local';
var dc=$('bk-deconstruct');if(dc)dc.hidden=m!=='decon';
var on=m==='local'?'local':m==='subs'?'subs':'search';
if(m==='decon')on='decon';
QA('#bk-tabs [data-bktab]').forEach(function(t){t.classList.toggle('is-active',t.getAttribute('data-bktab')===on);});}
function bkMode(m,kw){bkSub(m);if(m==='search'){bkLamp();if(kw)$('bk-search-box').value=kw;}}
// 引擎三态灰灯（2026-11-23 用户反馈批）：未建设/体验模式/可搜——「未建设不是
// 故障」，须把「为什么 + 现在能干什么 + 想试怎么办」讲清楚（旧版只有一句「未就绪」，
// 用户无法判断是坏了还是没建）
async function bkLamp(){
var d=null;
try{d=await getJSON('/api/booksource/engine');}catch(err){}
var st=(d&&d.status)||'absent',ver=(d&&d.version)||'';
var mock=(st==='ok'&&(ver==='mock'||d.mock)),ok=(st==='ok');
var dotCls=ok?'ok':'unknown';
var label=ok?(mock?'体验模式':'可搜'):'未建设';
$('bk-lamp').innerHTML='<span class="health-dot '+dotCls+'" title="'+(ok?(mock?'mock 假数据可走全流程':'bookengine 在线可搜'):'引擎未建设（R1-R2 分期未开工），非故障')+'"></span>bookengine '+label;
$('bk-search-box').disabled=!ok;
if(ok&&mock){
$('bk-guide-t').textContent='体验模式：用假数据跑通全流程';
$('bk-guide-x').textContent='搜索→选书→选章→入素材库全链可体验，内容为确定性假件。关体验模式：musespiral bookengine demo off';
}else if(ok){
$('bk-guide-t').textContent='搜索书名 / 作者 / 关键词';
$('bk-guide-x').textContent='四桶搜索与多源换源；详情可从素材行《书名》深链进入。';
}else{
$('bk-guide-t').textContent='引擎未建设，但书源管理全部可用';
$('bk-guide-x').textContent='缺的只是「搜索书籍→选章入素材库」（需 JVM 引擎抓取，R1-R2 分期）。书源导入/订阅/库管理不受影响；想先体验完整流程可开体验模式。';
}
// 体验按钮只在未建设时出现（已可搜/体验模式中不重复引导）
var demoBtn=$('bk-guide-demo');if(demoBtn)demoBtn.hidden=!!ok;
}
async function bkOpen(bu,su,name){
bkSub('detail');
BK.bookUrl=bu;BK.sourceUrl=su;BK.name=name||'';BK.info=null;BK.toc=[];BK.gs=[];BK.sel={};BK.spec='all';bkChips();BK.filter='';$('bk-filter').value='';
$('bk-absent').hidden=true;$('bk-skel').hidden=false;$('bk-body').hidden=true;$('bk-prog').hidden=true;
var q='sourceUrl='+encodeURIComponent(su)+'&bookUrl='+encodeURIComponent(bu),r;
try{r=await Promise.all([getJSON('/api/book/info?'+q),getJSON('/api/book/toc?'+q)]);}
catch(err){toast('详情读取失败：'+err.message,ER);return bkMode('search');}
$('bk-skel').hidden=true;
if(r[0].status==='absent'||r[1].status==='absent'){$('bk-absent').hidden=false;return bkLamp();}
$('bk-body').hidden=false;
BK.info=r[0].info||{};if(BK.info.name)BK.name=BK.info.name;
BK.toc=r[1].chapters||[];
bkPaint();
}
function bkPaint(){
var i=BK.info||{};
$('bk-cover').textContent=(BK.name||'书').slice(0,2);
$('bk-name').textContent=BK.name||'（未命名）';
$('bk-meta').textContent=[i.author,i.kind,i.wordCount,i.lastChapter].filter(Boolean).join(' · ');
$('bk-intro').textContent=i.intro||'';
$('bk-src-now').textContent=BK.sourceUrl;$('bk-src-now').title=BK.sourceUrl;
// 换源 select：多源候选来自搜索态（R4）；变更=重拉 info/toc 并清空勾选
$('bk-src-sel').innerHTML='<option value="'+esc(BK.sourceUrl)+'" selected>当前源</option><option disabled>多源候选 · R4</option>';
$('bk-toc-n').textContent=BK.toc.length;
// 卷分组（标题「第N卷/部/集」切组；无卷名→单组）；500+ 章按需渲染：仅首卷
// 行集内联，其余卷 data-pending 首次展开才渲染（见 toggle 捕获监听）
var gs=[],cur={name:'',items:[]},re=/^(第[0-9一二三四五六七八九十百千两]+[卷部集])/;
BK.toc.forEach(function(c){var m=re.exec(String(c.title||''));
if(m&&m[1]!==cur.name){if(cur.items.length)gs.push(cur);cur={name:m[1],items:[]};}cur.items.push(c);});
if(cur.items.length)gs.push(cur);
if(!gs.length)gs=[{name:'正文',items:[]}];
BK.gs=gs;
var h='',j,g;
for(j=0;j<gs.length;j++){g=gs[j];
h+='<details class="toc-vol"'+(j?'':' open')+'><summary>▍'+esc(g.name||'正文')+' <span class="chip-count">'+g.items.length+' 章 · 已选 <b data-bkn="'+j+'">0</b></span> <button class="btn btn-ghost" data-bkvsel="'+j+'" title="全选/反选本卷">全选</button></summary><div class="toc-rows"'+(j?' data-pending="'+j+'"':'')+'>'+(j?'':g.items.map(bkRow).join(''))+'</div></details>';}
$('bk-toc').innerHTML=h;
bkSync();
}
function bkRow(c){
return '<label class="toc-row"><input type="checkbox" data-bkurl="'+esc(c.url)+'"'+(BK.sel[c.url]?' checked':'')+'><span class="idx">'+(c.index!=null?c.index:'·')+'</span><span class="t" title="'+esc(c.title)+'">'+esc(c.title)+'</span></label>';}
function bkSelN(){var n=0,u;for(u in BK.sel)if(BK.sel[u])n++;return n;}
function bkSync(){
var n=bkSelN();
$('bk-seln').textContent=n;$('bk-seln2').textContent=n;
var w=String((BK.info||{}).wordCount||''),m=w.match(/([\d.]+)/);
$('bk-wc').textContent=BK.toc.length&&n&&m?Math.round((/万/.test(w)?parseFloat(m[1])*1e4:+m[1])/BK.toc.length*n):0;
$('bk-opbar').hidden=!n;
$('bk-toc').querySelectorAll('input[data-bkurl]').forEach(function(x){x.checked=!!BK.sel[x.getAttribute('data-bkurl')];});
$('bk-toc').querySelectorAll('[data-bkn]').forEach(function(b,ix){var g=BK.gs[ix];
if(g)b.textContent=g.items.filter(function(c){return BK.sel[c.url];}).length;});
}
function bkChips(){QA('#bk-specs .chip').forEach(function(c){c.classList.toggle('is-active',c.getAttribute('data-bkspec')===BK.spec);});}
// 范围 chips（单选；点击即批量设勾选态——非提交；custom 起止由「设选」应用）
function bkSpecSet(spec){
BK.spec=spec;bkChips();$('bk-range').hidden=spec!=='custom';
if(spec==='custom')return;
BK.sel={};
var n=spec==='l5'?5:spec==='l10'?10:0;
(spec==='all'?BK.toc:BK.toc.slice(-n)).forEach(function(c){BK.sel[c.url]=true;});
bkSync();
}
function bkRangeApply(){
var a=+$('bk-from').value||1,b=+$('bk-to').value||BK.toc.length,t;
if(b<a){t=a;a=b;b=t;}
a=Math.max(1,a);b=Math.min(BK.toc.length,b);
BK.sel={};
for(t=a-1;t<b;t++)BK.sel[BK.toc[t].url]=true;
bkSync();
}
function bkVolSel(gi){
var g=BK.gs[gi];if(!g)return;
var all=g.items.every(function(c){return BK.sel[c.url];});
g.items.forEach(function(c){BK.sel[c.url]=!all;});
BK.spec='';bkChips();bkSync();
}
function bkRenderRows(pi){
var g=BK.gs[+pi.getAttribute('data-pending')];if(!g)return;
pi.innerHTML=g.items.map(bkRow).join('');
pi.removeAttribute('data-pending');
if(BK.filter)bkFilter();
}
// 过滤只是视图：隐藏不匹配行并展开各组（勾选态在 BK.sel，恒不受影响）
function bkFilter(){
if(!BK.filter)return;
$('bk-toc').querySelectorAll('.toc-vol').forEach(function(d){
var pi=d.querySelector('.toc-rows[data-pending]');if(pi)bkRenderRows(pi);
d.setAttribute('open','');
d.querySelectorAll('.toc-row').forEach(function(r){
r.style.display=r.querySelector('.t').textContent.indexOf(BK.filter)>=0?'':'none';});});
}
// T2：入库提交（上限前门=后端同款；confirm 闸由端点承载）
async function bkImport(btn){
var chs=BK.toc.filter(function(c){return BK.sel[c.url];}).map(function(c){return {url:c.url,index:c.index,title:c.title};});
if(!chs.length)return toast('请先勾选章节',WN);
if(BK.digest&&chs.length>15)return toast('提炼模式上限 15 章（原始直入 30 章）',WN);
if(!BK.digest&&chs.length>30)return toast('原始直入上限 30 章',WN);
btn.disabled=true;
try{
var d=await postJSON('/api/materials/from-chapters',{confirm:true,sourceUrl:BK.sourceUrl,bookUrl:BK.bookUrl,book:{name:BK.name,author:(BK.info||{}).author||''},chapters:chs,digest:!!BK.digest});
BK.job={id:d.job_id,st:'run',chs:chs.length,digest:!!BK.digest};++BK.pid;
bkProg();$('bk-prog').hidden=false;
bkPoll(d.job_id,BK.pid);
}catch(err){toast('提交失败：'+err.message,ER);}
finally{btn.disabled=false;}
}
// 步级行=.syn-step 三态（竹绿 done/朱砂脉冲 running/灰未到）+cache✓ 青黛徽
function bkSteps(run,n){
var S=(run||{}).steps||[],h='',i,x,hasSyn=S.some(function(s){return s.id==='book_synthesis';});
for(i=0;i<S.length;i++){x=S[i];
h+='<div class="syn-step'+(x.status==='done'?' done':x.status==='running'?' running':'')+'"><i></i><span>['+(i+1)+'/'+(S.length||n)+'] '+esc(x.id==='book_synthesis'?'全书综述':String(x.id).replace(/^digest_/,'第 ')+' 章提炼')+' · <code>'+(x.chars_in||0)+'→'+(x.chars_out||0)+' 字</code>'+(x.cache_hit?' <em>cache✓</em>':'')+'</span></div>';}
if(n>=5&&!hasSyn)h+='<div class="syn-step"><i></i><span>['+(S.length+1)+'/'+Math.max(S.length+1,n)+'] 全书综述 · 等待（≥5 章追加）</span></div>';
return h;}
function bkProg(j,run){
var p=$('bk-prog'),J=BK.job;
if(!J){p.hidden=true;return;}
var pct=j?jobPct(j):null,ff=(j&&(j.result||{}).fetch_failed)||[],h='<div class="bk-prog-head"><b>'+(J.digest?'提炼中':'取文中')+'</b>'+(j&&j.phase?' <span class="muted">'+esc(j.phase)+'</span>':'')+(pct!=null?'<span class="job-prog"><i style="width:'+pct+'%"></i></span>':'')+(J.st==='run'?'<button class="btn" data-bkcancel="1">取消</button>':'')+'</div>';
if(J.digest)h+=run?bkSteps(run,J.chs):'<div class="skel"><div class="skel-line"></div><div class="skel-line w70"></div></div>';
if(J.st==='done'){
var r=(j&&j.result)||{};
h+='<p class="action-hint">'+(r.cancelled?'<span style="color:var(--amber)">已取消</span>——':'')+(r.fetched_n||0)+'/'+(r.chapters_total||J.chs)+' 章已入素材库（提炼 '+(r.distilled_n||0)+' · 原文 '+(r.raw_n||0)+'）'+(r.synthesis?' · 含综述':'')+'</p>'+(r.cancelled?'<p class="action-hint" style="color:var(--ink-2)">未完成章已放弃（已完成章保留入库）</p>':'')+'<div class="action-row"><a class="btn btn-primary" href="'+esc('#material?q=book:"'+BK.name+'"')+'">去素材库查看</a></div>'+
(ff.length?'<p class="action-hint" style="color:var(--amber)">'+ff.length+' 章未完成：'+ff.map(function(x){return '第 '+(x.index!=null?x.index:'?')+' 章'+esc(x.title?' '+x.title:'');}).join('、')+'</p>':'');
}else if(J.st==='failed')h+='<p class="action-hint" style="color:var(--crimson)">任务失败：'+esc((j&&j.error)||'未知错误')+'</p>';
p.innerHTML=h;p.hidden=false;
}
async function bkPoll(id,pid){
for(var i=0;i<1200;i++){
if(pid!==BK.pid||!BK.job)return;
var j=null,run=null;
try{j=await getJSON(`/api/jobs/${id}`);}catch(err){}
if(j&&BK.job.digest){try{run=(await getJSON('/api/agent/runs?id='+encodeURIComponent(id))).run||null;}catch(e2){}}
if(j&&(j.status==='done'||j.status==='failed')){
BK.job.st=j.status;bkProg(j,run);
var r=j.result||{},ff=r.fetch_failed||[],M=(r.materials||[]).length,N=(r.chapters_total||BK.job.chs)-M;
if(j.status==='done')toast(r.cancelled?('已取消：已入库 '+M+' 章，'+N+' 章未完成'):(r.fetched_n||0)+' 章已入素材库（提炼 '+(r.distilled_n||0)+(r.degraded_n?' · 降级 '+r.degraded_n:'')+'）'+(ff.length?'，'+ff.length+' 章未完成':''),r.cancelled?WN:ff.length?WN:OK);
else toast('取文失败：'+(j.error||'未知错误'),ER);
refreshJobs();return;}
if(j){BK.job.st='run';bkProg(j,run);}
await new Promise(function(z){setTimeout(z,900)});
}
}
// T4：原始章节 bkOrigToggle 已迁 @view:material（消费链与 DOM 均在素材抽屉；
// 台账 A-2/A 类专项 2026-11-20）
// ── R4 导入弹窗 import-modal（书源实弹修复与导入弹窗设计 §三 2026-11-18）──
// 状态机 idle→parsing→previewing→importing（设计 §3.3）。解析=POST
// /api/booksource/import（零落库）；落库=import_apply（selections 按 URL +
// importKeep 三开关，后端 deduped_from/stored 透明计数）。
// D1 虚拟滚动：行高 30px 视窗 400px，滚动按 scrollTop 算窗口 ±5 行、行
// absolute 定位——3906 行只渲可见 ~20 行。D2 关键词(名称/分组/URL contains)
// +状态 chips+分组 chips(top-10 数据驱动)。D3「全选（当前筛选 N 条）」。
// D4 状态徽：新=success 竹绿/更新=warning 琥珀/已最新=queued 灰/已跳过=灰显
// 行+title 悬浮原因。D5 同 URL 合并一行「名称（N 版本取最新）」+▸ 展开看版本。
// D7 底部实时汇总。D8 kind≠bookSource→黄条类型化说明+表单灰显只读。
/*__IM_BEGIN__*/
var IM={st:'idle',tab:'paste',text:'',groups:[],skipped:[],counts:null,sel:{},exp:{},kw:'',stat:'all',grp:'',visible:[],kind:'bookSource',msg:'',allLatestOpen:false};
var IM_ROW=30,IM_VIEW=400,IM_BUF=5,IM_GTOP=10;
function imGroups(items,skipped){ // D5：同 URL 一组（首见序），组态取末条（apply 落库=最后一条）
var by={},order=[],rows=[],i,u,g;
for(i=0;i<items.length;i++){u=items[i].source.bookSourceUrl;
if(!by[u]){by[u]={url:u,items:[]};order.push(u);}
by[u].items.push(items[i]);}
for(i=0;i<order.length;i++){g=by[order[i]];
var anySel=false,j;for(j=0;j<g.items.length;j++){if(g.items[j].selected){anySel=true;break;}}
rows.push({t:'g',url:g.url,items:g.items,last:g.items[g.items.length-1],sel:anySel,n:g.items.length});}
for(i=0;i<skipped.length;i++)rows.push({t:'s',idx:skipped[i].index,reason:skipped[i].reason||'条目缺少 bookSourceUrl'});
return rows;}
function imLinear(){ // ▸ 展开的版本子行插在组行后（选中态按 URL 记在组上）
var out=[],i,k,g;
for(i=0;i<IM.groups.length;i++){g=IM.groups[i];out.push(g);
if(g.t==='g'&&IM.exp[g.url])for(k=0;k<g.items.length;k++)out.push({t:'v',v:g.items[k],url:g.url});}
return out;}
function imGtok(s){ // legado 分组常为逗号多值（玄幻,出版）→ 归一为空格分隔 token 串
return (s||'').replace(/[,，;；]+/g,' ').trim();}
function imMatch(r){ // D2 三轴过滤；版本子行随父组；跳过行只认 已跳过/全部 chip 与关键词（对原因）
var kw=IM.kw.toLowerCase(),s,g;
if(r.t==='v')return true;
if(r.t==='s'){if(IM.stat!=='all'&&IM.stat!=='skipped')return false;
if(IM.grp)return false;
return !kw||String(r.reason).toLowerCase().indexOf(kw)>=0;}
s=r.last.status;g=r.last.source.bookSourceGroup||'';
var hay=((r.last.source.bookSourceName||'')+'\n'+g+'\n'+r.url).toLowerCase();
if(IM.stat!=='all'&&IM.stat!==s)return false;
if(IM.grp){ // 分组 chip=token 级匹配（多值组任一 token 命中即中；（未分组）=空 token）
if(IM.grp==='（未分组）'){if(imGtok(g))return false;}
else if((' '+imGtok(g)+' ').indexOf(' '+IM.grp+' ')<0)return false;}
return !kw||hay.indexOf(kw)>=0;}
function imFilter(rows){var out=[],i;for(i=0;i<rows.length;i++)if(imMatch(rows[i]))out.push(rows[i]);return out;}
function imWindow(st,n){ // D1：scrollTop→[start,end) 行窗（±5 缓冲）
var a=Math.max(0,Math.floor(st/IM_ROW)-IM_BUF),b=Math.min(n,Math.ceil((st+IM_VIEW)/IM_ROW)+IM_BUF);
return [a,Math.max(a,b)];}
function imBadge(s){ // D4 状态徽：复用 badge 三色（success=竹绿新/warning=琥珀更新/queued=灰）
return '<span class="badge '+(s==='isNew'?'success':s==='isUpdate'?'warning':'queued')+'">'+(s==='isNew'?'新':s==='isUpdate'?'更新':'已最新')+'</span>';}
function imChips(){ // D2 状态 chips（合并行口径）+ D6 分组 chips（token 聚合 top-10）
var c={isNew:0,isUpdate:0,latest:0},i,j,g,gs={},go=[],h,k,p,
SB=[['all','全部'],['isNew','新'],['isUpdate','更新'],['latest','已最新']];
for(i=0;i<IM.groups.length;i++){g=IM.groups[i];
if(g.t!=='g')continue; // 跳过行无 last/selected，不进状态与分组统计（走 IM.skipped 计数）
c[g.last.status]++;
var parts=imGtok(g.last.source.bookSourceGroup).split(' ');
for(j=0;j<parts.length;j++){p=parts[j]||'（未分组）';
if(!gs[p]){gs[p]=0;go.push(p);}gs[p]++;}}
go.sort(function(a,b){return gs[b]-gs[a]||(a<b?-1:1);});go=go.slice(0,IM_GTOP);
h='';
for(i=0;i<SB.length;i++){k=SB[i][0];
h+='<button class="chip'+(IM.stat===k?' is-active':'')+'" data-imstat="'+k+'" type="button">'+SB[i][1]+' '+(k==='all'?IM.groups.length+IM.skipped.length:c[k])+'</button>';}
h+='<button class="chip'+(IM.stat==='skipped'?' is-active':'')+'" data-imstat="skipped" type="button" title="'+esc(IM.skipped.map(function(x){return '第 '+((x.index||0)+1)+' 条 '+(x.reason||'');}).join('；'))+'">⚠已跳过 '+IM.skipped.length+'</button>';
$('im-stat').innerHTML=h;
h='<button class="chip'+(IM.grp===''?' is-active':'')+'" data-imgrp="" type="button">全部分组</button>';
for(i=0;i<go.length;i++)h+='<button class="chip'+(IM.grp===go[i]?' is-active':'')+'" data-imgrp="'+esc(go[i])+'" type="button">'+esc(go[i])+' <span class="chip-count">'+gs[go[i]]+'</span></button>';
$('im-groups').innerHTML=h;}
function imPaintWin(){ // D1：canvas 撑总高，行 absolute top；只写 [start,end) 窗
var rows=IM.visible,n=rows.length,win=imWindow($('im-list').scrollTop,n),h='',i,r,
P='<div class="im-row" role="listitem" style="top:',C='<div class="im-row is-ver" role="listitem" style="top:',S='<div class="im-row is-skip" role="listitem" style="top:';
$('im-canvas').style.height=(n*IM_ROW)+'px';
for(i=win[0];i<win[1];i++){r=rows[i];
if(r.t==='g'){var s=r.last.source,nm=esc(s.bookSourceName||'（未命名）'),gp=esc(s.bookSourceGroup||'');
h+=P+i*IM_ROW+'px"><input type="checkbox" data-imurl="'+esc(r.url)+'" aria-label="书源 '+nm+'"'+(IM.sel[r.url]?' checked':'')+'><button class="im-exp" data-imexp="'+esc(r.url)+'" type="button" aria-label="展开或收起版本" aria-expanded="'+(IM.exp[r.url]?'true':'false')+'">'+(IM.exp[r.url]?'▾':'▸')+'</button><span class="im-name" title="'+nm+'">'+nm+(r.n>1?'（'+r.n+' 版本取最新）':'')+'</span><span class="im-grp" title="'+gp+'">'+gp+'</span>'+imBadge(r.last.status)+'</div>';}
else if(r.t==='v'){var v=r.v;
h+=C+i*IM_ROW+'px"><span class="im-verdot">└</span><span class="im-name">'+esc(v.source.bookSourceName||'（未命名）')+'</span><span class="im-grp">'+esc(v.source.bookSourceGroup||'')+'</span>'+imBadge(v.status)+'</div>';}
else h+=S+i*IM_ROW+'px" title="已跳过：'+esc(r.reason)+'"><input type="checkbox" disabled><span class="im-name">（第 '+(r.idx+1)+' 条）</span><span class="im-grp">'+esc(r.reason)+'</span><span class="badge queued">已跳过</span></div>';}
$('im-canvas').innerHTML=h;}
function imRepaint(){ // 过滤/勾选/展开变化后的重画（窗口+chips+全选标签+汇总同步）
IM.visible=imFilter(imLinear());
var n=0,sel=0,i,r;
for(i=0;i<IM.visible.length;i++){r=IM.visible[i];if(r.t==='g'){n++;if(IM.sel[r.url])sel++;}}
$('im-selall-t').textContent='全选（当前筛选 '+n+' 条）'; // D3 语义明示
$('im-shown').textContent='显示 '+IM.visible.length+' 行';
$('im-selall').checked=n>0&&sel===n;
imChips();imPaintWin();imSummary();imCollapseSync();}
// UIX #7：全部「已最新」（无新/无更新/无跳过）且未加任何筛选时，把 22 行平铺
// 折叠为一行摘要——信息密度过高时默认收起，点「展开清单」才看全表。独立节点实现，
// 不改 chips/全选/汇总既有口径（回归断言不受影响）。
function imCollapseSync(){
var cb=$('im-collapse'),lst=$('im-list'),sr=$('im-selrow');
if(!cb||!lst)return;
var allLatest=IM.groups.length>0&&!IM.skipped.length;
for(var i=0;i<IM.groups.length;i++)if(IM.groups[i].t==='g'&&IM.groups[i].last.status!=='latest'){allLatest=false;break;}
var plain=allLatest&&!IM.kw&&IM.stat==='all'&&!IM.grp;
cb.hidden=!plain;
if(!plain){lst.hidden=false;if(sr)sr.hidden=false;return;}
cb.textContent=(IM.allLatestOpen?'▾ 收起清单':'▸ 全部 '+IM.groups.length+' 源均为「已最新」，无需导入 — 展开清单');
lst.hidden=!IM.allLatestOpen;
if(sr)sr.hidden=!IM.allLatestOpen;}
function imSelN(){var n=0,u;for(u in IM.sel)if(IM.sel[u])n++;return n;}
function imSelAll(v){ // D3：全选/清空=当前筛选结果（IM.visible 组行；跳过行不可选）
var i,r;for(i=0;i<IM.visible.length;i++){r=IM.visible[i];if(r.t==='g')IM.sel[r.url]=v;}
imRepaint();}
function imSummary(){ // D7：已选按 URL 计；新增/更新按组终态
var n=imSelN(),x=0,y=0,i,g;
for(i=0;i<IM.groups.length;i++){g=IM.groups[i];
if(g.t==='g'&&IM.sel[g.url]){if(g.last.status==='isNew')x++;else if(g.last.status==='isUpdate')y++;}}
$('im-sum').textContent='已选 '+n+' 条 · 新增 '+x+' · 更新 '+y;
$('im-apply').disabled=!n;}
function imIngest(d){ // 预览响应→IM 状态；非书源包返回 false（D8 由调用方呈现）
if(!d||d.kind!=='bookSource'){IM.kind=(d&&d.kind)||'unknown';IM.msg=(d&&d.message)||'';
IM.groups=[];IM.skipped=[];IM.counts=null;IM.sel={};IM.exp={};return false;}
IM.kind='bookSource';IM.msg='';
IM.groups=imGroups(d.items||[],d.skipped||[]);
IM.skipped=d.skipped||[];IM.counts=d.counts||{};IM.sel={};IM.exp={};
var i,g;for(i=0;i<IM.groups.length;i++){g=IM.groups[i];
if(g.t==='g'&&g.sel)IM.sel[g.url]=true;}
return true;}
function imRo(on){ // D8：表单灰显只读（可读边界说明，不是冷漠拒绝）
$('im-src').classList.toggle('is-ro',on);
$('im-filters').hidden=on;}
function imNonSource(){ // D8 呈现（解析与 apply 两处共用）
$('im-warn').textContent=IM.msg;$('im-warn').hidden=false;
$('im-total').textContent='非书源包 · '+(IM.kind==='unknown'?'无法识别':IM.kind);
imRo(true);}
function imTab(t){IM.tab=t;
QA('#im-tabs .tab').forEach(function(x){x.classList.toggle('is-active',x.getAttribute('data-imtab')===t);});
$('im-paste').hidden=t!=='paste';$('im-url').hidden=t!=='url';$('im-file').hidden=t!=='file';}
function imKeep(){return {keep_name:$('im-keep-name').checked,keep_group:$('im-keep-group').checked,keep_enable:$('im-keep-enable').checked};}
function imBtns(on){QA('#im-parse,#im-parse-url,#im-parse-file').forEach(function(b){b.disabled=on;});}
function imOpen(){ // 回 idle：清三入口与预览（状态机 §3.3 首态）
IM.st='idle';IM.text='';IM.allLatestOpen=false;imIngest(null);
IM.kw='';IM.stat='all';IM.grp='';IM.visible=[];
$('im-text').value='';$('im-url-in').value='';$('im-file-in').value='';$('im-kw').value='';
$('im-warn').hidden=true;$('im-prog').hidden=true;imRo(false);
$('im-total').textContent='';
$('im-canvas').innerHTML='';$('im-canvas').style.height='0px';
imTab('paste');imSummary();
openDlg('im','#im-tabs .tab');}
function imClose(){closeDlg('im');IM.st='idle';}
async function imParse(text){ // parsing→previewing；importKeep 开关变更亦经此重解析（预览即落库形态）
if(!text||!text.trim())return toast('内容为空：先粘贴 JSON / 填 URL / 选文件',WN);
IM.st='parsing';IM.text=text;
$('im-prog').hidden=false;imBtns(true);
// 真实耗时可见（2026-11-23 判例：大包 7-20MB 需 10-25s，旧提示写「1-2s」致用户
// 误判卡死而关窗口——虚假快提示比无提示更危险）
var _t0=Date.now(),_tick=setInterval(function(){var el=$('im-prog-t');if(el)el.textContent=' 已等 '+Math.round((Date.now()-_t0)/1000)+'s';},1000);
try{
var d=await postJSON('/api/booksource/import',Object.assign({confirm:true,text_or_url:text},imKeep()));
if(!imIngest(d)){imNonSource();imSummary();return;}
IM.st='previewing';
IM.kw='';IM.stat='all';IM.grp='';$('im-kw').value='';
$('im-warn').hidden=true;imRo(false);
$('im-total').textContent='共 '+IM.groups.length+' 源'+(IM.counts.dupUrls?' · 重复 URL '+IM.counts.dupUrls:'')+(IM.skipped.length?' · 跳过 '+IM.skipped.length:'');
$('im-list').scrollTop=0;
imRepaint();
}catch(err){toast('解析失败：'+err.message,ER);}
finally{clearInterval(_tick);$('im-prog').hidden=true;setTimeout(function(){var el=$('im-prog-t');if(el)el.textContent='';},300);imBtns(false);}}
async function imApply(btn){ // importing→done；apply 后关窗+书源视图面刷新（引擎灯重探）
var urls=[],i,g;for(i=0;i<IM.groups.length;i++){g=IM.groups[i];if(IM.sel[g.url])urls.push(g.url);}
if(!urls.length)return toast('请先勾选要导入的书源（可配合过滤与全选当前筛选）',WN);
IM.st='importing';btn.disabled=true;
try{
var d=await postJSON('/api/booksource/import_apply',Object.assign({confirm:true,text_or_url:IM.text,selections:urls.map(function(u){return {bookSourceUrl:u,selected:true};})},imKeep()));
if(d.kind&&d.kind!=='bookSource'){imIngest(d);imNonSource();toast(IM.msg,WN);return;}
toast('已导入 '+(d.stored||0)+' 源（选择 '+(d.deduped_from||0)+' 条 · 去重后落库）',OK);
imClose();bkLamp();
}catch(err){toast('导入失败：'+err.message,ER);}
finally{btn.disabled=false;if(IM.st==='importing')IM.st='previewing';}}
/*__IM_END__*/
// ── B1 本地书架（2026-11-26）────────────────────────────────────────
// 设计正典=《musespiral-三线扩展设计-本地TXT书籍-视觉编辑2-多媒体-2026-11-26》
// §1.4：书籍视图三 tab 之「本地书架」；点书卡**不在本视图渲染详情**——直接开
// 阅读面板（reader 视图），origin=`localbook:<id>` 由面板按前缀分派到
// /api/localbook/{info,toc,chapter}（零重构复用）。书架自身三件事：导入
// （路径输入，与 dir 源同风格——本地单用户工具，不依赖文件选择器）、
// 网格渲染（封面渐变/章节数/字数/编码徽章/未识别标注）、点卡开面板 + 下架。
var LBK={books:[],fail:'',loading:false};
function lbkCard(b){
// 未识别章节结构如实标注（设计 §1.2 的诚实性承诺）——不写「0 章」冒充空书
var un=b.structure==='fixed';
var chap=un?'未识别章节结构':((b.chapters||0)+' 章');
var meta='<span>'+esc(chap)+'</span>'+(b.chars?'<span>'+esc(lbWan(b.chars))+'</span>':'')+
'<span class="badge lb-enc '+lbEncClass(b.charset)+'">'+esc(b.charset||'?')+'</span>';
return '<div class="card lb-card" role="button" tabindex="0" data-lbid="'+esc(b.id)+'" aria-label="打开本地书 '+esc(b.title||'')+'">'+
'<div class="lb-cover" style="background:'+esc(lbCoverStyle(b.id))+'">'+esc(String(b.title||'?').slice(0,2))+'</div>'+
'<div class="lb-title" title="'+esc(b.path||'')+'">'+esc(b.title||'(无题)')+'</div>'+
'<div class="lb-meta">'+meta+'</div>'+
'<button class="btn btn-ghost lb-del" type="button" data-lbdel="'+esc(b.id)+'" aria-label="下架 '+esc(b.title||'')+'" title="下架（不删你的文件）">下架</button></div>';
}
function lbkPaint(){
var host=$('bk-local');if(!host)return;
if(LBK.loading){host.innerHTML='<div class="skel"><div class="skel-line w90"></div><div class="skel-line w70"></div></div>';return;}
if(LBK.fail){host.innerHTML=loadFailHTML('本地书架',LBK.fail,'lbkLoad');return;}
var h='<div class="action-row lb-bar"><input class="input lb-path" id="lb-path" placeholder="TXT 文件绝对路径（如 /Users/你/books/星河彼岸.txt）" aria-label="要导入的 TXT 路径">'+
'<button class="btn btn-primary" id="lb-add" type="button">＋ 导入 TXT</button>'+
'<span class="action-hint">只读你磁盘上的文件，不入库复制</span></div>';
if(!LBK.books.length){
h+='<div class="empty"><div class="empty-icon" data-icon="docs"></div><div class="empty-title">书架还空着</div>'+
'<div class="empty-text">把一本 .txt 的完整路径填到上面，点「导入 TXT」。书不会入库复制——书架只记下文件位置、编码与章节偏移，正文永远读你磁盘上的原文件。</div></div>';
}else{
h+='<div class="card-grid lb-grid">'+LBK.books.map(lbkCard).join('')+'</div>';
}
host.innerHTML=h;
mountChrome();
var add=$('lb-add');if(add)add.addEventListener('click',function(){lbkAdd(this);});
var inp=$('lb-path');if(inp)inp.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229||e.key!=='Enter')return;
lbkAdd($('lb-add'));});
var grid=host.querySelector('.lb-grid');
if(grid)grid.addEventListener('click',function(e){
if(e.target.closest('[data-lbdel]'))return; // 下架按钮走 bindBooks 的委托
var c=e.target.closest('[data-lbid]');if(!c)return;
lbkOpen(c.getAttribute('data-lbid'));});
if(grid)grid.addEventListener('keydown',function(e){
if(e.key!=='Enter'&&e.key!==' ')return;
var c=e.target.closest('[data-lbid]');if(!c||e.target.closest('[data-lbdel]'))return;
e.preventDefault();lbkOpen(c.getAttribute('data-lbid'));});
}
function lbkLoad(){
LBK.loading=!LBK.books.length;LBK.fail='';lbkPaint();
getJSON('/api/localbook/list').then(function(d){
LBK.books=Array.isArray(d.books)?d.books:[];LBK.fail='';LBK.loading=false;lbkPaint();
}).catch(function(err){LBK.loading=false;LBK.fail=err.message||'服务未响应';lbkPaint();});
}
async function lbkAdd(btn){
var inp=$('lb-path'),path=inp?inp.value.trim():'';
if(!path)return toast('先填 TXT 的完整路径',WN);
if(btn)btn.disabled=true;
try{
var d=await postJSON('/api/localbook/add',{path:path,confirm:true});
var b=(d&&d.book)||{};
toast('已导入《'+(b.title||'')+'》· '+(b.structure==='fixed'?'未识别章节结构':(b.chapters||0)+' 章')+' · '+(b.charset||''),OK);
if(inp)inp.value='';
LBK.books=[];lbkLoad();
}catch(err){toast('导入失败：'+err.message,ER);}
finally{if(btn)btn.disabled=false;}
}
async function lbkRemove(id,title){
var ok=await askConfirm({title:'下架这本书？',message:'《'+(title||'')+'》会从书架移除（章节偏移与元数据一并删除）。你磁盘上的 TXT 文件不受任何影响；已入素材库的章节素材也保留。',confirmText:'下架'});
if(!ok)return;
try{await postJSON('/api/localbook/remove',{id:id,confirm:true});
toast('已下架',OK);LBK.books=[];lbkLoad();}
catch(err){toast('下架失败：'+err.message,ER);}
}
async function lbkOpen(id){
var b=LBK.books.filter(function(x){return x.id===id;})[0]||{};
try{
await ensureView('reader');
// origin=localbook:<id>：阅读面板按前缀分派到 localbook 端点（零重构复用）
VAPI.reader.openBook({origin:'localbook:'+id,originName:'本地: '+(b.title||'TXT'),
name:b.title||'',author:b.author||'',bookUrl:''});
}catch(err){toast('阅读面板装载失败：'+err.message,ER);}
}
// 路由入口（原 renderRoute books 分支整体迁入——A 类专项：分支归视图）
// R4 #books 三子态（hash 驱动）：默认搜索（占位）/ 详情 ?book=&source= / 订阅 ?tab=subs
VAPI.books={enter:function(route){
var tab=route.params.get('tab');
if(tab==='subs')bkMode('subs');
else if(tab==='local'){bkMode('local');lbkLoad();}
else if(tab==='decon'){bkMode('decon');bkMountDecon();}
else if(route.params.get('book')&&route.params.get('source'))bkOpen(route.params.get('book'),route.params.get('source'),route.params.get('name')||'');
else bkMode('search',route.params.get('search'));
}};
// 拆书面板（拆书设计 §7.1 M2）：进 #books?tab=decon 才经 __msDist.loadDeconstructPanel 装载
// （懒加载块，不进首屏；与 multimodal_panel 同款挂载契约）。装载失败占位+可重试，不拖垮书架。
var DECON={handle:null,loading:false};
function bkMountDecon(){
var h=$('bk-deconstruct');
if(!h)return;
if(DECON.handle){var ph=DECON.handle;DECON.handle=null;try{ph.destroy&&ph.destroy();}catch(e){}}
var d=window.__msDist;
if(!d||!d.loadDeconstructPanel){h.innerHTML='<p class="bk-decon-err">拆书模块尚未就绪（前端产物未构建）</p>';return;}
d.loadDeconstructPanel().then(function(mod){
if(routeInfo().name!=='books')return; // 切走即丢弃
DECON.handle=mod.mountDeconstructPanel(h);
}).catch(function(err){
if(window.console&&console.error)console.error('loadDeconstructPanel:',err);
h.innerHTML='<div class="empty"><div class="empty-text">拆书模块装载失败（'+esc((err&&err.message)||err)+'）</div></div>';
});
}
function bindBooks(){
bindBookSubs();
// ── R4 #books + R3.5 提炼触点绑定 ──
bkDigestInit();
// B1 本地书架：三 tab 点击即改 hash——hash 是唯一状态源（后退/深链天然可用，
// 视图内不另存 tab 变量）
$('bk-tabs').addEventListener('click',function(e){
var t=e.target.closest('[data-bktab]');if(!t)return;
var v=t.getAttribute('data-bktab');
location.hash=v==='search'?'#books':('#books?tab='+v);});
// 下架入口委托在 #bk-local（网格随 innerHTML 重建，逐卡绑定会被冲掉）
$('bk-local').addEventListener('click',function(e){
var d=e.target.closest('[data-lbdel]');if(!d)return;
e.stopPropagation();
var id=d.getAttribute('data-lbdel');
var b=LBK.books.filter(function(x){return x.id===id;})[0]||{};
lbkRemove(id,b.title||'');
});
$('bk-subs-btn').addEventListener('click',function(){location.hash='#books?tab=subs';});
$('bk-subs-back').addEventListener('click',function(){location.hash='#books';});
// FEAT-5 空态引导：搜索态占位引导卡的可行动按钮（现在就能做的事，而非等待 R4 批）
$('bk-guide-subs').addEventListener('click',function(){location.hash='#books?tab=subs';});
$('bk-guide-import').addEventListener('click',imOpen);
bkResBind();
// 体验模式一键开（2026-11-23）：引擎未建设期也能跑通「搜索→选书→选章→入素材库」
// ——后端写用户配置文件后提示重启（launchd 进程不继承 shell env）
$('bk-guide-demo').addEventListener('click',async function(){
var btn=this;btn.disabled=true;
try{
await postJSON('/api/action/bookengine_demo',{confirm:true,mode:'on'});
toast('体验模式已开——请重启 Studio 生效：~/.musespiral/local/ctl.sh restart',OK);
}catch(err){toast('开启失败：'+err.message,ER);}
finally{btn.disabled=false;}});
$('bk-search-box').addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229||e.key!=='Enter')return;
if(!this.value.trim())return;
bkSearch(this.value.trim());});

// 书籍搜索（2026-11-23 接线批）：后端 job book_search 早已就绪，前端此前只是
// 「R4 批开放」占位 toast——体验模式一开就等于把可用功能藏起来。本接线：
// POST /api/book/search → job → 轮询 → 渲染结果卡（点结果进详情态）
async function bkSearch(key){
var box=$('bk-search-box');if(box.disabled)return;
$('bk-guide').hidden=true;$('bk-results').hidden=false;
$('bk-res-n').textContent='…';$('bk-res-meta').textContent=' 搜索中';
$('bk-res-list').innerHTML='<div class="skel"><div class="skel-line w90"></div><div class="skel-line w70"></div></div>';
try{
var d=await postJSON('/api/book/search',{confirm:true,key:key});
if(!d.ok){bkResEmpty(d.error||d.message||'搜索失败');return;}
var j=await waitForJob(d.job_id);
var r=j.result||{};
if(j.status!=='done'){bkResEmpty(r.error||('搜索失败（'+j.status+'）'));return;}
bkResPaint(key,r);
}catch(err){bkResEmpty(err.message||'搜索失败');}
}
function bkResEmpty(msg){
$('bk-res-n').textContent='0';$('bk-res-meta').textContent='';
$('bk-res-list').innerHTML='<div class="empty"><div class="empty-text">'+esc(msg)+'</div></div>';
}
function bkResPaint(key,r){
var items=r.items||[];
$('bk-res-n').textContent=String(items.length);
var meta=[];if(r.total!=null)meta.push('共 '+r.total);if(r.searched!=null)meta.push('搜 '+r.searched+' 源');
$('bk-res-meta').textContent=meta.length?' · '+meta.join(' · '):'';
if(!items.length){bkResEmpty('没有找到与「'+key+'」相关的书');return;}
var h='',i,it;
for(i=0;i<items.length;i++){it=items[i]||{};
h+='<button class="bk-res-row" type="button" data-bku="'+esc(it.bookUrl||'')+'" data-bks="'+esc(it.origin||'')+'" data-bkn="'+esc(it.name||'')+'" aria-label="打开书籍 '+esc(it.name||'')+'">'
+'<span class="bk-res-name">'+esc(it.name||'(未命名)')+'</span>'
+'<span class="bk-res-author">'+esc(it.author||'')+'</span>'
+(it.kind?'<span class="bk-res-kind">'+esc(it.kind)+'</span>':'')
+(it.lastChapter?'<span class="bk-res-ch">'+esc(it.lastChapter)+'</span>':'')
+'<span class="bk-res-src">'+esc(it.originName||'')+'</span></button>';}
$('bk-res-list').innerHTML=h;
}
function bkResBind(){var el=$('bk-res-list');if(!el)return;
el.addEventListener('click',function(e){
var row=e.target.closest('[data-bku]');if(!row)return;
var bu=row.getAttribute('data-bku'),su=row.getAttribute('data-bks'),nm=row.getAttribute('data-bkn');
if(bu)bkOpen(bu,su,nm);});}
$('bk-filter').addEventListener('input',function(){
var v=this.value.trim(),had=!!BK.filter;BK.filter=v;
if(!v){if(had)bkPaint();return;}
bkFilter();});
$('bk-specs').addEventListener('click',function(e){var c=e.target.closest('[data-bkspec]');if(c)bkSpecSet(c.getAttribute('data-bkspec'));});
$('bk-range-apply').addEventListener('click',bkRangeApply);
$('bk-toc').addEventListener('change',function(e){
var t=e.target;if(!t.getAttribute||!t.getAttribute('data-bkurl'))return;
BK.sel[t.getAttribute('data-bkurl')]=t.checked;
BK.spec='';bkChips();bkSync();});
$('bk-toc').addEventListener('click',function(e){
var vs=e.target.closest('[data-bkvsel]');if(!vs)return;
e.preventDefault();e.stopPropagation();
bkVolSel(+vs.getAttribute('data-bkvsel'));});
// details toggle 不冒泡——捕获监听承接（500+ 章按需渲染的展开时点）
$('bk-toc').addEventListener('toggle',function(e){
var d=e.target;
if(d.tagName==='DETAILS'&&d.open){
var pi=d.querySelector('.toc-rows[data-pending]');
if(pi)bkRenderRows(pi);}},true);
$('bk-src-sel').addEventListener('change',function(){
var v=this.value;if(!v)return;
BK.sourceUrl=v;bkOpen(BK.bookUrl,v,BK.name);});
$('bk-digest').addEventListener('change',function(){
BK.digest=this.checked;$('bk-digest-off').hidden=BK.digest;
try{localStorage.setItem('musespiral-book-digest',this.checked?'1':'0')}catch(e){}});
$('bk-import-btn').addEventListener('click',function(){bkImport(this);});
// 取消=POST /api/jobs/cancel（2026-11-18 集成轮落地，正典 §2.2）：协作式取消
// 于检查点生效（取文逐章/提炼逐 pass）——已完成章保留入库，未完成章放弃；
// 终态回报 job done+result.cancelled，M/N 由 bkPoll 终态 toast 明列。
$('bk-prog').addEventListener('click',function(e){
var b=e.target.closest('[data-bkcancel]');if(!b)return;
b.disabled=true;
postJSON('/api/jobs/cancel',{job_id:BK.job.id,confirm:true}).then(function(d){
if(d.cancelled){toast('取消请求已发送——正在于检查点收束（已完成章保留）',WN);}
else{toast('任务已终态，无需取消',WN);b.disabled=false;}
}).catch(function(err){toast('取消失败：'+err.message,ER);b.disabled=false;});
});
// ── R4 导入弹窗绑定（#books 订阅态入口 + 三入口 tabs + 过滤/勾选/滚动委托）──
$('im-open').addEventListener('click',imOpen);
$('im-close').addEventListener('click',imClose);
$('im-cancel').addEventListener('click',imClose);
$('im').addEventListener('click',function(e){if(e.target===this)imClose();});
$('im-tabs').addEventListener('click',function(e){var t=e.target.closest('[data-imtab]');if(t)imTab(t.getAttribute('data-imtab'));});
$('im-parse').addEventListener('click',function(){imParse($('im-text').value);});
$('im-parse-url').addEventListener('click',function(){imParse($('im-url-in').value);});
$('im-file-in').addEventListener('change',function(){
var f=this.files&&this.files[0];if(!f)return;
f.text().then(function(t){return imParse(t);}).catch(function(err){toast('读取文件失败：'+err.message,ER);});});
$('im-collapse').addEventListener('click',function(){IM.allLatestOpen=!IM.allLatestOpen;imCollapseSync();});
$('im-list').addEventListener('scroll',imPaintWin); // D1：滚动只重画窗口
$('im-kw').addEventListener('input',function(){IM.kw=this.value.trim();imRepaint();});
$('im-stat').addEventListener('click',function(e){var c=e.target.closest('[data-imstat]');if(!c)return;IM.stat=c.getAttribute('data-imstat');imRepaint();});
$('im-groups').addEventListener('click',function(e){var c=e.target.closest('[data-imgrp]');if(!c)return;IM.grp=c.getAttribute('data-imgrp');imRepaint();});
$('im-selall').addEventListener('change',function(){imSelAll(this.checked);});
$('im-canvas').addEventListener('change',function(e){
var u=e.target.getAttribute&&e.target.getAttribute('data-imurl');if(!u)return;
IM.sel[u]=e.target.checked;imRepaint();});
$('im-canvas').addEventListener('click',function(e){
var b=e.target.closest('[data-imexp]');if(!b)return;
var u=b.getAttribute('data-imexp');
if(IM.exp[u])delete IM.exp[u];else IM.exp[u]=true;
imRepaint();});
QA('#im-keep-name,#im-keep-group,#im-keep-enable').forEach(function(s){
s.addEventListener('change',function(){if(IM.text&&IM.st==='previewing')imParse(IM.text);});});
$('im-apply').addEventListener('click',function(){imApply(this);});
document.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Escape'&&!$('im').hidden)imClose();});
}
bindBooks();
// @endview
// @view:compose
// Phase C F71 封面工坊（视觉设计，/api/visual 族真预览；/api/action/cover 保留为 CLI 对齐面）
// 评审补批 P1-3：面板自 #article·actions 搬入 #compose 右栏折叠区（cm-visual）；
// 取材自 CV.art（compose=会话正稿 d.final_article），空值则纯参数渲染（article:null）
var CV={tpl:'vermilion-slab',pr:[],svg:'',h:0,q:0,art:'',presetFail:''};
function cvP(){return{title:$('cv-title').value,hook:$('cv-hook').value,font_size:$('cv-fs').value,align:$('cv-al').value};}
function cvGo(){
if(!CV.svg)$('cv-prev').innerHTML='<div class="cv-skel"></div>';
var n=++CV.q;
postJSON('/api/visual/render',{confirm:true,template:CV.tpl,params:cvP(),spec:'mp',article:CV.art||null}).then(function(d){
if(n!==CV.q)return;
CV.svg=d.svg;$('cv-prev').innerHTML=d.svg;
if(!$('cv-title').value){$('cv-title').value=(d.params&&d.params.title)||'';$('cv-hook').value=(d.params&&d.params.hook)||'';}
}).catch(function(err){if(CV.svg)$('cv-prev').innerHTML=CV.svg;toast('预览失败：'+err.message,ER);});
}
function cvEdit(){clearTimeout(CV.h);CV.h=setTimeout(cvGo,300);}
function cvChips(){
var h=[['vermilion-slab','朱砂拓'],['indigo-slab','青黛拓']].map(function(t){return '<button class="chip'+(CV.tpl===t[0]?' is-active':'')+'" data-cvt="'+t[0]+'">'+t[1]+'</button>';}).join(''),m=(CV.pr||[]).filter(function(p){return p.kind==='cover'&&p.template;});
if(m.length)h+='<span class="cv-grp">我的模板</span>'+m.map(function(p){return '<button class="chip" data-cvt="'+esc(p.template)+'" title="预设 '+esc(p.id)+'">'+esc(p.label||p.id)+'</button>';}).join('');
// P0-3：预设读取失败显形（内置两模板仍可用，我的模板列表读不出时出卡）
if(CV.presetFail)h+=loadFailHTML('封面模板预设',CV.presetFail,'cvLoadPresets');
$('cv-tpl').innerHTML=h;
}
// P0-3：presets 加载自 recycle cvInit 拆出（cvInit 每次进面板都重置表单，
// 失败重试不应清空已填内容）——成功/失败都重绘 chips
function cvLoadPresets(){
getJSON('/api/visual/presets').then(function(d){CV.pr=d.items||[];CV.presetFail='';cvChips();}).catch(function(err){CV.presetFail=err.message||'服务未响应';cvChips();});
}
function cvInit(path){
CV.tpl='vermilion-slab';CV.svg='';CV.q++;CV.art=path||'';
$('cv-title').value='';$('cv-hook').value='';$('cv-prev').innerHTML='';
cvChips();cvGo();
cvLoadPresets();
}
async function cvExport(btn){
btn.disabled=true;
try{
await postJSON('/api/visual/save',{confirm:true,article:CV.art,kind:'cover',template:CV.tpl,params:cvP(),spec:'mp'});
var d=await postJSON('/api/visual/export',{confirm:true,article:CV.art,kind:'cover'});
var j=await waitForJob(d.job_id),r=j.result||{};
if(j.status==='failed'||r.ok===false)toast('导出失败：'+(r.error||j.error||'未知错误'),ER);
else toast('导出完成：'+(String(r.png||'cover.png').split('/').pop())+' '+((r.size&&r.size[0])?r.size[0]+'×'+r.size[1]:''),OK);
await refreshArticleState();
}catch(err){toast('导出失败：'+err.message,ER);}
finally{btn.disabled=false;}
}
async function cvPreset(btn){
var id=$('cv-pid').value.trim();
if(!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(id)){toast('模板 id 须为 kebab（小写字母/数字/连字符）',ER);return;}
btn.disabled=true;
try{
await postJSON('/api/visual/preset',{confirm:true,id:id,label:$('cv-pl').value.trim()||id,template:CV.tpl,params:cvP(),kind:'cover'});
closeDlg('cv-pm');toast('模板已保存：'+id,OK);
CV.pr=(await getJSON('/api/visual/presets')).items||[];cvChips();
}catch(err){toast('模板保存失败：'+err.message,ER);}
finally{btn.disabled=false;}
}
var CM_ACT={keep:'保留',adopt_edited:'改后采纳',discard:'已丢弃'};
async function cmRe(){await loadComposeDetail(state.cslug,true);renderCompose();}   // 刷新链（8 处共用）
// 闭环收口 C5（前端设计 §5.3）插图：共享生成抽屉（context=compose，预置 16:9）；采纳并把图复制进当前会话的文章
// 目录（insert_media：已有正稿用正稿，否则用会话 draft.md），markdown 图片块追加到「当前选中区块」末尾——选中=
// 最近点过的块（cmSel，#cm-blocks 的 focusin 记），没点过=最后一块。插进去的是草稿内容：仍走保留/改后采纳/
// 丢弃（保留时工作副本与原块不同就按 adopt_edited 落库，见 cmKeepBody）。insert_media 失败由共享块单独提示
var cmSel='';
function cmIllus(a){
var r=cmRound(state.cround),w=r?cmWorkBlocks(r):null;   // w=工作副本的块数组
if((state.csd||{}).status!=='composing')return toast('会话已采纳入稿，不能再插图',WN);   // 抽屉开着时会话被采纳：别留孤儿图
if(!w)return toast('本轮还没有草稿块——先生成一轮再插图',WN);
var i=cmIdx(cmSel);if(i<0)i=w.length-1;
return postJSON('/api/action/insert_media',{id:a.id,path:(state.csd||{}).final_article||state.cslug+'.compose/draft.md',confirm:true}).then(function(j){
w[i].text=String(w[i].text||'').replace(/\s+$/,'')+'\n\n![]('+j.rel+')';cmSel=w[i].id;renderCmBlocks();
var el=cmBlockEl(cmSel);if(el)el.scrollIntoView({block:'nearest'});});
}
function blockHtml(b){return mdToHtml(b.text,'');}
// loadCompose/loadComposeDetail 真身已迁 core 段共享块（消费点含 core 路由+insight
// 数据装载；台账 A-5——A 类专项 2026-11-20）
async function cmNew(){
var slug=$('cm-new-slug').value.trim();
if(!slug){toast('slug 不能为空',ER);return;}
try{await postJSON('/api/compose/new',{slug:slug,title:$('cm-new-title').value.trim()||slug,confirm:true});
$('cm-new-slug').value=$('cm-new-title').value='';
await loadCompose(true);toast('会话已建：'+slug,OK);
location.hash='#compose?s='+encodeURIComponent(slug);return true;}
catch(err){toast('建会话失败：'+err.message,ER);}
}
async function addCmSource(path,sections){
if(!state.cslug){toast('先建会话再入素材',ER);return;}
var body={slug:state.cslug,path:path,confirm:true};
if(sections)body.sections=sections;
try{var d=await postJSON('/api/compose/add',body);
var nm=String(d.path||path).split('/').pop();
state.cmPaths[nm]=path;
if(d.known_sections)state.cmKnown[nm]=d.known_sections;
$('cm-add-path').value='';
toast('素材已入池：'+nm,OK);
await cmRe();}
catch(err){toast('加入素材失败：'+err.message,ER);}
}
// ── N-2「我的素材」直引（2026-11-21，设计 §3.3 引用自己）────────────────
// POST /api/compose/add 带 material_id（三选一扩展面）——prompt 侧取素材
// payload.text，池内虚拟定位符 material://<id>；移除走 removeCmSource 同一
// 后端（material:// 原样匹配，store.py N-2 分支）。与文件路径形态互不影响。
async function cmAddMaterial(id){
if(!state.cslug){toast('先建会话再入素材',ER);return;}
try{var d=await postJSON('/api/compose/add',{slug:state.cslug,material_id:id,confirm:true});
state.cmPaths[d.path]=d.path;
toast('素材已入池：'+d.path,OK);
await cmRe();}
catch(err){toast('加入素材失败：'+err.message,ER);}
}
// F-C（2026-11-18）：素材撤池——confirm 连坐文案=素材勾选章节/全文+已生成轮次
// 保留（块归因 source_ref 在生产代码无赋值处，原「草稿中 N 块」计数恒 0 为
// 死代码，2026-11-18 集成修复判例）；POST remove_source（响应 sections→成功
// toast）→ 池行恢复「加入」+ 右栏 cm-sources 重拉。
async function removeCmSource(path){
if(!state.cslug){toast('先建会话',ER);return;}
var nm=path.split('/').pop(),ps=((state.csd||{}).sources||[]).filter(function(s){return s.path===nm;})[0],ns=(ps||{}).sections||[];
var msg='移除「'+nm+'」？'+(ns.length?'该素材已选 '+ns.length+' 章，移除后后续再生成不再取其内容。':'该素材为全文入池，移除后后续再生成不再取其内容。')+(((state.csd||{}).rounds||[]).length?'已生成轮次保留，不再回改。':'');
if(!await askConfirm({title:'移除',message:msg,confirmText:'移除'}))return;
try{var d=await postJSON('/api/compose/remove_source',{slug:state.cslug,path:path,confirm:true});
toast('已移出:'+nm+(d.sections&&d.sections.length?'（已选 '+d.sections.length+' 章）':''),OK);
await cmRe();}
catch(err){toast('移除失败：'+err.message,ER);}
}
// ── N-2 素材池双 tab（2026-11-21）────────────────────────────────────────
// 「发现候选」（原有 ≥80 高分池）+「✦ 我的素材」（站内直引素材库——复用
// GET /api/materials 数据面，只列带 payload.text 可进 prompt 的行；加入走
// cmAddMaterial(material_id)，移除走 removeCmSource 的 material://<id> 定位符（同
// 一后端）。tab 态/检索词为视图局部变量（CMTAB/cmMtQ）；我的素材清单
// cmMine 首次切入异步拉取（limit=200 一次，检索纯客户端过滤不回打 API）。
var CMTAB='disc',cmMtQ='',cmMine=null,cmMineFail='';
function cmMineRows(added){
var L=(cmMine||[]).filter(function(m){
// D4' 修复（2026-11-26）：localbook 素材正文不入 payload（红线），经
// uri localbook: 前缀放行——生成侧 prompt.py 同步现取（双端同一判据）
if(!(m.payload||{}).text&&String((m.origin||{}).uri||'').indexOf('localbook:')!==0)return false;
if(cmMtQ){var _pl=m.payload||{},hay=(String(m.title||'')+' '+String((m.origin||{}).title||'')+' '+String(_pl.text||'')).toLowerCase();if(hay.indexOf(cmMtQ.toLowerCase())<0)return false;} // D15：API 的 title 在 origin.title
return true;
}).slice(0,20);
return L.length?L.map(function(m){
var vp='material://'+m.id;
return '<div class="cm-pool-row"><span class="badge '+(m.score>=80?'pass':'queued')+'">'+(m.score==null?'—':m.score)+'</span><span class="cm-pool-t" title="'+esc(m.title||(m.origin||{}).title||m.id)+'">'+esc(m.title||(m.origin||{}).title||m.id)+'</span>'+(added[vp]?'<button class="btn mat-del cm-rm" data-cm-mtrm="'+esc(m.id)+'">移除</button>':'<button class="btn" data-cm-mtadd="'+esc(m.id)+'">加入</button>')+'</div>';
}).join(''):'<p class="action-hint">'+(cmMtQ?'素材库未命中『'+esc(cmMtQ)+'』':'素材库暂无带正文的素材——先在素材库采集，或 ⌘⇧I 记一条灵感。')+'</p>';
}
function cmMineHtml(){return (cmMineFail&&!cmMine.length)?loadFailHTML('我的素材',cmMineFail,'cmMineLoad'):cmMineRows(cmAddedMap());}
function cmMinePaint(){
var host=$('cm-mine-list');
if(host)host.innerHTML=cmMineHtml();
}
function cmAddedMap(){
var added={};
((state.csd&&state.csd.sources)||[]).forEach(function(s){added[s.path]=1;});
return added;
}
function cmMineLoad(){
// P0-3：失败≠「暂无带正文的素材」——catch 显形，cmMineFail 由渲染层出卡；D5：主路外并拉本地书源
// （两路取数与去重在 core 的 loadCmMine——闭环收口 C5 迁入）
loadCmMine().then(function(rows){cmMine=rows;cmMineFail='';renderCmPool();}).catch(function(err){cmMine=[];cmMineFail=err.message||'服务未响应';renderCmPool();});
}
function renderCmPool(){
var added=cmAddedMap(),cand;
cand=(state.discover||[]).filter(function(c){return (c.score||0)>=80;}).slice(0,6);
$('cm-pool').innerHTML=
'<div class="chips" style="margin-bottom:8px"><button class="chip'+(CMTAB==='disc'?' is-active':'')+'" data-cmt="disc">发现候选</button><button class="chip'+(CMTAB==='mine'?' is-active':'')+'" data-cmt="mine">✦ 我的素材</button></div>'+
(CMTAB==='mine'
?'<div class="pub-toolbar" style="margin-bottom:8px"><input id="cm-mt-q" class="input" placeholder="搜我的素材（标题/正文）…" value="'+esc(cmMtQ)+'"></div><div id="cm-mine-list">'+cmMineHtml()+'</div>'
:(cand.length?cand.map(function(c){
var nm=String(c.path).split('/').pop();
return '<div class="cm-pool-row"><span class="badge '+(c.score>=90?'pass':'warn')+'">'+c.score+'</span><span class="cm-pool-t" title="'+esc(c.path)+'">'+esc(c.title||nm)+'</span>'+(added[nm]?'<button class="btn mat-del cm-rm" data-cm-rm="'+esc(c.path)+'">移除</button>':'<button class="btn" data-cm-add="'+esc(c.path)+'">加入</button>')+'</div>';
}).join(''):'<p class="action-hint">发现引擎暂无 ≥80 候选——用下方手动添加，或先在素材页刷新采集。</p>'));
}
function renderCmSources(){
var ss=(state.csd&&state.csd.sources)||[];
$('cm-sources').innerHTML=ss.length?ss.map(function(s){
var known=state.cmKnown[s.path],path=state.cmPaths[s.path],secs;
if(known&&path){
secs='<div class="cm-secs">'+known.map(function(k){
return '<label class="cm-sec"><input type="checkbox" data-cm-sec="'+esc(path)+'" value="'+esc(k)+'"'+(s.sections.indexOf(k)>=0?' checked':'')+'>'+esc(k)+'</label>';
}).join('')+'<span class="muted">已选 '+s.sections.length+'/'+known.length+' 章'+(s.sections.length?'':'（未勾选=全文，生成时走预算节选）')+'</span></div>';
}else{
secs='<p class="action-hint">'+(s.sections.length?'已选 '+s.sections.length+' 章：'+esc(s.sections.join('、')):'全文（未勾选章节，生成时走预算节选）')+(path?'':'；重新加入素材可勾选章节')+'</p>';
}
return '<div class="cm-src"><div class="cm-src-n"><span class="tag accent">'+esc(s.path)+'</span></div>'+secs+'</div>';
}).join(''):'<p class="action-hint">尚无素材——从上方候选池或手动路径加入。</p>';
}
function renderCmBudget(){
var n=((state.csd&&state.csd.sources)||[]).length;
$('cm-budget').innerHTML='<p class="action-hint">预算仪表：'+n+' 篇素材 × 2000 字/素材，会话总预算 8000 字（超限自动节选并标注）</p><div class="pbar-track"><span class="pbar-fill" style="width:'+Math.min(100,Math.round(n*2000/8000*100))+'%"></span></div>';
}
function cmRound(n){var R=(state.csd&&state.csd.rounds)||[],i;for(i=0;i<R.length;i++)if(R[i].n===n)return R[i];return null;}
function cmPrevIds(r){
var ids={},prev=r.n>1?cmRound(r.n-1):null;
(prev?prev.blocks:(state.csd.draft||[])).forEach(function(b){ids[b.id]=1;});
return ids;
}
// P3 块结构操作（契约 §2.3-6）：结构面参数不进 compose 端点——插入/拆分/合并
// 操作 UI 工作副本 state.cmWork（轮内暂存，切轮/再生成即弃）；凡产生正式块
// 文本变更的（拆分上半/合并全文）同步走既有 decide(adopt_edited) 持久化，
// 被并掉的正式块走 decide(discard)。本地块无服务器写面，显式徽标+提示。
// 缓存键=slug+轮号（2026-11-20 复核 HIGH 修复）：只比轮号时，跨会话切换
// （两会话末轮号相同）不换工作副本——块区串台画上一会话的缓存块，且其上的
// 裁决以当前 slug 落库=打错会话。cmWorkBlocks 是 cmWork 唯一建/验点，
// renderCmBlocks 唯一调用方，键上补 slug 即全路径闭环。
function cmWorkBlocks(r){
if(state.cmWork&&state.cmWork.slug===state.cslug&&state.cmWork.round===state.cround)return state.cmWork.list;
state.cmWork={slug:state.cslug,round:state.cround,locN:0,seq:0,list:(r.blocks||[]).map(function(b){return {id:b.id,kind:b.kind,text:b.text};})};
return state.cmWork.list;
}
function cmBlockById(id){
var w=state.cmWork,i=cmIdx(id);
if(i>=0)return w.list[i];
var r=cmRound(state.cround),L=r?(r.blocks||[]):[];
for(i=0;i<L.length;i++)if(L[i].id===id)return L[i];
return null;
}
function cmIdx(id){
var w=state.cmWork;
if(!(w&&w.round===state.cround))return -1;
for(var i=0;i<w.list.length;i++)if(w.list[i].id===id)return i;
return -1;
}
function cmLocId(){state.cmWork.seq+=1;return 'loc-'+state.cmWork.seq;}
function cmIns(id,after){
var w=state.cmWork,i=cmIdx(id);
if(i<0)return;
w.list.splice(after?i+1:i,0,{id:cmLocId(),kind:'para',text:'',loc:1});
w.locN++;renderCmBlocks();
}
function cmSplit(id){
var w=state.cmWork,i=cmIdx(id),b=i>=0?w.list[i]:null,t,cut;
if(!b)return;
t=b.text||'';
if(t.length<10){toast('正文过短',WN);return;}
cut=t.indexOf('\n\n',Math.floor(t.length/3));
if(cut<0)cut=Math.floor(t.length/2);
b.text=t.slice(0,cut);
w.list.splice(i+1,0,{id:cmLocId(),kind:b.kind,text:t.slice(cut).replace(/^\n+/,''),loc:1});
w.locN++;renderCmBlocks();
cmDecide(id,'adopt_edited',{text:b.text});
}
function cmMerge(id){
var w=state.cmWork,i=cmIdx(id),b=i>=0?w.list[i]:null,n,nl;
if(!b)return;
n=w.list[i+1];
if(!n){toast('没有下块可合并',WN);return;}
b.text=(b.text||'')+((b.text||'')&&n.text?'\n\n':'')+(n.text||'');
nl=n.loc;
w.list.splice(i+1,1);
if(nl)w.locN--;
renderCmBlocks();
cmDecide(id,'adopt_edited',{text:b.text});
if(!nl)cmDecide(n.id,'discard',{direction:'已并入上块'});
}
function cmDelLoc(id){
var w=state.cmWork,i=cmIdx(id);
if(i<0||!w.list[i].loc)return;
w.list.splice(i,1);w.locN--;renderCmBlocks();
}
function cmEdit(id){
var b=cmBlockById(id),host=b&&cmBlockEl(b.id);
if(!b||!host)return;
host=host.querySelector('.cm-block-body');
host.innerHTML='<textarea class="input cm-edit-area" rows="5"></textarea><div class="action-row" style="margin-top:6px"><button class="btn btn-primary" data-cm-save="'+esc(b.id)+'">保存裁决</button><button class="btn" data-cm-cancel="1">取消</button></div>';
host.querySelector('textarea').value=b.text;
host.querySelector('textarea').focus({preventScroll:true});
}
function cmBlockRow(b,dec,inh){
var st=dec?dec.action:'',ops;
var ed='<button class="btn" data-cm-edit="'+esc(b.id)+'">编辑</button>';
if(b.loc)ops=ed+'<button class="btn" data-cmop="rm '+esc(b.id)+'">移除</button>';
else ops='<button class="btn" data-cm-keep="'+esc(b.id)+'">保留</button>'+ed+'<button class="btn" data-cm-drop="'+esc(b.id)+'">丢弃</button><button class="btn" data-cmop="i0 '+esc(b.id)+'">前插</button><button class="btn" data-cmop="i1 '+esc(b.id)+'">后插</button><button class="btn" data-cmop="sp '+esc(b.id)+'">拆分</button><button class="btn" data-cmop="mg '+esc(b.id)+'">合并</button>';
return '<div class="cm-block '+(inh?'inh':'new')+(st?' st-'+st:'')+'" data-cm-block="'+esc(b.id)+'" tabindex="-1">'+
'<div class="cm-block-head"><code class="platform-code">'+esc(b.id)+'</code>'+
(b.loc?'<span class="badge warn">本地块</span>':(inh?'<span class="badge running">锚继承</span>':'<span class="badge queued">AI 新块</span>'))+
(b.kind!=='para'?'<span class="tag">'+esc(b.kind)+'</span>':'')+
(st?'<span class="badge '+(st==='keep'?'pass':st==='adopt_edited'?'warn':'fail')+'">'+CM_ACT[st]+(st==='discard'&&dec.direction?'·'+esc(dec.direction):'')+Z:'')+
'<span class="cm-block-ops">'+ops+'</span></div>'+
'<div class="cm-block-body">'+blockHtml(b)+'</div></div>';
}
function renderCmBlocks(){
var r=cmRound(state.cround),dm={},prev,bl;
$('cm-round-title').textContent=r?('第 '+r.n+' 轮 AI 草稿 · '+r.blocks.length+' 块'):'尚未生成';
$('cm-round-meta').textContent=r?('已裁决 '+(r.decisions||[]).length+'/'+r.blocks.length):'';
if(!r){state.cmWork=null;$('cm-blocks').innerHTML='';$('cm-blocks-empty').hidden=false;return;}
bl=cmWorkBlocks(r);
prev=cmPrevIds(r);
(r.decisions||[]).forEach(function(d){dm[d.block]=d;});
// R3-3：批量保留（2026-11-25）——仅对未裁决块；逐块走单块 decide（同一接口
// cmDecide），按钮内计数反馈，完结刷新块列表。本地块不随入稿，排除在外。
var pending=bl.filter(function(b){return !b.loc&&!dm[b.id];});
$('cm-blocks').innerHTML='<div class="cm-batch-keep"><button class="btn" data-cm-keepall'+(pending.length?'':' disabled')+'>全部保留（'+pending.length+'）</button><span class="muted"> 批量保留未裁决块</span></div>'+
(state.cmWork.locN?'<p class="action-hint">本地块 '+state.cmWork.locN+' 个不随入稿——请并入正式块「保存裁决」。</p>':'')+bl.map(function(b){return cmBlockRow(b,dm[b.id],prev[b.id]);}).join('');
$('cm-blocks-empty').hidden=true;
var se=cmBlockEl(cmSel);if(se)se.classList.add('is-sel');   // 插图落点（闭环收口 C5）跨重绘保持
}
// R3-3：逐块批量裁决——复用单块 /api/compose/decide（action=keep），带按钮内
// 计数进度；任一块失败如实 toast，已成功块保留（后端逐块原子，非整批事务）。
// 「保留」的落库形状：工作副本文本与该轮原块不同（插图追加过）= adopt_edited 带文本，否则 keep
function cmKeepBody(id){var b=cmBlockById(id),o=((cmRound(state.cround)||{}).blocks||[]).filter(function(x){return x.id===id;})[0];return b&&o&&b.text!==o.text?{action:'adopt_edited',text:b.text}:{action:'keep'};}
async function cmKeepAll(btn){
if(!state.cslug)return toast('先建会话',ER);
var r=cmRound(state.cround);if(!r)return;
var dm={};(r.decisions||[]).forEach(function(d){dm[d.block]=d;});
var ids=(state.cmWork&&state.cmWork.round===state.cround?state.cmWork.list:r.blocks).filter(function(b){return !b.loc&&!dm[b.id];}).map(function(b){return b.id;});
if(!ids.length)return toast('没有未裁决的块',WN);
btn.disabled=true;var err=0;
for(var i=0;i<ids.length;i++){
btn.textContent='保留中 '+(i+1)+'/'+ids.length;
try{await postJSON('/api/compose/decide',Object.assign({slug:state.cslug,round:state.cround,block:ids[i],confirm:true},cmKeepBody(ids[i])));}
catch(e){err++;}
}
await cmRe();
toast(err?('全部保留完成，'+err+' 块失败'):'已保留 '+ids.length+' 块',err?WN:OK);
}
function renderCmRounds(){
var R=(state.csd&&state.csd.rounds)||[];
if(!state.cround||!cmRound(state.cround))state.cround=R.length?R[R.length-1].n:0;
$('cm-rounds').innerHTML=R.map(function(r){
return '<button class="chip'+(r.n===state.cround?' is-active':'')+'" data-cm-round="'+r.n+'">第 '+r.n+' 轮<span class="chip-count">'+(r.decisions||[]).length+'/'+r.blocks.length+'</span></button>';
}).join('')||'<p class="action-hint">尚无轮次</p>';
}
function renderCmDiff(){
var R=(state.csd&&state.csd.rounds)||[],out=[],last,prev,am={};
if(R.length<2){$('cm-diff').innerHTML='<p class="action-hint">'+(R.length?'首轮无可对照（再生成一轮后显示按块对照）':'生成后此处显示 N-1 ↔ N 按块对照')+'</p>';return;}
prev=R[R.length-2].blocks;last=R[R.length-1].blocks;
prev.forEach(function(b){am[b.id]=b;});
prev.forEach(function(b){if(!am[b.id]||!last.some(function(x){return x.id===b.id;}))out.push('<div class="cm-diffrow del">'+I('error')+'− '+esc(b.id)+' 上轮块未再现</div>');});
last.forEach(function(b){
if(!am[b.id])out.push('<div class="cm-diffrow add">'+I('plus')+'+ '+esc(b.id)+' 新块</div>');
else if(am[b.id].text!==b.text)out.push('<div class="cm-diffrow chg">'+I('edit')+'~ '+esc(b.id)+' 改写（锚继承）</div>');
});
$('cm-diff').innerHTML='<p class="action-title" style="font-size:13px">对照（第 '+(R.length-1)+' ↔ '+R.length+' 轮 · 按块）</p>'+(out.length?out.join(''):'<p class="action-hint">两轮块集一致</p>');
}
// E-5 小说 §3.6：kind 条件渲染——两折叠区（前情提要/人物卡）novel 专属，
// article 整体销毁不残留（清空销毁非 hidden）；**类型切换 chips 例外常驻**
// （2026-11-20 复核 MEDIUM 修复：正典 N-1 线框「会话类型切换（右栏顶部）」
// 未条件化——chips 只画在 novel 面板里会让 article 会话无切换入口，
// UI 单向门：切出去回不来。chips 零壳字节，常驻不加壳锚压力）。
// FEAT-4（2026-11-22）：人物关系力导向图 + 伏笔账本面板落独立产物
// assets/novel.js（compose.js 贴 40KiB 锚，同 lineage.js 判例二次拆分）；
// 本块只留轻量关系面——挂卡行关系展示 + 建卡弹窗关系输入。
var CN={e:0,c:[],cs:[]},CR='<div class="action-row">',CE='</div>',CD='<details class="action-group"><summary class="health-sum">',CS='</details>';
function cnL(t,c,i){return '<button class="btn" data-cn="'+c+'"'+(i?' data-id="'+esc(i)+'"':'')+'>'+t+'</button>';}
function cnChips(d){
var k=d&&d.kind==='novel'?'novel':'article';
return '<div class="chips"><button class="chip'+(k==='novel'?' is-active':'')+'" data-cn="k:novel">📖 小说模式</button><button class="chip'+(k==='article'?' is-active':'')+'" data-cn="k:article">📝 文章模式</button></div>';
}
function cnH(d){
var c=cnChips(d),cs=CN.cs;
c+=CD+'📖 前情提要</summary>'+(CN.e
?'<textarea class="input set-area" id="cm-ns-area" rows="5"></textarea>'+CR+'<button class="btn btn-primary" data-cn="save">保存</button>'+CE
:'<p class="action-hint" id="cm-ns-text"></p>'+CR+cnL('🔄 AI 刷新','refresh')+cnL('✏️ 编辑','edit')+CE)
+'<p class="action-hint">已摘要 '+(d.novel_summary_chapters||0)+' 章 / 共 '+((d.novel||{}).chapters||0)+' 章'+CS;
c+=CD+'👥 人物卡</summary>';
cs.forEach(function(x){
var rel=(x.relations||[]).map(function(r){return esc(r.to)+(r.relation?'='+esc(r.relation):'');}).join('、');
c+='<p class="action-hint">'+esc(x.name)+(x.role?' · '+esc(x.role):'')+(x.speech_style?' · '+esc(x.speech_style):'')+(rel?' · <span class="cn-rel">'+rel+'</span>':'')+cnL('×','rm',x.id)+'</p>';});
if(!cs.length)c+='<p class="action-hint">尚无人物卡</p>';
return c+CR+cnL('＋ 挂已有卡','pick')+cnL('＋ 新建人物','new')+CE+'<div id="cm-ch-pool"></div>'+CS;
}
function cnConf(){
var bl=$('cm-blocks'),h=$('cm-conf-tip'),L=CN.c;
if(!bl)return;
if(!h){bl.insertAdjacentHTML('beforebegin','<div id="cm-conf-tip" hidden></div>');h=$('cm-conf-tip');}
h.hidden=!L.length;
h.innerHTML=L.length?'<div class="action-group" style="border-left-width:4px;border-color:var(--amber);background:color-mix(in srgb,var(--amber) 8%,var(--paper-1));margin-bottom:10px"><b style="color:var(--amber);font-size:12px">'+I('warning')+' 人物卡冲突 '+L.length+' 条 · 仅提示，正文未改动</b>'+L.map(function(x){
return '<p class="action-hint">· '+esc([x.block,x.character,x.rule,x.snippet,x.message].filter(Boolean).join(' | '))+'</p>';}).join('')+CE:'';
}
function cnPaint(d){
var h=$('cm-novel'),a,t,ok=d&&d.kind==='novel';
if(!h)return;
CN.cs=ok?d.characters||[]:[];
if(!d){CN.e=0;CN.c=[];h.innerHTML='';return cnConf();}  // 未选会话：整区空（含 chips）
// article：只留类型切换 chips（novel 两折叠区销毁不残留）——切换入口常驻
if(!ok){CN.e=0;CN.c=[];h.innerHTML=cnChips(d);return cnConf();}
h.innerHTML=cnH(d);
a=$('cm-ns-area');t=$('cm-ns-text');
if(a){a.value=d.novel_summary||'';a.focus();}
else if(t)t.textContent=(d.novel_summary||'').trim()||'暂无提要';
cnConf();
}
function cnPost(b){b.confirm=true;b.slug=state.cslug;return postJSON('/api/compose/novel-summary',b);}
async function cnAct(cmd,id,el){
var p,h={},cs;
if(!state.cslug)return;
if(el)el.disabled=true;
try{
if(cmd==='edit'||cmd==='cancel'){CN.e=cmd==='edit'?1:0;return cnPaint(state.csd||{});}
if(cmd==='new'||cmd==='create')return cmd==='new'?cnNew():cnCreate(el);
if(cmd==='pick'){
p=$('cm-ch-pool');
if(p.innerHTML){p.innerHTML='';return;}
CN.cs.forEach(function(v){h[v.id]=1;});
cs=((await getJSON('/api/materials?limit=500&sort=score')).items||[]).filter(function(x){return ((x.payload||{}).meta||{}).sub_type==='character'&&!h[x.id];});
p.innerHTML=cs.map(function(x){return '<button class="chip" data-cn="add" data-id="'+esc(x.id)+'">'+esc(x.payload.meta.name||x.id)+'</button>';}).join('');
return;
}
if(cmd==='save'){await cnPost({summary:($('cm-ns-area')||{}).value||''});CN.e=0;}
else if(cmd==='refresh')await cnPost({});
else if(cmd[0]==='k')await cnPost({action:'kind',kind:cmd.slice(2)});
else await cnPost({action:cmd==='rm'?'character_remove':'character_add',id:id});
await cmRe();
}catch(err){toast('失败：'+err.message,ER);}
finally{if(el)el.disabled=false;}
}
function cnNew(){
var w='',i;
if($('cm-ch-modal')){openDlg('cm-ch-modal','#cm-chf-name');return;}
[['name','姓名'],['role','角色'],['appearance','外貌'],['speech_style','说话风格']].forEach(function(x){
w+='<input class="input" id="cm-chf-'+x[0]+'" placeholder="'+x[1]+'">';});
$('cm-novel').insertAdjacentHTML('beforeend','<div class="modal-overlay" id="cm-ch-modal"><div class="modal" role="dialog" aria-modal="true" aria-label="新建人物"><h3 class="modal-title">新建人物</h3><div class="cv-col">'+w+'<textarea class="input set-area" id="cm-chf-key_events" rows="3" placeholder="关键事件（每行一条）"></textarea><textarea class="input set-area" id="cm-chf-relations" rows="3" placeholder="人物关系（每行： 人物名=关系，如 陈默=宿敌）——关系图见下方🕸折叠区"></textarea></div><div class="modal-actions"><button class="btn" data-cn="mclose">取消</button><button class="btn btn-primary" data-cn="create">建卡</button></div></div></div>');
openDlg('cm-ch-modal','#cm-chf-name');
}
// FEAT-4 关系输入解析：每行「人物名=关系」（无 = 则只记对方名，关系留空）
function cnParseRelations(text){
return String(text||'').split('\n').map(function(s){return s.trim();}).filter(Boolean).map(function(s){
var i=s.indexOf('=');
return i<0?{to:s,relation:''}:{to:s.slice(0,i).trim(),relation:s.slice(i+1).trim()};});
}
async function cnCreate(el){
var fv=function(k){var e=$('cm-chf-'+k);return e?String(e.value||'').trim():'';},name=fv('name'),d;
if(!name)return toast('姓名不能为空',ER);
try{d=await cnPost({action:'character_create',name:name,role:fv('role'),appearance:fv('appearance'),speech_style:fv('speech_style'),key_events:fv('key_events').split('\n').map(function(s){return s.trim();}).filter(Boolean),relations:cnParseRelations(fv('relations'))});
if((d.material||{}).id)await cnPost({action:'character_add',id:d.material.id});
closeDlg('cm-ch-modal');toast('已建卡:'+name,OK);
await cmRe();
}catch(err){toast('建卡失败：'+err.message,ER);}
}
function renderCompose(){
var L=state.cs||[],d=state.csd,R;
var act=0;L.forEach(function(s){if(s.status==='composing')act++;});
updateNavBadge('nav-badge-compose',act); // §2.1 创作位徽标=进行中会话数（清单载荷 status，服务端已下发）
$('cm-sessions').innerHTML=L.map(function(s){
return '<button class="chip'+(s.slug===state.cslug?' is-active':'')+'" data-cm-sel="'+esc(s.slug)+'">'+esc(s.title||s.slug)+'<span class="chip-count">'+(s.rounds||0)+' 轮</span></button>';
}).join('');
$('cm-empty').hidden=L.length>0;
$('cm-grid').hidden=!(d&&state.cslug);
if(!d){cnPaint(null);$('compose-sub').textContent=L.length?('共 '+L.length+' 个会话 · 点上方 chip 进入三栏工作区'):'尚无会话——填 slug 建一个';$('cm-gen-btn').disabled=true;return;}
R=d.rounds||[];
$('compose-sub').textContent=d.title+' · '+(d.status==='composing'?'创作中':'已采纳')+(d.final_article?' · 正稿 '+d.final_article:'')+' · 素材 '+d.sources.length+' · 轮次 '+R.length;
$('cm-generate-btn').disabled=d.status!=='composing';
$('cm-adopt-btn').disabled=!(d.status==='composing'&&R.length);
$('cm-gen-btn').disabled=d.status!=='composing';   // 已采纳的会话插图进不了正稿（adopt 拒绝重跑）：入口一并禁用
if(d.final_article&&CV.art!==d.final_article)cvInit(d.final_article); // P1-3：右栏视觉折叠区取材=会话正稿
cnPaint(d);
renderCmPool();renderCmSources();renderCmBudget();renderCmRounds();renderCmBlocks();renderCmDiff();
}
async function cmDecide(bid,action,extra){
if(!state.cslug)return;
try{await postJSON('/api/compose/decide',Object.assign({slug:state.cslug,round:state.cround,block:bid,action:action,confirm:true},extra||{}));
await cmRe();}
catch(err){toast('裁决失败：'+err.message,ER);}
}
function cmBlockEl(id){return $('cm-blocks').querySelector('[data-cm-block="'+id+'"]');}
function cmBlocksClick(e){
// 插图落点（C5）：点块内任何地方=把这块设为「当前选中区块」（插图画到它末尾；没点过=最后一块）
var sb=e.target.closest('[data-cm-block]');
if(sb&&!sb.classList.contains('is-sel')){QA('#cm-blocks .is-sel').forEach(function(x){x.classList.remove('is-sel');});sb.classList.add('is-sel');cmSel=sb.getAttribute('data-cm-block');}
var el=e.target.closest('[data-cm-keepall]');
if(el&&!el.disabled){cmKeepAll(el);return;}
el=e.target.closest('[data-cm-keep]');
if(el){cmDecide(el.getAttribute('data-cm-keep'),'keep',cmKeepBody(el.getAttribute('data-cm-keep')));return;}
el=e.target.closest('[data-cm-edit]');
if(el){cmEdit(el.getAttribute('data-cm-edit'));return;}
el=e.target.closest('[data-cm-save]');
if(el){
sb=cmBlockById(el.getAttribute('data-cm-save'));
if(sb&&sb.loc){sb.text=el.parentNode.parentNode.querySelector('textarea').value;renderCmBlocks();toast('本地块已暂存（不随采纳入稿）',WN);}
else cmDecide(el.getAttribute('data-cm-save'),'adopt_edited',{text:el.parentNode.parentNode.querySelector('textarea').value});
return;
}
if(e.target.closest('[data-cm-cancel]')){renderCmBlocks();return;}
el=e.target.closest('[data-cm-drop]');
if(el){
var host=cmBlockEl(el.getAttribute('data-cm-drop'));
if(host&&!host.querySelector('.cm-drop-row')){
var row=document.createElement('div');
row.className='cm-drop-row';
row.innerHTML='<input class="input" placeholder="丢弃方向备注（喂下轮 prompt）：为何弃/往哪改…"><button class="btn btn-danger" data-cm-dropok="'+esc(el.getAttribute('data-cm-drop'))+'">确认丢弃</button>';
host.querySelector('.cm-block-head').appendChild(row);
row.querySelector('input').focus({preventScroll:true});
}
return;
}
el=e.target.closest('[data-cm-dropok]');
if(el){cmDecide(el.getAttribute('data-cm-dropok'),'discard',{direction:el.parentNode.querySelector('input').value.trim()});return;}
el=e.target.closest('[data-cmop]');
if(el){
var pv=el.getAttribute('data-cmop').split(' '),bid=pv[1];
if(pv[0]==='i0')cmIns(bid,0);
else if(pv[0]==='i1')cmIns(bid,1);
else if(pv[0]==='sp')cmSplit(bid);
else if(pv[0]==='mg')cmMerge(bid);
else cmDelLoc(bid);
}
}
async function cmGenerate(btn){
if(!state.cslug)return;
btn.disabled=true;
try{var d=await postJSON('/api/compose/generate',{slug:state.cslug,confirm:true});
toast(QUEUED,OK);var j=await trackJob(d.job_id);
await loadComposeDetail(state.cslug,true);
var R=(state.csd&&state.csd.rounds)||[];
CN.c=((j&&j.result)||{}).conflicts||[];
state.cround=R.length?R[R.length-1].n:0;
renderCompose();}
catch(err){toast('再生成提交失败：'+err.message,ER);}
finally{btn.disabled=false;}
}
async function cmAdopt(){
if(!state.cslug)return;
var ok=await askConfirm({title:'采纳入稿',message:'本轮裁决合并入 draft.md，正稿 '+state.cslug+'.md 入文章队列（自动产出 habits 训练对）；采纳后会话封版不可再生成。',confirmText:'采纳入稿'});
if(!ok)return;
try{var d=await postJSON('/api/compose/adopt',{slug:state.cslug,confirm:true});
toast('已入稿：'+(d.article||state.cslug+'.md')+'（habits 学习 '+(d.habits_learned||0)+' 对）',OK);
await loadCompose(true);await cmRe();await loadArticles(true);viewRepaint('publish');}
catch(err){toast('采纳失败：'+err.message,ER);}
}
// 路由入口（原 renderRoute compose 分支整体迁入——A 类专项：分支归视图）
VAPI.compose={enter:async function(route){
var cs=route.params.get('s')||route.params.get('slug')||state.cslug||'';
var cr=route.params.get('r');
await Promise.all([loadCompose(true),loadDiscover()]);
await loadComposeDetail(cs,true);
if(cr&&+cr>0)state.cround=+cr;
renderCompose();
}};
// ── FEAT-2 智能组稿：三步向导（主题 → 语义搜素材 → 大纲与会话）──
// 三步均可回退（scBack：2→1、3→2，确认后 back 隐藏防重复建会话）；步骤 2 支持全选/
// 取消全选/相似度排序/手动追加搜索；步骤 3 确认即建会话+素材入池+AI 三段式大纲，
// 大纲可就地编辑（改标题/删段/调序），进入工坊时整表覆写保存。
var SC={step:1,topic:'',items:[],sel:{},sorted:true,outline:null,outlineSource:null,slug:'',done:false};
function scSelectedIds(){return SC.items.filter(function(m){return SC.sel[m.id];}).map(function(m){return m.id;});}
function scSec(id){var S=(SC.outline||{}).sections||[],i;for(i=0;i<S.length;i++)if(S[i].id===id)return S[i];return null;}
function scTitleOf(mid){var m=null,i,L=SC.items;for(i=0;i<L.length;i++)if(L[i].id===mid){m=L[i];break;}return m?String(m.title||mid).slice(0,24):mid;}
function scMerge(a,b){var seen={},out=[];a.forEach(function(m){seen[m.id]=1;out.push(m);});b.forEach(function(m){if(!seen[m.id]){seen[m.id]=1;out.push(m);}});return out;}
function scReset(){SC.step=1;SC.topic='';SC.items=[];SC.sel={};SC.sorted=true;SC.outline=null;SC.outlineSource=null;SC.slug='';SC.done=false;$('sc-topic').value='';$('sc-q').value='';scPaint();}
function scOpen(){scReset();openDlg('sc-modal','#sc-topic');}
function scClose(){closeDlg('sc-modal');}
function scGoto(n){SC.step=n;scPaint();}
function scBack(){if(SC.step>1&&!SC.done)scGoto(SC.step-1);} // 三步向导可回退（确认后停用）
function scRow(m){
var sim=(typeof m.similarity==='number'&&m.similarity>0)?Math.round(m.similarity*100)+'%':'';
return '<label class="sc-row"><input type="checkbox" data-sc-mid="'+esc(m.id)+'"'+(SC.sel[m.id]?' checked':'')+'>'+
'<span class="sc-row-main"><span class="sc-row-t" title="'+esc(m.title||m.id)+'">'+esc(m.title||m.id)+'</span>'+
'<span class="sc-row-p">'+esc(m.preview||m.uri||'')+'</span>'+
'<span class="sc-row-meta"><span class="src-badge">'+esc(m.source_id||'—')+'</span>'+(sim?'<span class="sim-badge" title="语义相关度">'+sim+'</span>':'')+'<span>'+esc((m.matched_lanes||[]).join('+'))+'</span></span></span></label>';
}
function scOutlineHtml(){
var S=(SC.outline&&SC.outline.sections)||[];
if(!S.length)return '<p class="action-hint">（未生成大纲——进入工坊后可用「AI 生成大纲」）</p>';
return S.map(function(s,i){
return '<div class="sc-outline-row">'+
'<input class="input" data-sc-title="'+esc(s.id)+'" value="'+esc(s.title)+'" placeholder="段落标题">'+
'<textarea class="input" rows="2" data-sc-pts="'+esc(s.id)+'" placeholder="要点（每行一条，来自素材内容）">'+esc((s.points||[]).join('\n'))+'</textarea>'+
'<div class="sc-outline-mats">'+(s.material_ids||[]).map(function(mid){return '<span class="tag" title="引用素材 '+esc(mid)+'">'+esc(scTitleOf(mid))+'</span>';}).join('')+'</div>'+
'<div class="sc-outline-ops"><button class="btn" data-sc-up="'+esc(s.id)+'"'+(i===0?' disabled':'')+'>↑</button><button class="btn" data-sc-dn="'+esc(s.id)+'"'+(i===S.length-1?' disabled':'')+'>↓</button><button class="btn mat-del" data-sc-del="'+esc(s.id)+'">✕ 删除段落</button></div></div>';
}).join('');
}
function scPaint(){
var steps=$('sc-steps').children,i;
for(i=0;i<steps.length;i++)steps[i].className='sc-step'+(i+1===SC.step?' is-active':(i+1<SC.step?' is-done':''));
[1,2,3].forEach(function(n){$('sc-pane'+n).hidden=SC.step!==n;});
$('sc-back').hidden=SC.step===1||SC.done;
$('sc-next').textContent=SC.step===1?'下一步：搜索素材':(SC.done?'进入工坊':'确认并生成');
if(SC.step===2){
var L=SC.items.slice();
if(SC.sorted)L.sort(function(a,b){return (b.similarity||0)-(a.similarity||0);});
$('sc-list').innerHTML=L.length?L.map(scRow).join(''):'<p class="action-hint" style="padding:10px;margin:0">没有命中素材——换个说法，或先在素材库采集。</p>';
$('sc-count').textContent='已选 '+scSelectedIds().length+'/'+SC.items.length;
$('sc-sort').classList.toggle('is-active',SC.sorted);
}
if(SC.step===3&&!SC.done){
$('sc-hint3').textContent='将创建会话「'+SC.topic+'」，'+scSelectedIds().length+' 篇素材全部入池，AI 基于素材内容生成三段式大纲。';
$('sc-outline').innerHTML='';
}else if(SC.step===3&&SC.done){
$('sc-hint3').textContent=(SC.outlineSource==='ai'?'AI 大纲已生成（基于选中素材内容）':'AI 暂不可用，已按素材要点生成兜底大纲')+'——可改标题/删段/调序，进入工坊后逐节裁决再展开。';
$('sc-outline').innerHTML=scOutlineHtml();
}
}
async function scProbe(q){
try{var d=await postJSON('/api/compose/smart-start',{topic:q,limit:10,confirm:true});
SC.items=scMerge(SC.items,d.suggestions||[]);
if(!SC.items.length)toast('没有命中素材——换个说法试试',WN);
scPaint();}
catch(err){toast('搜索失败：'+err.message,ER);}
}
async function scNext(btn){
if(SC.step===1){
SC.topic=$('sc-topic').value.trim();
if(!SC.topic){toast('先输入主题描述',ER);return;}
btn.disabled=true;
try{await scProbe(SC.topic);}finally{btn.disabled=false;}
if(SC.items.length)scGoto(2);
return;
}
if(SC.step===2){
var ids=scSelectedIds();
if(!ids.length){toast('至少勾选一篇素材',ER);return;}
btn.disabled=true;
try{var d=await postJSON('/api/compose/smart-start',{topic:SC.topic,material_ids:ids,generate_outline:true,confirm:true});
SC.slug=d.slug;SC.outline=d.outline;SC.outlineSource=d.outline_source;SC.done=true;
toast('会话已建：'+d.slug+'（素材 '+d.attached+' 篇入池）',OK);scGoto(3);}
catch(err){toast('创建失败：'+err.message,ER);}
finally{btn.disabled=false;}
return;
}
if(!SC.done)return;
btn.disabled=true;
try{
var secs=(SC.outline||{}).sections||[];
if(secs.length)await postJSON('/api/compose/outline',{slug:SC.slug,action:'replace',sections:secs,confirm:true});
scClose();
location.hash='#compose?s='+encodeURIComponent(SC.slug);
}catch(err){toast('大纲保存失败：'+err.message,ER);}
finally{btn.disabled=false;}
}
function bindCompose(){
$('cv-tpl').addEventListener('click',function(e){var b=e.target.closest('[data-cvt]');if(!b||b.getAttribute('data-cvt')===CV.tpl)return;CV.tpl=b.getAttribute('data-cvt');cvChips();cvEdit();});
$('cv-title').addEventListener('input',cvEdit);
$('cv-hook').addEventListener('input',cvEdit);
$('cv-fs').addEventListener('change',cvEdit);
$('cv-al').addEventListener('change',cvEdit);
$('cv-x').addEventListener('click',function(){cvExport(this);});
$('cv-pt').addEventListener('click',function(){$('cv-pid').value='';$('cv-pl').value='';openDlg('cv-pm','#cv-pid');});
$('cv-pm-x').addEventListener('click',function(){closeDlg('cv-pm');});
$('cv-pm-ok').addEventListener('click',function(){cvPreset(this);});
$('cm-blocks').addEventListener('contextmenu',function(e){
var b=e.target.closest('[data-cm-block]');
if(!b)return;
e.preventDefault();
var id=b.getAttribute('data-cm-block'),w=cmBlockById(id);
ctxShow(e,w&&w.loc?'<button class="cp-item" data-cm-edit="'+id+'">编辑</button><button class="cp-item dg" data-cmop="rm '+id+'">移除</button>':'<button class="cp-item" data-cm-keep="'+id+'">保留</button><button class="cp-item" data-cm-edit="'+id+'">编辑</button><button class="cp-item" data-cm-drop="'+id+'">丢弃</button>');
});
$('cm-new-btn').addEventListener('click',cmNew);
function enterKey(id,fn){$(id).addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Enter'){e.preventDefault();fn();}});}
enterKey('cm-new-slug',function(){$('cm-new-title').focus();});
enterKey('cm-new-title',function(){cmNew().then(function(ok){if(ok)$('cm-blocks').focus();});});
$('cm-add-btn').addEventListener('click',function(){
var p=$('cm-add-path').value.trim();
if(!p){toast('请输入素材路径',ER);return;}
addCmSource(p);
});
$('cm-sessions').addEventListener('click',function(e){
var c=e.target.closest('[data-cm-sel]');
if(c)location.hash='#compose?s='+encodeURIComponent(c.getAttribute('data-cm-sel'));
});
$('cm-pool').addEventListener('click',function(e){
// N-2 双 tab + 我的素材直引（2026-11-21）：tab 切换/搜索为视图局部态；
// material:// 虚拟定位符加入走 cmAddMaterial、移除复用 removeCmSource。
var t=e.target.closest('[data-cmt]');
if(t){CMTAB=t.getAttribute('data-cmt');if(CMTAB==='mine'&&!cmMine)cmMineLoad();else renderCmPool();return;}
var a=e.target.closest('[data-cm-mtadd]');
if(a&&!a.disabled){cmAddMaterial(a.getAttribute('data-cm-mtadd'));return;}
var r2=e.target.closest('[data-cm-mtrm]');
if(r2){removeCmSource('material://'+r2.getAttribute('data-cm-mtrm'));return;}
var r=e.target.closest('[data-cm-rm]');
if(r){removeCmSource(r.getAttribute('data-cm-rm'));return;}
var b=e.target.closest('[data-cm-add]');
if(b&&!b.disabled)addCmSource(b.getAttribute('data-cm-add'));
});
$('cm-pool').addEventListener('input',function(e){
if(e.target.id==='cm-mt-q'){cmMtQ=e.target.value.trim();cmMinePaint();} // 只重绘行区，输入框不失焦
});
$('cm-sources').addEventListener('change',function(e){
var t=e.target,path=t.getAttribute&&t.getAttribute('data-cm-sec');
if(!path||t.type!=='checkbox')return;
var boxes=[].slice.call($('cm-sources').querySelectorAll('input[type=checkbox]')).filter(function(x){return x.checked&&x.getAttribute('data-cm-sec')===path;});
addCmSource(path,boxes.map(function(x){return x.value;}));
});
$('cm-blocks').addEventListener('click',cmBlocksClick);
// 草稿未存（有本地块 / 有块正在编辑）时抽屉先收成 72px 竖条、点开才展开（前端设计 §3.1：避免遮挡编辑）
on2('cm-gen-btn',function(){var w=state.cmWork,slim=!!((w&&w.locN)||document.querySelector('#cm-blocks .cm-edit-area'));mgLoad().then(function(){MG.mountDrawer({context:'compose',slim:slim,onAdopt:cmIllus});}).catch(function(e){toast('生成面板加载失败：'+e.message,ER);});});
// #ctx 右键菜单同源委托（A 类专项 2026-11-20）：块菜单项=data-cm-*/data-cmop，
// 与素材域 data-m* 属性两族互斥——由本块自挂（原 core 直呼占位 no-op）
$('ctx').addEventListener('click',cmBlocksClick);
$('cm-rounds').addEventListener('click',function(e){
var c=e.target.closest('[data-cm-round]');
if(c){state.cround=+c.getAttribute('data-cm-round');state.cmWork=null;renderCmRounds();renderCmBlocks();}
});
$('cm-generate-btn').addEventListener('click',function(){state.cmWork=null;cmGenerate(this);});
$('cm-adopt-btn').addEventListener('click',cmAdopt);
// UIX-3 键盘可达：⌘⏎/Ctrl+⏎ =「按反馈再生成」（article 域同款主操作键——工坊
// 核心动线键盘直达；向导开着时让位：sc-modal 内 Enter=下一步既有绑定优先，本
// 处检查 sc-modal 已关。article 块的 ⌘⏎ 处理器在本视图 hidden 不消费，零冲突）
document.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.defaultPrevented)return;
if((e.metaKey||e.ctrlKey)&&e.key==='Enter'&&!$('view-compose').hidden&&$('sc-modal').hidden&&(!$('cm-ch-modal')||$('cm-ch-modal').hidden)){e.preventDefault();state.cmWork=null;cmGenerate($('cm-generate-btn'));}
});
// E-5 小说区（#cm-novel 内 DOM 由 kind 条件创建/销毁，委托挂在外层稳定容器上）
$('cm-novel').addEventListener('click',function(e){
var b=e.target.closest('[data-cn]'),cmd=b&&b.getAttribute('data-cn');
if(!cmd)return;
if(cmd==='mclose'){closeDlg('cm-ch-modal');return;}
if(cmd==='create'){cnCreate(b);return;}
cnAct(cmd,b.getAttribute('data-id'),b);
});
// FEAT-2 智能组稿向导：入口/三步导航/素材勾选与排序/追加搜索/大纲编辑
$('cm-smart-btn').addEventListener('click',scOpen);
$('sc-cancel').addEventListener('click',scClose);
$('sc-back').addEventListener('click',scBack);
$('sc-next').addEventListener('click',function(){scNext(this);});
enterKey('sc-topic',function(){$('sc-next').click();});
$('sc-search-btn').addEventListener('click',function(){var q=$('sc-q').value.trim();if(q)scProbe(q);});
enterKey('sc-q',function(){$('sc-search-btn').click();});
$('sc-all').addEventListener('click',function(){SC.items.forEach(function(m){SC.sel[m.id]=1;});scPaint();});
$('sc-none').addEventListener('click',function(){SC.sel={};scPaint();});
$('sc-sort').addEventListener('click',function(){SC.sorted=!SC.sorted;scPaint();});
$('sc-list').addEventListener('change',function(e){
var t=e.target,mid=t.getAttribute&&t.getAttribute('data-sc-mid');
if(!mid||t.type!=='checkbox')return;
if(t.checked)SC.sel[mid]=1;else delete SC.sel[mid];
$('sc-count').textContent='已选 '+scSelectedIds().length+'/'+SC.items.length;
});
$('sc-outline').addEventListener('input',function(e){
var t=e.target,id=t.getAttribute&&(t.getAttribute('data-sc-title')||t.getAttribute('data-sc-pts')),s;
if(!id)return;
s=scSec(id);
if(!s)return;
if(t.hasAttribute('data-sc-title'))s.title=t.value;
else{s.points=t.value.split('\n').map(function(x){return x.trim();}).filter(Boolean);s.direction=s.points.join('；');}
});
$('sc-outline').addEventListener('click',function(e){
var b=e.target.closest('[data-sc-up],[data-sc-dn],[data-sc-del]'),secs=(SC.outline||{}).sections||[],i,j,tmp;
if(!b||!secs.length)return;
if(b.hasAttribute('data-sc-del')){
SC.outline.sections=secs.filter(function(s){return s.id!==b.getAttribute('data-sc-del');});
scPaint();return;
}
for(i=0;i<secs.length;i++)if(secs[i].id===b.getAttribute('data-sc-up')||secs[i].id===b.getAttribute('data-sc-dn'))break;
if(i>=secs.length)return;
j=b.hasAttribute('data-sc-dn')?i+1:i-1;
if(j<0||j>=secs.length)return;
tmp=secs[i];secs[i]=secs[j];secs[j]=tmp;
scPaint();
});
}
bindCompose();
// @endview
// @view:design
// Phase C F72 社媒图编辑器（#design 视图）→ B2 视觉编辑 2.0 三栏编辑器（2026-11-26）：
// 左=模板横条+图层列表（拖拽 z 序/眼睛显隐/锁/上下移）｜中=画布｜右=属性面板
// （文字：内容/颜色+字号对齐 chips；image_slot：素材库选图+fit/mask；背景：五类型
// +参数+纹样四选）。SVG 图元=DOM 节点，点选/拖动全走原生指针事件（零命中检测
// 代码，零依赖红线）；编辑先稿后导出；A 路导出 dataURI 天然离线；AI 不参与。
// 撤销栈=内存快照 N=50（⌘Z/⇧⌘Z，刷新即弃——存稿才是持久化边界）。
// 契约实测（visual_actions.py + visual_payload.py + visual_service.py）：
// render{template,params,spec,article,background?}→{ok,svg,params}；design GET
// ?article=→404 无稿（B2 起回 version/background/elements——v1 老稿服务端补
// 默认）；save{article,kind,template,params,spec,svg,background,elements}（B2
// 图层状态表 {i,z,opacity,locked,visible,blend,dx,dy}——位移随 v2 elements 进
// 稿，修 F72 期「手工位移只活在会话内」的缺口）；export→job（设计稿缺席同步
// 200+{ok:false}）。模板注册表 4→10（GET /api/visual/templates）。
var DV={art:'',kind:'social',tpl:'xhs-card',spec:'xhs-3x4',params:{},svg:'',w:0,h:0,k:1,st:'idle',dirty:false,sel:-1,dpos:{},order:null,undo:[],redo:[],q:0,h:0,loadGen:0,drag:null,pendSpec:'',slots:[],slotHexes:{},recent:[],loadedOnce:false,slotFail:'',tplFail:'',tpls:[],tmeta:{},bg:null,lprops:{},pick:null,matIds:{}};
var DSPECS=['xhs-3x4','xhs-4x5','square','mp','wide16x9','bili16x10','vertical9x16'],DSIZE={'xhs-3x4':[1242,1656],'xhs-4x5':[1242,1553],'square':[1080,1080],'mp':[900,383],'wide16x9':[1242,700],'bili16x10':[1600,1000],'vertical9x16':[1080,1920],'article-long':[1080,8000]};
var DTXT={'xhs-card':{1:'tag',2:'title',3:'hook'}};
// B2 背景五类型（与 model.BACKGROUND_KINDS 同序；类型面=服务端执法）
var DBG_LABEL={solid:'纯色',linear:'线性渐变',radial:'径向渐变',pattern:'纹样',image:'图片'};
var DPATS=['dots','grid','waves','paper'];
var DFITS=['cover','contain'],DMASKS=['none','rounded','circle','arch'];
var DBLENDS=['normal','multiply','screen','overlay'];
function dvSpecToMgSize(spec){
if(spec==='xhs-3x4'||spec==='xhs-4x5')return '768x1024';
if(spec==='mp'||spec==='wide16x9'||spec==='bili16x10')return '1536x864';
if(spec==='vertical9x16')return '864x1536';
return '1024x1024';
}
function dvSet(st){DV.st=st;dvSync();}
function dvSnap(){return{p:Object.assign({},DV.params),s:DV.svg,dp:JSON.stringify(DV.dpos),o:DV.order?DV.order.slice():null,spec:DV.spec,bg:DV.bg?JSON.parse(JSON.stringify(DV.bg)):null,lp:JSON.parse(JSON.stringify(DV.lprops)),mi:Object.assign({},DV.matIds)};}
function dvCommit(pre){DV.undo.push(pre);if(DV.undo.length>50)DV.undo.shift();DV.redo=[];DV.dirty=true;dvSet('ready');if(window.__ms&&window.__ms.drafts&&DV.art){var k='design:'+(state.root||'')+':'+DV.art+':'+DV.spec;window.__ms.drafts.scheduleSave(k,function(){var sn=dvSnap();sn.s='';return {kind:'design',root:state.root||'',path:DV.art,content:JSON.stringify(sn),hasBinaryBg:!!(DV.bg&&DV.bg.kind==='image'&&String(DV.bg.image||'').indexOf('data:image')===0)};},1000);}}
function dvRestore(s){DV.params=Object.assign({},s.p);DV.svg=s.s;DV.dpos=JSON.parse(s.dp);DV.order=s.o?s.o.slice():null;DV.spec=s.spec;DV.bg=s.bg?JSON.parse(JSON.stringify(s.bg)):null;DV.lprops=s.lp?JSON.parse(JSON.stringify(s.lp)):{};DV.matIds=Object.assign({},s.mi||{});DV.sel=-1;dvMount();dvSync();}
function dvTravel(back){
if(DV.st!=='ready')return;
var src=back?DV.undo:DV.redo;
if(!src.length)return;
DV.q++;
(back?DV.redo:DV.undo).push(dvSnap());
dvRestore(src.pop());
DV.dirty=true;dvSet('ready');
}
// B2：svg 序列化器给背景/clipPath 结构节点打 class（dvbg/dvclip）——图层收集
// 面据此跳过；v1 老 SVG（无 class 背景底 rect）沿用旧位置判跳。
function dvIsBgNode(n,ord){
var cls=String(n.getAttribute('class')||'');
if(cls.indexOf('dvbg')>=0||cls.indexOf('dvclip')>=0)return true;
return ord===0&&n.tagName==='rect'&&+n.getAttribute('width')===DV.w;
}
function dvMount(){
var stage=$('dv-stage');
stage.innerHTML=DV.svg;
var svgEl=stage.querySelector('svg');
if(!svgEl){DV.svg='';dvSet('idle');return;}
DV.w=+svgEl.getAttribute('width')||DV.w;DV.h=+svgEl.getAttribute('height')||DV.h;
var kids=[],nodes=svgEl.children,i,n;
for(i=0;i<nodes.length;i++){n=nodes[i];
if(dvIsBgNode(n,i))continue;
kids.push(n);}
if(!DV.order||DV.order.length!==kids.length)DV.order=kids.map(function(x,j){return j;});
else DV.order.forEach(function(oi){svgEl.appendChild(kids[oi]);});
kids.forEach(function(n2,j){
n2.setAttribute('data-o',j);
var t=DTXT[DV.tpl]&&DTXT[DV.tpl][j];
if(t)n2.setAttribute('data-t',t);
var p=DV.dpos[j],lp=DV.lprops[j]||{};
if(p)n2.setAttribute('transform','translate('+p[0]+','+p[1]+')');
if(lp.opacity!=null&&lp.opacity!==1)n2.setAttribute('opacity',String(lp.opacity));else n2.removeAttribute('opacity');
if(lp.blend&&lp.blend!=='normal')n2.setAttribute('style','mix-blend-mode:'+lp.blend);else n2.removeAttribute('style');
n2.style.display=lp.visible===false?'none':'';
if(lp.fill&&n2.tagName==='text')n2.setAttribute('fill',lp.fill);
});
}
function dvHandles(){
var svgEl=$('dv-stage').querySelector('svg');
if(!svgEl)return;
var old=svgEl.querySelector('.dv-hd');
if(old)old.remove();
if(DV.sel<0)return;
var n=$('dv-stage').querySelector('[data-o="'+DV.sel+'"]');
if(!n)return;
var b=n.getBBox(),hh=9/(DV.k||1),h2=hh/2,cs=[[b.x,b.y],[b.x+b.width,b.y],[b.x,b.y+b.height],[b.x+b.width,b.y+b.height]],g='<g class="dv-hd"><rect x="'+(b.x-4)+'" y="'+(b.y-4)+'" width="'+(b.width+8)+'" height="'+(b.height+8)+'" vector-effect="non-scaling-stroke"/>';
cs.forEach(function(c){g+='<rect class="h" x="'+(c[0]-h2)+'" y="'+(c[1]-h2)+'" width="'+hh+'" height="'+hh+'" vector-effect="non-scaling-stroke"/>';});
svgEl.insertAdjacentHTML('beforeend',g+'</g>');
}
function dvSelect(i){
DV.sel=i;
dvHandles();
$('dv-fwd').disabled=$('dv-bwd').disabled=i<0;
dvLayersPaint();dvPropPaint();
}
function dvMove(dir){
if(DV.sel<0||!DV.order)return;
var o=DV.order,at=o.indexOf(DV.sel),to=at+dir;
if(at<0||to<0||to>=o.length)return;
var pre=dvSnap();
o.splice(to,0,o.splice(at,1)[0]);
dvCommit(pre);
dvMount();dvSelect(DV.sel);
}
function dvGo(){clearTimeout(DV.h);DV.h=setTimeout(dvRenderNow,300);}
async function dvRenderNow(){
if(!DV.art)return;
var n=++DV.q;
try{
var r=await postJSON('/api/visual/render',{confirm:true,template:DV.tpl,params:DV.params,spec:DV.spec,article:DV.art,background:dvBgOut()});
if(n!==DV.q)return;
DV.svg=r.svg;
// V4 补（2026-11-26）：render API 回填 params（article-long 取材后的
// title/subtitle/paragraphs——服务端 _fill_article_defaults 填的值要让
// 编辑器知道，否则双击段落编辑时槽空）
if(r.params)DV.params=Object.assign({},DV.params,r.params);
dvMount();dvSet('ready');
}catch(err){
if(DV.svg)dvMount();
toast('渲染失败：'+err.message,ER);
}
}
async function dvLoad(){
var path=$('dv-art').value;
if(!path){toast('先选择文章',WN);return;}
var gen=++DV.loadGen;
DV.art=path;DV.loadedOnce=true;
dvSet('loading');
try{
var d=await getJSON('/api/visual/design?article='+encodeURIComponent(path)).catch(function(err){
if(!/无设计稿|HTTP 404/.test(err.message))throw err;
return postJSON('/api/visual/render',{confirm:true,template:'xhs-card',spec:DV.spec,article:path});
});
if(gen!==DV.loadGen)return;
DV.tpl=d.template||'xhs-card';DV.kind=d.kind||'social';DV.spec=d.spec||DV.spec;
DV.params=Object.assign({},d.params||{});
DV.svg=d.svg||'';DV.dpos={};DV.order=null;DV.sel=-1;DV.undo=[];DV.redo=[];DV.dirty=false;DV.matIds={};
// B2：v2 图层状态回放（elements 按 z 稳定序→DV.order；lprops/dx/dy 就位）
DV.bg=(d.background&&typeof d.background==='object'&&d.background.kind)?d.background:null;
DV.lprops={};DV.dpos={};
(d.elements||[]).forEach(function(rw){
var i=rw.i;
DV.lprops[i]={opacity:rw.opacity!=null?rw.opacity:1,locked:!!rw.locked,visible:rw.visible!==false,blend:rw.blend||'normal',fill:rw.fill||''};
if(rw.dx||rw.dy)DV.dpos[i]=[rw.dx||0,rw.dy||0];
});
var zs=(d.elements||[]).slice().sort(function(a,b){return a.z-b.z;}).map(function(rw){return rw.i;});
if(zs.length)DV.order=zs;
dvTplsPaint();dvSpecsPaint();
dvMount();dvSet('ready');
}catch(err){
dvSet('idle');
toast('载入失败：'+err.message,ER);
}
}
function dvSetSpec(spec){
if(spec===DV.spec)return;
if(DV.dirty){DV.pendSpec=spec;$('dv-sw').hidden=false;return;}
dvApplySpec(spec);
}
function dvApplySpec(spec){
if(DSPECS.indexOf(spec)<0)return;
DV.dpos={};DV.order=null;DV.sel=-1;DV.spec=spec;DV.dirty=true;
dvSelect(-1);dvSet('loading');dvRenderNow();
}
async function dvSave(){
if(!DV.art)return;
dvSet('saving');
try{
await postJSON('/api/visual/save',{confirm:true,article:DV.art,kind:DV.kind,template:DV.tpl,params:DV.params,spec:DV.spec,svg:DV.svg,background:dvBgOut(),elements:dvLayersOut()});
DV.dirty=false;
if(window.__ms&&window.__ms.drafts&&DV.art){window.__ms.drafts.remove('design:'+(state.root||'')+':'+DV.art+':'+DV.spec).catch(function(){});}
dvSet('ready');
toast('已存稿（版本池先行）',OK);
}catch(err){
dvSet('ready');
toast('存稿失败：'+err.message,ER);
}
}
// B2 载荷组装：背景（null=模板槽色底）/图层状态表（order 序=z 序，位移与
// 透明度/混合/显隐/锁/文字色随行——服务端 _check_layers 执法归一）
function dvBgOut(){
if(!DV.bg||!DV.bg.kind)return null;
// image 背景未选图=「未生效」（出 null 走模板槽色底）——避免半途态把
// render/save 打成 400（Background kind=image 必须有 image 的服务端执法）。
if(DV.bg.kind==='image'&&!DV.bg.image)return null;
var bg={kind:DV.bg.kind,color:DV.bg.color||'#ffffff',angle:+DV.bg.angle||135,pattern:DV.bg.pattern||'dots',image:DV.bg.image||'',overlay_alpha:+DV.bg.overlay_alpha||0};
if(DV.bg.kind==='linear'||DV.bg.kind==='radial'){
var st=DV.bg.stops&&DV.bg.stops.length===2?DV.bg.stops:[[0,'#ffffff'],[1,'#dbeafe']];
bg.stops=[[+st[0][0]||0,st[0][1]],[+st[1][0]||1,st[1][1]]];
}
return bg;
}
function dvLayersOut(){
var o=DV.order||[];
return o.map(function(i,pos){
var lp=DV.lprops[i]||{},d=DV.dpos[i]||[0,0];
var row={i:i,z:pos,opacity:lp.opacity!=null?lp.opacity:1,locked:!!lp.locked,visible:lp.visible!==false,blend:lp.blend||'normal',dx:Math.round(d[0]),dy:Math.round(d[1])};
if(lp.fill)row.fill=lp.fill;
return row;
});
}
function dvRast(svg,w,h,name){
return new Promise(function(res,rej){
var img=new Image();
img.onload=function(){
var c=document.createElement('canvas');c.width=w;c.height=h;
c.getContext('2d').drawImage(img,0,0,w,h);
c.toBlob(function(b){
if(!b)return rej(new Error('A 路光栅失败'));
var fr=new FileReader();
fr.onload=function(){var a=document.createElement('a');a.href=String(fr.result);a.download=name;a.click();res();};
fr.onerror=function(){rej(new Error('A 路光栅失败'));};
fr.readAsDataURL(b);
},'image/png');
};
img.onerror=function(){rej(new Error('A 路光栅失败'));};
img.src='data:image/svg+xml,'+encodeURIComponent(svg);
});
}
async function dvExportGo(){
$('dv-ex').hidden=true;
var all=document.querySelector('#dv-ex-specs .is-active').getAttribute('data-exspec')==='all';
var route=document.querySelector('#dv-ex-route .is-active').getAttribute('data-exroute');
var specs=all?DSPECS:[DV.spec];
dvSet('exporting');
try{
if(route==='a'){
var stem=DV.art.replace(/^.*\//,'').replace(/\.md$/i,'');
for(var i=0;i<specs.length;i++){
var sp=specs[i],cur=sp===DV.spec;
var r=cur?{svg:DV.svg}:await postJSON('/api/visual/render',{confirm:true,template:DV.tpl,params:DV.params,spec:sp,article:DV.art,background:dvBgOut()});
var wh=cur?[DV.w,DV.h]:DSIZE[sp];
await dvRast(r.svg,wh[0],wh[1],stem+'.'+(cur?'social':sp)+'.png');
}
toast('已导出 PNG×'+specs.length+'（浏览器下载目录——自动化/无弹窗环境请改用 B 路导出）',OK);
}else{
if(DV.dirty)await dvSave();
for(var j=0;j<specs.length;j++){
if(specs[j]!==DV.spec)await postJSON('/api/visual/save',{confirm:true,article:DV.art,kind:DV.kind,template:DV.tpl,params:DV.params,spec:specs[j]});
var d=await postJSON('/api/visual/export',{confirm:true,article:DV.art,kind:DV.kind});
var job=await waitForJob(d.job_id),rr=job.result||{};
if(job.status==='failed'||rr.ok===false)throw new Error(rr.error||job.error||'导出失败');
toast('已导出：'+(rr.png||'').split('/').pop()+' '+rr.size[0]+'×'+rr.size[1]+'（在文章旁 .design/ 目录）',OK); // V3：导出路径明示
}
}
}catch(err){toast('导出失败：'+err.message,ER);}
dvSet('ready');
}
// F-B（2026-11-18）：色槽 chip 改圆形色点（背景=服务端 slot_hexes、title=槽名）；
// 槽集随服务端 slots（扩槽自动跟随）；最近 5 槽（localStorage）置顶一行。
// B2：同趟取模板注册表（dv-tpls 数据面；bg 允许集入 DV.tmeta）。
async function dvLoadSlots(){
// P0-3：模板/色槽读取失败显形（localStorage 解析失败维持静默——非服务读取，
// 与 probeHealth 同类：本机隐私模式下的 Storage 异常无可重试动作）
try{var d=await getJSON('/api/visual/templates');DV.slotHexes=d.slot_hexes||{};
DV.slots=((d.items||[])[0]||{}).color_slots||Object.keys(DV.slotHexes);
DV.tpls=(d.items||[]);
DV.tpls.forEach(function(m){DV.tmeta[m.id]=m;});
DV.slotFail='';DV.tplFail='';
dvTplsPaint();
}catch(err){DV.slotFail=err.message||'服务未响应';DV.tplFail=DV.slotFail;}
try{DV.recent=JSON.parse(localStorage.getItem('musespiral-dv-recent')||'[]');}catch(e){}
}
// P0-3：色槽读取失败的重试入口（重载后重绘色点行）
async function dvSlotsRetry(){await dvLoadSlots();dvColorChips();}
function dvRecentAdd(s){
DV.recent=[s].concat(DV.recent.filter(function(x){return x!==s;})).slice(0,5);
try{localStorage.setItem('musespiral-dv-recent',JSON.stringify(DV.recent));}catch(e){}
}
function dvSwatch(s){
return '<button class="chip'+(DV.params.background_slot===s?' is-active':'')+'" data-dslot="'+esc(s)+'" title="'+esc(s)+'" style="background:'+esc(DV.slotHexes[s]||'var(--paper-2)')+'"></button>';
}
function dvColorChips(){
// P0-3：读取失败出卡（不再渲染缺省五槽冒充数据）；成功路径原样
if(DV.slotFail){$('dv-colors').innerHTML=loadFailHTML('色槽列表',DV.slotFail,'dvSlotsRetry');return;}
var slots=DV.slots.length?DV.slots:['primary','text','muted','background','accent'];
var rec=DV.recent.filter(function(s){return slots.indexOf(s)>=0;});
$('dv-colors').innerHTML=(rec.length?'<span class="dv-cap">最近</span>'+rec.map(dvSwatch).join(''):'')+slots.map(dvSwatch).join('');
}
// ── B2 左栏：模板横条 + 图层列表 ──────────────────────────────
var DTPL_LABEL={'vermilion-slab':'朱砂厚板','indigo-slab':'靛蓝厚板','xhs-card':'社媒卡','points-three':'三要点','article-long':'图文长页','xhs-cover-pro':'小红书封面','interview-card':'访谈卡','list-three':'三点卡','quote-poster':'金句海报','chapter-divider':'章节分隔'};
function dvTplsPaint(){
var host=$('dv-tpls');
if(DV.tplFail){host.innerHTML=loadFailHTML('模板注册表',DV.tplFail,'dvSlotsRetry');return;}
if(!DV.tpls.length){host.innerHTML='<p class="dv-hint">模板加载中…</p>';return;}
host.innerHTML=DV.tpls.map(function(m){
return '<button class="dv-tpl'+(DV.tpl===m.id?' is-active':'')+'" data-dtpl="'+esc(m.id)+'"><b>'+esc(DTPL_LABEL[m.id]||m.id)+'</b><span>'+esc(m.kind)+'</span></button>';
}).join('');
}
function dvSetTpl(id){
if(id===DV.tpl)return;
var m=DV.tmeta[id];
if(!m)return;
if(DV.dirty){toast('先存稿再换模板',WN);return;}
var pre=dvSnap();
DV.loadGen++;
DV.tpl=id;DV.kind=m.kind;DV.params={};DV.bg=null;DV.lprops={};DV.dpos={};DV.order=null;DV.sel=-1;DV.matIds={};
DV.spec=(m.specs&&m.specs.indexOf(DV.spec)>=0)?DV.spec:m.specs[0];
dvTplsPaint();dvSpecsPaint();
dvCommit(pre);
dvSelect(-1);dvSet('loading');dvRenderNow();
}
// 规格横条按当前模板 meta.specs 重绘（静态源保 xhs 三档——锚面；运行时面）
function dvSpecsPaint(){
var m=DV.tmeta[DV.tpl],specs=(m&&m.specs)||DSPECS;
var LABEL={'xhs-3x4':'3:4','xhs-4x5':'4:5','square':'1:1','mp':'2.35:1','wide16x9':'16:9','bili16x10':'16:10','vertical9x16':'9:16','article-long':'长图'};
DSPECS=specs.slice();
$('dv-specs').innerHTML=specs.map(function(sp){return '<button class="chip'+(DV.spec===sp?' is-active':'')+'" data-dspec="'+esc(sp)+'">'+esc(LABEL[sp]||sp)+'</button>';}).join('');
}
function dvLayerName(i,n){
if(!n)return '图层'+i;
if(n.tagName==='text'){
var t=n.getAttribute('data-t');
if(t)return t;
var s=(n.textContent||'').trim().slice(0,10);
return s||'文字';
}
if(n.tagName==='image')return '图片';
return {rect:'矩形',circle:'圆',line:'线',path:'路径',g:'组'}[n.tagName]||n.tagName;
}
function dvLayersPaint(){
var host=$('dv-layers');
if(!host)return;
if(!DV.svg){host.innerHTML='<p class="dv-hint">先载入设计稿</p>';return;}
var o=DV.order||[],rows=[];
for(var j=o.length-1;j>=0;j--){
var i=o[j],lp=DV.lprops[i]||{};
var n=$('dv-stage').querySelector('[data-o="'+i+'"]');
rows.push('<div class="dv-lrow'+(DV.sel===i?' is-active':'')+(lp.locked?' is-locked':'')+(lp.visible===false?' eyehidden':'')+'" data-lrow="'+i+'" draggable="true">'
+'<span class="dv-lname">'+esc(dvLayerName(i,n))+'</span><span class="dv-lz">z'+j+'</span>'
+'<button class="dv-leye'+(lp.visible===false?' is-off':'')+'" data-dleye="'+i+'" title="'+(lp.visible===false?'显示':'隐藏')+'">'+(lp.visible===false?'⭘':'👁')+'</button>'
+'<button class="dv-lok'+(lp.locked?' is-on':'')+'" data-dlok="'+i+'" title="'+(lp.locked?'解锁':'锁定')+'">'+(lp.locked?'🔒':'⭘')+'</button></div>');
}
host.innerHTML=rows.join('')||'<p class="dv-hint">无元素</p>';
}
function dvLp(i){var lp=DV.lprops[i];if(!lp){lp={opacity:1,locked:false,visible:true,blend:'normal',fill:''};DV.lprops[i]=lp;}return lp;}
function dvToggleEye(i){
var pre=dvSnap(),lp=dvLp(i),n=$('dv-stage').querySelector('[data-o="'+i+'"]');
lp.visible=lp.visible===false?true:false;
if(n)n.style.display=lp.visible===false?'none':'';
dvCommit(pre);dvLayersPaint();
}
function dvToggleLock(i){
var pre=dvSnap(),lp=dvLp(i);
lp.locked=!lp.locked;
dvCommit(pre);dvLayersPaint();
}
// 拖拽重排：dragstart 记源行，drop 前后插（目标行 paint 序两侧）；paint 序与
// z 序同源（dvLayersOut 以 DV.order 下标写 z）。
var dvDragRow=null;
function dvRowDrop(target,before){
var o=DV.order||[];
var src=o.indexOf(dvDragRow),tgt=o.indexOf(target);
if(src<0||tgt<0||src===tgt)return;
var pre=dvSnap();
o.splice(src,1);
tgt=o.indexOf(target);
o.splice(before?tgt:tgt+1,0,dvDragRow);
dvCommit(pre);
dvMount();dvSelect(dvDragRow);
}
// ── B2 右栏：属性面板（选中元素 → 文字/image_slot；背景面板常驻）──────
function dvSelNode(){return DV.sel<0?null:$('dv-stage').querySelector('[data-o="'+DV.sel+'"]');}
function dvTextParam(n){
// 选中 text 元素 → 对应 params 槽（先 data-t，再按内容等值匹配；paragraphs
// 按段匹配——返回 {key, full, seg}）
var t=n.getAttribute('data-t');
if(t&&t in DV.params)return{key:t,full:String(DV.params[t]||''),seg:-1};
var txt=(n.textContent||'').trim();
var ks=Object.keys(DV.params);
for(var a=0;a<ks.length;a++){
var v=DV.params[ks[a]];
if(typeof v==='string'&&v===txt)return{key:ks[a],full:v,seg:-1};
}
if(DV.params.paragraphs){
var segs=String(DV.params.paragraphs).split('\n\n');
for(var b=0;b<segs.length;b++){
if(segs[b].trim()===txt)return{key:'paragraphs',full:DV.params.paragraphs,seg:b};
}
}
return null;
}
function dvImageSlotKey(n){
// 选中 image 元素 → image_slot 槽键（href 等值匹配；无图时取模板首个 image_slot 槽）
var href=n.getAttribute('href')||'';
var m=DV.tmeta[DV.tpl],schema=(m&&m.params_schema)||{};
var first=null;
for(var k in schema){
if(schema[k].type!=='image_slot')continue;
if(!first)first=k;
var v=DV.params[k];
var src=(v&&typeof v==='object')?v.src:v;
if(src&&src===href)return k;
}
return first;
}
// 空图片槽发现面：模板 image_slot 槽未选图时（无 image 元素可选）右栏直接
// 给「选图」入口——hero 占位区点击会被占位文案截走，此处是可靠路径。
var DSLOT_LABEL={hero_image:'头图',avatar:'头像'};
function dvEmptyImageSlots(){
var m=DV.tmeta[DV.tpl],schema=(m&&m.params_schema)||{},out=[];
for(var k in schema){
if(schema[k].type!=='image_slot')continue;
var v=DV.params[k];
if(!((v&&typeof v==='object')?v.src:v))out.push(k);
}
return out;
}
function dvPropPaint(){
var host=$('dv-prop-el'),n=dvSelNode(),empty=dvEmptyImageSlots();
if(!n&&!empty.length){host.hidden=true;host.innerHTML='';return;}
var html='';
if(!n){
html='<p class="dv-prop-title">空图片槽</p>'+empty.map(function(k){
return '<div class="dv-prop-row"><label>'+esc(DSLOT_LABEL[k]||k)+'</label><button class="btn" data-dvpick="slot" data-dvslot="'+esc(k)+'">从素材库选图</button><button class="btn" data-dvgen="slot" data-dvslot="'+esc(k)+'">✨ AI 生图</button></div>';
}).join('')+'<p class="dv-hint">选图后点画布图片元素可调 fit/蒙版</p>';
host.innerHTML=html;host.hidden=false;return;
}
var i=DV.sel,lp=dvLp(i);
html+='<p class="dv-prop-title">元素属性 · '+esc(dvLayerName(i,n))+'</p>';
if(n.tagName==='text'){
var tp=dvTextParam(n);
html+='<div class="dv-prop-row"><label>内容</label><input class="input" id="dv-prop-text" data-dvkey="'+esc(tp?tp.key:'')+'" value="'+esc(tp?tp.full:'')+'"'+(tp?'':' disabled')+'></div>';
if(tp&&tp.key==='paragraphs')html+='<p class="dv-hint">多段正文（空行分段）——编辑的是整个 paragraphs 槽</p>';
html+='<div class="dv-prop-row"><label>颜色</label><input type="color" id="dv-prop-fill" value="'+esc(lp.fill||'#1f2937')+'"></div>';
html+='<p class="dv-hint">字号/对齐用下方「排版」chips</p>';
}else if(n.tagName==='image'){
var key=dvImageSlotKey(n);
if(key){
var v=DV.params[key],cur=(v&&typeof v==='object')?v:{src:'',fit:'cover',mask:'none'};
var mid=DV.matIds['slot:'+key]||'';
html+='<div class="dv-prop-row"><label>图片</label><button class="btn" data-dvpick="slot" data-dvslot="'+esc(key)+'">从素材库选图</button><button class="btn" data-dvgen="slot" data-dvslot="'+esc(key)+'">✨ AI 生图</button>'+(mid?'<button class="btn" data-dvgen="slot" data-dvslot="'+esc(key)+'" data-dvbase="'+esc(mid)+'">✨ AI 改图</button>':'')+'</div>';
html+='<div class="dv-prop-row"><label>填充</label><div class="chips">'+DFITS.map(function(f){return '<button class="chip'+(cur.fit===f?' is-active':'')+'" data-dvfit="'+esc(key)+'" data-fv="'+f+'">'+(f==='cover'?'铺满':'完整')+'</button>';}).join('')+'</div></div>';
html+='<div class="dv-prop-row"><label>蒙版</label><div class="chips">'+DMASKS.map(function(mk){return '<button class="chip'+(cur.mask===mk?' is-active':'')+'" data-dvmask="'+esc(key)+'" data-fv="'+mk+'">'+({none:'无',rounded:'圆角',circle:'圆形',arch:'拱形'}[mk])+'</button>';}).join('')+'</div></div>';
}else html+='<p class="dv-hint">该图片元素不属模板槽位（仅可调层级/透明度）</p>';
}
if(empty.length&&n.tagName!=='image'){
html+='<p class="dv-prop-title">空图片槽</p>'+empty.map(function(k){
return '<div class="dv-prop-row"><label>'+esc(DSLOT_LABEL[k]||k)+'</label><button class="btn" data-dvpick="slot" data-dvslot="'+esc(k)+'">选图</button><button class="btn" data-dvgen="slot" data-dvslot="'+esc(k)+'">✨ AI 生图</button></div>';
}).join('');
}
html+='<div class="dv-prop-row"><label>透明</label><input type="range" min="0" max="1" step="0.05" value="'+(lp.opacity!=null?lp.opacity:1)+'" id="dv-prop-op" style="flex:1"></div>';
html+='<div class="dv-prop-row"><label>混合</label><div class="chips">'+DBLENDS.map(function(bl){return '<button class="chip'+((lp.blend||'normal')===bl?' is-active':'')+'" data-dvblend="'+bl+'">'+bl+'</button>';}).join('')+'</div></div>';
host.innerHTML=html;
host.hidden=false;
}
function dvBgParamsPaint(){
var host=$('dv-bg-params'),bg=DV.bg;
QA('#dv-bgt .chip').forEach(function(c){c.classList.toggle('is-active',bg&&c.getAttribute('data-dbgt')===bg.kind);});
if(!bg){host.innerHTML='<p class="dv-hint">默认=模板背景色槽（v1 语义）</p>';return;}
if(bg.kind==='solid'){
host.innerHTML='<div class="dv-prop-row"><label>颜色</label><input type="color" data-dvbg="color" value="'+esc(bg.color||'#ffffff')+'"></div>';
}else if(bg.kind==='linear'||bg.kind==='radial'){
var st=(bg.stops&&bg.stops.length===2)?bg.stops:[[0,'#ffffff'],[1,'#dbeafe']];
host.innerHTML='<div class="dv-prop-row"><label>起色</label><input type="color" data-dvbg="s0" value="'+esc(st[0][1])+'"></div>'
+'<div class="dv-prop-row"><label>止色</label><input type="color" data-dvbg="s1" value="'+esc(st[1][1])+'"></div>'
+(bg.kind==='linear'?'<div class="dv-prop-row"><label>角度</label><input class="input" type="number" min="0" max="360" data-dvbg="angle" value="'+(+bg.angle||135)+'"></div>':'');
}else if(bg.kind==='pattern'){
host.innerHTML='<div class="dv-prop-row"><label>底色</label><input type="color" data-dvbg="color" value="'+esc(bg.color||'#ffffff')+'"></div>'
+'<div class="dv-prop-row"><label>纹样</label><div class="chips dv-pat">'+DPATS.map(function(pt){return '<button class="chip'+((bg.pattern||'dots')===pt?' is-active':'')+'" data-dvpat="'+pt+'" title="'+pt+'">'+({dots:'·点',grid:'▦格',waves:'〜波',paper:'▤纸'}[pt])+'</button>';}).join('')+'</div></div>';
}else{
var bgMid=DV.matIds.bg||'';
host.innerHTML='<div class="dv-prop-row"><label>图片</label><button class="btn" data-dvpick="bg">从素材库选图</button><button class="btn" data-dvgen="bg">✨ AI 生图</button>'+(bgMid?'<button class="btn" data-dvgen="bg" data-dvbase="'+esc(bgMid)+'">✨ AI 改图</button>':'')+'</div>'
+'<div class="dv-prop-row"><label>蒙纱</label><input type="range" min="0" max="1" step="0.05" value="'+(+bg.overlay_alpha||0)+'" data-dvbg="overlay_alpha" style="flex:1"><span class="dv-lz">'+Math.round(+bg.overlay_alpha||0)+'</span></div>'
+'<div class="dv-prop-row"><label>纱色</label><input type="color" data-dvbg="color" value="'+esc(bg.color||'#000000')+'"></div>';
}
}
function dvSetBgKind(kind){
var m=DV.tmeta[DV.tpl];
var allowed=(m&&m.backgrounds)||['solid'];
if(allowed.indexOf(kind)<0){toast('当前模板不允许'+DBG_LABEL[kind]+'背景',WN);return;}
var pre=dvSnap();
if(!DV.bg||!DV.bg.kind||DV.bg.kind!==kind){
DV.bg=DV.bg||{};
DV.bg.kind=kind;
if(kind==='linear'||kind==='radial'){if(!DV.bg.stops||DV.bg.stops.length!==2)DV.bg.stops=[[0,'#ffffff'],[1,'#dbeafe']];}
if(kind==='image'){DV.bg.color=DV.bg.color||'#000000';DV.bg.overlay_alpha=DV.bg.overlay_alpha==null?0.35:DV.bg.overlay_alpha;}
}
dvCommit(pre);
dvBgParamsPaint();
dvGo();
}
function dvBgParam(name,val){
if(!DV.bg)return;
var pre=dvSnap();
if(name==='s0'||name==='s1'){
if(!DV.bg.stops||DV.bg.stops.length!==2)DV.bg.stops=[[0,'#ffffff'],[1,'#dbeafe']];
DV.bg.stops[name==='s0'?0:1]=[+DV.bg.stops[name==='s0'?0:1][0]||0,val];
}else if(name==='overlay_alpha'||name==='angle'){
DV.bg[name]=+val||0;
}else DV.bg[name]=val;
dvCommit(pre);
dvGo();
}
// ── B2 素材库选图（GET /api/materials?type=image + /api/materials/file；上传
// 走既有二进制旁路 POST /api/materials/upload——选中即取 full 变体转 dataURI
// 落槽/落背景，dataURI 经 model 校验（本地引用零外联））
async function dvPickOpen(mode,slot){
DV.pick={mode:mode,slot:slot||''};
$('dv-pick').hidden=false;
await dvPickLoad();
}
async function dvPickLoad(){
try{
var d=await getJSON('/api/materials?type=image&limit=60');
var items=(d.items||[]).filter(function(m){return m.type==='image';});
$('dv-pick-grid').innerHTML=items.length?items.map(function(m){
return '<button class="dv-pick-cell" data-dpick="'+esc(m.id)+'"><img loading="lazy" src="/api/materials/file?id='+encodeURIComponent(m.id)+'&variant=thumb" alt=""><span>'+esc(m.title||m.id)+'</span></button>';
}).join(''):'<p class="dv-hint">暂无图片素材——用左下「上传本机图」或去素材库导入。</p>';
}catch(err){
$('dv-pick-grid').innerHTML=loadFailHTML('图片素材',err.message,'dvPickLoad');
}
}
async function dvFetchMatDataUrl(id){
var res=await fetch('/api/materials/file?id='+encodeURIComponent(id)+'&variant=full');
if(!res.ok)throw new Error('HTTP '+res.status);
var blob=await res.blob();
return new Promise(function(r2,rj2){var fr=new FileReader();fr.onload=function(){r2(String(fr.result));};fr.onerror=function(){rj2(new Error('读取失败'));};fr.readAsDataURL(blob);});
}
async function dvPickSel(id){
try{
var url=await dvFetchMatDataUrl(id);
dvAssignImage(url,id,DV.pick);
}catch(err){toast('取图失败：'+err.message,ER);}
}
function dvAssignImage(dataUrl,matId,target){
$('dv-pick').hidden=true;
var tg=target||DV.pick;
if(!tg)return;
var pre=dvSnap();
if(tg.mode==='bg'){
DV.bg=DV.bg||{};
DV.bg.kind='image';DV.bg.image=dataUrl;
DV.bg.color=DV.bg.color||'#000000';
DV.bg.overlay_alpha=DV.bg.overlay_alpha==null?0.35:DV.bg.overlay_alpha;
if(matId)DV.matIds.bg=matId;else delete DV.matIds.bg;
dvBgParamsPaint();
}else{
var key=tg.slot;
var v=DV.params[key],cur=(v&&typeof v==='object')?v:{fit:'cover',mask:'none'};
DV.params[key]=Object.assign({},cur,{src:dataUrl});
if(matId)DV.matIds['slot:'+key]=matId;else delete DV.matIds['slot:'+key];
dvPropPaint();
}
dvCommit(pre);
dvGo();
}
// A2.1：MG.mountDrawer 正式接入 #design（携带 DV.loadGen 世代守卫 + dvSnap 撤销闭环）
function dvGenOpen(mode,slot,baseMaterialId){
if(!DV.art){toast('先载入设计稿再生成图片',WN);return;}
var target={mode:mode||'slot',slot:slot||'',art:DV.art,tpl:DV.tpl,loadGen:DV.loadGen};
mgLoad().then(function(){
var opts={
context:'design',
size:dvSpecToMgSize(DV.spec),
onAdopt:async function(ad){
if(!ad||!ad.id)return;
if(target.loadGen!==DV.loadGen||target.art!==DV.art){
toast('图片已存入素材库（原设计稿已切换，未自动填入）',WN);
return;
}
var url=await dvFetchMatDataUrl(ad.id);
if(target.loadGen!==DV.loadGen||target.art!==DV.art){
toast('图片已存入素材库（原设计稿已切换，未自动填入）',WN);
return;
}
dvAssignImage(url,ad.id,target);
toast('已填入画布（⌘Z 可撤回）',OK);
}
};
if(baseMaterialId)opts.baseMaterialId=baseMaterialId;
MG.mountDrawer(opts);
}).catch(function(err){toast('生图面板装载失败：'+err.message,ER);});
}
async function dvPickUpload(file){
try{
var res=await fetch('/api/materials/upload?confirm=1&name='+encodeURIComponent(file.name),{method:'POST',body:file});
var d={};try{d=await res.json();}catch(e2){}
if(!res.ok)throw new Error(d.error||'HTTP '+res.status);
toast('已上传'+(d.dedup?'（幂等命中）':''),OK);
await dvPickLoad();
if(d.material&&d.material.id)dvPickSel(d.material.id);
}catch(err){toast('上传失败：'+err.message,ER);}
}
function dvSync(){
[['dspec',DV,'spec'],['dfs',DV.params,'font_size','M'],['dal',DV.params,'align','left'],['dslot',DV.params,'background_slot','background']].forEach(function(it){
var cur=it[1][it[2]];
if(cur==null)cur=it[3]||'';
QA('[data-'+it[0]+']').forEach(function(c){c.classList.toggle('is-active',c.getAttribute('data-'+it[0])===cur);});
});
$('dv-dirty').hidden=!DV.dirty;
$('dv-save-btn').disabled=!DV.dirty||DV.st!=='ready';
$('dv-export-btn').disabled=DV.st!=='ready';
$('dv-undo').hidden=!DV.undo.length;
if(DV.undo.length)$('dv-undo').textContent='撤销 '+DV.undo.length+' 步 · ⌘Z/⇧⌘Z';
$('dv-skel').hidden=DV.st!=='loading';
$('dv-stage').hidden=!DV.svg;
$('dv-empty').hidden=!!DV.svg||DV.st==='loading';
dvLayersPaint();dvTplsPaint();dvSpecsPaint();dvBgParamsPaint();dvPropPaint();
}
async function dvFillArts(){
await loadArticles();
var sel=$('dv-art'),cur=sel.value,opts='<option value="">选择文章…</option>';
state.articles.forEach(function(a){opts+='<option value="'+esc(a.path)+'">'+esc(a.title||a.path)+'</option>';});
sel.innerHTML=opts;
if(cur)sel.value=cur;
// V5（2026-11-26 视觉编辑审查批）：datalist 同步（搜索框联想）+ 过滤联动
var dl=$('dv-art-list');
if(dl){
dl.innerHTML=state.articles.map(function(a){return '<option value="'+esc(a.title||a.path)+'">'+esc(a.path)+'</option>';}).join('');
var flt=$('dv-art-filter');
if(flt&&!flt._bound){
flt._bound=1;
flt.addEventListener('input',function(){
var q=this.value.trim().toLowerCase();
var found=state.articles.find(function(a){return String(a.title||a.path).toLowerCase().indexOf(q)>=0;});
if(found)sel.value=found.path;
});
flt.addEventListener('change',function(){
// 从联想列表选中 → 找匹配项并设 select
var q=this.value.trim();
var found=state.articles.find(function(a){return String(a.title||a.path)===q||String(a.path)===q;});
if(found){sel.value=found.path;dvLoad();}
});
}
}
}
async function dvEnter(){
await dvFillArts();
await dvLoadSlots();dvColorChips();dvBgParamsPaint();
var hp=new URLSearchParams((location.hash||'').split('?')[1]||'').get('article');
if(DV.loadedOnce&&(!hp||hp===DV.art))return;
var path=hp||state.detailPath||($('dv-art').options[1]||{}).value;
if(path){$('dv-art').value=path;dvLoad();}
}

// 路由入口（原 renderRoute design 分支 `await dvEnter()` 迁入——A 类专项）
VAPI.design={enter:dvEnter};
function bindDesign(){
// F72 编辑器事件：点选/拖动全走 SVG DOM 原生指针事件（零依赖红线）；8px 网格吸附
var on=function(id,fn){$(id).addEventListener('click',fn);};
$('dv-stage').addEventListener('pointerdown',function(e){
if(DV.st!=='ready')return;
var svgEl=$('dv-stage').querySelector('svg');
if(!svgEl)return;
DV.k=svgEl.getBoundingClientRect().width/(DV.w||1)||1;
var n=e.target.closest('[data-o]');
if(!n){dvSelect(-1);return;}
var i=+n.getAttribute('data-o');
if(DV.sel!==i)dvSelect(i);
if((DV.lprops[i]||{}).locked){toast('图层已锁定（图层列表解锁后可编辑）',WN);return;}
DV.drag={n:n,i:i,sx:e.clientX,sy:e.clientY,moved:false,pre:dvSnap()};
if(n.setPointerCapture)n.setPointerCapture(e.pointerId);
e.preventDefault();
});
$('dv-stage').addEventListener('pointermove',function(e){
if(!DV.drag)return;
var d=DV.drag,dx=e.clientX-d.sx,dy=e.clientY-d.sy;
if(!d.moved&&Math.abs(dx)<3&&Math.abs(dy)<3)return;
if(!d.moved){d.moved=true;d.n.classList.add('dv-drag');}
var k=DV.k,gx=Math.round(dx/k/8)*8,gy=Math.round(dy/k/8)*8;
d.gx=gx;d.gy=gy;
d.n.setAttribute('transform','translate('+gx+','+gy+')');
});
$('dv-stage').addEventListener('pointerup',function(){
if(!DV.drag)return;
var d=DV.drag;DV.drag=null;
d.n.classList.remove('dv-drag');
if(!d.moved)return;
if(d.gx||d.gy){DV.dpos[d.i]=[d.gx,d.gy];dvCommit(d.pre);}
else d.n.removeAttribute('transform');
dvHandles();
});
$('dv-stage').addEventListener('dblclick',function(e){
if(DV.st!=='ready')return;
var n=e.target.closest('[data-t]');
if(!n)return;
var key=n.getAttribute('data-t'),tin=$('dv-tin'),s=$('dv-stage').querySelector('svg').getBoundingClientRect(),r=$('dv-wrap').getBoundingClientRect(),b=n.getBBox(),k=s.width/(DV.w||1);
tin.style.left=(s.left-r.left+b.x*k)+'px';
tin.style.top=(s.top-r.top+(b.y+b.height)*k+4)+'px';
tin.style.width=Math.max(140,b.width*k+28)+'px';
tin.setAttribute('data-dtk',key);
tin.value=String(DV.params[key]==null?'':DV.params[key]);
tin.hidden=false;tin.focus();tin.select();
});
$('dv-tin').addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Enter')this.blur();
else if(e.key==='Escape'){this.removeAttribute('data-dtk');this.hidden=true;}
});
$('dv-tin').addEventListener('blur',function(){
var key=this.getAttribute('data-dtk');
this.hidden=true;
if(!key)return;
this.removeAttribute('data-dtk');
var v=this.value,pre=dvSnap();
if(String(DV.params[key]==null?'':DV.params[key])===v)return;
DV.params[key]=v;
dvCommit(pre);
dvGo();
});
// 视图级委托：chip 组（规格/色槽/字号/对齐/导出弹层）+ B2 新面（模板/背景
// 类型/纹样/图层眼睛锁/image_slot fit·mask/混合/选图入口）+ 弹层遮罩关闭
$('view-design').addEventListener('click',function(e){
var t=e.target;
if(t.classList.contains('modal-overlay')){t.hidden=true;DV.pendSpec='';DV.pick=null;return;}
var b=t.closest('[data-dspec],[data-dslot],[data-dfs],[data-dal],[data-exspec],[data-exroute],[data-dtpl],[data-dbgt],[data-dvpat],[data-dleye],[data-dlok],[data-lrow],[data-dvfit],[data-dvmask],[data-dvblend],[data-dvpick],[data-dvgen]');
if(!b)return;
if(b.hasAttribute('data-dvgen'))return dvGenOpen(b.getAttribute('data-dvgen'),b.getAttribute('data-dvslot')||'',b.getAttribute('data-dvbase')||'');
if(b.hasAttribute('data-dspec'))return dvSetSpec(b.getAttribute('data-dspec'));
if(b.hasAttribute('data-dtpl'))return dvSetTpl(b.getAttribute('data-dtpl'));
if(b.hasAttribute('data-exspec')||b.hasAttribute('data-exroute')){
b.parentElement.querySelectorAll('.chip').forEach(function(c){c.classList.toggle('is-active',c===b);});
return;
}
if(b.hasAttribute('data-dbgt'))return dvSetBgKind(b.getAttribute('data-dbgt'));
if(b.hasAttribute('data-dvpat')){if(DV.bg){var pre=dvSnap();DV.bg.pattern=b.getAttribute('data-dvpat');dvCommit(pre);dvBgParamsPaint();dvGo();}return;}
if(b.hasAttribute('data-dleye'))return dvToggleEye(+b.getAttribute('data-dleye'));
if(b.hasAttribute('data-dlok'))return dvToggleLock(+b.getAttribute('data-dlok'));
if(b.hasAttribute('data-lrow'))return dvSelect(+b.getAttribute('data-lrow'));
if(b.hasAttribute('data-dvfit')){var fk=b.getAttribute('data-dvfit'),fv=b.getAttribute('data-fv'),fvv=DV.params[fk];DV.params[fk]=Object.assign({},(fvv&&typeof fvv==='object')?fvv:{}, {fit:fv});dvCommit(dvSnap());dvPropPaint();dvGo();return;}
if(b.hasAttribute('data-dvmask')){var mk=b.getAttribute('data-dvmask'),mv=b.getAttribute('data-fv'),mvv=DV.params[mk];DV.params[mk]=Object.assign({},(mvv&&typeof mvv==='object')?mvv:{}, {mask:mv});dvCommit(dvSnap());dvPropPaint();dvGo();return;}
if(b.hasAttribute('data-dvblend')){var bi=+b.getAttribute('data-dvblend');if(DV.sel>=0){var pre2=dvSnap();dvLp(DV.sel).blend=b.getAttribute('data-dvblend');var nn=dvSelNode();if(nn)nn.setAttribute('style','mix-blend-mode:'+DV.lprops[DV.sel].blend);dvCommit(pre2);dvPropPaint();}return;}
if(b.hasAttribute('data-dvpick'))return dvPickOpen(b.getAttribute('data-dvpick'),b.getAttribute('data-dvslot')||'');
var key=b.hasAttribute('data-dslot')?'background_slot':b.hasAttribute('data-dfs')?'font_size':'align';
var v=b.getAttribute('data-dslot')||b.getAttribute('data-dfs')||b.getAttribute('data-dal');
if(v===DV.params[key])return;
var pre=dvSnap();
DV.params[key]=v;
if(key==='background_slot'){dvRecentAdd(v);dvColorChips();}
dvCommit(pre);dvGo();
});
// B2 属性面板 input 面：文字内容/文字色/透明度/背景参数（color·number·range）
$('view-design').addEventListener('input',function(e){
var el=e.target;
if(el.id==='dv-prop-text'){
var key=el.getAttribute('data-dvkey');
if(!key||!(key in DV.params))return;
var pre=dvSnap();
DV.params[key]=el.value;
dvCommit(pre);dvGo();return;
}
if(el.id==='dv-prop-fill'){var n2=dvSelNode();if(n2&&DV.sel>=0){var pre3=dvSnap();dvLp(DV.sel).fill=el.value;n2.setAttribute('fill',el.value);dvCommit(pre3);}return;}
if(el.id==='dv-prop-op'){var n3=dvSelNode();if(n3&&DV.sel>=0){var lp=dvLp(DV.sel);lp.opacity=+el.value;n3.setAttribute('opacity',String(lp.opacity));}return;}
var bgk=el.getAttribute('data-dvbg');
if(bgk){dvBgParam(bgk,el.value);
if(bgk==='overlay_alpha'){var sp=el.parentElement&&el.parentElement.querySelector('.dv-lz');if(sp)sp.textContent=Math.round(+el.value||0);}
}
});
// B2 图层行拖拽重排（HTML5 DnD；paint 序=z 序）
$('dv-layers').addEventListener('dragstart',function(e){
var row=e.target.closest('[data-lrow]');
if(!row)return;
dvDragRow=+row.getAttribute('data-lrow');
e.dataTransfer.effectAllowed='move';
try{e.dataTransfer.setData('text/plain',String(dvDragRow));}catch(err2){}
});
$('dv-layers').addEventListener('dragover',function(e){
var row=e.target.closest('[data-lrow]');
if(row&&dvDragRow!=null&&+row.getAttribute('data-lrow')!==dvDragRow){e.preventDefault();return;}
if(!row)e.preventDefault();
});
$('dv-layers').addEventListener('drop',function(e){
var row=e.target.closest('[data-lrow]');
e.preventDefault();
if(!row||dvDragRow==null)return;
var rect=row.getBoundingClientRect(),before=e.clientY<rect.top+rect.height/2;
dvRowDrop(+row.getAttribute('data-lrow'),before);
dvDragRow=null;
});
$('dv-layers').addEventListener('dragend',function(){dvDragRow=null;});
// B2 素材选图弹层：格子点击/取消/上传
$('dv-pick-grid').addEventListener('click',function(e){
var c=e.target.closest('[data-dpick]');
if(c)dvPickSel(c.getAttribute('data-dpick'));
});
on('dv-pick-cancel',function(){$('dv-pick').hidden=true;DV.pick=null;});
if($('dv-pick-gen'))on('dv-pick-gen',function(){var p=DV.pick;$('dv-pick').hidden=true;DV.pick=null;if(p)dvGenOpen(p.mode,p.slot,'');});
if(window.__ms&&window.__ms.dirty){
window.__ms.dirty.register('design:canvas',{category:'design',label:'视觉编辑未存稿',isDirty:function(){return !!(DV.dirty||DV.st==='saving'||DV.st==='exporting');},flush:function(){if(window.__ms.drafts)window.__ms.drafts.flushSync('design');}});
}
$('dv-pick-file').addEventListener('change',function(){
var f=this.files&&this.files[0];
this.value='';
if(f)dvPickUpload(f);
});
on('dv-fwd',function(){dvMove(1);});
on('dv-bwd',function(){dvMove(-1);});
on('dv-load-btn',function(){dvLoad();});
on('dv-empty-load',function(){dvLoad();}); // FEAT-5：空态引导 CTA 与头「载入」同路
on('dv-save-btn',function(){dvSave();});
on('dv-export-btn',function(){$('dv-ex').hidden=false;});
$('dv-art').addEventListener('change',function(){
if(DV.dirty){toast('先存稿再换文章',WN);this.value=DV.art||'';return;}
if(this.value)dvLoad();
});
on('dv-sw-cancel',function(){$('dv-sw').hidden=true;DV.pendSpec='';});
on('dv-sw-drop',function(){$('dv-sw').hidden=true;var s=DV.pendSpec;DV.pendSpec='';dvApplySpec(s);});
$('dv-sw-save').addEventListener('click',async function(){var s=DV.pendSpec;$('dv-sw').hidden=true;DV.pendSpec='';await dvSave();dvApplySpec(s);});
on('dv-ex-go',function(){dvExportGo();});
// F72 编辑器域快捷键：⌘Z/⇧⌘Z 撤销重做（表外新增，编辑器域内生效）；Esc 逐层收
// （切换确认/导出弹层/选图弹层 → 取消选中）。⌘1-7 七视图导航在全局 keydown（深构 §5.1/
// §八-4 分域裁决：视图外管导航、#article 内 ⌘1-4 管 tab）——原 design 域内实现
// 属作用域缺陷，2026-11-17 集成轮修复移全局。
document.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if($('view-design').hidden)return;
if(e.target.closest&&e.target.closest('input,textarea,select'))return;
var m=e.metaKey||e.ctrlKey;
if(m&&(e.key==='z'||e.key==='Z')){e.preventDefault();e.shiftKey?dvTravel(0):dvTravel(1);return;}
if(e.key==='Escape'){
if(!$('dv-sw').hidden){$('dv-sw').hidden=true;DV.pendSpec='';return;}
if(!$('dv-ex').hidden){$('dv-ex').hidden=true;return;}
if(!$('dv-pick').hidden){$('dv-pick').hidden=true;DV.pick=null;return;}
dvSelect(-1);
}
});
}
bindDesign();
// @endview
// @view:publish
function filterArticles(){
return state.articles.filter(function(a){
var checks=a.checks||{},flags=a.flags||{};
if(state.filter==='draft') return articleStatus(a)==='draft';
if(state.filter==='pending') return (checks.fail||0)===0&&(checks.warn||0)===0&&articleStatus(a)==='draft'&&!flags.published;
if(state.filter==='reviewed') return articleStatus(a)==='reviewed';
if(state.filter==='published') return Boolean(flags.published);
if(state.filter==='fail') return (checks.fail||0)>0;
return true;
});
}
function qArt(iconName,label,count){
return '<span class="qa">'+I(iconName)+esc(label)+(count==null?'':' <span class="qa-n">'+count+'</span>')+'</span>';
}
// R3-2：FAIL 徽章直链检查 Tab（2026-11-25）——卡片整体是 <a.article-card>，
// 内嵌 <a> 会被浏览器隐式闭合、把卡尾 DOM 甩出卡外（Playwright 实测），故用
// role=link + href 属性的 span 承载深链、键盘可触发，点击委托 stopPropagation。
function checkSummary(checks,path){
var fail=(checks&&checks.fail)||0,warn=(checks&&checks.warn)||0,pass=(checks&&checks.pass)||0;
if(fail>0) return '<span class="qcheck fail" role="link" tabindex="0" data-checks="'+(path?esc(path):'')+'" href="#article?path='+(path?encodeURIComponent(path):'')+'&tab=checks" title="有 '+fail+' 项 FAIL——进详情「检查」Tab 看原文与修复命令（点击直达）">'+I('error')+'FAIL '+fail+'</span>';
if(warn>0) return '<span class="qcheck warn" title="有 '+warn+' 项 WARN——进详情「检查」Tab 看原文">'+I('warning')+'WARN '+warn+'</span>';
return '<span class="qcheck pass">'+I('check')+'检查通过'+(pass?' '+pass+' 项':'')+'</span>';
}
function articleCard(item){
var href='#article?path='+encodeURIComponent(item.path)+'&tab=edit';
var f=item.flags||{};
var variants=Array.isArray(f.variants)?f.variants:[];
var title=esc(item.title||item.path);
var coverRel='';
if(item.cover){
var slash=item.path.lastIndexOf('/');
coverRel=(slash>=0?item.path.slice(0,slash+1):'')+item.cover;
}
var arts=[];
if(variants.length) arts.push(qArt('edit','变体 ',variants.length));
if(f.pack) arts.push(qArt('upload','物料包'));
if(f.review) arts.push(qArt('eye','对照'));
if(f.published) arts.push(qArt('publish','已发草稿'));
// B3 多媒体（2026-11-26）：媒体徽章——🎬 视频文章（frontmatter.media 或 :::video
// 块）/ 🖼 含图 N 张（![](…) 计数）；数据面=GET /api/articles 的 media 键（缺失回退无徽章）
var md=item.media||{};
if(md.video) arts.push(qArt('video','视频文章'));
if(md.images) arts.push(qArt('image','含图 ',md.images));
return '<a class="article-card qcard" href="'+href+'">' +
'<div class="qcard-cover"'+(coverRel?' data-cover="'+esc(coverRel)+'"':'')+'>' +
'<div class="qcover-block"><span class="qcover-text">'+title+'</span></div></div>' +
'<div class="qcard-body">' +
'<h3 class="card-title qcard-title">'+title+'</h3>' +
'<div class="qcard-meta">'+cardStatusBadge(item)+'<span class="qcard-time">'+esc(item.date||'—')+'</span></div>' +
(arts.length?'<div class="qcard-arts">'+arts.join('')+'</div>':'') +
(variants.length?'<div class="tags qcard-variants">'+variants.map(function(code){
return '<span class="tag accent">'+esc(code)+Z;}).join('')+'</div>':'') +
'<div class="qcard-foot">'+checkSummary(item.checks,item.path)+'<button class="btn btn-ghost qcard-cover-btn" data-dvart="'+esc(item.path)+'" title="视觉编辑：为这篇文章生成封面/配图（选模板→存稿→导出 PNG）">🎨 封面</button><button class="btn btn-ghost qcard-fb" data-fb="'+esc(item.path)+'" title="反哺素材库：全文归档 / 摘取段落 / AI 提炼论点">→ 素材库</button></div>' +
'</div></a>';
}
function mountCovers(){
var nodes=$('article-list').querySelectorAll('[data-cover]');
for(var i=0;i<nodes.length;i++){
var host=nodes[i];
var img=document.createElement('img');
img.alt='封面';
img.className='qcover-img';
img.src='/asset?path='+encodeURIComponent(host.getAttribute('data-cover'));
img.onerror=function(){ if(this.parentNode) this.remove(); };
host.appendChild(img);
}
}
function pubCounts(){
var all=state.articles.length;
var n={all:all,draft:0,pending:0,reviewed:0,published:0,fail:0};
state.articles.forEach(function(a){
var c=a.checks||{},f=a.flags||{};
if(articleStatus(a)==='draft') n.draft += 1;
if((c.fail||0)===0&&(c.warn||0)===0&&articleStatus(a)==='draft'&&!f.published) n.pending += 1;
if(articleStatus(a)==='reviewed') n.reviewed += 1;
if(f.published) n.published += 1;
if((c.fail||0)>0) n.fail += 1;
});
return n;
}
// 漏斗带（重构设计 §3.4）：四级计数=articles 载荷前端聚合；viz 序列着色；段可点=筛选深链
function renderFunnel(){
var n=pubCounts();
var segs=[['draft','草稿',n.draft,'var(--viz-4,#9c5700)'],['pending','待审',n.pending,'var(--viz-1,#2c5f8a)'],['reviewed','已审',n.reviewed,'var(--viz-2,#c0392b)'],['published','已发布',n.published,'var(--viz-3,#1a7038)']];
$('funnel-band').innerHTML=segs.map(function(s,i){
var rate=i&&segs[i-1][2]?Math.round(s[2]/segs[i-1][2]*100)+'%':'—';
return '<button class="fb-seg" data-filter="'+s[0]+'" title="跳到「'+s[1]+'」筛选档" style="flex:'+(s[2]||1)+'">' +
'<span class="fb-n" style="color:'+s[3]+'">'+s[2]+'</span><span class="fb-t">'+s[1]+(i?' <span class="fb-rate">←'+rate+'</span>':'')+'</span></button>';
}).join('<span class="fb-arrow" aria-hidden="true">›</span>');
}
function updateChipCounts(){
var n=pubCounts();
$('count-all').textContent=n.all;
$('count-draft').textContent=n.draft;
$('count-pending').textContent=n.pending;
$('count-reviewed').textContent=n.reviewed;
$('count-published').textContent=n.published;
$('count-fail').textContent=n.fail;
$('queue-sub').textContent='共 '+n.all+' 篇 · 草稿 '+n.draft+' · 待审 '+n.pending+' · 已审 '+n.reviewed+' · 已发布 '+n.published;
updateNavBadge('nav-badge-publish',n.pending); // §2.1 发布位徽标=待审数
renderFunnel();
}
var EMPTY_TEXT=$('queue-empty-text').textContent;
// renderSkeleton 真身已迁 core 段共享块（消费点=core loadArticles——直入
// #article/⌘K 首载时 publish 未注入也能出骨架；A 类专项 2026-11-20）
// 视图内筛选/视图形态一律 replaceState（契约 §4.3：筛选不污染历史）
function syncPubHash(){
var q=[];
if(state.filter!=='all')q.push('filter='+state.filter);
if(state.sview!=='grid')q.push('view='+state.sview);
history.replaceState(null,'','#publish'+(q.length?'?'+q.join('&'):''));
}
function setFilter(name){
state.filter=name;
qsel=-1;
syncPubHash();
renderPublish();
}
var qsel=-1;
function qCards(){return [].slice.call((state.sview==='list'?$('pub-rows'):$('article-list')).querySelectorAll(state.sview==='list'?'.pub-row':'.article-card'));}
function paintQSel(){
var cards=qCards(),i;
if(qsel>=cards.length)qsel=cards.length-1;
for(i=0;i<cards.length;i++)cards[i].classList.toggle('qsel',i===qsel);
if(qsel>=0&&cards[qsel])cards[qsel].scrollIntoView({block:'nearest'});}
function moveQSel(d){
var cards=qCards();
if(!cards.length)return;
qsel=qsel<0?(d>0?0:cards.length-1):Math.min(cards.length-1,Math.max(0,qsel+d));
paintQSel();}
function openQSel(){
var cards=qCards();
if(qsel>=0&&cards[qsel])location.hash=cards[qsel].getAttribute('href').slice(1);}
function pubRow(item){
var href='#article?path='+encodeURIComponent(item.path)+'&tab=edit';
var f=item.flags||{},variants=Array.isArray(f.variants)?f.variants:[];
return '<a class="pub-row" href="'+href+'">'+cardStatusBadge(item)+'<span class="pub-row-t">'+esc(item.title||item.path)+'</span><span class="pub-row-pl">'+(variants.length?variants.map(function(code){return '<span class="tag accent">'+esc(code)+Z;}).join(''):'<span class="muted">—')+'</span>'+checkSummary(item.checks,item.path)+'<button class="btn btn-ghost qcard-fb" data-fb="'+esc(item.path)+'" title="反哺素材库：全文归档 / 摘取段落 / AI 提炼论点">→素材库</button><span class="pub-row-time">'+esc(item.date||'—')+'</span></a>';
}
// ── N-2 文章反哺（2026-11-21，设计 §3.2 三路径）────────────────────────
// 文章 → 素材库回程：mode=full 整篇归档（剥 frontmatter，provenance 记
// published_from）/ excerpt 行区间摘取（start_line/end_line 1-based 双闭，
// 对剥除 frontmatter 后的正文行计）/ distill AI 抽 3-5 条核心论点→多条
// spark（license=AI-GENERATED）。POST /api/materials/from-article（同步瞬时，
// 不走 job）；幂等（uri 锚 article://<slug>…，重复提交 dedup 命中不追加）；
// distill 未配置 AI → 可读降级面（err 文案回显 #fb-note）。弹窗复用 #viewer
// 通用面板（clipCard 同款——表单 innerHTML 进 viewer-body，viewJob 等既有
// 用法互不干扰：模式切换/提交/关闭全走 #viewer 委托，id 前缀 fb- 独占）。
// slug=文章文件名主干（服务端只认 articles_root 直下 <slug>.md，子目录文章
// 由 400 可读错误暴露——不做前端静默截断）。
var FB={slug:'',mode:'full'};
function fbSlug(path){return String(path||'').replace(/\.md$/i,'').split('/').pop();}
function fbForm(){
var f=$('fb-form');
if(!f)return;
f.innerHTML=FB.mode==='excerpt'
?'<label class="field">起行 <input id="fb-s" class="input" type="number" min="1" value="1" style="width:90px"></label><label class="field">止行 <input id="fb-e" class="input" type="number" min="1" value="10" style="width:90px"></label><span class="action-hint" style="margin:0">对剥除 frontmatter 后的正文行计（1 起算、双闭区间）</span>'
:FB.mode==='distill'
?'<span class="action-hint" style="margin:0">AI 通读全文提炼 3-5 条核心论点，每条独立成一条灵感 spark（license=AI-GENERATED，可在素材库「✦ 灵感」筛出）。</span>'
:'<span class="action-hint" style="margin:0">正文全文（剥 frontmatter）存为 type=text 素材；血统记 published_from ← 本文。</span>';
}
function fbOpen(path){
FB.slug=fbSlug(path);
FB.mode='full';
$('viewer-title').textContent='反哺素材库 · '+FB.slug;
$('viewer-body').innerHTML=
'<p class="action-hint">把这篇文章回流进素材库，喂给下一轮创作。三路径均幂等——重复提交命中既有条，不重复入库。</p>'+
'<div class="chips"><button class="chip is-active" data-fbm="full">全文归档</button><button class="chip" data-fbm="excerpt">摘取段落</button><button class="chip" data-fbm="distill">提炼论点</button></div>'+
'<div class="action-row" id="fb-form"></div>'+
'<div class="action-row"><button class="btn btn-primary" id="fb-go">提交</button><button class="btn" id="fb-x">关闭</button></div>'+
'<p class="action-hint" id="fb-note"></p>';
fbForm();
$('viewer').hidden=false;
}
async function fbGo(btn){
btn.disabled=true;
var note=$('fb-note');
if(note)note.textContent='';
var body={slug:FB.slug,mode:FB.mode,confirm:true};
if(FB.mode==='excerpt'){
body.start_line=parseInt(($('fb-s')||{}).value,10);
body.end_line=parseInt(($('fb-e')||{}).value,10);
}
try{
var d=await postJSON('/api/materials/from-article',body);
if(FB.mode==='distill')toast('提炼完成：新增 '+((d.materials||[]).length)+' 条论点 spark'+(d.skipped?'（'+d.skipped+' 条槽位已存，跳过）':''),OK);
else toast(d.dedup?'反哺素材已存过（幂等命中，未重复入库）':'已归档为素材「'+(((d.material||{}).title)||FB.slug)+'」',d.dedup?WN:OK);
$('viewer').hidden=true;
loadMaterials().then(function(){renderCollRail();viewRepaint('material');});
}catch(err){if(note)note.textContent=err.message;btn.disabled=false;}
}
function renderPublish(){
var items=filterArticles();
updateChipCounts(); // D4 统计行（设计终评 §三 P1-D4）：头部先算——列表渲染异常也不失更新
QA('[data-filter]').forEach(function(el){
el.classList.toggle('is-active',el.getAttribute('data-filter')===state.filter);
});
QA('[data-pview]').forEach(function(el){
el.classList.toggle('is-active',el.getAttribute('data-pview')===state.sview);
});
var grid=$('article-list'),rows=$('pub-rows');
if(state.sview==='list'){
rows.hidden=false;grid.hidden=true;grid.innerHTML='';
rows.innerHTML=items.map(pubRow).join('');
}else{
rows.hidden=true;grid.hidden=false;
grid.innerHTML=items.map(articleCard).join('');
mountCovers();
batchInit();  // W8：给新渲染的卡片注入批量复选框（同段定义，幂等）
}
var empty=$('queue-empty');
empty.hidden=items.length>0;
if(!items.length){
var rootEmpty=!state.articles.length;
$('queue-empty-title').textContent=rootEmpty?'暂无文章':'没有符合条件的文章';
$('queue-empty-text').textContent=rootEmpty?EMPTY_TEXT:'当前筛选条件下没有文章，换个筛选试试。';
var act=$('queue-empty-action');
act.textContent=rootEmpty?'刷新队列':'查看全部';
act.setAttribute('data-empty-mode',rootEmpty?'refresh':'reset');
}
paintQSel();
}
// 路由入口（原 renderRoute publish 分支整体迁入——A 类专项：分支归视图）
VAPI.publish={enter:async function(route){
var qf=route.params.get('filter');
if(qf&&['all','draft','pending','reviewed','published','fail'].indexOf(qf)>=0)state.filter=qf;
var pv=route.params.get('view');
if(pv==='grid'||pv==='list')state.sview=pv;
await Promise.all([loadArticles(),loadPlatforms()]);
renderPublish();
},repaint:renderPublish};
function bindPublish(){
// W8 批量操作绑定（2026-11-24）
['batch-check','batch-pack','batch-clear'].forEach(function(id){
var b=$(id);if(!b)return;
b.addEventListener('click',function(){
if(id==='batch-check')batchRun('check');
else if(id==='batch-pack')batchRun('pack');
else{state.batch=new Set();batchSync();$('batch-result').hidden=true;}
});});
$('queue-filters').addEventListener('click',function(event){
var chip=event.target.closest('[data-filter]');
if(!chip) return;
setFilter(chip.getAttribute('data-filter'));
});
$('queue-empty-action').addEventListener('click',function(){
if(this.getAttribute('data-empty-mode')==='reset') setFilter('all');
else onRefresh();
});
var dragDepth=0;
function showDrop(on){ $('drop-overlay').hidden=!on;}
var queueView=$('view-publish');
queueView.addEventListener('dragenter',function(e){
if(!dropHasFiles(e)) return;
e.preventDefault();dragDepth++;showDrop(true);
});
queueView.addEventListener('dragover',function(e){
if(!dropHasFiles(e)) return;
e.preventDefault();
});
queueView.addEventListener('dragleave',function(e){
if(!dropHasFiles(e)) return;
dragDepth=Math.max(0,dragDepth-1);
if(!dragDepth) showDrop(false);
});
queueView.addEventListener('drop',function(e){
dragDepth=0;showDrop(false);
if(!e.dataTransfer||!e.dataTransfer.files||!e.dataTransfer.files.length) return;
e.preventDefault();
var files=[].slice.call(e.dataTransfer.files).filter(function(f){
return /\.(md|markdown)$/i.test(f.name);
});
if(!files.length){ toast('仅支持拖入 .md 文件（Markdown）',ER);return;}
handleDropFiles(files);
});
$('fetch-btn').addEventListener('click',function(e){handleFetch(e.target);});
// N-2 文章反哺接线（2026-11-21）：文章卡/行内 [→ 素材库] 按钮（button 在 <a>
// 内，preventDefault 断锚点导航）；fb 弹窗三路径切换/提交/关闭走 #viewer 委托
// （id 前缀 fb- 独占——viewJob/clipCard 等既有 viewer 用法零干扰）
$('view-publish').addEventListener('click',function(e){
// V2（2026-11-26 视觉编辑审查批）：文章卡「🎨 封面」→ 深链 #design?article=xxx
var dvb=e.target.closest('[data-dvart]');
if(dvb){e.preventDefault();e.stopPropagation();location.hash='#design?article='+encodeURIComponent(dvb.getAttribute('data-dvart'));return;}
var b=e.target.closest('[data-fb]');
if(b){e.preventDefault();fbOpen(b.getAttribute('data-fb'));return;}
// R3-2：FAIL 徽章直链检查 Tab（span role=link，避开卡片 <a> 内嵌锚的 DOM 折叠）
var f=e.target.closest('[data-checks]');
if(f){e.preventDefault();e.stopPropagation();var h=f.getAttribute('href');if(h)location.hash=h.slice(1);}
});
$('view-publish').addEventListener('keydown',function(e){
if(e.key!=='Enter'&&e.key!==' ')return;
var f=e.target.closest&&e.target.closest('[data-checks]');
if(f){e.preventDefault();e.stopPropagation();var h=f.getAttribute('href');if(h)location.hash=h.slice(1);}
});
$('viewer').addEventListener('click',function(e){
var m=e.target.closest('[data-fbm]');
if(m){FB.mode=m.getAttribute('data-fbm');QA('#viewer [data-fbm]').forEach(function(c){c.classList.toggle('is-active',c===m);});fbForm();return;}
var g=e.target.closest('#fb-go');
if(g){fbGo(g);return;}
if(e.target.closest('#fb-x'))$('viewer').hidden=true;
});
$('view-publish').addEventListener('contextmenu',function(e){
var c=e.target.closest('.article-card,.pub-row');
if(!c)return;
e.preventDefault();
var p=(c.getAttribute('href')||'').match(/path=([^&]+)/);
if(!p)return;
var h='#article?path='+p[1]+'&tab=';
ctxShow(e,'<a class="cp-item" href="'+h+'edit">打开</a><a class="cp-item" href="'+h+'checks">检查</a><a class="cp-item" href="'+h+'actions">创建草稿</a>');
});
// 发布中心（§3.4）：漏斗段点击=筛选深链；网格/列表切换（replaceState）；排期周历未接线降级 toast
$('funnel-band').addEventListener('click',function(e){
var c=e.target.closest('[data-filter]');
if(c)setFilter(c.getAttribute('data-filter'));
});
$('pub-view').addEventListener('click',function(e){
var c=e.target.closest('[data-pview]');
if(!c)return;
state.sview=c.getAttribute('data-pview');
syncPubHash();renderPublish();
});
// P4 排期周历：GET /api/plan（plan_service 只读）→ 三态着色（计划/已交付/已发布）
async function showPlan(btn){
btn.disabled=true;
try{var d=await getJSON('/api/plan');
$('viewer-title').textContent='排期周历（三态）';
$('viewer-body').innerHTML=String(d.text||'').split('\n').map(function(l){return esc(l).replace(/计划:/,'<b class="badge warn">计划</b>:').replace(/已交付:/,'<b class="badge queued">已交付</b>:').replace(/已发布:/,'<b class="badge pass">已发布</b>:');}).join('\n');
$('viewer').hidden=false;
}catch(err){toast('周历读取失败：'+err.message,ER);}
finally{btn.disabled=false;}
}
$('plan-btn').addEventListener('click',function(){showPlan(this);});
// P4 队列键盘导航（↑↓/Enter，§6.1）——原居 core bindCore，对 moveQSel/openQSel
// 的调用属跨视图直呼（A 类专项 2026-11-20 下沉本块；core 剩余分支不消费方向键，
// 此处绑定注册在后仍先于浏览器默认行为，条件与原文逐字一致）
document.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.defaultPrevented)return;
if(!$('cp').hidden||$('view-publish').hidden)return;
if(e.target.closest&&e.target.closest('input,select,textarea,button'))return;
if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();moveQSel(e.key==='ArrowDown'?1:-1);return;}
if(e.key==='Enter'&&qsel>=0){e.preventDefault();openQSel();return;}
});
}
bindPublish();
// 批量操作（W8，2026-11-24）：多选 → batch_check / batch_pack。
// 独立于键盘导航的 qsel（那是单选）；选择态记为 state.batch（Set<path>）。
function batchSync(){var n=state.batch?state.batch.size:0;
var bar=$('batch-bar');if(bar)bar.hidden=!n;
var el=$('batch-n');if(el)el.textContent=String(n);
var list=$('article-list');if(!list)return;
[].forEach.call(list.querySelectorAll('.batch-pick'),function(cb){
cb.checked=!!(state.batch&&state.batch.has(cb.getAttribute('data-bpath')));});}
function batchToggle(path,on){if(!state.batch)state.batch=new Set();
if(on)state.batch.add(path);else state.batch.delete(path);batchSync();}
function batchInit(){
state.batch=state.batch||new Set();
var list=$('article-list');if(!list)return;
[].forEach.call(list.children,function(card){
if(card.querySelector('.batch-pick'))return;
var a=card.matches('a')?card:card.querySelector('a');if(!a)return;
var href=a.getAttribute('href')||'';var m=href.match(/path=([^&]+)/);
if(!m)return;var path=decodeURIComponent(m[1]);
var cb=document.createElement('input');cb.type='checkbox';cb.className='batch-pick';
cb.setAttribute('data-bpath',path);cb.setAttribute('aria-label','选择 '+path);
cb.addEventListener('click',function(e){e.stopPropagation();e.preventDefault();batchToggle(path,this.checked);});
card.insertBefore(cb,card.firstChild);});
batchSync();}
function batchRender(rows,totals,kind){
var el=$('batch-result');if(!el)return;el.hidden=false;
var h='<div class="batch-row head"><span>文章</span><span>失败</span><span>警告</span><span>通过</span><span>'+ (kind==='check'?'首条失败':'产物/错误') +'</span></div>';
rows.forEach(function(r){
var nm=r.path,f=r.fail,w=r.warn,p=r.pass,note=r.first_fail||r.dir||r.error||'';
if(kind==='pack'){f='—';w='—';p=(r.dir?'成功':'—');}
h+='<div class="batch-row"><span title="'+esc(nm)+'">'+esc(nm)+'</span>'
+'<span class="'+(f>0||f===-1?'bf':'')+'">'+esc(String(f))+'</span>'
+'<span class="bw">'+esc(String(w))+'</span>'
+'<span class="bp">'+esc(String(p))+'</span>'
+'<span class="be" title="'+esc(String(note))+'">'+esc(String(note).slice(0,80))+'</span></div>';});
h+='<div class="batch-row head"><span>共 '+totals.n+' 篇</span><span>失败 '+ (totals.fail||0) +'</span><span></span><span>净 '+ (totals.clean||totals.ok||0) +'</span><span>错误 '+ (totals.error||0) +'</span></div>';
el.innerHTML=h;}
async function batchRun(kind){
if(!state.batch||!state.batch.size)return toast('先勾选文章',WN);
var paths=[].slice.call(state.batch);
try{
var d;
if(kind==='check'){
d=await postJSON('/api/action/batch_check',{confirm:true,paths:paths});
batchRender(d.rows||[],d.totals||{},'check');
toast('批量检查完成:'+d.totals.n+' 篇,失败 '+d.totals.fail,d.totals.fail?WN:OK);
}else{
var pl=await askConfirm({title:'批量打包',body:'选择平台,逐篇生成物料包(不发公众号)',options:['xhs','zhihu','douyin','channels','juejin','bilibili']});
if(pl===false||pl==null)return;
d=await postJSON('/api/action/batch_pack',{confirm:true,paths:paths,platform:(typeof pl==='string'?pl:'xhs')});
batchRender(d.rows||[],d.totals||{},'pack');
toast('批量打包完成:成功 '+d.totals.ok+',失败 '+d.totals.error,d.totals.error?WN:OK);
}}catch(err){toast('批量操作失败:'+err.message,ER);}}
// @endview
// @view:insight
function pendingCount(){
return state.articles.filter(function(a){var c=a.checks||{},f=a.flags||{};return (c.fail||0)===0&&(c.warn||0)===0&&articleStatus(a)==='draft'&&!f.published;}).length;}
// dkey/loadRadar 真身已迁 core 段共享块（消费点含 @view:sources 源表「今日新增」
// 与 core 路由装载——台账 A-3；A 类专项 2026-11-20）
function renderTrend(){
var R=state.irange===90?89:29;
var days=[],i,d=new Date(),max=1,seen={},evs=[];
for(i=R;i>=0;i--)days.push({k:dkey(new Date(d.getTime()-i*864e5)),n:0,p:0,g:0});
if($('trend-title')){$('trend-title').textContent='发布趋势（近 '+state.irange+' 天）';$('trend-from').textContent=state.irange+' 天前';}
var bp=(state.stats&&state.stats.by_platform)||{};
Object.keys(bp).forEach(function(c){((bp[c]||{}).recent||[]).forEach(function(r){
if(!r||!r.ts)return;
var k=r.ts+'|'+c+'|'+r.action+'|'+(r.title||r.article||'');
if(seen[k])return;seen[k]=1;evs.push(r);});});
evs.forEach(function(r){var k=String(r.ts).slice(0,10);
for(var j2=0;j2<days.length;j2++)if(days[j2].k===k){days[j2].n++;if(r.action==='publish')days[j2].p++;else days[j2].g++;break;}});
days.forEach(function(x){if(x.n>max)max=x.n;});
$('trend-chart').innerHTML=days.map(function(x){
return '<i'+(x.n?' class="on"':'')+' style="height:'+(x.n?Math.max(8,Math.round(x.n/max*100)):4)+'%" title="'+x.k+' · '+(x.n?x.n+' 条（发表 '+x.p+' · 草稿 '+x.g+'）':'无记录')+'"></i>';}).join('');}
// FEAT-3 数据回流：阅读/在看/分享趋势（SVG 自绘，按周/月聚合）。数据来自
// stats.recent 每篇的 stats 子对象（发表后自动回填 / 健康卡「回采」），零新端点。
function statsBuckets(mode){
var rows=(state.stats&&state.stats.recent)||[],m={},order=[];
rows.forEach(function(r){
if(!r||r.action!=='publish'||!r.ts)return;
var d=String(r.ts).slice(0,10),k;
if(mode==='month')k=d.slice(0,7);
else{var dt=new Date(d+'T00:00:00'),wd=(dt.getDay()+6)%7;dt.setDate(dt.getDate()-wd);k=dkey(dt);}
var s=r.stats||{},rd=+(s.reads!=null?s.reads:r.reads)||0,zk=+s.zaikan||0,sh=+(s.shares!=null?s.shares:r.shares)||0;
if(!m[k]){m[k]={reads:0,zaikan:0,shares:0};order.push(k);}
m[k].reads+=rd;m[k].zaikan+=zk;m[k].shares+=sh;});
order.sort();return order.map(function(k){return{k:k,reads:m[k].reads,zaikan:m[k].zaikan,shares:m[k].shares};});}
function renderStatsTrend(){
var el=$('stats-trend');if(!el)return;
var mode=state.srange==='month'?'month':'week';
QA('[data-srange]').forEach(function(e){e.classList.toggle('is-active',e.getAttribute('data-srange')===mode);});
var b=statsBuckets(mode).slice(-8),n=b.length,note=$('stats-trend-note');
if(!n){el.innerHTML='<svg viewBox="0 0 300 150" role="img" aria-label="阅读在看分享趋势"><text class="st-empty" x="150" y="75" text-anchor="middle">发表并回填数据后，此处显示趋势</text></svg>';
if(note)note.textContent='暂无回填数据（发表后自动回采，或点健康卡「回采」）';return;}
var W=300,H=150,PL=32,PR=8,PT=10,PB=24,max=1;
b.forEach(function(x){max=Math.max(max,x.reads,x.zaikan,x.shares);});
function SX(i){return PL+(n===1?0.5:i/(n-1))*(W-PL-PR);}
function SY(v){return PT+(1-v/max)*(H-PT-PB);}
function line(key){return b.map(function(x,i){return(i?'L':'M')+SX(i).toFixed(1)+' '+SY(x[key]).toFixed(1);}).join(' ');}
function dots(key,cls){return b.map(function(x,i){return'<circle class="st-dot '+cls+'" cx="'+SX(i).toFixed(1)+'" cy="'+SY(x[key]).toFixed(1)+'" r="2.5"><title>'+esc(x.k)+' · '+x[key]+'</title></circle>';}).join('');}
var grids=[0,0.5,1].map(function(f){var y=SY(max*f);return'<line class="st-grid" x1="'+PL+'" y1="'+y+'" x2="'+(W-PR)+'" y2="'+y+'"></line><text class="st-axis" x="'+(PL-4)+'" y="'+(y+3)+'" text-anchor="end">'+Math.round(max*f)+'</text>';}).join('');
var labels=b.map(function(x,i){return'<text class="st-axis" x="'+SX(i).toFixed(1)+'" y="'+(H-6)+'" text-anchor="middle">'+esc(x.k.slice(5))+'</text>';}).join('');
el.innerHTML='<svg viewBox="0 0 '+W+' '+H+'" role="img" aria-label="阅读在看分享趋势">'+grids+
'<path class="st-line st-reads" d="'+line('reads')+'"></path><path class="st-line st-zaikan" d="'+line('zaikan')+'"></path><path class="st-line st-shares" d="'+line('shares')+'"></path>'+
dots('reads','st-reads')+dots('zaikan','st-zaikan')+dots('shares','st-shares')+labels+'</svg>'+
'<div class="st-legend"><span><i class="st-reads"></i>阅读</span><span><i class="st-zaikan"></i>在看</span><span><i class="st-shares"></i>分享</span></div>';
if(note)note.textContent=(mode==='month'?'按月':'按周')+'聚合 · 最近 '+n+' 个'+(mode==='month'?'月':'周')+' · 阅读 '+b.reduce(function(s,x){return s+x.reads;},0)+' / 在看 '+b.reduce(function(s,x){return s+x.zaikan;},0)+' / 分享 '+b.reduce(function(s,x){return s+x.shares;},0);}
var PNN={mp:'公众号',kuaishou:'快手'};
function renderPlatformBars(){
var bp=(state.stats&&state.stats.by_platform)||{};
var rows=state.platforms.map(function(p){var g=bp[p.code]||{};return{name:p.name||PN[p.code]||PNN[p.code]||p.code,pub:g.publishes||0,dft:g.drafts||0};});
if(!rows.length){$('platform-bars').innerHTML=state.platFail?loadFailHTML('平台列表',state.platFail,'insReloadData'):'<p class="action-hint">平台列表为空</p>';return;}
var max=1;rows.forEach(function(r){if(r.pub>max)max=r.pub;});
$('platform-bars').innerHTML=rows.map(function(r){
return '<div class="pbar"><span class="pbar-name">'+esc(r.name)+'</span><span class="pbar-track"><span class="pbar-fill" style="width:'+Math.round(r.pub/max*100)+'%"></span></span><span class="pbar-n">'+r.pub+' 篇'+(r.dft?' · 草稿 '+r.dft:'')+'</span></div>';}).join('');}
function hcard(ok,m,l,d,f){
return '<div class="hcard '+(ok?'ok':'warn')+'" data-health="'+m+'">'+(typeof mdpubIcon==='function'?mdpubIcon(ok?'check':'warning'):'')+'<div><b>'+l+'</b>'+(d?' <span class="muted">'+esc(d)+Z:'')+(ok||!f?'':'<code class="fix-cmd">$ '+f+'</code>')+D+D;}
async function renderHealth(){
var g=$('health-grid'),h;
try{h=await getJSON('/api/health');}catch(err){h=null;}
if(!h){g.className='hcards';g.innerHTML=hcard(false,'health','环境健康','健康信息不可用','');return;}
var c=h.credentials||{},a=h.ai||{},im=h.imagehost||{},ck=h.cookies||{},j=h.jobs||{},s='';
s+=hcard(c.configured,'credentials','凭证',(c.accounts||0)+' 账号','musespiral config set …');
s+=hcard(a.configured,'ai','AI',a.model||'','musespiral ai config …');
s+=hcard(im.default,'imagehost','图床',(im.hosts||[]).join('、'),'musespiral imagehost config …');
s+=hcard((j.queued||0)<10,'jobs','任务','排队 '+(j.queued||0)+' / 运行 '+(j.running||0),'');
s+=hcard((h.disk_free_gb||0)>=5,'disk','磁盘',(h.disk_free_gb||'—')+' GB','');
for(var i=0;i<CK.length;i++)s+=hcard(ck[CK[i][0]],'cookies',CK[i][1],'','musespiral upload login …');
s+='<div class="hcard ok" data-health="data"><div><b>数据</b> <button class="btn" type="button" id="sync-stats-btn">回采</button></div></div>';
g.className='hcards';g.innerHTML=s;
var SB=g.querySelector('#sync-stats-btn');
if(SB)SB.onclick=async function(){SB.disabled=true;
try{var d=await postJSON('/api/action/sync_stats',{confirm:true});await queued(d.job_id);await loadStats(true);renderInsight();}
catch(err){toast('回采失败：'+err.message,ER);}finally{SB.disabled=false;}};}
function renderInsight(){
var st=state.stats||{},pub=st.total_publish||0;
// P1-4 洞察零态引导：零发布时瓷砖区换引导卡（一张卡横跨四砖位，.tiles .empty），非零态保持原四砖
// P0-3：统计读取失败时优先显形失败卡——零态引导只在真读到了数据时才出现
if(!pub)$('stat-tiles').innerHTML=state.statsFail?loadFailHTML('统计数据',state.statsFail,'insReloadData'):'<div class="empty"><div class="empty-icon" data-icon="publish">'+I('publish')+'</div><div class="empty-title">发布第一篇后，此处显示漏斗与趋势</div><div class="empty-text">素材与草稿已在积累，发布后四项指标在此生长。</div><a class="btn btn-primary empty-action" href="#publish">去发布中心</a></div>';
else $('stat-tiles').innerHTML=[['已发布',pub],['待审',pendingCount()],['总阅读',st.total_reads||0],['平台数',state.platforms.length]].map(function(t){
return '<div class="tile"><div class="tile-value">'+esc(t[1])+D+'<div class="tile-label">'+esc(t[0])+'</div></div>';}).join('');
QA('[data-irange]').forEach(function(el){el.classList.toggle('is-active',+el.getAttribute('data-irange')===state.irange);});
renderIdeaFunnel();renderTrend();renderStatsTrend();renderWriting();renderPlatformBars();renderContrib();renderScoreDist();renderAiUsage();renderComposeAct();renderRadar();
}
// P0-3：统计/平台读取失败的重试入口（重载后整面重绘——两卡的 data-loadretry 目标）
function insReloadData(){return Promise.all([loadStats(true),loadPlatforms(true)]).then(renderInsight);}
// 入口 C §五 选题雷达（纯只读 GET /api/topic_radar）。零落库零 POST——刷新/立即生成只弹
// CLI 引导 toast；kind 徽三色 radar=viz-1 青黛/kb=viz-5 石板/star=jade；AI 角度行青黛左边线
var RK={radar:'var(--viz-1)',kb:'var(--viz-5)',star:'var(--jade)'};
function rr(c){var r=c.refs,s=+c.score||0,q=c.reasons||[],e=c.excluded,
t='<span data-t>'+esc(c.title)+'</span>',o;
if(r.material_id)t='<a data-t href="#material?m='+encodeURIComponent(r.material_id)+'">'+esc(c.title)+'</a>';
else if(r.url)t='<a data-t href="'+esc(r.url)+'" target="_blank" rel="noopener noreferrer">'+esc(c.title)+'</a>';
o='<div class="radar-row"><span class="badge" style="color:'+(RK[c.kind]||'var(--ink-2)')+'">'+esc(c.kind)+Z+t+
'<span class="dc-bar '+(s>79?'hi':s>59?'mid':'lo')+'"><i style="width:'+Math.min(s,100)+'%"></i>'+Z+'<span>'+esc(q[0])+Z;
if(q[1])o+='<details><summary>+'+(q.length-1)+'</summary>'+esc(q.slice(1).join('；'))+'</details>';
if(r.path)o+='<code>'+esc(r.path)+'</code>';
return o+(e?'<span>≈'+Math.round(e.similarity*100)/100+' '+esc(e.matched_title)+Z:'')+(c.ai_angle?'<em>AI 角度：'+esc(c.ai_angle)+'</em>':'')+D}
function renderRadar(){var sn=state.radar,b=$('radar-body'),d=[],k=[],x=[];
if(!sn)return b.innerHTML='<div class="empty"><div class="empty-title">尚无选题快照</div><div class="empty-text">周一 08:20 自动生成；或运行 musespiral topic-radar 立即生成。</div><button class="btn empty-action" type="button" id="radar-gen">立即生成</button></div>';
d=sn.inputs.down_sources||[];
sn.candidates.forEach(function(c){(c.excluded?x:k).push(c)});
b.innerHTML='<p class="action-hint">'+(d.length?'<span class="act-dot" style="background:var(--amber)"></span><span style="color:var(--amber)">外部腿缺失（'+esc(d.join('、'))+'）</span> · ':'')+
esc(sn.generated_at.replace('T',' '))+' · AI 增强 '+sn.ai_enhanced_n+(k.length>8?' · 前 8 / '+k.length+' 候选（全量见 CLI）':'')+'</p>'+
k.slice(0,8).map(rr).join('')+(x.length?'<details id="radar-ex"><summary class="action-hint">已写过排除 '+x.length+' 项（相似度 ≥0.6，点开回看）</summary>'+x.map(rr).join('')+'</details>':'')}
// 创意漏斗（重构设计 §3.5）：mats 的 triage/drafted + articles 状态机——载荷前端已有，此处开读；段可点深链
function renderIdeaFunnel(){
var mats=state.mats||[],arts=state.articles||[],starred=0,drafted=0;
mats.forEach(function(m){var t=m.triage||{};if(t.starred)starred++;if(m.drafted)drafted++;});
var published=arts.filter(function(a){return (a.flags||{}).published;}).length;
	var segs=[
	['采集',mats.length,'#material','var(--viz-1,#2c5f8a)','入库素材总数'],
	['收藏',starred,'#material?tab=starred','var(--viz-4,#9c5700)','素材行首星标数'],
	['骨架',drafted,'#material','var(--viz-5,#5d6d7e)','素材已生成骨架数'],
	['成稿',arts.length,'#publish?filter=draft','var(--viz-2,#c0392b)','草稿文章数（含manual新建，可不经骨架）'],
	['发布',published,'#publish?filter=published','var(--viz-3,#1a7038)','已发布文章数']];
	$('idea-funnel').innerHTML=segs.map(function(s,i){
	var rate=i&&segs[i-1][1]?Math.round(s[1]/segs[i-1][1]*100)+'%':'—';
	var jump=(i&&s[1]>segs[i-1][1])?'（本阶段 > 上一阶段：来源不限于上一阶段）':'';
	var tip='「'+s[0]+'」'+s[1]+' · '+s[4]+jump+' · '+((i&&segs[i-1][1])?'较上一阶段 '+rate:'起点')+' · 点击深链 '+s[2];
	return '<a class="fb-seg" href="'+s[2]+'" title="'+esc(tip)+'" style="flex:'+(s[1]||1)+'">' +
'<span class="fb-n" style="color:'+s[3]+'">'+s[1]+'</span><span class="fb-t">'+s[0]+(i?' <span class="fb-rate">←'+rate+'</span>':'')+'</span></a>';
}).join('<span class="fb-arrow" aria-hidden="true">›</span>');
}
// 源贡献（§3.5）：mats 按 origin.source_id 聚合（素材量/收藏），点击行→源中枢
function renderContrib(){
var mats=state.mats||[],g={},order=[];
mats.forEach(function(m){var k=(m.origin||{}).source_id||'—';if(!g[k]){g[k]={n:0,star:0};order.push(k);}g[k].n++;if((m.triage||{}).starred)g[k].star++;});
if(!order.length){$('contrib-bars').innerHTML='<p class="action-hint">暂无素材（采集后此处见源贡献）</p>';return;}
var names={};matSrcs().forEach(function(s){names[s.id]=s.label||s.id;});
order.sort(function(a,b){return g[b].n-g[a].n;});
var top=order.slice(0,8),max=g[top[0]].n||1;
$('contrib-bars').innerHTML=top.map(function(k){
return '<a class="contrib-row" href="#sources?src='+encodeURIComponent(k)+'" title="查看源详情"><span class="pbar-name">'+esc(names[k]||k)+'</span><span class="pbar-track"><span class="pbar-fill" style="width:'+Math.round(g[k].n/max*100)+'%"></span></span><span class="pbar-n">'+g[k].n+' 条 · 收藏 '+g[k].star+'</span></a>';
}).join('');
}
// 评分分布（§3.5）：四桶 mini 直方（<60/60-79/≥80/无分）
function renderScoreDist(){
var b=[0,0,0,0],mats=state.mats||[];
mats.forEach(function(m){var s=m.score;if(s==null)b[3]++;else if(s>=80)b[2]++;else if(s>=60)b[1]++;else b[0]++;});
var max=Math.max.apply(null,b.concat(1)),lb=['<60','60-79','≥80','无分'];
$('score-dist').innerHTML=b.map(function(n,i){
return '<div class="sd-col"><span class="sd-bar" style="height:'+Math.round(n/max*100)+'%"></span><span class="sd-n">'+n+'</span><span class="sd-l">'+lb[i]+'</span></div>';
}).join('');
$('score-dist-note').textContent='评分素材 '+mats.length+' 条（radar_signal 整分 / kb text 四维现算；其余类型无分沉底）';
}
// AI 用量（§3.5）：任务中心 job 历史按 kind 分类计数（新在前 50 条口径）
function renderAiUsage(){
var AJ={compose_generate:'创作再生成',annotate_rewrite:'批注改写',adapt:'变体生成',batch_adapt:'批量变体',fetch:'URL 抓取',ingest:'源刷新',sync_stats:'数据回采',pack:'物料包',publish:'创建草稿'};
var c={};(state.jobs||[]).forEach(function(j){if(!j)return;c[j.kind]=(c[j.kind]||0)+1;});
var ks=Object.keys(AJ).filter(function(k){return c[k];});
$('ai-usage').innerHTML=ks.length?ks.map(function(k){
return '<div class="au-row"><span class="au-k">'+AJ[k]+'</span><span class="au-n">'+c[k]+' 次</span></div>';
}).join(''):'<p class="action-hint">暂无任务历史</p>';
}
// 创作节奏（§3.5）：compose_generate job 的 30 天活动点阵
function renderComposeAct(){
var days=[],d=new Date(),i,seen={};
for(i=29;i>=0;i--)days.push(dkey(new Date(d.getTime()-i*864e5)));
days.forEach(function(k){seen[k]=0;});
var total=0;(state.jobs||[]).forEach(function(j){
if(!j||j.kind!=='compose_generate')return;
var k=String(j.created||'').slice(0,10);
if(seen[k]!=null){seen[k]++;total++;}});
$('compose-act').innerHTML=days.map(function(k){
return '<i class="act-dot'+(seen[k]?' on':'')+'" title="'+k+(seen[k]?' · '+seen[k]+' 次再生成':' · 无')+'"></i>';}).join('');
$('compose-act-note').textContent='近 30 天再生成 '+total+' 次 · 会话 '+(state.cs||[]).length+' 个';
}
// FEAT-P1B 写作节奏（写作统计仪表盘）：近 30 天每日字数增量柱状图（SVG 自绘，
// 沿 renderStatsTrend 模式）+ 连续天数徽章 + 周目标进度条。数据源=/api/writing_stats
// （rounds 历史按日增量，pure-read）；空数据/无 session → 引导文案，不报错。
function writingBars(daily){
var W=300,H=100,PL=34,PR=6,PT=8,PB=18,n=daily.length,bw,ma=1,i;
if(!n)return '';
for(i=0;i<n;i++)if(daily[i].chars_added>ma)ma=daily[i].chars_added;
bw=Math.max(1,(W-PL-PR)/n-1);
function y(v){return PT+(1-v/ma)*(H-PT-PB);}
var grid=[0,.5,1].map(function(f){var yy=y(ma*f).toFixed(1);return '<line class="wr-grid" x1="'+PL+'" y1="'+yy+'" x2="'+(W-PR)+'" y2="'+yy+'"></line><text class="wr-axis" x="'+(PL-4)+'" y="'+yy+'" text-anchor="end">'+Math.round(ma*f)+'</text>';}).join('');
var bars=daily.map(function(x,k){
var h=x.chars_added?Math.max(2,Math.round(x.chars_added/ma*(H-PT-PB))):0,xx=(PL+k*(bw+1)).toFixed(1);
return '<rect class="wr-bar'+(h?' on':'')+'" x="'+xx+'" y="'+(H-PB-h).toFixed(1)+'" width="'+bw.toFixed(1)+'" height="'+Math.max(h,1)+'" rx="1"><title>'+esc(x.date)+' · '+x.chars_added+' 字'+(x.sessions?' · '+x.sessions+' 个会话':'')+'</title></rect>';}).join('');
var labs=daily.map(function(x,k){return k%5?'':'<text class="wr-axis" x="'+(PL+k*(bw+1)+bw/2).toFixed(1)+'" y="'+(H-4)+'" text-anchor="middle">'+esc(x.date.slice(5))+'</text>';}).join('');
return '<svg viewBox="0 0 '+W+' '+H+'" role="img" aria-label="近 30 天每日字数增量">'+grid+bars+labs+'</svg>';
}
function renderWriting(){
var w=state.writing,c=$('writing-chart'),g=$('writing-goal'),b=$('writing-streak'),n=$('writing-note');
if(!c)return;
var daily=(w&&w.daily)||[],st=(w&&w.streak)||{},wk=(w&&w.weekly)||{},cur=st.current||0,i,sum=0,act=0,wrote=wk.written||0,tgt=wk.target||0,pct=wk.pct||0;
if(!w||w.empty||!daily.length){
c.innerHTML='<div class="empty wr-empty"><div class="empty-title">还没有写作记录</div><div class="empty-text">在创作工坊生成第一轮草稿后，这里会按天累计你的字数节奏。</div><a class="btn btn-primary empty-action" href="#compose">去创作工坊</a></div>';
if(g)g.innerHTML='';if(b){b.textContent='';b.className='streak-badge';}if(n)n.textContent='近 30 天暂无字数增量（无会话/无轮次历史）';
return;
}
c.innerHTML=writingBars(daily);
if(b){b.textContent=cur?('🔥 '+cur+' 天连续'):('最长 '+(st.longest||0)+' 天');b.className='streak-badge'+(cur>=3?' hot':'');}
if(g)g.innerHTML='<div class="wr-goal-row"><span class="wr-goal-lab">本周目标</span><span class="pbar-track"><span class="pbar-fill" style="width:'+(tgt>0?Math.min(100,pct):0)+'%"></span></span><span class="wr-goal-n">'+wrote+' / '+tgt+' 字'+(pct>=100?' ✓':'')+'</span></div>';
for(i=0;i<daily.length;i++){sum+=daily[i].chars_added;if(daily[i].chars_added>0)act++;}
if(n)n.textContent='近 30 天共 '+sum+' 字 · 活跃 '+act+' 天 · 历史最长连续 '+(st.longest||0)+' 天';
}
// 路由入口（原 renderRoute insight 分支整体迁入——A 类专项：分支归视图）
VAPI.insight={enter:async function(route){
var rg=route.params.get('range');
if(rg==='30'||rg==='90')state.irange=+rg;
await Promise.all([loadStats(),loadPlatforms(),loadArticles(),loadMaterials(),loadCompose(true),refreshJobs(),renderHealth(),loadRadar(),loadWriting(true)]);
renderInsight();
mountAttribution();
},repaint:renderInsight};
function mountAttribution(){
var host=$('attribution-host');if(!host)return;
if(host._ah&&host._ah.destroy){host._ah.destroy();host._ah=null;}
var v=window.__msDist&&window.__msDist.views;
if(!v||!v.loadD1Panels){window.addEventListener('ms:dist-ready',mountAttribution,{once:true});return;}
var ticket=(host._at=(host._at||0)+1);
v.loadD1Panels().then(function(p){return p.loadAttributionPanel();}).then(function(mod){if(ticket!==host._at||!host.isConnected)return;host._ah=mod.mountAttributionPanel(host,{days:state.irange||90});}).catch(function(err){toast('归因面板装载失败：'+(err&&err.message||'未知错误'),ER);});
}
function bindInsight(){
// 洞察（§3.5）：range 30/90 replaceState + 趋势重绘
$('insight-range').addEventListener('click',function(e){
var c=e.target.closest('[data-irange]');
if(!c)return;
state.irange=+c.getAttribute('data-irange');
history.replaceState(null,'','#insight'+(state.irange!==30?'?range='+state.irange:''));
renderInsight();
mountAttribution();
});
// FEAT-3：数据趋势周/月粒度切换（只重绘 SVG，零请求）
var SR=$('stats-range');
if(SR)SR.addEventListener('click',function(e){
var c=e.target.closest('[data-srange]');
if(!c)return;
state.srange=c.getAttribute('data-srange');
renderStatsTrend();
});
// [重新生成]/[立即生成] 只弹 CLI 引导 toast（零新端点，不发 POST）
function radarHint(){toast('请运行 musespiral topic-radar --refresh，或等周一 08:20 自动生成',OK);}
$('radar-refresh').addEventListener('click',radarHint);
if($('radar-feedback-btn'))$('radar-feedback-btn').addEventListener('click',function(){
var p=$('radar-feedback-panel'),d=window.__msDist;
if(!p||!d||!d.loadFeedbackPanel)return toast('反馈导入模块尚未就绪',ER);
p.hidden=!p.hidden;
if(!p.hidden)d.loadFeedbackPanel().then(function(m){m.mountFeedbackPanel(p,{onImported:function(){loadRadar(true).then(renderRadar);}});}).catch(function(e){toast('加载失败：'+e.message,ER);});
});
// 空态 [立即生成] 走 #radar-body 委托（body 是静态节点，innerHTML 重绘不丢监听）
$('radar-body').addEventListener('click',function(e){if(e.target.closest('#radar-gen'))radarHint();});
}
bindInsight();
// @endview
// @view:article
function editConfirm(o){return askConfirm(o);}
// FEAT-5 暗色补全：live 预览 iframe 色板拆基座+深色覆写两段。iframe 是 srcdoc 孤岛
// ——不继承父文档 data-theme，prefers-color-scheme 媒体查询也只反映系统态而非
// 「显式选了深色」；renderLive 时按 themeDark() 取当前生效态拼装，切主题由
// applyTheme 的同步钩子重注（ui.js core）。
var LIVE_CSS='body{margin:0;padding:24px 20px;font:15px/1.85 -apple-system,"PingFang SC",sans-serif;color:#1a1a1a;word-break:break-word}h1,h2,h3{line-height:1.35;margin:1.2em 0 .5em}h1{font-size:22px}h2{font-size:19px}h3{font-size:17px}img{max-width:100%}a{color:#c0392b}pre{background:#f4f4f2;padding:10px;border-radius:6px;overflow:auto;font:13px/1.6 Menlo,monospace}code{background:#f4f4f2;padding:1px 5px}blockquote{margin:1em 0;padding:2px 14px;border-left:3px solid #c0392b;color:#555}';
var LIVE_CSS_DARK='body{background:#211f1e;color:#e6e2dc}a{color:#e8604f}pre,code{background:#262423}blockquote{border-left-color:#e8604f;color:#a09a92}';
// hlSeg/renderHl/hideBubble 真身已迁 core 段共享块（EA/HL/AB 皆 core 顶部抓取的
// 编辑器全局；hideBubble 消费点含 core Esc 链——A 类专项 2026-11-20）
var liveTimer=null,sLock=false,bubbleTimer=null,sEcho={p:-1,e:-1};
function renderLive(){LF.srcdoc='<!DOCTYPE html><meta charset="utf-8"><style>'+LIVE_CSS+(themeDark()?LIVE_CSS_DARK:'')+'</style>'+mdToHtml(EA.value,dirOf(state.detailPath));}
function scheduleLive(){if(liveTimer)clearTimeout(liveTimer);liveTimer=setTimeout(renderLive,300);}
// 块级映射同步滚动（沉淀·模式 6/doocs useScrollSync 移植）：mdBlocks 与 mdToHtml 同一
// 分割规则→块数对齐，scrollTop→块索引+块内比例双向映射；双层防回环：sLock 一帧标志 +
// sEcho 程序赋值目标，回声 scroll 与目标差 <2px 吞掉（Chrome/Fx scroll 事件推迟到下一帧）。
var EDLH=20,EDPT=12,PVS='p,h1,h2,h3,h4,pre,blockquote,ul,figure';
function mdBlocks(md){
var ls=String(md).replace(/\r/g,'').split('\n'),o=[],ps=-1,as=-1,i=0;
function cp(end){if(ps>=0)o.push([ps,end]);ps=-1;}
while(i<ls.length){var L=ls[i];
if(BANCHOR.test(L)){if(as<0&&ps<0)as=i;i++;continue;}
// B3 :::video 容器=单块（mdToHtml 同规则产 <figure>；块数对齐是滚动同步的前提）
if(MVID_OPEN.test(L)){cp(i);var va=as>=0?as:i,j=i+1;while(j<ls.length&&!/^:::[ \t]*$/.test(ls[j]))j++;o.push([va,Math.min(j+1,ls.length)]);as=-1;i=Math.min(j+1,ls.length);continue;}
if(/^```/.test(L)){cp(i);var a=as>=0?as:i,j=i+1;while(j<ls.length&&!/^```/.test(ls[j]))j++;o.push([a,Math.min(j+1,ls.length)]);as=-1;i=Math.min(j+1,ls.length);continue;}
if(/^(#{1,4})\s+/.test(L)){cp(i);o.push([as>=0?as:i,i+1]);as=-1;i++;continue;}
if(/^>\s?/.test(L)){cp(i);var q=as>=0?as:i;while(i<ls.length&&/^>\s?/.test(ls[i]))i++;o.push([q,i]);as=-1;continue;}
if(/^\s*(?:[-*]|\d+\.)\s+/.test(L)){cp(i);var u=as>=0?as:i;while(i<ls.length&&/^\s*(?:[-*]|\d+\.)\s+/.test(ls[i]))i++;o.push([u,i]);as=-1;continue;}
if(!L.trim()){cp(i);i++;continue;}
if(ps<0)ps=as>=0?as:i;as=-1;i++;}
cp(ls.length);return o;}
function syncPreview(){
try{
var d=LF.contentDocument;if(!d||!d.body)return;
var bs=mdBlocks(EA.value),els=d.querySelectorAll(PVS);
if(!bs.length||!els.length)return;
var lf=Math.max(0,(EA.scrollTop-EDPT)/EDLH),bi=bs.length-1,fr=0,i,sp,n;
for(i=0;i<bs.length;i++){sp=bs[i];n=sp[1]-sp[0];if(lf<sp[1]||i===bs.length-1){bi=i;fr=n?Math.min(1,Math.max(0,(lf-sp[0])/n)):0;break;}}
var el=els[Math.min(bi,els.length-1)],b=d.documentElement;
sLock=true;var t=Math.max(0,el.offsetTop+fr*Math.max(0,el.offsetHeight-6));b.scrollTop=t;sEcho.p=t;setTimeout(function(){sLock=false;},0);
}catch(err){}}
LF.onload=function(){
var d=LF.contentDocument;if(!d)return;
d.addEventListener('scroll',function(){
if(sLock)return;
var b=d.documentElement;
if(sEcho.p>=0){var sw=Math.abs(b.scrollTop-sEcho.p)<2;sEcho.p=-1;if(sw)return;}
var bs=mdBlocks(EA.value),els=d.querySelectorAll(PVS);
if(!bs.length||!els.length)return;
var y=b.scrollTop,bi=els.length-1,fr=0,i,el,h;
for(i=0;i<els.length;i++){el=els[i];h=el.offsetHeight;if(y<el.offsetTop+h||i===els.length-1){bi=i;fr=h?Math.min(1,Math.max(0,(y-el.offsetTop)/h)):0;break;}}
var sp=bs[Math.min(bi,bs.length-1)],n=sp[1]-sp[0];
sLock=true;var t=Math.max(0,(sp[0]+(n?fr*n:0))*EDLH+EDPT);EA.scrollTop=t;sEcho.e=t;setTimeout(function(){sLock=false;},0);
});
};
// 状态四态元数据对象（建议3/沉淀·模式 17，深审 H2 清偿）：UI 只消费元数据；纸墨色义
// 映射复用既有 badge 类——saved=青竹(done)/saving=琥珀(warn)/dirty=墨灰(queued)/failed=暗朱(fail)。
var ST4={saved:{c:'done',t:'已保存'},saving:{c:'warn',t:'保存中…'},dirty:{c:'queued',t:'有未保存修改'},failed:{c:'fail',t:'保存失败'}};
function setSaveSt(st,why){
state.saveSt=st;
if(st==='failed')state.saveErr=why||state.saveErr||'未知错误';
var m=ST4[st],el=$('ed-saved');
el.className='badge '+m.c;
el.textContent=(st==='saved'&&state.savedAt)?m.t+' '+state.savedAt:m.t;
el.title=st==='failed'?state.saveErr:(st==='dirty'?'⌘S / Ctrl+S 保存':'');
}
function updateStatusbar(){
$('ed-chars').textContent=EA.value.replace(/\s+/g,'').length;
setSaveSt(state.saveSt);
$('ed-ai').textContent=state.aiModel||'未配置';
}
async function mountEdit(){
var p=state.detailPath;if(!p)return;
if(state.editPath!==p||!state.editLoaded){
try{var b=await getJSON(`/api/article/body?path=${encodeURIComponent(p)}`);
EA.value=b.content||'';state.editPath=p;state.editLoaded=true;state.savedAt='';state.saveSt='saved';state.saveErr='';}
catch(err){toast('载入正文失败：'+err.message,ER);return;}
}
// F1 编辑器（深度评审 §3.1）：首次进编辑 tab 动态装载 assets/editor.js（CM5 本地
// vendor，零外联），此后每次进入交其自同步正文（EA.value 差异→cm.setValue）；
// 装载失败静默回落 textarea 原功能。工具栏/大纲/状态栏扩展全部由 editor.js 自管理。
// B3（2026-11-26）：__mdpubEditor.article=当前文章 root 相对路径——编辑器「插入
// 媒体」POST /api/action/insert_media 需要文章落点（editor.js 自管理、无 state 访问，
// 桥面走全局对象同 cm getter 先例）。
if(window.__mdpubEditor){window.__mdpubEditor.article=p;window.__mdpubEditor.activate(EA);}
else if(!state._edq){state._edq=1;var _es=document.createElement('script');_es.src='assets/editor.js';_es.onload=function(){if(window.__mdpubEditor){window.__mdpubEditor.article=p;window.__mdpubEditor.activate(EA);}};document.head.appendChild(_es);}
if(window.__msDist&&window.__msDist.workbench){window.__msDist.workbench.openArticle(p,EA.value||'');}
if(state.aiModel===null){getJSON('/api/health').then(function(h){state.aiModel=(h&&h.ai&&h.ai.model)||'';updateStatusbar();}).catch(function(){state.aiModel='';updateStatusbar();});}
syncGutter();renderHl();renderLive();updateStatusbar();if(AS.wbOutline)AS.wbOutline();
await loadAnnotations();
}
function syncGutter(){
var n=EA.value.split('\n').length,out='',i;
for(i=1;i<=n;i++)out+=i+'\n';
EG.textContent=out;
AA.disabled=!state.annotations.length;
}
async function loadAnnotations(){
try{state.annotations=(await getJSON(`/api/annotations?path=${encodeURIComponent(state.detailPath)}`)).annotations||[];}
catch(err){state.annotations=[];}
renderAnnotations();syncGutter();
}
function renderAnnotations(){
var a=state.annotations;
$('annot-title').textContent='批注（'+a.length+'）';
$('annot-list').innerHTML=a.length?a.map(function(x){
var range=x.line_start===x.line_end?('第 '+esc(x.line_start)+' 行'):('第 '+esc(x.line_start)+'–'+esc(x.line_end)+' 行');
return '<div class="annot-row"><div class="annot-meta"><b>'+range+'</b><span>'+esc(String(x.created||'').slice(0,16).replace('T',' '))+Z+'</div>'+
'<div>'+esc(x.comment)+D+
'<div class="annot-ops"><button class="btn" data-annot-ai="1">按批注修改（全文）</button>'+
'<button class="btn" data-annot-del="'+esc(x.id)+'">删除</button></div></div>';
}).join(''):'<p class="action-hint">选中正文一段文字，点浮动气泡添加批注。</p>';
}
async function handleSaveBody(){
var p=state.detailPath;if(!p)return;
var ok=await editConfirm({title:'保存正文',message:'仅替换「'+detailTitle(p)+'」的正文（frontmatter 不动）；旧版留 .md.bak。',confirmText:'保存'});
if(!ok)return;
ES.disabled=true;setSaveSt('saving');
try{await postJSON(`/api/article/save`,{article:p,content:EA.value,confirm:true});
var t=new Date();state.savedAt=('0'+t.getHours()).slice(-2)+':'+('0'+t.getMinutes()).slice(-2);
setSaveSt('saved');
toast('正文已保存（旧版在 .md.bak）',OK);await refreshArticleState();}
catch(err){setSaveSt('failed',err.message);toast('保存失败：'+err.message,ER);}
finally{ES.disabled=false;}
}
function toggleAnnotate(){
var side=$('annot-side');side.hidden=!side.hidden;
$('edit-annotate-toggle').textContent='批注栏：'+(side.hidden?'关':'开');
}
async function annotPost(url,body,msg){
try{ await postJSON(url,Object.assign({path:state.detailPath,confirm:true},body));await loadAnnotations();}
catch(err){ toast(msg+'：'+err.message,ER);}
}
function maybeBubble(){
var s=EA.selectionStart,e=EA.selectionEnd;
if(s===e||s>e||!EA.value.slice(s,e).trim()){hideBubble();return;}
state.sel={s:s,e:e,ls:EA.value.slice(0,s).split('\n').length,le:EA.value.slice(0,e).split('\n').length};
renderHl(state.sel);
var mark=HL.querySelector('.tk-mark');
if(!mark){hideBubble();return;}
$('ab-lines').textContent=state.sel.ls===state.sel.le?('第 '+state.sel.ls+' 行'):('第 '+state.sel.ls+'–'+state.sel.le+' 行');
state.bubAt=Date.now();AB.hidden=false;
var host=$('ed-stack').getBoundingClientRect(),r=mark.getBoundingClientRect();
AB.style.left=Math.max(4,Math.min(r.left-host.left,host.width-292))+'px';
AB.style.top=Math.max(0,Math.min(r.top-host.top-AB.offsetHeight-8>=0?r.top-host.top-AB.offsetHeight-8:r.bottom-host.top+8,host.height-AB.offsetHeight))+'px';
$('annot-input').value='';$('annot-input').focus({preventScroll:true});
}
function submitAnnot(){
if(!state.sel)return;
var c=$('annot-input').value.trim();
if(!c){toast('批注内容不能为空',ER);return;}
var sel=state.sel;hideBubble();
annotPost(`/api/annotations/add`,{line_start:sel.ls,line_end:sel.le,comment:c},'添加批注失败');
}
async function handleAnnotateDel(id){annotPost(`/api/annotations/delete`,{id:id},'删除批注失败');}
async function handleAnnotateAI(){
var p=state.detailPath;if(!p||!state.annotations.length)return;
AA.disabled=true;
try{
var d=await postJSON(`/api/action/annotate_rewrite`,{article:p,confirm:true});
var j=await waitForJob(d.job_id);
if(j.status==='failed')toast('任务失败：'+(j.error||'未知错误'),ER);
else{
var out=j.result&&j.result.output;
toast('AI 修改稿已生成'+(out?'：'+out:''),OK,{label:'应用',fn:function(){artApply('annotated');}});
}
}catch(err){toast('AI 修改提交失败：'+err.message,ER);}
finally{AA.disabled=false;await loadAnnotations();}
}
function diffHtml(a,b){
var A=String(a).replace(/\r/g,'').split('\n'),B=String(b).replace(/\r/g,'').split('\n'),n=A.length,m=B.length,d=[],i,j;
for(i=0;i<=n;i++)d.push(new Array(m+1).fill(0));
for(i=n-1;i>=0;i--)for(j=m-1;j>=0;j--)d[i][j]=A[i]===B[j]?d[i+1][j+1]+1:Math.max(d[i+1][j],d[i][j+1]);
var t=[],i=0,j=0;
while(i<n&&j<m){if(A[i]===B[j]){t.push([0,A[i]]);i++;j++;}
else if(d[i+1][j]>=d[i][j+1]){t.push([-1,A[i]]);i++;}else{t.push([1,B[j]]);j++;}}
while(i<n)t.push([-1,A[i++]]);while(j<m)t.push([1,B[j++]]);
var out=[],run=0,k,cur;
function flush(){if(run>3)out.push('⋯ '+(run-3)+' 行相同');run=0;}
for(k=0;k<t.length;k++){
cur=t[k];
if(cur[0]===0){run++;if(run<=3)out.push(esc(cur[1]));continue;}
flush();
out.push('<span class="dl-'+(cur[0]>0?'add':'del')+'">'+(cur[0]>0?'+ ':'- ')+esc(cur[1])+'</span>');
}
flush();
return out.join('\n');
}
var wbSyncing=0,wbRightTab='preview';
function setTab(tab,updateHash){
state.tab=tab;
var isRight=tab!=='edit';
if(isRight)wbRightTab=tab;
var ar=wbRightTab||'preview';
QA('#detail-tabs [data-tab]').forEach(function(el){
var on=el.getAttribute('data-tab')===(isRight?ar:'edit');
el.classList.toggle('is-active',on);
el.setAttribute('aria-selected',on?'true':'false');
});
QA('#wb-rbody [data-panel]').forEach(function(el){
el.hidden=el.getAttribute('data-panel')!==ar;
});
if($('panel-edit'))$('panel-edit').hidden=false;
if(AS.wbSync)AS.wbSync(tab);
if(updateHash&&state.detailPath&&!wbSyncing){
wbSyncing=1;
location.hash='#article?path='+encodeURIComponent(state.detailPath)+'&tab='+tab;
setTimeout(function(){wbSyncing=0;},0);
}
if(tab==='preview') mountPreview();
if(tab==='review') mountReview();
if(tab==='actions') renderActions(state.detailPath);
if(tab==='edit') mountEdit();
if(tab==='variants') renderVariants();
if(tab==='editorial') mountEditorialTab();
if(tab==='multimodal') mountMultimodalTab();
}
var _edPanelUnsub=null,_mmPanelUnsub=null;
function mountEditorialTab(){
var h=$('panel-editorial'),p=state.detailPath,d=window.__msDist;
if(!h||!p||!d||!d.loadMultimodalPanel)return;
if(_edPanelUnsub){_edPanelUnsub();_edPanelUnsub=null;}
d.loadMultimodalPanel().then(function(m){
if(state.detailPath!==p)return;
_edPanelUnsub=m.mountEditorialPanel(h,p,{
onJumpLine:function(ln){setTab('edit',false);if(window.__mdpubEditor&&window.__mdpubEditor.cm)window.__mdpubEditor.cm.setCursor({line:Math.max(0,ln-1),ch:0});},
onApplyAnnotation:function(ann){return d.workbench?d.workbench.applyAnnotationSuggestion(ann).then(function(ok){if(!ok)return;var b=d.workbench.lastSyncedBody;if(b){var s=window.__mdpubArtApply&&window.__mdpubArtApply._session;if(s)s.internalWrite=true;try{EA.value=b;if(window.__mdpubEditor&&window.__mdpubEditor.cm)(window.__mdpubEditor.activate?window.__mdpubEditor.activate(EA):window.__mdpubEditor.cm.setValue(b));}finally{if(s)s.internalWrite=false;}state.saveSt='saved';renderHl();scheduleLive();updateStatusbar();}}):Promise.resolve();}
});
}).catch(function(e){toast('编审面板加载失败：'+e.message,ER);});
}
function mountMultimodalTab(){
var h=$('panel-multimodal'),p=state.detailPath,d=window.__msDist;
if(!h||!p||!d||!d.loadMultimodalPanel)return;
if(_mmPanelUnsub){_mmPanelUnsub();_mmPanelUnsub=null;}
d.loadMultimodalPanel().then(function(m){
if(state.detailPath!==p)return;
_mmPanelUnsub=m.mountMultimodalPanel(h,p);
}).catch(function(e){toast('多模态面板加载失败：'+e.message,ER);});
}
function toggleCm6(){
var host=$('ed-cm6-host'),btn=$('ed-cm6-btn'),d=window.__msDist;
if(!host||!d||!d.workbench)return toast('现代编辑器尚未就绪',WN);
var cm5=document.querySelector('.ed-stack .CodeMirror');
if(!host.hidden){
var sh=d.workbench.getShell();
if(sh){EA.value=sh.getValue();if(window.__mdpubEditor&&window.__mdpubEditor.cm)window.__mdpubEditor.cm.setValue(EA.value);}
host.hidden=true;if(cm5)cm5.style.display='';if(btn)btn.classList.remove('is-active');
return;
}
d.workbench.mount(host,EA.value||'',{outlineEl:$('wb-left-outline'),charCountEl:$('ed-chars'),savedEl:$('ed-saved')}).then(function(sh){
d.workbench.openArticle(state.detailPath||'',EA.value||'');
host.hidden=false;if(cm5)cm5.style.display='none';if(btn)btn.classList.add('is-active');
sh.onChange&&sh.onChange(function(t){EA.value=t;state.saveSt='dirty';scheduleLive();updateStatusbar();});
}).catch(function(e){toast('CM6 加载失败：'+e.message,ER);});
}
function mountPreview(){
var detail=state.detail||{};
var stage=$('preview-stage');
var empty=$('preview-empty');
var frame=$('preview-frame');
if(detail.renderable===false){
stage.hidden=true;
empty.hidden=false;
frame.removeAttribute('src');
return;
}
stage.hidden=false;
empty.hidden=true;
var src=htmlPath(state.detailPath);
if(frame.getAttribute('src')!==src) frame.src=src;
}
function mountReview(){
var detail=state.detail||{};
var stage=$('review-stage');
var empty=$('review-empty');
if(!detail.note){
stage.hidden=true;
empty.hidden=false;
return;
}
stage.hidden=false;
empty.hidden=true;
var frame=$('review-frame');
if(!frame){
frame=document.createElement('iframe');
frame.id='review-frame';
frame.className='review-frame';
frame.title='对照审阅';
stage.appendChild(frame);
}
var src=reviewPath(state.detailPath,detail.note);
if(frame.getAttribute('src')!==src) frame.src=src;
}
var RENDER_RE=/渲染|外链|外域|协议|宽高比|禁止标签|mermaid|LaTeX|图片来源/;
function fixCmd(m){
if(/摘要/.test(m))return 'musespiral digest <文章>';
if(/主题/.test(m))return 'musespiral theme list';
return 'musespiral check --render <文章>';
}
function renderChecks(detail){
var checks=Array.isArray(detail.checks)?detail.checks:[],counts={PASS:0,WARN:0,FAIL:0},i;
checks.forEach(function(x){var l=x&&(x.level||x[0]);if(counts[l]!=null)counts[l]+=1;});
var msgs=function(l){return checks.filter(function(x){return (x.level||x[0])===l;}).map(function(x){return String((x.message!=null?x.message:x[1])||'');}).join('；');};
var wt=counts.WARN?' title="'+esc(msgs('WARN'))+'"':'',ft=counts.FAIL?' title="'+esc(msgs('FAIL'))+'"':'';
$('check-summary').innerHTML='<span class="badge pass">PASS '+counts.PASS+Z+'<span class="badge warn"'+wt+'>WARN '+counts.WARN+Z+'<span class="badge fail"'+ft+'>FAIL '+counts.FAIL+Z;
function row(x){var raw=x&&(x.level||x[0]),l=counts[raw]!=null?raw:'PASS',lo=l.toLowerCase(),m=String((x&&x.message!=null?x.message:x[1])||'');
return '<div class="check-row '+lo+'"><span class="badge '+lo+'">'+esc(l)+Z+'<span class="check-msg">'+esc(m)+(l==='PASS'?'':'<code class="fix-cmd">$ '+fixCmd(m)+'</code>')+'</span></div>';}
function grp(label,items,body){
if(!(items&&items.length)&&!body)return '';
return '<details class="action-group"'+(items&&items.some(function(x){return (x.level||x[0])==='FAIL';})?' open':'')+'><summary style="cursor:pointer;font-weight:600">'+label+'</summary>'+
(items?items.map(row).join(''):body)+'</details>';}
var g={format:[],render:[]};
for(i=0;i<checks.length;i++)g[RENDER_RE.test(String(checks[i].message||''))?'render':'format'].push(checks[i]);
var note=(state.detail&&state.detail.note)||'';
var fc='<div class="check-row"><span class="badge queued">CLI</span><span class="check-msg">AI 事实自检不在 check 门内（只标记不否决）：列出无原笔记依据的增量事实。<code class="fix-cmd">$ musespiral ai check-facts <文章> --note '+(note?esc(note):'&lt;原笔记&gt;')+'</code></span></div>';
$('check-list').innerHTML=checks.length?grp('格式检查',g.format)+grp('渲染检查',g.render)+grp('事实自检',null,fc):'<div class="check-empty">无检查项</div>';
}
function renderActions(path){
var manual=state.platforms.filter(function(p){ return p.route==='manual_pack';});
var official=state.platforms.filter(function(p){ return p.route==='official_api';});
var item=state.articles.find(function(a){ return a.path===path;});
var flags=(item&&item.flags)||{};
var variants=Array.isArray(flags.variants)?flags.variants :[];
$('adapt-buttons').innerHTML=manual.length?manual.map(function(p){
return '<button class="btn" data-adapt="'+esc(p.code)+'">' +
'生成 <span class="platform-code">'+esc(p.code)+'</span> 变体</button>';
}).join(''):'<span class="action-hint">暂无 manual_pack 平台</span>';
$('pack-platform').innerHTML=manual.map(function(p){
return '<option value="'+esc(p.code)+'">'+esc(p.name||p.code)+'（'+esc(p.code)+'）</option>';
}).join('');
$('pack-variant').innerHTML='<option value="">无（用原文）</option>'+variants.map(function(code){
var rel=variantFile(path,code);
return '<option value="'+esc(rel)+'">'+esc(code)+' 变体</option>';
}).join('');
PB.disabled=official.length===0;
PB.title=official.length?'仅创建公众号草稿，不提交发表':'无 official_api 平台';
var g=pubGaps(),gb=$('actions-gap');gb.hidden=!g;gb.textContent=g;
pPaint();
}
// E1 金路径：POST /api/action/pipeline → job kind=pipeline（步级进度见任务中心）
// pPaint 真身已迁 core 段共享块（消费点含 core waitForJob 轮询——A 类专项 2026-11-20）
function pRun(){
var path=state.detailPath;
if(!path)return toast('先打开一篇文章',WN);
state.pipe={steps:[]};pPaint();
postJSON('/api/action/pipeline',{article:path,confirm:true}).then(function(d){
if(d.job_id){$('jobs-menu').hidden=false;jobsPollStop();jobsPoll=setInterval(refreshJobs,3000)}
return trackJob(d.job_id).then(function(j){
if(j){state.pipe={steps:((j.result||{}).steps||[]),err:j.status==='failed'?j.error:''};pPaint()}})}).catch(function(e){state.pipe.err=e.message;pPaint();toast('金路径提交失败：'+e.message,ER)});
}
// 物料缺口角标（沉淀·22）：封面/FAIL/凭证三前置计数，修复即清零；只标记不锁死
function pubGaps(){
var d=state.detail||{},n=0;
if(!(d.meta&&d.meta.cover))n++;
if(Array.isArray(d.checks)&&d.checks.some(function(x){return (x.level||x[0])==='FAIL';}))n++;
if(state.credsOK===false)n++;
return n;
}
function variantLocal(t){
var n=t.replace(/\s+/g,'').length,m=t.match(/^#\s+(.+)$/m),h=m?m[1].trim():'';
if(!h)return{title:'',chars:n,ok:false,msg:'无 # 一级标题'};
if(n<30)return{title:h,chars:n,ok:false,msg:'正文过短（'+n+' 字）'};
return{title:h,chars:n,ok:true,msg:'本地校验通过'};
}
async function renderVariants(){
sbsMount();
var it=state.articles.find(function(a){return a.path===state.detailPath;}),vs=(it&&it.flags&&it.flags.variants)||[],i,rel;
for(i=0;i<vs.length;i++){rel=variantFile(state.detailPath,vs[i]);
if(state.vraw[rel])continue;
try{var b=await getJSON(`/api/article/body?path=${encodeURIComponent(rel)}`);
state.vraw[rel]=Object.assign({content:b.content||''},variantLocal(b.content||''));}
catch(err){state.vraw[rel]={content:'',title:'',chars:0,ok:false,msg:'读取失败'};}}
var html=vs.map(function(c){
rel=variantFile(state.detailPath,c);var v=state.vraw[rel]||{content:'',chars:null,ok:false,msg:'读取中…'};
return '<div class="card vcard"><div class="vcard-head"><span class="platform-code">'+esc(c)+'</span><b>'+esc(PN[c]||c)+'</b>'+
'<span class="badge '+(v.ok?'pass':'warn')+'">'+(v.ok?I('check'):I('warning'))+' '+esc(v.msg)+Z+'</div>'+
'<h4 class="vcard-title">'+esc(v.title||'…')+'</h4>'+
'<div class="vcard-meta">'+(v.chars!=null?v.chars:'…')+' 字</div>'+
'<div class="vcard-ops"><button class="btn" data-vview="'+esc(rel)+'">预览全文</button>'+
'<button class="btn" data-vadapt="'+esc(c)+'">重新生成</button>'+
'<button class="btn" data-vpack="'+esc(c)+'" data-vrel="'+esc(rel)+'">生成物料包</button></div></div>';}).join('');
$('variant-grid').innerHTML=html||'<div class="empty" style="grid-column:1/-1"><div class="empty-icon" data-icon="star">'+I('star')+'</div><div class="empty-title">还没有平台变体</div><div class="empty-text">一稿多态：用下方按钮生成 xhs / channels / douyin / zhihu 四平台改写稿。</div></div>';
}
function openViewer(rel){
function show(v){$('viewer-title').textContent=rel;$('viewer-body').textContent=v||'（空文件）';$('viewer').hidden=false;}
var hit=state.vraw[rel];
if(hit){show(hit.content);return;}
getJSON(`/api/article/body?path=${encodeURIComponent(rel)}`).then(function(b){state.vraw[rel]=Object.assign({content:b.content||''},variantLocal(b.content||''));show(b.content);})
.catch(function(err){toast('读取变体失败：'+err.message,ER);});
}
/*__SBS_BEGIN__*/
// N-5 多平台并排预览·纯函数区（tests/test_pack_preview.py 的 node 行为断言
// 抽取本段执行，不触 DOM、不引用本段外符号）。并排双栏：左=原文（只读
// markdown 渲染），右=平台版本（物料包 payload.md）；差异高亮用服务端
// core/version/diff.py 的红删绿增 HTML（前端只贴 html，不另写 diff）。
function sbsEsc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){
return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
// 平台下拉项：manual_pack 平台全集；packs 为 {code:available} 映射，有包标 ✓
function sbsOptions(platforms,packs){
var map=packs||{};
return (Array.isArray(platforms)?platforms:[]).map(function(p){
var code=String(p&&p.code||p||''),name=String((p&&p.name)||code||''),has=map[code]===true;
return '<option value="'+sbsEsc(code)+'">'+sbsEsc(name)+'（'+sbsEsc(code)+'）'+(has?' ✓':'')+'</option>';
}).join('');
}
// 右栏头部物料字段 chips（payload 头部：标题/描述/话题）
function sbsMeta(payload){
if(!payload)return '';
var bits=[];
if(payload.title)bits.push('<span class="tag">标题 '+sbsEsc(payload.title)+'</span>');
if(payload.desc)bits.push('<span class="tag">描述 '+sbsEsc(payload.desc)+'</span>');
if(Array.isArray(payload.tags)&&payload.tags.length)bits.push('<span class="tag accent">'+payload.tags.map(function(t){return '#'+sbsEsc(t);}).join(' ')+'</span>');
return bits.length?'<div class="sbs-meta">'+bits.join('')+'</div>':'';
}
// B3 打包预览媒体清单（字节格式化 + chips；B1/KB/MB——hbytes 在 material 块不可跨视图用，
// 同域自备一份；media 数据面=pack_preview 的 media 键，空数组=无媒体物料的普通包）
function sbsBytes(n){n=+n||0;if(n<1048576)return Math.round(n/1024)+' KB';return(n/1048576).toFixed(1)+' MB';}
function sbsMedia(media){
return (Array.isArray(media)?media:[]).map(function(x){
return '<span class="tag">📦 '+sbsEsc(x.file)+' · '+sbsBytes(x.bytes)+'</span>';}).join('');}
function sbsEmptyNote(note){return '<div class="empty sbs-empty"><div class="empty-title">尚未适配</div><div class="empty-text">'+sbsEsc(note||'该平台还没有物料包——在「操作」页「生成物料包」后回来看并排对照。')+'</div></div>';}
/*__SBS_END__*/
var SBS={path:'',packs:null,platform:''};
// 并排区骨架动态注入（壳贴顶 49,152B 硬锚仅余 28B——AI-3 批「新 UI 全 JS
// 动态渲染、壳零增量」同款纪律；注入一次，幂等守卫 sbs-grid 存在性）
// ↑ 注释内不写字符串字面量（test_real_sources_string_spans_preserved：
//   压缩剥注释后 naive 提取器会把注释里的引号串计入 before 导致对拍红）
function sbsEnsure(){
if($('sbs-grid'))return;
var panel=$('panel-variants');
if(!panel)return;
panel.insertAdjacentHTML('afterbegin',
'<div class="action-group sbs-group"><h3 class="action-title">平台适配预览</h3>'+
'<div class="action-row"><label class="field">平台 <select class="input" id="sbs-platform"></select></label>'+
'<span class="action-hint" id="sbs-note">并排对照：左原文 · 右平台版本（物料包 payload 正文）；下方红删绿增为两版差异。</span></div>'+
'<div class="sbs-grid" id="sbs-grid">'+
'<div class="sbs-col"><div class="sbs-head">原文</div><div class="sbs-body" id="sbs-left"></div></div>'+
'<div class="sbs-col"><div class="sbs-head">平台版本</div><div class="sbs-body" id="sbs-right"></div></div></div>'+
'<div id="sbs-diff"></div></div>');
$('sbs-platform').addEventListener('change',function(){sbsLoad(this.value);});
}
function sbsMount(){
sbsEnsure();
var p=state.detailPath||'';
if(!p){$('sbs-note').textContent='先打开一篇文章';return;}
if(SBS.path!==p||!SBS.packs){
SBS.path=p;SBS.packs=null;SBS.platform='';
getJSON('/api/article/pack?path='+encodeURIComponent(p)).then(function(d){
SBS.packs={};
(d.packs||[]).forEach(function(x){SBS.packs[x.platform]=x.available;});
sbsFillPlatforms();
}).catch(function(err){SBS.packs={};sbsFillPlatforms();$('sbs-note').textContent='物料包清单读取失败：'+err.message;});
}else sbsFillPlatforms();
}
function sbsFillPlatforms(){
var manual=state.platforms.filter(function(p){return p.route==='manual_pack';});
var sel=$('sbs-platform');
if(!manual.length){sel.innerHTML='';$('sbs-note').textContent='暂无 manual_pack 平台';return;}
sel.innerHTML=sbsOptions(manual,SBS.packs);
var want=SBS.platform,ok=want&&[].some.call(sel.options,function(o){return o.value===want;});
if(!ok){
var hit=manual.filter(function(p){return SBS.packs&&SBS.packs[p.code];})[0]||manual[0];
want=hit.code;SBS.platform=want;
}
sel.value=want;
sbsLoad(want);
}
function sbsLoad(platform){
if(!platform)return;
SBS.platform=platform;
var note=$('sbs-note');
$('sbs-right').innerHTML='<p class="action-hint">读取中…</p>';
$('sbs-diff').innerHTML='';
getJSON('/api/article/pack?path='+encodeURIComponent(state.detailPath)+'&platform='+encodeURIComponent(platform)).then(function(d){
if(SBS.platform!==platform)return;  // 迟到响应丢弃（用户已切走）
sbsRender(d);
}).catch(function(err){note.textContent='读取失败：'+err.message;});
}
function sbsRender(d){
var diff=d.diff||{};
$('sbs-left').innerHTML=mdToHtml(d.original||'',dirOf(state.detailPath));
if(!d.available){
$('sbs-right').innerHTML=sbsEmptyNote(d.note);
$('sbs-note').textContent=d.note||'尚未适配';
$('sbs-diff').innerHTML='';
return;
}
$('sbs-note').textContent='与原文差异：+'+(diff.added||0)+' 行 / −'+(diff.removed||0)+' 行'+(diff.identical?'（无变体直出，正文与原文一致）':'');
$('sbs-right').innerHTML=sbsMeta(d.payload)+(d.media&&d.media.length?'<div class="sbs-meta">媒体清单：'+sbsMedia(d.media)+'</div>':'')+'<div class="sbs-render">'+mdToHtml((d.payload||{}).body||'',dirOf(state.detailPath))+'</div>';
$('sbs-diff').innerHTML=diff.html||'';
}
// ── P1 双件（2026-11-23，契约 §3.26）：质量循环 job + 标题 A/B 三风格 ──
async function handleQualityLoop(btn){
var path=state.detailPath;
if(!path)return toast('先打开一篇文章',WN);
btn.disabled=true;
$('ql-result').innerHTML='<span class="badge queued" role="status">运行中…</span><span class="check-msg">多轮检查与 AI 修复进行中（每轮一次 AI 调用）</span>';
try{
var d=await postJSON('/api/action/quality_loop',{article:path,max_rounds:+($('ql-rounds').value||3),confirm:true});
var j=await waitForJob(d.job_id);
if(j.status==='failed'){$('ql-result').innerHTML='';toast('质量循环失败：'+(j.error||'未知错误'),ER);}
else{renderQualityResult(j.result||{});toast('质量循环完成：'+((j.result||{}).rounds||'?')+' 轮',OK);}
}catch(err){$('ql-result').innerHTML='';toast('质量循环提交失败：'+err.message,ER);}
finally{btn.disabled=false;}
}
function renderQualityResult(r){
var checks=Array.isArray(r.final_result)?r.final_result:[],fails=checks.filter(function(x){return (x.level||x[0])==='FAIL';});
var fixes=Array.isArray(r.fixes_applied)?r.fixes_applied:[];
var h='<div class="check-row"><span class="badge '+(fails.length?'fail':'pass')+'">'+(fails.length?'仍有 '+fails.length+' 项 FAIL':'全部通过')+Z+'<span class="check-msg">'+esc(r.rounds||1)+' 轮 · '+(fixes.length?esc(fixes.join('；')):'无修复')+'</span></div>';
h+=fails.map(function(x){return '<div class="check-row fail"><span class="badge fail">'+esc(x.level||x[0])+Z+'<span class="check-msg">'+esc(x.message||x[1]||'')+'</span></div>';}).join('');
if(r.output)h+='<div class="check-row"><span class="badge queued">预览</span><span class="check-msg">修复稿 <code>'+esc(r.output)+'</code>（原文未动）——用操作面板「应用质量环修复」查看并应用</span></div>';
$('ql-result').innerHTML=h;
}
async function handleTitleAB(btn){
var path=state.detailPath;
if(!path)return toast('先打开一篇文章',WN);
btn.disabled=true;
$('ab-result').innerHTML='<span class="badge queued" role="status">生成中…</span>';
try{
var d=await postJSON('/api/action/title_ab',{article:path,confirm:true});
renderTitleAB(d.variants||[],d.source||'heuristic');
}catch(err){$('ab-result').innerHTML='';toast('A/B 标题生成失败：'+err.message,ER);}
finally{btn.disabled=false;}
}
function renderTitleAB(vs,source){
var h='<p class="action-hint">候选来源：'+(source==='ai'?'AI（三风格一次生成）':'启发式兜底（AI 未配置或调用失败，三风格仍互异）')+'——三选一；应用写回 frontmatter.title（旧版入版本池）。</p>';
h+=vs.map(function(v,i){
return '<div class="card vcard"><div class="vcard-head"><span class="platform-code">'+esc(v.style||'')+'</span><b>候选 '+(i+1)+'</b></div>'+
'<h4 class="vcard-title">'+esc(v.title||'')+'</h4>'+
'<div class="vcard-meta">'+esc(v.rationale||'')+'</div>'+
(v.cover_spec?'<div class="vcard-meta">封面 spec：'+esc(v.cover_spec.size||'')+' · 「'+esc(v.cover_spec.headline||'')+'」 · '+(v.cover_spec.palette||[]).join('/')+'</div>':'')+
'<div class="vcard-ops"><button class="btn btn-primary" data-ab-apply="'+esc(v.title||'')+'" aria-label="应用标题：'+esc(v.title||'')+'">应用此标题</button></div></div>';}).join('');
$('ab-result').innerHTML=h;
}
async function handleTitleApply(title,btn){
var path=state.detailPath;
if(!path)return;
var ok=await editConfirm({title:'应用 A/B 标题',message:'将「'+detailTitle(path)+'」的标题写回为：'+title+'（旧版入 .md.bak 版本池；frontmatter 整体重写，键序可能重排）',confirmText:'应用'});
if(!ok)return;
btn.disabled=true;
try{
await postJSON('/api/action/title_ab',{article:path,mode:'apply',title:title,confirm:true});
toast('标题已写回（旧版在版本池）',OK);
await refreshArticleState();renderDetail();
}catch(err){toast('写回失败：'+err.message,ER);}
finally{btn.disabled=false;}
}
function renderDetail(){
var path=state.detailPath;
var detail=state.detail||{};
var item=state.articles.find(function(a){ return a.path===path;});
state.rfail=(detail.renderable===false)?path:'';
renderSys();
$('detail-title').textContent=String(detail.title||(item&&item.title)||path||'文章');
var meta=detail.meta&&typeof detail.meta==='object'?detail.meta :{};
var bits=[];
if(meta.date) bits.push(esc(meta.date));
if(meta.author) bits.push(esc(meta.author));
if(meta.theme) bits.push('主题 '+esc(meta.theme));
if(item&&item.chars!=null) bits.push(esc(item.chars)+' 字');
bits.push('<span class="meta-path">'+esc(path)+Z);
$('detail-meta').innerHTML=bits.join('<span class="meta-dot">·</span>');
$('mark-reviewed-btn').hidden=String(detail.status||'draft')!=='draft';
renderChecks(detail);
mountEdit();
setTab(state.tab||'edit',false);
renderActions(path);
if(AS.wbInit)AS.wbInit();
else __loadScript('assets/views/article-apply.js').then(function(){if(AS.wbInit)AS.wbInit();}).catch(function(){});
// ── 文章页面板 chrome（闭环收口 C6 + A3.1 独立 Diff 面板）──
artChrome(path);
}
var AS=window.__mdpubArtApply=window.__mdpubArtApply||{};
function artChrome(path){
if(AS.path!==path){artClear();if(AS.close&&AS._session&&AS._session.open)AS.close();}   // 切文章复位已应用状态与 Diff 会话
AS.path=path;
var h=$('panel-actions');
if(h&&!$('art-cover-btn')){
h.insertAdjacentHTML('afterbegin','<div class="action-group"><h3 class="action-title">封面与视觉</h3><div class="action-row"><button class="btn" id="art-cover-btn">生成封面</button><a class="btn" id="art-design-btn">在视觉编辑器打开</a></div></div>');
$('art-cover-btn').onclick=artCover;
}
if(h&&!$('art-apply-qf-btn')){
h.insertAdjacentHTML('beforeend','<div class="action-group"><h3 class="action-title">应用 AI 改写</h3><p class="action-hint">AI 改写 / 质量环只产预览稿，原文不动；在右栏 Diff 面板逐块审校后写入。</p><div class="action-row"><button class="btn" id="art-apply-annot-btn">应用批注改写（逐块）</button><button class="btn" id="art-apply-qf-btn">应用质量环修复</button></div></div>');
$('art-apply-annot-btn').onclick=function(){artApply('annotated');};
$('art-apply-qf-btn').onclick=function(){artApply('quality_fix');};
}
var d=$('art-design-btn');
if(d)d.setAttribute('href','#design?article='+encodeURIComponent(path));
if(!AS.eb){AS.eb=1;EA.addEventListener('input',artClear);}
var bn=$('art-apply-banner');
if(AS.applied&&!bn){
var anchor=$('panel-edit')||$('detail-tabs');
anchor.insertAdjacentHTML('beforebegin','<div id="art-apply-banner" role="status" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:0 0 10px;padding:8px 12px;border:1px solid var(--jade);border-radius:var(--radius-card);background:var(--paper-2);font-size:var(--fs-caption)">已应用 AI 改正（'+AS.applied+' 处）· 可回退<span style="flex:1"></span><button class="btn" id="art-apply-ver">打开版本池</button><button class="btn btn-ghost" id="art-apply-know">知道了</button></div>');
$('art-apply-know').onclick=artClear;
$('art-apply-ver').onclick=function(){setTab('versions',true);};
var b=$('art-apply-banner');
if(!matchMedia('(prefers-reduced-motion:reduce)').matches){b.style.transition='transform .24s var(--ease-out),opacity .24s var(--ease-out)';b.style.transform='translateY(-8px)';b.style.opacity='0';requestAnimationFrame(function(){b.style.transform='';b.style.opacity='1';});}
}else if(!AS.applied&&bn)bn.remove();
var head=document.querySelector('.detail-head'),img=$('detail-cover');
if(!head)return;
if(!img){img=document.createElement('img');img.id='detail-cover';img.className='detail-cover';img.alt='封面';head.insertBefore(img,head.firstChild);}
var c=((state.detail&&state.detail.meta)||{}).cover||'',k=c+'|'+AS.bust;
img.hidden=!c;
if(c&&img.getAttribute('data-k')!==k){img.setAttribute('data-k',k);img.src='/asset?path='+encodeURIComponent(dirOf(AS.path)+c)+'&t='+AS.bust;}
}
function artApply(source,opts){
if(AS.open)return AS.open(source,opts);
__loadScript('assets/views/article-apply.js').then(function(){AS.open(source,opts);}).catch(function(){toast('Diff 审校模块加载失败，请刷新页面重试',ER);});
}
function artClear(){AS.applied=null;var b=$('art-apply-banner');if(b)b.remove();}
function artLocate(k){try{var i=EA.value.indexOf(k);if(i<0)return;EA.setSelectionRange(i,i+k.length);EA.scrollTop=Math.max(0,(EA.value.slice(0,i).split('\n').length-3)*parseFloat(getComputedStyle(EA).lineHeight));}catch(e){}}
AS.sel=function(){try{return EA.value.slice(EA.selectionStart,EA.selectionEnd).trim();}catch(e){return '';}};
function artCover(){
if(!AS.path)return;
mgLoad().then(function(){
var va=$('view-article');if(va)va.classList.add('ed-mg-open');
MG.mountDrawer({context:'cover',platform:'mp',onClose:function(){if(va)va.classList.remove('ed-mg-open');},onAdopt:function(ad){
var path=AS.path;   // 采纳那一刻读当前文章
if(!path)return Promise.reject(new Error('未知文章（先从文章列表打开一篇）'));
return postJSON('/api/action/insert_media',{id:ad.id,path:path,confirm:true}).then(function(j){
return postJSON('/api/action/cover',{path:path,route:'from-image',image:j.rel,write_back:true,confirm:true});
}).then(function(r){
if(!r||r.ok===false)throw new Error((r&&r.error)||'封面生成失败');
AS.bust=Date.now();
return loadDetail(path,true).then(function(){return viewRepaint('article');});
}).then(function(){
toast('封面已更新 · '+MG_COVER.mp[0]+'×'+MG_COVER.mp[1],OK,{label:'打开备份',fn:function(){location.hash='#article?path='+encodeURIComponent(path)+'&tab=versions';}});
});
}});
}).catch(function(err){toast('生成面板加载失败：'+err.message,ER);});
}
// 路由入口（原 renderRoute else 兜底分支整体迁入——A 类专项：分支归视图）
VAPI.article={enter:async function(route){
var path=route.params.get('path')||'';
var tab=route.params.get('tab')||'edit';
state.tab=['edit','variants','checks','preview','review','versions','actions','editorial','multimodal'].indexOf(tab)>=0?tab:'edit';
if(tab==='diff')state.tab='diff';
if(!path){
location.hash='#publish';
return;
}
await Promise.all([loadArticles(),loadPlatforms()]);
await loadDetail(path);
renderDetail();
if(state.pendAct){var act=state.pendAct;state.pendAct='';cpFire(act);}
},repaint:renderDetail,setTab:setTab,live:renderLive}; // live=FEAT-5 主题切换同步 live 预览（core applyTheme 经 VAPI 触达）
function cpMain(){
if(state.tab==='edit')handleSaveBody();
else if(state.tab==='variants')handleBatch($('variants-batch-btn'));
else if(state.tab==='actions')handlePublish(PB);
else toast('当前 Tab 无主操作（⌘⏎ 适用于编辑/变体/操作）',ER);}
function bindArticle(){
$('detail-tabs').addEventListener('click',function(event){
var tab=event.target.closest('[data-tab]');
if(!tab) return;
setTab(tab.getAttribute('data-tab'),true);
});
$('adapt-buttons').addEventListener('click',function(event){
var button=event.target.closest('[data-adapt]');
if(!button) return;
handleAdapt(button.getAttribute('data-adapt'),button);
});
$('variant-grid').addEventListener('click',function(event){
var view=event.target.closest('[data-vview]');
if(view){ openViewer(view.getAttribute('data-vview'));return;}
var adapt=event.target.closest('[data-vadapt]');
if(adapt){ handleAdapt(adapt.getAttribute('data-vadapt'),adapt);return;}
var pack=event.target.closest('[data-vpack]');
if(pack){ handlePack(pack.getAttribute('data-vpack'),pack.getAttribute('data-vrel')||null,pack);}
});
$('variants-batch-btn').addEventListener('click',function(){handleBatch($('variants-batch-btn'));});
$('pack-btn').addEventListener('click',function(){ handlePack($('pack-platform').value,$('pack-variant').value||null,$('pack-btn'));});
PB.addEventListener('click',function(){ handlePublish(PB);});
$('batch-btn').addEventListener('click',function(){handleBatch($('batch-btn'));});
$('pipe-run').onclick=pRun;
$('ql-btn').addEventListener('click',function(){handleQualityLoop($('ql-btn'));});
$('ab-btn').addEventListener('click',function(){handleTitleAB($('ab-btn'));});
$('ab-result').addEventListener('click',function(event){
var b=event.target.closest('[data-ab-apply]');
if(b) handleTitleApply(b.getAttribute('data-ab-apply'),b);
});
$('mark-reviewed-btn').addEventListener('click',handleMarkReviewed);
ES.addEventListener('click',handleSaveBody);
if($('ed-cm6-btn'))$('ed-cm6-btn').addEventListener('click',toggleCm6);
$('edit-annotate-toggle').addEventListener('click',toggleAnnotate);
AA.addEventListener('click',handleAnnotateAI);
$('annot-list').addEventListener('click',function(event){
var b=event.target.closest('[data-annot-del]');
if(b) handleAnnotateDel(b.getAttribute('data-annot-del'));
if(event.target.closest('[data-annot-ai]')) handleAnnotateAI();
});
$('annot-ok').addEventListener('click',submitAnnot);
$('annot-cancel').addEventListener('click',hideBubble);
$('annot-input').addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Enter'){e.preventDefault();submitAnnot();}
if(e.key==='Escape')hideBubble();
});
$('viewer-close').addEventListener('click',function(){ closeDlg('viewer');});
EA.addEventListener('input',function(){state.saveSt='dirty';syncGutter();renderHl();scheduleLive();updateStatusbar();hideBubble();});
EA.addEventListener('scroll',function(){
EG.scrollTop=EA.scrollTop;HL.scrollTop=EA.scrollTop;HL.scrollLeft=EA.scrollLeft;
if(!state.bubAt||Date.now()-state.bubAt>300)hideBubble();
if(sEcho.e>=0){var sw=Math.abs(EA.scrollTop-sEcho.e)<2;sEcho.e=-1;if(sw)return;}
syncPreview();
});
EA.addEventListener('mouseup',maybeBubble);
EA.addEventListener('keyup',function(e){if(e.shiftKey||e.key.indexOf('Arrow')===0){if(bubbleTimer)clearTimeout(bubbleTimer);bubbleTimer=setTimeout(function(){bubbleTimer=null;maybeBubble();},300);}});
document.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.defaultPrevented)return;
if((e.metaKey||e.ctrlKey)&&(e.key==='s'||e.key==='S')&&!e.shiftKey){
if(!$('view-article').hidden){if(state.tab==='edit'){e.preventDefault();handleSaveBody();}else{e.preventDefault();handleSaveBody();}}
return;
}
if((e.metaKey||e.ctrlKey)&&e.key==='Enter'){
if(!$('view-article').hidden){e.preventDefault();cpMain();}
return;
}
});
if(window.__ms&&window.__ms.dirty&&window.__ms.dirty.register){
window.__ms.dirty.register('article:editor',{category:'editor',label:'文章正文未保存',isDirty:function(){return !!(state.editLoaded&&(state.saveSt==='dirty'||state.saveSt==='saving'));},flush:function(){if(window.__ms&&window.__ms.drafts&&window.__ms.drafts.flushSync)window.__ms.drafts.flushSync('article');}});
}
}
bindArticle();
// @endview
// @view:settings
var KBST=[];
// F1 用量条（pbar 对齐仪表盘 viz；命中不出账）——#ai-meter 属设置 DOM，随本视图
// 块持有（2026-11-19 修红：原在 @view:sources，M3 懒加载后直入 #settings 时占位
// no-op 未被覆盖 → 用量条永不渲染）
function loadAiMeter(){
var b=$('ai-meter');if(!b)return;
Promise.all([getJSON('/api/ai/usage?days=7').catch(function(e){return{err:e.message}}),getJSON('/api/ai/budget').catch(function(){return{}})]).then(function(r){
var u=r[0],bd=(r[1]||{}).budget||{},by={},mx=1,ks,o;
if(u.err)return b.innerHTML='<p class="action-hint">用量读取失败：'+esc(u.err)+'</p>';
(u.rows||[]).forEach(function(x){var k=x.task+' · '+x.profile;o=by[k]||(by[k]={c:0,h:0});
o.c+=+x.calls;o.h+=+x.hits});
ks=Object.keys(by);ks.forEach(function(k){mx=Math.max(mx,by[k].c)});
b.innerHTML=(ks.length?ks.slice(0,8).map(function(k){o=by[k];
return '<div class="pbar"><span class="pbar-name">'+esc(k)+'</span><span class="pbar-track"><span class="pbar-fill" style="width:'+Math.round(o.c/mx*100)+'%"></span></span><span class="pbar-n">'+o.c+' 次</span></div>'}).join(''):'<p class="action-hint">近 7 日无 AI 调用</p>')+
'<p class="action-hint">日预算 '+(bd.daily_calls||'—')+' 次 / '+(bd.daily_out_chars||'—')+' 字</p>';
});}
// F1 media 验证（pbar 对齐仪表盘 viz；命中不出账）——#media-verify-btn/#media-dot/
// #media-txt 属设置 DOM，唯一消费点=bindSettings 一行绑定，随本视图块持有
// （2026-11-20 修红：原在 @view:sources，M3 懒加载后直入 #settings 时本块未注入，
// onclick 捕获的是占位 no-op → 验证按钮无反应、健康灯永不更新）
var MEDH={ok:'正常',down:'不可达'};
function mediaVerify(){
var b=$('media-verify-btn');b.disabled=true;
postJSON('/api/action/media_verify',{confirm:true}).then(function(d){
var h=d.health||{},s=h.status,t=MEDH[s]||'未配置';
$('media-dot').className='health-dot '+({ok:'ok',down:'down'}[s]||'unknown');
$('media-txt').textContent='文生图：'+t+(h.detail?'（'+h.detail+'）':'');
toast('文生图连接探测：'+t,s==='ok'?OK:WN)}).catch(function(e){toast('验证失败：'+e.message,ER)}).then(function(){b.disabled=false});
}
function kbTable(){
$('kb-sources-body').innerHTML=KBST.length?KBST.map(function(s,i){var st=s.exists==null?'':(s.exists?I('check'):I('warning')+'缺失');
return '<tr><td>'+esc(s.key)+'</td><td>'+esc(s.label)+'</td><td>'+esc(s.relpath)+'</td><td>'+st+'</td><td><button class="btn" data-kb-del="'+i+'">删</button></td></tr>';}).join(''):'<tr><td colspan="5" class="action-hint">无子源（扫描回退根本身）</td></tr>';
}
// aiPost/handleKbSave 自 core 段迁入（唯一消费点=bindSettings；A 类专项 2026-11-20）
async function aiPost(body,msg){
try{await postJSON('/api/settings/ai',Object.assign({confirm:true},body));toast(msg+'（下次 AI 调用生效）',OK);await loadSettings();renderSettings();}
catch(err){toast('保存失败：'+err.message,ER);}
}
async function handleKbSave(){
var root=$('kb-root-input').value.trim();
if(!root){toast('KB 根不能为空',ER);return;}
var sources=KBST.map(function(s){return {key:s.key,label:s.label,relpath:s.relpath};});
var ok=await askConfirm({title:'保存 KB 设置',message:'写 kb_sources.json（放宽扫描边界）：'+root+' · 源 '+sources.length+' 项。',confirmText:'保存'});if(!ok)return;
try{await postJSON('/api/settings/kb',{root:root,sources:sources,confirm:true});toast('KB 设置已保存——素材页下次采集起用新边界',OK);await loadSettings();renderCollRail();renderSettings();}
catch(err){toast('保存失败：'+err.message,ER);}
}
function pickPrompt(){
var t=$('prompt-task-select').value,ov=((state.settings&&state.settings.ai&&state.settings.ai.prompts)||{}).overrides||{};
$('prompt-area').value=ov[t]||'';
$('prompt-state').textContent=ov[t]?'已覆盖内置缺省（保存即整体覆盖）':'未覆盖（用内置缺省）；填写即建 prompts.d/'+t+'.txt';
}
function renderSettings(){
var st=state.settings;
// P0-3：设置读取失败显形（原因+重试）——此前只改 sub 一行小字，主体静默空白
if(!st){$('settings-sub').textContent='设置读取失败：'+(state.setFail||'服务未响应');
var kb=$('kb-sources-body');
if(kb)kb.innerHTML='<tr><td colspan="5">'+loadFailHTML('设置',state.setFail,'setFailRetry')+'</td></tr>';
return;}
var kb=st.kb||{},ai=st.ai||{},ap=ai.profiles||{},names=Object.keys(ap.profiles||{});
$('kb-root-input').value=kb.root||'';
$('kb-origin').innerHTML='根：'+(kb.root?(I(kb.root_exists?'check':'warning')+' '+esc(kb.root)):'未配置')+' · 源：'+(kb.origin==='kb_sources.json'?'kb_sources.json':kb.origin==='kb_root.txt'?'kb_root.txt 回退+内置默认源表':'内置默认源表');
KBST=(kb.sources||[]).slice();kbTable();
// 凭据三态（沉淀·24）：本地端点无 key=免凭据；key 永不回显（UI 层不渲染，非打码）
var KC={ok:'<span class="badge pass">已配置</span>',miss:'<span class="badge warn">未配置</span>',free:'<span class="badge queued">免凭据·本地</span>'};
$('ai-profiles-body').innerHTML=names.length?names.map(function(n){var p=ap.profiles[n];
var lk=p.has_key?'ok':(/localhost|127\.0\.0\.1/i.test(p.base_url||'')?'free':'miss');
return '<tr><td>'+esc(n)+(n===ap.default?' ★':'')+'</td><td>'+esc(p.base_url)+'</td><td>'+esc(p.model)+'</td><td>'+KC[lk]+'</td><td><button class="btn" data-ai-edit="'+esc(n)+'">编辑</button></td></tr>';}).join(''):'<tr><td colspan="5" class="action-hint">尚无档案（musespiral ai config）</td></tr>';
$('ai-default-select').innerHTML=names.map(function(n){return '<option'+(n===ap.default?' selected':'')+'>'+esc(n)+'</option>';}).join('');
$('ai-route-task').innerHTML=(ap.tasks||[]).map(function(t){var r=(ap.routing||{})[t];return '<option>'+esc(t)+(r?' → '+esc(r):'')+'</option>';}).join('');
$('ai-route-profile').innerHTML=names.map(function(n){return '<option>'+esc(n)+'</option>';}).join('');
var sty=ai.style||{};
$('style-habits').textContent='style_samples.md · habits '+(sty.habits_count||0)+' 条';
$('style-area').value=sty.content||'';
var pr=ai.prompts||{},ov=pr.overrides||{};
$('prompt-task-select').innerHTML=(pr.tasks||[]).map(function(t){return '<option value="'+esc(t)+'">'+esc(t)+'</option>';}).join('');
pickPrompt();
}
// P0-3：设置读取失败的重试入口（重载后重绘设置面）
function setFailRetry(){return loadSettings().then(renderSettings);}
function mountBackup(){
var host=$('backup-host');if(!host)return;
if(host._bh&&host._bh.destroy){host._bh.destroy();host._bh=null;}
var v=window.__msDist&&window.__msDist.views;
if(!v||!v.loadD1Panels){window.addEventListener('ms:dist-ready',mountBackup,{once:true});return;}
var ticket=(host._bt=(host._bt||0)+1);
v.loadD1Panels().then(function(p){return p.loadBackupBadge();}).then(function(mod){if(ticket!==host._bt||!host.isConnected)return;host._bh=mod.mountBackupBadge(host);}).catch(function(err){toast('灾备面板装载失败：'+(err&&err.message||'未知错误'),ER);});
}
// 路由入口（原 renderRoute settings 分支整体迁入——A 类专项：分支归视图）
VAPI.settings={enter:async function(){
await loadSettings();
renderSettings();
loadAiMeter();
mountBackup();
}};
function bindSettings(){
$('cred-verify-btn').addEventListener('click',async function(){
var b=this;b.disabled=true;
try{
var h=await getJSON('/api/health'),c=h.credentials||{},a=h.ai||{},im=h.imagehost||{};
applyHealth(h);
await loadSettings();renderSettings();
toast('验证完成：凭证 '+(c.error?'不可读':(c.configured?c.accounts+' 账号':'未配置'))+' · AI '+(a.configured?(a.model||'已配置'):'未配置')+' · 图床 '+(im.default||'local')+' · 磁盘 '+(h.disk_free_gb||'—')+' GB',OK);
}catch(err){toast('验证失败：'+err.message,ER);}
finally{b.disabled=false;}
});
$('media-verify-btn').onclick=mediaVerify;
$('kb-save-btn').addEventListener('click',handleKbSave);
$('kb-add-btn').addEventListener('click',function(){
var k=$('kb-add-key').value.trim(),l=$('kb-add-label').value.trim(),r=$('kb-add-rel').value.trim();
if(!k||!l||!r){toast('key/标签/路径均必填',ER);return;}
if(KBST.some(function(s){return s.key===k;})){toast('key 已存在：'+k,ER);return;}
KBST.push({key:k,label:l,relpath:r});
$('kb-add-key').value=$('kb-add-label').value=$('kb-add-rel').value='';kbTable();
});
$('kb-sources-body').addEventListener('click',function(e){
var b=e.target.closest('[data-kb-del]');
if(b){KBST.splice(+b.getAttribute('data-kb-del'),1);kbTable();}
});
$('ai-profiles-body').addEventListener('click',function(e){
var b=e.target.closest('[data-ai-edit]');if(!b)return;
var n=b.getAttribute('data-ai-edit'),p=((state.settings.ai.profiles.profiles)||{})[n]||{};
$('ai-p-name').value=n;$('ai-p-url').value=p.base_url||'';$('ai-p-model').value=p.model||'';$('ai-p-key').value='';
$('ai-p-key').placeholder=p.has_key?'已配置，输入以更换':'API Key（本地可空）';
});
$('ai-p-save').addEventListener('click',function(){
var n=$('ai-p-name').value.trim();if(!n){toast('档案名不能为空',ER);return;}
var b={action:'save_profile',name:n,base_url:$('ai-p-url').value.trim(),model:$('ai-p-model').value.trim()};
if($('ai-p-key').value)b.api_key=$('ai-p-key').value;
aiPost(b,'档案已保存：'+n);
});
$('ai-default-save').addEventListener('click',function(){aiPost({action:'set_default',name:$('ai-default-select').value},'默认档案已设置');});
$('ai-route-save').addEventListener('click',function(){aiPost({action:'set_route',task:$('ai-route-task').value,profile:$('ai-route-profile').value},'路由已设置');});
$('style-save').addEventListener('click',function(){aiPost({action:'save_style',content:$('style-area').value},'风格资产已保存');});
var voiceOpen=$('voice-distill-open');
if(voiceOpen)voiceOpen.addEventListener('click',function(){
var host=$('voice-distill-host');if(!host)return;
var v=window.__msDist&&window.__msDist.views;
if(!v||!v.loadD1Panels){toast('文风蒸馏面板尚未就绪',ER);return;}
var ticket=(host._vt=(host._vt||0)+1);
v.loadD1Panels().then(function(p){return p.loadVoiceDistillPanel();}).then(function(mod){if(ticket!==host._vt||!host.isConnected)return;if(host._vh&&host._vh.destroy)host._vh.destroy();host._vh=mod.mountVoiceDistill(host);}).catch(function(err){toast('文风蒸馏面板装载失败：'+(err&&err.message||'未知错误'),ER);});
});
$('prompt-task-select').addEventListener('change',pickPrompt);
$('prompt-save').addEventListener('click',function(){aiPost({action:'save_prompt',task:$('prompt-task-select').value,content:$('prompt-area').value},'覆盖已保存');});
}
bindSettings();
// @endview

// @view:plugins
// 插件系统·清单/详情/新建三子态（插件系统设计 §八 PL-3；评审 §2.3 拆分：画布/
// 运行/segments 归 plugin-run 块）。manifest 即 UI（§8.2 硬纪律）：详情页 I/O 表、
// manifest 展示、权限、依赖全部从 manifest 渲染——本文件零插件 id/名称硬编码。
// hash 子状态：#plugins 清单 / ?d=<id> 详情 / ?new=1 新建（&seed=<id> 预选首插件）。
var PG={list:[],skipped:[],byId:{},filter:'',mode:'list',check:{},err:''};
// 平台权限词表释义（core.plugins.manifest.PERMISSIONS §7.1——平台词表非插件文案）
var PG_PERM={'fs:read':'读输入文件（workspace 与 inputs 路径）','fs:write:tmp':'写临时目录','fs:write:output':'写产物目录','net:none':'零外联','net:http':'允许 HTTP 出网（安装时需明确批准）','exec:subprocess':'可启动子进程（安装时需明确批准）'};
function pgKINDS(){return{source:'输入',process:'处理',sink:'输出'};}
function pgKindIcon(kind){return kind==='source'?'download':kind==='sink'?'publish':'settings';}
function pgName(m){return (m&&m.name&&m.name.zh)||(m&&m.id)||'';}
function pgDesc(m){return (m&&m.description&&m.description.zh)||'';}
// UIX #5：卡片描述只留用户价值句——manifest desc 倾倒工程术语（chat_policed(task=…)、
// MISSING_DEP、JSON anchors、文件路径等）对非工程用户是噪音。取首个句末/换行前的
// 短句，剥代码片段与括号术语，限长；详情页 pgDesc 原文照旧（工程用户可看全）。
function pgDescBrief(m){
var s=pgDesc(m).replace(/\r/g,'');
s=s.split(/[\n。；;]/)[0]||s;                       // 首句（价值概述通常在第一句）
s=s.replace(/`[^`]*`/g,'').replace(/\[[^\]]*\]\([^)]*\)/g,''); // 代码片段+markdown 链接
s=s.replace(/\([^)]*(task=|JSON|dep|node_id|v1\s*契约)[^)]*\)/gi,''); // 纯工程术语括号
s=s.replace(/\b(MISSING_DEP|JSON\s+anchors?|frontmatter|artifacts?|config\.[a-z_.]+)\b/gi,'');
s=s.replace(/\s{2,}/g,' ').replace(/^[，,、\s]+|[，,、\s]+$/g,'').trim();
if(s.length>52)s=s.slice(0,52).replace(/[，,、\s]\S*$/,'')+'…';
return s||'见详情';}
function pgIoSummary(m){
var a=Object.keys((m&&m.inputs)||{}).map(function(k){return m.inputs[k].type;});
var b=Object.keys((m&&m.outputs)||{}).map(function(k){return m.outputs[k].type;});
return (a.join('+')||'—')+' → '+(b.join('+')||'—');
}
function pgIoRows(m){
var rows=[];
Object.keys((m&&m.inputs)||{}).forEach(function(k){var p=m.inputs[k]||{};rows.push(['in',k,p.type||'',p.required===false?'输入 · 可选':'输入 · 必需']);});
Object.keys((m&&m.outputs)||{}).forEach(function(k){rows.push(['out',k,(m.outputs[k]||{}).type||'','输出']);});
return rows;
}
// manifest 语法着色（行级解析；esc 先行——注入面只过 esc，本函数只加 span）
function pgHi(json){
return esc(json).split('\n').map(function(l){
var m=l.match(/^(\s*)&quot;([^&]+)&quot;:(\s)(.*)$/);
if(!m)return l;
var v=m[4],s=v.match(/^(&quot;.*&quot;)(,?)$/);
return m[1]+'<span class="pg-k">&quot;'+m[2]+'&quot;</span>:'+m[3]+(s?'<span class="pg-s">'+s[1]+'</span>'+s[2]:v);
}).join('\n');
}
// 契约兼容判定（core.plugins.types.types_compatible 前端镜像：完全相等才兼容）
function pgTypeCompat(a,b){return typeof a==='string'&&typeof b==='string'&&a===b;}
// 流水线静态契约校验（core.plugins.manifest.validate_pipeline_contract 前端镜像，
// 四规则同语义：唯一非空 id / source 仅开头 / sink 仅结尾 / 必需输入端口须由更早
// 节点供给）——新建页保存前标红阻止，非法顺序不发生任何请求（评审 §2.1「契约校验前置」）
function pgValidateChain(nodes){
var errs=[],seen={},i,n=nodes?nodes.length:0;
if(!n){errs.push('流水线至少需要一个节点');return errs;}
for(i=0;i<n;i++){
var id=nodes[i].id;
if(!id||!String(id).trim())errs.push('节点['+i+'] 缺少非空 id');
else if(seen[id])errs.push('节点 id 重复: '+id+'（workspace 按 node_id 存取，重复会互相覆盖）');
else seen[id]=1;
}
for(i=0;i<n;i++){
var m=nodes[i].plugin;
if(!m)continue;
var label=(nodes[i].id&&nodes[i].id!==m.id)?nodes[i].id+'（'+m.id+'）':(nodes[i].id||('#'+i));
if(m.kind==='source'&&i!==0)errs.push('节点['+i+'] '+label+' 是 source，只能位于流水线开头');
if(m.kind==='sink'&&i!==n-1)errs.push('节点['+i+'] '+label+' 是 sink，只能位于流水线结尾');
if(i===0)continue;
var outs=[];
for(var j=0;j<i;j++){var pm=nodes[j]&&nodes[j].plugin;if(!pm)continue;Object.keys(pm.outputs||{}).forEach(function(k){outs.push(pm.outputs[k].type);});}
Object.keys(m.inputs||{}).forEach(function(pk){
var p=m.inputs[pk]||{};
if(p.required===false)return;
var fed=false;
for(var t=0;t<outs.length;t++){if(pgTypeCompat(outs[t],p.type)){fed=true;break;}}
if(!fed)errs.push('节点['+i+'] '+label+' 必需输入端口 '+pk+'（type='+p.type+'）未被任何更早节点的输出供给');
});
}
return errs;
}
async function pgLoad(force){
if(PG.list.length&&!force)return;
try{
var d=await getJSON('/api/plugins');
PG.list=d.plugins||[];PG.skipped=d.skipped||[];PG.byId={};PG.err='';
PG.list.forEach(function(it){PG.byId[it.manifest.id]=it.manifest;});
}catch(err){PG.list=[];PG.skipped=[];PG.byId={};PG.err=err.message;toast('加载插件清单失败：'+err.message,ER);}
}
async function pgCheck(id){
try{PG.check[id]=await getJSON(`/api/plugins/${encodeURIComponent(id)}/check`);}
catch(err){PG.check[id]={deps:[],err:err.message};toast('依赖检查端点未接驳（后端批）：'+err.message,WN);}
pgRenderDetail(id);
}
function pgShow(mode){
PG.mode=mode;
$('pg-list-wrap').hidden=mode!=='list';
$('pg-detail-wrap').hidden=mode!=='detail';
$('pg-build-wrap').hidden=mode!=='build';
window.scrollTo({top:0,behavior:'instant'});
}
function pgChips(){
var ks=pgKINDS(),c={all:PG.list.length};
PG.list.forEach(function(it){var k=it.manifest.kind;c[k]=(c[k]||0)+1;});
$('pg-kinds').innerHTML=['all','source','process','sink'].map(function(k){
var v=k==='all'?'':k;
return '<button class="chip'+(PG.filter===v?' is-active':'')+'" data-pgkind="'+v+'">'+(k==='all'?'全部':ks[k])+'<span class="chip-count">'+(c[k]||0)+'</span></button>';
}).join('');
}
function pgCard(it){
var m=it.manifest,ks=pgKINDS(),ic=pgKindIcon(m.kind);
return '<article class="pg-card" data-pgopen="'+esc(m.id)+'" tabindex="0" role="button">'+
'<div class="pg-top"><span class="pg-glyph">'+I(ic)+'</span>'+
'<span class="pg-topmain"><span class="pg-name">'+esc(pgName(m))+'</span><span class="pg-vendor">'+esc(m.id)+' · v'+esc(m.version)+'</span>'+
(it.source==='user'?'<span class="pg-src user">用户装</span>':'<span class="pg-src">内置</span>')+'</span>'+
'<span class="badge '+(m.uses_ai?'running':'pass')+'" title="'+(m.uses_ai?'声明 uses_ai：AI 由平台受管注入':'契约门全过')+'">'+(m.uses_ai?'AI':'就绪')+'</span></div>'+
'<p class="pg-desc" title="'+esc(pgDesc(m))+'">'+esc(pgDescBrief(m))+'</p>'+
'<div class="pg-foot"><span class="badge queued">'+esc(ks[m.kind]||m.kind)+'</span><span class="pg-io">'+esc(pgIoSummary(m))+'</span></div></article>';
}
function pgRenderList(){
pgChips();
var L=PG.list.filter(function(it){return !PG.filter||it.manifest.kind===PG.filter;});
// 复核 medium-5：有跳过目录时不再宣称「全部过契约门」（自相矛盾）；加载失败
// 不误导成「用户没放插件」——空态文本区分 服务错误 vs 真空态。
$('pg-sub').textContent='已装 '+PG.list.length+' 个'+(PG.skipped.length?' · 跳过 '+PG.skipped.length+' 个（未过契约门）':' · 全部过契约门');
$('pg-grid').innerHTML=L.map(pgCard).join('');
$('pg-grid').hidden=!L.length&&!!PG.list.length;
var empty=$('pg-empty');
empty.hidden=PG.list.length>0;
if(!PG.list.length)$('pg-empty-text').textContent=PG.err?('插件清单加载失败：'+PG.err+'（服务异常或端点不可达——已放目录未被读取，请稍后重试）'):(PG.skipped.length?('有 '+PG.skipped.length+' 个目录未过契约门：'+PG.skipped.map(function(s){return (String(s.dir||'').split('/').pop()||'（目录）')+'——'+s.reason;}).join('；')):'把插件目录放进插件区（manifest.json 六必需键齐全）后点「重扫」；详情页由 manifest 自动生成，无手写文案。');
}
function pgSrow(k,v){return '<div class="pg-srow"><span>'+esc(k)+'</span><span>'+v+'</span></div>';}
function pgRenderDetail(id){
var m=PG.byId[id];
if(!m){pgRenderList();pgShow('list');return;}
var ks=pgKINDS(),ic=pgKindIcon(m.kind);
var ioRows=pgIoRows(m).map(function(r){
return '<tr><td>'+esc(r[1])+'</td><td>'+esc(r[2])+'</td><td>'+esc(r[3])+'</td></tr>';
}).join('');
var caps=(m.permissions||[]).map(function(p){
return '<div class="pg-cap"><span class="pg-cap-i">'+I(PG_PERM[p]?'check':'warning')+'</span><span>'+esc(p)+(PG_PERM[p]?'（'+esc(PG_PERM[p])+'）':'')+'</span></div>';
}).join('')||'<p class="action-hint">无权限声明</p>';
var deps=PG.check[id],depsList=deps&&deps.deps?deps.deps:null;
var depRows=(m.requires||[]).map(function(r){
var d=depsList?depsList.filter(function(x){return r===x.cmd||r.indexOf(x.cmd)===0;})[0]:null;
var st=!depsList?['queued','待检查']:(d&&d.found?['pass',esc(d.path||'已就绪')]:['fail','未找到']);
return '<div class="pg-srow"><span>'+esc(r)+'</span><span class="badge '+st[0]+'">'+st[1]+'</span></div>';
}).join('')||'<p class="action-hint">无外部依赖声明</p>';
$('pg-detail-wrap').innerHTML='<div class="pg-detail"><div class="pg-detailmain">'+
'<div class="card pg-hero"><span class="pg-hero-glyph">'+I(ic)+'</span><div class="pg-heromain"><h1 class="pg-h1">'+esc(pgName(m))+'</h1><div class="pg-vendor">'+esc(m.id)+' · v'+esc(m.version)+'</div><p class="pg-herodesc">'+esc(pgDesc(m)||'（manifest 未带描述）')+'</p></div><span class="badge queued">'+esc(ks[m.kind]||m.kind)+(m.uses_ai?' · AI':'')+'</span></div>'+
'<div class="pg-sec"><h2 class="pg-sec-title">输入 / 输出契约</h2><table class="pg-table"><thead><tr><th>名称</th><th>类型</th><th>说明</th></tr></thead><tbody>'+(ioRows||'<tr><td colspan="3" class="action-hint">无端口</td></tr>')+'</tbody></table></div>'+
'<div class="pg-sec"><h2 class="pg-sec-title">manifest.json</h2><div class="pg-manifest">'+pgHi(JSON.stringify(m,null,2))+'</div></div>'+
'</div><div class="pg-side">'+
'<div class="card pg-sidecard">'+pgSrow('版本',esc(m.version))+pgSrow('类型',esc(ks[m.kind]||m.kind))+pgSrow('运行时',esc((m.runtime||{}).type||'—'))+pgSrow('入口','<span class="pg-mono">'+esc((m.runtime||{}).entry||'—')+'</span>')+((m.runtime||{}).timeout_s?pgSrow('超时',esc(m.runtime.timeout_s)+'s'):'')+'</div>'+
'<div class="card pg-sidecard"><div class="pg-sidecap">权限</div><div class="pg-caps">'+caps+'</div></div>'+
'<div class="card pg-sidecard"><div class="pg-sidecap">依赖检查</div>'+depRows+'<div class="action-row"><button class="btn btn-sm" data-pgcheck="'+esc(m.id)+'">重查依赖</button></div></div>'+
'<button class="btn btn-primary pg-wide" data-pgtobuild="'+esc(m.id)+'">'+I('play')+'用它建流水线</button>'+
'<button class="btn pg-wide" data-pgback>'+I('arrow-left')+'返回清单</button>'+
'</div></div>';
pgShow('detail');
}
function pgBuildNodes(){
var src=null,sink=null,procs=[];
(PG.build.order||[]).forEach(function(id){
var m=PG.byId[id];if(!m)return;
if(m.kind==='source')src=m;else if(m.kind==='sink')sink=m;else procs.push(m);
});
var nodes=[];
// plugin 传 id 字符串而非完整 manifest——后端 plan_pipeline 按 id 从插件区
// 解析 manifest。传对象会被判「缺少 plugin（插件 id）」拒收（2026-11-20 实测：
// UI 形状 REJECTED / id 字符串 ACCEPTED）。
if(src)nodes.push({id:src.id,plugin:src.id});
procs.forEach(function(m){nodes.push({id:m.id,plugin:m.id});});
if(sink)nodes.push({id:sink.id,plugin:sink.id});
return nodes;
}
function pgSlug(name){
var s=String(name||'').toLowerCase().replace(/[^a-z0-9_-]+/g,'-').replace(/^-+|-+$/g,'');
return s||'pl-'+Date.now().toString(36);
}
function pgPickHtml(m){
var on=PG.build.order.indexOf(m.id)>=0;
return '<button class="pg-pick'+(on?' is-on':'')+'" data-pgpick="'+esc(m.id)+'"><span class="pg-pick-glyph">'+I(pgKindIcon(m.kind))+'</span><span class="pg-pick-main"><span class="pg-pick-name">'+esc(pgName(m))+'</span><span class="pg-pick-sub">'+esc(pgIoSummary(m))+'</span></span><span class="pg-check">'+I('check')+'</span></button>';
}
function pgRenderBuild(){
var steps=['source','process','sink'].map(function(k,ix){
var list=PG.list.filter(function(it){return it.manifest.kind===k;});
return '<div class="card pg-step"><div class="pg-step-head"><span class="pg-step-n">'+(ix+1)+'</span><strong>'+['选输入','选处理（可多选，按点击顺序串联）','选输出'][ix]+'</strong><span class="pg-step-kind">kind='+k+'</span></div><div class="pg-step-body"><div class="pg-picks">'+(list.length?list.map(function(it){return pgPickHtml(it.manifest);}).join(''):'<p class="action-hint">暂无此类插件——先到清单确认已装</p>')+'</div></div></div>';
}).join('');
$('pg-build-wrap').innerHTML='<div class="view-head"><div><h1 class="view-title">新建流水线</h1><p class="view-sub">按顺序挑节点：一个输入 → 若干处理 → 一个输出；保存前做静态契约校验</p></div></div>'+
'<div class="pg-steps">'+steps+'</div>'+
'<div class="pg-compat" id="pg-compat"></div>'+
'<div class="action-row pg-build-actions"><input id="pg-build-name" class="input" placeholder="流水线名称（缺省自动生成 id）"><button class="btn" data-pgcancel>取消</button><button class="btn btn-primary" id="pg-save-btn">保存并打开流水线</button></div>';
pgBuildHint();
}
function pgBuildHint(){
var errs=pgValidateChain(pgBuildNodes());
var el=$('pg-compat');
if(el){
el.className='pg-compat'+(errs.length?' pg-compat-err':'');
el.innerHTML='<span class="pg-compat-i">'+I(errs.length?'warning':'check')+'</span><span>'+(errs.length?('契约未满足：'+esc(errs.join('；'))+' —— 修正后再保存（保存按钮已锁定）。'):'契约提示：每个节点的必需输入端口须由更早节点的输出供给（类型完全相等才兼容）；把消费方放到它的供给方之前，这里会标红并阻止保存。')+'</span>';
}
var save=$('pg-save-btn');
if(save)save.disabled=errs.length>0;
return errs;
}
async function pgBuildSave(){
var errs=pgValidateChain(pgBuildNodes()); // 前端阻止：非法顺序不发生任何请求
if(errs.length){toast('契约校验未过：'+errs[0],ER);return;}
var name=$('pg-build-name').value.trim(),pid=pgSlug(name);
try{
await postJSON('/api/pipelines',{id:pid,name:name||pid,nodes:pgBuildNodes(),confirm:true});
toast('流水线已保存：'+pid,OK);
location.hash='#plugin-pipeline?id='+encodeURIComponent(pid);
}catch(err){toast('保存失败：'+err.message,ER);}
}
async function pgEnter(params){
// FEAT-5 骨架屏：清单在途时网格先画骨架卡（首次进入 PG.list 空即数据未到；重访有缓存不闪）
if(!PG.list.length&&!PG.err){$('pg-grid').innerHTML=skelCards(4);$('pg-grid').hidden=false;$('pg-empty').hidden=true;}
await pgLoad();
var d=params.get('d'),seed=params.get('seed')||'';
if(params.get('new')!=null){
PG.build={order:(seed&&PG.byId[seed])?[seed]:[]};
pgRenderBuild();pgShow('build');
return;
}
if(d)pgRenderDetail(d);
else{pgRenderList();pgShow('list');}
}
// 路由入口（原 renderRoute plugins 分支 `await pgEnter(route.params)` 迁入；
// return 透传 Promise——renderRoute 的 await 语义与原分支逐字等价）
VAPI.plugins={enter:function(route){return pgEnter(route.params);}};
function bindPlugins(){
$('pg-kinds').addEventListener('click',function(e){
var c=e.target.closest('[data-pgkind]');
if(!c)return;
PG.filter=c.getAttribute('data-pgkind')||'';
pgRenderList();
});
$('pg-grid').addEventListener('click',function(e){
var c=e.target.closest('[data-pgopen]');
if(c)location.hash='#plugins?d='+encodeURIComponent(c.getAttribute('data-pgopen'));
});
// UIX-3 键盘可达：插件卡 role=button tabindex=0 的键激活等价物（Enter/Space 开详情）
$('pg-grid').addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key!=='Enter'&&e.key!==' ')return;
var c=e.target.closest('[data-pgopen]');
if(c){e.preventDefault();location.hash='#plugins?d='+encodeURIComponent(c.getAttribute('data-pgopen'));}
});
$('pg-refresh-btn').addEventListener('click',async function(){
this.disabled=true;
try{
await postJSON('/api/plugins/refresh',{confirm:true}); // 重扫（正典 §十二；v1 refresh ≡ 全量重扫）
}catch(err){toast('重扫端点未接驳（后端批），改用清单直读：'+err.message,WN);}
await pgLoad(true);
pgRenderList();
this.disabled=false;
toast('已重扫插件目录：已装 '+PG.list.length+' 个'+(PG.skipped.length?' · 跳过 '+PG.skipped.length+' 个':''),PG.skipped.length?WN:OK);
});
$('pg-new-btn').addEventListener('click',function(){location.hash='#plugins?new=1';});
// FEAT-5 空态引导：真空态「你可以做什么」双 CTA（重扫=把目录放进插件区后的确认动作）
$('pg-empty-new').addEventListener('click',function(){location.hash='#plugins?new=1';});
$('pg-empty-rescan').addEventListener('click',function(){$('pg-refresh-btn').click();});
$('pg-detail-wrap').addEventListener('click',function(e){
var b=e.target.closest('[data-pgback]');
if(b){location.hash='#plugins';return;}
var c=e.target.closest('[data-pgcheck]');
if(c){pgCheck(c.getAttribute('data-pgcheck'));return;}
var t=e.target.closest('[data-pgtobuild]');
if(t)location.hash='#plugins?new=1&seed='+encodeURIComponent(t.getAttribute('data-pgtobuild'));
});
$('pg-build-wrap').addEventListener('click',function(e){
var p=e.target.closest('[data-pgpick]');
if(p){
var id=p.getAttribute('data-pgpick'),ix=PG.build.order.indexOf(id);
if(ix>=0)PG.build.order.splice(ix,1);else PG.build.order.push(id);
pgRenderBuild();
return;
}
if(e.target.closest('[data-pgcancel]')){location.hash='#plugins';return;}
if(e.target.closest('#pg-save-btn'))pgBuildSave();
});
}
bindPlugins();
// @endview

// @view:plugin-run
// 插件系统·画布/运行/segments（PL-3 + 评审 §二 G-1/G-2/G-3）。画布两形态：
// #plugin-pipeline?id=<pid>（流水线定义+运行按钮，hash 别名入本视图）/
// #plugin-run?run=<rid>（运行态：节点进度+日志+产物）；裸 #plugin-run=流水线清单。
// G-1 低置信告警+复读标记+[▶] 听原声、G-2 逐段编辑（落 edited 副本，原始不覆盖）、
// G-3 ranges 增删——segments/audio 三端点 PL-6 批已接驳（GET/POST segments
// 编辑面 + audio 裁段原声；POST 走精确路径 /api/pipelines/runs/segments +
// body run_id，PL-3 先例）。
// AI-3 重生成（2026-11-21，裁决三件套最后一件）：每条 range 与成稿旁 [🔄]——
// POST /api/pipelines/runs/<run_id>/regenerate（step ks/aw，feedback 可选改进
// 要求）→ job 面轮询 → 重拉 runs+segments；旧版后端自动归档 outputs.vN。
var PR={mode:'',pipeId:'',def:null,runId:'',jobId:'',timer:null,t0:0,steps:[],status:'',error:'',artifacts:[],segs:null,ranges:null,edits:{},editIdx:-1,rngDel:{},rngAdd:{},pipes:[],miss:0,hasSegs:false,hasArticle:false,awStatus:'',verdicts:{},regen:0,regenOpen:'',fail:''};
// hasSegs 门控（复核 medium-4）：链上存在 segments 型输出端口才挂载转写编辑面板
// ——判定数据全部来自 manifest（def.nodes 联表 / runs 读面 plugins 输出表），
// 「manifest 即 UI」同纪律；无 segments 的链（如 csv 导出）跑完不再被套上转写面板。
function prChainHasSegs(nodes){
return (nodes||[]).some(function(n){
var o=((n&&n.plugin)||{}).outputs||{};
return Object.keys(o).some(function(k){return o[k]&&o[k].type==='segments';});
});
}
// 读面回落（GET runs → PR）：verdicts 归并 + 成稿端口是否存在（AI-1 批）。
// hasArticle 双源判定：链上 manifest 输出类型（「manifest 即 UI」同纪律）或
// 读面 ai_verdicts 有 article 端口——节点被卸载时 manifest 表可能缺项，读面兜底。
function prApplyVerdicts(d,nodes){
PR.verdicts=(d&&d.ai_verdicts)||{};
PR.awStatus=prVerdict(PR.verdicts,'article');
PR.hasArticle=prChainHasArticle(nodes)||PR.awStatus!=='';
}
// 纯函数段（pgFmt..pgApplyRanges）不触 DOM——tests/test_plugins_ui.py node 直跑
function pgFmt(sec){
sec=Math.max(0,Math.floor(+sec||0));
var h=Math.floor(sec/3600),m=Math.floor(sec%3600/60),s=sec%60;
function p2(n){n=String(n);return n.length<2?'0'+n:n;}
return (h?h+':':'')+p2(m)+':'+p2(s);
}
function pgFmtPair(a,b){return pgFmt(a)+' – '+pgFmt(b);}
// G-1：低置信段（faster-whisper 行业信号：avg_logprob<-1.0 或 no_speech_prob>0.6）
function pgLowConf(seg){
return (seg.avg_logprob!=null&&seg.avg_logprob<-1)||(seg.no_speech_prob!=null&&seg.no_speech_prob>0.6);
}
// G-1：相邻段文本重复指数集（复读循环/疑似幻听的典型特征→标红提示）
function pgDupSet(segs){
var dup={},prev='';
(segs||[]).forEach(function(s,i){
var t=String(s.text||'').replace(/\s+/g,'');
if(t&&t===prev){dup[i]=1;dup[i-1]=1;}
prev=t;
});
return dup;
}
// G-2：编辑落「edited 副本」——原始段对象零触碰（下游 key-segment 优先读 edited）
function pgApplyEdits(segs,edits){
return (segs||[]).map(function(s,i){
return edits[i]==null?s:Object.assign({},s,{text:edits[i],edited:true});
});
}
// G-3：ranges 增删——del 是下标删除集，add 是追加数组
function pgApplyRanges(ranges,del,add){
return (ranges||[]).filter(function(r,i){return !del[i];}).concat(add||[]);
}
// ④ AI 产物裁决态徽章（AI-1 批 2026-11-21，正典=AI 产物裁决机制设计 §4.1）。
// draft=「AI 建议」琥珀（**提醒不是警告**：产物可用，只是未经人确认）/ adopted=
// 无徽章 / discarded=「已弃用」灰。纯字符串函数（不触 DOM，node 直测）。
// 注意 draft 走 .badge.warn（琥珀）而非 .badge.failed——draft 从不代表出错。
function prStBadge(st,draftText){
if(st==='draft')return '<span class="badge warn" title="AI 建议：可用但未经人工确认——可采纳为正式结果，或弃用">'+esc(draftText||'AI 建议')+'</span>';
if(st==='discarded')return '<span class="badge archived" title="已弃用：人工否定，下游跳过">已弃用</span>';
return '';
}
// ranges 标题徽章：「AI 建议 N 段」——N 只数显式 draft 态（无 status 的旧稿不计，
// 不把「未知」冒充「建议」）；全非 draft 且有态 → 「已全部裁决」。
function prRangeTitleBadge(ranges){
var n=0,any=false;
(ranges||[]).forEach(function(r){
if(!r||!r.status)return;
any=true;
if(r.status==='draft')n++;
});
if(!any)return '';
return n>0?'<span class="badge warn">AI 建议 '+n+' 段</span>':'<span class="badge pass">已全部裁决</span>';
}
// 单条裁决入口（每条旁 ✓/✗）：已终态不出重复入口（adopted 不再出「采纳」）；
// 无 status 的老稿整组不出口（不知道态就无从裁决）。🔄=重新生成（AI-3 批）
// ——**整组重跑**（后端 step 粒度），旧版自动归档可对照；busy=重生成进行中
// （调用方传 PR.regen，纯函数不读全局——node 直测同其余纯函数段）。
function prRngOps(r,i,busy){
var st=r&&r.status,ops='';
if(!st)return '';
ops+='<button class="btn btn-sm" data-rngregen title="重新生成切片（整组重跑，旧版自动归档 outputs.vN 可对照；可填改进要求）"'+(busy?' disabled':'')+'>🔄</button>';
if(st!=='adopted')ops+='<button class="btn btn-sm" data-rngadopt="'+i+'" title="采纳为正式结果">采纳</button>';
if(st!=='discarded')ops+='<button class="btn btn-sm" data-rngdiscard="'+i+'" title="弃用（下游跳过）">弃用</button>';
return ops;
}
// 成稿裁决入口（单产物整稿）：同上不出重复入口；无状态不出入口。🔄 同 AI-3。
function prAwOps(aw,busy){
var st=aw&&aw.status;
if(!st)return '';
return '<button class="btn btn-sm" data-awregen title="重新生成成稿（旧版自动归档可对照；可填改进要求，如「更简洁」）"'+(busy?' disabled':'')+'>🔄</button>'+
(st==='adopted'?'':'<button class="btn btn-sm" data-awadopt title="采纳为正式稿">采纳</button>')+
(st==='discarded'?'':'<button class="btn btn-sm" data-awdiscard title="弃用（下游跳过）">弃用</button>');
}
// 读面聚合（GET runs 的 ai_verdicts={节点id:{端口:态}} → 按端口归并成单值）：
// 全同 → 该态；有分歧 → mixed；无任何节点报该端口 → 空串（不渲染徽章——
// 老 run 的零回归路径）。纯函数，node 直测。
function prVerdict(verdicts,port){
var st='';
Object.keys(verdicts||{}).forEach(function(n){
var p=(verdicts[n]||{})[port];
if(p==null)return;
st=st&&st!==p?'mixed':p;
});
return st;
}
function prChainHasArticle(nodes){
return (nodes||[]).some(function(n){
var o=((n&&n.plugin)||{}).outputs||{};
return Object.keys(o).some(function(k){return o[k]&&o[k].type==='article';});
});
}
function prKindIcon(kind){return kind==='source'?'download':kind==='sink'?'publish':'settings';}
function p2k(n){n=String(n);return n.length<2?'0'+n:n;}
function prStop(){if(PR.timer){clearInterval(PR.timer);PR.timer=null;}}
function prReset(){
prStop();
PR.runId='';PR.jobId='';PR.steps=[];PR.status='';PR.error='';PR.artifacts=[];
PR.segs=null;PR.ranges=null;PR.edits={};PR.editIdx=-1;PR.rngDel={};PR.rngAdd={};PR.hasSegs=false;
PR.hasArticle=false;PR.awStatus='';PR.verdicts={};PR.regen=0;PR.regenOpen='';
$('pr-segs-wrap').hidden=true;$('pr-segs-wrap').innerHTML='';
prPaint();
}
async function prLoadPipes(){
try{
var d=await getJSON('/api/pipelines');
PR.pipes=d.pipelines||d.pipes||[];
PR.fail='';
}catch(err){PR.pipes=[];PR.fail=err.message||'服务未响应';}
}
// P0-3：流水线清单读取失败的重试入口（重载后重绘 pick 面）
function prPipesRetry(){return prLoadPipes().then(prPaint);}
async function prLoadPipe(id){
try{
PR.def=await getJSON(`/api/pipelines/${encodeURIComponent(id)}`);
PR.hasSegs=prChainHasSegs(PR.def&&PR.def.nodes);
PR.hasArticle=prChainHasArticle(PR.def&&PR.def.nodes);
}catch(err){PR.def=null;toast('读取流水线失败：'+err.message,ER);}
}
async function prRun(){
if(!PR.def||!PR.def.nodes||!PR.def.nodes.length){toast('流水线无节点可运行',WN);return;}
var btn=$('pr-run-btn');
btn.disabled=true;
PR.segs=null;PR.ranges=null;PR.edits={};PR.rngDel={};PR.rngAdd={};PR.editIdx=-1;
PR.hasArticle=false;PR.awStatus='';PR.verdicts={};
$('pr-segs-wrap').hidden=true;$('pr-segs-wrap').innerHTML='';
try{
var d=await postJSON('/api/pipelines/run',{id:PR.pipeId,confirm:true});
PR.runId=d.run_id||'';PR.jobId=d.job_id||'';
PR.steps=[];PR.status='running';PR.error='';PR.artifacts=[];PR.t0=Date.now();PR.miss=0;
prPaint();prPoll();
}catch(err){
toast('运行提交失败：'+err.message,ER);
btn.disabled=false;
}
}
function prPoll(){
prStop();
PR.timer=setInterval(async function(){
var d=await prFetchRun();
if(!d)return;
PR.status=d.status||'running';
if(d.steps)PR.steps=d.steps;
if(d.artifacts)PR.artifacts=d.artifacts;
prApplyVerdicts(d,(d.plugins||[]).map(function(p){return {plugin:{outputs:(p.outputs||{})}};}).concat((PR.def&&PR.def.nodes)||[]));
PR.error=d.error||'';
PR.steps.forEach(function(s){if(s.t==null&&PR.t0)s.t=(Date.now()-PR.t0)/1000;});
prPaint();
if(['done','failed','cancelled'].indexOf(PR.status)>=0){
prStop();
var b=$('pr-run-btn');if(b)b.disabled=false;
if(PR.status==='done'){toast('流水线完成 · 产出见「产出物」',OK);if(PR.hasSegs)prLoadSegs();}
else toast('流水线'+(PR.status==='cancelled'?'已取消':'失败')+(PR.error?'：'+PR.error:''),PR.status==='cancelled'?WN:ER);
}
},800);
}
async function prFetchRun(){
try{
if(PR.runId)return await getJSON(`/api/pipelines/runs/${encodeURIComponent(PR.runId)}`);
if(PR.jobId){
var j=await getJSON(`/api/jobs/${encodeURIComponent(PR.jobId)}`);
return j.result||{status:j.status};
}
}catch(err){
PR.miss++;
if(PR.miss===10){prStop();var b=$('pr-run-btn');if(b)b.disabled=false;toast('运行状态端点未接驳（后端批）：'+err.message,WN);}
}
return null;
}
async function prRestore(){
var d=await prFetchRun();
if(d){
PR.status=d.status||'';PR.steps=d.steps||[];PR.artifacts=d.artifacts||[];PR.error=d.error||'';
var pl=(d.plugins||[]).map(function(p){return {plugin:{outputs:(p.outputs||{})}};});
PR.hasSegs=prChainHasSegs(pl);
prApplyVerdicts(d,pl);
prPaint();
if(PR.status==='done'&&PR.hasSegs)prLoadSegs();
else if(['running','queued'].indexOf(PR.status)>=0)prPoll();
}else toast('运行态读取失败（端点未接驳？）',WN);
}
function prNodeList(){
if(PR.def&&PR.def.nodes&&PR.def.nodes.length){
return PR.def.nodes.map(function(n){
var m=n.plugin||{},ins=Object.keys(m.inputs||{}).map(function(k){return (m.inputs[k]||{}).type;}),outs=Object.keys(m.outputs||{}).map(function(k){return (m.outputs[k]||{}).type;});
return {id:n.id,name:n.id,icon:prKindIcon(m.kind),ins:ins.join('+')||'—',outs:outs.join('+')||'—'};
});
}
return PR.steps.map(function(s){return {id:s.step,name:s.step,icon:'flow',ins:'—',outs:'—'};});
}
function prStepOf(id){
for(var i=0;i<PR.steps.length;i++){if(PR.steps[i].step===id)return PR.steps[i];}
return null;
}
function prNodesHtml(){
var L=prNodeList();
if(!L.length)return '<div class="empty" style="padding:24px"><div class="empty-title">尚无节点</div><div class="empty-text">流水线还没有节点。</div></div>';
var fresh=true;
return L.map(function(n,ix){
var st=prStepOf(n.id),cls='pr-node',stText='待运行',bar=0;
if(st&&st.status==='ok'){cls+=' is-done';stText='完成';bar=100;}
else if(st&&st.status==='failed'){cls+=' is-failed';stText='失败';}
else if(st&&st.status==='cancelled'){stText='已取消';}
else if(PR.status==='running'&&fresh){cls+=' is-running';stText='运行中';fresh=false;}
var arrow=ix<L.length-1?'<span class="pr-arrow">'+I('arrow-right')+'</span>':'';
return '<div class="'+cls+'"><div class="pr-node-io"><span>in</span><span title="'+esc(n.ins)+'">'+esc(n.ins)+'</span><span title="'+esc(n.outs)+'">'+esc(n.outs)+'</span></div>'+
'<div class="pr-node-body"><span class="pr-node-icon">'+I(n.icon)+'</span><span class="pr-node-main"><span class="pr-node-name" title="'+esc(n.name)+'">'+esc(n.name)+'</span><span class="pr-node-st">'+stText+'</span></span></div>'+
'<div class="pr-node-bar"><i style="width:'+bar+'%"></i></div></div>'+arrow;
}).join('');
}
function prLogsHtml(){
if(!PR.steps.length)return '<div class="pr-log"><span class="pr-log-t">—</span><span class="pr-log-i">'+I('clock')+'</span><span class="pr-log-msg">'+(PR.status==='running'?'已提交，等待状态端点…':'点「运行」开始')+'</span></div>';
var rows=PR.steps.map(function(s,i){
var k=s.status==='ok'?'ok':s.status==='failed'?'err':s.status==='cancelled'?'warn':'run';
var ic=s.status==='ok'?'check':s.status==='failed'?'error':s.status==='cancelled'?'warning':'refresh';
var msg=s.detail||(s.status==='ok'?'完成':s.status||'…');
return '<div class="pr-log '+k+'"><span class="pr-log-t">'+(s.t!=null?pgFmt(s.t):p2k(i+1))+'</span><span class="pr-log-i">'+I(ic)+'</span><span class="pr-log-msg">'+esc('['+s.step+'] '+msg)+'</span></div>';
});
if(PR.error)rows.push('<div class="pr-log err"><span class="pr-log-t">!</span><span class="pr-log-i">'+I('error')+'</span><span class="pr-log-msg">'+esc(PR.error)+'</span></div>');
return rows.join('');
}
function prOutHtml(){
if(PR.status!=='done')return '<div class="empty" style="padding:24px"><div class="empty-title">'+(PR.status==='failed'?'运行失败':'尚无产出')+'</div><div class="empty-text">'+(PR.status==='failed'?'见运行日志定位失败环节。':'运行完成后，产物会在这里预览。')+'</div></div>';
var arts=(PR.artifacts||[]).map(function(a){
var p=typeof a==='string'?a:(a.path||a.name||'');
return '<span class="badge pass" title="'+esc(p)+'">'+esc(String(p).split('/').pop()||p)+'</span>';
}).join(' ')||'<span class="action-hint">无登记产物</span>';
// ④ 成稿状态徽章（AI-1 批）：链上有 article 型输出才出现——标题旁「AI 建议稿」
// 琥珀（draft 可用但未经人确认，不是错误）、「已弃用」灰；adopted 按规范无徽章。
// 裁决入口与 ranges 同语义（采纳/弃用各自不出重复入口）。
var aw='';
if(PR.hasArticle){
	aw='<div class="pr-lines"><div class="pr-line"><span class="pr-ts">成稿</span><span class="pr-tx">'+prStBadge(PR.awStatus,'AI 建议稿')+'</span><span class="pr-seg-ops">'+prAwOps({status:PR.awStatus},PR.regen)+'</span></div>'+(PR.regenOpen==='aw'?'<div class="pr-line">'+prRegenBar('aw')+'</div>':'')+'</div>';
}
var lines='';
if(PR.segs&&PR.segs.length){
lines='<div class="pr-lines">'+PR.segs.slice(0,4).map(function(s){
return '<div class="pr-line"><span class="pr-ts">'+pgFmt(s.start)+'</span><span class="pr-tx">'+esc(s.text)+'</span></div>';
}).join('')+'</div><p class="action-hint">时间戳锚可回跳原处；逐段核对与编辑见下方「转写逐段编辑」。</p>';
}
return '<div class="pr-out">'+arts+aw+lines+'</div>';
}
function prPaint(){
var pick=PR.mode==='pick';
$('pr-pick').hidden=!pick;
if(pick)$('pr-pick').innerHTML=prPipesHtml(); // pick=流水线清单（prPipesHtml 此前未接线，裸 #plugin-run 空白——冒烟发现）
$('pr-flow').hidden=pick;
$('pr-panels').hidden=pick;
$('pr-back-btn').hidden=pick;
$('pr-reset-btn').hidden=pick;
$('pr-run-btn').hidden=PR.mode!=='pipe';
$('pr-title').textContent=PR.mode==='pick'?'流水线':((PR.def&&PR.def.name)?String(PR.def.name):'流水线画布');
$('pr-sub').textContent=pick?(PR.fail?'流水线读取失败':'共 '+PR.pipes.length+' 条已存流水线'):(PR.mode==='run'?'运行 '+PR.runId:(PR.pipeId||''));
var b=$('pr-badge');
b.textContent={running:'运行中',done:'完成',failed:'失败',cancelled:'已取消'}[PR.status]||'待运行';
b.className='badge '+({running:'running',done:'done',failed:'failed'}[PR.status]||'queued');
var ob=$('pr-out-badge');
ob.textContent=PR.status==='done'?'已生成':'未生成';
ob.className='badge '+(PR.status==='done'?'done':'queued');
$('pr-flow').innerHTML=prNodesHtml();
$('pr-logs').innerHTML=prLogsHtml();
$('pr-out').innerHTML=prOutHtml();
}
function prPipesHtml(){
if(!PR.pipes.length)return (PR.fail?loadFailHTML('流水线列表',PR.fail,'prPipesRetry'):'<div class="empty"><div class="empty-icon">'+I('flow')+'</div><div class="empty-title">暂无流水线</div><div class="empty-text">到「插件」清单新建一条（输入 → 处理 → 输出），保存后在这里运行。</div><button class="btn btn-primary" data-prnew>去新建</button></div>');
return '<div class="pr-pipes">'+PR.pipes.map(function(p){
var n=(p.nodes||[]).length;
return '<button class="pr-pipe" data-propen="'+esc(p.id)+'"><span class="pr-pipe-i">'+I('flow')+'</span><span class="pr-pipe-main"><span class="pr-pipe-name">'+esc(p.name||p.id)+'</span><span class="pr-pipe-sub">'+esc(p.id)+' · '+n+' 节点</span></span><span class="pr-pipe-go">'+I('play')+'</span></button>';
}).join('')+'</div>';
}
async function prLoadSegs(force){
if(!PR.runId||!PR.hasSegs||(PR.segs!=null&&!force))return; // 无 segments 链不挂载转写面板（复核 medium-4）
try{
var d=await getJSON(`/api/pipelines/runs/${encodeURIComponent(PR.runId)}/segments`);
PR.segs=d.segments||[];PR.ranges=d.ranges||[];
prPaintSegs();
}catch(err){
$('pr-segs-wrap').hidden=false;
$('pr-segs-wrap').innerHTML='<div class="card pr-panel"><div class="pr-phead"><h3 class="pr-ptitle">转写编辑（segments / ranges）</h3><span class="badge queued">无转写产物</span></div><div class="pr-pbody"><p class="action-hint">该运行没有可编辑的转写段落（链上无转写节点、运行早停或已被清理）。'+esc(err.message||'')+'</p></div></div>';
}
}
function prSegRow(s,i,dup){
var edit=PR.edits[i]!=null,low=pgLowConf(s),editing=PR.editIdx===i;
var txt=edit?PR.edits[i]:s.text;
var flags=(low?'<span class="pr-flag" title="低置信（avg_logprob<-1.0 或 no_speech_prob>0.6），建议 [▶] 核对">'+I('warning')+'</span>':'')+(dup[i]?'<span class="pr-flag pr-flag-dup" title="与相邻段文本重复（疑似复读/幻听）">复</span>':'')+(edit?'<span class="badge pass">已改</span>':'');
var body=editing?'<input class="input pr-seg-in" id="pr-seg-in" value="'+esc(txt)+'" data-editin="'+i+'"><span class="pr-seg-ops"><button class="btn btn-sm btn-primary" data-saveedit="'+i+'">存</button><button class="btn btn-sm" data-canceledit>取消</button></span>'
:'<span class="pr-seg-text">'+esc(txt)+'</span><span class="pr-seg-ops"><button class="btn btn-sm" data-playseg="'+i+'" title="听原声（裁段音频）">▶</button><button class="btn btn-sm" data-editseg="'+i+'">编辑</button>'+(PR.ranges!=null?'<button class="btn btn-sm" data-addrng="'+i+'"'+(PR.rngAdd[i]?' disabled':'')+'>+段</button>':'')+'</span>';
return '<div class="pr-seg'+(edit?' is-edited':'')+(low?' is-low':'')+(dup[i]?' is-dup':'')+'"><span class="pr-seg-ts">'+pgFmt(s.start)+'</span>'+body+flags+'</div>';
}
function prRangesHtml(){
if(PR.ranges==null)return '';
if(!PR.ranges.length&&!Object.keys(PR.rngAdd).length)return '<p class="action-hint">无切片 ranges（切片节点跑完后出现；也可在下表从 segments 勾选加入）。</p>';
var rows=PR.ranges.map(function(r,i){
if(PR.rngDel[i])return '';
// ④ 裁决态（AI-1 批）：每条旁徽章 + 采纳/弃用入口。无 status 的老稿不出徽章
// 也不出入口（不知道态就无从裁决——裁决端点自会按产物现状盖态）。
	return '<div class="pr-rng"><span class="pr-seg-ts">'+pgFmtPair(r.start,r.end)+'</span>'+(r.label?'<span class="pr-tx">'+esc(r.label)+'</span>':'')+prStBadge(r.status)+'<span class="pr-seg-ops">'+prRngOps(r,i,PR.regen)+'</span><button class="btn btn-sm" data-delrng="'+i+'" title="从 ranges 移除（落 ranges.edited）">×</button></div>';
}).join('');
var adds=Object.keys(PR.rngAdd).map(function(k){var a=PR.rngAdd[k];return '<div class="pr-rng is-add"><span class="pr-seg-ts">'+pgFmtPair(a.start,a.end)+'</span><span class="badge pass">新增</span></div>';}).join('');
return '<div class="pr-rngs">'+rows+adds+'</div>';
}
function prPaintSegs(){
if(PR.segs==null)return;
var dup=pgDupSet(PR.segs),cap=200,n=Object.keys(PR.edits).length;
var rows=PR.segs.slice(0,cap).map(function(s,i){return prSegRow(s,i,dup);}).join('');
var note=PR.segs.length>cap?'<p class="action-hint">仅显示前 '+cap+' 段（共 '+PR.segs.length+' 段）。</p>':'';
$('pr-segs-wrap').hidden=false;
$('pr-segs-wrap').innerHTML='<div class="card pr-panel"><div class="pr-phead"><h3 class="pr-ptitle">切片 ranges</h3>'+prRangeTitleBadge(PR.ranges)+'<span class="badge queued">可增删</span></div><div class="pr-pbody">'+prRegenBar('ks')+prRangesHtml()+'</div></div>'+
'<div class="card pr-panel"><div class="pr-phead"><h3 class="pr-ptitle">转写逐段编辑</h3><span class="badge '+(n?'pass':'queued')+'">'+(n?'已改 '+n+' 段':'未修改')+'</span><button class="btn btn-sm btn-primary" data-segsave>保存编辑</button></div><div class="pr-pbody pr-segs">'+rows+note+'</div></div>'+
'<p class="action-hint">编辑落 edited 副本（原始转写不覆盖）；低置信标记段建议先 [▶] 听原声核对再改。</p>';
}
// ⑤ 裁决动作（AI-1 批契约 §3.19）：adopt/discard 两端点同形——POST 后重拉
// runs 读面（ai_verdicts 与 ranges 的 status 都是同一份生效文档的回读，避免
// 前端自算态与后端分叉）。indices 缺省=全集；step 取 ks 或 aw。
async function prAdjudicate(action,step,indices){
if(!PR.runId)return;
var body={step:step,confirm:true};
if(indices!=null)body.indices=indices;
try{
var d=await postJSON(`/api/pipelines/runs/${encodeURIComponent(PR.runId)}/${action}`,body);
toast((action==='adopt'?'已采纳':'已弃用')+'（'+(d.changed||0)+'/'+(d.total||0)+' 项）',OK);
if(PR.hasSegs)await prLoadSegs(true);
var rd=await prFetchRun();
if(rd)prApplyVerdicts(rd,(rd.plugins||[]).map(function(p){return {plugin:{outputs:(p.outputs||{})}};}).concat((PR.def&&PR.def.nodes)||[]));
	if(PR.hasArticle||step==='aw')prPaint();
	else prPaintSegs();
	}catch(err){toast((action==='adopt'?'采纳':'弃用')+'失败：'+err.message,WN);}
}
// 重新生成（AI-3 批 2026-11-21）：🔄 点击 → **行内小输入条**（改进要求可空；
// 不用 window.prompt——自定义弹层体系红线，test_studio_ui 否向锁）→
// POST regenerate（长动作：ks/aw 是 AI 节点，端点提交 job）→ 轮询 jobs 面
// 至终态 → 重拉 runs（ai_verdicts）+ segments。PR.regen 置位期间禁用全部 🔄
// （防重复提交）；PR.regenOpen 记开条态（ks/aw 单开，输入框 id 唯一）。
function prRegenBar(step){
if(PR.regenOpen!==step)return '';
var what=step==='ks'?'切片':'成稿';
return '<div class="pr-rng is-add" style="flex-wrap:wrap;gap:6px">'+
'<span class="badge warn">🔄 重新生成'+what+'</span>'+
'<input class="input pr-seg-in" id="pr-regen-in" style="flex:1;min-width:160px" placeholder="改进要求（可留空，如「更简洁」「保留原话更多」）" data-regenin>'+
'<span class="pr-seg-ops"><button class="btn btn-sm btn-primary" data-regengo="'+step+'"'+(PR.regen?' disabled':'')+'>重新生成</button><button class="btn btn-sm" data-regencancel>取消</button></span>'+
'<span class="action-hint">旧版自动归档（outputs.vN）可对照；新产物为「AI 建议」待重新裁决</span></div>';
}
function prRegenOpen(step){
if(!PR.runId||PR.regen)return;
PR.regenOpen=step;
if(step==='ks'){if(PR.segs!=null)prPaintSegs();}
else prPaint();
var inp=$('pr-regen-in');
if(inp)inp.focus();
}
function prRegenCancel(){
PR.regenOpen='';
prPaint();if(PR.segs!=null)prPaintSegs();
}
async function prRegenGo(step){
if(!PR.runId||PR.regen)return;
var inp=$('pr-regen-in');
var fb=inp?String(inp.value).trim():'';
PR.regenOpen='';
await prRegenSubmit(step,fb);
}
async function prRegenSubmit(step,fb){
var what=step==='ks'?'切片':'成稿';
PR.regen=1;prPaint();if(PR.segs!=null)prPaintSegs();
try{
var d=await postJSON(`/api/pipelines/runs/${encodeURIComponent(PR.runId)}/regenerate`,{step:step,feedback:fb,confirm:true});
toast(what+'重生成已提交（job '+(d.job_id||'')+'）…',OK);
await prRegenPoll(d.job_id,what);
}catch(err){toast(what+'重生成失败：'+err.message,ER);PR.regen=0;prPaint();if(PR.segs!=null)prPaintSegs();}
}
function prRegenPoll(jobId,what){
return new Promise(function(res){
var miss=0;
var t=setInterval(async function(){
try{
var j=await getJSON(`/api/jobs/${encodeURIComponent(jobId)}`);
if(j.status==='done'||j.status==='failed'){
clearInterval(t);PR.regen=0;PR.regenOpen='';
if(j.status==='failed')toast(what+'重生成失败：'+(j.error||''),ER);
else toast(what+'已重生成（旧版归档，新产物为 AI 建议待裁决）',OK);
await prRestore();
if(PR.hasSegs)await prLoadSegs(true);
prPaint();if(PR.segs!=null)prPaintSegs();
res();return;
}
}catch(err){miss++;if(miss>=10){clearInterval(t);PR.regen=0;prPaint();res();return;}}
},800);
});
}
async function prSaveSegs(){
if(PR.segs==null)return;
var body={run_id:PR.runId,segments:pgApplyEdits(PR.segs,PR.edits),ranges:pgApplyRanges(PR.ranges||[],PR.rngDel,Object.keys(PR.rngAdd).map(function(k){return PR.rngAdd[k];})),confirm:true};
try{
await postJSON('/api/pipelines/runs/segments',body);
toast('已保存：segments.edited / ranges.edited（原始不覆盖）',OK);
PR.rngAdd={};PR.rngDel={};
prPaintSegs();
}catch(err){toast('保存失败：'+err.message,WN);}
}
function prPlay(i){
var s=PR.segs&&PR.segs[i];
if(!s)return;
var a=$('pr-audio');
a.src=`/api/pipelines/runs/${encodeURIComponent(PR.runId)}/audio?start=${encodeURIComponent(s.start)}&end=${encodeURIComponent(s.end)}`;
a.onerror=function(){toast('裁段音频播放失败（源媒体被移动/删除或 ffmpeg 不可用）',WN);a.onerror=null;};
var p=a.play();
if(p&&p.catch)p.catch(function(){});
}
async function prEnter(params){
prStop();
PR.editIdx=-1;
// 视图入口清转写编辑态（冒烟2 发现）：上一条链的 segments 面板/编辑副本
// 不得残留进本入口——门控（hasSegs）只决定「是否重新挂载」，不负责清旧 DOM。
PR.segs=null;PR.ranges=null;PR.edits={};PR.rngDel={};PR.rngAdd={};
PR.hasArticle=false;PR.awStatus='';PR.verdicts={};PR.regen=0;PR.regenOpen='';
$('pr-segs-wrap').hidden=true;$('pr-segs-wrap').innerHTML='';
var run=params.get('run'),id=params.get('id');
if(run){
PR.mode='run';PR.runId=run;PR.pipeId='';PR.def=null;
prPaint();
await prRestore();
}else if(id){
PR.mode='pipe';PR.pipeId=id;PR.runId='';PR.jobId='';
await prLoadPipe(id);
prPaint();
}else{
PR.mode='pick';PR.pipeId='';PR.runId='';PR.def=null;
await prLoadPipes();
prPaint();
}
}
// 路由入口（原 renderRoute plugin-run 分支 `await prEnter(route.params)` 迁入；
// return 透传 Promise——renderRoute 的 await 语义与原分支逐字等价）
VAPI['plugin-run']={enter:function(route){return prEnter(route.params);}};
function bindPluginRun(){
$('pr-pick').addEventListener('click',function(e){
if(e.target.closest('[data-prnew]')){location.hash='#plugins?new=1';return;}
var b=e.target.closest('[data-propen]');
if(b)location.hash='#plugin-pipeline?id='+encodeURIComponent(b.getAttribute('data-propen'));
});
$('pr-run-btn').addEventListener('click',prRun);
$('pr-reset-btn').addEventListener('click',prReset);
$('pr-back-btn').addEventListener('click',function(){location.hash='#plugins';});
	// ④ 产出物区成稿裁决入口（AI-1 批）：#pr-out 此前只读渲染，本批起承接
	// 采纳/弃用两动作（事件委托与 #pr-segs-wrap 同款，DOM 零新增）；AI-3 批
	// 增 🔄 重新生成（同委托分流：开行内输入条 / 提交 / 取消）。
	$('pr-out').addEventListener('click',function(e){
	var t;
	if(e.target.closest('[data-awadopt]'))prAdjudicate('adopt','aw',null);
	else if(e.target.closest('[data-awdiscard]'))prAdjudicate('discard','aw',null);
	else if(e.target.closest('[data-awregen]'))prRegenOpen('aw');
	else if((t=e.target.closest('[data-regengo]')))prRegenGo(t.getAttribute('data-regengo'));
	else if(e.target.closest('[data-regencancel]'))prRegenCancel();
	});
$('pr-segs-wrap').addEventListener('click',function(e){
var t;
if((t=e.target.closest('[data-playseg]')))prPlay(+t.getAttribute('data-playseg'));
else if((t=e.target.closest('[data-editseg]'))){PR.editIdx=+t.getAttribute('data-editseg');prPaintSegs();}
else if((t=e.target.closest('[data-saveedit]'))){
var i=+t.getAttribute('data-saveedit'),inp=$('pr-seg-in');
if(inp){var v=String(inp.value).replace(/\s+/g,' ').trim();if(v)PR.edits[i]=v;else delete PR.edits[i];}
PR.editIdx=-1;prPaintSegs();
}
else if(e.target.closest('[data-canceledit]')){PR.editIdx=-1;prPaintSegs();}
else if((t=e.target.closest('[data-addrng]'))){
var j=+t.getAttribute('data-addrng'),s=PR.segs&&PR.segs[j];
if(s&&!PR.rngAdd[j])PR.rngAdd[j]={start:s.start,end:s.end};
prPaintSegs();
}
else if((t=e.target.closest('[data-delrng]'))){PR.rngDel[+t.getAttribute('data-delrng')]=1;prPaintSegs();}
	else if((t=e.target.closest('[data-rngadopt]')))prAdjudicate('adopt','ks',[+t.getAttribute('data-rngadopt')]);
	else if((t=e.target.closest('[data-rngdiscard]')))prAdjudicate('discard','ks',[+t.getAttribute('data-rngdiscard')]);
	else if(e.target.closest('[data-rngregen]'))prRegenOpen('ks');
	else if((t=e.target.closest('[data-regengo]')))prRegenGo(t.getAttribute('data-regengo'));
	else if(e.target.closest('[data-regencancel]'))prRegenCancel();
	else if(e.target.closest('[data-segsave]'))prSaveSegs();
	});
$('pr-segs-wrap').addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Enter'&&e.target&&e.target.getAttribute&&e.target.getAttribute('data-editin')!=null){
e.preventDefault();
var btn=$('pr-segs-wrap').querySelector('[data-saveedit]');
if(btn)btn.click();
}
});
	// 重生成输入条 Enter=提交（document 级——条可能在 #pr-out（aw）或
	// #pr-segs-wrap（ks），两容器各自的 keydown 委托只认自己的输入；单开态
	// document.querySelector 取到的即当前条）
document.addEventListener('keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Enter'&&e.target&&e.target.getAttribute&&e.target.getAttribute('data-regenin')!=null){
e.preventDefault();
var go=document.querySelector('[data-regengo]');
if(go)go.click();
}
});
}
bindPluginRun();
// @endview

// @view:prompts
// 提示词库：列表/搜索筛选/编辑器/保存 + 版本页/用法页（设计 §4.1–4.4）+ 使用面板（§4.5）
// + AI 起草面板（§4.6，W3，落子文件 prompts-copilot.js，见块内 // @prompts-copilot 处）。
// 体积：预算 23,000——这份预算管的是本段产物 prompts-core.js（C5 生成两态转给共享块后回落到 21,500 以内，
// 档位不动）。沿革：W2 收官 21,868、W3 两拆后 22,251（档 22,700）；
// **W4 评审修复后 22,830，档位 22,700→23,000**——超出的 130B 全是必要复杂度，没有脂肪可挤：
//   ① pmIoFail（80B）必须定义在本段：调用处是 `.then(fn, pmIoFail)`，实参在点击那一刻同步求值，
//      放进按需装载的 io 段会让导出/导入/起步模板**首点必崩**（真 Chromium 复现）；
//   ② 恢复版本要消费服务端的 warnings（+50B）：旧版本可能带当前规则不允许的字段（如超长标题），
//      不提示会让用户以为没事、接着保存却吃 400。
//   按注档「再超必须拆」核对过：这两处都属于 core 的职责（装载接线 / 版本恢复），拆到别处反而
//   制造跨段引用——正是 ① 要修的病。故这次是**带理由的例外**，不是抬档迁就。
// 同族 prompts-copilot.js 预算 6,300（实测 5,216）/ css 预算 8,000（W4 前置步瘦身后实测 6,636）/
// html.js 预算 4,200（W4 加导入弹窗骨架后实测 4,184）/ prompts-io.js 预算 4,200（W4 三拆：导入 / 导出 /
// 载入起步模板入口，点按钮才装载，两段确认后实测 3,051），五件合计预算 45,700=五档之和、**C5（2026-12-02）
// 实测 39,917**（= 21,435+5,216+3,051+6,172+4,059；生成两态与跳页式挑选退役，css/html.js 同降）。
// 硬门仍是 VIEW_MAX=40,960，不是瓶颈。断言在
// test_volume_five_anchors_with_batch_numbers 与 test_prompts_budget_is_asserted_not_just_commented。
// 画幅芯片（与 core/prompts/generate.RATIO_SIZES 的成像比例一一对应）
var PM_SIZES=["1:1","16:9","9:16"];
// 视图内转义别名（等价 core 的 esc；视图里 34 处调用，省字节）
var E=esc;
var PM_ORIGIN={manual:'手写',ai:'AI 起草',history:'历史存入',import:'导入',seed:'模板'};
// 编辑器状态只有三种一致态：未选中（sel 空、rec 为 null）／草稿（sel 空、rec 为 null、
// draft 真）／已载回（sel=rec.id，rec=完整记录）；其余组合都是详情读取在途的瞬态（sel 已
// 指向新记录、rec 与表单还是旧的），这一窗口 pk() 给 null。草稿不进 rec，由 pk() 现造。
// gen=导航代际（op/nw 开始时 +1，await 之后核对）；seq=列表请求序号（只认最后一次响应）；
// ai=这份草稿的正文来自 AI 起草的采纳（空白草稿才记；保存时据此写 source.origin=ai）。
var PM={items:[],sel:'',q:'',kind:'all',star:false,tag:'',fail:'',loaded:false,rec:null,draft:false,tab:'ver',diff:0,gen:0,seq:0,busy:false,rsLock:0,ai:0};
// W3 视图两拆（prompts-core/copilot，UIX-3 同款）：core 随 ensureView 首载；AI 起草面板在
// 子文件 prompts-copilot.js，进视图时装载（VAPI.prompts.enter）。幂等 Promise，失败清缓存可重试。
var __pmParts={};
function pmPart(n){
if(!__pmParts[n])__pmParts[n]=__loadScript('assets/views/prompts-'+n+'.js').catch(function(err){delete __pmParts[n];throw err;});
return __pmParts[n];
}
// 子文件装载失败的统一提示。**必须在 core 段**：调用处是 `.then(fn, pmIoFail)`，实参在点击那一刻
// 同步求值——放进被装载的 io 段会让首点抛 ReferenceError（W4 评审真浏览器复现）。
function pmIoFail(){toast('导入导出面板加载失败，请刷新页面重试',ER);}
// 编辑器换对象时通知 AI 起草面板（pe() 调用）。真身在 prompts-copilot.js，装载后覆盖这一份；
// 子文件没装载成时这里是空操作——库本身（列表/编辑器/使用）照常可用。
function aiSync(){}
function pq(){var s='?sort=updated';if(PM.kind!=='all')s+='&kind='+encodeURIComponent(PM.kind);if(PM.star)s+='&starred=1';if(PM.tag)s+='&tag='+encodeURIComponent(PM.tag);if(PM.q.trim())s+='&q='+encodeURIComponent(PM.q.trim());return s;}
async function ld(){
// 重建列表/标签/详情。**有未保存改动时不重绘编辑器**：搜索防抖、筛选切换、
// 星标都会走这里，重绘会把用户正在写的内容换回服务端版本（且不经确认）。
// 列表乱序到达时只认最后一次请求的响应：旧响应会把列表换回旧数据（已删的记录
// 复活），或按旧列表把刚存完的选中项判成「不存在」而跳到别的记录。
var g=++PM.seq;
try{var d=await getJSON('/api/prompts'+pq());if(g!==PM.seq)return;PM.items=d.items||[];PM.fail='';PM.loaded=true;}
catch(err){if(g!==PM.seq)return;PM.fail=err.message||'服务未响应';}
// editing 必须在 await **之后**重算：请求在途时用户可能刚点了「新建」或开始输入，
// 用 await 前的值就会把那个新草稿/新输入冲掉。
var editing=PM.draft||dty(pk());
if(PM.sel&&!PM.items.some(function(r){return r.id===PM.sel;}))PM.sel=editing?PM.sel:'';
if(!PM.sel&&PM.items.length&&!editing)PM.sel=PM.items[0].id;
ph();pl();pt();
if(editing)return;            // 表单/草稿保持原样，用户自己决定保存或放弃
if(PM.sel)await op(PM.sel);else pe(null);
}
function ph(){
var n=PM.items.length,star=PM.items.filter(function(r){return r.starred;}).length,sub=$('pm-sub');
if(sub)sub.textContent=n?'共 '+n+' 条'+(star?' · 常用 '+star:''):'把一个好写法存下来，下次改两个词就能用。';
}
var ss=slotsOf;   // C5：变量槽口径归 core（与共享块同一份）

function pl(){
var box=$('pm-list');if(!box)return;
if(PM.fail){box.innerHTML='<div class="pm-empty"><div class="pm-et">读列表失败</div><p class="pm-ex">'+E(PM.fail)+'</p><button class="btn" data-pmretry="1">重试</button></div>';return;}
if(!PM.loaded){box.setAttribute('aria-busy','true');box.innerHTML='<div class="skel" aria-hidden="true">'+skelRows(4)+'</div>';return;}
box.removeAttribute('aria-busy');
if(!PM.items.length){
var hasFilter=PM.q.trim()||PM.kind!=='all'||PM.star||PM.tag;
box.innerHTML='<div class="pm-empty"><div class="pm-et">'+(hasFilter?'没有匹配的结果':'还没有提示词')+'</div><p class="pm-ex">'+(hasFilter?'换个词，或清除筛选':'存下常用写法；右侧「AI 起草」可让 AI 先写一版。')+'</p>'+(hasFilter?'<button class="btn" data-pmclear="1">清除筛选</button>':'<button class="btn" data-pmseed="1">载入起步模板</button>')+'</div>';return;}
box.innerHTML=PM.items.map(function(r){
// 列表项是投影（无 versions/body）：版本号与变量名都取服务端给的投影字段
// ——对投影调 cu() 会得到一个空版本（v 为 0、body 为空），于是每行都显示 v0。
var sl=(r.slots||[]).map(function(s){return '<span class="pm-slot">{{'+E(s)+'}}</span>';}).join('');
return '<div class="pm-item'+(r.id===PM.sel?' is-active':'')+'"><button class="pm-main" data-pid="'+E(r.id)+'" aria-pressed="'+(r.id===PM.sel)+'" aria-label="'+E(r.title||'（未命名）')+'"><span class="pm-t">'+E(r.title||'（未命名）')+'</span><span class="pm-x">'+E(r.excerpt||'')+'</span><span class="pm-m"><span>v'+(r.version||0)+'</span>'+sl+'</span></button><button class="pm-star" data-pstar="'+E(r.id)+'" aria-pressed="'+(r.starred?'true':'false')+'" aria-label="'+(r.starred?'取消常用':'设为常用')+'">'+I('star')+'</button></div>';
}).join('');
}
function pt(){
var box=$('pm-tags');if(!box)return;
var g={},order=[];PM.items.forEach(function(r){(r.tags||[]).forEach(function(t){if(g[t]==null){g[t]=0;order.push(t);}g[t]++;});});
if(!order.length){box.innerHTML='';return;}
box.innerHTML=order.map(function(t){return '<button class="pm-tag" data-ptag="'+E(t)+'" aria-pressed="'+(PM.tag===t?'true':'false')+'">'+E(t)+'<b>'+g[t]+'</b></button>';}).join('');
}
function pe(rec,isNew){
var box=$('pm-ebody'),kind=$('pm-kind');if(!box)return;
PM.rec=isNew?null:rec||null;   // 编辑器与版本页共用同一份记录，避免「显示 A 的编辑框、B 的版本」；草稿不进 rec
// 未选中与草稿都不留上一条的页签：草稿没有版本/用法，留着「恢复」会拿空 id 发请求
if(!rec||isNew){var tb=$('pm-tabs');if(tb)tb.hidden=true;$('pm-tp-ver').innerHTML='';$('pm-tp-use').innerHTML='';}
if(!rec){box.innerHTML='<div class="pm-none">从左边选一条提示词，就在这里改。</div>';
 if(kind)kind.hidden=true;
 pu();aiSync();   // 右栏跟着清空：否则取消选中/删除后还停在上一条的填值表单与模型名
 return;}
var c=cu(rec),p=rec.params||{},sl=ss(c.body);
if(kind){kind.hidden=false;kind.textContent=rec.kind==='image'?'图像':'视频';}
var dis=isNew?'':' disabled',lbl=isNew?'取消':'放弃更改',sav=isNew?'新建提示词':'保存为新版本';
function pf(id,lb,ctl){return '<div class="pm-f"><label for="'+id+'">'+lb+'</label>'+ctl+'</div>';}
box.innerHTML='<div class="pm-fields">'
+pf('pm-f-title','标题','<input class="input" id="pm-f-title" maxlength="80" value="'+E(rec.title||'')+'">')
+pf('pm-f-body','提示词正文','<textarea class="input pm-area" id="pm-f-body">'+E(c.body||'')+'</textarea>')
+pf('pm-f-neg','负向','<textarea class="input" id="pm-f-neg">'+E(c.negative||'')+'</textarea>')
+pf('pm-f-size','画幅','<div class="chips" aria-label="画幅">'+PM_SIZES.map(function(s){return '<button class="chip" data-pmsize="'+s+'" aria-pressed="'+(p.size===s?'true':'false')+'">'+s+'</button>'}).join("")+'</div><input type="hidden" id="pm-f-size" value="'+E(p.size||'')+'">')
+pf('pm-f-prof','档案','<select class="input" id="pm-f-prof">'+pmProfOpts(p.profile)+'</select>')
+pf('pm-f-tags','标签','<input class="input" id="pm-f-tags" value="'+E((rec.tags||[]).join('，'))+'">')
+pf('pm-f-notes','备注','<input class="input" id="pm-f-notes" value="'+E(rec.notes||'')+'">')
+'</div><div class="pm-foot"><span class="pm-meta">'+E(PM_ORIGIN[(rec.source||{}).origin]||'手写')+(rec.created_at?' · '+String(rec.created_at).slice(0,10):'')+(isNew?'':' · 当前 v'+c.v)+' <span class="pm-dirty" id="pm-f-dirty" hidden>未保存</span></span><div class="pm-row">'+(isNew?'':'<button class="btn btn-ghost" id="pm-f-del">删除</button>')+'<button class="btn btn-ghost" id="pm-f-reset"'+dis+'>'+lbl+'</button><button class="btn btn-primary" id="pm-f-save"'+dis+'>'+sav+'</button></div></div>';
QA('#pm-ebody .input').forEach(function(el){el.addEventListener('input',prMark);});
pu();aiSync();   // 右栏「使用」跟着编辑器换对象（草稿=空态；已载回=填值表单）；「AI 起草」据此作废属于上一条的打磨候选
}
// 版本页/用法页：数据来自 record，差异本地算
function cu(rec){var v=(rec&&rec.versions)||[];return v.reduce(function(a,x){return !a||x.v>a.v?x:a;},null)||{v:0,body:'',negative:''};}
function df(a,b){
a=String(a||'');b=String(b||'');var i=0,j=0,k=a.length,l=b.length,p='',q='';
while(i<k&&j<l&&a[i]===b[j])p+=a[i++],j++;
while(k>i&&l>j&&a[k-1]===b[l-1])q=a[--k]+q,l--;
var m=(k>i?'<del class="pm-dl">'+E(a.slice(i,k))+'</del>':'')+(l>j?'<ins class="pm-ins">'+E(b.slice(j,l))+'</ins>':'');
return m?'<div class="pm-diff">'+E(p)+m+E(q)+'</div>':'';}
function pmProfOpts(cur){
// 档案下拉选项（数据面=设置面 ai.media.profiles）。**恒有一个空值项**：
// 记录本无 profile 时若不给空选项，浏览器会默认选中第一个档案——未触碰的
// 记录立刻被判成「有改动」，且一保存就把用户没选过的 profile 写进记录。
var pr=(((state.settings||{}).ai||{}).media||{}).profiles||{},ns=Object.keys(pr);
if(cur&&ns.indexOf(cur)<0)ns.unshift(cur);
var empty='<option value="">（不指定档案）</option>';
if(!ns.length)return empty;
return empty+ns.map(function(n){
var q=pr[n]||{};
return '<option value="'+E(n)+'"'+(n===cur?' selected':'')+'>'+E(n)+(q.model?' · '+E(q.model):'')+'</option>';
}).join('');
}
function pd(){
var rec=PM.rec,vb=$('pm-tp-ver'),ub=$('pm-tp-use'),tabs=$('pm-tabs');
tabs.hidden=!rec;if(!rec)return
var c=cu(rec),ver=PM.tab==='ver';
$('pm-ver-n').textContent='('+(rec.versions||[]).length+')';
[['pm-tb-ver',ver],['pm-tb-use',!ver]].forEach(function(p){var el=$(p[0]);el.setAttribute('aria-selected',p[1]?'true':'false');el.tabIndex=p[1]?0:-1;el.classList.toggle('is-active',p[1]);});
if(vb)vb.hidden=!ver;if(ub)ub.hidden=ver;
var h='';
if(ver){
if(c.v>1){var pv=((rec.versions||[]).filter(function(x){return x.v===c.v-1;})[0]);
if(pv){h+='<div class="action-row" style="margin-bottom:8px"><button class="btn" id="pm-ver-diff" aria-expanded="'+(PM.diff?'true':'false')+'">看 v'+pv.v+' → v'+c.v+' 的差异</button></div>';
if(PM.diff)h+=df(pv.body,c.body)||'<p class="action-hint">两版正文相同（差异在负向或参数）。</p>';}}
h+=(rec.versions||[]).slice().sort(function(x,y){return y.v-x.v;}).map(function(x){
return '<div class="pm-vrow"><b>v'+x.v+'</b><span class="pm-vm">'+E((x.message||'')+' · '+String(x.saved_at||'').replace('T',' '))+'</span>'+(x.v===c.v?'<span class="badge">当前</span>':'<button class="btn btn-ghost" data-pmrestore="'+x.v+'">恢复</button>')+'</div>';}).join('');
if(vb)vb.innerHTML=h;
}else if(ub){
var s=rec.stats||{},a=+s.previewed||0,b2=+s.adopted||0;
// §4.4「按版本的预览/采纳拆行」：只列有计数过的版本（新—旧）；数字来自服务端 stats.versions
var pv=s.versions||{},vr=(rec.versions||[]).filter(function(x){return pv[String(x.v)];}).sort(function(a,b){return b.v-a.v;});
ub.innerHTML='<div class="pm-stats"><div class="pm-stat"><b>'+a+'</b><span>生成预览</span></div><div class="pm-stat"><b>'+b2+'</b><span>存为素材</span></div><div class="pm-stat"><b>'+(a?Math.round(b2/a*100)+'%':'—')+'</b><span>采纳率</span></div></div>'+(vr.length?'<p class="action-hint" style="margin:4px 0 0">按版本</p>'+vr.map(function(x){var c=pv[String(x.v)];return '<div class="pm-vrow"><b>v'+x.v+'</b><span class="pm-vm">预览 '+(c.previewed||0)+' · 采纳 '+(c.adopted||0)+'</span></div>';}).join(''):'')+'<p class="action-hint">'+(s.last_used_at?E(String(s.last_used_at).replace('T',' ')):'还没用过')+'</p>';}
}
// 恢复成功后的短时防抖：版本页按版本号倒序排，恢复成功后列表整体下移一行——双击的
// 第二下（间隔通常 80–250ms，PM.busy 只护到重绘完成的 ~25ms）会落在**上一版的**
// 「恢复」键上，同一屏幕坐标换了目标。400ms 内忽略版本页的恢复点击；直接调用 rs()
// 不受影响（程序化路径没有「点了别的东西」这回事）。
var PM_RS_GUARD_MS=400;
async function rs(v){
var rec=pk(),g=PM.gen;if(!rec||!rec.id||PM.busy)return;
// 恢复会用旧版内容重画编辑器：与切记录/新建同一道确认，先写的半句不能被无确认换掉
PM.busy=true;
try{
if(!await lv())return;
var r=await postJSON('/api/action/prompt_restore',{confirm:true,id:rec.id,version:v});
PM.diff=0;if(g===PM.gen)PM.rec=null;await ld();
PM.rsLock=1;setTimeout(function(){PM.rsLock=0;},PM_RS_GUARD_MS);
var warn=Array.isArray(r.warnings)?r.warnings:[];
// 有告警就不能报「成功」：旧版本可能带着当前规则不允许的字段（如超长标题），
// 照常提示 OK 会让用户以为没事、接着保存却吃 400（W4 评审复现）。
toast('已恢复到 v'+r.version+(r.evicted?'（v'+r.evicted+' 已出列）':'')+(warn.length?'；注意：'+warn.join('；'):''),warn.length?WN:OK);
}catch(e){toast(e.message||'恢复失败',WN);}
finally{PM.busy=false;}
}
function tb(k){PM.tab=k;var el=$('pm-tb-'+k);if(el)el.focus();pd();}
function pmTabKey(e){if(e.key!=='ArrowLeft'&&e.key!=='ArrowRight')return;e.preventDefault();tb(PM.tab==='ver'?'use':'ver');}
function pfv(id){var el=$(id);return el?el.value:'';}
function tp(s){return String(s||'').split(/[，,\n]/).map(function(x){return x.trim();}).filter(Boolean);}
function dty(rec){
// 没有对象、或对象没有 versions（列表投影）：无法判断「有没有改」，按未改处理，否则
// 首次 input 就亮「未保存」、切记录必弹确认。（pk() 只给完整记录或 null，这里兜底的
// 是读取在途的窗口。）
if(!rec||!rec.versions)return false;
var c=cu(rec),p=rec.params||{};
return pfv('pm-f-title')!==(rec.title||'')||pfv('pm-f-body')!==(c.body||'')||pfv('pm-f-neg')!==(c.negative||'')||
pfv('pm-f-size')!==(p.size||'')||pfv('pm-f-prof')!==(p.profile||'')||
JSON.stringify(tp(pfv('pm-f-tags')))!==JSON.stringify(rec.tags||[])||pfv('pm-f-notes')!==(rec.notes||'');
}
function prMark(){
var rec=pk(),dirty=dty(rec);var dab=$('pm-f-dirty'),sv=$('pm-f-save'),rs=$('pm-f-reset');
// 草稿态「取消」恒可用：草稿随时可以丢。按脏污禁用它会让「输入后又删光的空草稿」
// 与「刚新建的空草稿」两个同为空白的态表现不同（一个点不了取消，一个能点）。
if(dab)dab.hidden=!dirty;if(sv)sv.disabled=!dirty;if(rs)rs.disabled=PM.draft?false:!dirty;
}
function pk(){
// 「当前编辑对象」的唯一入口。草稿态给空白草稿（id 为空串，保存即新建）；否则只认已载回
// 且与选中项一致的完整记录（PM.rec，含 versions/params/notes）；未选中与读取在途给
// null。**不回退到列表投影**：投影没有 versions（比脏恒为未改），而且那不是编辑器正在
// 显示的记录——拿它保存/删除会作用到别的记录上。
if(PM.draft)return {id:'',kind:'image',title:'',starred:false,tags:[],notes:'',slots:{},params:{},versions:[{v:1,body:'',negative:''}],source:{origin:'manual'},stats:{previewed:0,adopted:0,last_used_at:''}};
return PM.rec&&PM.rec.id===PM.sel?PM.rec:null;
}
// 离开当前编辑对象（切记录 / 新建）前的唯一一道确认：草稿与有改动的记录都要问
async function lv(){
if(!(PM.draft||dty(pk())))return true;
return askConfirm({title:'放弃更改',message:'还没保存，切走会丢掉。',confirmText:'切走'});
}
// 回到未选中态（丢弃草稿 / 详情读取失败）：三项状态一起复位并重绘
function un(){PM.draft=false;PM.rec=null;PM.sel='';pe(null);pl();}
async function op(id){
var g=++PM.gen;PM.sel=id;pl();
try{var d=await getJSON('/api/prompt?id='+encodeURIComponent(id));
// 响应到达时若其后又切过记录、点过新建：这是过期响应，丢弃——否则编辑器停在旧
// 记录而列表高亮新记录
if(g!==PM.gen||PM.draft)return;
var rec=d.record;rec._neg=d.negative_policy;   // 负向取舍（后端按生效档案的方言判定，§4.3）：使用面板据此给一句说明
PM.rec=rec;var i=PM.items.findIndex(function(r){return r.id===rec.id;});
if(i>=0)PM.items[i]=io(rec);pe(rec);pd();
}catch(err){if(g!==PM.gen||PM.draft)return;un();toast('读取失败：'+err.message,ER);}
}
function io(rec){var c=cu(rec),body=String(c.body||''),ex=body.replace(/\s+/g,' ').trim();
return {id:rec.id,kind:rec.kind,title:rec.title,starred:rec.starred,tags:rec.tags||[],version:c.v,stats:rec.stats||{},updated_at:rec.updated_at,excerpt:ex.length>120?ex.slice(0,119)+'…':ex,_rec:rec};}
async function dl(){
var rec=pk(),g=PM.gen;if(!rec||!rec.id)return;
var ok=await askConfirm({title:'删除提示词',message:'全部版本将被删除。',confirmText:'删除'});
if(!ok)return;
try{await postJSON('/api/action/prompt_delete',{confirm:true,id:rec.id});}
catch(e){toast('删除失败：'+e.message,ER);return;}
// 请求在途时用户已切走或点了新建（代际变了）：不夺回编辑器，只刷新列表
if(g===PM.gen)un();await ld();toast('已删除',OK);
}
async function sv(){
var rec=pk();if(!rec||PM.busy)return;   // 读取在途/未选中：没有正在编辑的对象就不存（更不能替它挑一条）；在途防重：连点的第二下不重复提交
var isNew=!rec.id,g=PM.gen;    // 草稿（id 为空串）按新建走：不带 id、不带 message，首版说明由服务层缺省
function bad(m){toast(m,WN);}
var title=pfv('pm-f-title'),body=pfv('pm-f-body');
if(!title.trim()){bad('标题不能为空');$('pm-f-title').focus();return;}
if(!body.trim()){bad('正文不能为空');$('pm-f-body').focus();return;}
var payload={confirm:true,title:title.trim(),body:body,negative:pfv('pm-f-neg'),tags:tp(pfv('pm-f-tags')),notes:pfv('pm-f-notes')};
if(!isNew){payload.id=rec.id;payload.message='手动修改';}
else if(PM.ai)payload.origin='ai';   // 空白草稿里采纳了 AI 起草的候选：来源记「AI 起草」（§7.2），入库只在这一步
// 总是显式发 params（含空对象）：服务层把「省略 params」当沿用当前版，
// 不显式发就无法清空画幅/档案。
var sz=pfv('pm-f-size').trim(),pf=pfv('pm-f-prof').trim(),params={};
if(sz)params.size=sz;if(pf)params.profile=pf;
payload.params=params;
PM.busy=true;
try{
var r=await postJSON('/api/action/prompt_save',payload);
// 请求在途时用户已切走或点了新建（代际变了）：不夺回编辑器，只刷新列表
if(g===PM.gen){
if(r.id)PM.sel=r.id;
PM.draft=false;
// 存前的 PM.rec 是旧快照：不置空则 ld() 会判「仍有未保存改动」提前返回，
// 于是 toast 说保存成功、界面却还是旧版本（未保存点仍亮、版本页停在旧数）。
PM.rec=null;}
await ld();
toast((isNew?'已新建':'已保存为 v'+r.version)+(r.evicted?'（v'+r.evicted+' 已出列）':''),OK);
}catch(e){bad(e.message||'保存失败');}
finally{PM.busy=false;}
}
async function st(id){
var rec=null;for(var i=0;i<PM.items.length;i++)if(PM.items[i].id===id)rec=PM.items[i];
var want=rec?!(rec.starred===true):true;
try{await postJSON('/api/action/prompt_star',{confirm:true,id:id,starred:want});await ld();}
catch(e){toast('星标失败：'+e.message,ER);}
}
async function nw(){
// 与切记录同一道确认（有草稿或有改动都问），确认后才清空
if(!await lv())return;
// 新建态=选中项置空 + draft，草稿对象由 pk() 给；代际 +1 令在途的详情响应作废
PM.gen++;PM.sel='';PM.draft=true;PM.ai=0;pe(pk(),true);pl();
var t=$('pm-f-title');if(t)t.focus();
}
// 切记录：与新建同一道确认（lv），过了才离开草稿态并载入
async function sw(id){
if(!await lv())return;
PM.draft=false;PM.sel=id;pvReset('');await op(id);   // 换记录：临时面整体复位
}
// 编辑器按钮委托（DOM 每次重绘，故挂在 #pm-editor 上）
function pmEditClick(e){
if(e.target.closest('#pm-f-save')){sv();return;}
var szb=e.target.closest('[data-pmsize]');
if(szb){var h=$('pm-f-size');if(h)h.value=szb.getAttribute('data-pmsize');QA('#pm-ebody [data-pmsize]').forEach(function(x){x.setAttribute('aria-pressed',x===szb?'true':'false');});prMark();return;}
if(e.target.closest('#pm-f-del')){dl();return;}
// 「取消」=丢弃草稿，回到未选中态（不把草稿对象再画一遍：那会多出删除键、保存键被禁）
if(e.target.closest('#pm-f-reset')){if(PM.draft)un();else if(pk())pe(pk());return;}
if(e.target.closest('#pm-tb-ver')){tb('ver');return;}
if(e.target.closest('#pm-tb-use')){tb('use');return;}
if(e.target.closest('#pm-ver-diff')){PM.diff=PM.diff?0:1;pd();return;}
var rb=e.target.closest('[data-pmrestore]');if(rb){if(!PM.rsLock)rs(+rb.getAttribute('data-pmrestore'));return;}
}
function bp(){
on2('pm-new',nw);
// 导入 / 导出 / 载入起步模板（W4，设计 §3.1 F7/F8）在子文件 prompts-io.js：
// 点按钮时才装载（与 material 的 matPart、本视图 copilot 子段同款），库本身不背这份字节。
on2('pm-export',function(){pmPart('io').then(function(){pmExport();},pmIoFail);});
on2('pm-import',function(){pmPart('io').then(function(){pmImportOpen();},pmIoFail);});
var q=$('pm-q');if(q)q.addEventListener('input',function(){clearTimeout(PM.t);PM.t=setTimeout(function(){PM.q=this.value;ld();}.bind(this),220);});
on2('pm-star-chip',function(){PM.star=!PM.star;this.setAttribute('aria-pressed',PM.star?'true':'false');ld();});
var kinds=$('pm-kinds');if(kinds)kinds.addEventListener('click',function(e){
var c=e.target.closest('[data-kind]');if(!c||c.disabled)return;
PM.kind=c.getAttribute('data-kind');QA('#pm-kinds [data-kind]').forEach(function(x){x.setAttribute('aria-pressed',x===c?'true':'false');});ld();});
var list=$('pm-list');if(list)list.addEventListener('click',function(e){
var s=e.target.closest('[data-pstar]');if(s){e.stopPropagation();st(s.getAttribute('data-pstar'));return;}
var b=e.target.closest('[data-pid]');if(b){
// §4.7 挑选模式：点整行 = 「用这条」（不再切记录——用户此刻的意图是拿去生成）
sw(b.getAttribute('data-pid'));return;}
if(e.target.closest('[data-pmretry]')){ld();return;}
if(e.target.closest('[data-pmseed]')){pmPart('io').then(function(){pmSeed();},pmIoFail);return;}
if(e.target.closest('[data-pmclear]')){PM.q='';PM.kind='all';PM.star=false;PM.tag='';if($('pm-q'))$('pm-q').value='';QA('#pm-kinds [data-kind]').forEach(function(x){x.setAttribute('aria-pressed',x.getAttribute('data-kind')==='all'?'true':'false');});$('pm-star-chip').setAttribute('aria-pressed','false');ld();return;}
});
var tags=$('pm-tags');if(tags)tags.addEventListener('click',function(e){
var t=e.target.closest('[data-ptag]');if(!t)return;var v=t.getAttribute('data-ptag');PM.tag=PM.tag===v?'':v;ld();});
var tw=$('pm-tabs');if(tw)tw.addEventListener('keydown',pmTabKey);
var ed=$('pm-editor');if(ed)ed.addEventListener('click',pmEditClick);
// 共享面板自己的「生成/重试」也先过本面板的缺值矩阵（界面上清空的变量不得带旧值出网）：本监听在 bp() 里先挂，
// 面板的容器级委托在 MG.mount 时才挂到同一元素——同元素后挂者可用 stopImmediatePropagation 拦住
$('pm-mg').addEventListener('click',function(e){var t=e.target.closest('[data-mg]');if(t&&/^(gen|retry)$/.test(t.getAttribute('data-mg'))&&pvRender().miss.length){e.stopImmediatePropagation();pmGen();}});
var us=$('pm-use');
if(us){us.addEventListener('click',pmUseClick);
// 填值实时预览（§4.5）：input/change 都接（下拉走 change）——只换预览块，不重绘表单
us.addEventListener('input',pvTyped);us.addEventListener('change',pvTyped);}
}
bp();
VAPI.prompts={enter:async function(route){
// AI 起草面板在子文件 prompts-copilot.js（W3 两拆）：进视图时装载。装载失败不拖垮库本身
// ——列表/编辑器/使用照常可用，只提示一句；pmPart 失败即清缓存，下次进视图会重试。
try{await pmPart('copilot');}catch(err){toast('AI 起草面板加载失败，请刷新页面重试',ER);}
var q=route.params.get('q');if(q!=null&&q!==PM.q&&$('pm-q'))$('pm-q').value=q;
if(q!=null)PM.q=q;
if(!state.settings)await loadSettings();  // 档案下拉的数据面（ai.media.profiles）
await ld();
// C5 槽位直达（前端设计 §5.2）：?prompt_id=<id>（生成面板「在提示词中心打开 ↗」）→ 跳过列表、直接选中该记录
// 并展开使用面板，焦点落到第一个空槽；?pick=<id> 同一落点不抢焦点。W2 §4.7 跳页式挑选（?gen=1）随共享块就地选库退役
var pid=route.params.get('prompt_id'),pick=pid||route.params.get('pick');
if(pick){PM.draft=false;PM.sel=pick;pl();await op(pick);if(pid)pmUseFocus();return;}
}};
function pmUseFocus(){
$('pm-use').scrollIntoView({block:'start'});
var f=[].filter.call(QA('#pm-use-body [data-pvslot]'),function(x){return !x.value;})[0]||$('pm-gen');   // QA 回 NodeList，没有 .filter
if(f)f.focus();
}
// 使用面板（W2 §4.5）：填值（声明了选项的下拉）/ 最终文本实时预览 / 缺值点名+焦点（本面板的状态矩阵：
// pvTyped/pvRender，输入不丢）。PV=这一条记录这一次使用的临时面（切记录清零）；填值不落记录——服务端只从
// values 渲染（core/prompts/generate）。C5（前端设计 §5.2）：生成中/结果/采纳条改走共享块 assets/imagegen.js
// （context=prompts，带 promptId 与 values）——面板实例挂 #pm-mg；换记录=收起放下（临时面整体复位），切视图不丢
var PV={id:'',vals:Object.create(null),mg:null,err:'',miss:[]};
function pvReset(id){var m=PV.mg;PV.id=id;PV.vals=Object.create(null);PV.err='';PV.miss=[];PV.mg=null;if(m)m.close();return PV;}
function pvHas(name){return Object.prototype.hasOwnProperty.call(PV.vals,name);}
// 渲染 `{{变量}}`：填了的替换（琥珀），缺的保留原样并记名——不填占位符（占位符发出去
// 就是错内容）；`{{}}`/`{{ }}` 是字面文本不是变量（与 core/prompts/slots.py 同口径）。
// 变量在**原文**上切分、文本段与填值各自转义后再拼（评审 2026-11-30）：在转义后的
// HTML 上匹配，会把「R&D team」认成「R&amp;D team」，与 ss()/data-pvslot 永远对不上。
function pvRender(){
var b=pk()?String(cu(pk()).body||''):'',miss=[],h='',last=0,m,re=/\{\{([^{}]+)\}\}/g;
while((m=re.exec(b))){h+=E(b.slice(last,m.index));var n=m[1].trim(),v=n&&pvHas(n)?PV.vals[n]:'';
if(v)h+='<span class="pm-slot">'+E(v)+'</span>';else{if(n&&miss.indexOf(n)<0)miss.push(n);h+=E(m[0]);}
last=m.index+m[0].length;}
return {h:h+E(b.slice(last)),miss:miss};
}
function pu(){
var box=$('pm-use-body'),rec=pk();if(!box)return;
if(!rec||!rec.versions||!rec.id){box.innerHTML='<p class="pm-todo">选中一条后，在这里填值生成。</p>';var m0=$('pm-use-model');if(m0)m0.textContent='';return;}
if(PV.id!==rec.id)pvReset(rec.id);
var sl=ss(cu(rec).body),d=rec.slots||{},h='',mi=PV.miss||[],done=!!(PV.mg&&PV.mg.result());
// 标题旁的模型名（§4.5）：记录的档案 → media_default → 未配置
var mp=(((state.settings||{}).ai||{}).media||{}),pr=mp.profiles||{},pn=String((rec.params||{}).profile||mp.default||''),mm=$('pm-use-model');
if(mm)mm.textContent=(pr[pn]||{}).model||(Object.keys(pr).length?'':'未配置媒体档案');
h+=sl.length?'<div class="pm-slots">'+sl.map(function(n){
var o=d[n]||{},v=pvHas(n)?PV.vals[n]:'',ch=o.choices,at=' data-pvslot="'+E(n)+'"'+(mi.indexOf(n)>=0?' aria-invalid="true"':''),c;
if(Array.isArray(ch)&&ch.length)c='<select class="input"'+at+'><option value="">请选择</option>'+ch.map(function(x){return '<option'+(v===x?' selected':'')+'>'+E(x)+'</option>';}).join('')+'</select>';
else c='<input class="input"'+at+' value="'+E(v)+'">';
return '<label class="pm-slotf"><span>'+E(o.label||n)+'</span>'+c+(o.hint?'<small class="pm-hint">'+E(o.hint)+'</small>':'')+'</label>';}).join('')+'</div>'
:'<p class="pm-todo">这条没有变量，可以直接生成。</p>';
h+='<div class="pm-render" id="pm-render" tabindex="0" aria-label="最终发给模型的文本">'+pvRender().h+'</div>';
// §4.3「界面给出一句说明」：当前版带负向文本、而生效档案的模型不支持 → 显示后端的 hint（前端不拼文案）
if(rec._neg&&!rec._neg.send&&String(cu(rec).negative||'').trim())h+='<p class="action-hint" id="pm-neg-hint">'+E(rec._neg.hint)+'</p>';
if(PV.err)h+='<p class="pm-err" role="alert">缺少变量：'+E(PV.err)+'</p>';
// 结果与采纳条在共享面板（#pm-mg）；这里只留：生成预览 / 再修一版（焦点进修图指令）
h+='<div class="pm-acts"><button class="btn" id="pm-gen"'+(done?' hidden':'')+'>生成预览</button><button class="btn" id="pm-regen"'+(done?'':' hidden')+'>再修一版</button></div>';
box.innerHTML=h;
}
// 填值输入：只更新这一次的值与预览块（不重绘表单——重绘会换掉用户正写的内容）
function pvTyped(e){
var t=e.target;if(!t||!t.getAttribute||!t.getAttribute('data-pvslot'))return;
var n=t.getAttribute('data-pvslot'),v=String(t.value||'').trim();
if(v)PV.vals[n]=v;else delete PV.vals[n];
var el=$('pm-render');if(el)el.innerHTML=pvRender().h;
if(PV.mg)PV.mg.setValues(PV.vals);   // 共享面板下次生成/修图用最新的值
}
// 读回填值（只认非空文本：服务端把空串/纯空白当没填）
function pvTake(){PV.vals=Object.create(null);QA('#pm-use-body [data-pvslot]').forEach(function(el){var v=String(el.value||'').trim();if(v)PV.vals[el.getAttribute('data-pvslot')]=v;});}
// 「生成预览」：先按状态矩阵点名缺值（红框+焦点+已填不清空），齐全才交给共享块发请求（就绪后再 setValues 一次）
function pmGen(){
var rec=pk();if(!rec||!rec.id)return;
pvTake();var r=pvRender();
if(r.miss.length){
PV.err=r.miss.map(function(x){return ((rec.slots||{})[x]||{}).label||x;}).join('、');PV.miss=r.miss;pu();
var f=QA('#pm-use-body [aria-invalid]')[0];if(f)f.focus();return;}   // 重绘后红框即缺项：焦点跳到第一个
PV.err='';PV.miss=[];pu();   // 重绘：清掉缺值红框（与 C5 之前提交即清一致）
return mgLoad().then(function(){
PV.mg=MG.mount($('pm-mg'),{context:'prompts',promptId:rec.id,values:PV.vals,onGen:pmMgDone,onAdopt:pmMgDone,onClose:pmMgClosed});
return PV.mg.ready;
}).then(function(){if(PV.id!==rec.id||!PV.mg)return;PV.mg.setValues(PV.vals);PV.mg.el.querySelector('[data-mg="gen"]').click();})
.catch(function(e){toast('生成面板加载失败：'+e.message,ER);});
}
// 生成/采纳后：prf 重拉记录（用法页数字），键位重画、焦点落到「再修一版」
function pmMgDone(){pu();var b=$('pm-regen');if(b)b.focus();return prf(pk());}
// 共享面板 ✕/Esc：收起（再点「生成预览」=复用实例重新生成）
function pmMgClosed(){PV.mg=null;$('pm-mg').hidden=true;pu();}
// 生成/采纳之后重拉记录：用法页三个数字、按版本拆行与最近使用时间要跟着动（§4.4）。
// 只换 PM.rec 并重绘画签区，不重绘编辑器表单——用户可能正有未保存的改动。
async function prf(rec){
try{var d=await getJSON('/api/prompt?id='+encodeURIComponent(rec.id)),r=d&&d.record;
if(!r||r.id!==rec.id||PM.draft||!PM.rec||PM.rec.id!==rec.id)return;
r._neg=d.negative_policy;PM.rec=r;
var i=PM.items.findIndex(function(x){return x.id===r.id;});if(i>=0)PM.items[i]=io(r);pd();}
catch(e){}   // 刷新失败不打扰：生成/采纳本身已经成功
}
function pmUseClick(e){
if(e.target.closest('#pm-gen'))return pmGen();
if(e.target.closest('#pm-regen')){var i=PV.mg&&PV.mg.el.querySelector('[data-mg="ins"]');if(i)i.focus();}
}
// @prompts-copilot
// AI 起草面板（W3，前端设计 §4.6/§5/§6/§7/§8，后端设计 §7.2）：右栏下。两种方式——「从想法
// 起草」（compose：一句话 → 2–3 条候选）与「打磨当前提示词」（refine：编辑器里的正文 →
// 改进点 + 改写版）。结果一律是草稿：采纳只把文本放进编辑器（仍是未保存的工作稿），入库
// 只发生在用户点「保存」（prompt_save）——本段没有任何写库动作。换一批带 reroll，让服务端
// 旁路缓存（否则同一想法会原样拿回上一批）。措辞按 §7：只叫草稿/候选/采纳/弃用。
// PA=这一面板的临时面；n=起草代际（换方式、弃用、换编辑对象时 +1，在途响应到达时核对，
// 过期的不碰面板）；oid=出候选时的编辑对象（草稿按 PM.gen 区分，见 aiOid）——打磨
// 候选是从那一条的正文来的，换了对象就作废（aiSync，由编辑器重绘 pe() 调用）；again=上一次
// 请求是不是换一批（失败后的「重试」原样重发）。
var PA={mode:'compose',busy:0,err:'',cands:[],critique:[],sel:-1,n:0,oid:null,again:0};
// 编辑对象的身份：记录用 id；**草稿每开一份就是一个新对象**，用 PM.gen 区分——若一律
// 折成同一个占位值（评审 2026-11-30 第 2 条实测），「草稿 → 点新建 → 另一份空草稿」不算
// 换了对象：aiSync 提前 return、候选不清，采纳会把上一份已丢弃草稿的改写版写进新草稿。
// PM.gen 在 nw()（新建）与 op()（切记录）里 +1，正好是草稿实例的序号。
function aiOid(){return PM.draft?'@'+PM.gen:(pk()?pk().id:'');}
function aiDrop(){PA.cands=[];PA.critique=[];PA.sel=-1;PA.err='';PA.again=0;PA.n++;PA.busy=0;pa();}
function aiSync(){
var o=aiOid();if(o===PA.oid)return;
PA.oid=o;
if(PA.mode!=='refine')return;   // 起草候选来自想法，与正在编辑哪一条无关
if(PA.cands.length)toast('换了一条提示词，上一条的打磨候选已清空',WN);
aiDrop();
}
function pa(){
var st=$('pm-ai-status'),al=$('pm-ai-alert'),box=$('pm-ai-out'),lb=$('pm-ai-lbl'),go=$('pm-ai-go');
if(!st||!al||!box)return;
var ref=PA.mode==='refine',msg='';
if(lb)lb.textContent=ref?'对当前版本哪里不满意':'一句话想法';
if(go)go.disabled=!!PA.busy;
if(PA.busy)msg='正在起草，通常 2–10 秒…';
// 状态行只在「在途」与「还没候选」两态说话：候选已出时它挡在候选上面只是噪音；
// 失败态也只说失败（alert 里已有原因与「输入还在」）——否则同一块地方两句话互相打架
//（§7 错误三件事齐备：发生了什么、为什么、能做什么）
else if(!PA.err&&!PA.cands.length)msg=(ref?'打磨的是编辑器里的正文：先列改进点，再给改写版。':'写一句话，得到 2–3 条候选。')+'结果只是草稿，不会自动保存。';
st.textContent=msg;st.hidden=!msg;
al.textContent=PA.err?'起草失败：'+PA.err+' 你填的内容还在，可以重试。':'';al.hidden=!PA.err;
var h=PA.err?'<div class="pm-acts"><button class="btn" id="pm-ai-re">重试</button></div>':'';
if(PA.cands.length&&!PA.busy){
if(PA.critique.length)h+='<ul class="pm-crit">'+PA.critique.map(function(c){return '<li>'+E(c)+'</li>';}).join('')+'</ul>';
h+='<div class="pm-cards" role="radiogroup" aria-label="起草候选">'+PA.cands.map(function(c,i){
var on=i===PA.sel;
return '<div class="pm-card" role="radio" tabindex="'+(i===(PA.sel<0?0:PA.sel)?'0':'-1')+'" aria-checked="'+(on?'true':'false')+'" data-pmc="'+i+'"><div class="pm-card-t"><span>'+E(c.title||'（未命名）')+'</span><span class="badge warn">AI 建议</span></div><p>'+E(c.body)+'</p>'+(c.negative?'<p class="pm-card-n">负向：'+E(c.negative)+'</p>':'')+'</div>';}).join('')+'</div>'
+'<div class="pm-acts"><button class="btn btn-primary" id="pm-ai-take"'+(PA.sel<0?' disabled':'')+'>采纳到编辑器</button><button class="btn" id="pm-ai-again">换一批</button><button class="btn btn-ghost" id="pm-ai-drop">弃用</button></div>';}
box.innerHTML=h;
}
async function aiGo(again){
if(PA.busy)return;
var box=$('pm-ai-in'),v=box?box.value.trim():'',ref=PA.mode==='refine',p;
var body={confirm:true,mode:PA.mode,lang:$('pm-ai-lang').value||'zh'};
if(ref){p=pfv('pm-f-body');if(!p.trim()){toast('打磨需要编辑器里有正文：先选一条，或新建一份',WN);return;}body.prompt=p;if(v)body.feedback=v;}
else{if(!v){toast('先写一句话想法',WN);box.focus();return;}body.idea=v;}
var prof=pfv('pm-f-prof').trim();if(prof)body.profile=prof;   // 方言说明跟编辑器里选的档案走（§6.4）
if(again)body.reroll=true;
PA.again=again?1:0;PA.err='';
var g=++PA.n;PA.busy=1;pa();
try{var d=await postJSON('/api/action/prompt_copilot',body);
if(g!==PA.n)return;
PA.cands=(d.candidates||[]).map(function(c){return {title:String(c.title||''),body:String(c.body||''),negative:String(c.negative||'')};});
PA.critique=ref?(d.critique||[]).map(String):[];PA.oid=aiOid();PA.sel=PA.cands.length?0:-1;
}catch(e){if(g!==PA.n)return;PA.err=e.message||'AI 未配置或调用失败。';}
finally{if(g===PA.n){PA.busy=0;pa();}}
}
async function aiTake(){
var c=PA.cands[PA.sel];if(!c||PA.busy)return;
var stale=function(){return PA.cands[PA.sel]!==c||(PA.mode==='refine'&&PA.oid!==aiOid());};
if(stale()){aiDrop();toast('这条提示词已经换了，候选已清空，请重新起草',WN);return;}
// 没有正在编辑的对象 → 先开一份草稿（与「新建提示词」同一条路：不保存、不写库）
if(!(PM.draft||pk())){PM.gen++;PM.sel='';PM.draft=true;PM.ai=0;pe(pk(),true);pl();}
// 编辑器里有未保存的改动：采纳会覆盖正文，先问（与切记录同一道确认，不无确认换掉用户内容）
else if(dty(pk())&&!(await askConfirm({title:'采纳草稿',message:'编辑器里有未保存的改动，采纳会覆盖它们。',confirmText:'覆盖并采纳'})))return;
if(stale())return;
if(PM.draft&&!pfv('pm-f-body').trim())PM.ai=1;   // 空白草稿采纳了候选 → 保存时来源记「AI 起草」（§7.2）
if(PA.mode==='compose'&&c.title)$('pm-f-title').value=c.title;
$('pm-f-body').value=c.body;
// 打磨只换改写出来的部分：改写版的负向为空时保留原负向（「没有就留空」不等于「清空」）
if(PA.mode==='compose'||c.negative)$('pm-f-neg').value=c.negative;
prMark();aiDrop();toast('已放进编辑器，记得保存',OK);
}
function aiMode(m){
if(m===PA.mode)return;
PA.mode=m;PA.oid=aiOid();aiDrop();
QA('#pm-ai-mode [data-mode]').forEach(function(x){x.setAttribute('aria-pressed',x.getAttribute('data-mode')===m?'true':'false');});
}
function aiClick(e){
var t=e.target,m=t.closest('[data-mode]');
if(m)return aiMode(m.getAttribute('data-mode'));
var c=t.closest('[data-pmc]'),i=c?+c.getAttribute('data-pmc'):-1;
if(c){if(PA.cands[i]){PA.sel=i;pa();}return;}
if(t.closest('#pm-ai-go'))return aiGo(0);
if(t.closest('#pm-ai-re'))return aiGo(PA.again);
if(t.closest('#pm-ai-again'))return aiGo(1);
if(t.closest('#pm-ai-take'))return aiTake();
if(t.closest('#pm-ai-drop')){aiDrop();toast('已弃用，库里没有新增',OK);}
}
// 候选单选支持上下方向键（§8）：换选中项并把焦点跟过去（重绘后节点是新的）
function aiKey(e){
var c=e.target.closest('[data-pmc]');if(!c)return;
var i=+c.getAttribute('data-pmc'),n=PA.cands.length,k=e.key;
if(k==='ArrowDown'||k==='ArrowUp'){e.preventDefault();PA.sel=(i+(k==='ArrowDown'?1:n-1))%n;}
else if(k===' '||k==='Enter'){e.preventDefault();PA.sel=i;}
else return;
pa();var f=QA('#pm-ai-out [data-pmc]')[PA.sel];if(f)f.focus();
}
function bc(){
var a=$('pm-ai');if(!a)return;
a.addEventListener('click',aiClick);a.addEventListener('keydown',aiKey);
PA.oid=aiOid();pa();
}
bc();
// @prompts-io
// 待导入项里、与当前库同名的 id（用列表已加载的 PM.items 判断；列表可能被筛选过，
// 所以这里只是「提示要不要改名」的充分信号——真正的冲突判定在服务端）。
function dupIds(items){
var known={};(PM.items||[]).forEach(function(r){known[r.id]=1;});
var out=[];(items||[]).forEach(function(r){var id=r&&r.id;if(id&&known[id]&&out.indexOf(id)<0)out.push(id);});
return out;
}
// 导入 / 导出 / 载入起步模板（W4，设计 §3.1 F7/F8、§6.1）。骨架只留文件框与两个
// 按钮：冲突策略与载入确认都走壳里的 askConfirm（只有 true/false），所以「取消」
// 一律当「不改动」处理——绝不在用户没确认时提交。
function pmExport(){
return getJSON('/api/prompts/export').then(function(d){
var data=d.data||{items:[]},stamp=String(data.exported_at||'').replace(/[:T]/g,'-').slice(0,15)||'now';
var a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
a.download='musespiral-prompts-'+stamp+'.json';document.body.appendChild(a);a.click();a.remove();
setTimeout(function(){URL.revokeObjectURL(a.href);},1000);toast('已导出 '+(data.items||[]).length+' 条',OK);
}).catch(function(e){toast('导出失败：'+e.message,ER);});
}
function pmImportOpen(){
var st=$('pm-imp-state'),f=$('pm-imp-file');if(st)st.textContent='';if(f)f.value='';openDlg('pm-imp-dlg','#pm-imp-file');
}
async function pmImportGo(){
var f=$('pm-imp-file'),st=$('pm-imp-state'),btn=$('pm-imp-go'),say=function(t){if(st)st.textContent=t;};
if(!f||!f.files||!f.files.length)return say('先选一个导出文件。');
var text;try{text=await f.files[0].text();}catch(e){return say('文件读不出来。');}
var data;try{data=JSON.parse(text);}catch(e){return say('这个文件不是合法 JSON。');}
var items=data&&data.items;if(!Array.isArray(items)&&Array.isArray(data))items=data;
if(!Array.isArray(items))return say('文件里没有 items 列表（请选导出的那份 JSON）。');
// 冲突策略在**导入前**一次问清，只发一次请求（评审 2026-11-30 第 2 条：先前是「先 skip 再
// 对同一批 items 发 rename」，已落盘的无冲突项会被改名再复制一份，全库变成两兼容）。
if(!await askConfirm({title:'导入 '+items.length+' 条',message:'同名 id 默认跳过，不覆盖库里已有的。',confirmText:'导入'}))return;
// 第二段只在真有同名时才问（先探一次，避免没冲突也弹两下）；这里「取消」= 保持跳过——
// 用户在上一段已经同意导入，所以跳过同名、其余照导不算违背「取消即不做」。
var rename=false;
if(dupIds(items).length){rename=!!(await askConfirm({title:'有 '+dupIds(items).length+' 条同名',message:'改名后也导入？取消=跳过它们。',confirmText:'改名导入'}));}
btn.disabled=true;
try{
var d=await postJSON('/api/action/prompt_import',{confirm:true,items:items,on_conflict:rename?'rename':'skip'});
btn.disabled=false;
if(d&&d.ok===false)return say(d.error||'导入失败');
closeDlg('pm-imp-dlg');
toast('已导入 '+(d.imported||0)+' 条'+(d.skipped?'，跳过 '+d.skipped:'')+'（同名跳过的那几条可再导一次并选改名）',OK);ld();
}catch(e){btn.disabled=false;say('导入失败：'+e.message);}
}
async function pmSeed(){
if(!await askConfirm({title:'载入起步模板',message:'放入 6 条起步模板（占位内容）；库里已有同名的不会重复、也不会覆盖。',confirmText:'载入'}))return;
try{var d=await postJSON('/api/action/prompt_seed',{confirm:true});
if(d&&d.ok===false)return toast(d.error||'载入失败',WN);
toast('已载入 '+(d.added||[]).length+' 条起步模板',OK);ld();
}catch(e){toast('载入失败：'+e.message,ER);}
}
function pmIoBind(){
on2('pm-imp-cancel',function(){closeDlg('pm-imp-dlg');});
on2('pm-imp-go',pmImportGo);
var dlg=$('pm-imp-dlg');if(dlg)dlg.addEventListener('mousedown',function(e){if(e.target===this)closeDlg('pm-imp-dlg');});
}
pmIoBind();
// @endview

// @view:book
// Tier C F0（2026-12-04）：#book 书稿视图壳层（04 §2.3 产物表「视图脚本」行）。
// 职责：路由两态互斥（书架 ⇄ 写作台）· 书架（列表 / 首次使用空态 / 失败重试，
// updated_at 倒序，返回书架零请求）· 新建 / 导入 / 编译三对话框（04 §4.5 #1–3，
// 壳层渲染进 #bk-dlg-host）· 装载写作台块（window.__msDist.loadBookDesk，缓存
// Promise；失败占位 + 重试，不拖垮书架）· hashchange 离开 #book 触发
// handle.flushSave()（草稿写入在块内 draftGuard）· ≤1280px 抽屉 inert 与跨断点
// 同步（04 §4.1）。SSE 订阅在写作台块内统一注册（04 §五）；路由解析/写回在壳
// 内有与 frontend/src/views/book_desk.ts::parseBookRoute/serializeBookRoute 同
// 语义的逐字段实现（双轨边界无法共享模块；两侧由 tests 双向锁住）。
// 接口形状按 01 §0.5 契约（C0/C1 后端落地前，tests 用 fetch 拦截模拟网络）。
var BK = { list: null, seq: 0, slug: '', slugFor: '', route: null, handle: null, lastFocus: null, bound: false };

function bkHosts() {
  return { head: $('bk-desk-head'), tree: $('bk-tree'), editor: $('bk-editor'), panel: $('bk-panel'), msg: $('bk-msg'), dialog: $('bk-dlg-host') };
}
// 写作台内联消息区（04 §4.1：常驻占位一行高，不用全局 toast、不占状态栏）
function bkMsg(text, kind, action) {
  var m = $('bk-msg');
  if (!m) { toast(text, kind === 'err' ? ER : OK); return; }
  m.innerHTML = '';
  m.setAttribute('data-k', kind || '');
  if (kind === 'err') m.setAttribute('role', 'alert'); else m.setAttribute('role', 'status');
  if (text) m.appendChild(document.createTextNode(text));
  if (action) {
    var b = document.createElement('button');
    b.className = 'btn btn-sm';
    b.type = 'button';
    b.textContent = action.label;
    b.addEventListener('click', function () { m.innerHTML = ''; m.setAttribute('data-k', ''); action.run(); });
    m.appendChild(b);
  }
}
// ── 路由（与 book_desk.ts::parseBookRoute/serializeBookRoute 同语义） ──
var BK_TABS = ['scene', 'codex', 'hooks', 'props', 'derive'];
function bkParseRoute(params) {
  var slug = (params.get('slug') || '').trim();
  if (!slug) return null;
  var rawTab = params.get('tab') || '';
  var tab = BK_TABS.indexOf(rawTab) >= 0 ? rawTab : 'scene';
  return { slug: slug, node: params.get('node') || undefined, scene: params.get('scene') || undefined, tab: tab };
}
function bkSerializeRoute(r) {
  var s = 'slug=' + encodeURIComponent(r.slug);
  if (r.node) s += '&node=' + encodeURIComponent(r.node);
  if (r.scene) s += '&scene=' + encodeURIComponent(r.scene);
  if (r.tab && r.tab !== 'scene') s += '&tab=' + encodeURIComponent(r.tab);
  return s;
}
// 换章 / 换场 / 换页签写回参数：replaceState（刷新可复原，不产后退记录；04 §2.2）
function bkOnRoute(patch) {
  if (!BK.route) return;
  var k;
  for (k in patch) BK.route[k] = patch[k];
  history.replaceState(null, '', '#book?' + bkSerializeRoute(BK.route));
}
// 目录名从书名/来源生成（04 §4.5 #1；后端契约 §3.29 slug ^[a-z0-9][a-z0-9_-]{0,63}$）。
// ASCII 标题取字母数字；纯中文标题无法音译时用确定性短哈希（同名恒同 slug，重复创建即被后端拒）。
function bkSlug(text) {
  var s = String(text || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 48);
  if (!s || !/^[a-z0-9]/.test(s)) {
    var h = 5381, i;
    var t = String(text || 'book');
    for (i = 0; i < t.length; i++) h = ((h << 5) + h + t.charCodeAt(i)) >>> 0;
    s = 'book-' + h.toString(36);
  }
  return s;
}
// ── 书架 ──
function bkRelTime(iso) {
  if (!iso) return '';
  var d = new Date(iso);
  if (isNaN(d.getTime())) return String(iso);
  var now = new Date(), pad = function (x) { return String(x).padStart(2, '0'); };
  var hm = pad(d.getHours()) + ':' + pad(d.getMinutes());
  var day = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  var diff = Math.round((today - day) / 86400000);
  if (diff === 0) return '今天 ' + hm;
  if (diff === 1) return '昨天 ' + hm;
  return (d.getMonth() + 1) + ' 月 ' + d.getDate() + ' 日';
}
function bkPaintShelf() {
  var box = $('bk-shelf');
  if (!box) return;
  var list = BK.list || [];
  var h = '<div class="bk-page-head"><div><h1>书稿</h1><p class="bk-lead">' + list.length + ' 部 · 卷章场都是磁盘上的 Markdown</p></div>'
    + '<div class="bk-page-actions"><button class="btn" id="bk-import-btn" type="button">导入</button>'
    + '<button class="btn btn-primary" id="bk-new-btn" type="button">新建书稿</button></div></div>';
  if (!list.length) {
    // 首次使用空态：三种起点说全（04 §三）
    h += '<div class="bk-empty" data-k="guide"><h2>从一句话大纲，或者从已有的稿子开始</h2>'
      + '<p>三种起点：新建空书稿、把已有的小说 TXT 按章节切开、把创作工坊里的小说会话升级成书稿。定稿之后，设定、伏笔和多声线有声书都从这一份稿子长出来。</p>'
      + '<div class="bk-page-actions"><button class="btn" id="bk-import-btn" type="button">导入已有稿子</button>'
      + '<button class="btn btn-primary" id="bk-new-btn" type="button">新建书稿</button></div></div>';
    box.innerHTML = h;
    on2('bk-new-btn', bkDlgNew);
    on2('bk-import-btn', bkDlgImport);
    return;
  }
  h += '<div class="bk-shelf-grid">';
  list.forEach(function (b) {
    var target = Number(b.target_chars || b.target || 0);
    var chars = Number(b.chars || 0);
    var pct = target ? Math.min(100, Math.round(chars / target * 100)) : 100;
    var warn = b.alerts && b.alerts.hooks_overdue ? '<span class="badge badge-warn">' + Number(b.alerts.hooks_overdue) + ' 条伏笔逾期</span>' : '';
    var foot = b.last_node_title ? '最近编辑 ' + bkRelTime(b.updated_at) + ' · ' + esc(b.last_node_title) : '最近编辑 ' + bkRelTime(b.updated_at);
    h += '<article class="bk-book-card" tabindex="0" role="button" data-bkslug="' + esc(b.slug) + '" aria-label="打开《' + esc(b.title || b.slug) + '">'
      + '<div class="bk-book-top"><span class="bk-kind-tag">' + esc(b.kind || '长篇') + '</span>' + warn + '</div>'
      + '<h2>' + esc(b.title || b.slug) + '</h2>'
      + '<p class="bk-book-meta">' + Number(b.chapters || 0) + ' 章 · ' + Number(chars).toLocaleString('zh-CN') + (target ? ' / ' + Number(target).toLocaleString('zh-CN') + ' 字' : ' 字') + '</p>'
      + '<div class="bar" role="progressbar" aria-valuenow="' + pct + '" aria-valuemin="0" aria-valuemax="100" aria-label="全书进度"><span style="width:' + pct + '%"></span></div>'
      + '<p class="bk-book-foot">' + foot + '</p></article>';
  });
  h += '</div>';
  box.innerHTML = h;
  on2('bk-new-btn', bkDlgNew);
  on2('bk-import-btn', bkDlgImport);
  QA('.bk-book-card', box).forEach(function (card) {
    var open = function () { location.hash = 'book?slug=' + encodeURIComponent(card.getAttribute('data-bkslug') || ''); };
    card.addEventListener('click', open);
    card.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); }
    });
  });
}
async function bkLoadShelf(force) {
  if (BK.list && !force) { bkPaintShelf(); return; }
  var g = ++BK.seq;
  $('bk-shelf').innerHTML = '<div class="bk-page-head"><div><h1>书稿</h1></div></div><div class="bk-shelf-grid">' + skelCards(4) + '</div>';
  try {
    var d = await getJSON('/api/books');
    if (g !== BK.seq) return;
    BK.list = (d.books || []).slice().sort(function (a, b) {
      return String(b.updated_at || '').localeCompare(String(a.updated_at || ''));
    });
    bkPaintShelf();
  } catch (err) {
    if (g !== BK.seq) return;
    // 读列表失败 ≠ 空书架：给原因 + 重试（04 §三）
    $('bk-shelf').innerHTML = '<div class="bk-page-head"><div><h1>书稿</h1></div></div>'
      + '<div class="bk-empty"><h2>书架读取失败</h2><p>' + esc(err.message || '服务未响应') + '</p>'
      + '<div class="bk-page-actions"><button class="btn" id="bk-shelf-retry" type="button">重试</button></div></div>';
    on2('bk-shelf-retry', function () { void bkLoadShelf(true); });
  }
}
// ── 对话框基础设施（焦点困住 + Esc 取消 + 焦点回归；04 §4.5 共同规则） ──
function bkOpenDlg(inner, wide) {
  BK.lastFocus = document.activeElement;
  var host = $('bk-dlg-host');
  host.innerHTML = '';
  var bd = document.createElement('div');
  bd.className = 'bk-dlg-backdrop';
  var dlg = document.createElement('div');
  dlg.className = 'bk-dlg' + (wide ? ' bk-dlg-wide' : '');
  dlg.setAttribute('role', 'dialog');
  dlg.setAttribute('aria-modal', 'true');
  dlg.setAttribute('aria-labelledby', 'bk-dlg-title');
  bd.appendChild(dlg);
  host.appendChild(bd);
  $('bk-shelf').setAttribute('inert', '');
  $('bk-desk').setAttribute('inert', '');
  dlg.innerHTML = inner;
  bd.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { e.preventDefault(); bkCloseDlg(); }
    else if (e.key === 'Tab') {
      var f = QA('button,input,select,textarea,[href]', dlg).filter(function (x) { return !x.disabled && x.offsetParent !== null; });
      if (!f.length) return;
      var i = f.indexOf(document.activeElement);
      if (e.shiftKey && (i <= 0)) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && (i < 0 || i === f.length - 1)) { e.preventDefault(); f[0].focus(); }
    }
  });
  return dlg;
}
function bkCloseDlg() {
  var host = $('bk-dlg-host');
  host.innerHTML = '';
  $('bk-shelf').removeAttribute('inert');
  $('bk-desk').removeAttribute('inert');
  if (BK.lastFocus && document.contains(BK.lastFocus)) BK.lastFocus.focus();
  BK.lastFocus = null;
}
function bkCheckRow(level, title, detail) {
  var ico = level === 'ok' ? 'check' : (level === 'error' ? 'error' : 'warning');
  return '<div class="bk-check" data-k="' + level + '"><span class="bk-check-ico">' + I(ico) + '</span>'
    + '<div class="bk-check-t"><strong>' + esc(title) + '</strong>' + (detail ? '<small>' + esc(detail) + '</small>' : '') + '</div></div>';
}
// ── 对话框 1：新建书稿（空书名回车拦下、焦点回书名框；04 §八 #1） ──
function bkDlgNew() {
  var dlg = bkOpenDlg('<h2 id="bk-dlg-title">新建书稿</h2>'
    + '<div class="bk-field"><label for="bk-nb-title">书名</label><input class="input" id="bk-nb-title" type="text">'
    + '<p class="hint">目录名从书名生成，中文标题只显示在书里；改名不断历史。</p>'
    + '<p class="bk-field-error" id="bk-nb-err" role="alert" hidden></p></div>'
    + '<div class="bk-field"><label for="bk-nb-kind">类型</label><select class="input" id="bk-nb-kind"><option value="novel">长篇小说</option><option value="shorts">短篇小说集</option><option value="course">课程或专栏</option></select></div>'
    + '<div class="bk-field"><label for="bk-nb-target">目标字数</label><input class="input" id="bk-nb-target" type="text" inputmode="numeric" value="300000"></div>'
    + '<div class="bk-field" id="bk-nb-tpl-f" hidden><label for="bk-nb-tpl">拆书节拍配方</label>'
    + '<select class="input" id="bk-nb-tpl"><option value="blank">不使用模板（空白书稿）</option></select>'
    + '<p class="hint">套用配方后首章自动携带模板节拍表，正文照常从零写。</p></div>'
    + '<div class="bk-dlg-foot"><button class="btn" id="bk-nb-cancel" type="button">取消</button><button class="btn btn-primary" id="bk-nb-go" type="button">创建</button></div>');
  var ti = $('bk-nb-title');
  ti.focus();
  ti.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); bkCreate(); } });
  on2('bk-nb-cancel', bkCloseDlg);
  on2('bk-nb-go', bkCreate);
  bkFillTemplates();
  void dlg;
}
// B1-S3：拆书配方下拉（GET /api/deconstruct 的 templates；失败静默隐藏、不阻塞建书）
function bkFillTemplates() {
  getJSON('/api/deconstruct').then(function (d) {
    var sel = $('bk-nb-tpl'), wrap = $('bk-nb-tpl-f');
    var list = (d && d.templates) || [];
    if (!sel || !wrap || !list.length) return;
    list.forEach(function (t) {
      if (!t || !t.name) return;
      var o = document.createElement('option');
      o.value = String(t.name);
      o.textContent = String(t.name) + (t.beats ? '（' + Number(t.beats) + ' 拍）' : '');
      sel.appendChild(o);
    });
    wrap.hidden = false;
  }).catch(function () { /* 配方读面不可用 → 保持隐藏，建书照常 */ });
}
function bkCreate() {
  var t = ($('bk-nb-title').value || '').trim();
  if (!t) {
    var e0 = $('bk-nb-err');
    e0.textContent = '给书稿起个名字';
    e0.hidden = false;
    $('bk-nb-title').focus();
    return;
  }
  var target = parseInt(($('bk-nb-target').value || '').replace(/[^0-9]/g, ''), 10) || 0;
  var tpl = $('bk-nb-tpl');
  var template = tpl && tpl.value ? tpl.value : '';
  var go = $('bk-nb-go');
  go.disabled = true;
  var body = { confirm: true, slug: bkSlug(t), title: t, kind: $('bk-nb-kind').value, target_chars: target };
  if (template && template !== 'blank') body.template = template;
  postJSON('/api/book/create', body).then(function (r) {
    bkCloseDlg();
    BK.list = null;
    toast('书稿已创建', OK);
    var slug = (r && r.slug) || '';
    location.hash = slug ? 'book?slug=' + encodeURIComponent(slug) : '#book';
  }).catch(function (err) {
    go.disabled = false;
    var e = $('bk-nb-err');
    e.textContent = err.message || '创建失败';
    e.hidden = false;
  });
}
// ── 对话框 2：导入为书稿（来源三选一；04 §4.5 #2） ──
function bkDlgImport() {
  bkOpenDlg('<h2 id="bk-dlg-title">导入为书稿</h2><p>原文不动，导入是复制。</p>'
    + '<div class="bk-field"><label for="bk-im-src">来源</label><select class="input" id="bk-im-src">'
    + '<option value="txt">已有的小说 TXT（按「第 X 章」切章）</option>'
    + '<option value="articles">一篇或多篇文章（每篇一章）</option>'
    + '<option value="compose">创作工坊里的小说会话</option></select>'
    + '<p class="hint">切不出来的部分按 5000 字切块，并提示「未识别章节结构」。</p></div>'
    + '<div class="bk-field" id="bk-im-file-f" hidden><label for="bk-im-path">工作区内的 TXT 路径</label><input class="input" id="bk-im-path" type="text" placeholder="如 草稿.txt"><p class="hint">原文不动，导入是复制；按「第 X 章」切章，切不出来的部分按 5000 字切块。</p></div>'
    + '<div class="bk-field" id="bk-im-paths-f" hidden><label for="bk-im-paths">文章路径</label><input class="input" id="bk-im-paths" type="text" placeholder="多个路径用逗号分隔"><p class="hint">每篇成为一章，原文不动。</p></div>'
    + '<div class="bk-field" id="bk-im-session-f" hidden><label for="bk-im-session">创作工坊会话</label><input class="input" id="bk-im-session" type="text" placeholder="会话 slug"><p class="hint">按会话的章节切分落为章节，原会话保留不动。</p></div>'
    + '<p class="bk-field-error" id="bk-im-err" role="alert" hidden></p>'
    + '<div class="bk-dlg-foot"><button class="btn" id="bk-im-cancel" type="button">取消</button><button class="btn btn-primary" id="bk-im-go" type="button">开始导入</button></div>');
  var sel = $('bk-im-src');
  var sync = function () {
    var v = sel.value;
    $('bk-im-file-f').hidden = v !== 'txt';
    $('bk-im-paths-f').hidden = v !== 'articles';
    $('bk-im-session-f').hidden = v !== 'compose';
  };
  sel.addEventListener('change', sync);
  sync();
  on2('bk-im-cancel', bkCloseDlg);
  on2('bk-im-go', function () {
    var v = sel.value;
    if (v === 'txt') {
      var path = ($('bk-im-path').value || '').trim();
      if (!path) { bkImErr('填 TXT 在工作区内的相对路径'); return; }
      bkDoImport({ src: 'txt', slug: bkSlug(path.replace(/\.[^.]+$/, '')), source: { type: 'txt', path: path }, name: path });
      return;
    }
    if (v === 'articles') {
      var paths = ($('bk-im-paths').value || '').split(/[,，]/).map(function (x) { return x.trim(); }).filter(Boolean);
      if (!paths.length) { bkImErr('填至少一个文章路径'); return; }
      bkDoImport({ src: 'articles', slug: bkSlug(paths[0].replace(/\.[^.]+$/, '')), source: { type: 'articles', paths: paths }, name: paths[0] });
      return;
    }
    var session = ($('bk-im-session').value || '').trim();
    if (!session) { bkImErr('填创作工坊会话的 slug'); return; }
    bkDoImport({ src: 'compose', slug: session, source: { type: 'compose', session: session }, name: session });
  });
}
function bkImErr(t) {
  var e = $('bk-im-err');
  e.textContent = t;
  e.hidden = false;
}
async function bkDoImport(payload) {
  var go = $('bk-im-go');
  var err = $('bk-im-err');
  err.hidden = true;
  go.disabled = true;
  go.textContent = '导入中…';
  try {
    var body = { confirm: true, slug: payload.slug, source: payload.source };
    var r = await postJSON('/api/book/import', body);
    if (r && r.job_id) {
      toast('已入队（进度见右上任务中心）', OK);
      var j = await waitForJob(r.job_id);
      if (j.status === 'failed') throw new Error(j.error || '导入失败');
      bkCloseDlg();
      BK.list = null;
      var res = j.result || {};
      toast('导入完成：' + Number(res.chapters || 0) + ' 章' + (res.warned ? '（部分未识别章节结构，按 5000 字切块）' : ''), OK);
      var slug = res.slug || r.slug || payload.slug || '';
      location.hash = slug ? 'book?slug=' + encodeURIComponent(slug) : '#book';
      void bkLoadShelf(true);
      return;
    }
    bkCloseDlg();
    BK.list = null;
    toast('导入完成：' + Number((r && r.chapters) || 0) + ' 章', OK);
    location.hash = r && r.slug ? 'book?slug=' + encodeURIComponent(r.slug) : '#book';
    void bkLoadShelf(true);
  } catch (e2) {
    go.disabled = false;
    go.textContent = '开始导入';
    bkImErr(e2.message || '导入失败');
  }
}
// ── 对话框 3：编译成书（预检三态行；04 §4.5 #3） ──
async function bkDlgCompile() {
  if (!BK.slug) return;
  BK.lastFocus = document.activeElement;
  var dlg = bkOpenDlg('<h2 id="bk-dlg-title">编译成书</h2>'
    + '<div class="bk-field"><label for="bk-cf-profile">输出格式</label><select class="input" id="bk-cf-profile" disabled></select>'
    + '<p class="hint">格式是一套编译配置档案：标题模板、段间距、要不要卷标。</p></div>'
    + '<div id="bk-cf-checks"><p class="hint" id="bk-cf-state">正在读预检…</p></div>'
    + '<div id="bk-prov-host"></div>'
    + '<div class="bk-dlg-foot"><button class="btn" id="bk-prov-btn" type="button">查血统</button><button class="btn" id="bk-cf-cancel" type="button">取消</button><button class="btn btn-primary" id="bk-cf-go" type="button" disabled>开始编译</button></div>');
  on2('bk-cf-cancel', bkCloseDlg);
  on2('bk-prov-btn', function () {
    var host = $('bk-prov-host');
    if (!host || !BK.slug) return;
    var v = window.__msDist && window.__msDist.views;
    if (!v || !v.loadD1Panels) {
      host.textContent = '血统面板尚未就绪';
      return;
    }
    var ticket = (host._pt = (host._pt || 0) + 1);
    v.loadD1Panels().then(function (p) { return p.loadProvenanceCard(); }).then(function (mod) {
      if (ticket !== host._pt || !host.isConnected) return;
      if (host._ph && host._ph.destroy) host._ph.destroy();
      host._ph = mod.mountProvenanceCard(host, { targetType: 'book', target: BK.slug });
    }).catch(function (err) {
      host.textContent = '血统面板装载失败：' + ((err && err.message) || '未知错误');
    });
  });
  var profiles = null;
  var issues = null;
  try {
    var d = await getJSON('/api/book?slug=' + encodeURIComponent(BK.slug));
    profiles = (d.book && d.book.compile_profiles) || {};
    issues = (d.preflight && d.preflight.compile) || [];
  } catch (err) {
    $('bk-cf-state').textContent = '预检读取失败：' + (err.message || '服务未响应');
    return;
  }
  var sel = $('bk-cf-profile');
  var keys = Object.keys(profiles);
  if (!keys.length) keys = ['epub3', 'txt-qidian'];
  keys.forEach(function (k) {
    var o = document.createElement('option');
    o.value = k;
    o.textContent = profiles[k] || k;
    sel.appendChild(o);
  });
  sel.disabled = false;
  var box = $('bk-cf-checks');
  box.innerHTML = '';
  var blocked = false;
  (issues || []).forEach(function (it) {
    var lvl = it.level === 'error' ? 'error' : (it.level === 'ok' ? 'ok' : 'warn');
    if (lvl === 'error') blocked = true;
    box.insertAdjacentHTML('beforeend', bkCheckRow(lvl, it.msg || it.code || '检查项', it.detail || ''));
  });
  if (!(issues || []).length) box.insertAdjacentHTML('beforeend', bkCheckRow('ok', '预检通过', '没有发现会阻塞编译的问题。'));
  // C1 已落地（契约 §3.29）：点击 → POST /api/book/compile → job book_compile →
  // 产物路径提示（04 §十四偏离记录 #1 的 F1 补回项）。
  var go = $('bk-cf-go');
  go.disabled = blocked;
  go.title = blocked ? '预检有阻塞项，先处理再编译' : '';
  on2('bk-cf-go', function () {
    go.disabled = true;
    go.textContent = '编译中…';
    postJSON('/api/book/compile', { confirm: true, slug: BK.slug, profile: sel.value }).then(function (r) {
      return waitForJob(r.job_id);
    }).then(function (j) {
      go.disabled = !blocked;
      go.textContent = '开始编译';
      if (j.status === 'failed') { toast('编译失败：' + (j.error || '预检有阻塞项'), ER); return; }
      var res = j.result || {};
      toast('编译完成：' + esc(res.output || '产物') + '（' + Number(res.units || 0) + ' 章 · '
        + Number(res.bytes || 0).toLocaleString('zh-CN') + ' 字节）', OK);
      bkCloseDlg();
    }).catch(function (err) {
      go.disabled = !blocked;
      go.textContent = '开始编译';
      toast('编译失败：' + (err.message || '服务未响应'), ER);
    });
  });
  void dlg;
}
// ── 写作台进入 / 抽屉同步 ──
function bkDeskSkeleton() {
  var t = $('bk-tree');
  if (t) t.innerHTML = '<div class="bk-tree-head"><div class="skel"><div class="skel-line w70"></div><div class="skel-line w90"></div></div></div>'
    + '<div class="bk-tree-scroll">' + skelRows(6) + '</div>';
  var e = $('bk-editor');
  if (e) e.innerHTML = '<div style="flex:1;margin:var(--space-md);border-radius:var(--radius-btn);background:var(--paper-2)" aria-hidden="true"></div>';
  var p = $('bk-panel');
  if (p) p.innerHTML = '<div style="padding:var(--space-md)">' + skelRows(3) + '</div>';
}
function bkSyncPanels() {
  var body = $('bk-desk-body'), panel = $('bk-panel'), tg = $('bk-panel-toggle');
  if (!body || !panel) return;
  var drawer = !!(window.matchMedia && matchMedia('(max-width:1280px)').matches);
  var open = body.classList.contains('bk-panel-open');
  if (drawer) {
    panel.classList.toggle('bk-open', open);
    panel.classList.remove('bk-collapsed');
    // 收起时不可聚焦、读屏不可达（04 §4.1）；跨断点由 resize 监听同步
    if (open) panel.removeAttribute('inert'); else panel.setAttribute('inert', '');
    if (tg) tg.setAttribute('aria-pressed', open ? 'true' : 'false');
  } else {
    panel.classList.remove('bk-open');
    var off = body.classList.contains('bk-panel-off');
    panel.classList.toggle('bk-collapsed', off);
    if (off) panel.setAttribute('inert', ''); else panel.removeAttribute('inert');
  }
  if (tg) tg.hidden = !drawer;
}
async function bkEnterDesk(r) {
  BK.slug = r.slug;
  BK.route = r;
  $('bk-shelf').hidden = true;
  $('bk-desk').hidden = false;
  $('bk-compile-btn').hidden = false;
  $('bk-crumb').innerHTML = '';
  bkDeskSkeleton();
  bkSyncPanels();
  var d = window.__msDist;
  if (!d || !d.loadBookDesk) {
    bkMsg('写作台模块尚未就绪（前端产物未构建）', 'err', { label: '重试', run: function () { void bkEnterDesk(r); } });
    return;
  }
  d.loadBookDesk().then(function (mod) {
    return mod.mountBookDesk({
      route: { slug: r.slug, node: r.node || undefined, scene: r.scene || undefined, tab: r.tab || 'scene' },
      hosts: bkHosts(),
      onRoute: bkOnRoute,
      msg: bkMsg,
    });
  }).then(function (h) {
    if (BK.slug !== r.slug) { h.destroy(); return; } // 等待期间已换书：直接丢弃
    BK.handle = h;
    BK.slugFor = r.slug;
  }).catch(function (err) {
    if (window.console && console.error) console.error('loadBookDesk:', err);
    bkMsg('写作台模块装载失败（' + ((err && err.message) || err) + '）', 'err', { label: '重试', run: function () { void bkEnterDesk(r); } });
  });
}
// 离开 #book（或换书）：尽力保存；失败/409 未决时块内已写草稿（04 §4.3）
function bkFlushOnHash() {
  var info = routeInfo();
  var leaving = info.name !== 'book';
  var slugNow = info.name === 'book' ? (info.params.get('slug') || '') : '';
  var slugChanged = !!(BK.slug && slugNow && slugNow !== BK.slug);
  if (!(leaving || slugChanged)) return;
  var h = BK.handle;
  BK.handle = null;
  if (h) {
    h.flushSave().then(function (ok) {
      h.destroy();
      if (!ok) toast('这一章的修改已存为草稿，回到该章可恢复', WN);
    });
  }
  if (leaving) BK.slug = '';
}
function bkBindOnce() {
  if (BK.bound) return;
  BK.bound = true;
  on2('bk-back', function () { location.hash = '#book'; });
  on2('bk-compile-btn', function () { void bkDlgCompile(); });
  on2('bk-tree-toggle', function () {
    var b = $('bk-desk-body');
    if (!b) return;
    b.classList.toggle('bk-tree-off');
    var off = b.classList.contains('bk-tree-off');
    $('bk-tree-toggle').setAttribute('aria-pressed', off ? 'true' : 'false');
    var col = $('bk-tree');
    if (off) col.setAttribute('inert', ''); else col.removeAttribute('inert');
  });
  on2('bk-panel-toggle', function () {
    var b = $('bk-desk-body');
    if (!b) return;
    b.classList.toggle('bk-panel-open');
    bkSyncPanels();
  });
  if (window.matchMedia) {
    var mq = matchMedia('(max-width:1280px)');
    var l = function () { bkSyncPanels(); };
    if (mq.addEventListener) mq.addEventListener('change', l); else mq.addListener(l);
  }
  window.addEventListener('hashchange', bkFlushOnHash);
}
VAPI.book = {
  enter: async function (route) {
    bkBindOnce();
    var r = bkParseRoute(route.params);
    if (!r) {
      // 书架态（#book 无 slug）
      BK.slug = '';
      BK.route = null;
      var desk = $('bk-desk');
      if (desk) desk.hidden = true;
      var cb = $('bk-compile-btn');
      if (cb) cb.hidden = true;
      var sh = $('bk-shelf');
      if (sh) sh.hidden = false;
      await bkLoadShelf(false);
      return;
    }
    await bkEnterDesk(r);
  },
};
// @endview
