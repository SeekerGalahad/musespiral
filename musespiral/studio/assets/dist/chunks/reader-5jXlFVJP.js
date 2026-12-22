import{a as ht}from"./dialogs-C_x5PNth.js";import{g as E,p as N,s as b,e as u}from"../app.js";const gt={previewWeb(t){return N("/api/ingest/clip",{action:"preview",url:t,confirm:!0})},adoptWeb(t){return N("/api/ingest/clip",{action:"adopt",url:t.url,title:t.title,text:t.text,mode:"crawled",confidence:.9,word_count:t.word_count,license:"UNKNOWN",confirm:!0})},sendWebToInbox(t){return N("/api/ingest/crawl",{url:t,confirm:!0})},getNetworkBookInfo(t,r,l){return E(`/api/book/info?sourceUrl=${encodeURIComponent(t)}&bookUrl=${encodeURIComponent(r)}`,l)},getLocalBookInfo(t,r){return E(`/api/localbook/info?id=${encodeURIComponent(t)}`,r)},getNetworkToc(t,r,l){return E(`/api/book/toc?sourceUrl=${encodeURIComponent(t)}&bookUrl=${encodeURIComponent(r)}`,l)},getLocalToc(t,r){return E(`/api/localbook/toc?id=${encodeURIComponent(t)}`,r)},getNetworkChapter(t,r,l,m){return E(`/api/book/chapter?sourceUrl=${encodeURIComponent(t)}&bookUrl=${encodeURIComponent(r)}&chapterUrl=${encodeURIComponent(l)}`,m)},getLocalChapter(t,r,l){return E(`/api/localbook/chapter?id=${encodeURIComponent(t)}&n=${encodeURIComponent(String(r))}`,l)},reparseLocalBook(t,r){return N("/api/localbook/reparse",{id:t,rule:r,confirm:!0})},ingestLocalChapters(t){return N("/api/materials/from-local-chapters",{confirm:!0,id:t.id,chapters:t.chapters,book:t.book})},ingestNetworkChapters(t){return N("/api/materials/from-chapters",{confirm:!0,sourceUrl:t.sourceUrl,bookUrl:t.bookUrl,book:t.book,chapters:t.chapters,digest:!1})},getJob(t,r){return E(`/api/jobs/${encodeURIComponent(t)}`,r)}};async function vt(t,r,l,m=180){for(let c=0;c<m;c+=1){if(l?.aborted)throw new Error("已取消");const v=await t.getJob(r,{signal:l});if(v.status==="done"||v.status==="failed")return v;await new Promise(L=>setTimeout(L,600))}throw new Error("等待阅读任务超时")}const st=["cn-novel-standard","cn-classic","plain-split"],yt=["http:","",""].join("/"),$t=["https:","",""].join("/"),it=["linear-gradient(135deg,#2b4c7e,#567ebb)","linear-gradient(135deg,#1f6f5b,#38a169)","linear-gradient(135deg,#9c5700,#d97706)","linear-gradient(135deg,#7c2d12,#c2410c)","linear-gradient(135deg,#4c3575,#6c4ab6)"];function B(t){return String(t?.origin??"").startsWith("localbook:")}function j(t){const r=String(t?.origin??"");return r.startsWith("localbook:")?r.slice(10):String(t?.id??t?.bookId??"")}function Z(t){const r=String(t??"").trim();if(!r)return"";const l=r.toLowerCase();return l.startsWith(yt)||l.startsWith($t)?r:""}function P(t){const r=Z(t);if(!r)return String(t??"").trim();try{return new URL(r).host}catch{return r}}function wt(t){const r=Number(t??0);return!Number.isFinite(r)||r<=0?"":r>=1e4?`${(r/1e4).toFixed(1)} 万字`:`${r.toLocaleString("zh-CN")} 字`}function kt(t){const r=Math.max(0,Number(t??0)||0);return Math.max(1,Math.round(r/400))}function Y(t){let r=0;for(let l=0;l<t.length;l+=1)r=(r*31+t.charCodeAt(l))%1e3;return it[Math.abs(r)%it.length]}function ct(t,r=!1){const l=String(t||"").replace(/\r\n?/g,`
`);return(r?l.split(/\n\s*\n/):l.split(/\n+/)).map(c=>c.replace(/^[\s\u3000]+|[\s\u3000]+$/g,"")).filter(Boolean)}function xt(t,r){const l=Math.round((t+r*.1)*10)/10;return Math.min(1.4,Math.max(.8,l))}function Ct(t,r,l){const m=l==="l10"?10:l==="l5"?5:1,c=Math.max(0,r-1);return t.slice(c,c+m)}function lt(t,r){const l=String(t?.url??""),m=l.indexOf("#");if(m>=0){const c=Number(l.slice(m+1));if(Number.isFinite(c)&&c>=1)return c}return r}let _=null;function O(t){window.dispatchEvent(new CustomEvent("ms:materials-changed",{detail:{source:t}}))}function dt(t){const r=window;typeof r.queued=="function"?r.queued(t):b("已提交后台入库任务（进度见右上任务中心）","ok")}async function Lt(t,r,l){return ht({title:t,message:r,confirmText:l})}function Mt(t=gt){if(typeof document>"u")return null;if(_)return _;const r=document.getElementById("view-reader");if(!r)return null;const l=[];for(const n of Array.from(r.children)){const i=n;i.hasAttribute("data-ms-rd2")||(i.classList.add("ms-rd2-legacy-hidden"),l.push(i))}const m=document.createElement("div");m.className="ms-rd2-scrim",m.setAttribute("data-ms-rd2","scrim"),m.hidden=!0;const c=document.createElement("aside");c.className="ms-rd2-pane",c.setAttribute("data-ms-rd2","pane"),c.setAttribute("role","dialog"),c.setAttribute("aria-modal","true"),c.hidden=!0,c.innerHTML=`
    <div class="ms-rd2-head">
      <div class="ms-rd2-head-l">
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="back" hidden>← 目录</button>
        <h2 class="ms-rd2-title" data-rd2-title>阅读面板</h2>
      </div>
      <div class="ms-rd2-tools">
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="fs" data-d="-1" title="缩小字号">A-</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="fs" data-d="1" title="放大字号">A+</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="mode" data-v="paper" title="纸白">白</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="mode" data-v="sepia" title="护眼纸黄">黄</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="mode" data-v="night" title="夜间">夜</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="focus" title="宽屏专注">宽</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="close" aria-label="关闭">✕</button>
      </div>
    </div>
    <div class="ms-rd2-scroll" data-rd2-scroll></div>
    <div class="ms-rd2-foot" data-rd2-foot></div>
  `;const v=document.createElement("div");v.className="ms-rd2-empty",v.setAttribute("data-ms-rd2","empty"),v.style.cssText="max-width:460px;margin:72px auto;padding:28px 24px;border:1px solid var(--line);border-radius:10px;background:var(--surface);text-align:center;",v.innerHTML=`
    <h2 style="margin:0 0 8px;font-size:18px;color:var(--ink);">尚未选择阅读对象</h2>
    <p style="margin:0 0 18px;font-size:13px;color:var(--ink-3);line-height:1.6;">阅读面板支持打开本地/网络书籍章节或网页正文。请先从书架或订阅源选择要阅读的内容。</p>
    <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;">
      <button class="btn btn-primary" type="button" data-rd2-nav="#books">前往书架</button>
      <button class="btn" type="button" data-rd2-nav="#sources">前往订阅源</button>
    </div>
  `,v.addEventListener("click",n=>{const s=n.target.closest("[data-rd2-nav]")?.dataset.rd2Nav;s&&(window.location.hash=s)}),r.appendChild(v),r.appendChild(m),r.appendChild(c);const L=c.querySelector("[data-rd2-title]"),ut=c.querySelector('[data-rd2="back"]'),f=c.querySelector("[data-rd2-scroll]"),x=c.querySelector("[data-rd2-foot]");let h=null,D=1,V="paper",z=!1,U="",g=null,d=null,T=[],C=1,S="one",H=!1,I=null,R=null,$=null;const M=()=>{c.dataset.mode=V,c.classList.toggle("is-focus",z),c.style.setProperty("--ms-rd2-scale",String(D)),ut.hidden=!(h==="book"&&H)},A=()=>(R?.abort(),R=new AbortController,R.signal),tt=(n,i)=>{$&&(clearTimeout($),$=null),h===null&&(V=document.documentElement.getAttribute("data-theme")==="dark"?"night":"paper"),I=document.activeElement instanceof HTMLElement?document.activeElement:null,h=n,H=!1,v.hidden=!0,r.hidden=!1,m.hidden=!1,c.hidden=!1,c.setAttribute("aria-label",i),M(),c.offsetWidth,c.classList.add("is-open"),c.querySelector('[data-rd2="close"]')?.focus()},y=(n=!1)=>{R?.abort(),R=null,h=null,H=!1,c.classList.remove("is-open"),m.hidden=!0;const i=()=>{c.hidden=!0,v.hidden=!1;const s=(window.location.hash||"").split("?")[0]==="#reader";r.hidden=!s,f.innerHTML="",x.innerHTML=""};if(n){$&&clearTimeout($),$=null,i();return}$&&clearTimeout($),$=setTimeout(()=>{$=null,h||i()},240),I&&document.contains(I)&&I.offsetParent!==null&&I.focus()},J=n=>{const i=Z(n);if(!i){b("仅支持 http 或 https 网址阅读","err");return}U=i,g=null,L.textContent=P(i)||"网页阅读",tt("web","网页阅读");const s=A();f.innerHTML=`<div class="ms-rd2-article" role="status"><p class="ms-rd2-fetch">正在抓取并抽取网页正文（${u(P(i))}）…</p></div>`,x.innerHTML="",(async()=>{try{const e=await t.previewWeb(i),a=await vt(t,e.job_id,s);if(s.aborted||h!=="web")return;const o=a.result??{};if(a.status==="failed")K("fail",a.error||"读取失败");else if(o.mode!=="crawled"||!o.text)K("empty","");else{const p=String(o.text);g={title:String(o.title||"(无题)"),text:p,chars:Number(o.word_count||p.length),url:i},L.textContent=g.title,pt()}}catch(e){if(s.aborted||h!=="web")return;K("fail",e instanceof Error?e.message:String(e))}})()},K=(n,i)=>{const s=n==="fail";f.innerHTML=`<div class="ms-rd2-state" role="${s?"alert":"status"}">
      <h2>${s?"没能读出这个网页":"这个网页里没找到正文"}</h2>
      <p class="ms-rd2-meta">${u(s?i||"对方拒绝了请求（需要登录或防爬限制）。":"可能是视频页、PDF，或需要登录才能看的内容。")}</p>
      <div style="display:flex;gap:8px;justify-content:center;margin-top:14px">
        <button class="btn" type="button" data-rd2="again">重试</button>
        <button class="btn" type="button" data-rd2="ext">打开原网页</button>
        <button class="btn btn-primary" type="button" data-rd2="inbox">存入待决区</button>
      </div>
    </div>`,x.innerHTML=""},pt=()=>{if(!g)return;const n=P(g.url),i=ct(g.text,!0).map(s=>`<p class="ms-rd2-web-p">${u(s)}</p>`).join("");f.innerHTML=`<article class="ms-rd2-article">
      <div class="ms-rd2-kicker">
        <span>${u(n)}</span>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="ext">打开原网页 ↗</button>
      </div>
      <h1>${u(g.title)}</h1>
      <p class="ms-rd2-meta">约 ${kt(g.chars)} 分钟 · 提取 ${g.chars.toLocaleString("zh-CN")} 字</p>
      ${i}
    </article>`,x.innerHTML=`
      <button class="btn btn-primary" type="button" data-rd2="save">存入素材库</button>
      <button class="btn" type="button" data-rd2="inbox">存入待决区</button>
      <button class="btn btn-ghost" type="button" data-rd2="copy">复制正文</button>
    `},W=(n,i)=>{const s=n.name||n.title||"(无题)";f.innerHTML=`<div class="ms-rd2-body">
      <p class="ms-rd2-fetch is-err" role="alert">详情获取失败：${u(i)}</p>
      <button class="btn" type="button" data-rd2="retryinfo">重试获取</button>
      <div class="ms-rd2-bk-head" style="margin-top:14px">
        <span class="ms-rd2-cover" style="background:${Y(s)}">${u(s.slice(0,2))}</span>
        <div class="ms-rd2-bk-info">
          <h1>${u(s)}</h1>
          <p class="ms-rd2-meta">${u([n.author,n.kind,n.wordCount].filter(Boolean).join(" · "))}</p>
        </div>
      </div>
    </div>`,x.innerHTML=""},bt=n=>{const i=j(n),s=A();H=!1,M(),f.innerHTML='<div class="ms-rd2-body"><p class="ms-rd2-fetch" role="status">正在读取本地书元数据…</p></div>',x.innerHTML='<span class="ms-rd2-meta">本地书只读取磁盘原文件，入素材库仅记摘录。</span>',t.getLocalBookInfo(i,{signal:s}).then(e=>{if(s.aborted||h!=="book")return;if(!e||e.ok===!1||!e.book){W(n,e?.error||"本地书不存在");return}const a=e.book,o=!!(e.unstructured||a.structure==="fixed"),p=a.title||n.name||n.title||i;d={...n,name:p,author:a.author||n.author,localRule:a.rule||""},L.textContent=p;const w=["本地文件",o?"未识别章节结构":`${e.chapters??0} 章`,a.charset||"",wt(a.chars),`规则 ${a.rule_name||a.rule||"—"}`].filter(Boolean),k=st.map(Q=>`<option value="${Q}"${Q===(a.rule||"")?" selected":""}>${Q}</option>`).join("");f.innerHTML=`<div class="ms-rd2-body">
          ${e.file_ok===!1?`<p class="ms-rd2-fetch is-err" role="alert">原文件已不可读（可能被移动或删除）：${u(a.path||"")}</p>`:""}
          <div class="ms-rd2-bk-head">
            <span class="ms-rd2-cover" style="background:${Y(String(a.id||i))}">${u(p.slice(0,2))}</span>
            <div class="ms-rd2-bk-info">
              <h1>${u(p)}</h1>
              <p class="ms-rd2-meta">${u(w.join(" · "))}${a.author?`<br>作者：${u(a.author)}`:""}</p>
              <p class="ms-rd2-path" title="${u(a.path||"")}">${u(a.path||"")}</p>
            </div>
          </div>
          ${o?'<p class="ms-rd2-meta">未识别出章节标题（正文按定长切块），可换规则重解析或继续按块阅读。</p>':""}
          <div class="ms-rd2-sec-head">
            <h2>目录</h2>
            <div style="display:flex;gap:6px;align-items:center">
              <select class="input" data-rd2-rule aria-label="章节规则">${k}</select>
              <button class="btn btn-sm" type="button" data-rd2="reparse">换规则重解析</button>
            </div>
          </div>
          <div class="ms-rd2-toc" data-rd2-toc>
            <button class="btn btn-primary" type="button" data-rd2="loadtoc">开始阅读 · 取目录</button>
          </div>
        </div>`}).catch(e=>{s.aborted||h!=="book"||W(n,e instanceof Error?e.message:String(e))})},mt=n=>{const i=A(),s=Date.now();H=!1,M();const e=n.originName||n.origin||"源";f.innerHTML=`<div class="ms-rd2-body"><p class="ms-rd2-fetch" role="status">正在从「${u(e)}」获取详情…</p></div>`,x.innerHTML='<span class="ms-rd2-meta">详情获取后可按需取目录阅读。</span>',t.getNetworkBookInfo(n.origin||"",n.bookUrl||"",{signal:i}).then(a=>{if(i.aborted||h!=="book")return;const o=a?.ok&&a.info?a.info:null;if(!o){W(n,a?.error||"该源未返回详情（可能规则失效或超时）");return}const p=Math.max(0,Date.now()-s),w=o.name||n.name||n.title||"(无题)",k={...n,name:w,author:o.author||n.author,kind:o.kind||n.kind,wordCount:o.wordCount||n.wordCount,lastChapter:o.lastChapter||n.lastChapter,intro:o.intro||n.intro};d=k,L.textContent=w,f.innerHTML=`<div class="ms-rd2-body">
          <p class="ms-rd2-fetch">详情已获取（${(p/1e3).toFixed(1)}s · 来自「${u(e)}」）</p>
          <div class="ms-rd2-bk-head">
            <span class="ms-rd2-cover" style="background:${Y(w)}">${u(w.slice(0,2))}</span>
            <div class="ms-rd2-bk-info">
              <h1>${u(w)}</h1>
              <p class="ms-rd2-meta">${u([k.author,k.kind,k.wordCount].filter(Boolean).join(" · "))}${k.lastChapter?`<br>最新：${u(k.lastChapter)}`:""}</p>
              <span class="badge">来源：${u(e)}</span>
            </div>
          </div>
          ${k.intro?`<p class="ms-rd2-intro">${u(k.intro)}</p>`:""}
          <div class="ms-rd2-sec-head"><h2>目录</h2><span class="ms-rd2-meta">按需拉取</span></div>
          <div class="ms-rd2-toc" data-rd2-toc>
            <button class="btn btn-primary" type="button" data-rd2="loadtoc">开始阅读 · 取目录</button>
          </div>
        </div>`,x.innerHTML='<span class="ms-rd2-meta">点章节先读，再决定入不入素材库。</span>'}).catch(a=>{i.aborted||h!=="book"||W(n,a instanceof Error?a.message:String(a))})},q=()=>{d&&(B(d)?bt(d):mt(d))},ft=()=>{if(!d)return;const n=f.querySelector("[data-rd2-toc]");n&&(n.innerHTML='<p class="ms-rd2-meta">正在取目录…</p>');const i=A();(B(d)?t.getLocalToc(j(d),{signal:i}):t.getNetworkToc(d.origin||"",d.bookUrl||"",{signal:i})).then(e=>{const a=f.querySelector("[data-rd2-toc]");if(!a||i.aborted||h!=="book")return;if(!e||e.status==="absent"){a.innerHTML='<p class="ms-rd2-meta">引擎未就绪，目录读取失败。<button class="btn btn-sm" type="button" data-rd2="loadtoc">重试</button></p>';return}const o=(e.chapters??[]).slice(0,200);if(!o.length){a.innerHTML='<p class="ms-rd2-meta">未解析出目录。</p>';return}T=o,a.innerHTML=o.map((p,w)=>`<button class="ms-rd2-toc-btn" type="button" data-rd2="chapter" data-n="${w+1}"><span class="ms-rd2-toc-n">${w+1}</span><span>${u(p.title||"(无题)")}</span></button>`).join("")}).catch(e=>{const a=f.querySelector("[data-rd2-toc]");a&&!i.aborted&&(a.innerHTML=`<p class="ms-rd2-meta">目录读取失败：${u(e instanceof Error?e.message:String(e))} <button class="btn btn-sm" type="button" data-rd2="loadtoc">重试</button></p>`)})},X=async n=>{if(!d)return;const i=T[n-1];if(!i||!i.url){b("缺章节地址，请返回目录重选","err");return}const s=A();try{const e=B(d)?await t.getLocalChapter(j(d),lt(i,n),{signal:s}):await t.getNetworkChapter(d.origin||"",d.bookUrl||"",i.url,{signal:s});if(s.aborted||h!=="book")return;if(!e||e.ok===!1||e.status==="absent"){b(`取章失败：${e?.error||"引擎未就绪或原文件不可读"}`,"err");return}C=n,H=!0;const a=i.title||e.title||`第 ${n} 章`;L.textContent=a,M();const o=ct(e.content||"",!1).map(p=>`<p class="ms-rd2-p">${u(p)}</p>`).join("");f.innerHTML=`<article class="ms-rd2-article">
        <p class="ms-rd2-kicker">${u(`${d.name||d.title||""} · 第 ${n} 章`)}</p>
        <h1>${u(a)}</h1>
        ${o}
        ${e.truncated?`<p class="ms-rd2-meta">正文过长，已截断至 ${(e.chars??0).toLocaleString("zh-CN")} 字。</p>`:""}
      </article>`,f.scrollTop=0,x.innerHTML=`
        <button class="btn" type="button" data-rd2="prev"${n<=1?" disabled":""}>上一章</button>
        <button class="btn" type="button" data-rd2="next"${n>=T.length?" disabled":""}>下一章</button>
        <span class="ms-rd2-spacer"></span>
        <div class="ms-rd2-seg" role="group" aria-label="入库范围">
          <button type="button" data-rd2="range" data-v="one" aria-pressed="${S==="one"}">本章</button>
          <button type="button" data-rd2="range" data-v="l5" aria-pressed="${S==="l5"}">后 5 章</button>
          <button type="button" data-rd2="range" data-v="l10" aria-pressed="${S==="l10"}">后 10 章</button>
        </div>
        <button class="btn btn-primary" type="button" data-rd2="ingest">选章入素材库</button>
      `}catch(e){s.aborted||b(`取章失败：${e instanceof Error?e.message:String(e)}`,"err")}},et=n=>{d={...n},T=[],C=1,S="one",L.textContent=n.name||n.title||"书籍阅读",tt("book","书籍阅读"),q()},nt=n=>{const i=n.target.closest("[data-rd2]");if(!i)return;const s=i.dataset.rd2;if(s==="close"){y();return}if(s==="back"){q();return}if(s==="fs"){D=xt(D,Number(i.dataset.d||0)),M();return}if(s==="mode"){const e=i.dataset.v;V=e==="sepia"||e==="night"?e:"paper",M();return}if(s==="focus"){z=!z,M();return}if(s==="again"&&U){J(U);return}if(s==="ext"){const e=Z(U);if(!e){b("非法的外部链接协议","err");return}window.open(e,"_blank","noopener,noreferrer")||b("浏览器拦截了新窗口","info");return}if(s==="inbox"&&U){t.sendWebToInbox(U).then(()=>{y(),O("reader-inbox"),b("已放入待决区，稍后在素材库确认","ok")}).catch(e=>b(`入待决区失败：${e instanceof Error?e.message:String(e)}`,"err"));return}if(s==="save"&&g){const e=g;(async()=>{if(await Lt("存入素材库？",`「${e.title}」· 来自 ${P(e.url)} · 约 ${e.chars} 字。存入后可在素材库复用。`,"存入"))try{await t.adoptWeb({url:e.url,title:e.title,text:e.text,word_count:e.chars}),y(),O("reader-web-save"),b("已存入素材库","ok")}catch(o){b(`入库失败：${o instanceof Error?o.message:String(o)}`,"err")}})();return}if(s==="copy"&&g){const e=`${g.title}

${g.text}`;navigator.clipboard?.writeText?navigator.clipboard.writeText(e).then(()=>b("已复制正文","ok")).catch(()=>b("复制失败：浏览器未授权","err")):b("复制失败：浏览器不支持剪贴板 API","err");return}if(s==="retryinfo"){q();return}if(s==="loadtoc"){ft();return}if(s==="chapter"){X(Number(i.dataset.n||1));return}if(s==="prev"){X(Math.max(1,C-1));return}if(s==="next"){X(Math.min(T.length||C+1,C+1));return}if(s==="range"){const e=i.dataset.v;S=e==="l5"||e==="l10"?e:"one",c.querySelectorAll('[data-rd2="range"]').forEach(a=>{a.setAttribute("aria-pressed",String(a.dataset.v===S))});return}if(s==="reparse"&&d&&B(d)){const a=f.querySelector("[data-rd2-rule]")?.value||st[0];t.reparseLocalBook(j(d),a).then(o=>{const p=o.book??{};b(`已按 ${p.rule_name||a} 重解析 · ${p.structure==="fixed"?"未识别章节结构":`${p.chapters??0} 章`}`,"ok"),T=[],q()}).catch(o=>b(`重解析失败：${o instanceof Error?o.message:String(o)}`,"err"));return}if(s==="ingest"&&d){const e=Ct(T,C,S);if(B(d)){const a=e.map((o,p)=>lt(o,C+p)).filter(o=>o>=1);if(!a.length){b("缺章节号，请回目录重选","err");return}t.ingestLocalChapters({id:j(d),chapters:a,book:{name:d.name||d.title||""}}).then(o=>{dt(o.job_id),O("reader-local-ingest"),y()}).catch(o=>b(`提交失败：${o instanceof Error?o.message:String(o)}`,"err"))}else{const a=e.filter(o=>!!o.url).map((o,p)=>({url:String(o.url),index:C+p,title:String(o.title||`第 ${C+p} 章`)}));if(!a.length){b("缺章节地址，请回目录重选","err");return}t.ingestNetworkChapters({sourceUrl:d.origin||"",bookUrl:d.bookUrl||"",book:{name:d.name||d.title||"",author:d.author||""},chapters:a}).then(o=>{dt(o.job_id),O("reader-network-ingest"),y()}).catch(o=>b(`提交失败：${o instanceof Error?o.message:String(o)}`,"err"))}}},rt=()=>y(),at=n=>{n.isComposing||!h||c.hidden||n.key==="Escape"&&y()},ot=()=>{if(/[?&]legacy_reader=(1|true)\b/i.test(window.location.hash)){F.destroy();return}h&&y(!0)};c.addEventListener("click",nt),m.addEventListener("click",rt),document.addEventListener("keydown",at),window.addEventListener("hashchange",ot);const F={openWeb:J,openBook:et,close:y,destroy(){y(!0),c.removeEventListener("click",nt),m.removeEventListener("click",rt),document.removeEventListener("keydown",at),window.removeEventListener("hashchange",ot),v.remove(),m.remove(),c.remove();for(const n of l)n.classList.remove("ms-rd2-legacy-hidden");_===F&&(_=null)}},G=window;return G.VAPI&&typeof G.VAPI=="object"&&(G.VAPI.reader={openWeb:J,openBook:et,close:y}),_=F,F}export{Mt as default,Mt as mountReaderView};
