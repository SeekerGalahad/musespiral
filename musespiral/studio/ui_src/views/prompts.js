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
