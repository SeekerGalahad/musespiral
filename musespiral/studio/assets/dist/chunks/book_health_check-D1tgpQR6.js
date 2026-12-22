import{g as c,e as l,s as d}from"../app.js";function p(n){const o=n.consistency_alerts||[],i=n.hook_reminders||[],e=n.new_entities||[],r=o.length?o.map(t=>`<li class="ms-bh-item is-warn"><strong>⚠ ${l(t.entity_name)}</strong>：${l(t.message)}</li>`).join(""):'<li class="ms-bh-empty">未发现已退场角色复活等设定冲突。</li>',m=i.length?i.map(t=>`<li class="ms-bh-item ${t.severity==="warn"?"is-warn":"is-info"}"><strong>${t.severity==="warn"?"⏰ 超期伏笔":"📌 长期伏笔"}</strong>：${l(t.title)}（已跨 ${t.overdue_chapters} 章${t.mentioned_in_chapter?" · 本章已提及":""}）</li>`).join(""):'<li class="ms-bh-empty">当前无超期未收伏笔提醒。</li>',a=e.length?e.map(t=>`<li class="ms-bh-item is-info"><strong>${l(t.name)}</strong>（出现 ${t.count} 次）${t.sample?`<div class="ms-bh-sample">${l(t.sample)}</div>`:""}</li>`).join(""):'<li class="ms-bh-empty">未发现高频未登记的新实体。</li>',s=n.summary?.healthy!==!1&&o.length===0;return`
    <div class="ms-bh-status ${s?"is-ok":"is-warn"}" style="margin-bottom:12px;padding:8px 10px;border-radius:6px;background:var(--surface-2,rgba(128,128,128,.08))">
      ${s?"✅ 本章设定一致性与伏笔状态良好，可安心定稿。":"⚠️ 检测到需要关注的设定冲突或超期伏笔，请核对后再定稿。"}
    </div>
    <section style="margin-bottom:12px">
      <h4 style="margin:0 0 6px;font-size:13px">设定一致性告警（${o.length}）</h4>
      <ul style="margin:0;padding-left:18px;font-size:12px;line-height:1.6">${r}</ul>
    </section>
    <section style="margin-bottom:12px">
      <h4 style="margin:0 0 6px;font-size:13px">伏笔超期提醒（${i.length}）</h4>
      <ul style="margin:0;padding-left:18px;font-size:12px;line-height:1.6">${m}</ul>
    </section>
    <section>
      <h4 style="margin:0 0 6px;font-size:13px">未登记新实体候选（${e.length}）</h4>
      <ul style="margin:0;padding-left:18px;font-size:12px;line-height:1.6">${a}</ul>
    </section>
  `}async function h(n,o,i){const e=document.createElement("div");e.className="ms-pub2-modal-ov",e.setAttribute("role","dialog"),e.setAttribute("aria-modal","true"),e.innerHTML=`<div class="ms-pub2-modal" style="max-width:560px">
    <div class="ms-pub2-modal-head">
      <h3 class="ms-pub2-modal-title">🩺 章节定稿前实时体检（零 LLM）</h3>
      <button class="btn btn-ghost btn-sm" type="button" data-bh-close aria-label="关闭">✕</button>
    </div>
    <div class="ms-pub2-modal-body" data-bh-body><p>正在扫描本章设定一致性、伏笔与新实体…</p></div>
    <div class="ms-pub2-modal-foot">
      <button class="btn" type="button" data-bh-close>关闭</button>
      ${i?.onProceedFinalize?'<button class="btn btn-primary" type="button" data-bh-finalize>前往定稿</button>':""}
    </div>
  </div>`;const r=()=>{document.removeEventListener("keydown",m),e.remove()},m=s=>{s.key==="Escape"&&(s.stopPropagation(),r())};e.addEventListener("click",s=>{const t=s.target;if(s.target===e||t.closest("[data-bh-close]")){r();return}t.closest("[data-bh-finalize]")&&(r(),i?.onProceedFinalize?.())}),document.addEventListener("keydown",m),document.body.appendChild(e);const a=e.querySelector("[data-bh-body]");try{const t=(await c(`/api/book/pov/audit?slug=${encodeURIComponent(n)}&node=${encodeURIComponent(o)}`)).health||{new_entities:[],hook_reminders:[],consistency_alerts:[]};a&&(a.innerHTML=p(t))}catch(s){const t=s instanceof Error?s.message:String(s);a&&(a.innerHTML=`<p class="ms-pub2-modal-err">体检失败：${l(t)}</p>`),d(`章节体检失败：${t}`,"err")}}export{h as openChapterHealthDrawer,p as renderChapterHealthHtml};
