/*! 生成面板共享块（C4/C5）。MG.mount(el,opts)/MG.mountDrawer(opts)。*/
(function(){
'use strict';
var MG=window.MG=window.MG||{};
var E=esc,WN='warning',ER='error',OK='success';
var CTX={material:'素材库',prompts:'提示词',compose:'创作台',editor:'编辑器',cover:'封面'};
var KEY={compose:'存入并插入正文',editor:'存入并插入正文',cover:'存入并设为封面'},LIB={material:1,prompts:1};   // LIB=采纳条是终点的上下文：可再采纳一次 / 存为提示词
var GEN='/api/action/generate_image',EDI='/api/action/edit_image';
var uid=0,PD={};
function mkRid(){var o='',h='0123456789abcdef',i=0;for(;i<16;i++)o+=h[Math.floor(Math.random()*16)];return o;}
function shell(s){
var u=s.uid;
return `<div class="drawer-head"><b data-mg="ttl">生成图片</b><button class="btn btn-ghost btn-icon" data-mg="close" aria-label="关闭生成面板">${I('close')}</button></div>
<button class="mg-slimbar" data-mg="expand">${I('image')}<span>生成图片</span></button>
<div class="mg-body">
<p class="badge warn mg-note" data-mg="warn" role="status" hidden></p><div class="chips" data-mg="ctx"></div>
<div class="mg-sect"><div class="action-row"><label for="mg-p-${u}">画面描述</label><button class="btn" data-mg="pick">从提示词库选</button><a class="btn btn-ghost" data-mg="openp" hidden>在提示词中心打开 ↗</a></div>
<textarea id="mg-p-${u}" class="input mg-prompt" data-mg="body" placeholder="画面描述"></textarea>
<div class="mg-pick" data-mg="pbox" hidden><input class="input" data-mg="pq" aria-label="搜索提示词库" placeholder="搜索提示词库"><div data-mg="plist"></div></div>
<div class="mg-slots" data-mg="slots" hidden></div>
<details class="mg-fold" data-mg="fold"${s.drawer?'':' open'}><summary data-mg="fsum">参数</summary><div class="action-row"><select class="input" data-mg="size" aria-label="画幅">${RATIO_PX.map(function(z){return `<option value="${z[1]}">${z[0]} · ${z[1]}</option>`;}).join('')}</select><select class="input" data-mg="profile" aria-label="媒体档案"></select></div></details>
<div class="action-row"><button class="btn btn-primary" data-mg="gen">生成</button><button class="btn" data-mg="cancel" hidden>取消</button></div></div>
<div class="mg-sect"><p class="badge fail mg-note" data-mg="fail" role="alert" hidden></p><div data-mg="stage"></div><p class="action-hint" data-mg="cnote" hidden></p><div data-mg="strip"></div>
<div class="action-row" data-mg="erow" hidden><input class="input" data-mg="ins" aria-label="修图指令" placeholder="例：把背景换成暖色调极简桌面 / 去掉左下角文字 / 换成水彩风"><button class="btn" data-mg="edit">修图 ↗</button></div>
<p class="action-hint" data-mg="enote" hidden>描述要改什么；不支持涂抹、选区与滤镜。将发起 1 次修图（约 ¥0.2–0.35）；取消或关闭同样计费</p></div>
<div class="mg-adopt" data-mg="adopt" hidden><label class="field">标题<input class="input" data-mg="title" maxlength="80"></label>
<label class="field">集合<i class="mg-dot" data-mg="dot" hidden></i><select class="input" data-mg="coll"></select></label>
<div class="action-row" data-mg="newc" hidden><input class="input" data-mg="ncn" maxlength="24" aria-label="新集合名称" placeholder="新集合名称（≤24 字）"><span class="chips" data-mg="ncd"></span></div>
<div class="chips" data-mg="tags"></div><label class="field">标签<input class="input" data-mg="tagin" maxlength="24" list="mg-dl-${u}" placeholder="输入标签，回车添加"><datalist id="mg-dl-${u}" data-mg="dl"></datalist></label>
<label class="field"><input type="checkbox" data-mg="on" checked>启用<small>进入选题推荐的候选池；不影响素材库可见性</small></label>
<p class="badge warn mg-note" data-mg="awarn" role="status" hidden></p>
<div class="action-row"><button class="btn btn-primary" data-mg="key">存入素材库</button><button class="btn" data-mg="tolib" hidden>存为提示词</button><span class="badge pass mg-done" data-mg="done" role="status" hidden></span></div></div>
</div>`;
}

function profs(s){
var q=s.q('profile'),m=((state.settings||{}).ai||{}).media||{},pr=m.profiles||{},ns=Object.keys(pr);
s.profOK=!!ns.length;
if(!s.profile||!pr[s.profile])s.profile=m.default&&pr[m.default]?m.default:(ns[0]||'');
q.innerHTML=ns.length?ns.map(function(n){var p=pr[n]||{};return `<option value="${E(n)}"${n===s.profile?' selected':''}>${E(n)} · ${E(p.model||'')}${p.configured?'':'（未配置）'}</option>`;}).join(''):`<option value="">${s.setTried?'（未配置媒体档案）':'（档案读取失败）'}</option>`;
q.disabled=!ns.length;
}
function stage(s){
var n=node(s),q=s.q('stage');
if(s.st==='gen'){q.innerHTML='<div class="mg-stage" role="status" aria-live="polite"><div class="mg-skel" aria-hidden="true"></div><p><i class="mg-spin" aria-hidden="true"></i>正在生成，通常 3–30 秒…（取消或关闭面板只停本页显示，已发起的生成仍会计费）</p></div>';return;}
if(!n){q.innerHTML=`<div class="mg-stage">${I('image')}<p>填好提示词后点生成</p></div>`;return;}
var m=s.meta[n.preview_id]||{};
q.innerHTML=`<div class="mg-main"><img class="mg-img" alt="${E(String(s.q('body').value||'').replace(/\s+/g,' ').slice(0,60)||'生成结果')}" src="${E(src(n,s))}">${s.st==='edit'?`<span class="badge mg-busy" role="status"><i class="mg-spin" aria-hidden="true"></i>正在修图 v${s.nodes.length+1}…</span>`:''}${s.ctx==='cover'?`<div class="mg-crop" aria-hidden="true"><i style="${cropStyle(n,s.platform)}"></i></div>`:''}</div><p class="action-hint" style="font-family:var(--font-mono)">${E([n.w&&n.h?n.w+'×'+n.h:'',m.model||'',m.sec?m.sec+'s':'','第 '+(s.nodes.indexOf(n)+1)+' 版'].filter(Boolean).join(' · '))}</p>`;
}
function strip(s){
var L=s.nodes,q=s.q('strip'),tf=s.treeFail?`<p class="action-hint">${E(s.treeFail)}</p>`:'';
if(s.tb){q.innerHTML='<div class="mg-nodes" role="progressbar" aria-label="正在读取版本列表">'+'<i class="mg-thumb mg-skel" aria-hidden="true"></i>'.repeat(3)+'</div>'+tf;return;}   // 加载态：骨架 3 个方块（§八）
if(!L.length){q.innerHTML='';return;}
if(L.length<2){q.innerHTML=`<p class="action-hint">还没有修过</p>${tf}`;return;}
var h='';
L.forEach(function(n,k){var p=parentIdx(L,n);if(p>=0)h+=`<path d="M${p*48+22} 0v5h${(k-p)*48}v-5"/>`;});
q.innerHTML=`<div class="mg-nodes" role="radiogroup" aria-label="预览版本">${L.map(function(n,k){var on=n.preview_id===s.cur,ad=n.adopted;
return `<button class="mg-node" role="radio" data-mg="node" data-i="${k}" aria-checked="${on}" tabindex="${on?0:-1}" title="${E(n.edit_instruction||'')}">${ad?`<span class="mg-link" aria-hidden="true">${I('image')}</span>`:''}<img class="mg-thumb" alt="" src="${E(src(n,s))}">${ad?'<span class="badge pass mg-badge">已采纳</span>':(k===0&&parentIdx(L,n)<0?'<span class="badge mg-badge">根</span>':'')}<span>v${k+1}</span></button>`;}).join('')}<button class="btn mg-add" data-mg="add" aria-label="以选中版本为父再修一版">${I('plus')}</button></div>${h?`<svg class="mg-fork" width="${L.length*48}" height="10" aria-hidden="true">${h}</svg>`:''}${L.length>=8?'<p class="action-hint">新版本会替换最早的预览（预览只保留 24 小时）</p>':''}${tf}`;
}
function paint(s){
var n=node(s),q=s.q,d=s.st,busy=d==='gen'||d==='edit';
q('ttl').textContent='生成图片'+(s.drawer?' · '+(CTX[s.ctx]||s.ctx):'');
profs(s);
var w=q('warn');
w.hidden=s.profOK||!s.setTried;
w.innerHTML=state.settings?'先去设置里配置媒体档案 <a href="#settings">去设置</a>':'媒体档案读取失败，请刷新页面重试';
q('gen').disabled=!s.profOK||busy;q('edit').disabled=busy;q('cancel').hidden=!(d==='gen'||d==='edit');
var sz=q('size').selectedOptions[0],lab=sz?sz.textContent:'';
q('fsum').textContent='参数：'+lab+' · '+(s.profile||'默认档案');
var B='<span class="badge queued">';q('ctx').innerHTML=B+E(CTX[s.ctx]||s.ctx)+'</span>'+B+'画幅 '+lab+'</span>'+(s.ctx==='cover'?B+E(coverSpec(s.platform).t)+'</span>':'');
stage(s);strip(s);
var f=q('fail');f.hidden=d!=='fail';
if(d==='fail')f.innerHTML=`${E(s.err)}<button class="btn" data-mg="retry">重试</button><button class="btn" data-mg="swap">换一个模型</button>`;
q('erow').hidden=q('enote').hidden=!n||d==='gen';
var cn=q('cnote'),cv=s.ctx==='cover'&&n&&d!=='gen'?coverSpec(s.platform):null;
cn.hidden=!cv;
if(cv)cn.textContent=cv.t+' · 从'+(n.w&&n.h&&n.w/n.h>=1?'横':'竖')+'图中心裁切'+((n.w&&n.h?n.w/n.h:cv.r)<cv.r*.6?'；主体偏上会被裁掉，可先修一版（例：把主体移到画面中央）':'');
q('adopt').hidden=!n||d==='gen';
if(!n)return;
var k=q('key'),lib=!!LIB[s.ctx];k.textContent=n.adopted?(lib?'再采纳一次':'已存入'):(KEY[s.ctx]||'存入素材库');k.disabled=(n.adopted&&!lib)||!!s.ad||d==='edit';   // 采纳条是终点的上下文：动作变「再采纳一次」（幂等，可换集合/标签再提）
var tl=q('tolib');tl.hidden=!lib||n.op==='edit'||!!s.tl;   // 存为提示词：只对生成节点（修图节点的 prompt 是指令；生成节点 op=generate）
var dn=q('done');dn.hidden=!n.adopted;
if(n.adopted)dn.innerHTML=`${I('check')}${n.dedup?'（同图，复用既有素材）':'这张已存入素材库'}${n.at?'（'+n.at+'）':''} <a class="btn btn-ghost" href="#material?focus=${E(n.material_id)}">查看素材 ↗</a>`;
q('awarn').hidden=!n.warn;q('awarn').textContent=n.warn||'';
mgColl(s);mgTags(s);
}

// ── 动作 ──
// 在途请求用代际 s.n 作废（取消走 /api/action/media_cancel 中断服务端并回报 billing_status）
function run(s,path,body,ok){
var n=++s.n,t0=Date.now();
if((path===GEN||path===EDI)&&!body.request_id){var rid=mkRid();body.request_id=rid;s.rid=rid;}
paint(s);
postJSON(path,body).then(function(d){
if(n!==s.n)return;s.rid='';ok(d,((Date.now()-t0)/1000).toFixed(1));paint(s);
},function(e){
if(n!==s.n)return;s.rid='';s.st='fail';s.err=e.message||'请求失败';s.last={path:path,body:body};paint(s);
});
}
// 调用点钩子：其失败单独提示
function hook(s,k,d,t){return Promise.resolve().then(function(){if(s.opts[k])return s.opts[k](d);}).catch(function(x){toast(t+((x&&x.message)||x),ER);});}
function gen(s){
var ta=s.q('body'),body=ta.value.trim();
if(!body){toast('请先填写提示词',WN);return ta.focus();}
var miss=slotsOf(body).filter(function(k){return !s.vals[k];});
s.miss=miss;mgSlots(s);if(miss.length){toast('缺少变量：'+miss.join('、'),WN);var f=s.root.querySelector('[aria-invalid="true"]');if(f)f.focus();return;}   // 补齐后点生成即清红框
// 挑自库且正文未改 → 按记录发（服务端渲染）；改过=本地渲染后手写发
var b=s.pid&&body===s.pbody.trim()?{prompt_id:s.pid,values:s.vals}:{prompt:renderSlots(body,s.vals)};
if(s.ctx!=='prompts'){b.size=s.size;if(s.profile)b.profile=s.profile;}b.confirm=true;   // prompts 参数区不可见：不覆盖记录
if(typeof state!=='undefined'&&state&&state.detailPath)b.article=state.detailPath;
s.st='gen';s.err='';
run(s,GEN,b,function(d,sec){
s.meta[d.preview_id]={model:d.model,sec:sec,url:d.url};
s.nodes=[{preview_id:d.preview_id,w:d.width,h:d.height}];
s.cur=d.preview_id;s.st='ok';s.q('title').value=s.ptitle||body.slice(0,40);
hook(s,'onGen',d,'图已生成，但后续动作失败：');
tree(s);
});
}
function edit(s,ins){
var c=node(s);if(!c)return;
if(!ins){toast('请先用一句话描述要改什么',WN);return s.q('ins').focus();}
var b={confirm:true,prompt:ins,base:c.adopted?c.material_id:c.preview_id};
if(s.pid)b.prompt_id=s.pid;if(s.ctx!=='prompts'&&s.profile)b.profile=s.profile;
s.st='edit';s.err='';s.q('ins').value='';
run(s,EDI,b,function(d,sec){
s.meta[d.preview_id]={model:d.model,sec:sec,url:d.url};
if(!s.nodes.some(function(x){return x.preview_id===d.preview_id;}))s.nodes.push({preview_id:d.preview_id,op:'edit',edit_instruction:ins,w:d.width,h:d.height,parent_preview_id:d.parent_preview_id,parent_material_id:d.parent_material_id});
s.cur=d.preview_id;s.st='ok';tree(s);
});
}
function tree(s){
var n=++s.tn;s.tb=1;paint(s);
return getJSON('/api/media/preview/tree?id='+s.cur).then(function(d){
if(n!==s.tn)return;s.tb=0;s.treeFail='';
var L=d.nodes||[];if(!L.some(function(x){return x.preview_id===s.cur;}))L.unshift(node(s));s.nodes=L;paint(s);
}).catch(function(){if(n!==s.tn)return;s.tb=0;s.treeFail='版本列表暂时不可用，主图仍可采纳';paint(s);});
}
// 存为提示词：采纳前读旁车；采纳后带 material_id 回填
function tolib(s){
var n=node(s);if(!n||s.tl)return;
s.tl=1;paint(s);
var b={preview_id:n.preview_id,confirm:true};if(n.adopted)b.material_id=n.material_id;
postJSON('/api/action/prompt_from_preview',b).then(function(r){
toast(r.existing?'已在提示词库里：'+(r.title||r.id):'已存为提示词：'+(r.title||r.id),OK,{label:'去提示词库',fn:function(){location.hash='#prompts?prompt_id='+encodeURIComponent(r.id);}});
},function(e){toast('存为提示词失败：'+((e&&e.message)||e),ER);}).then(function(){s.tl=0;paint(s);});
}
function adopt(s){
var n=node(s),t=s.q('title').value.trim();
if(!n||s.ad)return;
var b={preview_id:n.preview_id,confirm:true,enabled:s.on};
if(t)b.title=t.slice(0,80);
if(s.tags.length)b.tags=s.tags;
if(s.coll==='__new'){var nn=s.q('ncn').value.trim();if(!nn){toast('请先填写新集合的名称',WN);return s.q('ncn').focus();}b.collection_name=nn;if(s.nc.color)b.collection_color=s.nc.color;}
else if(s.coll)b.collection_id=s.coll;
s.ad=1;paint(s);
postJSON('/api/action/adopt_generated',b).then(function(d){
n.adopted=true;n.material_id=d.id;n.dedup=!!d.dedup;n.at=n.at||String((d.material||{}).fetched_at||'').slice(11,16);
var ws=d.warnings||[],col=ws.length&&ws.every(function(w){return w.indexOf('并入集合失败')===0;});
n.warn=ws.length?(col?'已入库，但未加入集合：':'已入库，但未全部完成：')+ws.join('；'):'';
if(Array.isArray(d.tags))s.tags=d.tags.slice();
s.coll=d.collection?d.collection.id:'';
s.q('title').value=(d.material&&d.material.title)||t;
toast('已存入素材库 · 《'+s.q('title').value+'》',OK,{label:'查看',fn:function(){location.hash='#material?focus='+d.id;}});
return hook(s,'onAdopt',d,'已存入素材库，但后续动作失败：').then(function(){return loadColls(s);});
}).catch(function(e){toast('采纳失败：'+((e&&e.message)||e),ER,{label:'重试',fn:function(){adopt(s);}});}).then(function(){s.ad=0;paint(s);});
}
function pickNode(s,i,f){
var n=s.nodes[i];if(!n)return;s.cur=n.preview_id;paint(s);
if(f){var r=s.root.querySelector('.mg-node[aria-checked="true"]');if(r)r.focus();}
}
function tagAdd(s,t){
var v=t.value.trim();if(!v)return;
if(s.tags.indexOf(v)>=0)return toast('标签已存在',WN);
if(s.tags.length>=12)return toast('已达 12 个标签上限，先移除再添加',WN);
s.tags.push(v);t.value='';mgTags(s);
}
function loadPick(s){
var k=++s.pn,q=s.q('pq').value.trim();
getJSON('/api/prompts?sort=updated&kind=image'+(q?'&q='+encodeURIComponent(q):'')).then(function(d){
if(k!==s.pn||!s.pick)return;var L=d.items||[];
s.q('plist').innerHTML=L.length?L.map(function(r){return `<button data-mg="pit" data-v="${E(r.id)}"><b>${E(r.title||'（未命名）')}</b><span>${E(r.excerpt||'')}</span></button>`;}).join(''):'<p class="action-hint">没有匹配的提示词</p>';
}).catch(function(e){if(k===s.pn)s.q('plist').innerHTML=`<p class="action-hint">读取失败：${E(e.message)}</p>`;});
}
function loadColls(s){
return getJSON('/api/materials/collections').then(function(d){s.colls=d.collections||[];}).catch(function(e){s.colls=[];toast('集合列表读取失败：'+(e.message||'服务未响应'),ER);}).then(function(){mgColl(s);});
}
function setPrompt(s,v){
if(typeof v==='string')v={body:v};
s.pid=v.id||'';s.ptitle=v.title||'';s.pbody=String(v.body||'');s.slotDef=v.slots||{};s.vals=Object.assign({},v.values||{});s.miss=[];s.slots=slotsOf(s.pbody);
var z=toPx(v.size);if(z)s.size=z;if(v.profile!=null)s.profile=v.profile;
s.q('body').value=s.pbody;s.q('size').value=s.size;
var a=s.q('openp');a.hidden=!s.pid;a.href='#prompts?from=lib&prompt_id='+encodeURIComponent(s.pid);
mgSlots(s);paint(s);
}
function usePrompt(s,id){
return getJSON('/api/prompt?id='+encodeURIComponent(id)).then(function(d){
var r=d.record;if(!r)throw new Error('这条提示词读不到');
var c=(r.versions||[]).reduce(function(a,x){return !a||x.v>a.v?x:a;},null)||{},p=r.params||{};
s.pick=false;s.q('pbox').hidden=true;
setPrompt(s,{id:r.id,title:r.title,body:c.body||'',slots:r.slots||{},size:p.size,profile:p.profile});
if(s.opts.values){s.vals=Object.assign(s.vals,s.opts.values);mgSlots(s);}
}).catch(function(e){toast('读取提示词失败：'+e.message,ER);});
}
function focus(s){s.root.hidden=false;s.root.classList.remove('mg--slim');s.q('body').focus({preventScroll:true});}
function close(s){
s.n++;idle(s);
if(s.drawer&&!s.nodes.length)s.root.remove();else s.root.hidden=true;   // 抽屉有过结果=只隐藏不销毁（下次同上下文再开即复用）
if(s.opts.onClose)s.opts.onClose();
if(s.from&&s.from.focus&&document.contains(s.from))s.from.focus({preventScroll:true});
}
function slotSet(s,t){var k=t.getAttribute('data-slot'),v=String(t.value||'').trim();if(v){s.vals[k]=v;s.miss=s.miss.filter(function(x){return x!==k;});t.removeAttribute('aria-invalid');}else delete s.vals[k];}   // 填上即消红框

// ── 装配：骨架 + 容器级委托 + Instance ──
function mount(el,opts,drawer){
var o=opts||{};
var s={root:el,drawer:drawer,opts:o,ctx:o.context||'material',uid:++uid,slotDef:{},vals:{},miss:[],slots:[],size:toPx(o.size)||((o.context==='compose'||o.context==='cover')?'1536x864':'1024x1024'),profile:o.profile||'',setTried:!!state.settings,st:'idle',err:'',nodes:[],cur:'',meta:{},n:0,tn:0,colls:[],coll:'',tags:[],nc:{color:'indigo'},on:true,ad:0,pick:false,pn:0,platform:o.context==='cover'?(o.platform||'mp'):'',hs:[]};
if(el._mg)el._mg();
// 卸载旧实例：解绑监听、推进代际（晚到响应作废）、q 改指游离节点（晚到 DOM 写入落空）
el._mg=function(){s.n++;s.tn++;s.q=function(){return document.createElement('i');};s.hs.forEach(function(h){el.removeEventListener(h[0],h[1]);});};
s.q=function(k){return el.querySelector(`[data-mg="${k}"]`);};
if(drawer){el.className='drawer mg mg--drawer';el.id='mg-drawer';el.setAttribute('aria-label','生成图片面板');el.setAttribute('aria-modal','false');if(!el.parentNode)document.body.appendChild(el);}
else el.classList.add('mg','mg--inline');
s.from=document.activeElement;
el.innerHTML=shell(s);
var q=s.q;
// Esc 仅焦点在面板内时关（不吞主区快捷键）；radiogroup ←/→、Enter/空格 确认
var ACT={
gen:function(){gen(s);},key:function(){adopt(s);},tolib:function(){tolib(s);},close:function(){close(s);},expand:function(){focus(s);},
edit:function(){edit(s,q('ins').value.trim());},retry:function(){s.last&&(s.last.path===EDI?edit(s,s.last.body.prompt):gen(s));},
cancel:function(){
var rid=s.rid;s.rid='';s.n++;idle(s);paint(s);
if(rid){
postJSON('/api/action/media_cancel',{confirm:true,request_id:rid}).then(function(r){
var bs=r&&r.billing_status?('（计费状态：'+r.billing_status+'）'):'';
var msg=(r&&r.message?r.message:'已取消')+bs;
toast(msg,r&&r.billing_status==='not_billed'?OK:WN);
}).catch(function(e){toast('取消请求失败：'+((e&&e.message)||e),WN);});
}
},
add:function(){q('ins').focus();},swap:function(){el.classList.remove('mg--slim');q('fold').open=true;q('profile').focus();},
pick:function(){s.pick=!s.pick;q('pbox').hidden=!s.pick;if(s.pick){loadPick(s);q('pq').focus();}},
pit:function(t){usePrompt(s,t.getAttribute('data-v'));},node:function(t){pickNode(s,+t.getAttribute('data-i'),false);},
nc:function(t){s.nc.color=t.getAttribute('data-v');mgColl(s);},
rmtag:function(t){var v=t.getAttribute('data-v');s.tags=s.tags.filter(function(x){return x!==v;});mgTags(s);}};
on(s,'click',function(e){var t=e.target.closest('[data-mg]'),k=t&&t.getAttribute('data-mg');if(ACT[k])ACT[k](t);});
on(s,'input',function(e){
var t=e.target,k=t.getAttribute('data-mg');
if(k==='pq'){clearTimeout(s.pt);s.pt=setTimeout(function(){loadPick(s);},220);return;}
if(k==='body'){s.slots=slotsOf(t.value);mgSlots(s);return;}   // 手写 {{变量}} 也要有填值表单
if(k==='size'){s.size=t.value;paint(s);}
else if(k==='profile'){s.profile=t.value;paint(s);}
else if(k==='coll'){s.coll=t.value;mgColl(s);}
else if(t.hasAttribute('data-slot'))slotSet(s,t);
});
on(s,'change',function(e){if(e.target.getAttribute('data-mg')==='on')s.on=e.target.checked;});
on(s,'keydown',function(e){
if(e.isComposing||e.keyCode===229)return;
var t=e.target,k=t.getAttribute('data-mg'),key=e.key;
if(key==='Escape'){e.stopPropagation();return close(s);}
if(t.getAttribute('role')==='radio'){
if(key==='ArrowRight'||key==='ArrowLeft'||key==='Enter'||key===' '){e.preventDefault();var i=+t.getAttribute('data-i'),n=s.nodes.length;return pickNode(s,(key==='ArrowRight'?i+1:key==='ArrowLeft'?i+n-1:i)%n,true);}
return;}
if(key!=='Enter')return;
if(k==='tagin'){e.preventDefault();tagAdd(s,t);}
else if(k==='pq'){e.preventDefault();clearTimeout(s.pt);loadPick(s);}
});
el.hidden=false;
if(!state.settings)loadSettings().then(function(){s.setTried=true;paint(s);});
loadColls(s);
getJSON('/api/materials/tags').then(function(d){q('dl').innerHTML=(d.tags||[]).map(function(t){return `<option value="${E(t.name)}">`;}).join('');}).catch(function(){});
q('size').value=s.size;paint(s);   // 无条件首帧（设置已就绪时也要画档案/chips/黄条/禁用态）
if(o.slim)el.classList.add('mg--slim');else focus(s);   // 竖条态不走 focus()（会摘掉 mg--slim）
var inst={el:s.root,
setPrompt:function(v){setPrompt(s,v);},
setValues:function(v){s.vals=Object.assign({},v||{});s.miss=[];mgSlots(s);},   // 整表替换：清空的值随之消失
setSize:function(z){z=toPx(z);if(z){s.size=z;q('size').value=z;paint(s);}},
setProfile:function(p){s.profile=p||'';paint(s);},
setContext:function(c){s.ctx=c||'material';if(s.ctx==='cover'&&!s.platform)s.platform=o.platform||'mp';paint(s);},
focus:function(){focus(s);},
result:function(){var n=node(s);return n?Object.assign({},n,s.meta[n.preview_id],{url:src(n,s)}):null;},
close:function(){close(s);}};
// C5：同 context+promptId 再挂载=复用；被外部隐藏（切视图）=回调 onClose、不作废在途
inst.same=function(x){x=x||{};return s.ctx===(x.context||'material')&&(x.promptId||'')===(s.opts.promptId||'');};
inst.reuse=function(x){x=s.opts=x||{};s.from=document.activeElement;if(x.promptId)s.ready=usePrompt(s,x.promptId);if(x.values)inst.setValues(x.values);if(x.platform)s.platform=x.platform;if(!el.parentNode)document.body.appendChild(el);focus(s);if(x.slim)el.classList.add('mg--slim');paint(s);return inst;};
inst.ready=o.promptId?usePrompt(s,o.promptId):Promise.resolve();
el._i=inst;el._mgHide=function(){if(s.opts.onClose)s.opts.onClose();};
if(drawer)PD[s.ctx]=inst;   // 抽屉按上下文各留一份：换上下文只收池（remove 保留状态与在途）
return inst;
}
function on(s,ev,fn){s.root.addEventListener(ev,fn);s.hs.push([ev,fn]);}
function open(el,opts,dr){
if(!dr){if(!el)throw new Error('MG.mount：缺少容器元素');var j=el._i;return j&&j.same(opts)?j.reuse(opts):mount(el,opts,false);}
var c=(opts&&opts.context)||'material',i=PD[c],occ=el&&el._i;   // i=本上下文的老实例（池）
if(occ&&occ!==i)occ.el.remove();   // 占用者换上下文：收池（不推进代际——在途结果照样落回它）
if(i&&i.same(opts))return i.reuse(opts);
return mount(document.createElement('aside'),opts,true);
}
MG.mount=function(el,opts){return open(el,opts,false);};
MG.mountDrawer=function(opts){return open(document.getElementById('mg-drawer'),opts,true);};
})();
