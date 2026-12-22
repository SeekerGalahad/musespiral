import{g as P,p as D,e as g,o as gt,s as B,B as bt,c as vt,_ as yt,z as $t}from"../app.js";const wt={getStats(t){return P("/api/stats",t)},async getPlatforms(t){const a=await P("/api/platforms",t);return Array.isArray(a)?a:[]},async getArticles(t="",a){const c=t?`?root=${encodeURIComponent(t)}`:"",i=await P(`/api/articles${c}`,a);return Array.isArray(i.articles)?i.articles:[]},async getSlimMaterials(t=200,a="recent",c){const i=await P(`/api/materials?limit=${t}&sort=${encodeURIComponent(a)}&slim=1`,c);return Array.isArray(i.items)?i.items:[]},async getSources(t){const a=await P("/api/sources",t),c=a.list??a.sources;return Array.isArray(c)?c:[]},async getComposeSessions(t){const a=await P("/api/compose",t);return Array.isArray(a.sessions)?a.sessions:[]},async getJobs(t){const a=await P("/api/jobs",t);return Array.isArray(a.jobs)?a.jobs:[]},getHealth(t){return P("/api/health",t)},async getRadar(t){return(await P("/api/topic_radar",t)).snapshot??null},async getWritingStats(t){try{return await P("/api/writing_stats",t)}catch{return null}},syncStats(){return D("/api/action/sync_stats",{confirm:!0})},createComposeSession(t,a){return D("/api/compose/new",{slug:t,title:a,confirm:!0})},addComposeSource(t,a){return D("/api/compose/add",{slug:t,path:a,confirm:!0})},generateCompose(t){return D("/api/compose/generate",{slug:t,confirm:!0})},decideComposeBlock(t,a,c,i){return D("/api/compose/decide",{slug:t,round:a,block:c,action:i,confirm:!0})},adoptCompose(t){return D("/api/compose/adopt",{slug:t,confirm:!0})},getJob(t){return P(`/api/jobs/${encodeURIComponent(t)}`)}},et=["技术","观点","教程","对比"],xt={mp:"公众号",xhs:"小红书",channels:"视频号",douyin:"抖音",zhihu:"知乎",kuaishou:"快手"},kt={compose_generate:"创作再生成",annotate_rewrite:"批注改写",adapt:"变体生成",batch_adapt:"批量变体",fetch:"URL 抓取",ingest:"源刷新",sync_stats:"数据回采",pack:"物料包",publish:"创建草稿"};function G(t){const a=t.getFullYear(),c=String(t.getMonth()+1).padStart(2,"0"),i=String(t.getDate()).padStart(2,"0");return`${a}-${c}-${i}`}function St(t){let a=0;for(const c of t){const i=c.checks??{},o=c.flags??{},r=String(c.status||"draft");(i.fail??0)===0&&(i.warn??0)===0&&r==="draft"&&!o.published&&(a+=1)}return a}function Mt(t,a){let c=0,i=0;for(const l of t)l.triage?.starred&&(c+=1),l.drafted&&(i+=1);const o=a.filter(l=>!!l.flags?.published).length,r=[["采集",t.length,"#material","var(--viz-1,#2c5f8a)","入库素材总数"],["收藏",c,"#material?tab=starred","var(--viz-4,#9c5700)","素材行首星标数"],["骨架",i,"#material","var(--viz-5,#5d6d7e)","素材已生成骨架数"],["成稿",a.length,"#publish?filter=draft","var(--viz-2,#c0392b)","草稿文章数（含手动新建，可不经骨架）"],["发布",o,"#publish?filter=published","var(--viz-3,#1a7038)","已发布文章数"]];return r.map((l,p)=>{const v=p>0?r[p-1][1]:0,x=p>0&&v>0?`${Math.round(l[1]/v*100)}%`:"—";return{label:l[0],count:l[1],href:l[2],color:l[3],desc:l[4],rate:x}})}function Tt(t,a,c=new Date){const i=a===90?89:29,o=[],r=new Map;for(let v=i;v>=0;v-=1){const x=G(new Date(c.getTime()-v*864e5)),k={date:x,total:0,publishes:0,drafts:0};o.push(k),r.set(x,k)}const l=t?.by_platform??{},p=new Set;for(const[v,x]of Object.entries(l))for(const k of x?.recent??[]){if(!k?.ts)continue;const _=`${k.ts}|${v}|${k.action??""}|${k.title??k.article??""}`;if(p.has(_))continue;p.add(_);const d=r.get(String(k.ts).slice(0,10));d&&(d.total+=1,k.action==="publish"?d.publishes+=1:d.drafts+=1)}return o}function Lt(t,a){const c=t?.recent??[],i=new Map;for(const o of c){if(!o||o.action!=="publish"||!o.ts)continue;const r=String(o.ts).slice(0,10);let l;if(a==="month")l=r.slice(0,7);else{const d=new Date(`${r}T00:00:00`),S=(d.getDay()+6)%7;d.setDate(d.getDate()-S),l=G(d)}const p=o.stats??{},v=Number(p.reads??o.reads??0)||0,x=Number(p.zaikan??0)||0,k=Number(p.shares??o.shares??0)||0,_=i.get(l)??{key:l,reads:0,zaikan:0,shares:0};_.reads+=v,_.zaikan+=x,_.shares+=k,i.set(l,_)}return Array.from(i.values()).sort((o,r)=>o.key.localeCompare(r.key))}function _t(t,a,c=8){const i=new Map;for(const p of t){const v=p.origin?.source_id||"—",x=i.get(v)??{n:0,star:0};x.n+=1,p.triage?.starred&&(x.star+=1),i.set(v,x)}const o=new Map;for(const p of a)p.id&&o.set(p.id,p.label||p.id);const r=Array.from(i.entries()).sort((p,v)=>v[1].n-p[1].n).slice(0,c),l=r[0]?.[1].n||1;return r.map(([p,v])=>({sourceId:p,label:o.get(p)||p,count:v.n,starred:v.star,pct:Math.round(v.n/l*100)}))}function Ct(t){const a=[0,0,0,0];for(const o of t){const r=o.score;r==null?a[3]+=1:r>=80?a[2]+=1:r>=60?a[1]+=1:a[0]+=1}const c=Math.max(1,...a),i=["<60","60-79","≥80","无分"];return a.map((o,r)=>({label:i[r],count:o,pct:Math.round(o/c*100)}))}function Et(t){const a=new Map;for(const i of t)i?.kind&&a.set(i.kind,(a.get(i.kind)??0)+1);const c=[];for(const[i,o]of Object.entries(kt)){const r=a.get(i)??0;r>0&&c.push({kind:i,label:o,count:r})}return c}function At(t,a=new Date){const c=[],i=new Map;for(let r=29;r>=0;r-=1){const l=G(new Date(a.getTime()-r*864e5)),p={date:l,count:0};c.push(p),i.set(l,p)}let o=0;for(const r of t){if(!r||r.kind!=="compose_generate"||!r.created)continue;const l=i.get(String(r.created).slice(0,10));l&&(l.count+=1,o+=1)}return{days:c,total:o}}function Ht(t){const a=t.slice(-8),c=a.length;if(!c)return'<svg viewBox="0 0 300 150" role="img" aria-label="阅读在看分享趋势"><text class="st-empty" x="150" y="75" text-anchor="middle">发表并回填数据后，此处显示趋势</text></svg>';const i=300,o=150,r=32,l=8,p=10,v=24;let x=1;for(const $ of a)x=Math.max(x,$.reads,$.zaikan,$.shares);const k=$=>r+(c===1?.5:$/(c-1))*(i-r-l),_=$=>p+(1-$/x)*(o-p-v),d=$=>a.map((M,H)=>`${H?"L":"M"}${k(H).toFixed(1)} ${_(M[$]).toFixed(1)}`).join(" "),S=($,M)=>a.map((H,E)=>`<circle class="st-dot ${M}" cx="${k(E).toFixed(1)}" cy="${_(H[$]).toFixed(1)}" r="2.5"><title>${g(H.key)} · ${H[$]}</title></circle>`).join(""),y=[0,.5,1].map($=>{const M=_(x*$);return`<line class="st-grid" x1="${r}" y1="${M}" x2="${i-l}" y2="${M}"></line><text class="st-axis" x="${r-4}" y="${M+3}" text-anchor="end">${Math.round(x*$)}</text>`}).join(""),f=a.map(($,M)=>`<text class="st-axis" x="${k(M).toFixed(1)}" y="${o-6}" text-anchor="middle">${g($.key.slice(5))}</text>`).join("");return`<svg viewBox="0 0 ${i} ${o}" role="img" aria-label="阅读在看分享趋势">${y}<path class="st-line st-reads" d="${d("reads")}"></path><path class="st-line st-zaikan" d="${d("zaikan")}"></path><path class="st-line st-shares" d="${d("shares")}"></path>${S("reads","st-reads")}${S("zaikan","st-zaikan")}${S("shares","st-shares")}${f}</svg><div class="st-legend"><span><i class="st-reads"></i>阅读</span><span><i class="st-zaikan"></i>在看</span><span><i class="st-shares"></i>分享</span></div>`}function qt(t){const a=t.length;if(!a)return"";const c=300,i=100,o=34,r=6,l=8,p=18;let v=1;for(const y of t)y.chars_added>v&&(v=y.chars_added);const x=Math.max(1,(c-o-r)/a-1),k=y=>l+(1-y/v)*(i-l-p),_=[0,.5,1].map(y=>{const f=k(v*y).toFixed(1);return`<line class="wr-grid" x1="${o}" y1="${f}" x2="${c-r}" y2="${f}"></line><text class="wr-axis" x="${o-4}" y="${f}" text-anchor="end">${Math.round(v*y)}</text>`}).join(""),d=t.map((y,f)=>{const $=y.chars_added?Math.max(2,Math.round(y.chars_added/v*(i-l-p))):0,M=(o+f*(x+1)).toFixed(1);return`<rect class="wr-bar${$?" on":""}" x="${M}" y="${(i-p-$).toFixed(1)}" width="${x.toFixed(1)}" height="${Math.max($,1)}" rx="1"><title>${g(y.date)} · ${y.chars_added} 字${y.sessions?` · ${y.sessions} 个会话`:""}</title></rect>`}).join(""),S=t.map((y,f)=>f%5?"":`<text class="wr-axis" x="${(o+f*(x+1)+x/2).toFixed(1)}" y="${i-4}" text-anchor="middle">${g(y.date.slice(5))}</text>`).join("");return`<svg viewBox="0 0 ${c} ${i}" role="img" aria-label="近 30 天每日字数增量">${_}${d}${S}</svg>`}function at(t){const a=String(t||"").replace(/^#/,""),c=a.indexOf("?");return{range:new URLSearchParams(c>=0?a.slice(c+1):"").get("range")==="90"?90:30}}function jt(t){return t===90?"#insight?range=90":"#insight"}function Pt(t){return`qs-${Date.now().toString(36)}`}function It(t){return`#article?path=${encodeURIComponent(t)}&tab=edit`}const Bt=["http:","",""].join("/"),Rt=["https:","",""].join("/");function zt(t){const a=String(t??"").trim();if(!a)return"";const c=a.toLowerCase();return c.startsWith(Bt)||c.startsWith(Rt)?a:""}function Dt(t){const a=g(t.text||"").replace(/\n/g,"<br>");return t.kind==="heading"?`<h4>${a}</h4>`:`<p>${a}</p>`}async function Ft(t,a){const c=await t.getSlimMaterials(12,"score").catch(()=>[]);let i=et[0],o=!1;const r=document.createElement("div");r.className="ms-ins2-qs-ov",r.setAttribute("role","dialog"),r.setAttribute("aria-modal","true");const l=()=>{document.removeEventListener("keydown",p),window.removeEventListener("hashchange",l),r.remove()},p=d=>{d.key==="Escape"&&!d.isComposing&&(d.stopPropagation(),l())},v=c.length?c.map((d,S)=>{const y=d.origin?.uri||d.path||d.id||"";return`<label class="ms-ins2-qs-mat"><input type="checkbox" data-qs-mat="${g(y)}"${S===0?" checked":""}><span>${g(d.title||y)}</span></label>`}).join(""):'<p class="action-hint">暂无素材——将用纯选题生成骨架</p>',x=et.map(d=>`<button type="button" class="chip${d===i?" is-active":""}" data-qs-mode="${g(d)}">${g(d)}</button>`).join("");r.innerHTML=`<div class="ms-ins2-qs-modal">
    <div class="ms-ins2-card-head">
      <h3 class="ms-ins2-card-title">⚡ 极速启动</h3>
      <button class="btn btn-ghost" type="button" data-qs-close aria-label="关闭">✕</button>
    </div>
    <p class="action-hint">选题：<strong>${g(a)}</strong></p>
    <div>
      <div class="action-hint" style="margin-bottom:6px">挂载素材（Top 12 高分）</div>
      <div class="ms-ins2-qs-mats">${v}</div>
    </div>
    <div>
      <div class="action-hint" style="margin-bottom:6px">骨架模式</div>
      <div class="chips">${x}</div>
    </div>
    <div style="display:flex;justify-content:flex-end;gap:8px">
      <button class="btn" type="button" data-qs-close>取消</button>
      <button class="btn btn-primary" type="button" data-qs-go>30 秒出骨架</button>
    </div>
  </div>`;const k=async(d,S)=>{for(let y=0;y<300;y+=1){const f=await t.getJob(d);if(S(f),f.status==="done")return f;if(f.status==="failed")throw new Error(f.error||"任务失败");await new Promise($=>setTimeout($,600))}throw new Error("生成超时")},_=async()=>{if(o)return;o=!0;const d=Array.from(r.querySelectorAll("[data-qs-mat]:checked")).map(E=>E.dataset.qsMat||"").filter(Boolean),S=Pt(),y=r.querySelector(".ms-ins2-qs-modal");y&&(y.innerHTML=`
        <div class="ms-ins2-card-head">
          <h3 class="ms-ins2-card-title">⚡ 生成骨架 · ${g(a)}</h3>
          <button class="btn btn-ghost" type="button" data-qs-close aria-label="关闭">✕</button>
        </div>
        <p class="action-hint" data-qs-status>连接中…</p>
        <div class="ms-ins2-qs-stream" data-qs-stream></div>
        <div style="display:flex;justify-content:flex-end;gap:8px">
          <button class="btn" type="button" data-qs-close>关闭</button>
          <button class="btn btn-primary" type="button" data-qs-ready disabled>生成骨架中…</button>
        </div>
      `);const f=r.querySelector("[data-qs-status]"),$=r.querySelector("[data-qs-stream]"),M=r.querySelector("[data-qs-ready]"),H=E=>{$&&($.innerHTML=E.map(Dt).join(""),$.scrollTop=$.scrollHeight)};try{await t.createComposeSession(S,`[${i}] ${a}`);for(const u of d)await t.addComposeSource(S,u).catch(()=>{});const{job_id:E}=await t.generateCompose(S);let R=!1;const q=await k(E,u=>{Array.isArray(u.partial)&&u.partial.length?(R=!0,H(u.partial),f&&(f.textContent=`生成中 · 已输出 ${u.partial.length} 块`)):f&&(f.textContent=u.phase?`进度 ${u.phase}`:"生成中…")}),C=q.result?.blocks??[],j=q.result?.round??1;if(R||!C.length)H(C);else for(let u=0;u<C.length;u+=1)H(C.slice(0,u+1)),f&&(f.textContent=`骨架 ${u+1}/${C.length}`),await new Promise(N=>setTimeout(N,140));f&&(f.textContent="骨架就绪"),M&&(M.disabled=!1,M.textContent="骨架就绪 → 开始写作",M.onclick=async()=>{M.disabled=!0,f&&(f.textContent="入稿中…");try{for(const N of C)await t.decideComposeBlock(S,j,N.id,"keep");const u=await t.adoptCompose(S);l(),window.location.hash=It(u.article||"")}catch(u){f&&(f.textContent=`入稿失败：${u instanceof Error?u.message:String(u)}`),M.disabled=!1}})}catch(E){f&&(f.textContent=`生成失败：${E instanceof Error?E.message:String(E)}`)}finally{o=!1}};r.addEventListener("click",d=>{const S=d.target;if(d.target===r||S.closest("[data-qs-close]")){l();return}const y=S.closest("[data-qs-mode]");if(y){i=y.dataset.qsMode||i,r.querySelectorAll("[data-qs-mode]").forEach(f=>{f.classList.toggle("is-active",f===y)});return}S.closest("[data-qs-go]")&&_()}),document.addEventListener("keydown",p),window.addEventListener("hashchange",l),document.body.appendChild(r)}const Nt=new Set(["publish","sync_stats","compose_generate","ingest","topic_radar","pipeline"]),Ot={radar:"var(--viz-1,#2c5f8a)",kb:"var(--viz-5,#5d6d7e)",star:"var(--jade,#2f9e6e)"},Ut=[["channels","视频号"],["douyin","抖音"],["xhs","小红书"],["kuaishou","快手"]];let F=null;function Jt(){return typeof window>"u"?"":new URLSearchParams(window.location.search).get("root")||""}function Kt(t=wt){if(typeof document>"u")return null;const a=document.getElementById("view-insight");if(!a)return null;if(F)return F.refresh(!1),F;const c=[];for(const n of Array.from(a.children)){const e=n;e.classList.contains("amb")||e.classList.contains("ms-ins2")||(e.classList.add("ms-ins2-legacy-hidden"),c.push(e))}const i=document.createElement("div");i.className="ms-ins2",i.innerHTML=`
    <div class="ms-ins2-head">
      <div>
        <h1 class="ms-ins2-title">洞察</h1>
        <p class="ms-ins2-sub">什么在变好：创意漏斗 · 源贡献 · 创作节奏 · AI 用量</p>
      </div>
      <div class="chips" data-ins-range aria-label="时间范围">
        <button class="chip is-active" type="button" data-irange="30">30 天</button>
        <button class="chip" type="button" data-irange="90">90 天</button>
      </div>
    </div>

    <div class="ms-ins2-card">
      <div class="ms-ins2-card-head">
        <h3 class="ms-ins2-card-title">选题雷达</h3>
        <div style="display:flex;gap:8px;align-items:center">
          <button class="btn" type="button" data-ins-fb-btn>导入受众反馈</button>
          <button class="btn btn-ghost" type="button" data-ins-radar-hint>重新生成</button>
        </div>
      </div>
      <div data-ins-fb-panel hidden></div>
      <div data-ins-radar-body><p class="action-hint">加载选题雷达中…</p></div>
    </div>

    <div class="ms-ins2-card">
      <div class="ms-ins2-card-head">
        <h3 class="ms-ins2-card-title">写作约束治理</h3>
        <button class="btn btn-ghost btn-sm" type="button" data-ins-fb-btn style="min-height:28px">导入受众反馈</button>
      </div>
      <div data-ins-constraints-host><p class="action-hint">加载写作约束中…</p></div>
    </div>

    <div class="ms-ins2-tiles" data-ins-tiles></div>

    <div class="ms-ins2-card">
      <h3 class="ms-ins2-card-title">创意漏斗</h3>
      <div class="ms-ins2-funnel" data-ins-funnel aria-label="创意漏斗"></div>
    </div>

    <div class="ms-ins2-grid">
      <div class="ms-ins2-col">
        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title" data-ins-trend-title>发布趋势（近 30 天）</h3>
          <div class="ms-ins2-trend" data-ins-trend></div>
          <div class="ms-ins2-trend-x"><span data-ins-trend-from>30 天前</span><span>今天</span></div>
        </div>

        <div class="ms-ins2-card">
          <div class="ms-ins2-card-head">
            <h3 class="ms-ins2-card-title">阅读趋势</h3>
            <div class="chips" data-ins-srange aria-label="趋势粒度">
              <button class="chip is-active" type="button" data-srange="week">按周</button>
              <button class="chip" type="button" data-srange="month">按月</button>
            </div>
          </div>
          <div class="stats-trend" data-ins-stats-trend></div>
          <p class="action-hint" data-ins-stats-note></p>
        </div>

        <div class="ms-ins2-card">
          <div class="ms-ins2-card-head">
            <h3 class="ms-ins2-card-title">写作节奏</h3>
            <span class="streak-badge" data-ins-writing-streak role="status" aria-live="polite"></span>
          </div>
          <div class="writing-chart" data-ins-writing-chart></div>
          <div class="writing-goal" data-ins-writing-goal></div>
          <p class="action-hint" data-ins-writing-note></p>
        </div>

        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title">源贡献</h3>
          <div data-ins-contrib></div>
        </div>

        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title">按平台分布</h3>
          <div data-ins-platforms></div>
        </div>
      </div>

      <div class="ms-ins2-col">
        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title">创作节奏</h3>
          <div class="ms-ins2-dots" data-ins-compose-dots></div>
          <p class="action-hint" data-ins-compose-note></p>
        </div>

        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title">评分分布</h3>
          <div class="ms-ins2-score" data-ins-score></div>
          <p class="action-hint" data-ins-score-note></p>
        </div>

        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title">AI 用量</h3>
          <div data-ins-usage></div>
        </div>
      </div>
    </div>

    <div class="ms-ins2-card">
      <h3 class="ms-ins2-card-title">发布归因</h3>
      <div data-ins-attribution></div>
    </div>

    <details class="ms-ins2-card">
      <summary style="cursor:pointer;font-weight:600;font-size:14px">环境健康（运维前提，默认收起）</summary>
      <div class="ms-ins2-health-grid" data-ins-health><p class="action-hint">加载中…</p></div>
    </details>
  `,a.appendChild(i);let o=at(window.location.hash).range,r="week",l=!1,p=!1,v=null,x=null,k=null,_=0,d=null,S="",y=[],f="",$=[],M=[],H=[],E=[],R=[],q=null,C=null,j=null;const u=n=>i.querySelector(n);function N(){const n=u("[data-ins-tiles]");if(!n)return;const e=Number(d?.total_publish??0);if(!e){S?n.innerHTML=`<div class="ms-ins2-card" style="grid-column:1/-1"><strong>加载统计数据失败：${g(S)}</strong><button class="btn" type="button" data-ins-retry style="align-self:flex-start">重试</button></div>`:n.innerHTML=`<div class="ms-ins2-card" style="grid-column:1/-1;text-align:center;align-items:center">
          <strong>发布第一篇后，此处显示漏斗与趋势</strong>
          <p class="action-hint">素材与草稿已在积累，发布后四项指标在此生长。</p>
          <a class="btn btn-primary" href="#publish">去发布中心</a>
        </div>`;return}const s=[["已发布",e],["待审",St($)],["总阅读",d?.total_reads??0],["平台数",y.length]];n.innerHTML=s.map(([m,h])=>`<div class="ms-ins2-tile"><div class="ms-ins2-tile-val">${g(String(h))}</div><div class="ms-ins2-tile-lab">${m}</div></div>`).join("")}function Q(n){const e=n.refs??{},s=Number(n.score??0),m=n.reasons??[],h=Ot[n.kind||""]||"var(--ink-2)",w=zt(e.url),L=e.material_id?`<a class="ms-ins2-radar-title" href="#material?m=${encodeURIComponent(e.material_id)}">${g(n.title)}</a>`:w?`<a class="ms-ins2-radar-title" href="${g(w)}" target="_blank" rel="noopener noreferrer">${g(n.title)}</a>`:`<span class="ms-ins2-radar-title">${g(n.title)}</span>`,b=s>79?"hi":s>59?"mid":"lo";return`<div class="ms-ins2-radar-row">
      <span class="badge" style="color:${h}">${g(n.kind||"radar")}</span>
      ${L}
      <span class="dc-bar ${b}"><i style="width:${Math.min(s,100)}%"></i></span>
      ${m[0]?`<span class="action-hint">${g(m[0])}</span>`:""}
      ${m.length>1?`<details><summary>+${m.length-1}</summary>${g(m.slice(1).join("；"))}</details>`:""}
      ${e.path?`<code>${g(e.path)}</code>`:""}
      ${n.excluded?`<span class="action-hint">≈${Math.round(Number(n.excluded.similarity??0)*100)/100} ${g(n.excluded.matched_title||"")}</span>`:""}
      <div class="ms-ins2-radar-actions">
        <button class="btn btn-sm" type="button" data-ins-qs="${g(n.title)}">⚡ 极速启动</button>
        <button class="btn btn-sm btn-ghost" type="button" data-ins-tray-title="${g(n.title)}" data-ins-tray-mid="${g(e.material_id||"")}" data-ins-tray-kind="${g(n.kind||"radar")}">🧺 入篮</button>
      </div>
      ${n.ai_angle?`<em class="ms-ins2-radar-angle">AI 角度：${g(n.ai_angle)}</em>`:""}
    </div>`}function W(){const n=u("[data-ins-radar-body]");if(!n)return;if(!C){n.innerHTML=`<div class="empty">
        <div class="empty-title">尚无选题快照</div>
        <div class="empty-text">可点击「刷新快照」读取最新结果，或复制终端命令 <code>musespiral topic-radar --refresh</code> 立即生成；也可直接从素材库挑选灵感开写。</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:center">
          <button class="btn btn-primary empty-action" type="button" data-ins-radar-hint>刷新快照 / 复制命令</button>
          <a class="btn" href="#material">去素材库选材</a>
        </div>
      </div>`;return}const e=C.inputs?.down_sources??[],s=C.candidates??[],m=s.filter(A=>!A.excluded),h=s.filter(A=>!!A.excluded),w=String(C.generated_at||"").replace("T"," "),L=`<p class="action-hint">${e.length?`<span style="color:var(--amber,#d97706)">外部腿缺失（${g(e.join("、"))}）</span> · `:""}${g(w)} · AI 增强 ${C.ai_enhanced_n??0}${m.length>8?` · 前 8 / ${m.length} 候选（全量见 CLI）`:""}</p>`,b=m.slice(0,8).map(Q).join(""),T=h.length?`<details style="margin-top:8px"><summary class="action-hint">已写过排除 ${h.length} 项（相似度 ≥0.6，点开回看）</summary><div style="display:flex;flex-direction:column;gap:6px;margin-top:6px">${h.map(Q).join("")}</div></details>`:"";n.innerHTML=`${L}<div style="display:flex;flex-direction:column;gap:6px">${b}</div>${T}`}function it(){const n=u("[data-ins-funnel]");if(!n)return;const e=Mt(M,$);n.innerHTML=e.map((s,m)=>`<a class="ms-ins2-fseg" href="${g(s.href)}" title="${g(s.desc)}">
            <span class="ms-ins2-fnum" style="color:${s.color}">${s.count}</span>
            <span class="ms-ins2-ftext">${s.label}${m?` · ←${s.rate}`:""}</span>
          </a>`).join("")}function rt(){const n=u("[data-ins-trend-title]"),e=u("[data-ins-trend-from]"),s=u("[data-ins-trend]");if(n&&(n.textContent=`发布趋势（近 ${o} 天）`),e&&(e.textContent=`${o} 天前`),!s)return;const m=Tt(d,o),h=Math.max(1,...m.map(w=>w.total));s.innerHTML=m.map(w=>{const L=w.total?Math.max(8,Math.round(w.total/h*100)):4,b=`${w.date} · ${w.total?`${w.total} 条（发表 ${w.publishes} · 草稿 ${w.drafts}）`:"无记录"}`;return`<i${w.total?' class="on"':""} style="height:${L}%" title="${g(b)}"></i>`}).join("")}function V(){const n=u("[data-ins-stats-trend]"),e=u("[data-ins-stats-note]");i.querySelectorAll("[data-srange]").forEach(m=>{m.classList.toggle("is-active",m.dataset.srange===r)});const s=Lt(d,r).slice(-8);if(n&&(n.innerHTML=Ht(s)),e)if(!s.length)e.textContent="暂无回填数据（发表后自动回采，或点环境健康「回采」）";else{const m=s.reduce((L,b)=>L+b.reads,0),h=s.reduce((L,b)=>L+b.zaikan,0),w=s.reduce((L,b)=>L+b.shares,0);e.textContent=`${r==="month"?"按月":"按周"}聚合 · 最近 ${s.length} 个${r==="month"?"月":"周"} · 阅读 ${m} / 在看 ${h} / 分享 ${w}`}}function ot(){const n=u("[data-ins-writing-chart]"),e=u("[data-ins-writing-goal]"),s=u("[data-ins-writing-streak]"),m=u("[data-ins-writing-note]");if(!n)return;const h=j?.daily??[];if(!j||j.empty||!h.length){n.innerHTML='<div class="empty wr-empty"><div class="empty-title">还没有写作记录</div><div class="empty-text">在创作工坊生成第一轮草稿后，这里会按天累计你的字数节奏。</div><a class="btn btn-primary empty-action" href="#compose">去创作工坊</a></div>',e&&(e.innerHTML=""),s&&(s.textContent=""),m&&(m.textContent="近 30 天暂无字数增量（无会话/无轮次历史）");return}n.innerHTML=qt(h);const w=j.streak?.current??0,L=j.streak?.longest??0;s&&(s.textContent=w?`🔥 ${w} 天连续`:`最长 ${L} 天`,s.className=`streak-badge${w>=3?" hot":""}`);const b=j.weekly?.written??0,T=j.weekly?.target??0,A=j.weekly?.pct??0;e&&(e.innerHTML=`<div class="ms-ins2-bar-row"><span class="ms-ins2-bar-name">本周目标</span><span class="ms-ins2-bar-track"><span class="ms-ins2-bar-fill" style="width:${T>0?Math.min(100,A):0}%"></span></span><span class="ms-ins2-bar-val">${b} / ${T} 字${A>=100?" ✓":""}</span></div>`);const I=h.reduce((K,ft)=>K+ft.chars_added,0),J=h.filter(K=>K.chars_added>0).length;m&&(m.textContent=`近 30 天共 ${I} 字 · 活跃 ${J} 天 · 历史最长连续 ${L} 天`)}function ct(){const n=u("[data-ins-contrib]");if(!n)return;const e=_t(M,H);if(!e.length){n.innerHTML='<p class="action-hint">暂无素材（采集后此处见源贡献）</p>';return}n.innerHTML=e.map(s=>`<a class="ms-ins2-bar-row" href="#sources?src=${encodeURIComponent(s.sourceId)}" title="查看源详情">
            <span class="ms-ins2-bar-name">${g(s.label)}</span>
            <span class="ms-ins2-bar-track"><span class="ms-ins2-bar-fill" style="width:${s.pct}%"></span></span>
            <span class="ms-ins2-bar-val">${s.count} 条 · 收藏 ${s.starred}</span>
          </a>`).join("")}function lt(){const n=u("[data-ins-platforms]");if(!n)return;if(!y.length){n.innerHTML=f?`<p class="action-hint">平台列表加载失败：${g(f)}</p>`:'<p class="action-hint">平台列表为空</p>';return}const e=d?.by_platform??{},s=y.map(h=>{const w=e[h.code]??{};return{name:h.name||xt[h.code]||h.code,pub:w.publishes??0,dft:w.drafts??0}}),m=Math.max(1,...s.map(h=>h.pub));n.innerHTML=s.map(h=>`<div class="ms-ins2-bar-row">
            <span class="ms-ins2-bar-name">${g(h.name)}</span>
            <span class="ms-ins2-bar-track"><span class="ms-ins2-bar-fill" style="width:${Math.round(h.pub/m*100)}%"></span></span>
            <span class="ms-ins2-bar-val">${h.pub} 篇${h.dft?` · 草稿 ${h.dft}`:""}</span>
          </div>`).join("")}function dt(){const n=u("[data-ins-score]"),e=u("[data-ins-score-note]");if(!n)return;const s=Ct(M);n.innerHTML=s.map(m=>`<div class="ms-ins2-sd-col">
            <span class="ms-ins2-sd-bar" style="height:${m.pct}%"></span>
            <span class="ms-ins2-sd-n">${m.count}</span>
            <span class="ms-ins2-sd-l">${m.label}</span>
          </div>`).join(""),e&&(e.textContent=`评分素材 ${M.length} 条（radar_signal 整分 / kb text 四维现算；其余类型无分沉底）`)}function ut(){const n=u("[data-ins-usage]");if(!n)return;const e=Et(R);if(!e.length){n.innerHTML='<p class="action-hint">暂无任务历史</p>';return}n.innerHTML=e.map(s=>`<div class="ms-ins2-usage-row"><span>${s.label}</span><strong>${s.count} 次</strong></div>`).join("")}function mt(){const n=u("[data-ins-compose-dots]"),e=u("[data-ins-compose-note]");if(!n)return;const{days:s,total:m}=At(R);n.innerHTML=s.map(h=>`<i class="ms-ins2-dot${h.count?" on":""}" title="${g(h.date)}${h.count?` · ${h.count} 次再生成`:" · 无"}"></i>`).join(""),e&&(e.textContent=`近 30 天再生成 ${m} 次 · 会话 ${E.length} 个`)}function pt(){const n=u("[data-ins-health]");if(!n)return;if(!q){n.innerHTML='<div class="ms-ins2-hcard is-warn"><strong>环境健康</strong><span>健康信息不可用</span></div>';return}const e=(T,A,I,J="")=>`<div class="ms-ins2-hcard ${T?"is-ok":"is-warn"}">
        <div><strong>${T?"✓":"⚠"} ${A}</strong>${I?` <span class="action-hint">${g(I)}</span>`:""}</div>
        ${!T&&J?`<code class="ms-ins2-fix">$ ${g(J)}</code>`:""}
      </div>`,s=q.credentials??{},m=q.ai??{},h=q.imagehost??{},w=q.cookies??{},L=q.jobs??{},b=[e(!!s.configured,"凭证",`${s.accounts??0} 账号`,"musespiral config set …"),e(!!m.configured,"AI",m.model||"","musespiral ai config …"),e(!!h.default,"图床",(h.hosts??[]).join("、"),"musespiral imagehost config …"),e((L.queued??0)<10,"任务",`排队 ${L.queued??0} / 运行 ${L.running??0}`),e((q.disk_free_gb??0)>=5,"磁盘",`${q.disk_free_gb??"—"} GB`),...Ut.map(([T,A])=>e(!!w[T],A,"","musespiral upload login …")),'<div class="ms-ins2-hcard is-ok"><div style="display:flex;align-items:center;justify-content:space-between"><strong>数据回采</strong><button class="btn btn-sm" type="button" data-ins-sync-stats>回采</button></div></div>'];n.innerHTML=b.join("")}function X(){const n=u("[data-ins-attribution]");if(!n)return;k&&(k.destroy(),k=null);const e=++_;$t.loadD1Panels().then(s=>s.loadAttributionPanel()).then(s=>{e!==_||!n.isConnected||(k=s.mountAttributionPanel(n,{days:o}))}).catch(s=>{n.isConnected&&(n.innerHTML=`<p class="action-hint">归因面板装载失败：${g(s instanceof Error?s.message:String(s))}</p>`)})}function U(){i.querySelectorAll("[data-irange]").forEach(n=>{n.classList.toggle("is-active",Number(n.dataset.irange)===o)}),N(),W(),it(),rt(),V(),ot(),ct(),lt(),dt(),ut(),mt(),pt()}async function z(n=!0){if(l&&!n&&!p){U();return}p=!1,x?.abort(),x=new AbortController;const e=x.signal,s=await Promise.allSettled([t.getStats({signal:e}),t.getPlatforms({signal:e}),t.getArticles(Jt(),{signal:e}),t.getSlimMaterials(200,"recent",{signal:e}),t.getSources({signal:e}),t.getComposeSessions({signal:e}),t.getJobs({signal:e}),t.getHealth({signal:e}),t.getRadar({signal:e}),t.getWritingStats({signal:e})]);if(e.aborted)return;s[0].status==="fulfilled"?(d=s[0].value,S=""):(d=null,S=s[0].reason instanceof Error?s[0].reason.message:String(s[0].reason)),s[1].status==="fulfilled"?(y=s[1].value,f=""):(y=[],f=s[1].reason instanceof Error?s[1].reason.message:String(s[1].reason)),$=s[2].status==="fulfilled"?s[2].value:[],M=s[3].status==="fulfilled"?s[3].value:[],H=s[4].status==="fulfilled"?s[4].value:[],E=s[5].status==="fulfilled"?s[5].value:[],R=s[6].status==="fulfilled"?s[6].value:[],q=s[7].status==="fulfilled"?s[7].value:null,C=s[8].status==="fulfilled"?s[8].value:null,j=s[9].status==="fulfilled"?s[9].value:null,l=!0,U(),X();const m=u("[data-ins-constraints-host]");m&&yt(()=>import("./insight_feedback_loop-Cp8UYizA.js"),[],import.meta.url).then(h=>h.mountActiveConstraintsList(m)).catch(()=>{})}const Y=n=>{const e=n.target,s=e.closest("[data-irange]");if(s){o=Number(s.dataset.irange)===90?90:30;const b=jt(o);window.location.hash!==b&&window.history.replaceState(null,"",b),U(),X();return}const m=e.closest("[data-srange]");if(m){r=m.dataset.srange==="month"?"month":"week",V();return}if(e.closest("[data-ins-radar-hint]")){t.getRadar().then(b=>{if(b)C=b,W(),B("已刷新选题雷达快照","ok");else{const T="musespiral topic-radar --refresh";navigator.clipboard?.writeText&&navigator.clipboard.writeText(T).catch(()=>{}),B(`尚无快照，已复制命令：${T}（可在终端运行或等周一 08:20 自动生成）`,"info")}}).catch(()=>B("请运行 musespiral topic-radar --refresh 生成选题快照","info"));return}if(e.closest("[data-ins-fb-btn]")){const b=u("[data-ins-fb-panel]");if(!b)return;b.hidden=!b.hidden,b.hidden||bt().then(T=>T.mountFeedbackPanel(b,{onImported:()=>{t.getRadar().then(A=>{C=A,W()})}})).catch(T=>B(`加载受众反馈模块失败：${T instanceof Error?T.message:String(T)}`,"err"));return}const h=e.closest("[data-ins-qs]");if(h){const b=h.dataset.insQs||"";b&&Ft(t,b);return}const w=e.closest("[data-ins-tray-title]");if(w){const b=(w.dataset.insTrayTitle||"").trim();if(!b)return;const T=(w.dataset.insTrayMid||"").trim(),A=(w.dataset.insTrayKind||"radar").trim(),I=vt.add({id:T?`radar:${T}`:`radar:${b}`,kind:"material",title:b,subtitle:`选题雷达 · ${A}`,ref:T?{materialId:T}:{source:"topic_radar"}});B(I.truncated?"创作篮已满（最多 50 条），最旧一条已移出":I.replaced?"创作篮里已有该选题，已刷新条目":"已加入创作篮",I.truncated?"info":"ok");return}if(e.closest("[data-ins-retry]")){z(!0);return}const L=e.closest("[data-ins-sync-stats]");L&&(L.disabled=!0,t.syncStats().then(()=>(B("已提交数据回采任务（进度见右上任务中心）","ok"),z(!0))).catch(b=>B(`回采失败：${b instanceof Error?b.message:String(b)}`,"err")).finally(()=>{L.disabled=!1}))},Z=()=>{if(a.hidden){p=!0;return}v&&clearTimeout(v),v=setTimeout(()=>{v=null,z(!0)},300)},tt=()=>Z(),st=()=>{/[?&]legacy_insight=(1|true)\b/i.test(window.location.hash)&&O.destroy()},nt=n=>{if(/[?&]legacy_insight=(1|true)\b/i.test(window.location.hash)){O.destroy();return}n.detail?.view==="insight"&&(o=at(window.location.hash).range,p||!l?z(!0):U())},ht=gt("job.done",n=>{const e=n?.job&&typeof n.job=="object"?n.job:null,s=String(n?.kind??e?.kind??"");(!s||Nt.has(s))&&Z()});i.addEventListener("click",Y),window.addEventListener("ms:insight-changed",tt),window.addEventListener("hashchange",st),window.addEventListener("ms:view-enter",nt);const O={refresh:z,destroy(){x?.abort(),v&&clearTimeout(v),k&&(k.destroy(),k=null),ht(),i.removeEventListener("click",Y),window.removeEventListener("ms:insight-changed",tt),window.removeEventListener("hashchange",st),window.removeEventListener("ms:view-enter",nt),i.remove();for(const n of c)n.classList.remove("ms-ins2-legacy-hidden");F===O&&(F=null)}};return F=O,z(!0),O}export{Kt as default,Kt as mountInsightView};
