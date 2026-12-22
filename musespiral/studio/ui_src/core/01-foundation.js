// M3 手写 core 源（扁平全局，视图脚本注入后按全局名互访，零 import）
var ROOT=new URLSearchParams(location.search).get('root')||'';
// N-4 低置信筛选（low=confidence<0.5；服务端 confidence 参数同值）
// FEAT-1：auto|keyword|语义搜索模式；searchReady（null=未探测；false=降级关键词）
// P0-3（审查 §3 2026-11-25）：读取类失败旗（失败≠空态）
var state={articles:[],articlesLoaded:false,filter:'all',detail:null,detailPath:'',tab:'preview',platforms:[],stats:null,writing:null,meta:null,jobs:[],nonce: 0,editLoaded:false,editPath:'',savedAt:'',saveSt:'saved',saveErr:'',aiModel:null,vbody:{},vraw:{},sel:null,annotations:[],discover:null,mats:[],msrc:'',mtab:'all',mdens:'compact',mtype:'',mspark:'',mconf:'',mquery:'',searchMode:'auto',searchReady:null,msort:'recent',mdrawer:'',mcoll:'',mtag:'',colls:[],collOf:{},tagList:[],srcFail:'',setFail:'',platFail:'',statsFail:'',collFail:'',tagFail:'',jobsFail:'',mqTotal:0,sview:'grid',irange:30,srange:'week',radar:null,syn:{},msel:[],srctype:'',ssrc:'',settings:null,cs:null,csd:null,cslug:'',cround:0,cmPaths:{},cmKnown:{},cmWork:null,offline:false,diskLow:false,rfail:'',credsOK:null};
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
// 未闭合：到文末（服务端同「不吞正文」）
if(j<ls.length){i=j+1;}else{i=ls.length;}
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
// UIX-3：焦点还给触发者
if(from&&from.focus&&from!==MC)from.focus({preventScroll:true});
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
