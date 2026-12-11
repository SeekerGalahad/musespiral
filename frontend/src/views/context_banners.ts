/**
 * `#compose` / `#design` / `#book` 跨视图上下文到达横幅与自动预填块（懒加载）。
 *
 * 统一消费 `workflow_context.ts` 解析出的 `?from=...` 参数，在对应视图顶部渲染可关闭
 * 上下文提示条并提供一键采纳动作；消费后通过 `clearWorkflowParamsInUrl()` 清理 URL。
 */

import { postJSON, waitForJob } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { stagingTray, type TrayItem } from '../core/staging_tray';
import { createBookFromContext } from './context_book_bridge';
import {
  clearWorkflowParamsInUrl,
  parseWorkflowHash,
  type WorkflowContext,
} from '../core/workflow_context';

export interface PendingChapterEntry {
  url: string;
  index: number;
  title: string;
}

export interface PendingChapterGroup {
  sourceUrl: string;
  bookUrl: string;
  bookName: string;
  author: string;
  sourceName: string;
  chapters: PendingChapterEntry[];
}

export interface IncomingComposeAssets {
  materialIds: string[];
  articleSlugs: string[];
  pendingChapters: PendingChapterGroup[];
  pendingChapterCount: number;
}

export function formatBookengineGuidance(err: unknown): string {
  const msg = err instanceof Error ? err.message : String(err);
  if (/bookengine|econnrefused|unavailable|离线|未启动/i.test(msg)) {
    return msg.includes('启动')
      ? msg
      : `本地书源引擎（bookengine）未启动或不可达，请先启动 bookengine 服务后重试（${msg}）`;
  }
  return msg;
}

export function collectIncomingComposeAssets(
  ctx: WorkflowContext,
  trayItems: TrayItem[] = stagingTray.list(),
): IncomingComposeAssets {
  const materialIds = new Set<string>(ctx.mids);
  const articleSlugs = new Set<string>();
  const chapterGroups = new Map<string, PendingChapterGroup>();
  let pendingChapterCount = 0;

  if (ctx.slug && ctx.from !== 'compose') {
    articleSlugs.add(ctx.slug);
  }

  if (ctx.from === 'tray') {
    for (const it of trayItems) {
      const mid = it.ref.materialId;
      if (typeof mid === 'string' && mid) materialIds.add(mid);
      const arr = it.ref.materialIds;
      if (Array.isArray(arr)) {
        for (const x of arr) if (typeof x === 'string' && x) materialIds.add(x);
      }

      if (it.kind === 'article') {
        const aslug = it.ref.articleSlug ?? it.ref.article_slug ?? it.ref.slug;
        if (typeof aslug === 'string' && aslug.trim()) {
          articleSlugs.add(aslug.trim());
        }
      }

      if (it.kind === 'chapter' && !(typeof mid === 'string' && mid)) {
        const sourceUrl = typeof it.ref.sourceUrl === 'string' ? it.ref.sourceUrl.trim() : '';
        const bookUrl = typeof it.ref.bookUrl === 'string' ? it.ref.bookUrl.trim() : '';
        const chRaw = it.ref.chapter;
        if (sourceUrl && bookUrl && chRaw && typeof chRaw === 'object') {
          const chObj = chRaw as Record<string, unknown>;
          const url = typeof chObj.url === 'string' ? chObj.url.trim() : '';
          const index = typeof chObj.index === 'number' ? chObj.index : 0;
          const title = typeof chObj.title === 'string' && chObj.title.trim() ? chObj.title.trim() : `第${index}章`;
          if (url) {
            const key = `${sourceUrl}::${bookUrl}`;
            let grp = chapterGroups.get(key);
            if (!grp) {
              grp = {
                sourceUrl,
                bookUrl,
                bookName:
                  (typeof it.ref.bookName === 'string' && it.ref.bookName.trim()) ||
                  it.subtitle ||
                  '未命名书籍',
                author: typeof it.ref.author === 'string' ? it.ref.author : '',
                sourceName: typeof it.ref.sourceName === 'string' ? it.ref.sourceName : '',
                chapters: [],
              };
              chapterGroups.set(key, grp);
            }
            if (!grp.chapters.some((c) => c.url === url)) {
              grp.chapters.push({ url, index, title });
              pendingChapterCount += 1;
            }
          }
        }
      }
    }
  }

  return {
    materialIds: Array.from(materialIds),
    articleSlugs: Array.from(articleSlugs),
    pendingChapters: Array.from(chapterGroups.values()),
    pendingChapterCount,
  };
}

