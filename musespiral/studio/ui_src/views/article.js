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
