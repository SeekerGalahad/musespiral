var PM_SIZES=["1:1","16:9","9:16"];
var PVSZ={"1:1":"1024x1024","3:2":"1536x1024","16:9":"1536x864","9:16":"864x1536"};
var E=esc;
var PM_ORIGIN={manual:'手写',ai:'AI 起草',history:'历史存入',import:'导入',seed:'模板'};
var PM={items:[],sel:'',q:'',kind:'all',star:false,tag:'',fail:'',loaded:false,rec:null,draft:false,tab:'ver',diff:0,gen:0,seq:0,busy:false,rsLock:0,ai:0};
var __pmParts={};
function pmPart(n){
if(!__pmParts[n])__pmParts[n]=__loadScript('assets/views/prompts-'+n+'.js').catch(function(err){delete __pmParts[n];throw err;});
return __pmParts[n];
}
function pmIoFail(){toast('导入导出面板加载失败，请刷新页面重试',ER);}
function aiSync(){}
function pq(){var s='?sort=updated';if(PM.kind!=='all')s+='&kind='+encodeURIComponent(PM.kind);if(PM.star)s+='&starred=1';if(PM.tag)s+='&tag='+encodeURIComponent(PM.tag);if(PM.q.trim())s+='&q='+encodeURIComponent(PM.q.trim());return s;}
async function ld(){
var g=++PM.seq;
try{var d=await getJSON('/api/prompts'+pq());if(g!==PM.seq)return;PM.items=d.items||[];PM.fail='';PM.loaded=true;}
catch(err){if(g!==PM.seq)return;PM.fail=err.message||'服务未响应';}
var editing=PM.draft||dty(pk());
if(PM.sel&&!PM.items.some(function(r){return r.id===PM.sel;}))PM.sel=editing?PM.sel:'';
if(!PM.sel&&PM.items.length&&!editing)PM.sel=PM.items[0].id;
ph();pl();pt();
if(editing)return;
if(PM.sel)await op(PM.sel);else pe(null);
}
function ph(){
var n=PM.items.length,star=PM.items.filter(function(r){return r.starred;}).length,sub=$('pm-sub');
if(sub)sub.textContent=n?'共 '+n+' 条'+(star?' · 常用 '+star:''):'把一个好写法存下来，下次改两个词就能用。';
}
function ss(body){var out=[],m,re=/\{\{([^{}]+)\}\}/g;while((m=re.exec(String(body||'')))){var k=m[1].trim();if(k&&out.indexOf(k)<0)out.push(k);}return out;}
function pl(){
var box=$('pm-list');if(!box)return;
if(PM.fail){box.innerHTML='<div class="pm-empty"><div class="pm-et">读列表失败</div><p class="pm-ex">'+E(PM.fail)+'</p><button class="btn" data-pmretry="1">重试</button></div>';return;}
if(!PM.loaded){box.setAttribute('aria-busy','true');box.innerHTML='<div class="skel" aria-hidden="true">'+skelRows(4)+'</div>';return;}
box.removeAttribute('aria-busy');
if(!PM.items.length){
var hasFilter=PM.q.trim()||PM.kind!=='all'||PM.star||PM.tag;
box.innerHTML='<div class="pm-empty"><div class="pm-et">'+(hasFilter?'没有匹配的结果':'还没有提示词')+'</div><p class="pm-ex">'+(hasFilter?'换个词，或清除筛选':'存下常用写法；右侧「AI 起草」可让 AI 先写一版。')+'</p>'+(hasFilter?'<button class="btn" data-pmclear="1">清除筛选</button>':'<button class="btn" data-pmseed="1">载入起步模板</button>')+'</div>';return;}
box.innerHTML=PM.items.map(function(r){
var sl=(r.slots||[]).map(function(s){return '<span class="pm-slot">{{'+E(s)+'}}</span>';}).join('');
return '<div class="pm-item'+(r.id===PM.sel?' is-active':'')+'"><button class="pm-main" data-pid="'+E(r.id)+'" aria-pressed="'+(r.id===PM.sel)+'" aria-label="'+(PM.pick?'用「':'')+E(r.title||'（未命名）')+(PM.pick?'」生成':'')+'"><span class="pm-t">'+E(r.title||'（未命名）')+'</span><span class="pm-x">'+E(r.excerpt||'')+'</span><span class="pm-m"><span>v'+(r.version||0)+'</span>'+sl+'</span></button><button class="pm-star" data-pstar="'+E(r.id)+'" aria-pressed="'+(r.starred?'true':'false')+'" aria-label="'+(r.starred?'取消常用':'设为常用')+'">'+I('star')+'</button></div>';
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
PM.rec=isNew?null:rec||null;
if(!rec||isNew){var tb=$('pm-tabs');if(tb)tb.hidden=true;$('pm-tp-ver').innerHTML='';$('pm-tp-use').innerHTML='';}
if(!rec){box.innerHTML='<div class="pm-none">从左边选一条提示词，就在这里改。</div>';
 if(kind)kind.hidden=true;
 pu();aiSync();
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
pu();aiSync();
}
function cu(rec){var v=(rec&&rec.versions)||[];return v.reduce(function(a,x){return !a||x.v>a.v?x:a;},null)||{v:0,body:'',negative:''};}
function df(a,b){
a=String(a||'');b=String(b||'');var i=0,j=0,k=a.length,l=b.length,p='',q='';
while(i<k&&j<l&&a[i]===b[j])p+=a[i++],j++;
while(k>i&&l>j&&a[k-1]===b[l-1])q=a[--k]+q,l--;
var m=(k>i?'<del class="pm-dl">'+E(a.slice(i,k))+'</del>':'')+(l>j?'<ins class="pm-ins">'+E(b.slice(j,l))+'</ins>':'');
return m?'<div class="pm-diff">'+E(p)+m+E(q)+'</div>':'';}
function pmProfOpts(cur){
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
var pv=s.versions||{},vr=(rec.versions||[]).filter(function(x){return pv[String(x.v)];}).sort(function(a,b){return b.v-a.v;});
ub.innerHTML='<div class="pm-stats"><div class="pm-stat"><b>'+a+'</b><span>生成预览</span></div><div class="pm-stat"><b>'+b2+'</b><span>存为素材</span></div><div class="pm-stat"><b>'+(a?Math.round(b2/a*100)+'%':'—')+'</b><span>采纳率</span></div></div>'+(vr.length?'<p class="action-hint" style="margin:4px 0 0">按版本</p>'+vr.map(function(x){var c=pv[String(x.v)];return '<div class="pm-vrow"><b>v'+x.v+'</b><span class="pm-vm">预览 '+(c.previewed||0)+' · 采纳 '+(c.adopted||0)+'</span></div>';}).join(''):'')+'<p class="action-hint">'+(s.last_used_at?E(String(s.last_used_at).replace('T',' ')):'还没用过')+'</p>';}
}
var PM_RS_GUARD_MS=400;
async function rs(v){
var rec=pk(),g=PM.gen;if(!rec||!rec.id||PM.busy)return;
PM.busy=true;
try{
if(!await lv())return;
var r=await postJSON('/api/action/prompt_restore',{confirm:true,id:rec.id,version:v});
PM.diff=0;if(g===PM.gen)PM.rec=null;await ld();
PM.rsLock=1;setTimeout(function(){PM.rsLock=0;},PM_RS_GUARD_MS);
var warn=Array.isArray(r.warnings)?r.warnings:[];
toast('已恢复到 v'+r.version+(r.evicted?'（v'+r.evicted+' 已出列）':'')+(warn.length?'；注意：'+warn.join('；'):''),warn.length?WN:OK);
}catch(e){toast(e.message||'恢复失败',WN);}
finally{PM.busy=false;}
}
function tb(k){PM.tab=k;var el=$('pm-tb-'+k);if(el)el.focus();pd();}
function pmTabKey(e){if(e.key!=='ArrowLeft'&&e.key!=='ArrowRight')return;e.preventDefault();tb(PM.tab==='ver'?'use':'ver');}
function pfv(id){var el=$(id);return el?el.value:'';}
function tp(s){return String(s||'').split(/[，,\n]/).map(function(x){return x.trim();}).filter(Boolean);}
function dty(rec){
if(!rec||!rec.versions)return false;
var c=cu(rec),p=rec.params||{};
return pfv('pm-f-title')!==(rec.title||'')||pfv('pm-f-body')!==(c.body||'')||pfv('pm-f-neg')!==(c.negative||'')||
pfv('pm-f-size')!==(p.size||'')||pfv('pm-f-prof')!==(p.profile||'')||
JSON.stringify(tp(pfv('pm-f-tags')))!==JSON.stringify(rec.tags||[])||pfv('pm-f-notes')!==(rec.notes||'');
}
function prMark(){
var rec=pk(),dirty=dty(rec);var dab=$('pm-f-dirty'),sv=$('pm-f-save'),rs=$('pm-f-reset');
if(dab)dab.hidden=!dirty;if(sv)sv.disabled=!dirty;if(rs)rs.disabled=PM.draft?false:!dirty;
}
function pk(){
if(PM.draft)return {id:'',kind:'image',title:'',starred:false,tags:[],notes:'',slots:{},params:{},versions:[{v:1,body:'',negative:''}],source:{origin:'manual'},stats:{previewed:0,adopted:0,last_used_at:''}};
return PM.rec&&PM.rec.id===PM.sel?PM.rec:null;
}
async function lv(){
if(!(PM.draft||dty(pk())))return true;
return askConfirm({title:'放弃更改',message:'还没保存，切走会丢掉。',confirmText:'切走'});
}
function un(){PM.draft=false;PM.rec=null;PM.sel='';pe(null);pl();}
async function op(id){
var g=++PM.gen;PM.sel=id;pl();
try{var d=await getJSON('/api/prompt?id='+encodeURIComponent(id));
if(g!==PM.gen||PM.draft)return;
var rec=d.record;rec._neg=d.negative_policy;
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
if(g===PM.gen)un();await ld();toast('已删除',OK);
}
async function sv(){
var rec=pk();if(!rec||PM.busy)return;
var isNew=!rec.id,g=PM.gen;
function bad(m){toast(m,WN);}
var title=pfv('pm-f-title'),body=pfv('pm-f-body');
if(!title.trim()){bad('标题不能为空');$('pm-f-title').focus();return;}
if(!body.trim()){bad('正文不能为空');$('pm-f-body').focus();return;}
var payload={confirm:true,title:title.trim(),body:body,negative:pfv('pm-f-neg'),tags:tp(pfv('pm-f-tags')),notes:pfv('pm-f-notes')};
if(!isNew){payload.id=rec.id;payload.message='手动修改';}
else if(PM.ai)payload.origin='ai';
var sz=pfv('pm-f-size').trim(),pf=pfv('pm-f-prof').trim(),params={};
if(sz)params.size=sz;if(pf)params.profile=pf;
payload.params=params;
PM.busy=true;
try{
var r=await postJSON('/api/action/prompt_save',payload);
if(g===PM.gen){
if(r.id)PM.sel=r.id;
PM.draft=false;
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
if(!await lv())return;
PM.gen++;PM.sel='';PM.draft=true;PM.ai=0;pe(pk(),true);pl();
var t=$('pm-f-title');if(t)t.focus();
}
async function sw(id){
if(!await lv())return;
PM.draft=false;PM.sel=id;pvReset('');await op(id);
}
function pmEditClick(e){
if(e.target.closest('#pm-f-save')){sv();return;}
var szb=e.target.closest('[data-pmsize]');
if(szb){var h=$('pm-f-size');if(h)h.value=szb.getAttribute('data-pmsize');QA('#pm-ebody [data-pmsize]').forEach(function(x){x.setAttribute('aria-pressed',x===szb?'true':'false');});prMark();return;}
if(e.target.closest('#pm-f-del')){dl();return;}
if(e.target.closest('#pm-f-reset')){if(PM.draft)un();else if(pk())pe(pk());return;}
if(e.target.closest('#pm-tb-ver')){tb('ver');return;}
if(e.target.closest('#pm-tb-use')){tb('use');return;}
if(e.target.closest('#pm-ver-diff')){PM.diff=PM.diff?0:1;pd();return;}
var rb=e.target.closest('[data-pmrestore]');if(rb){if(!PM.rsLock)rs(+rb.getAttribute('data-pmrestore'));return;}
}
function bp(){
on2('pm-new',nw);
on2('pm-export',function(){pmPart('io').then(function(){pmExport();},pmIoFail);});
on2('pm-import',function(){pmPart('io').then(function(){pmImportOpen();},pmIoFail);});
on2('pm-pick-x',function(){PM.pick='';psub();});
var q=$('pm-q');if(q)q.addEventListener('input',function(){clearTimeout(PM.t);PM.t=setTimeout(function(){PM.q=this.value;ld();}.bind(this),220);});
on2('pm-star-chip',function(){PM.star=!PM.star;this.setAttribute('aria-pressed',PM.star?'true':'false');ld();});
var kinds=$('pm-kinds');if(kinds)kinds.addEventListener('click',function(e){
var c=e.target.closest('[data-kind]');if(!c||c.disabled)return;
PM.kind=c.getAttribute('data-kind');QA('#pm-kinds [data-kind]').forEach(function(x){x.setAttribute('aria-pressed',x===c?'true':'false');});ld();});
var list=$('pm-list');if(list)list.addEventListener('click',function(e){
var s=e.target.closest('[data-pstar]');if(s){e.stopPropagation();st(s.getAttribute('data-pstar'));return;}
var b=e.target.closest('[data-pid]');if(b){
var pid=b.getAttribute('data-pid');if(PM.pick){applyFromLib(pid);return;}
sw(pid);return;}
if(e.target.closest('[data-pmretry]')){ld();return;}
if(e.target.closest('[data-pmseed]')){pmPart('io').then(function(){pmSeed();},pmIoFail);return;}
if(e.target.closest('[data-pmclear]')){PM.q='';PM.kind='all';PM.star=false;PM.tag='';if($('pm-q'))$('pm-q').value='';QA('#pm-kinds [data-kind]').forEach(function(x){x.setAttribute('aria-pressed',x.getAttribute('data-kind')==='all'?'true':'false');});$('pm-star-chip').setAttribute('aria-pressed','false');ld();return;}
});
var tags=$('pm-tags');if(tags)tags.addEventListener('click',function(e){
var t=e.target.closest('[data-ptag]');if(!t)return;var v=t.getAttribute('data-ptag');PM.tag=PM.tag===v?'':v;ld();});
var tw=$('pm-tabs');if(tw)tw.addEventListener('keydown',pmTabKey);
var ed=$('pm-editor');if(ed)ed.addEventListener('click',pmEditClick);
var us=$('pm-use');
if(us){us.addEventListener('click',pmUseClick);
us.addEventListener('input',pvTyped);us.addEventListener('change',pvTyped);}
}
bp();
VAPI.prompts={enter:async function(route){
try{await pmPart('copilot');}catch(err){toast('AI 起草面板加载失败，请刷新页面重试',ER);}
var q=route.params.get('q');if(q!=null&&q!==PM.q&&$('pm-q'))$('pm-q').value=q;
if(q!=null)PM.q=q;
if(!state.settings)await loadSettings();
await ld();
var pick=route.params.get('pick');
PM.pick=route.params.get('gen')?'1':'';
psub();
if(pick){PM.draft=false;PM.sel=pick;pl();await op(pick);return;}
}};
async function applyFromLib(id){
var rec=null;
try{rec=(await getJSON('/api/prompt?id='+encodeURIComponent(id))).record;}catch(e){toast('读取失败：'+e.message,ER);return;}
if(!rec){toast('这条提示词读不到',ER);return;}
var c=cu(rec),sl=ss(c.body);
if(sl.length){toast('这条有 '+sl.length+' 个变量，先去右侧「使用」填值再生成',WN);return;}
var p=rec.params||{},ps=String(p.size||'');
state.gen.fromLib={id:String(rec.id||''),body:String(c.body||''),size:PVSZ[ps]||(/^\d{2,5}x\d{2,5}$/.test(ps)?ps:''),profile:p.profile||''};
PM.pick='';
location.hash='#material';
}
function psub(){
var bar=$('pm-pick');
if(!bar)return;
bar.hidden=!PM.pick;
if(PM.pick)bar.querySelector('span').textContent='挑一条提示词填进素材库生成面板（带变量且未填值的会提示先用「使用」）';
}
var PV={id:'',vals:Object.create(null),busy:0,img:null,err:'',miss:[],ad:0,n:0};
function pvReset(id){PV.id=id;PV.vals=Object.create(null);PV.busy=0;PV.img=null;PV.err='';PV.miss=[];PV.ad=0;PV.n=0;return PV;}
function pvHas(name){return Object.prototype.hasOwnProperty.call(PV.vals,name);}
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
var sl=ss(cu(rec).body),d=rec.slots||{},h='',im=PV.img,mi=PV.miss||[];
var mp=(((state.settings||{}).ai||{}).media||{}),pr=mp.profiles||{},pn=String((rec.params||{}).profile||mp.default||''),mm=$('pm-use-model');
if(mm)mm.textContent=(pr[pn]||{}).model||(Object.keys(pr).length?'':'未配置媒体档案');
h+=sl.length?'<div class="pm-slots">'+sl.map(function(n){
var o=d[n]||{},v=pvHas(n)?PV.vals[n]:'',ch=o.choices,at=' data-pvslot="'+E(n)+'"'+(mi.indexOf(n)>=0?' aria-invalid="true"':''),c;
if(Array.isArray(ch)&&ch.length)c='<select class="input"'+at+'><option value="">请选择</option>'+ch.map(function(x){return '<option'+(v===x?' selected':'')+'>'+E(x)+'</option>';}).join('')+'</select>';
else c='<input class="input"'+at+' value="'+E(v)+'">';
return '<label class="pm-slotf"><span>'+E(o.label||n)+'</span>'+c+(o.hint?'<small class="pm-hint">'+E(o.hint)+'</small>':'')+'</label>';}).join('')+'</div>'
:'<p class="pm-todo">这条没有变量，可以直接生成。</p>';
h+='<div class="pm-render" id="pm-render" tabindex="0" aria-label="最终发给模型的文本">'+pvRender().h+'</div>';
if(rec._neg&&!rec._neg.send&&String(cu(rec).negative||'').trim())h+='<p class="action-hint" id="pm-neg-hint">'+E(rec._neg.hint)+'</p>';
if(PV.err)h+='<p class="pm-err" role="alert">缺少变量：'+E(PV.err)+'</p>';
if(PV.busy)h+='<p class="pm-busy" role="status">正在生成，通常 3–30 秒…</p>';
else if(im)h+='<figure class="pm-shot"><img src="'+E(im.url)+'" alt="生成预览"><figcaption>'+E(im.model+(im.size?' · '+im.size:''))+'</figcaption></figure><div class="pm-acts"><button class="btn btn-primary" id="pm-adopt"'+(PV.ad?' disabled':'')+'>存为素材</button><button class="btn" id="pm-regen">重新生成</button></div>';
else h+='<div class="pm-acts"><button class="btn" id="pm-gen">生成预览</button></div>';
box.innerHTML=h;
}
function pvTyped(e){
var t=e.target;if(!t||!t.getAttribute||!t.getAttribute('data-pvslot'))return;
var n=t.getAttribute('data-pvslot'),v=String(t.value||'').trim();
if(v)PV.vals[n]=v;else delete PV.vals[n];
var el=$('pm-render');if(el)el.innerHTML=pvRender().h;
}
function pvTake(){PV.vals=Object.create(null);QA('#pm-use-body [data-pvslot]').forEach(function(el){var v=String(el.value||'').trim();if(v)PV.vals[el.getAttribute('data-pvslot')]=v;});}
async function pg(){
var rec=pk(),n=++PV.n;if(!rec||!rec.id||PV.busy)return;
pvTake();var r=pvRender();
if(r.miss.length){
PV.err=r.miss.map(function(x){return (((pk()||{}).slots||{})[x]||{}).label||x;}).join('、');PV.miss=r.miss;pu();
var f=QA('#pm-use-body [data-pvslot]').filter(function(x){return r.miss.indexOf(x.getAttribute('data-pvslot'))>=0;})[0];
if(f)f.focus();return;}
PV.err='';PV.miss=[];PV.busy=1;pu();
try{var d=await postJSON('/api/action/generate_image',{confirm:true,prompt_id:rec.id,values:PV.vals});
if(n!==PV.n||PV.id!==rec.id)return;
PV.busy=0;PV.img={url:d.url,model:d.model,size:d.size||''};pu();prf(rec);}
catch(e){if(n!==PV.n||PV.id!==rec.id)return;PV.busy=0;pu();toast('生成失败：'+e.message,ER);}
}
async function prf(rec){
try{var d=await getJSON('/api/prompt?id='+encodeURIComponent(rec.id)),r=d&&d.record;
if(!r||r.id!==rec.id||PM.draft||!PM.rec||PM.rec.id!==rec.id)return;
r._neg=d.negative_policy;PM.rec=r;
var i=PM.items.findIndex(function(x){return x.id===r.id;});if(i>=0)PM.items[i]=io(r);pd();}
catch(e){}
}
async function padr(){
var rec=pk(),img=PV.img,n=PV.n;if(!rec||!img||PV.ad)return;
PV.ad=1;pu();
try{await postJSON('/api/action/adopt_generated',{confirm:true,preview_id:img.url.split('id=')[1]});
if(n!==PV.n||PV.id!==rec.id){PV.ad=0;return;}
PV.ad=0;PV.img=null;pu();prf(rec);}
catch(e){PV.ad=0;pu();toast('存为素材失败：'+e.message,ER);}
}
function pmUseClick(e){
if(e.target.closest('#pm-gen'))return pg();
if(e.target.closest('#pm-adopt'))return padr();
if(e.target.closest('#pm-regen')){PV.img=null;PV.err='';pu();}
}
