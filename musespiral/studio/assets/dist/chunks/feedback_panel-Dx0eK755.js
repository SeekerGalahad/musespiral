import{p as y,s as l,e as u}from"../app.js";function v(t,r){return y("/api/feedback/import",{confirm:!0,...t},r)}function g(t,r={}){if(!t||t.dataset.fbMounted==="1")return;t.dataset.fbMounted="1",t.innerHTML=`
    <div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--line)">
      <div class="action-row" style="margin-bottom:8px">
        <select class="input" id="fb-format" aria-label="输入格式" style="width:auto">
          <option value="auto">自动识别 (text/json/csv)</option>
          <option value="text">纯文本/弹幕</option>
          <option value="json">JSON</option>
          <option value="csv">CSV</option>
        </select>
        <input class="input" id="fb-platform" value="bilibili" placeholder="平台 (bilibili/wechat/xhs)" aria-label="来源平台" style="width:140px">
        <label class="field" style="margin:0"><input type="checkbox" id="fb-ai">AI 聚类</label>
        <label class="field" style="margin:0"><input type="checkbox" id="fb-persist" checked>写入素材库</label>
        <button class="btn btn-primary" id="fb-submit" type="button" style="margin-left:auto">提取痛点并导入</button>
      </div>
      <textarea class="input" id="fb-text" rows="4" placeholder="粘贴评论区或 B 站弹幕（每行一条，或 JSON/CSV）…" style="width:100%"></textarea>
      <div id="fb-result" style="margin-top:8px"></div>
    </div>
  `;const i=t.querySelector("#fb-submit"),o=t.querySelector("#fb-text"),b=t.querySelector("#fb-format"),f=t.querySelector("#fb-platform"),m=t.querySelector("#fb-ai"),n=t.querySelector("#fb-persist"),c=t.querySelector("#fb-result");i&&(i.onclick=async()=>{const p=o?.value.trim()||"";if(!p){l("请先粘贴评论或弹幕内容","err"),o?.focus();return}i.disabled=!0;try{const e=await v({text:p,format:b?.value||"auto",platform:f?.value.trim()||"generic",use_ai:!!m?.checked,persist:n?n.checked:!0}),s=Array.isArray(e.insights)?e.insights:[],d=e.persisted?.added??0;c&&(c.innerHTML=`<p class="action-hint">解析 ${e.total_raw??0} 条，过滤噪声 ${e.filtered_noise??0} 条，提取 ${s.length} 个高频痛点${d?`（已入库 ${d} 条）`:""}。</p>`+s.map(a=>`<div class="radar-row">
                  <span class="badge">${u(a.kind||"question")}</span>
                  <span>${u(a.topic||"")}</span>
                  <span class="muted">×${a.count??1} · 分值 ${a.score??0}</span>
                </div>`).join("")),l(`已提取 ${s.length} 个受众痛点`,"ok"),r.onImported?.(e)}catch(e){l(`导入失败：${e instanceof Error?e.message:String(e)}`,"err")}finally{i.disabled=!1}})}export{v as importAudienceFeedback,g as mountFeedbackPanel};
