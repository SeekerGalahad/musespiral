import{p as V,g as K,e as c,s as k}from"../app.js";const et={list(s){return K("/api/plugins",s)},refresh(){return V("/api/plugins/refresh",{confirm:!0})},checkDeps(s,e){return K(`/api/plugins/${encodeURIComponent(s)}/check`,e)},createPipeline(s){return V("/api/pipelines",{...s,confirm:!0})}},P={"fs:read":"读输入文件（workspace 与 inputs 路径）","fs:write:tmp":"写临时目录","fs:write:output":"写产物目录","net:none":"零外联","net:http":"允许 HTTP 出网（安装时需明确批准）","exec:subprocess":"可启动子进程（安装时需明确批准）"},H={source:"输入",process:"处理",sink:"输出"};function _(s){return(s?.name?.zh||s?.id||"").trim()}function N(s){return(s?.description?.zh||"").trim()}function st(s){let e=N(s).replace(/\r/g,"");return e=e.split(/[\n。；;]/)[0]||e,e=e.replace(/`[^`]*`/g,"").replace(/\[[^\]]*\]\([^)]*\)/g,""),e=e.replace(/[（(][^）)]*(task=|JSON|dep|node_id|v1\s*契约)[^）)]*[）)]/gi,""),e=e.replace(/\b(MISSING_DEP|JSON\s+anchors?|frontmatter|artifacts?|config\.[a-z_.]+)\b/gi,""),e=e.replace(/\s{2,}/g," ").replace(/^[，,、\s]+|[，,、\s]+$/g,"").trim(),e.length>52&&(e=`${e.slice(0,52).replace(/[，,、\s]\S*$/,"")}…`),e||"见详情"}function G(s){const e=Object.values(s?.inputs??{}).map(n=>n.type),l=Object.values(s?.outputs??{}).map(n=>n.type);return`${e.join("+")||"—"} → ${l.join("+")||"—"}`}function nt(s){const e=[];for(const[l,n]of Object.entries(s?.inputs??{}))e.push({dir:"in",name:l,type:n?.type||"",note:n?.required===!1?"输入 · 可选":"输入 · 必需"});for(const[l,n]of Object.entries(s?.outputs??{}))e.push({dir:"out",name:l,type:n?.type||"",note:"输出"});return e}function it(s,e){return e(s).split(`
`).map(l=>{const n=l.match(/^(\s*)&quot;([^&]+)&quot;:(\s)(.*)$/);if(!n)return l;const i=n[4],r=i.match(/^(&quot;.*&quot;)(,?)$/);return`${n[1]}<span class="ms-pg2-k">&quot;${n[2]}&quot;</span>:${n[3]}`+(r?`<span class="ms-pg2-s">${r[1]}</span>${r[2]}`:i)}).join(`
`)}function at(s,e){return typeof s=="string"&&typeof e=="string"&&s===e}function F(s){const e=[],l=s.length;if(!l)return e.push("流水线至少需要一个节点"),e;const n=new Set;for(let i=0;i<l;i+=1){const r=String(s[i]?.id??"").trim();r?n.has(r)?e.push(`节点 id 重复: ${r}（workspace 按 node_id 存取，重复会互相覆盖）`):n.add(r):e.push(`节点[${i}] 缺少非空 id`)}for(let i=0;i<l;i+=1){const r=s[i]?.plugin;if(!r)continue;const u=s[i].id&&s[i].id!==r.id?`${s[i].id}（${r.id}）`:s[i].id||`#${i}`;if(r.kind==="source"&&i!==0&&e.push(`节点[${i}] ${u} 是 source，只能位于流水线开头`),r.kind==="sink"&&i!==l-1&&e.push(`节点[${i}] ${u} 是 sink，只能位于流水线结尾`),i===0)continue;const v=[];for(let y=0;y<i;y+=1){const b=s[y]?.plugin;if(b?.outputs)for(const m of Object.values(b.outputs))m?.type&&v.push(m.type)}for(const[y,b]of Object.entries(r.inputs??{})){if(b?.required===!1)continue;v.some(I=>at(I,b?.type))||e.push(`节点[${i}] ${u} 必需输入端口 ${y}（type=${b?.type??""}）未被任何更早节点的输出供给`)}}return e}function W(s,e){let l=null,n=null;const i=[];for(const u of s){const v=e[u];v&&(v.kind==="source"?l=v:v.kind==="sink"?n=v:i.push(v))}const r=[];l&&r.push({id:l.id,plugin:l});for(const u of i)r.push({id:u.id,plugin:u});return n&&r.push({id:n.id,plugin:n}),r}function ot(s,e=Date.now()){return String(s||"").toLowerCase().replace(/[^a-z0-9_-]+/g,"-").replace(/^-+|-+$/g,"")||`pl-${e.toString(36)}`}function rt(s){const e=String(s||"").replace(/^#/,""),l=e.indexOf("?");if(l<0)return{mode:"list",detailId:"",seed:"",legacy:!1};const n=new URLSearchParams(e.slice(l+1)),i=n.get("legacy_plugins")||"",r=i==="1"||i.toLowerCase()==="true";if(n.has("new"))return{mode:"build",detailId:"",seed:n.get("seed")||"",legacy:r};const u=n.get("d")||"";return u?{mode:"detail",detailId:u,seed:"",legacy:r}:{mode:"list",detailId:"",seed:"",legacy:r}}let S=null;function dt(s=et){if(typeof document>"u")return null;const e=document.getElementById("view-plugins");if(!e)return null;if(S)return S.refresh(!1),S;const l=[];for(const a of Array.from(e.children)){const t=a;t.classList.contains("amb")||t.classList.contains("ms-pg2")||(t.classList.add("ms-pg2-legacy-hidden"),l.push(t))}const n=document.createElement("div");n.className="ms-pg2",e.appendChild(n);let i=[],r=[],u={},v="",y="",b={},m=[],I=!1,O=null;async function A(a=!1){if(I&&!a)return;O?.abort(),O=new AbortController;const t=O.signal;try{const d=await s.list({signal:t});if(t.aborted)return;i=Array.isArray(d?.plugins)?d.plugins:[],r=Array.isArray(d?.skipped)?d.skipped:[],u={};for(const f of i)f?.manifest?.id&&(u[f.manifest.id]=f.manifest);v="",I=!0}catch(d){if(t.aborted)return;i=[],r=[],u={},v=d instanceof Error?d.message:String(d),k(`加载插件清单失败：${v}`,"err")}}function q(){const a={all:i.length};for(const p of i){const o=p.manifest.kind;a[o]=(a[o]??0)+1}const t=["all","source","process","sink"].map(p=>{const o=p==="all"?"":p;return`<button class="chip${y===o?" is-active":""}" type="button" data-pg-kind="${o}">${p==="all"?"全部":H[p]} <span class="chip-count">${a[p]??0}</span></button>`}).join(""),d=i.filter(p=>!y||p.manifest.kind===y),f=`已装 ${i.length} 个${r.length?` · 跳过 ${r.length} 个（未过契约门）`:" · 全部过契约门"}`,$=d.map(p=>{const o=p.manifest,w=H[o.kind]||o.kind,x=p.source==="user"?"用户装":"内置";return`<article class="ms-pg2-card" data-pg-open="${c(o.id)}" tabindex="0" role="button">
          <div class="ms-pg2-card-top">
            <div>
              <span class="ms-pg2-name">${c(_(o))}</span>
              <span class="ms-pg2-vendor">${c(o.id)} · v${c(o.version||"0.0.0")} · ${x}</span>
            </div>
            <span class="badge ${o.uses_ai?"running":"pass"}">${o.uses_ai?"AI":"就绪"}</span>
          </div>
          <p class="ms-pg2-desc" title="${c(N(o))}">${c(st(o))}</p>
          <div class="ms-pg2-foot">
            <span class="badge queued">${c(w)}</span>
            <span class="ms-pg2-io">${c(G(o))}</span>
          </div>
        </article>`}).join("");let g="";if(i.length)d.length||(g='<p class="action-hint">当前分类下暂无插件。</p>');else{const p=v?`插件清单加载失败：${v}（服务异常或端点不可达）`:r.length?`有 ${r.length} 个目录未过契约门：${r.map(o=>`${String(o.dir||"").split("/").pop()||"（目录）"}——${o.reason||""}`).join("；")}`:"把插件目录放进插件区（manifest.json 六必需键齐全）后点「重扫」；详情页由 manifest 自动生成。";g=`<div class="empty">
        <div class="empty-title">暂无可用插件</div>
        <div class="empty-text">${c(p)}</div>
        <div style="display:flex;gap:8px;justify-content:center;margin-top:8px">
          <button class="btn" type="button" data-pg-rescan>重扫目录</button>
          <button class="btn btn-primary" type="button" data-pg-new>新建流水线</button>
        </div>
      </div>`}n.innerHTML=`
      <div class="ms-pg2-head">
        <div>
          <h1 class="ms-pg2-title">插件中心</h1>
          <p class="ms-pg2-sub">${c(f)}</p>
        </div>
        <div style="display:flex;gap:8px;align-items:center">
          <a class="btn" href="#plugin-run">流水线列表</a>
          <button class="btn" type="button" data-pg-rescan>重扫</button>
          <button class="btn btn-primary" type="button" data-pg-new>+ 新建流水线</button>
        </div>
      </div>
      <div class="chips">${t}</div>
      ${d.length?`<div class="ms-pg2-grid">${$}</div>`:g}
    `}function D(a){const t=u[a];if(!t){q();return}const d=H[t.kind]||t.kind,f=nt(t),$=f.length?f.map(h=>`<tr><td><code>${c(h.name)}</code></td><td><code>${c(h.type)}</code></td><td>${c(h.note)}</td></tr>`).join(""):'<tr><td colspan="3" class="action-hint">无端口声明</td></tr>',g=Array.isArray(t.permissions)?t.permissions:[],p=g.length?g.map(h=>`<div class="ms-pg2-cap">${P[h]?"✓":"⚠"} <code>${c(h)}</code>${P[h]?`（${c(P[h])}）`:""}</div>`).join(""):'<p class="action-hint">无权限声明</p>',w=b[a]?.deps??null,x=Array.isArray(t.requires)?t.requires:[],C=x.length?x.map(h=>{const E=w?.find(U=>h===U.cmd||h.startsWith(U.cmd)),[Z,tt]=w?E?.found?["pass",E.path||"已就绪"]:["fail","未找到"]:["queued","待检查"];return`<div class="ms-pg2-srow"><span><code>${c(h)}</code></span><span class="badge ${Z}">${c(tt)}</span></div>`}).join(""):'<p class="action-hint">无外部依赖声明</p>';n.innerHTML=`
      <div class="ms-pg2-head">
        <div>
          <h1 class="ms-pg2-title">${c(_(t))}</h1>
          <p class="ms-pg2-sub">${c(t.id)} · v${c(t.version||"0.0.0")} · ${c(d)}${t.uses_ai?" · AI":""}</p>
        </div>
        <div style="display:flex;gap:8px">
          <button class="btn" type="button" data-pg-back>← 返回清单</button>
          <button class="btn btn-primary" type="button" data-pg-to-build="${c(t.id)}">▶ 用它建流水线</button>
        </div>
      </div>

      <div class="ms-pg2-detail">
        <div style="display:flex;flex-direction:column;gap:14px">
          <div class="ms-pg2-panel">
            <p style="margin:0;font-size:14px;line-height:1.6">${c(N(t)||"（manifest 未带描述）")}</p>
          </div>
          <div class="ms-pg2-panel">
            <h3 style="margin:0;font-size:14px">输入 / 输出契约</h3>
            <table class="ms-pg2-table">
              <thead><tr><th>名称</th><th>类型</th><th>说明</th></tr></thead>
              <tbody>${$}</tbody>
            </table>
          </div>
          <div class="ms-pg2-panel">
            <h3 style="margin:0;font-size:14px">manifest.json</h3>
            <pre class="ms-pg2-manifest">${it(JSON.stringify(t,null,2),c)}</pre>
          </div>
        </div>

        <aside style="display:flex;flex-direction:column;gap:12px">
          <div class="ms-pg2-panel">
            <div class="ms-pg2-srow"><span>版本</span><span>${c(t.version||"—")}</span></div>
            <div class="ms-pg2-srow"><span>类型</span><span>${c(d)}</span></div>
            <div class="ms-pg2-srow"><span>运行时</span><span>${c(t.runtime?.type||"—")}</span></div>
            <div class="ms-pg2-srow"><span>入口</span><code>${c(t.runtime?.entry||"—")}</code></div>
            ${t.runtime?.timeout_s?`<div class="ms-pg2-srow"><span>超时</span><span>${c(String(t.runtime.timeout_s))}s</span></div>`:""}
          </div>
          <div class="ms-pg2-panel">
            <h3 style="margin:0;font-size:13px">权限声明</h3>
            ${p}
          </div>
          <div class="ms-pg2-panel">
            <h3 style="margin:0;font-size:13px">依赖检查</h3>
            ${C}
            <button class="btn btn-sm" type="button" data-pg-check="${c(t.id)}">重查依赖</button>
          </div>
        </aside>
      </div>
    `}function B(){const a=W(m,u),t=F(a),d=n.querySelector("[data-pg-build-name]")?.value??"",f=[["source","1","选输入"],["process","2","选处理（可多选，按点击顺序串联）"],["sink","3","选输出"]].map(([g,p,o])=>{const w=i.filter(C=>C.manifest.kind===g),x=w.length?w.map(C=>{const h=C.manifest,E=m.includes(h.id);return`<button class="ms-pg2-pick${E?" is-on":""}" type="button" data-pg-pick="${c(h.id)}">
                  <div>
                    <div class="ms-pg2-name">${c(_(h))}</div>
                    <div class="ms-pg2-io">${c(G(h))}</div>
                  </div>
                  <span>${E?"✓":"+"}</span>
                </button>`}).join(""):'<p class="action-hint">暂无此类插件</p>';return`<div class="ms-pg2-panel">
          <div style="display:flex;align-items:center;gap:8px">
            <span class="badge">${p}</span>
            <strong>${o}</strong>
            <span class="action-hint">kind=${g}</span>
          </div>
          <div class="ms-pg2-picks">${x}</div>
        </div>`}).join(""),$=t.length?`契约未满足：${t.join("；")} —— 修正后再保存（保存按钮已锁定）。`:"契约校验通过：各节点必需输入端口均已由更早节点的输出供给。";n.innerHTML=`
      <div class="ms-pg2-head">
        <div>
          <h1 class="ms-pg2-title">新建流水线</h1>
          <p class="ms-pg2-sub">按顺序挑节点：一个输入 → 若干处理 → 一个输出；保存前做静态契约校验</p>
        </div>
        <button class="btn" type="button" data-pg-back>← 返回清单</button>
      </div>
      <div class="ms-pg2-steps">${f}</div>
      <div class="ms-pg2-compat${t.length?" is-err":""}">${c($)}</div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
        <input class="input" style="flex:1;min-width:220px" placeholder="流水线名称（缺省自动生成 id）" value="${c(d)}" data-pg-build-name />
        <button class="btn" type="button" data-pg-back>取消</button>
        <button class="btn btn-primary" type="button" data-pg-save ${t.length?"disabled":""}>保存并打开流水线</button>
      </div>
    `}async function L(a=!1){await A(a);const t=rt(window.location.hash);if(t.mode==="build"){t.seed&&u[t.seed]&&!m.includes(t.seed)?m=[t.seed]:!t.seed&&!m.length&&(m=[]),B();return}if(t.mode==="detail"&&t.detailId){D(t.detailId);return}q()}async function Q(){try{await s.refresh()}catch(a){k(`重扫端点异常，改用清单直读：${a instanceof Error?a.message:String(a)}`,"info")}await A(!0),q(),k(`已重扫插件目录：已装 ${i.length} 个${r.length?` · 跳过 ${r.length} 个`:""}`,r.length?"info":"ok")}async function X(a){try{b[a]=await s.checkDeps(a)}catch(t){b[a]={deps:[],err:t instanceof Error?t.message:String(t)},k(`依赖检查失败：${b[a].err}`,"info")}D(a)}async function Y(){const a=W(m,u),t=F(a);if(t.length){k(`契约校验未过：${t[0]}`,"err");return}const d=n.querySelector("[data-pg-build-name]")?.value.trim()??"",f=ot(d),$=n.querySelector("[data-pg-save]");$&&($.disabled=!0);try{await s.createPipeline({id:f,name:d||f,nodes:a.map(g=>({id:g.id,plugin:g.id}))}),k(`流水线已保存：${f}`,"ok"),m=[],window.location.hash=`#plugin-pipeline?id=${encodeURIComponent(f)}`}catch(g){k(`保存失败：${g instanceof Error?g.message:String(g)}`,"err"),$&&($.disabled=!1)}}const R=a=>{const t=a.target,d=t.closest("[data-pg-kind]");if(d){y=d.dataset.pgKind||"",q();return}const f=t.closest("[data-pg-open]");if(f){const o=f.dataset.pgOpen||"";o&&(window.location.hash=`#plugins?d=${encodeURIComponent(o)}`);return}if(t.closest("[data-pg-rescan]")){Q();return}if(t.closest("[data-pg-new]")){m=[],window.location.hash="#plugins?new=1";return}if(t.closest("[data-pg-back]")){window.location.hash="#plugins";return}const $=t.closest("[data-pg-check]");if($){const o=$.dataset.pgCheck||"";o&&X(o);return}const g=t.closest("[data-pg-to-build]");if(g){const o=g.dataset.pgToBuild||"";m=o?[o]:[],window.location.hash=`#plugins?new=1&seed=${encodeURIComponent(o)}`;return}const p=t.closest("[data-pg-pick]");if(p){const o=p.dataset.pgPick||"";if(!o)return;const w=m.indexOf(o);w>=0?m.splice(w,1):m.push(o),B();return}t.closest("[data-pg-save]")&&Y()},z=a=>{if(a.isComposing||a.keyCode===229||a.key!=="Enter"&&a.key!==" ")return;const t=a.target?.closest?.("[data-pg-open]");if(t){a.preventDefault();const d=t.dataset.pgOpen||"";d&&(window.location.hash=`#plugins?d=${encodeURIComponent(d)}`)}},T=()=>{if(/[?&]legacy_plugins=(1|true)\b/i.test(window.location.hash)){j.destroy();return}e.hidden||L(!1)},M=a=>{if(/[?&]legacy_plugins=(1|true)\b/i.test(window.location.hash)){j.destroy();return}a.detail?.view==="plugins"&&L(!1)},J=()=>{L(!0)};n.addEventListener("click",R),n.addEventListener("keydown",z),window.addEventListener("hashchange",T),window.addEventListener("ms:view-enter",M),window.addEventListener("ms:plugins-changed",J);const j={refresh:L,destroy(){O?.abort(),n.removeEventListener("click",R),n.removeEventListener("keydown",z),window.removeEventListener("hashchange",T),window.removeEventListener("ms:view-enter",M),window.removeEventListener("ms:plugins-changed",J),n.remove();for(const a of l)a.classList.remove("ms-pg2-legacy-hidden");S===j&&(S=null)}};return S=j,L(!0),j}export{dt as default,dt as mountPluginsView};
