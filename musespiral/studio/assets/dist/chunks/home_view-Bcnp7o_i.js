import{_ as h}from"../app.js";import{f as y}from"./error_map-CaclKNjw.js";function a(i){return String(i??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;")}function b(i){return i?i>=1e6?`${(i/1e6).toFixed(1)}M`:i>=1e3?`${(i/1e3).toFixed(1)}k`:String(i):"0"}const f={draft:"草稿",pending:"待审",reviewed:"已审",published:"已发布",archived:"已归档",queued:"排队中",running:"运行中",done:"已完成",failed:"失败",cancelled:"已取消"};let g=!1;async function w(){const i=await fetch("/api/studio/home",{headers:{Accept:"application/json"}}),t=await i.json().catch(()=>({}));if(!i.ok)throw new Error(y(t?.error||t?.message||`HTTP ${i.status}`,"今日工作台加载失败"));return t}function $(i,t){const s=t.counts||{},n=t.today_usage||{},o=(n.tokens_in||0)+(n.tokens_out||0),v=Math.round((n.cache_hit_rate||0)*100),l=t.recent_articles||[],d=t.recent_books||[],p=(t.active_jobs||[]).length?t.active_jobs:(t.recent_jobs||[]).slice(0,5),u=s.articles_total??s.total_articles??l.length,c=s.active_jobs??(t.active_jobs||[]).length,x=!!(t.radar_summary?.available&&(t.radar_summary?.selected??0)>0);i.innerHTML=`
<div class="home-shell" style="display:flex;flex-direction:column;gap:20px">
  <div class="view-head">
    <div>
      <h1 class="view-title">今日工作台</h1>
      <p class="view-sub">继续最近的创作、处理待审稿件与未读素材，一目了然掌控任务与 AI 用量</p>
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      <a class="btn btn-primary" href="#compose">新建 / 创作文章</a>
      <a class="btn" href="#book">打开书稿台</a>
      <a class="btn" href="#design">视觉与视频</a>
      <a class="btn" href="#publish">发布中心</a>
      <button class="btn btn-ghost" type="button" data-home-act="refresh">刷新</button>
    </div>
  </div>

  <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px">
    <a class="card" href="#publish?filter=pending" style="padding:14px 16px;color:inherit">
      <div class="muted" style="font-size:12px">待审文章</div>
      <div style="font-size:28px;font-weight:700;margin-top:4px;color:var(--vermilion)">${s.pending_review??0}</div>
      <div class="muted" style="font-size:12px;margin-top:2px">文章总数 ${u}</div>
    </a>
    <a class="card" href="#material?tab=unread" style="padding:14px 16px;color:inherit">
      <div class="muted" style="font-size:12px">未读素材</div>
      <div style="font-size:28px;font-weight:700;margin-top:4px;color:var(--indigo)">${s.unread_materials??0}</div>
      <div class="muted" style="font-size:12px;margin-top:2px">素材库总量 ${s.materials_total??0}</div>
    </a>
    <div class="card" style="padding:14px 16px">
      <div class="muted" style="font-size:12px">进行中任务</div>
      <div style="font-size:28px;font-weight:700;margin-top:4px;color:${c>0?"var(--amber)":"var(--jade)"}">${c}</div>
      <div class="muted" style="font-size:12px;margin-top:2px">近期记录 ${(t.recent_jobs||[]).length} 条</div>
    </div>
    <a class="card" href="#insight" style="padding:14px 16px;color:inherit">
      <div class="muted" style="font-size:12px">今日 AI 调用</div>
      <div style="font-size:28px;font-weight:700;margin-top:4px">${n.calls??0} <span style="font-size:13px;font-weight:500;color:var(--ink-2)">次</span></div>
      <div class="muted" style="font-size:12px;margin-top:2px">${b(o)} tok · 缓存命中 ${v}%</div>
    </a>
  </div>

  ${x?'<section class="action-group" style="margin:0" data-home-radar-host></section>':""}

  <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px">
    <section class="action-group" style="margin:0">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
        <h3 class="action-title" style="margin:0">最近编辑文章</h3>
        <a href="#publish" style="font-size:12px;display:inline-flex;align-items:center;min-height:24px">全部文章 →</a>
      </div>
      ${l.length?`<div style="display:flex;flex-direction:column;gap:8px">${l.map(e=>`
        <a href="#article?path=${encodeURIComponent(e.path)}&tab=edit" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border:1px solid var(--line-1);border-radius:var(--radius-btn);color:inherit;background:var(--paper-0)">
          <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:500">${a(e.title||e.path)}</span>
          <span class="badge ${a(e.status||"draft")}">${a(f[e.status]||e.status||"草稿")}</span>
        </a>
      `).join("")}</div>`:'<div class="muted" style="padding:14px 0;font-size:13px">暂无文章，点击上方「新建 / 创作文章」开始第一篇。</div>'}
    </section>

    <div style="display:flex;flex-direction:column;gap:16px">
      <section class="action-group" style="margin:0">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
          <h3 class="action-title" style="margin:0">最近书稿</h3>
          <a href="#book" style="font-size:12px;display:inline-flex;align-items:center;min-height:24px">书稿台 →</a>
        </div>
        ${d.length?`<div style="display:flex;flex-direction:column;gap:8px">${d.map(e=>`
          <a href="#book?slug=${encodeURIComponent(e.slug)}" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border:1px solid var(--line-1);border-radius:var(--radius-btn);color:inherit;background:var(--paper-0)">
            <span style="font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${a(e.title||e.slug)}</span>
            <span class="muted" style="font-size:12px;flex:none">${e.chapters??0} 章 · ${e.words??0} 字</span>
          </a>
        `).join("")}</div>`:'<div class="muted" style="padding:10px 0;font-size:13px">暂无长篇书稿，前往 <a href="#book" style="display:inline-flex;align-items:center;min-height:24px">书稿台</a> 新建或导入。</div>'}
      </section>

      <section class="action-group" style="margin:0">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
          <h3 class="action-title" style="margin:0">${(t.active_jobs||[]).length?"进行中任务":"近期后台任务"}</h3>
        </div>
        ${p.length?`<div style="display:flex;flex-direction:column;gap:6px">${p.map(e=>`
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 8px;border:1px solid var(--line-1);border-radius:var(--radius-btn);font-size:12px">
            <div style="min-width:0;flex:1">
              <span class="badge ${a(e.status)}">${a(f[e.status]||e.status)}</span>
              <span style="margin-left:6px;font-family:var(--font-mono)">${a(e.kind||e.id)}</span>
              ${e.progress?`<span class="muted" style="margin-left:6px">${a(e.progress)}</span>`:""}
            </div>
            ${e.status==="running"||e.status==="queued"?`<button class="btn btn-sm" type="button" data-home-cancel="${a(e.id)}">取消</button>`:""}
          </div>
        `).join("")}</div>`:'<div class="muted" style="padding:10px 0;font-size:13px">当前无后台任务。</div>'}
      </section>
    </div>
  </div>
</div>`;const m=i.querySelector("[data-home-radar-host]");m&&h(async()=>{const{mountHomeRadarCard:e}=await import("./home_radar_card-XlcCIL8B.js");return{mountHomeRadarCard:e}},[],import.meta.url).then(({mountHomeRadarCard:e})=>e(m,{onUpdated:()=>void r()}))}async function r(){const i=document.getElementById("view-home");if(i){g||(g=!0,i.addEventListener("click",async t=>{const s=t.target;if(!s)return;if(s.closest('[data-home-act="refresh"]')){await r();return}const n=s.closest("[data-home-cancel]");if(n){const o=n.getAttribute("data-home-cancel")||"";if(!o)return;n.disabled=!0;try{await fetch("/api/jobs/cancel",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({job_id:o,confirm:!0})}),await r()}finally{n.disabled=!1}}})),i.innerHTML='<div class="skel" style="padding:16px"><div class="skel-line w45"></div><div class="skel-line w90" style="margin-top:12px"></div><div class="skel-line w70" style="margin-top:8px"></div></div>';try{const t=await w();$(i,t)}catch(t){const s=t instanceof Error?t.message:String(t);i.innerHTML=`<div class="notice-card is-error"><div><h3>今日工作台加载失败</h3><p>${a(s)}</p><div class="n-act"><button class="btn btn-primary" type="button" data-home-act="refresh">重试</button></div></div></div>`}}}export{r as mountHomeView};
