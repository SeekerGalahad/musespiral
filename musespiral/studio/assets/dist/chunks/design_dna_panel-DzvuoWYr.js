import{s as p,p as v,g as k,e as n}from"../app.js";function w(r,g={}){let b=[],y="",f=!1;r.innerHTML=`
    <div class="dna-panel" style="display:grid;grid-template-columns:minmax(280px,1.2fr) minmax(300px,1fr);gap:16px;padding:12px 0">
      <div>
        <div class="action-row" style="margin-bottom:10px">
          <strong style="font-size:15px">已沉淀风格基因库</strong>
          <button type="button" class="btn btn-ghost" id="dna-refresh" style="margin-left:auto">刷新</button>
        </div>
        <div id="dna-list" style="display:flex;flex-direction:column;gap:10px"></div>
      </div>
      <form id="dna-form" style="border:1px solid var(--line);border-radius:10px;padding:14px;background:var(--surface-2,transparent);display:flex;flex-direction:column;gap:8px">
        <strong style="font-size:14px">新建 / 更新风格基因</strong>
        <label class="field"><span>基因 ID（小写字母/数字/下划线）</span><input class="input" id="dna-id" placeholder="dna_warm_tech_v1" required></label>
        <label class="field"><span>名称</span><input class="input" id="dna-name" placeholder="暖纸极客专栏风" required></label>
        <div class="action-row">
          <label class="field" style="flex:1"><span>关联 Brand Kit ID</span><input class="input" id="dna-bk" placeholder="default_warm_paper"></label>
          <label class="field" style="flex:1"><span>关联文风人设</span><input class="input" id="dna-voice" placeholder="tech_columnist"></label>
        </div>
        <label class="field"><span>视觉风格前缀词 (style_prompt_prefix)</span><textarea class="input" id="dna-prefix" rows="2" placeholder="editorial warm paper illustration, clean ink linework"></textarea></label>
        <label class="field"><span>视觉负向词 (negative_prompt)</span><input class="input" id="dna-neg" placeholder="neon, cluttered text, watermark"></input></label>
        <div class="action-row">
          <label class="field" style="flex:1"><span>固定 Seed（可选）</span><input class="input" id="dna-seed" type="number" min="0" placeholder="421908"></label>
          <label class="field" style="flex:1"><span>默认视频渲染器</span>
            <select class="input" id="dna-renderer">
              <option value="html_motion">HTML 动效渲染</option>
              <option value="playwright">Playwright 静态渲染</option>
              <option value="pillow">Pillow 轻量渲染</option>
            </select>
          </label>
          <label class="field" style="flex:1"><span>默认转场</span>
            <select class="input" id="dna-transition">
              <option value="fade">淡入淡出 (fade)</option>
              <option value="crossfade">叠化 (crossfade)</option>
              <option value="none">无转场</option>
            </select>
          </label>
        </div>
        <div class="action-row" style="margin-top:6px">
          <button type="submit" class="btn btn-primary" id="dna-save-btn">保存风格基因</button>
          <button type="button" class="btn btn-ghost" id="dna-reset-btn">清空表单</button>
        </div>
      </form>
    </div>
  `;const c=r.querySelector("#dna-list"),_=r.querySelector("#dna-form"),s=t=>(r.querySelector(t)?.value??"").trim(),d=(t,e)=>{const i=r.querySelector(t);i&&(i.value=e)},h=()=>{if(!c)return;const t=g.getArticle?.()||"";if(!b.length){c.innerHTML='<p class="action-hint">暂无风格基因，请在右侧创建。</p>';return}c.innerHTML=b.map(e=>{const i=e.id===y,o=e.visual_lock?.seed!=null?`seed:${e.visual_lock.seed}`:"随机 seed";return`
        <div class="dna-card" data-dna-id="${n(e.id)}" style="border:1px solid var(--line);border-radius:10px;padding:12px">
          <div class="action-row" style="gap:6px;margin-bottom:6px">
            <strong>${n(e.name)}</strong>
            <span class="badge">${n(e.id)}</span>
            ${i?'<span class="badge ok">默认</span>':""}
            ${e.builtin?'<span class="badge">内置</span>':""}
          </div>
          <div class="muted" style="font-size:12px;line-height:1.5;margin-bottom:8px">
            <div>Brand Kit: ${n(e.brand_kit_id||"未指定")} · 文风: ${n(e.voice_persona||"默认")} · ${n(o)}</div>
            <div>视觉前缀: ${n(e.visual_lock?.style_prompt_prefix||"—")}</div>
            <div>视频默认: ${n(e.video_defaults?.renderer||"html_motion")} / 转场 ${n(e.video_defaults?.transition||"fade")}</div>
          </div>
          <div class="action-row" style="gap:6px">
            <button type="button" class="btn btn-primary" data-dna-bind-art="${n(e.id)}"${t?"":' title="请先在顶部选择文章"'}>绑定到当前文章</button>
            <button type="button" class="btn btn-ghost" data-dna-edit="${n(e.id)}">编辑</button>
            ${e.builtin?"":`<button type="button" class="btn btn-ghost" data-dna-del="${n(e.id)}">删除</button>`}
          </div>
        </div>
      `}).join("")},u=async()=>{try{const t=await k("/api/style-dna");if(f)return;b=Array.isArray(t.items)?t.items:[],y=t.default_id||"",h()}catch(t){!f&&c&&(c.innerHTML=`<p class="action-hint">加载风格基因库失败：${n(t instanceof Error?t.message:String(t))}</p>`)}};return r.querySelector("#dna-refresh")?.addEventListener("click",()=>{u()}),r.querySelector("#dna-reset-btn")?.addEventListener("click",()=>{_?.reset()}),c?.addEventListener("click",async t=>{const e=t.target,i=e?.closest("[data-dna-bind-art]");if(i){const a=i.getAttribute("data-dna-bind-art")||"",l=g.getArticle?.()||"";if(!l){p("请先在顶部选择目标文章","err");return}try{await v("/api/style-dna/bind",{confirm:!0,style_dna_id:a,article:l}),p(`已将风格基因「${a}」绑定到 ${l}`,"ok")}catch(m){p(`绑定失败：${m instanceof Error?m.message:String(m)}`,"err")}return}const o=e?.closest("[data-dna-edit]");if(o){const a=b.find(l=>l.id===o.getAttribute("data-dna-edit"));if(!a)return;d("#dna-id",a.id),d("#dna-name",a.name),d("#dna-bk",a.brand_kit_id||""),d("#dna-voice",a.voice_persona||""),d("#dna-prefix",a.visual_lock?.style_prompt_prefix||""),d("#dna-neg",a.visual_lock?.negative_prompt||""),d("#dna-seed",a.visual_lock?.seed!=null?String(a.visual_lock.seed):""),d("#dna-renderer",a.video_defaults?.renderer||"html_motion"),d("#dna-transition",a.video_defaults?.transition||"fade");return}const x=e?.closest("[data-dna-del]");if(x){const a=x.getAttribute("data-dna-del")||"";try{await v("/api/style-dna/delete",{confirm:!0,id:a}),p(`已删除风格基因 ${a}`,"ok"),await u()}catch(l){p(`删除失败：${l instanceof Error?l.message:String(l)}`,"err")}}}),_?.addEventListener("submit",async t=>{t.preventDefault();const e=s("#dna-seed"),i={confirm:!0,id:s("#dna-id"),name:s("#dna-name"),scope:"global",brand_kit_id:s("#dna-bk"),voice_persona:s("#dna-voice"),visual_lock:{style_prompt_prefix:s("#dna-prefix"),negative_prompt:s("#dna-neg"),aspect_ratio_default:"3:4",seed:e?Number(e):null,reference_asset_ids:[]},video_defaults:{renderer:s("#dna-renderer")||"html_motion",transition:s("#dna-transition")||"fade",bgm_asset_id:"",bgm_volume_db:-18}};try{await v("/api/style-dna/save",i),p(`风格基因「${i.name}」已保存`,"ok"),await u()}catch(o){p(`保存失败：${o instanceof Error?o.message:String(o)}`,"err")}}),u(),{refresh:u,destroy:()=>{f=!0,r.innerHTML=""}}}export{w as mountStyleDnaPanel};