function extractMaterializedIds(job: Record<string, unknown>): string[] {
  const result = (job.result && typeof job.result === 'object'
    ? (job.result as Record<string, unknown>)
    : job) as Record<string, unknown>;
  const out = new Set<string>();
  for (const field of ['materials', 'material_ids']) {
    const arr = result[field];
    if (Array.isArray(arr)) {
      for (const x of arr) {
        if (typeof x === 'string' && x.trim()) out.add(x.trim());
      }
    }
  }
  if (typeof result.bundle_id === 'string' && result.bundle_id.trim()) {
    out.add(result.bundle_id.trim());
  }
  return Array.from(out);
}

export interface ComposeFromContextOptions {
  post?: typeof postJSON;
  waitJob?: typeof waitForJob;
  trayItems?: TrayItem[];
  slug?: string;
  onWarning?: (msg: string) => void;
}

export interface ComposeFromContextResult {
  slug: string;
  title: string;
  attachedCount: number;
  failedCount: number;
  materializedIds: string[];
}

export async function createComposeSessionFromContext(
  ctx: WorkflowContext,
  opts: ComposeFromContextOptions = {},
): Promise<ComposeFromContextResult> {
  const post = opts.post ?? postJSON;
  const waitJob = opts.waitJob ?? waitForJob;
  const assets = collectIncomingComposeAssets(ctx, opts.trayItems);
  const title = ctx.title || ctx.book || '跨视图导入草稿';
  const slug = opts.slug ?? makeSlug(title);

  // 1. Auto-materialize pending #books chapter items before attaching to compose
  const allMaterialIds = new Set<string>(assets.materialIds);
  const materializedIds: string[] = [];
  let chapterGroupErrors = 0;
  let lastChapterError = '';

  for (const grp of assets.pendingChapters) {
    try {
      const res = await post<{ ok: boolean; job_id?: string }>('/api/materials/from-chapters', {
        confirm: true,
        sourceUrl: grp.sourceUrl,
        bookUrl: grp.bookUrl,
        book: { name: grp.bookName, author: grp.author, sourceName: grp.sourceName },
        chapters: grp.chapters,
        digest: false,
        mode: grp.chapters.length > 30 ? 'bundle' : 'chapters',
      });
      if (!res.job_id) {
        throw new Error('章节自动入库未返回 job_id');
      }
      const job = await waitJob(res.job_id);
      const ids = extractMaterializedIds(job);
      for (const id of ids) {
        allMaterialIds.add(id);
        materializedIds.push(id);
      }
    } catch (err) {
      chapterGroupErrors += 1;
      lastChapterError = formatBookengineGuidance(err);
      opts.onWarning?.(`《${grp.bookName}》章节自动入库失败：${lastChapterError}`);
    }
  }

  // If only chapters were queued and all chapter groups failed, abort instead of creating an empty session
  if (
    chapterGroupErrors > 0 &&
    allMaterialIds.size === 0 &&
    assets.articleSlugs.length === 0
  ) {
    throw new Error(lastChapterError || '章节自动入库失败，无法创建会话');
  }

  // 2. Create session via canonical POST /api/compose/new
  await post('/api/compose/new', { confirm: true, slug, title });

  // 3. Attach ALL materials (no 20-item cap) and article_slugs via canonical POST /api/compose/add
  let attachedCount = 0;
  let failedCount = 0;

  for (const mid of Array.from(allMaterialIds)) {
    try {
      await post('/api/compose/add', { confirm: true, slug, material_id: mid });
      attachedCount += 1;
    } catch {
      failedCount += 1;
    }
  }

  for (const aslug of assets.articleSlugs) {
    try {
      await post('/api/compose/add', { confirm: true, slug, article_slug: aslug });
      attachedCount += 1;
    } catch {
      failedCount += 1;
    }
  }

  return { slug, title, attachedCount, failedCount, materializedIds };
}

