/*! 应用改写模态（C6；设计 §六/§九/§十）：按需装载。 */
(function(){
'use strict';
var A=window.__mdpubArtApply=window.__mdpubArtApply||{};
var SUF={annotated:'.annotated.md',quality_fix:'.quality_fix.md'},SRC={annotated:'批注改写',quality_fix:'质量环修复'},BIG=16000;
function g(id){return document.getElementById(id);}
function err(m){var e=g('art-apply-err');if(e&&!g('viewer').hidden){e.hidden=0;e.textContent=m;}else toast(m,'error');}
// 内容自带 normal 容器；#viewer-body 默认 pre-wrap 勿改。
A.open=function(s){A.source=s;A.big=0;A.same=0;A.g=1;
var v=g('viewer');v.setAttribute('aria-describedby','art-apply-bk');
g('viewer-title').textContent='AI 建议的应用';
var vb=g('viewer-body');
vb.innerHTML='<div class="art-apply" style="white-space:normal"><p class="action-hint">来源：<b id="art-apply-src"></b> <span id="art-apply-n"></span> · 范围 <label><input type="radio" name="as" value="all" checked>整篇</label> <label><input type="radio" name="as" value="selection">仅本条</label> <span id="art-apply-sh"></span></p>'+
'<p class="action-hint" id="art-apply-err" role="alert" hidden></p>'+
'<div class="sbs-grid"><div class="sbs-col"><div class="sbs-head">现在（正文）</div><div class="sbs-body" id="art-apply-old"></div></div><div class="sbs-col"><div class="sbs-head">AI 的建议</div><div class="sbs-body" id="art-apply-new"></div></div></div>'+
'<details style="margin-top:8px"><summary class="action-hint">全部改动</summary><div class="sbs-body" id="art-apply-diff"></div></details>'+
'<div class="art-apply-foot"><span class="action-hint" id="art-apply-bk">应用前会自动备份，可在版本池回退（保留 5 份）</span><span style="flex:1"></span><button class="btn" id="art-apply-backup" type="button">打开备份对比</button><button class="btn" id="art-apply-close" type="button">关闭</button><button class="btn btn-primary" id="art-apply-go" type="button">应用到正文</button></div></div>';
g('art-apply-backup').onclick=function(){A.close();setTab('versions',true);};
g('art-apply-close').onclick=A.close;g('art-apply-go').onclick=A.go;
vb.onchange=A.sync;
g('art-apply-src').textContent=SRC[s];
g('art-apply-old').textContent=g('art-apply-new').textContent='载入中…';g('art-apply-err').hidden=true;A.sync();
var p=A.path.replace(/\.md$/,'')+SUF[s];
if(s==='annotated')getJSON('/api/annotations?path='+encodeURIComponent(A.path)).then(function(r){var n=(r.annotations||[]).length,e=g('art-apply-n');if(n&&e)e.textContent='· '+n+' 条批注';},function(){});   // 批注数自己取：不依赖编辑器是否装载过
Promise.all([getJSON('/api/article/body?path='+encodeURIComponent(A.path)),getJSON('/api/article/body?path='+encodeURIComponent(p))]).then(function(r){
var a=r[0].content||'',b=r[1].content||'';
if(!g('art-apply-old'))return;   // 容器可能已被替换
g('art-apply-old').textContent=a;g('art-apply-new').textContent=b;
var dd=g('art-apply-diff');
if(a.length>BIG){A.big=1;A.same=a===b;dd.innerHTML='<p class="action-hint">文章较长（'+a.length+' 字），不展示整篇逐行对照。</p>';}   // 超大文章不跑整篇 LCS（§八）
else{dd.innerHTML=diffHtml(a,b);var n=(dd.innerHTML.match(/<span class="dl-/g)||[]).length;A.same=!n||a.trim()===b.trim();if(n&&s!=='annotated')g('art-apply-n').textContent+=' · '+n+' 行改动';}   // 质量环来源：对开对照里的改动行数（轮次/修复数产物不带，见实施回写）
A.sync();
},function(e){err('读取'+SRC[s]+'产物失败：'+((e&&e.message)||e)+'——先运行一次');});
openDlg('viewer');};
A.close=function(){closeDlg('viewer');};
A.go=function(){
var go=g('art-apply-go'),r=g('viewer-body').querySelector('input[name=as]:checked'),v=r?r.value:'all',k=v==='selection'?A.sel():'';
if(v==='selection'&&!k){err('先在正文里选中要替换的段落');return;}
if(state.editLoaded&&state.editPath===A.path&&state.saveSt==='dirty'){err('正文有未保存修改，先保存（⌘S）或撤销后再应用');return;}
go.disabled=true;go.textContent='应用中…';g('art-apply-err').hidden=true;   // 防双击
var b={article:A.path,source:A.source,scope:v,confirm:true};if(k)b.selected=k;
postJSON('/api/article/apply',b).then(function(x){
A.close();A.applied=x.applied;
toast('已应用改正，原稿已备份（保留 5 份）','success',{label:'打开备份',fn:function(){setTab('versions',true);}});
state.editLoaded=0;   // 正文已换：下次进编辑 tab 重拉
return loadDetail(A.path,true).then(function(){viewRepaint('article');});
},function(e){go.disabled=!!A.same;go.textContent='应用到正文';if(k)artLocate(k);err((e&&e.message)||'应用失败');});};
})();
