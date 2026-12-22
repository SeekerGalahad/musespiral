/**
 * 受限站点（B 站 / 知乎 / 小红书）已登录页面评论 DOM 书签脚本生成器（DEF-04 Slice 2）。
 *
 * 复用 `POST /api/feedback/import` 严格 Origin 白名单（`capture_actions.CORS_PREFIXES`），
 * 绕过反爬/登录态限制，一键把当前页面可见评论区文本投递到本机 Studio。
 */

import { showToast } from '../core/dom';

/** 生成可在浏览器书签栏点击运行的评论 DOM 提取脚本。 */
export function buildFeedbackBookmarklet(studioOrigin: string): string {
  const origin = String(studioOrigin || '').replace(/\/+$/, '');
  const endpoint = JSON.stringify(`${origin}/api/feedback/import`);
  const script = [
    '(function(){',
    'var h=location.hostname;',
    'var p=h.indexOf("bilibili")>=0?"bilibili":h.indexOf("zhihu")>=0?"zhihu":h.indexOf("xiaohongshu")>=0?"xhs":"generic";',
    'var sel=p==="bilibili"?".reply-content,bili-comment-renderer,#comment p":',
    'p==="zhihu"?".CommentContent,[class*=CommentItem] p":',
    'p==="xhs"?".comment-item .content,.note-text":"[class*=comment] p,[class*=Comment]";',
    'var seen={},lines=[];',
    'document.querySelectorAll(sel).forEach(function(n){',
    'var t=(n.innerText||n.textContent||"").replace(/\\s+/g," ").trim();',
    'if(t.length>=4&&!seen[t]&&lines.length<200){seen[t]=1;lines.push(t);}',
    '});',
    'if(!lines.length){alert("未检测到评论文本，请先滚动展开评论区后再点书签");return;}',
    `fetch(${endpoint},{method:"POST",headers:{"Content-Type":"application/json"},`,
    'body:JSON.stringify({confirm:true,text:lines.join("\\n"),platform:p,format:"text",persist:true})})',
    '.then(function(r){return r.json().then(function(d){if(!r.ok)throw new Error(d.error||("HTTP "+r.status));return d;});})',
    '.then(function(d){alert("MuseSpiral 已导入 "+(d.kept_comments||lines.length)+" 条评论，提取 "+((d.insights||[]).length)+" 条洞察");})',
    '.catch(function(e){alert("导入失败："+e.message+"\\n请确认已在捕获设置中登记当前站点 Origin");});',
    '})();',
  ].join('');
  return `javascript:${script}`;
}

/** 在受众反馈面板中挂载书签脚本复制栏（幂等）。 */
export function mountBookmarkletBar(host: HTMLElement): void {
  const panel = host.querySelector<HTMLElement>('.fb-panel');
  const resEl = host.querySelector<HTMLElement>('#fb-result');
  if (!panel || panel.querySelector('#fb-bookmarklet-bar')) return;

  const bar = document.createElement('div');
  bar.id = 'fb-bookmarklet-bar';
  bar.style.cssText = 'display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:8px;font-size:12px;';

  const btn = document.createElement('button');
  btn.type = 'button';
  btn.id = 'fb-copy-bookmarklet';
  btn.className = 'btn btn-ghost btn-sm';
  btn.textContent = '🔖 复制评论采集书签脚本';
  btn.addEventListener('click', async () => {
    const code = buildFeedbackBookmarklet(window.location.origin);
    try {
      await navigator.clipboard.writeText(code);
      showToast('已复制书签脚本：在浏览器新建书签粘贴为网址即可（需在捕获设置登记站点 Origin）', 'ok');
    } catch {
      showToast('剪贴板不可用，请手动授权后重试', 'err');
    }
  });

  const hint = document.createElement('span');
  hint.className = 'action-hint';
  hint.style.margin = '0';
  hint.textContent = '受限站点（B 站/知乎/小红书）登录后在评论页点击书签一键回流';

  bar.append(btn, hint);
  if (resEl) panel.insertBefore(bar, resEl);
  else panel.appendChild(bar);
}