function makeSlug(seed: string): string {
  const ascii = seed
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 24);
  const stamp = Date.now().toString(36).slice(-4);
  return ascii ? `${ascii}-${stamp}` : `draft-${stamp}`;
}

function mountBannerHost(viewId: string, bannerId: string): HTMLElement | null {
  const sec = document.getElementById(`view-${viewId}`);
  if (!sec) return null;
  document.getElementById(bannerId)?.remove();
  const el = document.createElement('div');
  el.id = bannerId;
  el.className = 'wf-ctx-banner';
  el.style.cssText =
    'display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;' +
    'padding:10px 14px;margin:0 0 12px;border-radius:8px;border:1px solid var(--indigo,#4f46e5);' +
    'background:color-mix(in srgb,var(--indigo,#4f46e5) 8%,var(--paper-1,#fff));font-size:13px;';
  const head = sec.querySelector('.view-head');
  if (head) head.insertAdjacentElement('afterend', el);
  else sec.insertBefore(el, sec.firstChild);
  return el;
}

function renderComposeBanner(ctx: WorkflowContext): void {
  const assets = collectIncomingComposeAssets(ctx);
  const totalAssets = assets.materialIds.length + assets.articleSlugs.length + assets.pendingChapterCount;
  const trayCount = ctx.from === 'tray' ? stagingTray.count() : 0;
  const label = ctx.title || ctx.book || (ctx.from === 'tray' ? `创作篮（${trayCount} 项）` : `${totalAssets} 项资产`);
  const host = mountBannerHost('compose', 'wf-banner-compose');
  if (!host) return;

  const chHint = assets.pendingChapterCount > 0 ? `，含 ${assets.pendingChapterCount} 章将自动落库` : '';
  host.innerHTML =
    `<span>✍ 来自 <b>${escHtml(ctx.from)}</b>：${escHtml(label)}（可入池资产 ${totalAssets} 项${escHtml(chHint)}）</span>` +
    `<span style="display:flex;gap:6px;flex-wrap:wrap">` +
    `<button class="btn btn-primary" type="button" id="wf-cm-new">＋ 新建会话并入池</button>` +
    `<button class="btn btn-ghost" type="button" id="wf-cm-close">关闭</button>` +
    `</span>`;

  host.querySelector('#wf-cm-close')?.addEventListener('click', () => host.remove());
  host.querySelector('#wf-cm-new')?.addEventListener('click', async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    btn.disabled = true;
    try {
      const res = await createComposeSessionFromContext(ctx, {
        onWarning: (msg) => showToast(msg, 'err'),
      });
      showToast(`已创建会话「${res.title}」并入池 ${res.attachedCount} 项资产`, 'ok');
      host.remove();
      window.location.hash = `#compose?s=${encodeURIComponent(res.slug)}`;
    } catch (err) {
      showToast(`建会话失败：${formatBookengineGuidance(err)}`, 'err');
      btn.disabled = false;
    }
  });
}

function renderDesignBanner(ctx: WorkflowContext): void {
  const trayItems = ctx.from === 'tray' ? stagingTray.list() : [];
  const titleText = ctx.title || trayItems[0]?.title || ctx.slug || '';
  const host = mountBannerHost('design', 'wf-banner-design');
  if (!host) return;

  host.innerHTML =
    `<span>🎨 来自 <b>${escHtml(ctx.from)}</b>：${escHtml(titleText || '已带入上下文')}</span>` +
    `<span style="display:flex;gap:6px;flex-wrap:wrap">` +
    (titleText ? `<button class="btn btn-primary" type="button" id="wf-dv-apply-title">填入画布主标题</button>` : '') +
    `<button class="btn btn-ghost" type="button" id="wf-dv-close">关闭</button>` +
    `</span>`;

  host.querySelector('#wf-dv-close')?.addEventListener('click', () => host.remove());
  host.querySelector('#wf-dv-apply-title')?.addEventListener('click', () => {
    const input =
      document.querySelector<HTMLInputElement>('#view-design input[name="title"], #view-design #dv-p-title, #view-design .dv-param-title') ??
      document.querySelector<HTMLInputElement>('#view-design input[type="text"]');
    if (input) {
      input.value = titleText;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      showToast(`已填入标题：${titleText}`, 'ok');
    } else {
      showToast(`标题已准备：${titleText}（请先在视觉编辑中选择模板）`, 'info');
    }
  });
}

