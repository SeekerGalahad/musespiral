import{g as R,p as _,s as y,A as Yt,e as c,o as te}from"../app.js";import{f as N}from"./error_map-CaclKNjw.js";const ee={async listArticles(t="",e){const s=t?`?root=${encodeURIComponent(t)}`:"",a=await R(`/api/articles${s}`,e);return Array.isArray(a.articles)?a.articles:[]},getArticleDetail(t,e){return R(`/api/article?path=${encodeURIComponent(t)}`,e)},async getArticleBody(t,e){const s=await R(`/api/article/body?path=${encodeURIComponent(t)}`,e);return String(s.content??"")},fetchUrl(t){return _("/api/action/fetch",{url:t,confirm:!0})},saveMarkdown(t,e,s=!1){return _("/api/article/import_local",{filename:t,content:e,overwrite:s,confirm:!0})},async getPlan(t){const e=await R("/api/plan",t);return{text:String(e.text??"")}},feedbackToMaterial(t){return _("/api/materials/from-article",{...t,confirm:!0})},batchCheck(t){return _("/api/action/batch_check",{confirm:!0,paths:t})},batchPack(t,e){return Array.isArray(e)?_("/api/action/batch_pack",{confirm:!0,paths:t,platforms:e}):_("/api/action/batch_pack",{confirm:!0,paths:t,platform:e})},getPodcastStatus(t,e){return R(`/api/podcast/status?article=${encodeURIComponent(t)}`,e)},renderPodcast(t){return _("/api/action/podcast_render",{...t,confirm:!0})},exportInteractiveEssay(t){return _("/api/action/pack",{path:t,platform:"interactive_essay",confirm:!0})},getJob(t){return R(`/api/jobs/${encodeURIComponent(t)}`)}};async function X(t,e,s=900){for(let a=0;a<s;a+=1){const i=await t.getJob(e);if(i.status==="done"||i.status==="failed")return i;await new Promise(r=>setTimeout(r,800))}throw new Error("等待任务超时")}function se(t){return new Promise((e,s)=>{const a=new FileReader;a.onload=()=>e(String(a.result||"")),a.onerror=()=>s(a.error||new Error("读取文件失败")),a.readAsText(t)})}async function ae(t,e,s){const a=await t.fetchUrl(e);y("已入队抓取（进度见右上任务中心）","ok");const i=await X(t,a.job_id);if(i.status==="failed"){y(`抓取失败：${i.error||"未知错误"}`,"err");return}y("文章抓取完成","ok"),await s()}async function ne(t,e,s){const a=Array.from(e).filter(r=>/\.(md|markdown)$/i.test(r.name));if(!a.length){y("请拖入 .md 或 .markdown 文件","info");return}let i=0;for(const r of a){let p="";try{p=await se(r);const l=await t.saveMarkdown(r.name,p,!1);i+=1,y(`已导入文章：${l.article||r.name}`,"ok")}catch(l){if(l instanceof Yt&&l.status===409){y(`文章「${r.name}」已存在，可选择覆盖或重命名后重试`,"err");const m=window.__ms;if(m?.askConfirm?await m.askConfirm({title:"同名文章冲突",message:`文章「${r.name}」已存在，是否覆盖？（旧版会自动备份至 .md.bak）`,confirmText:"覆盖"}):typeof window<"u"&&window.confirm(`文章「${r.name}」已存在，是否覆盖？`))try{const f=await t.saveMarkdown(r.name,p,!0);i+=1,y(`已覆盖文章：${f.article||r.name}`,"ok");continue}catch(f){y(`覆盖 ${r.name} 失败：${N(f)}`,"err");continue}y(`已跳过同名文章：${r.name}`,"info")}else y(`导入 ${r.name} 失败：${N(l)}`,"err")}}i>0&&await s()}function Rt(t){if(!t.length)return'<p class="ms-pub2-modal-subhint">暂无可编辑脚本，请先点击「① 生成脚本」。</p>';const e=t.map((s,a)=>{const i=s.speaker==="guest"?"guest":"host",r=Number.isFinite(Number(s.pause_ms))?Number(s.pause_ms):350;return`<div class="ms-pod-turn" data-pod-idx="${a}" style="display:flex;gap:8px;align-items:flex-start;margin-bottom:8px">
        <select class="input" data-pod-speaker style="width:86px;flex-shrink:0;padding:4px 6px;font-size:12px" aria-label="角色">
          <option value="host"${i==="host"?" selected":""}>主讲</option>
          <option value="guest"${i==="guest"?" selected":""}>追问</option>
        </select>
        <textarea class="input" data-pod-text rows="2" style="flex:1;font-size:12px;line-height:1.5;resize:vertical">${c(s.text||"")}</textarea>
        <input class="input" data-pod-pause type="number" min="100" max="3000" step="50" value="${r}" title="轮次后停顿（毫秒）" style="width:68px;flex-shrink:0;padding:4px 6px;font-size:12px">
        <button class="btn btn-ghost btn-sm" type="button" data-pod-del title="删除该轮">✕</button>
      </div>`}).join("");return`<div class="ms-pod-editor" data-pod-editor>
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
      <span class="ms-pub2-modal-subhint">共 <b>${t.length}</b> 轮对谈（可直接改字、切角色、调停顿后合成音频）</span>
      <button class="btn btn-sm" type="button" data-pod-add>+ 新增一轮</button>
    </div>
    <div class="ms-pod-turns" data-pod-turns style="max-height:240px;overflow-y:auto;padding-right:4px">${e}</div>
  </div>`}function Nt(t){const e=Array.from(t.querySelectorAll(".ms-pod-turn")),s=[];for(const a of e){const i=a.querySelector("[data-pod-speaker]")?.value==="guest"?"guest":"host",r=a.querySelector("[data-pod-text]")?.value.trim()||"",p=Number(a.querySelector("[data-pod-pause]")?.value||350),l=Math.max(100,Math.min(3e3,Number.isFinite(p)?Math.round(p):350));r&&s.push({speaker:i,text:r,pause_ms:l})}return s}function re(t,e){t.addEventListener("click",s=>{const a=s.target,i=a.closest("[data-pod-del]");if(i){i.closest(".ms-pod-turn")?.remove();return}if(a.closest("[data-pod-add]")){const p=t.querySelector("[data-pod-turns]");if(!p)return;const m=Nt(t).length%2===0?"host":"guest",u=document.createElement("div");u.innerHTML=Rt([{speaker:m,text:"",pause_ms:350}]);const f=u.querySelector(".ms-pod-turn");f&&(p.appendChild(f),f.querySelector("[data-pod-text]")?.focus())}})}const gt={draft:"草稿",pending:"待审",reviewed:"已审",published:"已发布",archived:"已归档"},G=[{code:"xhs",label:"小红书"},{code:"zhihu",label:"知乎"},{code:"douyin",label:"抖音"},{code:"channels",label:"视频号"},{code:"juejin",label:"掘金"},{code:"bilibili",label:"B 站"},{code:"interactive_essay",label:"交互长文 HTML"}];function wt(t){const e=t.checks??{},s=t.flags??{},a=String(t.status||"draft");return s.published?"published":a==="reviewed"?"reviewed":a==="draft"&&(e.fail??0)===0&&(e.warn??0)===0?"pending":a==="archived"?"archived":"draft"}function jt(t){const e=t.checks??{},s=t.flags??{};return String(t.status||"draft")==="draft"&&!s.published&&(e.fail??0)===0&&(e.warn??0)===0}function ie(t){let e=0,s=0,a=0,i=0,r=0;for(const p of t){const l=p.checks??{},m=p.flags??{},u=String(p.status||"draft");u==="draft"&&!m.published&&(e+=1),jt(p)&&(s+=1),u==="reviewed"&&!m.published&&(a+=1),(m.published||u==="published")&&(i+=1),(l.fail??0)>0&&(r+=1)}return{all:t.length,draft:e,pending:s,reviewed:a,published:i,fail:r}}function oe(t,e){return e==="all"?[...t]:t.filter(s=>{const a=s.checks??{},i=s.flags??{},r=String(s.status||"draft");return e==="draft"?r==="draft"&&!i.published:e==="pending"?jt(s):e==="reviewed"?r==="reviewed"&&!i.published:e==="published"?!!i.published||r==="published":e==="fail"?(a.fail??0)>0:!0})}function le(t,e,s="",a="default"){const i=oe(t,e),r=s.trim().toLowerCase(),p=r?i.filter(m=>{const u=String(m.title||"").toLowerCase(),f=String(m.path||"").toLowerCase();return u.includes(r)||f.includes(r)}):i;if(a==="default")return p;const l=[...p];return a==="fail"?l.sort((m,u)=>{const f=Number(u.checks?.fail??0)-Number(m.checks?.fail??0);return f!==0?f:Number(u.checks?.warn??0)-Number(m.checks?.warn??0)}):a==="date"?l.sort((m,u)=>String(u.date||"").localeCompare(String(m.date||""))):a==="chars"&&l.sort((m,u)=>Number(u.chars??0)-Number(m.chars??0)),l}function $t(t){const e=[];typeof t.chars=="number"&&t.chars>0&&e.push(`${t.chars.toLocaleString()} 字`);const s=t.media??{},a=t.flags??{};return s.video?e.push("视频"):(s.images??0)>0&&e.push(`含图 ${s.images}`),Array.isArray(a.variants)&&a.variants.length&&e.push(`变体 ${a.variants.length}`),a.pack&&e.push("已打包"),a.review&&e.push("已评审"),e.join(" · ")||"纯文本草稿"}function ce(t,e=720){const s=String(t||"").replace(/\r/g,"").replace(/^<!--b:[A-Za-z0-9_-]+-->[ \t]*$/gm,"").replace(/:::video\{[^}]*\}[\s\S]*?:::/g,"[视频片段]").replace(/!\[([^\]]*)\]\([^)]+\)/g,(a,i)=>i?`[图：${i}]`:"[插图]").replace(/\n{3,}/g,`

`).trim();return s.length<=e?s:`${s.slice(0,e).trimEnd()}…`}function de(t,e,s,a){if(e<=0)return-1;const i=Math.max(1,a);return t<0||t>=e?s==="ArrowUp"||s==="k"||s==="ArrowLeft"?e-1:0:s==="j"||s==="ArrowRight"?(t+1)%e:s==="k"||s==="ArrowLeft"?(t-1+e)%e:s==="ArrowDown"?Math.min(e-1,t+i):s==="ArrowUp"?Math.max(0,t-i):t}function ht(t,e){return e<=0?"":`←${Math.min(100,Math.round(t/e*100))}%`}function ue(t){const e=Number(t?.fail??0),s=Number(t?.warn??0);return e>0?{level:"blocked",label:"未就绪",title:`存在 ${e} 项检查失败，请先修复再发布`}:s>0?{level:"warn",label:"待复核",title:`存在 ${s} 项检查警告，建议进入同屏审改复核`}:{level:"ready",label:"就绪",title:"检查全部通过，可直接发布或打包"}}function pe(t){return String(t||"").replace(/\.md$/i,"").split("/").pop()||""}function yt(t,e){const s=`#article?path=${encodeURIComponent(t)}`;return e?`${s}&tab=${encodeURIComponent(e)}`:s}function Q(t){return yt(t,"editorial")}function ot(t){return`#design?article=${encodeURIComponent(t)}`}function be(t,e){const s=String(e||"").trim();if(!s)return"";if(s.startsWith("/asset?"))return s;const a=t.lastIndexOf("/"),i=a>=0?t.slice(0,a+1):"",r=s.replace(/^\.\//,"");return`/asset?path=${encodeURIComponent(i+r)}`}const fe=["all","draft","pending","reviewed","published","fail"],me=["default","fail","date","chars"];function vt(t){const e=String(t||"").replace(/^#/,""),s=e.indexOf("?"),a=new URLSearchParams(s>=0?e.slice(s+1):""),i=a.get("filter")||"all",r=a.get("view")||"grid",p=a.get("sort")||"default",l=a.get("q")||"";return{filter:fe.includes(i)?i:"all",view:r==="list"?"list":"grid",query:l,sort:me.includes(p)?p:"default"}}function he(t,e,s="",a="default"){const i=new URLSearchParams;t!=="all"&&i.set("filter",t),e!=="grid"&&i.set("view",e),s.trim()&&i.set("q",s.trim()),a!=="default"&&i.set("sort",a);const r=i.toString();return r?`#publish?${r}`:"#publish"}function K(t,e,s){const a=document.createElement("div");a.className="ms-pub2-modal-ov",a.setAttribute("role","dialog"),a.setAttribute("aria-modal","true"),a.innerHTML=`<div class="ms-pub2-modal">
    <div class="ms-pub2-modal-head">
      <h3 class="ms-pub2-modal-title">${c(t)}</h3>
      <button class="btn btn-ghost btn-sm" type="button" data-pub-close aria-label="关闭">✕</button>
    </div>
    <div class="ms-pub2-modal-body">${e}</div>
    <div class="ms-pub2-modal-foot">${s}</div>
  </div>`;const i=p=>{p.key==="Escape"&&(p.stopPropagation(),r())},r=()=>{document.removeEventListener("keydown",i),window.removeEventListener("hashchange",r),a.remove()};return a.addEventListener("click",p=>{(p.target===a||p.target.closest("[data-pub-close]"))&&r()}),document.addEventListener("keydown",i),window.addEventListener("hashchange",r),document.body.appendChild(a),{overlay:a,close:r}}function ve(t){const e=t.split(`
`).map(r=>r.trim()).filter(Boolean),s=e.filter(r=>/^\d{2}-\d{2}\s+/.test(r));if(!s.length)return`<pre class="ms-pub2-plan-pre">${c(t||"暂无排期记录。")}</pre>`;const a=e.filter(r=>!/^\d{2}-\d{2}\s+/.test(r));return`<div class="ms-pub2-plan-grid">${s.map(r=>{const p=r.match(/^(\d{2}-\d{2}\s+\S+)\s*·\s*(.+)$/);if(!p)return`<div class="ms-pub2-plan-day"><span>${c(r)}</span></div>`;const l=/空窗|^—$/.test(p[2]);return`<div class="ms-pub2-plan-day">
        <span class="ms-pub2-plan-d">${c(p[1])}</span>
        <span class="ms-pub2-plan-desc${l?" is-gap":""}">${c(p[2])}</span>
      </div>`}).join("")}</div>${a.length?`<p class="ms-pub2-plan-summary">${c(a.join(" · "))}</p>`:""}`}async function ye(t){const{overlay:e}=K("排期周历（计划 / 已交付 / 已发布）",'<div data-plan-body><pre class="ms-pub2-plan-pre">加载排期中…</pre></div>','<button class="btn btn-primary" type="button" data-pub-close>关闭</button>'),s=e.querySelector("[data-plan-body]");try{const a=await t.getPlan();s&&(s.innerHTML=ve(a.text.trim()))}catch(a){s&&(s.innerHTML=`<pre class="ms-pub2-plan-pre">${c(`加载排期失败：${a instanceof Error?a.message:String(a)}`)}</pre>`)}}function ge(t){const e=`
    <p class="ms-pub2-modal-hint">输入微信公众号文章链接，抓取后自动保存为可编辑 Markdown 草稿。</p>
    <input class="input ms-pub2-modal-input" type="url" data-pub-fetch-url placeholder="mp.weixin.qq.com/s/…" aria-label="微信文章链接">
    <p class="ms-pub2-modal-subhint">微信有频控；批量导入建议浏览器另存 HTML 走 CLI --html。</p>
    <p class="ms-pub2-modal-err" data-fetch-err></p>
  `,s=`
    <button class="btn" type="button" data-pub-close>取消</button>
    <button class="btn btn-primary" type="button" data-pub-fetch-btn>开始抓取</button>
  `,{overlay:a,close:i}=K("从微信 URL 抓取文章",e,s),r=a.querySelector("[data-pub-fetch-url]"),p=a.querySelector("[data-pub-fetch-btn]"),l=a.querySelector("[data-fetch-err]");r?.focus();const m=async()=>{const u=r?.value.trim()||"";if(!u){l&&(l.textContent="请输入微信文章链接"),r?.focus();return}l&&(l.textContent=""),p&&(p.disabled=!0);try{i(),await t(u)}catch(f){y(`抓取失败：${N(f)}`,"err")}};p?.addEventListener("click",()=>{m()}),r?.addEventListener("keydown",u=>{u.key==="Enter"&&!u.isComposing&&(u.preventDefault(),m())})}function we(t,e,s,a){const i=pe(e),r=`
    <p class="ms-pub2-modal-hint">将「${c(s||i)}」反哺沉淀进素材库，后续可在创作工坊直接复用。</p>
    <div class="ms-pub2-mode-list">
      <label class="ms-pub2-mode-opt">
        <input type="radio" name="ms-pub2-fb-mode" value="full" checked>
        <div><strong>全文入库</strong><span>保留完整正文与标题，适合作为长文参考底稿</span></div>
      </label>
      <label class="ms-pub2-mode-opt">
        <input type="radio" name="ms-pub2-fb-mode" value="excerpt">
        <div><strong>按行摘录</strong><span>只截取指定起止行号片段进入素材库</span></div>
      </label>
      <label class="ms-pub2-mode-opt">
        <input type="radio" name="ms-pub2-fb-mode" value="distill">
        <div><strong>AI 提炼金句</strong><span>自动抽取核心观点与可复用论据</span></div>
      </label>
    </div>
    <div class="ms-pub2-line-range" data-fb-range hidden>
      <label class="field"><span>起始行</span><input class="input" type="number" min="1" value="1" data-fb-start></label>
      <label class="field"><span>结束行</span><input class="input" type="number" min="1" value="40" data-fb-end></label>
    </div>
    <p class="ms-pub2-modal-err" data-fb-err></p>
  `,p=`
    <button class="btn" type="button" data-pub-close>取消</button>
    <button class="btn btn-primary" type="button" data-fb-submit>沉淀到素材库</button>
  `,{overlay:l,close:m}=K("反哺到素材库",r,p),u=l.querySelector("[data-fb-range]"),f=l.querySelector("[data-fb-err]"),v=l.querySelector("[data-fb-submit]");l.addEventListener("change",g=>{const $=g.target;$.name==="ms-pub2-fb-mode"&&u&&(u.hidden=$.value!=="excerpt")}),v?.addEventListener("click",async()=>{const g=l.querySelector('input[name="ms-pub2-fb-mode"]:checked')?.value||"full",$={slug:i,mode:g};if(g==="excerpt"){const d=Number(l.querySelector("[data-fb-start]")?.value||0),w=Number(l.querySelector("[data-fb-end]")?.value||0);if(d<1||w<d){f&&(f.textContent="请填写有效的起止行号（起始行 ≥ 1 且结束行 ≥ 起始行）");return}$.start_line=d,$.end_line=w}f&&(f.textContent=""),v.disabled=!0;try{const d=await t.feedbackToMaterial($);m(),y(d.dedup?"素材库已有相同记录（幂等命中）":"已反哺入素材库",d.dedup?"info":"ok"),window.dispatchEvent(new CustomEvent("ms:materials-changed",{detail:{source:"publish-feedback"}})),R("/api/materials/facets").then(w=>{const C=document.getElementById("nav-badge-material");if(!C||!w)return;const T=typeof w.triage_unread=="number"?w.triage_unread:Number(w.counts?.unread||0);C.hidden=!(T>0),C.textContent=T>0?String(T):""}).catch(()=>{}),a?.()}catch(d){f&&(f.textContent=d instanceof Error?d.message:String(d)),v.disabled=!1}})}function _t(t,e){const s=new Set([G[0].code]),a=["xhs","zhihu","channels","douyin"],i=G.map((v,g)=>{const $=g===0;return`<button class="ms-pub2-plat-btn${$?" is-active":""}" type="button" role="checkbox" aria-checked="${$?"true":"false"}" data-pack-plat="${c(v.code)}"><span class="ms-pub2-radio-dot" aria-hidden="true">${$?"☑":"☐"}</span> ${c(v.label)}</button>`}).join(""),r=`
    <p class="ms-pub2-modal-hint">多选目标平台，为已选的 <b>${t}</b> 篇文章并发生成物料包（单平台失败不中断其余平台）。</p>
    <div style="display:flex;gap:8px;margin-bottom:8px">
      <button class="btn btn-sm" type="button" data-pack-select-common>全选常用</button>
      <button class="btn btn-sm btn-ghost" type="button" data-pack-clear>清空</button>
    </div>
    <div class="ms-pub2-plat-grid" role="group" aria-label="目标平台（多选）">${i}</div>
    <p class="ms-pub2-modal-subhint" style="margin-top:8px">公众号请使用文章详情页的草稿箱推送。</p>
  `,p=`
    <button class="btn" type="button" data-pub-close>取消</button>
    <button class="btn btn-primary" type="button" data-pack-go>开始批量打包（1 个平台）</button>
  `,{overlay:l,close:m}=K("选择批量打包平台（多选）",r,p),u=l.querySelector("[data-pack-go]"),f=()=>{l.querySelectorAll("[data-pack-plat]").forEach(v=>{const g=v.dataset.packPlat||"",$=s.has(g);v.classList.toggle("is-active",$),v.setAttribute("aria-checked",$?"true":"false");const d=v.querySelector(".ms-pub2-radio-dot");d&&(d.textContent=$?"☑":"☐")}),u&&(u.disabled=s.size===0,u.textContent=s.size>0?`开始批量打包（${s.size} 个平台）`:"请至少选 1 个平台")};l.addEventListener("click",v=>{const g=v.target;if(g.closest("[data-pack-select-common]")){for(const w of G)a.includes(w.code)&&s.add(w.code);s.size===0&&G.length&&s.add(G[0].code),f();return}if(g.closest("[data-pack-clear]")){s.clear(),f();return}const $=g.closest("[data-pack-plat]");if(!$)return;const d=$.dataset.packPlat||"";d&&(s.has(d)?s.delete(d):s.add(d),f())}),u?.addEventListener("click",()=>{const v=Array.from(s);v.length&&(m(),e(v))})}function $e(){const t=[["/","聚焦文章搜索框"],["J / K / ↑↓←→","移动卡片或行焦点游标"],["Space","展开 / 收起右侧文章快览抽屉"],["X","勾选 / 取消勾选当前文章"],["Enter","直达同屏审改工作台"],["Esc","依次关闭弹窗 / 抽屉 / 清空选中"]].map(([e,s])=>`<div class="ms-pub2-kbd-row"><kbd>${c(e)}</kbd><span>${c(s)}</span></div>`).join("");K("发布中心快捷键",`<div class="ms-pub2-kbd-list">${t}</div>`,'<button class="btn btn-primary" type="button" data-pub-close>知道了</button>')}async function qt(t,e,s){const a=`
    <p class="ms-pub2-modal-hint">为「${c(s||e)}」生成双声线对谈 MP3 与逐字稿（支持先生成脚本并逐轮审改后再合成）。</p>
    <div class="ms-pub2-mode-list" style="margin-bottom:10px">
      <label class="ms-pub2-mode-opt">
        <input type="radio" name="ms-pub2-pod-mode" value="ai" checked>
        <div><strong>AI 编排对谈</strong><span>由主讲与追问双人拆解文章（AI 未配置时自动降级）</span></div>
      </label>
      <label class="ms-pub2-mode-opt">
        <input type="radio" name="ms-pub2-pod-mode" value="deterministic">
        <div><strong>零成本确定性对谈</strong><span>按文章章节直接生成双人对谈，不调用大模型</span></div>
      </label>
    </div>
    <div data-pod-editor-wrap style="margin-bottom:10px"></div>
    <div data-pod-player><p class="ms-pub2-modal-subhint">查询播客状态中…</p></div>
    <p class="ms-pub2-modal-err" data-pod-err></p>
  `,i=`
    <button class="btn" type="button" data-pub-close>关闭</button>
    <button class="btn" type="button" data-pod-script>① 生成可编辑脚本</button>
    <button class="btn btn-primary" type="button" data-pod-go>② 合成双人播客</button>
  `,{overlay:r}=K("双人对话播客",a,i),p=r.querySelector("[data-pod-editor-wrap]"),l=r.querySelector("[data-pod-player]"),m=r.querySelector("[data-pod-err]"),u=r.querySelector("[data-pod-script]"),f=r.querySelector("[data-pod-go]");p&&re(p);const v=d=>{if(p&&Array.isArray(d?.turns)&&d.turns.length&&(p.innerHTML=Rt(d.turns)),!!l)if(d?.has_audio&&d.audio_rel){const w=`/api/tts/file?id=${encodeURIComponent(d.audio_rel)}&t=${Date.now()}`,C=Math.round(Number(d.duration_s||0)),T=`${d.turns_count||0} 轮对话 · 约 ${C}s${d.mode?` · ${d.mode}`:""}`;l.innerHTML=`
        <audio controls style="width:100%;margin:6px 0" src="${c(w)}"></audio>
        <div class="ms-pub2-modal-subhint" style="display:flex;justify-content:space-between;align-items:center">
          <span>${c(T)}</span>
          <a class="btn btn-sm" href="${c(w)}" download="podcast.mp3">下载 MP3</a>
        </div>
      `,f&&(f.textContent="② 按当前脚本重新合成")}else l.innerHTML='<p class="ms-pub2-modal-subhint">尚未生成播客音频：可先点「① 生成可编辑脚本」审改，或直接点「② 合成双人播客」。</p>'},g=async()=>{if(!t.getPodcastStatus){v();return}try{v(await t.getPodcastStatus(e))}catch(d){m&&(m.textContent=d instanceof Error?d.message:String(d))}},$=()=>r.querySelector('input[name="ms-pub2-pod-mode"]:checked')?.value==="deterministic"?"deterministic":"ai";u?.addEventListener("click",async()=>{if(t.renderPodcast){m&&(m.textContent=""),u.disabled=!0,f&&(f.disabled=!0),u.textContent="生成脚本中…";try{const{job_id:d}=await t.renderPodcast({article:e,mode:$(),stage:"script"}),w=await X(t,d);w.status==="failed"?(m&&(m.textContent=w.error||"脚本生成失败"),y(`脚本生成失败：${w.error||"未知错误"}`,"err")):(y("对谈脚本已生成，可直接编辑后合成音频","ok"),await g())}catch(d){m&&(m.textContent=d instanceof Error?d.message:String(d))}finally{u.disabled=!1,f&&(f.disabled=!1),u.textContent="① 重新生成脚本"}}}),f?.addEventListener("click",async()=>{if(!t.renderPodcast)return;m&&(m.textContent="");const d=p?Nt(p):[],w=d.length>0?"audio":"full";f.disabled=!0,u&&(u.disabled=!0),f.textContent="合成中…";try{const{job_id:C}=await t.renderPodcast({article:e,mode:$(),stage:w,...d.length>0?{turns:d}:{}});y("已入队双人播客合成（进度见右上任务中心）","ok");const T=await X(t,C);T.status==="failed"?(m&&(m.textContent=T.error||"播客合成失败"),y(`播客合成失败：${T.error||"未知错误"}`,"err")):(y("双人播客合成完成","ok"),await g())}catch(C){m&&(m.textContent=C instanceof Error?C.message:String(C))}finally{f.disabled=!1,u&&(u.disabled=!1),f.textContent==="合成中…"&&(f.textContent="② 合成双人播客")}}),await g()}const ke=[{key:"essay",icon:"📄",label:"长文"},{key:"xhs",icon:"🖼",label:"图卡"},{key:"podcast",icon:"🎙",label:"播客"},{key:"video",icon:"🎬",label:"视频"},{key:"pack",icon:"📦",label:"打包"}];function xe(t,e){const s=String(e?.status||"none");if(s==="none")return"未生成（点击生成）";const a=s==="stale"?" · 原文已改动，建议更新":" · 已同步";return t==="xhs"&&typeof e?.slides_n=="number"&&e.slides_n>0?`${e.slides_n} 张图卡${a}`:(t==="podcast"||t==="video")&&typeof e?.duration_s=="number"&&e.duration_s>0?`约 ${Math.round(e.duration_s)}s${a}`:t==="pack"&&Array.isArray(e?.platforms)&&e.platforms.length>0?`${e.platforms.length} 平台 (${e.platforms.join("/")})${a}`:s==="stale"?"原文已改动，建议更新":"已同步"}function Dt(t,e,s=!0){const a=ke.map(({key:i,icon:r,label:p})=>{const l=e?.[i],m=String(l?.status||"none"),u=m==="synced"?"is-synced":m==="stale"?"is-stale":"is-none",f=m==="stale"?"⚠":m==="synced"?"✓":"",v=`${p}：${xe(i,l)}`;return`<button type="button" class="ms-deriv-pill ${u}${s?" is-compact":""}"
      data-deriv-carrier="${c(i)}" data-deriv-path="${c(t)}"
      title="${c(v)}">${r}<span>${c(p)}</span>${f?`<em class="ms-deriv-mark">${f}</em>`:""}</button>`}).join("");return`<div class="ms-deriv-bar${s?" is-compact":""}" role="group" aria-label="多模态衍生品矩阵">${a}</div>`}const Se=`
  <div class="ms-pub2-cmd">
    <div class="ms-pub2-cmd-l">
      <span class="ms-pub2-scope">发布队列</span>
      <span class="ms-pub2-sub" data-pub-sub>加载中…</span>
      <button class="btn btn-ghost btn-sm" type="button" data-pub-kbd title="发布中心快捷键 (?)">?</button>
    </div>
    <div class="ms-pub2-omni">
      <span class="ms-pub2-omni-ico" aria-hidden="true">⌕</span>
      <input class="ms-pub2-search" type="search" data-pub-search placeholder="搜索文章标题或路径…（按 / 聚焦）" autocomplete="off" aria-label="搜索发布队列">
      <button class="ms-pub2-search-clear" type="button" data-pub-search-clear hidden title="清空搜索">✕</button>
    </div>
    <div class="ms-pub2-cmd-r">
      <button class="btn" type="button" data-pub-plan title="排期周历：计划 / 已交付 / 已发布 三态口径">排期周历</button>
      <button class="btn btn-primary" type="button" data-pub-import-toggle>+ 导入 / 抓取 ▾</button>
      <div class="ms-pub2-import-pop" data-pub-import-pop hidden>
        <button type="button" data-pub-import-md>↑ 导入本地 .md 文件（支持拖入）</button>
        <button type="button" data-pub-import-fetch>🔗 从微信 URL 抓取</button>
      </div>
      <input type="file" hidden multiple accept=".md,.markdown" data-pub-file-in>
    </div>
  </div>
  <div class="ms-pub2-pipeline" data-pub-funnel aria-label="发布流水线筛选"></div>
  <div class="ms-pub2-subbar">
    <div class="ms-pub2-subbar-l">
      <label class="ms-pub2-sel-all-lbl">
        <input type="checkbox" class="ms-pub2-chk" data-pub-sel-all aria-label="全选当前筛选文章">
        <span>全选</span>
      </label>
      <div class="ms-pub2-mode" data-pub-view role="group" aria-label="视图切换">
        <button class="chip is-active" type="button" data-pview="grid" title="卡片网格">网格</button>
        <button class="chip" type="button" data-pview="list" title="单行列表">列表</button>
      </div>
    </div>
    <div class="ms-pub2-subbar-r">
      <select class="input ms-pub2-sort" data-pub-sort aria-label="排序方式">
        <option value="default">默认队列</option>
        <option value="fail">问题优先 (FAIL↓)</option>
        <option value="date">最新日期</option>
        <option value="chars">字数最多</option>
      </select>
      <span class="ms-pub2-pos" data-pub-pos>—</span>
    </div>
  </div>
  <div class="ms-pub2-drop" data-pub-drop>
    <div class="ms-pub2-stage" data-pub-stage>
      <div class="ms-pub2-batch-result" data-pub-batch-result hidden></div>
      <div class="ms-pub2-grid" data-pub-grid></div>
      <div class="ms-pub2-rows" data-pub-rows hidden></div>
      <div class="ms-pub2-empty" data-pub-empty hidden>
        <div class="ms-pub2-empty-title" data-pub-empty-title>暂无文章</div>
        <div class="ms-pub2-empty-text" data-pub-empty-text>工作目录下还没有文章。拖入 .md 文件自动创建，或用 musespiral notes draft 生成待审文章。</div>
        <button class="btn btn-primary" type="button" data-pub-empty-act>刷新队列</button>
      </div>
    </div>
    <aside class="ms-pub2-inspector" data-pub-inspector aria-label="文章快览" hidden></aside>
    <div class="ms-pub2-drop-overlay" data-pub-overlay hidden>
      <div class="ms-pub2-drop-title">松开鼠标，创建文章</div>
      <div class="ms-pub2-drop-sub">支持拖入一个或多个 .md 文件</div>
    </div>
  </div>
  <div class="ms-pub2-batch-bar" data-pub-batch-bar hidden>
    <span><b data-pub-batch-n>0</b> 篇已选</span>
    <button class="btn btn-sm" type="button" data-pub-batch-check>批量检查</button>
    <button class="btn btn-sm btn-primary" type="button" data-pub-batch-pack>批量打包</button>
    <button class="btn btn-sm btn-ghost" type="button" data-pub-batch-clear>清空</button>
  </div>
`;function Ee(t,e){const s=ht(t.pending,t.draft+t.pending),a=ht(t.reviewed,t.pending+t.reviewed),i=ht(t.published,t.all),r=(p,l,m,u="",f="")=>`<button class="ms-pub2-pstage${e===p?" is-active":""}${f?` ${f}`:""}" type="button" data-pub-filter="${p}">
      <span>${l}</span>
      <span class="ms-pub2-pstage-n">${m}</span>
      ${u?`<span class="ms-pub2-pstage-rate">${c(u)}</span>`:""}
    </button>`;return[r("all","全部",t.all),'<span class="ms-pub2-psep" aria-hidden="true"></span>',r("draft","草稿",t.draft),'<span class="ms-pub2-parrow" aria-hidden="true">›</span>',r("pending","待审",t.pending,s),'<span class="ms-pub2-parrow" aria-hidden="true">›</span>',r("reviewed","已审",t.reviewed,a),'<span class="ms-pub2-parrow" aria-hidden="true">›</span>',r("published","已发布",t.published,i),'<span class="ms-pub2-psep" aria-hidden="true"></span>',r("fail","⚠ 有问题",t.fail,"","is-fail")].join("")}function kt(t){const e=t.checks??{},s=Number(e.fail??0),a=Number(e.warn??0),i=ue(e);if(s>0){const r=`FAIL ${s}${a>0?` · WARN ${a}`:""}`;return`<span class="ms-pub2-ready is-blocked ms-pub2-fail-link" role="link" tabindex="0" data-pub-checks="${c(t.path)}" title="${c(i.title)}">${r}</span>`}return a>0?`<span class="ms-pub2-ready is-warn" title="${c(i.title)}">WARN ${a} · 待复核</span>`:`<span class="ms-pub2-ready is-ready" title="${c(i.title)}">✓ 就绪</span>`}function Le(t,e,s){const a=wt(t),i=t.title||t.path,r=be(t.path,t.cover);return`<article class="ms-pub2-card${s.isSel?" is-selected":""}${s.isCur?" is-cursor":""}${s.isInsp?" is-inspected":""}" data-stage="${a}" data-pub-card="${c(t.path)}" data-pub-idx="${e}">
    ${r?`<div class="ms-pub2-cover"><img class="ms-pub2-cover-img" src="${c(r)}" alt="" loading="lazy"></div>`:""}
    <div class="ms-pub2-card-top">
      <div class="ms-pub2-card-top-l">
        <input type="checkbox" class="ms-pub2-chk" data-pub-pick="${c(t.path)}"${s.isSel?" checked":""} aria-label="选中 ${c(i)}">
        <span class="badge stamp ${a}">${gt[a]}</span>
      </div>
      ${t.date?`<span class="ms-pub2-card-date">${c(t.date)}</span>`:""}
    </div>
    <div class="ms-pub2-card-body">
      <h3 class="ms-pub2-card-title">${c(i)}</h3>
      <div class="ms-pub2-meta">${c($t(t))}</div>
      <div class="ms-pub2-checks">${kt(t)}</div>
      ${Dt(t.path,t.derivatives,!0)}
    </div>
    <div class="ms-pub2-card-foot">
      <div class="ms-pub2-actions">
        <a class="btn btn-sm" href="${c(ot(t.path))}" data-pub-stop>封面</a>
        <button class="btn btn-sm" type="button" data-pub-fb="${c(t.path)}" data-pub-fb-title="${c(i)}" data-pub-stop>→ 素材库</button>
      </div>
      <a class="ms-pub2-editorial" href="${c(Q(t.path))}" data-pub-stop>同屏审改 →</a>
    </div>
  </article>`}function Ae(t,e,s){const a=wt(t),i=t.title||t.path;return`<div class="ms-pub2-row${s.isSel?" is-selected":""}${s.isCur?" is-cursor":""}${s.isInsp?" is-inspected":""}" data-pub-card="${c(t.path)}" data-pub-idx="${e}">
    <input type="checkbox" class="ms-pub2-chk" data-pub-pick="${c(t.path)}"${s.isSel?" checked":""} aria-label="选中 ${c(i)}">
    <span class="badge stamp ${a}">${gt[a]}</span>
    <div class="ms-pub2-row-main">
      <div class="ms-pub2-row-title">${c(i)}</div>
      <div class="ms-pub2-row-path">${c(t.path)} · ${c($t(t))}</div>
    </div>
    <div class="ms-pub2-checks">${kt(t)}</div>
    <div class="ms-pub2-row-date">${c(t.date||"—")}</div>
    <div class="ms-pub2-actions" style="justify-content:flex-end">
      <a class="btn btn-sm" href="${c(ot(t.path))}" data-pub-stop>封面</a>
      <button class="btn btn-sm" type="button" data-pub-fb="${c(t.path)}" data-pub-fb-title="${c(i)}" data-pub-stop>→ 素材库</button>
      <a class="ms-pub2-editorial" href="${c(Q(t.path))}" data-pub-stop>审改 →</a>
    </div>
  </div>`}function Ce(t,e){const s=wt(t),a=t.title||t.path,i=Number(t.checks?.pass??0),r=e.loading?'<div class="ms-pub2-issue-row">加载详情检查中…</div>':e.error?`<div class="ms-pub2-issue-row is-fail">加载详情失败：${c(e.error)}</div>`:e.checks.filter(l=>l.level==="FAIL"||l.level==="WARN").length?e.checks.filter(l=>l.level==="FAIL"||l.level==="WARN").map(l=>{const m=String(l.message||""),u=/封面|cover/i.test(m),f=u?ot(t.path):Q(t.path),v=u?"去设封面 →":"去审改 →";return`<div class="ms-pub2-issue-row ${l.level==="FAIL"?"is-fail":"is-warn"}" style="display:flex;justify-content:space-between;align-items:center;gap:8px"><span>${c(l.level||"")} · ${c(m)}</span><a class="btn btn-sm btn-ghost" href="${c(f)}" style="flex:none">${v}</a></div>`}).join(""):`<div class="ms-pub2-issue-row is-pass">全部 ${i} 项规则通过，可直接打包或创建草稿。</div>`,p=e.loading?"读取正文预览中…":e.error?"正文暂不可用，请打开同屏审改查看。":e.excerpt||"（正文为空）";return`
    <div class="ms-pub2-insp-head">
      <div class="ms-pub2-insp-top">
        <div>
          <h3 class="ms-pub2-insp-title">${c(a)}</h3>
          <div class="ms-pub2-insp-path">${c(t.path)}</div>
        </div>
        <button class="btn btn-ghost btn-sm" type="button" data-pub-insp-close aria-label="关闭快览">✕</button>
      </div>
      <div class="ms-pub2-insp-meta">
        <span class="badge stamp ${s}">${gt[s]}</span>
        <span>${t.date?`${c(t.date)} · `:""}${c($t(t))}</span>
      </div>
      <div class="ms-pub2-insp-acts">
        <a class="btn btn-sm btn-primary" href="${c(Q(t.path))}">打开同屏审改 →</a>
        <button class="btn btn-sm" type="button" data-pub-rich-copy="${c(t.path)}">📋 复制富文本</button>
        <a class="btn btn-sm" href="${c(ot(t.path))}">视觉封面</a>
        <button class="btn btn-sm" type="button" data-pub-podcast="${c(t.path)}" data-pub-podcast-title="${c(a)}">🎙 播客</button>
        <button class="btn btn-sm" type="button" data-pub-essay="${c(t.path)}">📄 交互长文</button>
        <button class="btn btn-sm" type="button" data-pub-fb="${c(t.path)}" data-pub-fb-title="${c(a)}">→ 素材库</button>
      </div>
    </div>
    <div class="ms-pub2-insp-body">
      <div class="ms-pub2-insp-box">
        <div class="ms-pub2-insp-box-head">
          <span class="ms-pub2-insp-label">多模态衍生品矩阵（点击生成或更新）</span>
        </div>
        ${Dt(t.path,t.derivatives,!1)}
      </div>
      <div class="ms-pub2-insp-box">
        <div class="ms-pub2-insp-box-head">
          <span class="ms-pub2-insp-label">质量门检查（PASS ${i}）</span>
          ${kt(t)}
        </div>
        ${r}
      </div>
      <div>
        <div class="ms-pub2-insp-label" style="margin-bottom:6px">正文摘录预览</div>
        <pre class="ms-pub2-insp-preview">${c(p)}</pre>
      </div>
    </div>
  `}function Pe(t,e,s){const a=Array.isArray(e.rows)?e.rows:[],i=e.totals??{},r=t==="check"?`批量检查结果（共 ${i.n??a.length} 篇 · 失败 ${i.fail??0} · 通过 ${i.clean??0}）`:`批量打包结果 · ${s||""}（共 ${i.n??a.length} 项 · 成功 ${i.ok??0} · 错误 ${i.error??0}）`,p=a.map(l=>{const m=l.platform,u=l.title||l.path||"—",f=t==="pack"&&m?`${u} · ${m}`:u,v=t==="check"?l.error?`错误：${l.error}`:(l.fail??0)>0?`FAIL ${l.fail}${l.warn?` / WARN ${l.warn}`:""}${l.first_fail?`（${l.first_fail}）`:""}`:l.warn?`WARN ${l.warn}`:"通过":l.error?`失败：${l.error}`:l.dir||l.output||l.status||"完成";return`<tr><td>${c(f)}</td><td>${c(v)}</td></tr>`}).join("");return`
    <div class="ms-pub2-modal-head">
      <strong>${c(r)}</strong>
      <button class="btn btn-ghost btn-sm" type="button" data-pub-batch-close>关闭</button>
    </div>
    <table class="ms-pub2-batch-table">
      <thead><tr><th>文章</th><th>结果</th></tr></thead>
      <tbody>${p||'<tr><td colspan="2">无返回条目</td></tr>'}</tbody>
    </table>
  `}function Ie(t){const e=document.createElement("div");return e.innerHTML=t,(e.innerText||e.textContent||"").trim()}async function Te(t,e){const s=Ie(t);if(typeof navigator<"u"&&navigator.clipboard&&typeof navigator.clipboard.write=="function"&&typeof ClipboardItem<"u"){const i=new ClipboardItem({"text/html":new Blob([t],{type:"text/html"}),"text/plain":new Blob([s],{type:"text/plain"})});await navigator.clipboard.write([i]);return}const a=document.createElement("div");a.setAttribute("contenteditable","true"),a.style.position="fixed",a.style.left="-9999px",a.style.top="0",a.innerHTML=t,document.body.appendChild(a);try{const i=window.getSelection(),r=document.createRange();if(r.selectNodeContents(a),i?.removeAllRanges(),i?.addRange(r),!document.execCommand("copy"))throw new Error("浏览器拒绝访问剪贴板")}finally{a.remove()}}async function He(t,e=fetch){try{const s=await e(`/api/article/html?path=${encodeURIComponent(t)}`);if(!s.ok)throw new Error(`拉取排版 HTML 失败（HTTP ${s.status}）`);const a=await s.text();if(!a.trim())throw new Error("文章渲染内容为空");return await Te(a),y("已复制富文本排版（可直接粘贴到公众号 / 知乎 / 掘金）","ok"),!0}catch(s){return y(`复制富文本失败：${s instanceof Error?s.message:String(s)}`,"err"),!1}}const Me=new Set(["publish","adapt","pack","batch_adapt","fetch","status","pipeline","podcast_render"]);let Z=null;function Be(){return typeof window>"u"?"":new URLSearchParams(window.location.search).get("root")||""}function _e(t){if(typeof document>"u")return;const e=document.getElementById("nav-badge-publish");e&&(e.hidden=t<=0,e.textContent=t>0?String(t):"")}function it(t){return!t.hidden}function qe(){if(typeof document>"u")return!1;for(const t of["cp","kbd-modal","modal","viewer","clip-form"]){const e=document.getElementById(t);if(e&&!e.hidden)return!0}return!!document.querySelector(".spark-ov, .ms-pub2-modal-ov")}function je(t=ee){if(typeof document>"u")return null;const e=document.getElementById("view-publish");if(!e)return null;const s=e;if(Z)return Z.refresh(!1),Z;const a=[];for(const n of Array.from(s.children)){const o=n;o.classList.contains("amb")||o.classList.contains("ms-pub2")||(o.classList.add("ms-pub2-legacy-hidden"),a.push(o))}const i=s.querySelector("#fetch-url");i&&(i.dataset.msLegacyId="fetch-url",i.removeAttribute("id"));const r=document.createElement("div");r.className="ms-pub2",r.setAttribute("data-ms-pub2-root","1"),r.innerHTML=Se,s.appendChild(r);const p=vt(window.location.hash);let l=[],m=!1,u="",f=p.filter,v=p.view,g=p.query,$=p.sort,d=-1,w=null,C=!1,T="",lt=[],ct="",j=!1,V=0,dt=0,Y=0,D=null,tt=null,W=null;const L=new Set,k=n=>r.querySelector(n),et=()=>le(l,f,g,$);function F(){const n=he(f,v,g,$);window.location.hash!==n&&window.history.replaceState(null,"",n)}function Ft(){const n=k("[data-pub-search]"),o=k("[data-pub-search-clear]"),b=k("[data-pub-sort]");n&&n.value!==g&&(n.value=g),o&&(o.hidden=!g),b&&b.value!==$&&(b.value=$)}function xt(n){r.querySelectorAll("[data-pview]").forEach(h=>{h.classList.toggle("is-active",h.dataset.pview===v)});const o=k("[data-pub-pos]");o&&(o.textContent=u?"加载异常":`显示 ${n.length} / ${l.length} 篇`);const b=k("[data-pub-sel-all]");if(b){const h=n.filter(x=>L.has(x.path)).length;b.checked=n.length>0&&h===n.length,b.indeterminate=h>0&&h<n.length}}function St(){const n=k("[data-pub-batch-bar]"),o=k("[data-pub-batch-n]");!n||!o||(o.textContent=String(L.size),n.hidden=L.size===0)}function st(){const n=k("[data-pub-inspector]");if(!n)return;const o=w?l.find(b=>b.path===w):void 0;if(!o){n.hidden=!0,n.innerHTML="";return}n.hidden=!1,n.innerHTML=Ce(o,{loading:C,error:T,checks:lt,excerpt:ct})}async function Et(n){if(w=n,C=!!(t.getArticleDetail||t.getArticleBody),T="",lt=[],ct="",A(),!t.getArticleDetail&&!t.getArticleBody)return;W?.abort(),W=new AbortController;const o=W.signal,b=++Y;try{const[h,x]=await Promise.all([t.getArticleDetail?t.getArticleDetail(n,{signal:o}):Promise.resolve(void 0),t.getArticleBody?t.getArticleBody(n,{signal:o}):Promise.resolve("")]);if(o.aborted||b!==Y)return;lt=Array.isArray(h?.checks)?h.checks:[],ct=ce(x),C=!1,st()}catch(h){if(o.aborted||b!==Y)return;C=!1,T=h instanceof Error?h.message:String(h),st()}}function ut(){W?.abort(),Y+=1,w=null,C=!1,T="",A()}function Ut(){r.querySelectorAll("[data-pub-idx]").forEach(n=>{n.classList.toggle("is-cursor",Number(n.dataset.pubIdx)===d)}),r.querySelector(`[data-pub-idx="${d}"]`)?.scrollIntoView({block:"nearest"})}function zt(){if(v==="list")return 1;const n=k("[data-pub-grid]");return!n||typeof getComputedStyle!="function"?1:Math.max(1,getComputedStyle(n).gridTemplateColumns.split(" ").filter(Boolean).length)}function pt(n,o,b){const h=k("[data-pub-batch-result]");h&&(h.innerHTML=Pe(n,o,b),h.hidden=!1)}function A(){const n=ie(l);_e(n.pending),Ft();const o=k("[data-pub-sub]");o&&(o.textContent=u?"加载失败":`${n.all} 篇 · ${n.pending} 待审${n.fail>0?` · ${n.fail} 篇待修`:""}`);const b=k("[data-pub-funnel]");b&&(b.innerHTML=Ee(n,f));const h=et();d>=h.length&&(d=h.length-1),xt(h),St();const x=k("[data-pub-grid]"),I=k("[data-pub-rows]"),B=k("[data-pub-empty]"),z=k("[data-pub-empty-title]"),q=k("[data-pub-empty-text]"),O=k("[data-pub-empty-act]");if(!x||!I||!B)return;if(u||!h.length){x.hidden=!0,I.hidden=!0,B.hidden=!1;const E=!u&&(f!=="all"||!!g.trim());z&&(z.textContent=u?"加载文章队列失败":E?"没有匹配的文章":"暂无文章"),q&&(q.textContent=u?`${u}（这不是空队列——请检查本地服务状态后重试）`:E?"当前筛选或搜索条件下没有文章。可清除过滤查看全部队列，或拖入新的 .md 文件。":"工作目录下还没有文章。拖入 .md 文件自动创建，或用 musespiral notes draft 生成待审文章。"),O&&(O.textContent=u?"重试加载":E?"重置筛选":"刷新队列"),st();return}B.hidden=!0;const J=(E,S)=>({isSel:L.has(E.path),isCur:S===d,isInsp:w===E.path});v==="list"?(x.hidden=!0,I.hidden=!1,I.innerHTML=h.map((E,S)=>Ae(E,S,J(E,S))).join("")):(I.hidden=!0,x.hidden=!1,x.innerHTML=h.map((E,S)=>Le(E,S,J(E,S))).join(""),x.querySelectorAll(".ms-pub2-cover-img").forEach(E=>{E.addEventListener("error",()=>E.closest(".ms-pub2-cover")?.remove(),{once:!0})})),st()}async function H(n=!0){if(m&&!n&&!j){A();return}j=!1,tt?.abort(),tt=new AbortController;const o=tt.signal,b=++dt;try{const h=await t.listArticles(Be(),{signal:o});if(o.aborted||b!==dt)return;l=h,m=!0,u="";const x=new Set(h.map(I=>I.path));for(const I of Array.from(L))x.has(I)||L.delete(I);w&&!x.has(w)&&(w=null),A()}catch(h){if(o.aborted||b!==dt)return;u=h instanceof Error?h.message:String(h),A()}}const Ot=n=>ae(t,n,async()=>{it(s)?await H(!0):j=!0}),Lt=n=>ne(t,n,()=>H(!0));async function Kt(){const n=Array.from(L);if(!n.length)return;const o=k("[data-pub-batch-check]");o&&(o.disabled=!0);try{const b=await t.batchCheck(n);pt("check",b),y(`批量检查完成（${n.length} 篇）`,"ok"),await H(!0)}catch(b){y(`批量检查失败：${N(b)}`,"err")}finally{o&&(o.disabled=!1)}}function Vt(){const n=Array.from(L);n.length&&_t(n.length,async o=>{const b=k("[data-pub-batch-pack]");b&&(b.disabled=!0);const h=o.join(" / ");try{const x=await t.batchPack(n,o);pt("pack",x,h),y(`批量打包完成（${h}）`,"ok"),await H(!0)}catch(x){y(`批量打包失败：${N(x)}`,"err")}finally{b&&(b.disabled=!1)}})}const At=n=>{const o=n.target,b=k("[data-pub-import-pop]");if(!o.closest("[data-pub-import-toggle]")&&!o.closest("[data-pub-import-pop]")&&b&&(b.hidden=!0),o.closest("[data-pub-import-toggle]")){n.stopPropagation(),b&&(b.hidden=!b.hidden);return}if(o.closest("[data-pub-import-md]")){b&&(b.hidden=!0),k("[data-pub-file-in]")?.click();return}if(o.closest("[data-pub-import-fetch]")){b&&(b.hidden=!0),ge(Ot);return}if(o.closest("[data-pub-kbd]")){$e();return}if(o.closest("[data-pub-search-clear]")){g="",d=-1,F(),A(),k("[data-pub-search]")?.focus();return}const h=o.closest("[data-pub-filter]");if(h){f=h.dataset.pubFilter||"all",d=-1,F(),A();return}const x=o.closest("[data-pview]");if(x){v=x.dataset.pview==="list"?"list":"grid",F(),A();return}if(o.closest("[data-pub-plan]")){ye(t);return}if(o.closest("[data-pub-empty-act]")){!u&&(f!=="all"||g.trim())?(f="all",g="",F(),A()):H(!0);return}if(o.closest("[data-pub-insp-close]")){ut();return}if(o.closest("[data-pub-batch-check]")){Kt();return}if(o.closest("[data-pub-batch-pack]")){Vt();return}if(o.closest("[data-pub-batch-clear]")){L.clear(),A();return}if(o.closest("[data-pub-batch-close]")){const S=k("[data-pub-batch-result]");S&&(S.hidden=!0);return}const I=o.closest("[data-pub-rich-copy]");if(I){n.stopPropagation();const S=I.dataset.pubRichCopy||"";S&&He(S);return}const B=o.closest("[data-deriv-carrier]");if(B){n.stopPropagation();const S=B.dataset.derivCarrier||"",P=B.dataset.derivPath||"",Qt=l.find(M=>M.path===P)?.title||P;S==="podcast"?qt(t,P,Qt):S==="essay"&&t.exportInteractiveEssay?(B.disabled=!0,t.exportInteractiveEssay(P).then(({job_id:M})=>X(t,M)).then(M=>{M.status==="failed"?y(`导出失败：${M.error||"未知错误"}`,"err"):(y("已导出可交互长文 HTML","ok"),H(!0))}).catch(M=>y(`导出失败：${N(M)}`,"err")).finally(()=>{B.disabled=!1})):S==="pack"?_t(1,async M=>{const Bt=M.join(" / ");try{const mt=await t.batchPack([P],M);pt("pack",mt,Bt),y(`已打包 ${Bt}`,"ok"),await H(!0)}catch(mt){y(`打包失败：${N(mt)}`,"err")}}):P&&(window.location.hash=yt(P));return}const z=o.closest("[data-pub-podcast]");if(z){n.stopPropagation(),qt(t,z.dataset.pubPodcast||"",z.dataset.pubPodcastTitle||"");return}const q=o.closest("[data-pub-essay]");if(q&&t.exportInteractiveEssay){n.stopPropagation();const S=q.dataset.pubEssay||"";q.disabled=!0,t.exportInteractiveEssay(S).then(({job_id:P})=>X(t,P)).then(P=>{if(P.status==="failed"){y(`导出失败：${P.error||"未知错误"}`,"err");return}const ft=String(P.result?.output||"");y(ft?`已导出交互长文：${ft}`:"已导出可交互长文 HTML","ok")}).catch(P=>y(`导出失败：${P instanceof Error?P.message:String(P)}`,"err")).finally(()=>{q.disabled=!1});return}const O=o.closest("[data-pub-fb]");if(O){n.stopPropagation(),we(t,O.dataset.pubFb||"",O.dataset.pubFbTitle||"");return}const J=o.closest("[data-pub-checks]");if(J){n.stopPropagation();const S=J.dataset.pubChecks||"";S&&(window.location.hash=yt(S,"checks"));return}if(o.closest("[data-pub-pick]")||o.closest("[data-pub-stop]"))return;const E=o.closest("[data-pub-card]");if(E){const S=E.dataset.pubCard||"";d=Number(E.dataset.pubIdx??-1),S&&Et(S)}},Ct=n=>{const o=n.target;o.matches("[data-pub-search]")&&(g=o.value,d=-1,F(),A())},Pt=n=>{const o=n.target;if(o.matches("[data-pub-sort]")){$=o.value||"default",d=-1,F(),A();return}if(o.matches("[data-pub-sel-all]")){const x=o.checked;for(const I of et())x?L.add(I.path):L.delete(I.path);A();return}if(o.matches("[data-pub-file-in]")){const x=o;x.files?.length&&Lt(x.files),x.value="";return}const b=o.closest("[data-pub-pick]");if(!b)return;const h=b.dataset.pubPick||"";h&&(b.checked?L.add(h):L.delete(h),St(),b.closest("[data-pub-card]")?.classList.toggle("is-selected",b.checked),xt(et()))},It=n=>{if(!(n.target instanceof Element))return;const o=k("[data-pub-import-pop]");o&&!o.hidden&&!n.target.closest("[data-pub-import-pop]")&&!n.target.closest("[data-pub-import-toggle]")&&(o.hidden=!0)},Tt=n=>{if(!it(s)||n.isComposing||qe()||!(n.target instanceof Element))return;const o=!!n.target.closest("input, textarea, select, button, [contenteditable]");if(n.key==="/"&&!o&&!n.metaKey&&!n.ctrlKey&&!n.altKey){const h=k("[data-pub-search]");h&&(n.preventDefault(),h.focus(),h.select());return}if(n.key==="Escape"){const h=k("[data-pub-import-pop]");if(h&&!h.hidden){h.hidden=!0;return}if(w){ut();return}L.size>0&&!o&&(L.clear(),A());return}if(o)return;const b=et();if(b.length)if(["ArrowDown","ArrowUp","ArrowLeft","ArrowRight","j","k"].includes(n.key))n.preventDefault(),d=de(d,b.length,n.key,zt()),Ut();else if(n.key==="x"&&d>=0&&b[d]){n.preventDefault();const h=b[d].path;L.has(h)?L.delete(h):L.add(h),A()}else if(n.key===" "&&d>=0&&b[d]){n.preventDefault();const h=b[d].path;w===h?ut():Et(h)}else n.key==="Enter"&&d>=0&&b[d]&&(n.preventDefault(),window.location.hash=Q(b[d].path))},at=k("[data-pub-drop]"),U=k("[data-pub-overlay]"),nt=n=>!!(n.dataTransfer&&Array.from(n.dataTransfer.types||[]).includes("Files")),Wt=n=>{nt(n)&&(n.preventDefault(),V+=1,U&&(U.hidden=!1))},Jt=n=>{nt(n)&&n.preventDefault()},Gt=n=>{nt(n)&&(V=Math.max(0,V-1),V===0&&U&&(U.hidden=!0))},Zt=n=>{nt(n)&&(n.preventDefault(),V=0,U&&(U.hidden=!0),n.dataTransfer?.files?.length&&Lt(n.dataTransfer.files))},bt=()=>{if(!it(s)){j=!0;return}D&&clearTimeout(D),D=setTimeout(()=>{D=null,H(!0)},300)},Ht=()=>{if(/[?&]legacy_publish=(1|true)\b/i.test(window.location.hash)){rt.destroy();return}if(!it(s))return;const n=vt(window.location.hash);(n.filter!==f||n.view!==v||n.query!==g||n.sort!==$)&&(f=n.filter,v=n.view,g=n.query,$=n.sort,A()),j&&H(!0)},Mt=n=>{if(/[?&]legacy_publish=(1|true)\b/i.test(window.location.hash)){rt.destroy();return}if(n.detail?.view==="publish"){const b=vt(window.location.hash);f=b.filter,v=b.view,g=b.query,$=b.sort,j||!m?H(!0):A()}},Xt=te("job.done",n=>{const o=n?.job&&typeof n.job=="object"?n.job:null,b=String(n?.kind??o?.kind??"");(!b||Me.has(b))&&bt()});r.addEventListener("click",At),r.addEventListener("input",Ct),r.addEventListener("change",Pt),at?.addEventListener("dragenter",Wt),at?.addEventListener("dragover",Jt),at?.addEventListener("dragleave",Gt),at?.addEventListener("drop",Zt),document.addEventListener("click",It),document.addEventListener("keydown",Tt),window.addEventListener("ms:publish-changed",bt),window.addEventListener("hashchange",Ht),window.addEventListener("ms:view-enter",Mt);const rt={refresh:H,destroy(){tt?.abort(),W?.abort(),D&&clearTimeout(D),Xt(),r.removeEventListener("click",At),r.removeEventListener("input",Ct),r.removeEventListener("change",Pt),document.removeEventListener("click",It),document.removeEventListener("keydown",Tt),window.removeEventListener("ms:publish-changed",bt),window.removeEventListener("hashchange",Ht),window.removeEventListener("ms:view-enter",Mt),r.remove(),i&&i.dataset.msLegacyId==="fetch-url"&&(i.id="fetch-url",delete i.dataset.msLegacyId);for(const n of a)n.classList.remove("ms-pub2-legacy-hidden");Z=null}};return Z=rt,A(),H(!0),rt}export{je as default,je as mountPublishView};
