import{f as B}from"./error_map-CaclKNjw.js";import"../app.js";function s(r){return String(r??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;")}function x(r,d="info"){const i=globalThis;typeof i.toast=="function"&&i.toast(r,d)}async function h(r,d){const i=await fetch(r,{headers:{Accept:"application/json",...d?.body?{"Content-Type":"application/json"}:{}},...d}),c=await i.json().catch(()=>({}));if(!i.ok)throw new Error(B(c?.error||c?.message||`HTTP ${i.status}`,"雷达请求失败"));return c}async function C(r,d={}){r.innerHTML='<div class="muted" style="font-size:13px;padding:8px 0">正在加载今日资讯雷达…</div>';let i,c=[],S="",T=[];try{const[l,t,n]=await Promise.all([h("/api/radar/preview?limit=15"),h("/api/style-dna").catch(()=>({items:[],default_id:""})),h("/api/radar/dates?limit=14").catch(()=>({ok:!0,dates:[]}))]);i=l,c=Array.isArray(t.items)?t.items:[],S=String(t.default_id||""),T=Array.isArray(n.dates)?n.dates:[]}catch(l){const t=l instanceof Error?l.message:String(l);r.innerHTML=`<div class="muted" style="font-size:13px;padding:6px 0">资讯雷达暂不可用：${s(t)}</div>`;return}if(!i.available||!Array.isArray(i.items)||!i.items.length){r.innerHTML=`<div class="muted" style="font-size:13px;padding:6px 0">${s(i.reason||"当前工作区未检测到今日资讯雷达条目。")}</div>`;return}let f=i.items,g=String(i.date||""),v=!1,_=!1,z=!1,b=null,u=null,w=!1,y=0,k=null;const E=()=>{k!==null&&(clearInterval(k),k=null)},m=()=>{const l=v?f:f.slice(0,6),t=!!u,n=T.length>=2?`<select data-radar-date aria-label="选择雷达日期"${t?" disabled":""} style="min-height:28px;padding:2px 8px;border:1px solid var(--line-1);border-radius:var(--radius-btn);background:var(--paper-0);color:var(--ink-1);font-size:12px">
           ${T.map(e=>`<option value="${s(e.date)}"${e.date===g?" selected":""}>${s(e.date)}</option>`).join("")}
         </select>`:`<span class="badge">${s(g)}</span>`,o=c.length?`<label style="display:inline-flex;align-items:center;gap:6px;font-size:12px">
           <span class="muted">风格基因</span>
           <select data-radar-dna${t?" disabled":""} style="min-height:28px;padding:2px 8px;border:1px solid var(--line-1);border-radius:var(--radius-btn);background:var(--paper-0);color:var(--ink-1);font-size:12px">
             ${c.map(e=>`<option value="${s(e.id)}"${e.id===S?" selected":""}>${s(e.name||e.id)}</option>`).join("")}
           </select>
         </label>`:"",a=`
      <label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;min-height:28px;padding:0 8px;border:1px solid var(--line-1);border-radius:var(--radius-btn);background:var(--paper-0);cursor:pointer;user-select:none" title="勾选后调用已配置 AI 模型结合风格基因与写作约束成稿；不勾选则秒出结构化骨架">
        <input type="checkbox" data-radar-use-ai${_?" checked":""}${t?" disabled":""} style="min-width:15px;min-height:15px;margin:0" />
        <span>AI 成稿</span>
      </label>
    `,$=t?`<div data-radar-draft-status class="muted" style="font-size:12px;margin-bottom:8px;padding:6px 10px;border:1px dashed var(--line-1);border-radius:var(--radius-btn)">${w?`AI 起稿中（已耗时 ${y}s），请勿重复点击`:`骨架起稿中（已耗时 ${y}s）…`}</div>`:z?'<div class="muted" style="font-size:12px;margin-bottom:8px">正在切换历史日报…</div>':"";r.innerHTML=`
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:10px">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          <h3 class="action-title" style="margin:0">今日资讯雷达</h3>
          ${n}
          <span class="muted" style="font-size:12px">共 ${f.length} 条 · 已入池 ${i.already_imported??0} · 待导入 ${i.would_import??0}</span>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          ${o}
          ${a}
          <button class="btn btn-sm" type="button" data-radar-import="selected"${t?" disabled":""} style="min-height:28px">导入所选</button>
          <button class="btn btn-primary btn-sm" type="button" data-radar-import="all"${t?" disabled":""} style="min-height:28px">全部入池</button>
        </div>
      </div>
      ${$}
      <div style="display:flex;flex-direction:column;gap:8px">
        ${l.map(e=>{const A=u===e.uri?w?`AI 起稿中（${y}s）`:"起稿中…":"一键起稿";return`
          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:9px 10px;border:1px solid var(--line-1);border-radius:var(--radius-btn);background:var(--paper-0)">
            <label style="display:flex;align-items:flex-start;gap:8px;min-width:0;flex:1;cursor:pointer">
              <input type="checkbox" data-radar-uri="${s(e.uri)}"${e.already_imported?"":" checked"}${t?" disabled":""} style="min-width:16px;min-height:16px;margin-top:3px;flex:none" />
              <span class="badge ${e.tier==="synthesis"?"reviewed":"draft"}" style="flex:none;margin-top:1px">${e.tier==="synthesis"?"综述":s(e.tier)}</span>
              <span style="min-width:0;flex:1;display:flex;flex-direction:column;gap:2px">
                <span style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:1.4;word-break:break-word;font-weight:500" title="${s(e.title)}">${s(e.title)}</span>
                ${e.category?`<span class="muted" style="font-size:12px">${s(e.category)}</span>`:""}
              </span>
            </label>
            <div style="display:flex;align-items:center;gap:8px;flex:none">
              <span class="muted" style="font-size:12px">${e.already_imported?"已入池":"未入池"}</span>
              <button class="btn btn-sm" type="button" data-radar-draft-uri="${s(e.uri)}"${t?" disabled":""} style="min-height:28px">${A}</button>
            </div>
          </div>`}).join("")}
      </div>
      ${f.length>6?`<div style="margin-top:8px"><button class="btn btn-ghost btn-sm" type="button" data-radar-toggle style="min-height:28px">${v?"收起列表":`展开全部 ${f.length} 条`}</button></div>`:""}
    `};m(),r.dataset.radarBound!=="1"&&(r.dataset.radarBound="1",r.addEventListener("change",async l=>{const t=l.target;if(t){if(t.matches("[data-radar-use-ai]")){_=!!t.checked;return}if(t.matches("[data-radar-date]")){if(u)return;const n=String(t.value||"").trim();if(!n||n===g)return;b&&b.abort();const o=new AbortController;b=o,z=!0,m();try{const a=await h(`/api/radar/preview?date=${encodeURIComponent(n)}&limit=15`,{signal:o.signal});if(b!==o)return;i=a,f=Array.isArray(a.items)?a.items:[],g=String(a.date||n),v=!1}catch(a){if(a?.name==="AbortError")return;x(a instanceof Error?a.message:String(a),"err")}finally{b===o&&(b=null,z=!1,m())}}}}),r.addEventListener("click",async l=>{const t=l.target;if(!t)return;if(t.closest("[data-radar-toggle]")){v=!v,m();return}const n=t.closest("[data-radar-import]");if(n){if(u)return;const a=n.getAttribute("data-radar-import"),$=Array.from(r.querySelectorAll("input[data-radar-uri]:checked")).map(e=>e.getAttribute("data-radar-uri")||"").filter(Boolean);if(a==="selected"&&!$.length){x("请至少勾选一条资讯雷达条目","err");return}n.disabled=!0;try{const e=await h("/api/radar/import",{method:"POST",body:JSON.stringify({confirm:!0,date:g||void 0,uris:a==="selected"?$:void 0})});x(`已导入 ${e.imported??0} 条素材（去重跳过 ${e.skipped_dup??0} 条）`,"ok"),d.onUpdated&&d.onUpdated()}catch(e){x(e instanceof Error?e.message:String(e),"err")}finally{n.disabled=!1}return}const o=t.closest("[data-radar-draft-uri]");if(o){if(u)return;const a=o.getAttribute("data-radar-draft-uri")||"";if(!a)return;const e=r.querySelector("[data-radar-dna]")?.value||S||void 0,I=r.querySelector("[data-radar-use-ai]"),A=I?!!I.checked:_;u=a,w=A,y=0,m(),E(),k=setInterval(()=>{y+=1,m()},1e3);try{const p=await h("/api/radar/draft",{method:"POST",body:JSON.stringify({confirm:!0,date:g||void 0,uri:a,style_dna_id:e,use_ai:A})}),H=p.used_ai?"AI 草稿":"骨架草稿";x(`已生成${H}：${p.title||p.article_path||""}`,"ok"),p.article_path?window.location.hash=`#article?path=${encodeURIComponent(p.article_path)}&tab=edit`:d.onUpdated&&d.onUpdated()}catch(p){x(p instanceof Error?p.message:String(p),"err")}finally{E(),u=null,w=!1,y=0,m()}}}))}export{C as mountHomeRadarCard};
