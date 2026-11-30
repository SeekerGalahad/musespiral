var PA={mode:'compose',busy:0,err:'',cands:[],critique:[],sel:-1,n:0,oid:null,again:0};
function aiOid(){return PM.draft?'@'+PM.gen:(pk()?pk().id:'');}
function aiDrop(){PA.cands=[];PA.critique=[];PA.sel=-1;PA.err='';PA.again=0;PA.n++;PA.busy=0;pa();}
function aiSync(){
var o=aiOid();if(o===PA.oid)return;
PA.oid=o;
if(PA.mode!=='refine')return;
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
var prof=pfv('pm-f-prof').trim();if(prof)body.profile=prof;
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
if(!(PM.draft||pk())){PM.gen++;PM.sel='';PM.draft=true;PM.ai=0;pe(pk(),true);pl();}
else if(dty(pk())&&!(await askConfirm({title:'采纳草稿',message:'编辑器里有未保存的改动，采纳会覆盖它们。',confirmText:'覆盖并采纳'})))return;
if(stale())return;
if(PM.draft&&!pfv('pm-f-body').trim())PM.ai=1;
if(PA.mode==='compose'&&c.title)$('pm-f-title').value=c.title;
$('pm-f-body').value=c.body;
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
