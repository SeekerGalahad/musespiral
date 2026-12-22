function m(a){const i=a&&typeof a=="object"?a:{},e=i.totals&&typeof i.totals=="object"?i.totals:i,t=o=>typeof o=="number"&&Number.isFinite(o)?o:Number(o)||0,s=i.by_task;let d=[];return Array.isArray(s)?d=s.filter(o=>!!(o&&typeof o=="object")).map(o=>({task:String(o.task||"unknown"),calls:t(o.calls),hits:t(o.hits),tokens_in:t(o.tokens_in),tokens_out:t(o.tokens_out)})):s&&typeof s=="object"&&(d=Object.entries(s).map(([o,n])=>({task:o,calls:t(n?.calls),hits:t(n?.hits),tokens_in:t(n?.tokens_in),tokens_out:t(n?.tokens_out)}))),{window:String(i.window||"today"),calls:t(e.calls),hits:t(e.hits),cache_hit_rate:t(e.cache_hit_rate),tokens_in:t(e.tokens_in),tokens_out:t(e.tokens_out),chars_in:t(e.chars_in),chars_out:t(e.chars_out),by_task:d}}let y=!1,l="today",p=null,u=[];function r(a){return String(a??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;")}function b(a){return a?a>=1e6?`${(a/1e6).toFixed(1)}M`:a>=1e3?`${(a/1e3).toFixed(1)}k`:String(a):"0"}async function c(a){const[i,e]=await Promise.all([fetch("/api/jobs?limit=20").then(s=>s.ok?s.json():{jobs:[]}).catch(()=>({jobs:[]})),fetch(`/api/ai/usage/summary?window=${a}`).then(s=>s.ok?s.json():null).catch(()=>null)]);u=Array.isArray(i?.jobs)?i.jobs:Array.isArray(i)?i:[],e&&typeof e=="object"&&(p=m(e)),v();const t=document.getElementById("ops-tray-pop");t&&!t.hidden&&g(t)}function v(){const a=document.getElementById("ops-tray-label"),i=document.getElementById("ops-tray-btn");if(!a||!i)return;const e=u.filter(d=>d.status==="running"||d.status==="queued").length,t=p?.calls??0,s=(p?.tokens_in??0)+(p?.tokens_out??0);a.textContent=`运行中 ${e} · ${l==="today"?"今日":"7日"} ${t} 次${s?` · ${b(s)} tok`:""}`,i.classList.toggle("has-running",e>0)}function g(a){const i=u.filter(n=>n.status==="running"||n.status==="queued"),e=u.slice(0,6),t=p,s=(t?.tokens_in??0)+(t?.tokens_out??0),d=Math.round((t?.cache_hit_rate??0)*100),o=[...t?.by_task||[]].sort((n,f)=>(f.calls||0)-(n.calls||0)).slice(0,4);a.innerHTML=`
<div style="display:flex;flex-direction:column;gap:10px;font-size:12px">
  <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--line-1);padding-bottom:6px">
    <strong>任务进度与 AI 用量</strong>
    <div style="display:flex;gap:4px">
      <button type="button" class="btn btn-sm ${l==="today"?"btn-primary":"btn-ghost"}" data-ops-win="today">今日</button>
      <button type="button" class="btn btn-sm ${l==="7d"?"btn-primary":"btn-ghost"}" data-ops-win="7d">近 7 天</button>
    </div>
  </div>
  <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;text-align:center">
    <div style="padding:6px;border-radius:6px;background:var(--paper-0);border:1px solid var(--line-1)">
      <div class="muted">调用</div>
      <div style="font-weight:700;font-size:15px">${t?.calls??0}</div>
    </div>
    <div style="padding:6px;border-radius:6px;background:var(--paper-0);border:1px solid var(--line-1)">
      <div class="muted">Tokens</div>
      <div style="font-weight:700;font-size:15px">${b(s)}</div>
    </div>
    <div style="padding:6px;border-radius:6px;background:var(--paper-0);border:1px solid var(--line-1)">
      <div class="muted">缓存命中</div>
      <div style="font-weight:700;font-size:15px;color:var(--jade)">${d}%</div>
    </div>
  </div>
  ${o.length?`<div>
    <div class="muted" style="margin-bottom:4px">按任务分布</div>
    ${o.map(n=>`<div style="display:flex;justify-content:space-between;padding:2px 0"><span>${r(n.task)}</span><span class="muted">${n.calls} 次 · ${b((n.tokens_in||0)+(n.tokens_out||0))} tok</span></div>`).join("")}
  </div>`:""}
  <div style="border-top:1px solid var(--line-1);padding-top:8px">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px">
      <span class="muted">后台任务（运行中 ${i.length}）</span>
      <button type="button" class="btn btn-sm btn-ghost" data-ops-act="refresh">刷新</button>
    </div>
    ${e.length?e.map(n=>`<div style="display:flex;align-items:center;justify-content:space-between;gap:6px;padding:4px 0;border-bottom:1px solid color-mix(in srgb,var(--line-1) 50%,transparent)">
      <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><span class="badge ${r(n.status)}">${r(n.status)}</span> ${r(n.kind||n.id)}</span>
      ${n.status==="running"||n.status==="queued"?`<button type="button" class="btn btn-sm" data-ops-cancel="${r(n.id)}">取消</button>`:""}
    </div>`).join(""):'<div class="muted">暂无任务记录</div>'}
  </div>
</div>`}function h(){if(y)return;const a=document.getElementById("ops-tray-wrap"),i=document.getElementById("ops-tray-btn"),e=document.getElementById("ops-tray-pop");!a||!i||!e||(y=!0,i.addEventListener("click",t=>{t.stopPropagation(),e.hidden=!e.hidden,e.hidden||(g(e),c(l))}),e.addEventListener("click",async t=>{const s=t.target;if(!s)return;const d=s.closest("[data-ops-win]");if(d){l=d.getAttribute("data-ops-win")==="7d"?"7d":"today",await c(l);return}if(s.closest('[data-ops-act="refresh"]')){await c(l);return}const o=s.closest("[data-ops-cancel]");if(o){const n=o.getAttribute("data-ops-cancel")||"";if(!n)return;o.disabled=!0;try{await fetch("/api/jobs/cancel",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({job_id:n,confirm:!0})}),await c(l)}finally{o.disabled=!1}}}),document.addEventListener("click",t=>{const s=t.target;!e.hidden&&s&&!a.contains(s)&&(e.hidden=!0)}),c(l))}export{h as mountGlobalOpsTray,m as normalizeUsageSummary};
