import{p as S,e as c,g as q,s as b,o as T,w as L,k as N}from"../app.js";function M(t){const n=t??null,i=n?.editorial??n,r=Array.isArray(i?.annotations)?i.annotations:Array.isArray(n?.annotations)?n.annotations:[],s=i?.slop_score??n?.slop_score;return{annotations:r,slopScore:typeof s=="number"?s:null,roleStatus:i?.role_status??n?.role_status??{}}}function B(t){const n=Object.entries(t??{});if(n.length===0)return{degraded:!1,label:"",text:"对抗编审已完成。"};const i=n.map(([a,l])=>l.status==="failed"?`${a} 失败`:l.status==="skipped_no_ai"||l.source==="none"?`${a} 未走 AI`:l.source==="deterministic"?`${a} 规则检查`:l.source==="hybrid"?`${a} 混合`:`${a} 模型`),r=n.some(([,a])=>a.status==="failed"||a.status==="skipped_no_ai"||a.source==="none"||a.source==="deterministic"),s=i.join(" · ");return{degraded:r,label:s,text:r?`编审完成（未做对抗模型审校：${s}）。`:`对抗编审已完成（${s}）。`}}function J(t){return`/media/${String(t).split("/").filter(i=>i.length>0).map(i=>encodeURIComponent(i)).join("/")}`}function j(t){return encodeURIComponent(t)}function R(t,n){return q(`/api/article/citations?article=${j(t)}`,{abortKey:"article:citations",...n})}function U(t,n){return q(`/api/editorial/latest?article=${j(t)}`,{abortKey:"article:editorial-latest",...n})}async function X(t,n={},i){const{wait:r=!1,...s}=n,a=await S("/api/action/editorial_review",{confirm:!0,article:t,...s},i);return r&&typeof a.job_id=="string"?L(a.job_id):a}function D(t,n,i,r){return S("/api/editorial/resolve",{confirm:!0,article:t,id:n,resolution:i},r)}function I(t,n){return q(`/api/xhs_deck?article=${j(t)}`,{abortKey:"article:xhs-deck",...n})}function K(t,n={},i){return S("/api/xhs_deck/build",{confirm:!0,article:t,...n},i)}async function O(t,n={},i){const{wait:r=!1,...s}=n,a=await S("/api/xhs_deck/render",{confirm:!0,article:t,...s},i);return r&&typeof a.job_id=="string"?L(a.job_id):a}function V(t,n,i={},r){return S("/api/xhs_deck/render_slide",{confirm:!0,article:t,slide_id:n,...i},r)}function z(t,n){return q(`/api/video/status?article=${j(t)}`,{abortKey:"article:video-status",...n})}async function G(t,n={},i){const{wait:r=!1,...s}=n,a=await S("/api/action/video_render",{confirm:!0,article:t,...s},i);return r&&typeof a.job_id=="string"?L(a.job_id):a}function Q(t,n={},i){return S("/api/video/attach",{confirm:!0,article:t,...n},i)}function W(t){if(typeof t!="number"||!Number.isFinite(t)||t<0)return"";const n=Math.floor(t/60),i=Math.floor(t%60);return`${n}:${String(i).padStart(2,"0")}`}function Y(t){const n=Array.isArray(t.citations)?t.citations:[],i=typeof t.broken_count=="number"?t.broken_count:0;return(i>0?`<p class="badge warn">未解析引用 ${i} 条（正文令牌在 frontmatter.sources 与素材库中都找不到）</p>`:"")+(n.length?n.map(s=>{const a=W(s.timestamp_s),l=s.span?`<code>#${c(s.span)}</code>`:"",g=s.excerpt?`<div class="action-hint">${c(s.excerpt)}</div>`:"",$=/^https?:\/\//i.test(String(s.url??"").trim())?String(s.url).trim():"",y=$?`<a class="badge" href="${c($)}" target="_blank" rel="noopener noreferrer">外链</a>`:"";return`<div class="annot-row">
                <div class="annot-meta">
                  <span class="badge ${s.resolved?"pass":"warn"}">${c(s.token)}</span>
                  ${l}
                  <b>${c(s.title||s.src_id)}</b>
                  ${a?`<span class="badge queued">${c(a)}</span>`:""}
                  ${s.line>0?`<span class="muted">第 ${s.line} 行</span>`:""}
                  ${y}
                  ${s.line>0?`<button class="btn btn-ghost" type="button" data-ed-jump="${s.line}" style="margin-left:auto">跳转第 ${s.line} 行</button>`:""}
                </div>
                ${g}
              </div>`}).join(""):'<p class="action-hint">正文暂无 [@src_id] / [@vid_id#mm:ss] 引用。</p>')}function P(t,n,i={}){if(!t||!n)return()=>{};let r=!1,s=[];t.innerHTML=`
    <div class="action-group" id="ed-board-group">
      <div class="action-row">
        <h3 class="action-title">编审委员会</h3>
        <span class="badge queued" id="ed-board-slop" hidden></span>
        <button class="btn btn-primary" id="ed-board-run" type="button" style="margin-left:auto">发起对抗编审</button>
      </div>
      <p class="action-hint" id="ed-board-status">三角色并行审校（结构/事实/读者视角），输出可裁决批注与 Slop 评分。</p>
      <div id="ed-board-list"></div>
    </div>
    <div class="action-group" id="ed-cite-group">
      <div class="action-row">
        <h3 class="action-title">引用卡</h3>
        <button class="btn btn-ghost" id="ed-cite-refresh" type="button" style="margin-left:auto">刷新</button>
      </div>
      <div id="ed-cite-list"><p class="action-hint">加载中…</p></div>
    </div>
  `;const a=t.querySelector("#ed-board-run"),l=t.querySelector("#ed-board-status"),g=t.querySelector("#ed-board-slop"),$=t.querySelector("#ed-board-list"),y=t.querySelector("#ed-cite-list"),w=t.querySelector("#ed-cite-refresh");let A=[];const C=o=>{if(r||!$||!g||!l)return;const{annotations:u,slopScore:h,roleStatus:e}=M(o);A=u,h!==null?(g.hidden=!1,g.textContent=`Slop ${h}`,g.className=`badge ${h>=60?"fail":h>=30?"warn":"pass"}`):g.hidden=!0;const d=B(e),m=Object.keys(e).length>0?`<p class="${d.degraded?"badge warn":"action-hint"}" role="status">编审来源：${c(d.label)}</p>`:"";if(!o.exists&&u.length===0){$.innerHTML=m+'<p class="action-hint">暂无编审记录，点击「发起对抗编审」开始。</p>';return}const v=o.stale?'<p class="badge warn" role="status">正文已修改，当前编审结果可能过期</p>':"",f=d.degraded?'<p class="action-hint">本轮未产出批注（未做对抗模型审校——来源见上）。</p>':'<p class="action-hint">本轮编审未发现问题。</p>';$.innerHTML=m+v+(u.length?u.map((p,E)=>{const k=String(p.resolution??"open"),H=p.line_start===p.line_end?`第 ${p.line_start} 行`:`第 ${p.line_start}–${p.line_end} 行`,F=p.suggested_replacement?`<div class="action-hint">建议改写：<code>${c(p.suggested_replacement)}</code></div>`:"";return`<div class="annot-row" data-ed-idx="${E}">
                <div class="annot-meta">
                  <span class="badge">${c(p.role||"reviewer")}</span>
                  <b>${c(H)}</b>
                  <span class="badge ${k==="accepted"?"pass":k==="rejected"?"fail":"queued"}">${c(k)}</span>
                </div>
                <div>${c(p.comment)}</div>
                ${F}
                <div class="annot-ops">
                  ${p.line_start?`<button class="btn btn-ghost" type="button" data-ed-jump="${p.line_start}">定位</button>`:""}
                  ${p.suggested_replacement?`<button class="btn btn-primary" type="button" data-ed-apply="${c(p.id)}">应用建议</button>`:""}
                  <button class="btn" type="button" data-ed-res="accepted" data-ed-id="${c(p.id)}">采纳</button>
                  <button class="btn" type="button" data-ed-res="rejected" data-ed-id="${c(p.id)}">拒绝</button>
                  <button class="btn btn-ghost" type="button" data-ed-res="dismissed" data-ed-id="${c(p.id)}">忽略</button>
                </div>
              </div>`}).join(""):f)},_=o=>{r||!y||(y.innerHTML=Y(o))},x=async()=>{try{const[o,u]=await Promise.all([U(n),R(n)]);return C(o),_(u),o}catch(o){return N(o)||!r&&l&&(l.textContent=`加载失败：${o instanceof Error?o.message:String(o)}`),null}};return a&&(a.onclick=async()=>{a.disabled=!0,l&&(l.textContent="正在执行三角色对抗编审…");try{if(await X(n,{wait:!0}),!r){const o=await x(),u=B(M(o).roleStatus);l&&(l.textContent=u.text),b(u.text,u.degraded?"info":"ok")}}catch(o){if(!r){const u=o instanceof Error?o.message:String(o);l&&(l.textContent=`编审失败：${u}`),b(`编审失败：${u}`,"err")}}finally{r||(a.disabled=!1)}}),w&&(w.onclick=()=>{R(n).then(_).catch(()=>{})}),t.onclick=async o=>{const u=o.target;if(!u)return;const h=u.closest("[data-ed-jump]");if(h&&i.onJumpLine){const m=Number(h.getAttribute("data-ed-jump")||0);m>0&&i.onJumpLine(m);return}const e=u.closest("[data-ed-res]");if(e){const m=e.getAttribute("data-ed-id")||"",v=e.getAttribute("data-ed-res");e.disabled=!0;try{await D(n,m,v),await x()}catch(f){b(`裁决失败：${f instanceof Error?f.message:String(f)}`,"err")}finally{e.disabled=!1}return}const d=u.closest("[data-ed-apply]");if(d&&i.onApplyAnnotation){const m=d.getAttribute("data-ed-apply")||"",v=A.find(f=>f.id===m);if(v){d.disabled=!0;try{await i.onApplyAnnotation(v),b("已应用编审建议","ok")}catch(f){b(`应用失败：${f instanceof Error?f.message:String(f)}`,"err")}finally{d.disabled=!1}}}},s.push(T("editorial.reviewer_done",o=>{r||String(o.article??"")!==n||l&&(l.textContent=`角色 ${String(o.role??"")} 审校完成…`)}),T("editorial.done",o=>{r||String(o.article??"")!==n||x()})),x(),()=>{r=!0;for(const o of s)o();s=[]}}function tt(t,n){if(!t||!n)return()=>{};let i=!1;t.innerHTML=`
    <div class="action-group" id="mm-xhs-group">
      <div class="action-row">
        <h3 class="action-title">小红书 3:4 图卡 Deck</h3>
        <select class="input" id="mm-xhs-mode" aria-label="生成模式" style="width:auto">
          <option value="deterministic">确定性拆卡</option>
          <option value="ai">AI 拆卡</option>
        </select>
        <select class="input" id="mm-xhs-theme" aria-label="视觉主题" style="width:auto">
          <option value="lapis">lapis</option>
          <option value="warm">warm</option>
          <option value="ink">ink</option>
        </select>
      </div>
      <div class="action-row" style="margin-top:8px">
        <button class="btn" id="mm-xhs-build" type="button">生成/重建大纲</button>
        <button class="btn btn-primary" id="mm-xhs-render" type="button">批量渲染 3:4 图卡</button>
      </div>
      <p class="action-hint" id="mm-xhs-status">读取中…</p>
      <div id="mm-xhs-slides" class="vgrid"></div>
    </div>
    <div class="action-group" id="mm-video-group">
      <div class="action-row">
        <h3 class="action-title">确定性讲解视频</h3>
        <select class="input" id="mm-vid-ratio" aria-label="视频画幅" style="width:auto">
          <option value="16:9">16:9 横屏</option>
          <option value="9:16">9:16 竖屏</option>
        </select>
        <select class="input" id="mm-vid-theme" aria-label="视频主题" style="width:auto">
          <option value="lapis">lapis</option>
          <option value="warm">warm</option>
          <option value="ink">ink</option>
        </select>
      </div>
      <div class="action-row" style="margin-top:8px">
        <button class="btn btn-primary" id="mm-vid-render" type="button">合成讲解视频</button>
        <button class="btn" id="mm-vid-attach" type="button" hidden>绑定到文章 (frontmatter.media)</button>
      </div>
      <p class="action-hint" id="mm-vid-status">读取中…</p>
      <div id="mm-vid-preview"></div>
    </div>
  `;const r=t.querySelector("#mm-xhs-status"),s=t.querySelector("#mm-xhs-slides"),a=t.querySelector("#mm-xhs-mode"),l=t.querySelector("#mm-xhs-theme"),g=t.querySelector("#mm-xhs-build"),$=t.querySelector("#mm-xhs-render"),y=t.querySelector("#mm-vid-status"),w=t.querySelector("#mm-vid-preview"),A=t.querySelector("#mm-vid-ratio"),C=t.querySelector("#mm-vid-theme"),_=t.querySelector("#mm-vid-render"),x=t.querySelector("#mm-vid-attach"),o=e=>{if(i||!r||!s)return;if(!e.exists&&(!e.slides||!e.slides.length)){r.textContent="尚未生成图卡大纲，点击「生成/重建大纲」。",s.innerHTML="";return}const d=Array.isArray(e.slides)?e.slides:[],m=e.slide_overflow===!0||typeof e.slide_hard_max=="number"&&d.length>e.slide_hard_max,v=m?` · ⚠ 超小红书单帖上限（${e.slide_hard_max??18} 张），导出前请精选`:"";r.textContent=`共 ${d.length} 张图卡（比例 3:4）${v}`,r.classList.toggle("badge",m),r.classList.toggle("warn",m),s.innerHTML=d.map(f=>{const p=String(f.slide_id??""),E=String(f.title??p),k=typeof f.png_url=="string"?f.png_url:"",H=!!f.overflow_warn;return`<div class="annot-row">
          <div class="annot-meta">
            <b>${c(E)}</b>
            ${H?'<span class="badge warn">字数溢出</span>':""}
            <button class="btn btn-ghost" type="button" data-xhs-slide="${c(p)}" style="margin-left:auto">重绘单卡</button>
          </div>
          ${k?`<img src="${c(k)}" alt="${c(E)}" style="max-width:180px;border-radius:6px;margin-top:6px">`:'<p class="action-hint">尚未渲染 PNG</p>'}
        </div>`}).join("")},u=e=>{if(i||!y||!w||!x)return;const d=!!e.mp4_exists;if(x.hidden=!d,!e.exists&&!d){y.textContent="尚未生成讲解视频，点击「合成讲解视频」开始。",w.innerHTML="";return}const m=typeof e.duration_sec=="number"?`${e.duration_sec.toFixed(1)}s`:"";if(y.textContent=d?`视频已生成 ${m?`· 时长 ${m}`:""}`:"已存在分镜，尚未合成 MP4。",d&&e.mp4_path){const v=J(e.mp4_path);w.innerHTML=`<video controls preload="metadata" src="${c(v)}" style="width:100%;max-width:420px;border-radius:8px;margin-top:8px"></video>`}else w.innerHTML=""},h=async()=>{try{const[e,d]=await Promise.all([I(n),z(n)]);o(e),u(d)}catch(e){if(N(e))return;const d=e instanceof Error?e.message:String(e);!i&&r&&(r.textContent=`加载失败：${d}`)}};return g&&(g.onclick=async()=>{g.disabled=!0;try{const e=await K(n,{mode:a?.value||"deterministic",theme:l?.value||"lapis"});o({ok:!0,exists:!0,article:n,deck:e.deck??null,slides:Array.isArray(e.slides)?e.slides:[],slide_count:typeof e.slide_count=="number"?e.slide_count:void 0,slide_hard_max:typeof e.slide_hard_max=="number"?e.slide_hard_max:void 0,slide_overflow:e.slide_overflow===!0}),b("图卡大纲已生成","ok")}catch(e){b(`生成大纲失败：${e instanceof Error?e.message:String(e)}`,"err")}finally{i||(g.disabled=!1)}}),$&&($.onclick=async()=>{$.disabled=!0,r&&(r.textContent="正在批量渲染 3:4 图卡…");try{await O(n,{theme:l?.value||"lapis",wait:!0}),b("图卡批量渲染完成","ok"),await h()}catch(e){b(`渲染失败：${e instanceof Error?e.message:String(e)}`,"err")}finally{i||($.disabled=!1)}}),s&&(s.onclick=async e=>{const d=e.target?.closest("[data-xhs-slide]");if(!d)return;const m=d.getAttribute("data-xhs-slide")||"";d.disabled=!0;try{await V(n,m),b(`单卡 ${m} 重绘完成`,"ok"),await h()}catch(v){b(`重绘失败：${v instanceof Error?v.message:String(v)}`,"err")}finally{i||(d.disabled=!1)}}),_&&(_.onclick=async()=>{_.disabled=!0,y&&(y.textContent="正在合成讲解视频（TTS + 帧渲染 + FFmpeg）…");try{await G(n,{ratio:A?.value||"16:9",theme:C?.value||"lapis",wait:!0}),b("讲解视频合成完成","ok"),await h()}catch(e){const d=e instanceof Error?e.message:String(e);y&&(y.textContent=`合成失败：${d}`),b(`合成失败：${d}`,"err")}finally{i||(_.disabled=!1)}}),x&&(x.onclick=async()=>{x.disabled=!0;try{await Q(n,{add_chapters:!0}),b("已绑定视频到文章 frontmatter.media","ok")}catch(e){b(`绑定失败：${e instanceof Error?e.message:String(e)}`,"err")}finally{i||(x.disabled=!1)}}),h(),()=>{i=!0}}export{Q as attachVideoToArticle,K as buildXhsDeck,Y as citationsHtml,R as fetchCitations,U as fetchEditorialLatest,z as fetchVideoStatus,I as fetchXhsDeck,W as fmtTs,J as mediaUrl,P as mountEditorialPanel,tt as mountMultimodalPanel,M as normalizeEditorial,O as renderXhsDeck,V as renderXhsSlide,D as resolveEditorialAnnotation,X as startEditorialReview,G as startVideoRender,B as summarizeEditorialRun};
