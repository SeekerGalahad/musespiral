import{p as V,g as N,s as y,c as nt,e as f,j as yt,l as $t}from"../app.js";import{buildPipelineOverrides as wt}from"./pipeline_bridge-Cbk689Cl.js";const It={async listPipelines(t){const n=await N("/api/pipelines",t);return Array.isArray(n?.pipelines)?n.pipelines:Array.isArray(n?.pipes)?n.pipes:[]},getPipeline(t,n){return N(`/api/pipelines/${encodeURIComponent(t)}`,n)},runPipeline(t,n){const e={id:t,confirm:!0};return n&&Object.keys(n).length&&(e.config_overrides=n),V("/api/pipelines/run",e)},getRun(t,n){return N(`/api/pipelines/runs/${encodeURIComponent(t)}`,n)},getJob(t,n){return N(`/api/jobs/${encodeURIComponent(t)}`,n)},getSegments(t,n){return N(`/api/pipelines/runs/${encodeURIComponent(t)}/segments`,n)},saveSegments(t){return V("/api/pipelines/runs/segments",{...t,confirm:!0})},adjudicate(t,n,e,s){const o={step:e,confirm:!0};return s!=null&&(o.indices=s),V(`/api/pipelines/runs/${encodeURIComponent(t)}/${n}`,o)},regenerate(t,n,e){return V(`/api/pipelines/runs/${encodeURIComponent(t)}/regenerate`,{step:n,feedback:e,confirm:!0})},async listRecipes(t){const n=await N("/api/pipelines/recipes",t);return Array.isArray(n?.recipes)?n.recipes:[]},getPreflight(t,n,e){const s=new URLSearchParams;return s.set("id",t),n.length&&s.set("material_ids",n.join(",")),N(`/api/pipelines/preflight?${s.toString()}`,e)},clonePipeline(t){return V("/api/pipelines",{...t,confirm:!0})},saveMaterial(t){return V("/api/pipelines/runs/save-material",{confirm:!0,...t})}};function Y(t){const n=Math.max(0,Math.floor(Number(t)||0)),e=Math.floor(n/3600),s=Math.floor(n%3600/60),o=n%60,i=l=>String(l).padStart(2,"0");return`${e?`${e}:`:""}${i(s)}:${i(o)}`}function ct(t,n){return`${Y(t)} – ${Y(n)}`}function St(t){return t.avg_logprob!=null&&t.avg_logprob<-1||t.no_speech_prob!=null&&t.no_speech_prob>.6}function Rt(t){const n=new Set;let e="";for(let s=0;s<t.length;s+=1){const o=String(t[s]?.text??"").replace(/\s+/g,"");o&&o===e&&(n.add(s),n.add(s-1)),e=o}return n}function kt(t,n){return t.map((e,s)=>n[s]==null?e:{...e,text:n[s],edited:!0})}function _t(t,n,e){return t.filter((s,o)=>!n[o]).concat(e)}function At(t,n){let e="";for(const s of Object.values(t??{})){const o=s?.[n];o!=null&&(e=e&&e!==o?"mixed":o)}return e}function X(t,n){return(t??[]).some(e=>{const s=typeof e.plugin=="object"&&e.plugin?e.plugin:null;return Object.values(s?.outputs??{}).some(o=>o?.type===n)})}function Et(t){let n=!1,e=0;for(const s of t??[])s?.status&&(n=!0,s.status==="draft"&&(e+=1));return{any:n,draftCount:e}}function jt(t){const n=String(t||"").replace(/^#/,""),e=n.indexOf("?");if(e<0)return{mode:"pick",pipeId:"",runId:"",legacy:!1};const s=new URLSearchParams(n.slice(e+1)),o=s.get("legacy_plugin_run")||"",i=o==="1"||o.toLowerCase()==="true",l=s.get("run")||"";if(l)return{mode:"run",pipeId:"",runId:l,legacy:i};const g=s.get("id")||"";return g?{mode:"pipe",pipeId:g,runId:"",legacy:i}:{mode:"pick",pipeId:"",runId:"",legacy:i}}function Ct(t){return n=>{const e=n.target,s=e.closest("[data-pr-open]");if(s){const r=s.dataset.prOpen||"";r&&(window.location.hash=`#plugin-pipeline?id=${encodeURIComponent(r)}`);return}const o=e.closest("[data-pr-clone]");if(o){const r=o.dataset.prClone||"",a=t.getRecipes().find(j=>j.id===r);if(!a)return;o.disabled=!0;const d=Date.now().toString(36).slice(-4),S=a.id.replace(/[^A-Za-z0-9_-]+/g,"-"),O=`${S}-${d}`,D=`${a.name||S}（微调副本）`;t.api.clonePipeline({id:O,name:D,nodes:(a.nodes??[]).map(j=>({id:String(j.id),plugin:String(j.plugin)}))}).then(()=>{y(`已克隆为「${D}」`,"ok"),window.location.hash=`#plugin-pipeline?id=${encodeURIComponent(O)}`}).catch(j=>{y(`克隆失败：${j instanceof Error?j.message:String(j)}`,"err"),o.disabled=!1});return}if(e.closest("[data-pr-retry]")){t.enterFromHash();return}if(e.closest("[data-pr-back-pick]")){window.location.hash="#plugin-run";return}if(e.closest("[data-pr-clear-bind]")){t.clearBinding(),t.loadPreflight();return}if(e.closest("[data-pr-reset]")){t.clearRunState(),t.paint();return}if(e.closest("[data-pr-run]")){t.handleRun();return}const i=t.getRunId(),l=t.getPipeId(),g=t.getDef(),m=e.closest("[data-pr-save-art]");if(m&&i){const r=m.dataset.prSaveArt||"";m.disabled=!0,t.api.saveMaterial({run_id:i,artifact:r,tags:l?[`pipeline:${l}`]:[]}).then(a=>{y(a.dedup?`该产物已在素材库中（${r}）`:`已存入素材库：${a.title||r}`,"ok"),window.dispatchEvent(new CustomEvent("ms:materials-changed",{detail:{source:"plugin-run"}}))}).catch(a=>y(`存入失败：${a instanceof Error?a.message:String(a)}`,"err")).finally(()=>{m.disabled=!1});return}const h=e.closest("[data-pr-tray-art]");if(h&&i){const r=h.dataset.prTrayArt||"";h.disabled=!0,t.api.saveMaterial({run_id:i,artifact:r,tags:l?[`pipeline:${l}`]:[]}).then(a=>{nt.add({id:`mat:${a.id}`,kind:"material",title:a.title||r,subtitle:"流水线产物",ref:{materialId:a.id,runId:i,artifact:r}}),y(`已放入创作篮：${a.title||r}`,"ok")}).catch(a=>y(`放入创作篮失败：${a instanceof Error?a.message:String(a)}`,"err")).finally(()=>{h.disabled=!1});return}const b=e.closest("[data-pr-save-inline]");if(b&&i){const r=b.dataset.prSaveInline||"segments",a=(g?.nodes??[]).slice().reverse().find(d=>d.id)?.id??"";b.disabled=!0,t.api.saveMaterial({run_id:i,node_id:a,port:r,tags:l?[`pipeline:${l}`]:[]}).then(d=>{y(d.dedup?"该产出已在素材库中":`已存入素材库：${d.title||r}`,"ok"),window.dispatchEvent(new CustomEvent("ms:materials-changed",{detail:{source:"plugin-run"}}))}).catch(d=>y(`存入失败：${d instanceof Error?d.message:String(d)}`,"err")).finally(()=>{b.disabled=!1});return}const v=e.closest("[data-pr-tray-inline]");if(v&&i){const r=v.dataset.prTrayInline||"segments",a=(g?.nodes??[]).slice().reverse().find(d=>d.id)?.id??"";v.disabled=!0,t.api.saveMaterial({run_id:i,node_id:a,port:r,tags:l?[`pipeline:${l}`]:[]}).then(d=>{nt.add({id:`mat:${d.id}`,kind:"material",title:d.title||r,subtitle:"流水线产物",ref:{materialId:d.id,runId:i,port:r}}),y(`已放入创作篮：${d.title||r}`,"ok")}).catch(d=>y(`放入创作篮失败：${d instanceof Error?d.message:String(d)}`,"err")).finally(()=>{v.disabled=!1});return}const _=e.closest("[data-pr-adj]");if(_){const[r,a,d]=(_.dataset.prAdj||"").split(":");(r==="adopt"||r==="discard")&&(a==="ks"||a==="aw")&&t.handleAdjudicate(r,a,d!==void 0?Number(d):void 0);return}const C=e.closest("[data-pr-regen-open]");if(C&&!t.isRegenBusy()){t.setRegenOpen(C.dataset.prRegenOpen==="aw"?"aw":"ks"),t.paint(),t.root.querySelector("[data-pr-regen-in]")?.focus();return}const B=e.closest("[data-pr-regen-go]");if(B){const r=B.dataset.prRegenGo==="aw"?"aw":"ks",a=t.root.querySelector("[data-pr-regen-in]")?.value.trim()??"";t.handleRegenSubmit(r,a);return}if(e.closest("[data-pr-regen-cancel]")){t.setRegenOpen(""),t.paint();return}const p=t.getSegs(),A=e.closest("[data-pr-play]");if(A&&p){const r=p[Number(A.dataset.prPlay)];r&&i&&(t.audio.src=`/api/pipelines/runs/${encodeURIComponent(i)}/audio?start=${encodeURIComponent(String(r.start))}&end=${encodeURIComponent(String(r.end))}`,t.audio.onerror=()=>{y("裁段音频播放失败（源媒体不可达或 ffmpeg 不可用）","info"),t.audio.onerror=null},t.audio.play().catch(()=>{}));return}const $=e.closest("[data-pr-edit]");if($){t.setEditIdx(Number($.dataset.prEdit)),t.paint(),t.root.querySelector("[data-pr-edit-in]")?.focus();return}const w=e.closest("[data-pr-save-edit]");if(w){const r=Number(w.dataset.prSaveEdit),a=t.root.querySelector("[data-pr-edit-in]"),d=t.getEdits();if(a){const S=a.value.replace(/\s+/g," ").trim();S?d[r]=S:delete d[r]}t.setEditIdx(-1),t.paint();return}if(e.closest("[data-pr-cancel-edit]")){t.setEditIdx(-1),t.paint();return}const I=e.closest("[data-pr-add-rng]");if(I&&p){const r=Number(I.dataset.prAddRng),a=p[r],d=t.getRngAdd();a&&!d[r]&&(d[r]={start:a.start,end:a.end},t.paint());return}const P=e.closest("[data-pr-del-rng]");if(P){t.getRngDel()[Number(P.dataset.prDelRng)]=!0,t.paint();return}e.closest("[data-pr-save-segs]")&&p&&i&&t.api.saveSegments({run_id:i,segments:kt(p,t.getEdits()),ranges:_t(t.getRanges()??[],t.getRngDel(),Object.values(t.getRngAdd()))}).then(()=>{y("已保存：segments.edited / ranges.edited（原始不覆盖）","ok"),t.resetRangeChanges(),t.paint()}).catch(r=>y(`保存失败：${r instanceof Error?r.message:String(r)}`,"err"))}}function Bt(t){return n=>{if(n.isComposing||n.keyCode===229||n.key!=="Enter")return;const e=n.target;e?.matches?.("[data-pr-edit-in]")?(n.preventDefault(),t.querySelector("[data-pr-save-edit]")?.click()):e?.matches?.("[data-pr-regen-in]")&&(n.preventDefault(),t.querySelector("[data-pr-regen-go]")?.click())}}function Pt(t){const{recipes:n,pipes:e,pipesErr:s}=t,o=n.length?`<div class="ms-pr2-card">
          <div class="ms-pr2-card-head">
            <div>
              <h3 class="ms-pr2-card-title">官方推荐场景配方</h3>
              <p class="action-hint" style="margin:2px 0 0">选一个场景直接预检运行；「克隆微调」存出可改副本，不影响原配方</p>
            </div>
            <div style="display:flex;gap:8px">
              <a class="btn btn-sm" href="#plugins">🧩 插件与依赖管理</a>
              <a class="btn btn-sm btn-ghost" href="#plugins?new=1">自定义编排</a>
            </div>
          </div>
          <div class="ms-pr2-recipe-grid">
            ${n.map(l=>{const g=l.uses_ai?`AI 推理 · ${l.ai_nodes_count??0} 个 AI 节点`:"本地免费 · 0 次大模型调用",m=(l.accepts_label||"").trim()||(l.accepts_material_types??[]).join(" / ")||"通用输入";return`<article class="ms-pr2-recipe">
                  <strong>${f(l.name||l.id)}</strong>
                  ${l.summary?`<p class="action-hint" style="margin:0">${f(l.summary)}</p>`:""}
                  <div style="display:flex;gap:6px;flex-wrap:wrap">
                    <span class="badge ${l.uses_ai?"running":"pass"}">${f(g)}</span>
                    <span class="badge queued">${f(m)}</span>
                  </div>
                  ${l.missing_plugins?.length?`<p class="action-hint" style="color:var(--crimson,#c9452c);margin:0">缺少插件：${f(l.missing_plugins.join("、"))}</p>`:""}
                  <div style="display:flex;gap:8px;margin-top:auto">
                    <button class="btn btn-sm btn-primary" type="button" data-pr-open="${f(l.id)}">打开预检</button>
                    <button class="btn btn-sm" type="button" data-pr-clone="${f(l.id)}">克隆微调</button>
                  </div>
                </article>`}).join("")}
          </div>
        </div>`:"",i=e.length?`<div class="ms-pr2-pipe-list">
          ${e.map(l=>`<button class="ms-pr2-pipe-btn" type="button" data-pr-open="${f(l.id)}">
                <div>
                  <div style="font-weight:600;font-size:13px">${f(l.name||l.id)}</div>
                  <div class="action-hint">${f(l.id)} · ${(l.nodes??[]).length} 节点</div>
                </div>
                <span>▶</span>
              </button>`).join("")}
        </div>`:s?`<div class="empty"><div class="empty-title">流水线列表加载失败</div><div class="empty-text">${f(s)}</div><button class="btn" type="button" data-pr-retry>重试</button></div>`:'<div class="empty"><div class="empty-title">暂无自定义流水线</div><div class="empty-text">到「插件中心」新建一条（输入 → 处理 → 输出），保存后在这里运行。</div><a class="btn btn-primary" href="#plugins?new=1">去新建</a></div>';return`
      <div class="ms-pr2-head">
        <div>
          <h1 class="ms-pr2-title">流水线</h1>
          <p class="ms-pr2-sub">共 ${e.length} 条已存流水线</p>
        </div>
        <div style="display:flex;gap:8px">
          <a class="btn" href="#plugins">插件中心</a>
          <a class="btn btn-primary" href="#plugins?new=1">+ 新建流水线</a>
        </div>
      </div>
      ${o}
      <div class="ms-pr2-card">
        <h3 class="ms-pr2-card-title">已存流水线</h3>
        ${i}
      </div>
    `}function Ht(t){const{def:n,steps:e,status:s,errorMsg:o,preflight:i,binding:l}=t,g=i?.can_run===!1,m=s==="running"||s==="queued",h=l?`<div class="ms-pr2-banner">
          <span>⚡ 已绑定上游输入（来自 ${l.source==="tray"?"创作篮":"素材库"} · <strong>${l.materialIds.length||l.labels.length}</strong> 项），点击「运行」将自动注入首节点</span>
          <button class="btn btn-sm btn-ghost" type="button" data-pr-clear-bind>清除绑定</button>
        </div>`:"",b=i?`<div class="ms-pr2-preflight${g?" is-blocked":""}">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
            <strong>${g?"⚠ 预检提示：当前不可直接运行":"✓ 运行前预检通过"}</strong>
            <span class="action-hint">
              ${i.compatible_count!=null?`兼容 ${i.compatible_count} 项`:""}
              ${i.skipped_count?` · 跳过 ${i.skipped_count} 项`:""}
              ${i.uses_ai?` · 预计 AI 调用 ${i.ai_calls_est??1} 次${i.ai_profile?`（${f(i.ai_profile)}）`:""}`:" · 本地免费"}
            </span>
          </div>
          ${i.reason?`<div class="action-hint">${f(i.reason)}</div>`:""}
          ${Array.isArray(i.suggested_recipes)&&i.suggested_recipes.length?`<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
                  <span class="action-hint">推荐切换配方：</span>
                  ${i.suggested_recipes.map(p=>`<button class="btn btn-sm" type="button" data-pr-open="${f(p.id)}">${f(p.name||p.id)}</button>`).join("")}
                </div>`:""}
        </div>`:"",v=n?.nodes?.length?n.nodes.map(p=>{const A=typeof p.plugin=="object"&&p.plugin?p.plugin:null,$=Object.values(A?.inputs??{}).map(I=>I?.type).filter(Boolean).join("+")||"—",w=Object.values(A?.outputs??{}).map(I=>I?.type).filter(Boolean).join("+")||"—";return{id:p.id,ins:$,outs:w}}):e.map(p=>({id:p.step,ins:"—",outs:"—"}));let _=!1;const C=v.length?v.map((p,A)=>{const $=e.find(r=>r.step===p.id);let w="ms-pr2-node",I="待运行";$?.status==="ok"?(w+=" is-done",I="完成"):$?.status==="failed"?(w+=" is-failed",I="失败"):$?.status==="cancelled"?I="已取消":s==="running"&&!_&&(w+=" is-running",I="运行中",_=!0);const P=A<v.length-1?'<span class="action-hint">→</span>':"";return`<div class="${w}">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
                <strong>${f(p.id)}</strong>
                <span class="badge ${$?.status==="ok"?"pass":$?.status==="failed"?"fail":"queued"}">${I}</span>
              </div>
              <span class="action-hint" style="font-size:11px">${f(p.ins)} → ${f(p.outs)}</span>
            </div>${P}`}).join(""):'<p class="action-hint">尚无节点</p>',B=e.length?e.map((p,A)=>{const $=p.status==="ok"?"ok":p.status==="failed"?"err":"",w=p.t!=null?Y(p.t):String(A+1).padStart(2,"0");return`<div class="ms-pr2-log-row ${$}"><span>${w}</span><span>[${f(p.step)}] ${f(p.detail||p.status||"…")}</span></div>`}).join("")+(o?`<div class="ms-pr2-log-row err"><span>!</span><span>${f(o)}</span></div>`:""):`<p class="action-hint">${m?"已提交，等待节点回报…":"点击「运行」开始执行"}</p>`;return{bindHtml:h,pfHtml:b,nodesHtml:C,logsHtml:B,canRunBlocked:g,isRunning:m}}function pt(t,n="AI 建议"){return t==="draft"?`<span class="badge warn" title="AI 建议：可用但未经人工确认">${f(n)}</span>`:t==="discarded"?'<span class="badge archived" title="已弃用：人工否定，下游跳过">已弃用</span>':""}function ut(t,n,e){return n!==t?"":`<div class="ms-pr2-regen-bar">
      <span class="badge warn">🔄 重新生成${t==="ks"?"切片":"成稿"}</span>
      <input class="input" style="flex:1;min-width:160px" placeholder="改进要求（可留空，如「更简洁」）" data-pr-regen-in />
      <button class="btn btn-sm btn-primary" type="button" data-pr-regen-go="${t}" ${e?"disabled":""}>重新生成</button>
      <button class="btn btn-sm" type="button" data-pr-regen-cancel>取消</button>
    </div>`}function xt(t){const{status:n,artifacts:e,hasArticle:s,awStatus:o,regenOpen:i,regenBusy:l}=t;if(n!=="done")return`<p class="action-hint">${n==="failed"?"运行失败，请查看左侧日志定位环节。":"运行完成后，产物会在这里展示并支持一键存入素材库或创作篮。"}</p>`;const g=e.map(b=>typeof b=="string"?b:b.name||b.path||"").filter(Boolean),m=g.length?g.slice(0,6).map(b=>{const v=b.split("/").pop()||b;return`<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                <span class="badge pass" title="${f(b)}">${f(v)}</span>
                <button class="btn btn-sm" type="button" data-pr-save-art="${f(b)}">📥 存素材库</button>
                <button class="btn btn-sm" type="button" data-pr-tray-art="${f(b)}">🧺 入创作篮</button>
              </div>`}).join(""):'<span class="action-hint">无登记产物</span>',h=s?`<div class="ms-pr2-rng-row" style="margin-top:8px">
            <strong>成稿</strong>
            ${pt(o,"AI 建议稿")}
            <span class="ms-pr2-ops">
              ${o?`<button class="btn btn-sm" type="button" data-pr-regen-open="aw" ${l?"disabled":""}>🔄</button>`:""}
              ${o&&o!=="adopted"?'<button class="btn btn-sm" type="button" data-pr-adj="adopt:aw">采纳</button>':""}
              ${o&&o!=="discarded"?'<button class="btn btn-sm" type="button" data-pr-adj="discard:aw">弃用</button>':""}
            </span>
          </div>${ut("aw",i,l)}`:"";return`<div style="display:flex;flex-direction:column;gap:8px">${m}${h}</div>`}function Ot(t){const{hasSegs:n,hasArticle:e,segs:s,ranges:o,edits:i,editIdx:l,rngDel:g,rngAdd:m,regenOpen:h,regenBusy:b}=t;if(!n||s==null)return"";const{any:v,draftCount:_}=Et(o),C=v?_>0?`<span class="badge warn">AI 建议 ${_} 段</span>`:'<span class="badge pass">已全部裁决</span>':"",B=(o??[]).map((a,d)=>g[d]?"":`<div class="ms-pr2-rng-row">
            <span class="ms-pr2-ts">${ct(a.start,a.end)}</span>
            ${a.label?`<span style="flex:1">${f(a.label)}</span>`:""}
            ${pt(a.status||"")}
            <span class="ms-pr2-ops">
              ${a.status?`<button class="btn btn-sm" type="button" data-pr-regen-open="ks" ${b?"disabled":""}>🔄</button>`:""}
              ${a.status&&a.status!=="adopted"?`<button class="btn btn-sm" type="button" data-pr-adj="adopt:ks:${d}">采纳</button>`:""}
              ${a.status&&a.status!=="discarded"?`<button class="btn btn-sm" type="button" data-pr-adj="discard:ks:${d}">弃用</button>`:""}
              <button class="btn btn-sm" type="button" data-pr-del-rng="${d}" title="移除">×</button>
            </span>
          </div>`).join(""),p=Object.values(m).map(a=>`<div class="ms-pr2-rng-row">
            <span class="ms-pr2-ts">${ct(a.start,a.end)}</span>
            <span class="badge pass">新增</span>
          </div>`).join(""),A=Rt(s),$=200,w=Object.keys(i).length,I=s.slice(0,$).map((a,d)=>{const S=i[d]!=null,O=St(a),D=A.has(d),j=S?i[d]:a.text,J=l===d;return`<div class="ms-pr2-seg-row${S?" is-edited":""}${O?" is-low":""}${D?" is-dup":""}">
            <span class="ms-pr2-ts">${Y(a.start)}</span>
            ${J?`<input class="input" style="flex:1" value="${f(j)}" data-pr-edit-in="${d}" />
                   <button class="btn btn-sm btn-primary" type="button" data-pr-save-edit="${d}">存</button>
                   <button class="btn btn-sm" type="button" data-pr-cancel-edit>取消</button>`:`<span class="ms-pr2-seg-txt">${f(j)}</span>
                   <span class="ms-pr2-ops">
                     ${O?'<span class="badge warn" title="低置信，建议听原声">低置信</span>':""}
                     ${D?'<span class="badge fail" title="相邻重复">复</span>':""}
                     ${S?'<span class="badge pass">已改</span>':""}
                     <button class="btn btn-sm" type="button" data-pr-play="${d}" title="听原声">▶</button>
                     <button class="btn btn-sm" type="button" data-pr-edit="${d}">编辑</button>
                     ${o!=null?`<button class="btn btn-sm" type="button" data-pr-add-rng="${d}" ${m[d]?"disabled":""}>+段</button>`:""}
                   </span>`}
          </div>`}).join(""),P=e?"article":"segments";return`
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn btn-primary" type="button" data-pr-save-inline="${P}">📥 将${e?"成稿":"转写/切片"}存入素材库</button>
          <button class="btn" type="button" data-pr-tray-inline="${P}">🧺 放入创作篮</button>
        </div>
        <div class="ms-pr2-card">
          <div class="ms-pr2-card-head">
            <h3 class="ms-pr2-card-title">切片 ranges ${C}</h3>
          </div>
          ${ut("ks",h,b)}
          <div style="display:flex;flex-direction:column;gap:6px">
            ${B||p?B+p:'<p class="action-hint">无切片 ranges（也可从下方转写段落点击「+段」加入）。</p>'}
          </div>
        </div>
        <div class="ms-pr2-card">
          <div class="ms-pr2-card-head">
            <h3 class="ms-pr2-card-title">转写逐段编辑</h3>
            <div style="display:flex;gap:8px;align-items:center">
              <span class="badge ${w?"pass":"queued"}">${w?`已改 ${w} 段`:"未修改"}</span>
              <button class="btn btn-sm btn-primary" type="button" data-pr-save-segs>保存编辑</button>
            </div>
          </div>
          <div style="display:flex;flex-direction:column;gap:6px;max-height:420px;overflow-y:auto">
            ${I}
          </div>
          ${s.length>$?`<p class="action-hint">仅显示前 ${$} 段（共 ${s.length} 段）。</p>`:""}
        </div>
      `}function Lt(){const t=yt();if(t.view!=="plugin-run"||!t.from)return null;if(t.from==="material"&&t.mids.length)return{source:"material",materialIds:t.mids,labels:t.mids};if(t.from==="tray"){const n=nt.list(),e=[],s=[];for(const o of n){s.push(o.title);const i=o.ref.materialId;typeof i=="string"&&i&&e.push(i);const l=o.ref.materialIds;if(Array.isArray(l))for(const g of l)typeof g=="string"&&g&&e.push(g)}if(e.length||s.length)return{source:"tray",materialIds:Array.from(new Set(e)),labels:s}}return null}function Dt(t){const n=t.def?.name?String(t.def.name):"流水线画布",e=t.mode==="run"?`运行 ${t.runId}`:t.pipeId,s={running:"运行中",done:"完成",failed:"失败",cancelled:"已取消"}[t.status]||"待运行",o={running:"running",done:"done",failed:"failed"}[t.status]||"queued",{bindHtml:i,pfHtml:l,nodesHtml:g,logsHtml:m,canRunBlocked:h,isRunning:b}=Ht({def:t.def,steps:t.steps,status:t.status,errorMsg:t.errorMsg,preflight:t.preflight,binding:t.binding}),v=xt({status:t.status,artifacts:t.artifacts,hasArticle:t.hasArticle,awStatus:t.awStatus,regenOpen:t.regenOpen,regenBusy:t.regenBusy}),_=Ot({hasSegs:t.hasSegs,hasArticle:t.hasArticle,segs:t.segs,ranges:t.ranges,edits:t.edits,editIdx:t.editIdx,rngDel:t.rngDel,rngAdd:t.rngAdd,regenOpen:t.regenOpen,regenBusy:t.regenBusy});return`
    <div class="ms-pr2-head">
      <div>
        <h1 class="ms-pr2-title">${f(n)} <span class="badge ${o}">${s}</span></h1>
        <p class="ms-pr2-sub">${f(e)}</p>
      </div>
      <div style="display:flex;gap:8px;align-items:center">
        <button class="btn" type="button" data-pr-back-pick>← 流水线列表</button>
        <button class="btn" type="button" data-pr-reset>重置状态</button>
        ${t.mode==="pipe"?`<button class="btn btn-primary" type="button" data-pr-run ${b||h?"disabled":""}>${h?"暂不可运行":b?"运行中…":"运行"}</button>`:""}
      </div>
    </div>
    ${i}
    ${l}
    <div class="ms-pr2-card">
      <h3 class="ms-pr2-card-title">节点执行流</h3>
      <div class="ms-pr2-flow">${g}</div>
    </div>
    <div class="ms-pr2-panels">
      <div class="ms-pr2-card">
        <h3 class="ms-pr2-card-title">运行日志</h3>
        <div>${m}</div>
      </div>
      <div class="ms-pr2-card">
        <h3 class="ms-pr2-card-title">产出物</h3>
        <div>${v}</div>
      </div>
    </div>
    ${_}
  `}function Nt(t){let n=0;return setInterval(()=>{t.fetchSnapshot().then(e=>{if(!e){n+=1,n>=10&&(y("运行状态轮询超时，请稍后刷新查看","info"),t.onTimeout());return}n=0,t.onSnapshot(e)})},800)}function Tt(t){let n=0;return setInterval(()=>{t.api.getJob(t.jobId).then(async e=>{(e.status==="done"||e.status==="failed")&&(y(e.status==="failed"?`${t.what}重生成失败：${e.error||""}`:`${t.what}已重生成（旧版归档，新产物为 AI 建议待裁决）`,e.status==="failed"?"err":"ok"),await t.onFinished(e.status==="failed",e.error))}).catch(()=>{n+=1,n>=10&&t.onTimeout()})},800)}let F=null;function qt(t=It){if(typeof document>"u")return null;const n=document.getElementById("view-plugin-run");if(!n)return null;if(F)return F.refresh(!1),F;const e=[];for(const c of Array.from(n.children)){const u=c;u.classList.contains("amb")||u.classList.contains("ms-pr2")||(u.classList.add("ms-pr2-legacy-hidden"),e.push(u))}const s=document.createElement("div");s.className="ms-pr2",n.appendChild(s);const o=document.createElement("audio");o.hidden=!0,s.appendChild(o);const i=document.createElement("div");i.style.display="flex",i.style.flexDirection="column",i.style.gap="16px",s.appendChild(i);let l="pick",g="",m=null,h="",b="",v="",_="",C=[],B=[],p=null,A=null,$={},w=-1,I={},P={},r=!1,a=!1,d="",S=!1,O="",D=[],j="",J=[],T=null,M=null,tt=0,G=null,L=null,K=null;function U(){G&&(clearInterval(G),G=null),L&&(clearInterval(L),L=null)}function W(c,u=[]){const H=c.ai_verdicts??{};d=At(H,"article");const x=(c.plugins??[]).map((k,ht)=>({id:`p-${ht}`,plugin:{outputs:k.outputs??{}}})).concat(u);a=X(x,"article")||d!=="",r||(r=X(x,"segments"))}function et(){U(),h="",b="",C=[],v="",_="",B=[],p=null,A=null,$={},w=-1,I={},P={},d="",S=!1,O=""}function gt(){i.innerHTML=Pt({recipes:J,pipes:D,pipesErr:j})}function ft(){i.innerHTML=Dt({mode:l,pipeId:g,runId:h,def:m,steps:C,status:v,errorMsg:_,preflight:T,binding:M,artifacts:B,hasArticle:a,awStatus:d,hasSegs:r,segs:p,ranges:A,edits:$,editIdx:w,rngDel:I,rngAdd:P,regenOpen:O,regenBusy:S})}function E(){l==="pick"?gt():ft()}async function Z(c=!1){if(!(!h||!r||p!=null&&!c))try{const u=await t.getSegments(h);p=u.segments??[],A=u.ranges??[],E()}catch{p=null,A=null}}async function Q(){try{if(h)return await t.getRun(h);if(b){const c=await t.getJob(b);return c.result??{status:c.status,error:c.error}}}catch{return null}return null}function st(){U(),G=Nt({fetchSnapshot:Q,onTimeout:()=>{U(),E()},onSnapshot:c=>{v=c.status||"running",c.steps&&(C=c.steps),c.artifacts&&(B=c.artifacts),_=c.error||"",W(c,m?.nodes??[]);for(const u of C)u.t==null&&tt&&(u.t=(Date.now()-tt)/1e3);E(),["done","failed","cancelled"].includes(v)&&(U(),v==="done"?(y("流水线完成 · 产出见「产出物」","ok"),r&&Z(!0)):y(`流水线${v==="cancelled"?"已取消":"失败"}${_?`：${_}`:""}`,v==="cancelled"?"info":"err"))}})}async function at(){if(!g){T=null;return}try{T=await t.getPreflight(g,M?.materialIds??[])}catch{T=null}E()}async function mt(){if(!m?.nodes?.length){y("流水线无节点可运行","info");return}et();const c=M?.materialIds.length?wt(m.nodes.map(u=>({id:u.id,plugin:typeof u.plugin=="string"?u.plugin:u.plugin?.id,kind:u.kind??(typeof u.plugin=="object"?u.plugin?.kind:void 0)})),M.materialIds):void 0;try{const u=await t.runPipeline(g,c);h=u.run_id||"",b=u.job_id||"",v="running",tt=Date.now(),E(),st()}catch(u){y(`运行提交失败：${u instanceof Error?u.message:String(u)}`,"err"),E()}}async function bt(c,u,H){if(h)try{const R=await t.adjudicate(h,c,u,H!=null?[H]:null);y(`${c==="adopt"?"已采纳":"已弃用"}（${R.changed??0}/${R.total??0} 项）`,"ok"),r&&await Z(!0);const x=await Q();x&&W(x,m?.nodes??[]),E()}catch(R){y(`${c==="adopt"?"采纳":"弃用"}失败：${R instanceof Error?R.message:String(R)}`,"err")}}async function vt(c,u){if(!h||S)return;const H=c==="ks"?"切片":"成稿";S=!0,O="",E();try{const x=(await t.regenerate(h,c,u)).job_id||"";if(y(`${H}重生成已提交…`,"ok"),!x){S=!1,E();return}L=Tt({api:t,jobId:x,what:H,onTimeout:()=>{L&&(clearInterval(L),L=null),S=!1,E()},onFinished:async()=>{L&&(clearInterval(L),L=null),S=!1;const k=await Q();k&&(v=k.status||v,C=k.steps||C,B=k.artifacts||B,W(k,m?.nodes??[])),r&&await Z(!0),E()}})}catch(R){y(`${H}重生成失败：${R instanceof Error?R.message:String(R)}`,"err"),S=!1,E()}}async function q(){U(),K?.abort(),K=new AbortController;const c=K.signal,u=Lt();u&&(M=u,$t(["id"]));const H=jt(window.location.hash);if(l=H.mode,et(),l==="run"){h=H.runId,g="",m=null,T=null,E();const k=await Q();if(c.aborted)return;k&&(v=k.status||"",C=k.steps||[],B=k.artifacts||[],_=k.error||"",W(k,[]),E(),v==="done"&&r?await Z(!0):["running","queued"].includes(v)&&st());return}if(l==="pipe"){g=H.pipeId;try{if(m=await t.getPipeline(g,{signal:c}),c.aborted)return;r=X(m?.nodes,"segments"),a=X(m?.nodes,"article")}catch(k){if(c.aborted)return;m=null,y(`读取流水线失败：${k instanceof Error?k.message:String(k)}`,"err")}E(),await at();return}g="",m=null,T=null;const[R,x]=await Promise.allSettled([t.listPipelines({signal:c}),t.listRecipes({signal:c})]);c.aborted||(R.status==="fulfilled"?(D=R.value,j=""):(D=[],j=R.reason instanceof Error?R.reason.message:String(R.reason)),J=x.status==="fulfilled"?x.value:[],E())}const it=Ct({root:s,audio:o,api:t,getPipeId:()=>g,getRunId:()=>h,getDef:()=>m,getRecipes:()=>J,getSegs:()=>p,getRanges:()=>A,getEdits:()=>$,getRngDel:()=>I,getRngAdd:()=>P,resetRangeChanges:()=>{P={},I={}},setEditIdx:c=>{w=c},isRegenBusy:()=>S,setRegenOpen:c=>{O=c},clearBinding:()=>{M=null},clearRunState:et,paint:E,enterFromHash:q,loadPreflight:at,handleRun:mt,handleAdjudicate:bt,handleRegenSubmit:vt}),rt=Bt(s),lt=()=>{if(/[?&]legacy_plugin_run=(1|true)\b/i.test(window.location.hash)){z.destroy();return}n.hidden||q()},ot=c=>{if(/[?&]legacy_plugin_run=(1|true)\b/i.test(window.location.hash)){z.destroy();return}c.detail?.view==="plugin-run"&&q()},dt=()=>{q()};s.addEventListener("click",it),s.addEventListener("keydown",rt),window.addEventListener("hashchange",lt),window.addEventListener("ms:view-enter",ot),window.addEventListener("ms:plugin-run-changed",dt);const z={refresh:q,destroy(){U(),K?.abort(),o.pause(),o.src="",s.removeEventListener("click",it),s.removeEventListener("keydown",rt),window.removeEventListener("hashchange",lt),window.removeEventListener("ms:view-enter",ot),window.removeEventListener("ms:plugin-run-changed",dt),s.remove();for(const c of e)c.classList.remove("ms-pr2-legacy-hidden");F===z&&(F=null)}};return F=z,q(),z}export{qt as default,qt as mountPluginRunView};
