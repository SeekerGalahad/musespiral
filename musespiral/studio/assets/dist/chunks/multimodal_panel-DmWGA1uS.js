import{p as S,g as k,s as m,o as C,w as E,e as c}from"../app.js";function A(e){return encodeURIComponent(e)}function L(e,n){return k(`/api/article/citations?article=${A(e)}`,{abortKey:"article:citations",...n})}function H(e,n){return k(`/api/editorial/latest?article=${A(e)}`,{abortKey:"article:editorial-latest",...n})}async function M(e,n={},r){const{wait:a=!1,...p}=n,l=await S("/api/action/editorial_review",{confirm:!0,article:e,...p},r);return a&&typeof l.job_id=="string"?E(l.job_id):l}function B(e,n,r,a){return S("/api/editorial/resolve",{confirm:!0,article:e,id:n,resolution:r},a)}function R(e,n){return k(`/api/xhs_deck?article=${A(e)}`,{abortKey:"article:xhs-deck",...n})}function J(e,n={},r){return S("/api/xhs_deck/build",{confirm:!0,article:e,...n},r)}async function N(e,n={},r){const{wait:a=!1,...p}=n,l=await S("/api/xhs_deck/render",{confirm:!0,article:e,...p},r);return a&&typeof l.job_id=="string"?E(l.job_id):l}function X(e,n,r={},a){return S("/api/xhs_deck/render_slide",{confirm:!0,article:e,slide_id:n,...r},a)}function D(e,n){return k(`/api/video/status?article=${A(e)}`,{abortKey:"article:video-status",...n})}async function F(e,n={},r){const{wait:a=!1,...p}=n,l=await S("/api/action/video_render",{confirm:!0,article:e,...p},r);return a&&typeof l.job_id=="string"?E(l.job_id):l}function K(e,n={},r){return S("/api/video/attach",{confirm:!0,article:e,...n},r)}function I(e,n,r={}){if(!e||!n)return()=>{};let a=!1,p=[];e.innerHTML=`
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
  `;const l=e.querySelector("#ed-board-run"),b=e.querySelector("#ed-board-status"),y=e.querySelector("#ed-board-slop"),w=e.querySelector("#ed-board-list"),h=e.querySelector("#ed-cite-list"),x=e.querySelector("#ed-cite-refresh");let _=[];const q=s=>{if(a||!w||!y||!b)return;const d=Array.isArray(s.annotations)?s.annotations:[];if(_=d,typeof s.slop_score=="number"?(y.hidden=!1,y.textContent=`Slop ${s.slop_score}`,y.className=`badge ${s.slop_score>=60?"fail":s.slop_score>=30?"warn":"pass"}`):y.hidden=!0,!s.exists&&d.length===0){w.innerHTML='<p class="action-hint">暂无编审记录，点击「发起对抗编审」开始。</p>';return}const v=s.stale?'<p class="badge warn" role="status">正文已修改，当前编审结果可能过期</p>':"";w.innerHTML=v+(d.length?d.map((t,i)=>{const o=String(t.resolution??"open"),u=t.line_start===t.line_end?`第 ${t.line_start} 行`:`第 ${t.line_start}–${t.line_end} 行`,f=t.suggested_replacement?`<div class="action-hint">建议改写：<code>${c(t.suggested_replacement)}</code></div>`:"";return`<div class="annot-row" data-ed-idx="${i}">
                <div class="annot-meta">
                  <span class="badge">${c(t.role||"reviewer")}</span>
                  <b>${c(u)}</b>
                  <span class="badge ${o==="accepted"?"pass":o==="rejected"?"fail":"queued"}">${c(o)}</span>
                </div>
                <div>${c(t.comment)}</div>
                ${f}
                <div class="annot-ops">
                  ${t.line_start?`<button class="btn btn-ghost" type="button" data-ed-jump="${t.line_start}">定位</button>`:""}
                  ${t.suggested_replacement?`<button class="btn btn-primary" type="button" data-ed-apply="${c(t.id)}">应用建议</button>`:""}
                  <button class="btn" type="button" data-ed-res="accepted" data-ed-id="${c(t.id)}">采纳</button>
                  <button class="btn" type="button" data-ed-res="rejected" data-ed-id="${c(t.id)}">拒绝</button>
                  <button class="btn btn-ghost" type="button" data-ed-res="dismissed" data-ed-id="${c(t.id)}">忽略</button>
                </div>
              </div>`}).join(""):'<p class="action-hint">本轮编审未发现问题。</p>')},$=s=>{if(a||!h)return;const d=Array.isArray(s.citations)?s.citations:[],v=Array.isArray(s.unresolved)?s.unresolved:[],t=v.length?`<p class="badge warn">未解析引用：${v.map(i=>c(i)).join("、")}</p>`:"";h.innerHTML=t+(d.length?d.map(i=>{const o=Array.isArray(i.lines)&&i.lines.length?`第 ${i.lines.join(", ")} 行`:"",u=Array.isArray(i.lines)&&i.lines.length?i.lines[0]:0;return`<div class="annot-row">
                <div class="annot-meta">
                  <span class="badge ${i.resolved?"pass":"warn"}">${c(i.key)}</span>
                  <b>${c(i.title||i.material_id)}</b>
                  ${i.timestamp?`<span class="badge queued">${c(i.timestamp)}</span>`:""}
                  <span class="muted">${c(o)}</span>
                  ${u?`<button class="btn btn-ghost" type="button" data-ed-jump="${u}" style="margin-left:auto">跳转</button>`:""}
                </div>
              </div>`}).join(""):'<p class="action-hint">正文暂无 [@src_id] / [@vid_id#mm:ss] 引用。</p>')},g=async()=>{try{const[s,d]=await Promise.all([H(n),L(n)]);q(s),$(d)}catch(s){!a&&b&&(b.textContent=`加载失败：${s instanceof Error?s.message:String(s)}`)}};return l&&(l.onclick=async()=>{l.disabled=!0,b&&(b.textContent="正在执行三角色对抗编审…");try{await M(n,{wait:!0}),a||(b&&(b.textContent="编审完成。"),m("对抗编审已完成","ok"),await g())}catch(s){if(!a){const d=s instanceof Error?s.message:String(s);b&&(b.textContent=`编审失败：${d}`),m(`编审失败：${d}`,"err")}}finally{a||(l.disabled=!1)}}),x&&(x.onclick=()=>{L(n).then($).catch(()=>{})}),e.onclick=async s=>{const d=s.target;if(!d)return;const v=d.closest("[data-ed-jump]");if(v&&r.onJumpLine){const o=Number(v.getAttribute("data-ed-jump")||0);o>0&&r.onJumpLine(o);return}const t=d.closest("[data-ed-res]");if(t){const o=t.getAttribute("data-ed-id")||"",u=t.getAttribute("data-ed-res");t.disabled=!0;try{await B(n,o,u),await g()}catch(f){m(`裁决失败：${f instanceof Error?f.message:String(f)}`,"err")}finally{t.disabled=!1}return}const i=d.closest("[data-ed-apply]");if(i&&r.onApplyAnnotation){const o=i.getAttribute("data-ed-id")||"",u=_.find(f=>f.id===o);if(u){i.disabled=!0;try{await r.onApplyAnnotation(u),m("已应用编审建议","ok")}catch(f){m(`应用失败：${f instanceof Error?f.message:String(f)}`,"err")}finally{i.disabled=!1}}}},p.push(C("editorial.reviewer_done",s=>{a||String(s.article??"")!==n||b&&(b.textContent=`角色 ${String(s.role??"")} 审校完成…`)}),C("editorial.done",s=>{a||String(s.article??"")!==n||g()})),g(),()=>{a=!0;for(const s of p)s();p=[]}}function U(e,n){if(!e||!n)return()=>{};let r=!1;e.innerHTML=`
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
  `;const a=e.querySelector("#mm-xhs-status"),p=e.querySelector("#mm-xhs-slides"),l=e.querySelector("#mm-xhs-mode"),b=e.querySelector("#mm-xhs-theme"),y=e.querySelector("#mm-xhs-build"),w=e.querySelector("#mm-xhs-render"),h=e.querySelector("#mm-vid-status"),x=e.querySelector("#mm-vid-preview"),_=e.querySelector("#mm-vid-ratio"),q=e.querySelector("#mm-vid-theme"),$=e.querySelector("#mm-vid-render"),g=e.querySelector("#mm-vid-attach"),s=t=>{if(r||!a||!p)return;if(!t.exists&&(!t.slides||!t.slides.length)){a.textContent="尚未生成图卡大纲，点击「生成/重建大纲」。",p.innerHTML="";return}const i=Array.isArray(t.slides)?t.slides:[];a.textContent=`共 ${i.length} 张图卡（比例 3:4）`,p.innerHTML=i.map(o=>{const u=String(o.slide_id??""),f=String(o.title??u),j=typeof o.png_url=="string"?o.png_url:"",T=!!o.overflow_warn;return`<div class="annot-row">
          <div class="annot-meta">
            <b>${c(f)}</b>
            ${T?'<span class="badge warn">字数溢出</span>':""}
            <button class="btn btn-ghost" type="button" data-xhs-slide="${c(u)}" style="margin-left:auto">重绘单卡</button>
          </div>
          ${j?`<img src="${c(j)}" alt="${c(f)}" style="max-width:180px;border-radius:6px;margin-top:6px">`:'<p class="action-hint">尚未渲染 PNG</p>'}
        </div>`}).join("")},d=t=>{if(r||!h||!x||!g)return;const i=!!t.mp4_exists;if(g.hidden=!i,!t.exists&&!i){h.textContent="尚未生成讲解视频，点击「合成讲解视频」开始。",x.innerHTML="";return}const o=typeof t.duration_sec=="number"?`${t.duration_sec.toFixed(1)}s`:"";if(h.textContent=i?`视频已生成 ${o?`· 时长 ${o}`:""}`:"已存在分镜，尚未合成 MP4。",i&&t.mp4_path){const u=`/api/file?path=${encodeURIComponent(t.mp4_path)}`;x.innerHTML=`<video controls preload="metadata" src="${c(u)}" style="width:100%;max-width:420px;border-radius:8px;margin-top:8px"></video>`}else x.innerHTML=""},v=async()=>{try{const[t,i]=await Promise.all([R(n),D(n)]);s(t),d(i)}catch(t){const i=t instanceof Error?t.message:String(t);!r&&a&&(a.textContent=`加载失败：${i}`)}};return y&&(y.onclick=async()=>{y.disabled=!0;try{const t=await J(n,{mode:l?.value||"deterministic",theme:b?.value||"lapis"});s({ok:!0,exists:!0,article:n,deck:t.deck??null,slides:Array.isArray(t.slides)?t.slides:[]}),m("图卡大纲已生成","ok")}catch(t){m(`生成大纲失败：${t instanceof Error?t.message:String(t)}`,"err")}finally{r||(y.disabled=!1)}}),w&&(w.onclick=async()=>{w.disabled=!0,a&&(a.textContent="正在批量渲染 3:4 图卡…");try{await N(n,{theme:b?.value||"lapis",wait:!0}),m("图卡批量渲染完成","ok"),await v()}catch(t){m(`渲染失败：${t instanceof Error?t.message:String(t)}`,"err")}finally{r||(w.disabled=!1)}}),p&&(p.onclick=async t=>{const i=t.target?.closest("[data-xhs-slide]");if(!i)return;const o=i.getAttribute("data-xhs-slide")||"";i.disabled=!0;try{await X(n,o),m(`单卡 ${o} 重绘完成`,"ok"),await v()}catch(u){m(`重绘失败：${u instanceof Error?u.message:String(u)}`,"err")}finally{r||(i.disabled=!1)}}),$&&($.onclick=async()=>{$.disabled=!0,h&&(h.textContent="正在合成讲解视频（TTS + 帧渲染 + FFmpeg）…");try{await F(n,{ratio:_?.value||"16:9",theme:q?.value||"lapis",wait:!0}),m("讲解视频合成完成","ok"),await v()}catch(t){const i=t instanceof Error?t.message:String(t);h&&(h.textContent=`合成失败：${i}`),m(`合成失败：${i}`,"err")}finally{r||($.disabled=!1)}}),g&&(g.onclick=async()=>{g.disabled=!0;try{await K(n,{add_chapters:!0}),m("已绑定视频到文章 frontmatter.media","ok")}catch(t){m(`绑定失败：${t instanceof Error?t.message:String(t)}`,"err")}finally{r||(g.disabled=!1)}}),v(),()=>{r=!0}}export{K as attachVideoToArticle,J as buildXhsDeck,L as fetchCitations,H as fetchEditorialLatest,D as fetchVideoStatus,R as fetchXhsDeck,I as mountEditorialPanel,U as mountMultimodalPanel,N as renderXhsDeck,X as renderXhsSlide,B as resolveEditorialAnnotation,M as startEditorialReview,F as startVideoRender};
