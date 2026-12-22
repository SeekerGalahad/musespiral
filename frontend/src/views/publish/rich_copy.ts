/**
 * 一键富文本剪贴板复制（Phase 5B · Slice B4 / HR-01）。
 *
 * 复用既有 `GET /api/article/html?path=<rel>` 返回的内联样式 HTML，
 * 写入浏览器剪贴板（`text/html` + `text/plain` 双轨），可直接 Ctrl/Cmd+V
 * 粘贴至微信公众号、知乎、掘金、小红书等富文本编辑器且保留完整排版。
 */

import { showToast } from '../../core/dom';

function htmlToPlainText(html: string): string {
  const div = document.createElement('div');
  div.innerHTML = html;
  return (div.innerText || div.textContent || '').trim();
}

export async function writeRichHtmlToClipboard(html: string, plain?: string): Promise<void> {
  const text = plain ?? htmlToPlainText(html);
  if (
    typeof navigator !== 'undefined' &&
    navigator.clipboard &&
    typeof navigator.clipboard.write === 'function' &&
    typeof ClipboardItem !== 'undefined'
  ) {
    const item = new ClipboardItem({
      'text/html': new Blob([html], { type: 'text/html' }),
      'text/plain': new Blob([text], { type: 'text/plain' }),
    });
    await navigator.clipboard.write([item]);
    return;
  }

  // 回落路径：隐藏 contenteditable 容器 + execCommand('copy')
  const box = document.createElement('div');
  box.setAttribute('contenteditable', 'true');
  box.style.position = 'fixed';
  box.style.left = '-9999px';
  box.style.top = '0';
  box.innerHTML = html;
  document.body.appendChild(box);
  try {
    const sel = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(box);
    sel?.removeAllRanges();
    sel?.addRange(range);
    const ok = document.execCommand('copy');
    if (!ok) {
      throw new Error('浏览器拒绝访问剪贴板');
    }
  } finally {
    box.remove();
  }
}

export async function copyArticleRichHtml(
  articlePath: string,
  fetcher: (url: string) => Promise<Response> = fetch,
): Promise<boolean> {
  try {
    const resp = await fetcher(`/api/article/html?path=${encodeURIComponent(articlePath)}`);
    if (!resp.ok) {
      throw new Error(`拉取排版 HTML 失败（HTTP ${resp.status}）`);
    }
    const html = await resp.text();
    if (!html.trim()) {
      throw new Error('文章渲染内容为空');
    }
    await writeRichHtmlToClipboard(html);
    showToast('已复制富文本排版（可直接粘贴到公众号 / 知乎 / 掘金）', 'ok');
    return true;
  } catch (err) {
    showToast(`复制富文本失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    return false;
  }
}