function renderBookBanner(ctx: WorkflowContext): void {
  const host = mountBannerHost('book', 'wf-banner-book');
  if (!host) return;

  if (ctx.from === 'deconstruct' && ctx.template) {
    host.innerHTML =
      `<span>📖 已带入拆书模板：<b>${escHtml(ctx.template)}</b></span>` +
      `<span style="display:flex;gap:6px;flex-wrap:wrap">` +
      `<button class="btn btn-primary" type="button" id="wf-bk-new">以此模板起新书</button>` +
      `<button class="btn btn-ghost" type="button" id="wf-bk-close">关闭</button>` +
      `</span>`;
    host.querySelector('#wf-bk-close')?.addEventListener('click', () => host.remove());
    host.querySelector('#wf-bk-new')?.addEventListener('click', () => {
      const newBtn = document.getElementById('bk2-new-btn') ?? document.querySelector<HTMLButtonElement>('#view-book .btn-primary');
      newBtn?.click();
      showToast(`可在新书节拍面板中直接选用模板「${ctx.template}」`, 'info');
    });
    return;
  }

  const count = stagingTray.count();
  host.innerHTML =
    `<span>📖 创作篮已就绪（当前 <b>${count}</b> 项参考素材，可随时点顶栏 🧺 创作篮查看）</span>` +
    `<span style="display:flex;gap:6px;flex-wrap:wrap">` +
    `<button class="btn btn-primary" type="button" id="wf-bk-take"${count > 0 ? '' : ' disabled'}>＋ 取材新建书稿</button>` +
    `<button class="btn" type="button" id="wf-bk-open-tray">打开创作篮</button>` +
    `<button class="btn btn-ghost" type="button" id="wf-bk-close">关闭</button>` +
    `</span>`;
  host.querySelector('#wf-bk-close')?.addEventListener('click', () => host.remove());
  host.querySelector('#wf-bk-open-tray')?.addEventListener('click', () => {
    document.getElementById('tray-btn')?.click();
  });
  host.querySelector('#wf-bk-take')?.addEventListener('click', async (ev) => {
    if (stagingTray.count() === 0) {
      showToast('创作篮为空，先从书架/素材/雷达入篮', 'info');
      return;
    }
    const btn = ev.currentTarget as HTMLButtonElement;
    btn.disabled = true;
    try {
      const res = await createBookFromContext(ctx);
      showToast(`已建书稿「${res.title}」并入灌 ${res.sourceCount} 项取材参考`, 'ok');
      host.remove();
      window.location.hash = `#book?slug=${encodeURIComponent(res.slug)}&node=${encodeURIComponent(res.chapterId)}`;
    } catch (err) {
      showToast(`取材建书失败：${formatBookengineGuidance(err)}`, 'err');
      btn.disabled = false;
    }
  });
}

export function applyContextBannerForView(view: string, hash?: string): boolean {
  const ctx = parseWorkflowHash(hash);
  if (!ctx.from) return false;
  if (view === 'compose') {
    renderComposeBanner(ctx);
    clearWorkflowParamsInUrl(['s', 'r']);
    return true;
  }
  if (view === 'design') {
    renderDesignBanner(ctx);
    clearWorkflowParamsInUrl(['article']);
    return true;
  }
  if (view === 'book') {
    renderBookBanner(ctx);
    clearWorkflowParamsInUrl(['slug', 'node']);
    return true;
  }
  return false;
}
