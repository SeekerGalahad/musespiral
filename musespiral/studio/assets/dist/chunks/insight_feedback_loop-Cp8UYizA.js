import{p as u,s as o,e as b,g as x,d as y}from"../app.js";function h(c){const f=async()=>{try{const r=(await x("/api/feedback/constraints")).items||[];if(!r.length){c.innerHTML='<p class="action-hint">当前尚无已采纳的读者反馈写作约束（可在上方点击「导入受众反馈」提炼并采纳）。</p>';return}const s=r.filter(n=>n.enabled!==!1).length;c.innerHTML=`
        <div class="muted" style="font-size:12px;margin-bottom:6px">已采纳读者反馈约束（共 ${r.length} 条 · 生效中 ${s} 条，起稿最多注入 Top 8）：</div>
        <div style="display:flex;flex-direction:column;gap:6px">
          ${r.map(n=>{const e=n.enabled!==!1;return`
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:6px 10px;border:1px solid var(--line-1,var(--line));border-radius:var(--radius-btn,6px);background:var(--paper-0,transparent)">
              <div style="min-width:0;flex:1;font-size:13px;line-height:1.5">
                <span class="badge ${e?"reviewed":"draft"}">${e?"生效中":"已暂停"}</span>
                <span class="badge" style="margin-left:4px">${b(n.category)}</span>
                <span style="margin-left:6px;${e?"":"text-decoration:line-through;color:var(--ink-2)"}">${b(n.rule_text)}</span>
              </div>
              <div style="display:flex;align-items:center;gap:6px;flex:none">
                <button type="button" class="btn btn-sm" data-fb-toggle-id="${b(n.id)}" data-fb-toggle-next="${e?"0":"1"}" style="min-height:28px;min-width:52px">${e?"暂停":"启用"}</button>
                <button type="button" class="btn btn-ghost btn-sm" data-fb-delete-id="${b(n.id)}" style="min-height:28px;min-width:48px">删除</button>
              </div>
            </div>`}).join("")}
        </div>
      `}catch{}};return c.dataset.fbConstraintsBound!=="1"&&(c.dataset.fbConstraintsBound="1",c.addEventListener("click",async d=>{const r=d.target;if(!r)return;const s=r.closest("[data-fb-toggle-id]");if(s){const e=s.getAttribute("data-fb-toggle-id")||"",p=s.getAttribute("data-fb-toggle-next")==="1";if(!e)return;s.disabled=!0;try{await u("/api/feedback/constraints/update",{confirm:!0,id:e,enabled:p}),o(p?"已重新启用该写作约束":"已暂停该写作约束（起稿将不再注入）","ok"),window.dispatchEvent(new CustomEvent("ms:constraints-changed")),await f()}catch(g){o(`更新约束失败：${g instanceof Error?g.message:String(g)}`,"err")}finally{s.disabled=!1}return}const n=r.closest("[data-fb-delete-id]");if(n){const e=n.getAttribute("data-fb-delete-id")||"";if(!e)return;n.disabled=!0;try{await u("/api/feedback/constraints/delete",{confirm:!0,id:e}),o("已删除该写作约束","ok"),window.dispatchEvent(new CustomEvent("ms:constraints-changed")),await f()}catch(p){o(`删除约束失败：${p instanceof Error?p.message:String(p)}`,"err")}finally{n.disabled=!1}}}),window.addEventListener("ms:constraints-changed",()=>{c.isConnected&&f()})),f(),f}function w(c,f){if(c.querySelector("#fb-loop-root"))return;const d=document.createElement("div");d.id="fb-loop-root",d.style.cssText="margin-top:14px;padding-top:12px;border-top:1px dashed var(--line)",d.innerHTML=`
    <div class="action-row" style="margin-bottom:8px">
      <strong style="font-size:14px">写作约束与选题回流闭环（预览确认后生效）</strong>
      <button type="button" class="btn btn-primary" id="fb-distill-btn" style="margin-left:auto">提炼写作约束与选题</button>
    </div>
    <div id="fb-distill-preview"></div>
    <div id="fb-active-constraints" style="margin-top:10px"></div>
  `,c.appendChild(d);const r=d.querySelector("#fb-distill-btn"),s=d.querySelector("#fb-distill-preview"),n=d.querySelector("#fb-active-constraints");let e=null;const p=n?h(n):async()=>{},g=l=>{if(!s)return;const a=l.writing_constraints.length?l.writing_constraints.map((i,t)=>`
          <label style="display:flex;gap:8px;align-items:flex-start;margin:6px 0;font-size:13px">
            <input type="checkbox" data-fb-c-idx="${t}" checked>
            <span><span class="badge">${b(i.category)}</span> ${b(i.rule_text)}</span>
          </label>
        `).join(""):'<p class="action-hint">未提炼出新的写作约束。</p>',m=l.next_topics.length?l.next_topics.map((i,t)=>`
          <div style="display:flex;gap:8px;align-items:center;margin:6px 0;font-size:13px">
            <label style="display:flex;gap:6px;align-items:center;flex:1">
              <input type="checkbox" data-fb-t-idx="${t}" checked>
              <span><strong>${b(i.title)}</strong> <span class="muted">${b(i.angle)}</span></span>
            </label>
            <button type="button" class="btn btn-ghost" data-fb-compose-topic="${t}">带约束去起稿</button>
          </div>
        `).join(""):'<p class="action-hint">未提炼出新的候选选题。</p>';s.innerHTML=`
      <div style="border:1px solid var(--line);border-radius:10px;padding:12px;background:var(--surface-2,transparent)">
        <p class="action-hint" style="margin-top:0">有效评论 ${l.comments_used} 条（已过滤水军 ${l.spam_filtered} 条）· 以下为预览，勾选并确认后才会落盘：</p>
        <div style="margin-bottom:10px">
          <strong style="font-size:13px">候选写作约束</strong>
          ${a}
          <div class="action-row" style="margin-top:6px">
            <button type="button" class="btn btn-primary" id="fb-promote-c-btn">确认采纳选中约束</button>
          </div>
        </div>
        <div>
          <strong style="font-size:13px">候选新选题</strong>
          ${m}
          <div class="action-row" style="margin-top:6px">
            <button type="button" class="btn" id="fb-promote-t-btn">确认采纳选中选题入库</button>
          </div>
        </div>
      </div>
    `};s?.addEventListener("click",async l=>{const a=l.target;if(a?.id==="fb-promote-c-btn"&&e){const i=Array.from(s.querySelectorAll("[data-fb-c-idx]:checked")).map(t=>e.writing_constraints[Number(t.getAttribute("data-fb-c-idx"))]).filter(Boolean);if(!i.length){o("请至少勾选一条写作约束","err");return}try{const t=await u("/api/feedback/promote_constraints",{confirm:!0,constraints:i});o(`已采纳 ${i.length} 条写作约束（新增 ${t.added_ids.length} 条），下次起稿自动生效`,"ok"),await p()}catch(t){o(`采纳约束失败：${t instanceof Error?t.message:String(t)}`,"err")}return}if(a?.id==="fb-promote-t-btn"&&e){const i=Array.from(s.querySelectorAll("[data-fb-t-idx]:checked")).map(t=>e.next_topics[Number(t.getAttribute("data-fb-t-idx"))]).filter(Boolean);if(!i.length){o("请至少勾选一个候选选题","err");return}try{const t=await u("/api/feedback/promote_topics",{confirm:!0,topics:i});o(`已将 ${t.total} 个候选选题写入素材选题池`,"ok")}catch(t){o(`采纳选题失败：${t instanceof Error?t.message:String(t)}`,"err")}return}const m=a?.closest("[data-fb-compose-topic]");if(m&&e){const i=e.next_topics[Number(m.getAttribute("data-fb-compose-topic"))];i&&(window.location.hash=y("compose",{from:"insight",title:i.title}))}}),r?.addEventListener("click",async()=>{const l=f().trim();r.disabled=!0;try{const a=await u("/api/feedback/distill_actions",{confirm:!0,text:l,use_ai:!0});e=a,g(a),o(`已提炼 ${a.writing_constraints.length} 条候选约束与 ${a.next_topics.length} 个候选选题`,"ok")}catch(a){o(`提炼失败：${a instanceof Error?a.message:String(a)}`,"err")}finally{r.disabled=!1}}),p()}export{h as mountActiveConstraintsList,w as mountFeedbackLoopSection};
