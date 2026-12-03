import{p as S,g as E,s as g,o as T,w as H,i as J,e as m}from"../app.js";function M(e){const n=e??null,s=n?.editorial??n,r=Array.isArray(s?.annotations)?s.annotations:Array.isArray(n?.annotations)?n.annotations:[],l=s?.slop_score??n?.slop_score;return{annotations:r,slopScore:typeof l=="number"?l:null,roleStatus:s?.role_status??n?.role_status??{}}}function B(e){const n=Object.entries(e??{});if(n.length===0)return{degraded:!1,label:"",text:"对抗编审已完成。"};const s=n.map(([o,u])=>u.status==="failed"?`${o} 失败`:u.status==="skipped_no_ai"||u.source==="none"?`${o} 未走 AI`:u.source==="deterministic"?`${o} 规则检查`:u.source==="hybrid"?`${o} 混合`:`${o} 模型`),r=n.some(([,o])=>o.status==="failed"||o.status==="skipped_no_ai"||o.source==="none"||o.source==="deterministic"),l=s.join(" · ");return{degraded:r,label:l,text:r?`编审完成（未做对抗模型审校：${l}）。`:`对抗编审已完成（${l}）。`}}function X(e){return`/media/${String(e).split("/").filter(s=>s.length>0).map(s=>encodeURIComponent(s)).join("/")}`}function q(e){return encodeURIComponent(e)}function R(e,n){return E(`/api/article/citations?article=${q(e)}`,{abortKey:"article:citations",...n})}function D(e,n){return E(`/api/editorial/latest?article=${q(e)}`,{abortKey:"article:editorial-latest",...n})}async function F(e,n={},s){const{wait:r=!1,...l}=n,o=await S("/api/action/editorial_review",{confirm:!0,article:e,...l},s);return r&&typeof o.job_id=="string"?H(o.job_id):o}function I(e,n,s,r){return S("/api/editorial/resolve",{confirm:!0,article:e,id:n,resolution:s},r)}function K(e,n){return E(`/api/xhs_deck?article=${q(e)}`,{abortKey:"article:xhs-deck",...n})}function O(e,n={},s){return S("/api/xhs_deck/build",{confirm:!0,article:e,...n},s)}async function U(e,n={},s){const{wait:r=!1,...l}=n,o=await S("/api/xhs_deck/render",{confirm:!0,article:e,...l},s);return r&&typeof o.job_id=="string"?H(o.job_id):o}function V(e,n,s={},r){return S("/api/xhs_deck/render_slide",{confirm:!0,article:e,slide_id:n,...s},r)}function z(e,n){return E(`/api/video/status?article=${q(e)}`,{abortKey:"article:video-status",...n})}async function G(e,n={},s){const{wait:r=!1,...l}=n,o=await S("/api/action/video_render",{confirm:!0,article:e,...l},s);return r&&typeof o.job_id=="string"?H(o.job_id):o}function Q(e,n={},s){return S("/api/video/attach",{confirm:!0,article:e,...n},s)}function Y(e,n,s={}){if(!e||!n)return()=>{};let r=!1,l=[];e.innerHTML=`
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
  `;const o=e.querySelector("#ed-board-run"),u=e.querySelector("#ed-board-status"),h=e.querySelector("#ed-board-slop"),x=e.querySelector("#ed-board-list"),$=e.querySelector("#ed-cite-list"),w=e.querySelector("#ed-cite-refresh");let A=[];const C=a=>{if(r||!x||!h||!u)return;const{annotations:d,slopScore:v,roleStatus:t}=M(a);A=d,v!==null?(h.hidden=!1,h.textContent=`Slop ${v}`,h.className=`badge ${v>=60?"fail":v>=30?"warn":"pass"}`):h.hidden=!0;const i=B(t),c=Object.keys(t).length>0?`<p class="${i.degraded?"badge warn":"action-hint"}" role="status">编审来源：${m(i.label)}</p>`:"";if(!a.exists&&d.length===0){x.innerHTML=c+'<p class="action-hint">暂无编审记录，点击「发起对抗编审」开始。</p>';return}const f=a.stale?'<p class="badge warn" role="status">正文已修改，当前编审结果可能过期</p>':"",b=i.degraded?'<p class="action-hint">本轮未产出批注（未做对抗模型审校——来源见上）。</p>':'<p class="action-hint">本轮编审未发现问题。</p>';x.innerHTML=c+f+(d.length?d.map((p,j)=>{const k=String(p.resolution??"open"),L=p.line_start===p.line_end?`第 ${p.line_start} 行`:`第 ${p.line_start}–${p.line_end} 行`,N=p.suggested_replacement?`<div class="action-hint">建议改写：<code>${m(p.suggested_replacement)}</code></div>`:"";return`<div class="annot-row" data-ed-idx="${j}">
                <div class="annot-meta">
                  <span class="badge">${m(p.role||"reviewer")}</span>
                  <b>${m(L)}</b>
                  <span class="badge ${k==="accepted"?"pass":k==="rejected"?"fail":"queued"}">${m(k)}</span>
                </div>
                <div>${m(p.comment)}</div>
                ${N}
                <div class="annot-ops">
                  ${p.line_start?`<button class="btn btn-ghost" type="button" data-ed-jump="${p.line_start}">定位</button>`:""}
                  ${p.suggested_replacement?`<button class="btn btn-primary" type="button" data-ed-apply="${m(p.id)}">应用建议</button>`:""}
                  <button class="btn" type="button" data-ed-res="accepted" data-ed-id="${m(p.id)}">采纳</button>
                  <button class="btn" type="button" data-ed-res="rejected" data-ed-id="${m(p.id)}">拒绝</button>
                  <button class="btn btn-ghost" type="button" data-ed-res="dismissed" data-ed-id="${m(p.id)}">忽略</button>
                </div>
              </div>`}).join(""):b)},_=a=>{if(r||!$)return;const d=Array.isArray(a.citations)?a.citations:[],v=Array.isArray(a.unresolved)?a.unresolved:[],t=v.length?`<p class="badge warn">未解析引用：${v.map(i=>m(i)).join("、")}</p>`:"";$.innerHTML=t+(d.length?d.map(i=>{const c=Array.isArray(i.lines)&&i.lines.length?`第 ${i.lines.join(", ")} 行`:"",f=Array.isArray(i.lines)&&i.lines.length?i.lines[0]:0;return`<div class="annot-row">
                <div class="annot-meta">
                  <span class="badge ${i.resolved?"pass":"warn"}">${m(i.key)}</span>
                  <b>${m(i.title||i.material_id)}</b>
                  ${i.timestamp?`<span class="badge queued">${m(i.timestamp)}</span>`:""}
                  <span class="muted">${m(c)}</span>
                  ${f?`<button class="btn btn-ghost" type="button" data-ed-jump="${f}" style="margin-left:auto">跳转</button>`:""}
                </div>
              </div>`}).join(""):'<p class="action-hint">正文暂无 [@src_id] / [@vid_id#mm:ss] 引用。</p>')},y=async()=>{try{const[a,d]=await Promise.all([D(n),R(n)]);return C(a),_(d),a}catch(a){return J(a)||!r&&u&&(u.textContent=`加载失败：${a instanceof Error?a.message:String(a)}`),null}};return o&&(o.onclick=async()=>{o.disabled=!0,u&&(u.textContent="正在执行三角色对抗编审…");try{if(await F(n,{wait:!0}),!r){const a=await y(),d=B(M(a).roleStatus);u&&(u.textContent=d.text),g(d.text,d.degraded?"info":"ok")}}catch(a){if(!r){const d=a instanceof Error?a.message:String(a);u&&(u.textContent=`编审失败：${d}`),g(`编审失败：${d}`,"err")}}finally{r||(o.disabled=!1)}}),w&&(w.onclick=()=>{R(n).then(_).catch(()=>{})}),e.onclick=async a=>{const d=a.target;if(!d)return;const v=d.closest("[data-ed-jump]");if(v&&s.onJumpLine){const c=Number(v.getAttribute("data-ed-jump")||0);c>0&&s.onJumpLine(c);return}const t=d.closest("[data-ed-res]");if(t){const c=t.getAttribute("data-ed-id")||"",f=t.getAttribute("data-ed-res");t.disabled=!0;try{await I(n,c,f),await y()}catch(b){g(`裁决失败：${b instanceof Error?b.message:String(b)}`,"err")}finally{t.disabled=!1}return}const i=d.closest("[data-ed-apply]");if(i&&s.onApplyAnnotation){const c=i.getAttribute("data-ed-id")||"",f=A.find(b=>b.id===c);if(f){i.disabled=!0;try{await s.onApplyAnnotation(f),g("已应用编审建议","ok")}catch(b){g(`应用失败：${b instanceof Error?b.message:String(b)}`,"err")}finally{i.disabled=!1}}}},l.push(T("editorial.reviewer_done",a=>{r||String(a.article??"")!==n||u&&(u.textContent=`角色 ${String(a.role??"")} 审校完成…`)}),T("editorial.done",a=>{r||String(a.article??"")!==n||y()})),y(),()=>{r=!0;for(const a of l)a();l=[]}}function Z(e,n){if(!e||!n)return()=>{};let s=!1;e.innerHTML=`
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
  `;const r=e.querySelector("#mm-xhs-status"),l=e.querySelector("#mm-xhs-slides"),o=e.querySelector("#mm-xhs-mode"),u=e.querySelector("#mm-xhs-theme"),h=e.querySelector("#mm-xhs-build"),x=e.querySelector("#mm-xhs-render"),$=e.querySelector("#mm-vid-status"),w=e.querySelector("#mm-vid-preview"),A=e.querySelector("#mm-vid-ratio"),C=e.querySelector("#mm-vid-theme"),_=e.querySelector("#mm-vid-render"),y=e.querySelector("#mm-vid-attach"),a=t=>{if(s||!r||!l)return;if(!t.exists&&(!t.slides||!t.slides.length)){r.textContent="尚未生成图卡大纲，点击「生成/重建大纲」。",l.innerHTML="";return}const i=Array.isArray(t.slides)?t.slides:[],c=t.slide_overflow===!0||typeof t.slide_hard_max=="number"&&i.length>t.slide_hard_max,f=c?` · ⚠ 超小红书单帖上限（${t.slide_hard_max??18} 张），导出前请精选`:"";r.textContent=`共 ${i.length} 张图卡（比例 3:4）${f}`,r.classList.toggle("badge",c),r.classList.toggle("warn",c),l.innerHTML=i.map(b=>{const p=String(b.slide_id??""),j=String(b.title??p),k=typeof b.png_url=="string"?b.png_url:"",L=!!b.overflow_warn;return`<div class="annot-row">
          <div class="annot-meta">
            <b>${m(j)}</b>
            ${L?'<span class="badge warn">字数溢出</span>':""}
            <button class="btn btn-ghost" type="button" data-xhs-slide="${m(p)}" style="margin-left:auto">重绘单卡</button>
          </div>
          ${k?`<img src="${m(k)}" alt="${m(j)}" style="max-width:180px;border-radius:6px;margin-top:6px">`:'<p class="action-hint">尚未渲染 PNG</p>'}
        </div>`}).join("")},d=t=>{if(s||!$||!w||!y)return;const i=!!t.mp4_exists;if(y.hidden=!i,!t.exists&&!i){$.textContent="尚未生成讲解视频，点击「合成讲解视频」开始。",w.innerHTML="";return}const c=typeof t.duration_sec=="number"?`${t.duration_sec.toFixed(1)}s`:"";if($.textContent=i?`视频已生成 ${c?`· 时长 ${c}`:""}`:"已存在分镜，尚未合成 MP4。",i&&t.mp4_path){const f=X(t.mp4_path);w.innerHTML=`<video controls preload="metadata" src="${m(f)}" style="width:100%;max-width:420px;border-radius:8px;margin-top:8px"></video>`}else w.innerHTML=""},v=async()=>{try{const[t,i]=await Promise.all([K(n),z(n)]);a(t),d(i)}catch(t){if(J(t))return;const i=t instanceof Error?t.message:String(t);!s&&r&&(r.textContent=`加载失败：${i}`)}};return h&&(h.onclick=async()=>{h.disabled=!0;try{const t=await O(n,{mode:o?.value||"deterministic",theme:u?.value||"lapis"});a({ok:!0,exists:!0,article:n,deck:t.deck??null,slides:Array.isArray(t.slides)?t.slides:[],slide_count:typeof t.slide_count=="number"?t.slide_count:void 0,slide_hard_max:typeof t.slide_hard_max=="number"?t.slide_hard_max:void 0,slide_overflow:t.slide_overflow===!0}),g("图卡大纲已生成","ok")}catch(t){g(`生成大纲失败：${t instanceof Error?t.message:String(t)}`,"err")}finally{s||(h.disabled=!1)}}),x&&(x.onclick=async()=>{x.disabled=!0,r&&(r.textContent="正在批量渲染 3:4 图卡…");try{await U(n,{theme:u?.value||"lapis",wait:!0}),g("图卡批量渲染完成","ok"),await v()}catch(t){g(`渲染失败：${t instanceof Error?t.message:String(t)}`,"err")}finally{s||(x.disabled=!1)}}),l&&(l.onclick=async t=>{const i=t.target?.closest("[data-xhs-slide]");if(!i)return;const c=i.getAttribute("data-xhs-slide")||"";i.disabled=!0;try{await V(n,c),g(`单卡 ${c} 重绘完成`,"ok"),await v()}catch(f){g(`重绘失败：${f instanceof Error?f.message:String(f)}`,"err")}finally{s||(i.disabled=!1)}}),_&&(_.onclick=async()=>{_.disabled=!0,$&&($.textContent="正在合成讲解视频（TTS + 帧渲染 + FFmpeg）…");try{await G(n,{ratio:A?.value||"16:9",theme:C?.value||"lapis",wait:!0}),g("讲解视频合成完成","ok"),await v()}catch(t){const i=t instanceof Error?t.message:String(t);$&&($.textContent=`合成失败：${i}`),g(`合成失败：${i}`,"err")}finally{s||(_.disabled=!1)}}),y&&(y.onclick=async()=>{y.disabled=!0;try{await Q(n,{add_chapters:!0}),g("已绑定视频到文章 frontmatter.media","ok")}catch(t){g(`绑定失败：${t instanceof Error?t.message:String(t)}`,"err")}finally{s||(y.disabled=!1)}}),v(),()=>{s=!0}}export{Q as attachVideoToArticle,O as buildXhsDeck,R as fetchCitations,D as fetchEditorialLatest,z as fetchVideoStatus,K as fetchXhsDeck,X as mediaUrl,Y as mountEditorialPanel,Z as mountMultimodalPanel,M as normalizeEditorial,U as renderXhsDeck,V as renderXhsSlide,I as resolveEditorialAnnotation,F as startEditorialReview,G as startVideoRender,B as summarizeEditorialRun};
