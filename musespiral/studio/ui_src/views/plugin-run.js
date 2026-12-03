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
