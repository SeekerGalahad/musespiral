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
