import{a as qt}from"./dialogs-C_x5PNth.js";import{g as W,p as j,s as v,e as b}from"../app.js";function Bt(t={}){const a=new URLSearchParams;return a.set("sort","updated"),t.kind&&a.set("kind",t.kind),t.starred&&a.set("starred","1"),t.tag&&a.set("tag",t.tag),t.q&&t.q.trim()&&a.set("q",t.q.trim()),`/api/prompts?${a.toString()}`}const jt={async list(t={},a){const s=await W(Bt(t),a);return Array.isArray(s?.items)?s.items:[]},get(t,a){return W(`/api/prompt?id=${encodeURIComponent(t)}`,a)},save(t){const a={confirm:!0,title:t.title,body:t.body,negative:t.negative,tags:t.tags,notes:t.notes,params:t.params??{}};return t.id?(a.id=t.id,a.message=t.message||"手动修改"):t.origin&&(a.origin=t.origin),j("/api/action/prompt_save",a)},remove(t){return j("/api/action/prompt_delete",{confirm:!0,id:t})},star(t,a){return j("/api/action/prompt_star",{confirm:!0,id:t,starred:a})},restore(t,a){return j("/api/action/prompt_restore",{confirm:!0,id:t,version:a})},copilot(t){return j("/api/action/prompt_copilot",{confirm:!0,...t})},exportAll(){return W("/api/prompts/export")},importItems(t,a){return j("/api/action/prompt_import",{confirm:!0,items:t,on_conflict:a})},seed(){return j("/api/action/prompt_seed",{confirm:!0})},getSettings(t){return W("/api/settings",t)}};async function Pt(t){const a=window;if(typeof a.mgLoad!="function"){v("当前环境未加载共享生成面板（mgLoad 不可用）","err");return}t.genBtn&&(t.genBtn.disabled=!0);try{if(await a.mgLoad(),!a.MG||typeof a.MG.mount!="function")throw new Error("生成面板未就绪");t.mgHost.hidden=!1,t.mgHost.innerHTML="",a.MG.mount(t.mgHost,{context:"prompts",promptId:t.activeId,values:{...t.slotValues},onGen:t.onGen,onAdopt:t.onAdopt,onClose:t.onClose})}catch(s){v(`打开生成面板失败：${s instanceof Error?s.message:String(s)}`,"err")}finally{t.genBtn&&(t.genBtn.disabled=!1)}}async function _t(t,a){const s=await t.copilot({mode:a.mode,lang:a.lang,idea:a.mode==="compose"?a.inputText:void 0,prompt:a.mode==="refine"?a.body:void 0,feedback:a.mode==="refine"?a.inputText:void 0,profile:a.profile||void 0,reroll:a.reroll||void 0});if(s.ok===!1||s.error)throw new Error(s.error||"AI 生成失败");return{candidates:Array.isArray(s.candidates)?s.candidates:[],critique:Array.isArray(s.critique)?s.critique:[]}}const Ot=["1:1","16:9","9:16"],zt={manual:"手写",ai:"AI 起草",history:"历史存入",import:"导入",seed:"模板"},Lt=/\{\{([^{}]+)\}\}/g;function Et(t){const a=t?.versions;return!Array.isArray(a)||!a.length?null:a[a.length-1]??null}function Nt(t){const a=[],s=new Set,o=new RegExp(Lt.source,"g");let n;const l=String(t||"");for(;(n=o.exec(l))!==null;){const m=n[1].trim();m&&!s.has(m)&&(s.add(m),a.push(m))}return a}function Rt(t,a,s){const o=String(t||""),n=new RegExp(Lt.source,"g"),l=[],m=new Set;let r="",c=0,w;for(;(w=n.exec(o))!==null;){r+=s(o.slice(c,w.index));const x=w[0],S=w[1].trim();if(!S)r+=s(x);else{const A=String(a[S]??"").trim();A?r+=`<mark class="ms-pm2-slot-fill">${s(A)}</mark>`:(r+=`<span class="ms-pm2-slot-miss">${s(x)}</span>`,m.has(S)||(m.add(S),l.push(S)))}c=w.index+x.length}return r+=s(o.slice(c)),{html:r,missing:l}}function Dt(t,a,s){const o=String(t||""),n=String(a||"");if(o===n)return s(n);let l=0;const m=Math.min(o.length,n.length);for(;l<m&&o[l]===n[l];)l+=1;let r=0;for(;r<m-l&&o[o.length-1-r]===n[n.length-1-r];)r+=1;const c=o.slice(0,l),w=o.slice(l,o.length-r),x=n.slice(l,n.length-r),S=r>0?o.slice(o.length-r):"";let A=s(c);return w&&(A+=`<del class="ms-pm2-diff-del">${s(w)}</del>`),x&&(A+=`<ins class="ms-pm2-diff-ins">${s(x)}</ins>`),A+=s(S),A}function Ft(t){const a=String(t||"").split(/[,，、\s]+/).map(n=>n.trim()).filter(Boolean),s=[],o=new Set;for(const n of a)o.has(n)||(o.add(n),s.push(n));return s}function At(t){const a=String(t||"").replace(/^#/,""),s=a.indexOf("?");if(s<0)return{q:"",promptId:"",pickId:"",legacy:!1};const o=new URLSearchParams(a.slice(s+1)),n=o.get("legacy_prompts")||"";return{q:o.get("q")||"",promptId:o.get("prompt_id")||"",pickId:o.get("pick")||"",legacy:n==="1"||n.toLowerCase()==="true"}}function Jt(t){const a=new Map;for(const s of t){const o=Array.isArray(s.tags)?s.tags:[];for(const n of o){const l=String(n||"").trim();l&&a.set(l,(a.get(l)??0)+1)}}return Array.from(a.entries()).map(([s,o])=>({tag:s,count:o})).sort((s,o)=>o.count-s.count||s.tag.localeCompare(o.tag))}function Ut(t,a){if(t.title!==a.title||t.body!==a.body||t.negative!==a.negative||t.notes!==a.notes||t.size!==a.size||t.profile!==a.profile||t.tags.length!==a.tags.length)return!0;for(let s=0;s<t.tags.length;s+=1)if(t.tags[s]!==a.tags[s])return!0;return!1}function it(t){if(!t)return{title:"",body:"",negative:"",tags:[],notes:"",size:"",profile:""};const a=Et(t);return{title:String(t.title??""),body:String(a?.body??""),negative:String(a?.negative??""),tags:Array.isArray(t.tags)?t.tags.map(String):[],notes:String(t.notes??""),size:String(t.params?.size??""),profile:String(t.params?.profile??"")}}function Gt(t,a){const s=[],o=new Set;for(const n of t){const l=typeof n?.id=="string"?n.id.trim():"";l&&a.has(l)&&!o.has(l)&&(o.add(l),s.push(l))}return s}function Vt(t=new Date){const a=o=>String(o).padStart(2,"0");return`musespiral-prompts-${`${t.getFullYear()}${a(t.getMonth()+1)}${a(t.getDate())}-${a(t.getHours())}${a(t.getMinutes())}`}.json`}function Kt(t){const s=(t?.ai??{}).media??{},o=typeof s.default=="string"?s.default:"",n=s.profiles,l=[];if(Array.isArray(n))for(const m of n){if(!m||typeof m!="object")continue;const r=m,c=String(r.id||r.name||"").trim();if(!c)continue;const w=String(r.model||"").trim(),x=String(r.label||r.name||c).trim();l.push({id:c,label:x,model:w})}else if(n&&typeof n=="object")for(const[m,r]of Object.entries(n)){if(!r||typeof r!="object")continue;const c=r,w=String(c.model||"").trim(),x=String(c.label||c.name||m).trim();l.push({id:m,label:x,model:w})}return{profiles:l,defaultId:o}}function Qt(t){if(typeof document>"u")return;document.querySelector(".ms-pm2-io-overlay")?.remove();const a=document.createElement("div");a.className="ms-pm2-io-overlay",a.setAttribute("role","dialog"),a.setAttribute("aria-modal","true"),a.setAttribute("aria-label","提示词导入导出与模板"),a.innerHTML=`
    <div class="ms-pm2-io-dialog">
      <div class="ms-pm2-io-head">
        <h3>导入 / 导出 / 预置模板</h3>
        <button class="btn btn-sm btn-ghost" type="button" data-io-close aria-label="关闭">✕</button>
      </div>

      <div class="ms-pm2-io-sec">
        <h4>导出全部提示词</h4>
        <p class="action-hint">将当前提示词库完整导出为 JSON 文件，便于备份或跨库迁移。</p>
        <button class="btn" type="button" data-io-export>导出 JSON</button>
      </div>

      <div class="ms-pm2-io-sec">
        <h4>导入提示词 JSON</h4>
        <p class="action-hint">选择之前导出的 JSON 文件（支持 <code>{ items: [...] }</code> 或数组格式）。</p>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
          <input type="file" accept=".json,application/json" data-io-file />
        </div>
        <div class="ms-pm2-io-conflict" data-io-conflict hidden>
          <p class="action-hint" data-io-dup-msg></p>
          <label class="ms-pm2-radio"><input type="radio" name="pm2-conflict" value="skip" checked /> 跳过重复 ID（保留现有）</label>
          <label class="ms-pm2-radio"><input type="radio" name="pm2-conflict" value="rename" /> 自动重命名 ID（全部导入）</label>
        </div>
        <div style="display:flex;gap:8px;align-items:center;margin-top:8px">
          <button class="btn btn-primary" type="button" data-io-import disabled>开始导入</button>
          <span class="action-hint" data-io-status></span>
        </div>
      </div>

      <div class="ms-pm2-io-sec">
        <h4>预置示例模板</h4>
        <p class="action-hint">导入官方内置的常用图文提示词模板（幂等，已存在不重复覆盖）。</p>
        <button class="btn" type="button" data-io-seed>载入预置模板</button>
      </div>
    </div>
  `;let s=[],o=!1;const n=()=>{window.removeEventListener("keydown",l),window.removeEventListener("hashchange",n),a.remove()},l=f=>{f.key==="Escape"&&(f.preventDefault(),n())};window.addEventListener("keydown",l),window.addEventListener("hashchange",n),a.addEventListener("click",f=>{(f.target===a||f.target.closest("[data-io-close]"))&&n()});const m=a.querySelector("[data-io-file]"),r=a.querySelector("[data-io-import]"),c=a.querySelector("[data-io-status]"),w=a.querySelector("[data-io-conflict]"),x=a.querySelector("[data-io-dup-msg]");m?.addEventListener("change",async()=>{s=[],o=!1,r&&(r.disabled=!0),w&&(w.hidden=!0),c&&(c.textContent="");const f=m.files?.[0];if(f)try{const g=await f.text(),y=JSON.parse(g),I=Array.isArray(y)?y:y&&typeof y=="object"&&Array.isArray(y.items)?y.items:y&&typeof y=="object"&&y.data&&Array.isArray(y.data.items)?y.data.items:null;if(!I||!I.length){c&&(c.textContent="文件中未找到可导入的提示词条目");return}s=I;const k=Gt(s,t.existingIds);o=k.length>0,o&&w&&x&&(w.hidden=!1,x.innerHTML=`检测到 <strong>${k.length}</strong> 条与现有库 ID 冲突，请选择处理策略：`),c&&(c.textContent=`已解析 ${s.length} 条记录，准备就绪`),r&&(r.disabled=!1)}catch(g){c&&(c.textContent=`JSON 解析失败：${g instanceof Error?g.message:String(g)}`)}});const S=a.querySelector("[data-io-export]");S?.addEventListener("click",async()=>{S.disabled=!0;try{const g=(await t.api.exportAll()).data??{items:[]},y=new Blob([JSON.stringify(g,null,2)],{type:"application/json;charset=utf-8"}),I=URL.createObjectURL(y),k=document.createElement("a");k.href=I,k.download=Vt(),document.body.appendChild(k),k.click(),k.remove(),setTimeout(()=>URL.revokeObjectURL(I),1e3),v(`已导出 ${(g.items??[]).length} 条提示词`,"ok")}catch(f){v(`导出失败：${f instanceof Error?f.message:String(f)}`,"err")}finally{S.disabled=!1}}),r?.addEventListener("click",async()=>{if(!s.length)return;const f=o&&a.querySelector('input[name="pm2-conflict"]:checked')?.value||"skip";r.disabled=!0;try{const g=await t.api.importItems(s,f);if(g.ok===!1||g.error)throw new Error(g.error||"导入失败");const y=`导入完成：新增 ${g.imported??0} 条${g.skipped?`，跳过 ${g.skipped} 条`:""}`;v(y,"ok"),await t.onChanged(),n()}catch(g){v(`导入失败：${g instanceof Error?g.message:String(g)}`,"err"),r.disabled=!1}});const A=a.querySelector("[data-io-seed]");A?.addEventListener("click",async()=>{A.disabled=!0;try{const f=await t.api.seed();if(f.ok===!1||f.error)throw new Error(f.error||"载入失败");const g=Array.isArray(f.added)?f.added.length:0;v(g>0?`已载入 ${g} 条预置模板`:"预置模板已全部存在，无需重复导入",g>0?"ok":"info"),await t.onChanged(),n()}catch(f){v(`载入模板失败：${f instanceof Error?f.message:String(f)}`,"err")}finally{A.disabled=!1}}),document.body.appendChild(a);const H=a.querySelector("[data-io-close]");H&&H.focus()}const Yt=`
  <div class="ms-pm2-head">
    <div>
      <h1 class="ms-pm2-title">提示词中心</h1>
      <p class="ms-pm2-sub">模板库 · 变量槽位 · 版本对比 · AI 助手与预览生成</p>
    </div>
    <div class="ms-pm2-head-actions">
      <button class="btn" type="button" data-pm-io>导入 / 导出 / 模板</button>
      <button class="btn btn-primary" type="button" data-pm-new>+ 新建提示词</button>
    </div>
  </div>

  <div class="ms-pm2-grid">
    <aside class="ms-pm2-col">
      <div class="ms-pm2-card">
        <input class="input" type="search" placeholder="搜索标题、正文、标签…" data-pm-search />
        <div class="chips" data-pm-filters>
          <button class="chip is-active" type="button" data-pm-filter="all">全部</button>
          <button class="chip" type="button" data-pm-filter="starred">★ 收藏</button>
          <button class="chip" type="button" data-pm-filter="image">图片</button>
          <button class="chip" type="button" data-pm-filter="video">视频</button>
        </div>
        <div class="ms-pm2-tags" data-pm-tags></div>
        <div class="ms-pm2-list" data-pm-list>
          <p class="action-hint">加载提示词中…</p>
        </div>
      </div>
    </aside>

    <section class="ms-pm2-col">
      <div class="ms-pm2-card">
        <div class="ms-pm2-card-head">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <h3 class="ms-pm2-card-title" data-pm-ed-heading>新建提示词</h3>
            <span class="badge" data-pm-origin hidden></span>
            <span class="ms-pm2-dirty" data-pm-dirty hidden>未保存</span>
          </div>
          <div style="display:flex;gap:6px;align-items:center">
            <button class="btn btn-sm" type="button" data-pm-ed-star hidden>☆ 收藏</button>
            <button class="btn btn-sm btn-primary" type="button" data-pm-save>保存</button>
            <button class="btn btn-sm" type="button" data-pm-delete hidden style="color:var(--crimson,#c9452c)">删除</button>
          </div>
        </div>

        <div class="ms-pm2-field">
          <label for="pm2-title">标题</label>
          <input id="pm2-title" class="input" type="text" placeholder="给提示词起一个易识别的名字" data-pm-f-title />
        </div>

        <div class="ms-pm2-field">
          <label for="pm2-body">
            <span>正文模板</span>
            <span class="action-hint">用 <code>{{变量名}}</code> 声明可填槽位</span>
          </label>
          <textarea id="pm2-body" class="input ms-pm2-textarea" rows="6" placeholder="描述画面主体、光影、构图与风格，例如：{{主体}}，电影感柔光…" data-pm-f-body></textarea>
        </div>

        <div class="ms-pm2-field">
          <label for="pm2-neg">负向提示词（可选）</label>
          <textarea id="pm2-neg" class="input ms-pm2-textarea is-sm" rows="2" placeholder="不想出现的元素，如：水印、模糊、畸变" data-pm-f-neg></textarea>
          <div class="ms-pm2-neg-hint" data-pm-neg-hint hidden></div>
        </div>

        <div class="ms-pm2-row2">
          <div class="ms-pm2-field">
            <label for="pm2-tags">标签（逗号或空格分隔）</label>
            <input id="pm2-tags" class="input" type="text" placeholder="封面, 极简, 暖色调" data-pm-f-tags />
          </div>
          <div class="ms-pm2-field">
            <label for="pm2-notes">备注</label>
            <input id="pm2-notes" class="input" type="text" placeholder="适用场景或调参说明" data-pm-f-notes />
          </div>
        </div>

        <div class="ms-pm2-row2">
          <div class="ms-pm2-field">
            <label for="pm2-size">默认画幅</label>
            <select id="pm2-size" class="input" data-pm-f-size>
              <option value="">（不指定画幅）</option>
              ${Ot.map(t=>`<option value="${t}">${t}</option>`).join("")}
            </select>
          </div>
          <div class="ms-pm2-field">
            <label for="pm2-profile">媒体档案</label>
            <select id="pm2-profile" class="input" data-pm-f-profile>
              <option value="">（不指定档案）</option>
            </select>
          </div>
        </div>
      </div>

      <div class="ms-pm2-card" data-pm-meta-card hidden>
        <div class="ms-pm2-tabs">
          <button class="chip is-active" type="button" data-pm-tab="versions">版本历史</button>
          <button class="chip" type="button" data-pm-tab="stats">使用统计</button>
        </div>
        <div data-pm-tab-body></div>
      </div>
    </section>

    <aside class="ms-pm2-col ms-pm2-right">
      <div class="ms-pm2-card" data-pm-use-card>
        <div class="ms-pm2-card-head">
          <h3 class="ms-pm2-card-title">使用与预览</h3>
          <span class="action-hint" data-pm-use-model></span>
        </div>
        <div class="ms-pm2-slot-list" data-pm-slots></div>
        <div class="ms-pm2-preview-box" data-pm-preview></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn btn-primary" type="button" data-pm-gen>生成预览</button>
          <button class="btn" type="button" data-pm-copy>复制提示词</button>
        </div>
        <div data-pm-mg-host hidden></div>
      </div>

      <div class="ms-pm2-card">
        <div class="ms-pm2-card-head">
          <h3 class="ms-pm2-card-title">AI 提示词助手</h3>
          <div class="chips">
            <button class="chip is-active" type="button" data-pm-cp-mode="compose">起草</button>
            <button class="chip" type="button" data-pm-cp-mode="refine">润色</button>
            <button class="chip is-active" type="button" data-pm-cp-lang="zh">中</button>
            <button class="chip" type="button" data-pm-cp-lang="en">EN</button>
          </div>
        </div>
        <textarea class="input ms-pm2-textarea is-sm" rows="3" placeholder="描述你想要的画面创意或主题…" data-pm-cp-input></textarea>
        <div style="display:flex;gap:8px">
          <button class="btn btn-primary" type="button" data-pm-cp-run>生成候选</button>
          <button class="btn" type="button" data-pm-cp-reroll hidden>换一批</button>
        </div>
        <div data-pm-cp-out></div>
      </div>
    </aside>
  </div>
`;function Zt(t,a){return'<option value="">（不指定档案）</option>'+t.map(s=>{const o=s.model?` · ${s.model}`:"",n=s.id===a?"（默认）":"";return`<option value="${b(s.id)}">${b(s.label+o+n)}</option>`}).join("")}function Wt(t,a){return t.length?t.slice(0,16).map(({tag:s,count:o})=>`<button class="chip${a===s?" is-active":""}" type="button" data-pm-tag="${b(s)}">#${b(s)} (${o})</button>`).join(""):""}function Xt(t,a){return t.length?t.map(s=>{const o=Array.isArray(s.slots)?s.slots.length:s.slots&&typeof s.slots=="object"?Object.keys(s.slots).length:0,n=s.stats?.previewed??0,l=s.stats?.adopted??0;return`<div class="ms-pm2-item${s.id===a?" is-active":""}" data-pm-id="${b(s.id)}">
        <div class="ms-pm2-item-top">
          <span class="ms-pm2-item-title">${b(s.title||"未命名提示词")}</span>
          <button class="ms-pm2-star-btn${s.starred?" is-on":""}" type="button" data-pm-star-id="${b(s.id)}" aria-label="${s.starred?"取消收藏":"收藏"}">${s.starred?"★":"☆"}</button>
        </div>
        ${s.excerpt?`<div class="ms-pm2-item-excerpt">${b(s.excerpt)}</div>`:""}
        <div class="ms-pm2-item-meta">
          <span class="badge">v${s.version??1}</span>
          ${o>0?`<span>${o} 槽位</span>`:""}
          ${n||l?`<span>预 ${n} · 采 ${l}</span>`:""}
        </div>
      </div>`}).join(""):`<div class="empty" style="padding:16px 8px">
      <div class="empty-title">暂无匹配的提示词</div>
      <div class="empty-text">点击右上角「+ 新建提示词」或载入预置模板。</div>
    </div>`}function te(t,a){if(a==="versions"){const l=Array.isArray(t.versions)?t.versions:[];if(!l.length)return'<p class="action-hint">暂无版本记录</p>';const m=l[l.length-1]?.v;return`<div class="ms-pm2-ver-list">${[...l].reverse().map((c,w)=>{const x=l.length-1-w,S=x>0?l[x-1]:null,A=S?Dt(S.body,c.body,b):b(c.body||""),H=c.v===m;return`<div class="ms-pm2-ver-card">
          <div class="ms-pm2-ver-head">
            <div>
              <strong>v${c.v}</strong>
              ${c.message?` <span class="action-hint">· ${b(c.message)}</span>`:""}
              ${c.saved_at?` <span class="action-hint">· ${b(String(c.saved_at).replace("T"," ").slice(0,16))}</span>`:""}
            </div>
            ${H?'<span class="badge pass">当前版本</span>':`<button class="btn btn-sm" type="button" data-pm-restore="${c.v}">回滚到此版</button>`}
          </div>
          <pre class="ms-pm2-diff">${A}</pre>
        </div>`}).join("")}</div>`}const s=t.stats??{},o=s.versions??{},n=Object.entries(o).sort(([l],[m])=>Number(m)-Number(l)).map(([l,m])=>`<div style="display:flex;justify-content:space-between;font-size:12px;padding:4px 0;border-bottom:1px solid var(--line,#e5e7eb)">
          <span>v${b(l)}</span>
          <span>预览 ${m.previewed??0} 次 · 采纳 ${m.adopted??0} 次</span>
        </div>`).join("");return`
    <div style="display:flex;gap:16px;flex-wrap:wrap;font-size:13px">
      <div>累计预览：<strong>${s.previewed??0}</strong> 次</div>
      <div>累计采纳：<strong>${s.adopted??0}</strong> 次</div>
      <div>最近使用：<strong>${b(s.last_used_at?String(s.last_used_at).replace("T"," ").slice(0,16):"尚未记录")}</strong></div>
    </div>
    ${n?`<div style="margin-top:10px">${n}</div>`:'<p class="action-hint" style="margin-top:8px">暂无分版本统计</p>'}
  `}function ee(t,a,s){return t.length?t.map(o=>{const n=a[o]??{},l=s[o]??"",m=n.label||o,r=Array.isArray(n.choices)&&n.choices.length?`<select class="input" data-pm-slot-in="${b(o)}">
              <option value="">请选择…</option>
              ${n.choices.map(c=>`<option value="${b(c)}"${c===l?" selected":""}>${b(c)}</option>`).join("")}
            </select>`:`<input class="input" type="text" data-pm-slot-in="${b(o)}" value="${b(l)}" placeholder="填写 ${b(m)}" />`;return`<div class="ms-pm2-field">
        <label>${b(m)}</label>
        ${r}
        ${n.hint?`<span class="action-hint">${b(n.hint)}</span>`:""}
      </div>`}).join(""):'<p class="action-hint">当前模板无 <code>{{变量}}</code> 槽位，可直接复制或生成预览。</p>'}function ae(t,a){if(!t.length&&!a.length)return"";const s=a.length?`<ul class="ms-pm2-critique">${a.map(n=>`<li>${b(n)}</li>`).join("")}</ul>`:"",o=t.map((n,l)=>`<div class="ms-pm2-cand">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
          <strong>${b(n.title||`候选 ${l+1}`)}</strong>
          <button class="btn btn-sm" type="button" data-pm-cp-adopt="${l}">采纳到编辑器</button>
        </div>
        <div class="ms-pm2-cand-body">${b(n.body||"")}</div>
        ${n.negative?`<div class="action-hint">负向：${b(n.negative)}</div>`:""}
      </div>`).join("");return`${s}<div class="ms-pm2-cand-list">${o}</div>`}let z=null;function ot(t,a,s="确认"){return qt({title:t,message:a,confirmText:s})}function ie(t=jt){if(typeof document>"u")return null;const a=document.getElementById("view-prompts");if(!a)return null;if(z)return z.refresh(!1),z;const s=[];for(const e of Array.from(a.children)){const i=e;i.classList.contains("amb")||i.classList.contains("ms-pm2")||(i.classList.add("ms-pm2-legacy-hidden"),s.push(i))}const o=document.createElement("div");o.className="ms-pm2",o.innerHTML=Yt,a.appendChild(o);const n=e=>o.querySelector(e);let l=[],m=[],r="",c=null,w=it(null),x=!1,S=!1,A="all",H="",f="",g="versions",y={},I=[],k="",X=!1,q="compose",tt="zh",P=[],et=[],R="",D=null,F=null,_=null,rt=!1;function J(){return{title:n("[data-pm-f-title]")?.value??"",body:n("[data-pm-f-body]")?.value??"",negative:n("[data-pm-f-neg]")?.value??"",tags:Ft(n("[data-pm-f-tags]")?.value??""),notes:n("[data-pm-f-notes]")?.value??"",size:n("[data-pm-f-size]")?.value??"",profile:n("[data-pm-f-profile]")?.value??""}}function lt(e){const i=n("[data-pm-f-title]"),d=n("[data-pm-f-body]"),p=n("[data-pm-f-neg]"),L=n("[data-pm-f-tags]"),$=n("[data-pm-f-notes]"),E=n("[data-pm-f-size]"),h=n("[data-pm-f-profile]");if(i&&(i.value=e.title),d&&(d.value=e.body),p&&(p.value=e.negative),L&&(L.value=e.tags.join(", ")),$&&($.value=e.notes),E&&(E.value=e.size),h){if(e.profile&&!Array.from(h.options).some(C=>C.value===e.profile)){const C=document.createElement("option");C.value=e.profile,C.textContent=`${e.profile}（自定义）`,h.appendChild(C)}h.value=e.profile}w={...e,tags:[...e.tags]},at()}function at(){x=Ut(J(),w);const e=n("[data-pm-dirty]");e&&(e.hidden=!x)}function kt(){const e=n("[data-pm-f-profile]");if(!e)return;const i=e.value;e.innerHTML=Zt(I,k),i&&Array.from(e.options).some(d=>d.value===i)&&(e.value=i)}function Ct(){const e=n("[data-pm-tags]");e&&(e.innerHTML=Wt(Jt(m),H))}function U(){const e=n("[data-pm-list]");e&&(e.innerHTML=Xt(l,r))}function G(){const e=c?.record??null,i=n("[data-pm-ed-heading]"),d=n("[data-pm-origin]"),p=n("[data-pm-ed-star]"),L=n("[data-pm-delete]"),$=n("[data-pm-neg-hint]"),E=n("[data-pm-meta-card]");if(i&&(i.textContent=e?`编辑：${e.title||"未命名"} (v${Et(e)?.v??1})`:"新建提示词"),d){const h=e?.source?.origin||"";d.textContent=h?zt[h]||h:"",d.hidden=!h}if(p&&(p.hidden=!e,e&&(p.textContent=e.starred?"★ 已收藏":"☆ 收藏")),L&&(L.hidden=!e),$){const h=c?.negative_policy,C=!!(h&&h.send===!1);$.textContent=C?h?.hint||"当前所选媒体档案不支持负向提示词，生成时将自动忽略。":"",$.hidden=!C}E&&(E.hidden=!e)}function dt(){const e=n("[data-pm-tab-body]"),i=c?.record??null;!e||!i||(o.querySelectorAll("[data-pm-tab]").forEach(d=>{d.classList.toggle("is-active",d.dataset.pmTab===g)}),e.innerHTML=te(i,g))}function V(){const e=n("[data-pm-f-body]")?.value??"",{html:i,missing:d}=Rt(e,y,b),p=n("[data-pm-preview]");p&&(p.innerHTML=i||'<span class="action-hint">正文为空</span>');const L=e.replace(/\{\{([^{}]+)\}\}/g,($,E)=>{const h=E.trim();return h&&(y[h]??"").trim()||$});return{missing:d,plainText:L}}function O(e=!1){const i=J(),d=c?.record??null,p=Nt(i.body),L=n("[data-pm-use-model]");if(L){const E=I.find(h=>h.id===(i.profile||k));L.textContent=E?`${E.label}${E.model?` (${E.model})`:""}`:""}const $=n("[data-pm-slots]");if($&&($.innerHTML=ee(p,d?.slots??{},y)),V(),e&&p.length){const E=p.find(h=>!(y[h]??"").trim());if(E){const h=o.querySelector(`[data-pm-slot-in="${CSS.escape(E)}"]`);h&&(h.scrollIntoView({behavior:"smooth",block:"center"}),h.focus())}}}function K(){o.querySelectorAll("[data-pm-cp-mode]").forEach(p=>{p.classList.toggle("is-active",p.dataset.pmCpMode===q)}),o.querySelectorAll("[data-pm-cp-lang]").forEach(p=>{p.classList.toggle("is-active",p.dataset.pmCpLang===tt)});const e=n("[data-pm-cp-input]");e&&(e.placeholder=q==="compose"?"描述你想要的画面创意或主题，AI 为你起草多个版本…":"输入修改意见（如：更偏胶片暖色调、减少文字元素），基于当前正文润色…");const i=n("[data-pm-cp-reroll]");i&&(i.hidden=!P.length);const d=n("[data-pm-cp-out]");d&&(d.innerHTML=ae(P,et))}function ct(e){q==="refine"&&R&&R!==e&&(P=[],et=[],R="",K())}const pt=()=>x?ot("未保存的更改","当前编辑器有未保存修改，确定放弃并切换吗？","放弃更改"):Promise.resolve(!0);function Q(){const e=n("[data-pm-mg-host]");e&&(e.hidden=!0,e.innerHTML="")}async function M(e,i=!1){if(e===r&&c){i&&O(!0);return}F?.abort(),F=new AbortController;const d=F.signal;try{const p=await t.get(e,{signal:d});if(d.aborted)return;ct(e),r=e,c=p,S=!1,y={},Q(),lt(it(p.record)),U(),G(),dt(),O(i)}catch(p){d.aborted||v(`加载提示词详情失败：${p instanceof Error?p.message:String(p)}`,"err")}}function mt(){ct(""),r="",c=null,S=!1,y={},Q(),lt(it(null)),U(),G(),O(!1),n("[data-pm-f-title]")?.focus()}async function T(e=!0){D?.abort(),D=new AbortController;const i=D.signal,d={kind:A==="image"||A==="video"?A:void 0,starred:A==="starred"?!0:void 0,tag:H||void 0,q:f||void 0};try{const p=await t.list(d,{signal:i});if(i.aborted)return;l=p,(!d.kind&&!d.starred&&!d.tag&&!d.q||!m.length)&&(m=p),Ct(),U(),!e&&l.length&&!r&&await M(l[0].id,!1)}catch(p){i.aborted||v(`加载提示词列表失败：${p instanceof Error?p.message:String(p)}`,"err")}}async function It(){let i=window.state?.settings??null;if(!i)try{i=await t.getSettings()}catch{i=null}const d=Kt(i);I=d.profiles,k=d.defaultId,kt()}async function ft(){const e=J();if(!e.title.trim()){v("请先填写标题","err"),n("[data-pm-f-title]")?.focus();return}if(!e.body.trim()){v("请先填写提示词正文","err"),n("[data-pm-f-body]")?.focus();return}const i=n("[data-pm-save]");i&&(i.disabled=!0);const d={};e.size&&(d.size=e.size),e.profile&&(d.profile=e.profile);try{const p=await t.save({id:r||void 0,message:r?"手动修改":void 0,origin:!r&&S?"ai":void 0,title:e.title.trim(),body:e.body,negative:e.negative,tags:e.tags,notes:e.notes,params:d});S=!1,v(`已保存为 v${p.version}${p.evicted?`（已自动清理 ${p.evicted} 条过旧版本）`:""}`,"ok"),r=p.id,await T(!0),await M(p.id,!1)}catch(p){v(`保存失败：${p instanceof Error?p.message:String(p)}`,"err")}finally{i&&(i.disabled=!1)}}async function Tt(){if(!r)return;const e=c?.record?.title||r;if(await ot("删除提示词",`确定永久删除「${e}」及其全部版本历史吗？`,"删除"))try{await t.remove(r),v("已删除提示词","ok"),r="",c=null,await T(!1),r||mt()}catch(i){v(`删除失败：${i instanceof Error?i.message:String(i)}`,"err")}}async function ut(e,i){try{await t.star(e,i),l=l.map(d=>d.id===e?{...d,starred:i}:d),c&&c.record.id===e&&(c={...c,record:{...c.record,starred:i}}),U(),G()}catch(d){v(`星标更新失败：${d instanceof Error?d.message:String(d)}`,"err")}}async function Ht(e){if(!(!r||X)&&(X=!0,setTimeout(()=>{X=!1},400),!!await ot("回滚版本",`确定将提示词回滚到 v${e}（会生成一个新版本）吗？`,"确认回滚")))try{const i=await t.restore(r,e);v(`已回滚并生成 v${i.version}`,"ok"),Array.isArray(i.warnings)&&i.warnings.length&&v(i.warnings.join("；"),"info"),await T(!0),await M(r,!1)}catch(i){v(`回滚失败：${i instanceof Error?i.message:String(i)}`,"err")}}async function Mt(){const{missing:e}=V();if(o.querySelectorAll("[data-pm-slot-in]").forEach(d=>d.removeAttribute("aria-invalid")),e.length>0){for(const d of e)o.querySelector(`[data-pm-slot-in="${CSS.escape(d)}"]`)?.setAttribute("aria-invalid","true");o.querySelector(`[data-pm-slot-in="${CSS.escape(e[0])}"]`)?.focus(),v(`请先填写必填槽位：${e.join("、")}`,"err");return}if(!r){v("请先保存提示词后再发起预览生成","info");return}const i=n("[data-pm-mg-host]");i&&await Pt({mgHost:i,activeId:r,slotValues:y,genBtn:n("[data-pm-gen]"),onGen:()=>{M(r,!1)},onAdopt:()=>{M(r,!1),T(!0)},onClose:Q})}async function vt(e){const i=n("[data-pm-cp-input]")?.value.trim()??"",d=J();if(q==="compose"&&!i){v("请先输入创意想法","err"),n("[data-pm-cp-input]")?.focus();return}if(q==="refine"&&!d.body.trim()){v("润色模式需要编辑器内有正文内容","err");return}const p=n("[data-pm-cp-run]"),L=n("[data-pm-cp-reroll]");p&&(p.disabled=!0),L&&(L.disabled=!0);try{const $=await _t(t,{mode:q,lang:tt,inputText:i,body:d.body,profile:d.profile,reroll:e});P=$.candidates,et=$.critique,R=q==="refine"?r:"",K(),P.length||v("AI 未返回可用候选，请调整描述重试","info")}catch($){v(`AI 助手调用失败：${$ instanceof Error?$.message:String($)}`,"err")}finally{p&&(p.disabled=!1),L&&(L.disabled=!1)}}function nt(){const e=At(window.location.hash);if(e.q&&e.q!==f){f=e.q;const i=n("[data-pm-search]");i&&(i.value=f)}return e.promptId?M(e.promptId,!0):e.pickId?M(e.pickId,!1):Promise.resolve()}async function st(e=!0){if(rt&&!e){await nt();return}await It();const i=At(window.location.hash);if(i.q){f=i.q;const d=n("[data-pm-search]");d&&(d.value=f)}await T(!!(i.promptId||i.pickId||r)),rt=!0,await nt(),!r&&l.length?await M(l[0].id,!1):r||(G(),O(!1))}const gt=e=>{const i=e.target;if(i.closest("[data-pm-new]")){pt().then(u=>{u&&mt()});return}if(i.closest("[data-pm-io]")){Qt({api:t,existingIds:new Set(l.map(u=>u.id)),onChanged:async()=>{await T(!0)}});return}const d=i.closest("[data-pm-filter]");if(d){A=d.dataset.pmFilter||"all",o.querySelectorAll("[data-pm-filter]").forEach(u=>u.classList.toggle("is-active",u.dataset.pmFilter===A)),T(!0);return}const p=i.closest("[data-pm-tag]");if(p){const u=p.dataset.pmTag||"";H=H===u?"":u,T(!0);return}const L=i.closest("[data-pm-star-id]");if(L){e.stopPropagation();const u=L.dataset.pmStarId||"",B=l.find(Z=>Z.id===u);u&&B&&ut(u,!B.starred);return}const $=i.closest("[data-pm-id]");if($){const u=$.dataset.pmId||"";u&&u!==r&&pt().then(B=>{B&&M(u,!1)});return}if(i.closest("[data-pm-ed-star]")&&c){ut(c.record.id,!c.record.starred);return}if(i.closest("[data-pm-save]")){ft();return}if(i.closest("[data-pm-delete]")){Tt();return}const E=i.closest("[data-pm-tab]");if(E){g=E.dataset.pmTab==="stats"?"stats":"versions",dt();return}const h=i.closest("[data-pm-restore]");if(h){const u=Number(h.dataset.pmRestore);Number.isFinite(u)&&u>0&&Ht(u);return}if(i.closest("[data-pm-gen]")){Mt();return}if(i.closest("[data-pm-copy]")){const{plainText:u}=V();if(!u.trim()){v("正文为空，无可复制内容","info");return}navigator.clipboard?.writeText?navigator.clipboard.writeText(u).then(()=>v("已复制渲染后的提示词","ok")).catch(()=>v("复制失败，请手动选中复制","err")):v("当前环境不支持剪贴板 API","err");return}const C=i.closest("[data-pm-cp-mode]");if(C){q=C.dataset.pmCpMode==="refine"?"refine":"compose",K();return}const $t=i.closest("[data-pm-cp-lang]");if($t){tt=$t.dataset.pmCpLang==="en"?"en":"zh",K();return}if(i.closest("[data-pm-cp-run]")){vt(!1);return}if(i.closest("[data-pm-cp-reroll]")){vt(!0);return}const xt=i.closest("[data-pm-cp-adopt]");if(xt){const u=P[Number(xt.dataset.pmCpAdopt)];if(!u)return;const B=n("[data-pm-f-title]"),Z=n("[data-pm-f-body]"),St=n("[data-pm-f-neg]");B&&u.title&&(!r||!B.value.trim())&&(B.value=u.title),Z&&u.body!==void 0&&(Z.value=u.body),St&&u.negative!==void 0&&(St.value=u.negative),r||(S=!0),at(),O(!1),v("已采纳到编辑器（尚未保存，请确认后点击保存）","ok")}},Y=e=>{const i=e.target;if(i.matches("[data-pm-search]")){f=i.value.trim(),_&&clearTimeout(_),_=setTimeout(()=>{_=null,T(!0)},200);return}if(i.matches("[data-pm-slot-in]")){const d=i.getAttribute("data-pm-slot-in")||"",p=i.value;y[d]=p,p.trim()&&i.removeAttribute("aria-invalid"),V();return}i.matches("[data-pm-f-title],[data-pm-f-body],[data-pm-f-neg],[data-pm-f-tags],[data-pm-f-notes],[data-pm-f-size],[data-pm-f-profile]")&&(at(),i.matches("[data-pm-f-body],[data-pm-f-profile]")&&O(!1))},ht=e=>{(e.metaKey||e.ctrlKey)&&(e.key==="s"||e.key==="S")&&o.contains(e.target)&&(e.preventDefault(),ft())},bt=()=>{if(/[?&]legacy_prompts=(1|true)\b/i.test(window.location.hash)){N.destroy();return}a.hidden||nt()},yt=e=>{if(/[?&]legacy_prompts=(1|true)\b/i.test(window.location.hash)){N.destroy();return}e.detail?.view==="prompts"&&st(!1)},wt=()=>{T(!0)};o.addEventListener("click",gt),o.addEventListener("input",Y),o.addEventListener("change",Y),o.addEventListener("keydown",ht),window.addEventListener("hashchange",bt),window.addEventListener("ms:view-enter",yt),window.addEventListener("ms:prompts-changed",wt);const N={refresh:st,destroy(){D?.abort(),F?.abort(),_&&clearTimeout(_),Q(),document.querySelector(".ms-pm2-io-overlay")?.remove(),o.removeEventListener("click",gt),o.removeEventListener("input",Y),o.removeEventListener("change",Y),o.removeEventListener("keydown",ht),window.removeEventListener("hashchange",bt),window.removeEventListener("ms:view-enter",yt),window.removeEventListener("ms:prompts-changed",wt),o.remove();for(const e of s)e.classList.remove("ms-pm2-legacy-hidden");z===N&&(z=null)}};return z=N,st(!0),N}export{ie as default,ie as mountPromptsView};
