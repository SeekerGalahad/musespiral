/**
 * Story Bible 出口 A 增量覆盖差异抽屉 + 出口 D 直通 `#book` 写作台 3 步轻向导模态框。
 *
 * 二级懒加载块：仅当用户点击「入素材库（含冲突）」「待同步」「导入写作台…」时由
 * `story_bible_view.ts` 动态 `import('./story_bible_bridge')`，`dist/app.js` 零字节增量。
 */
import { escHtml, showToast } from '../core/dom';
import { isAbortError } from '../core/api';
import './story_bible_bridge.css';
import {
  adoptDiffRequest,
  adoptRequest,
  bookPreviewRequest,
  importBookRequest,
  listBooksRequest,
  suggestBookSlug,
  type AdoptDiffItem,
  type BookImportMode,
  type BookImportPreview,
  type BookListItem,
} from './story_bible_model';

const errText = (err: unknown): string => (err instanceof Error ? err.message : String(err));

function createModalShell(title: string, returnFocus?: HTMLElement | null): {
  backdrop: HTMLDivElement;
  body: HTMLDivElement;
  footer: HTMLDivElement;
  close: () => void;
} {
  const backdrop = document.createElement('div');
  backdrop.className = 'sb-modal-backdrop';
  backdrop.innerHTML =
    `<div class="sb-modal" role="dialog" aria-modal="true" aria-label="${escHtml(title)}">` +
    `<div class="sb-modal-hd"><h3>${escHtml(title)}</h3>` +
    '<button class="sb-modal-close" type="button" aria-label="关闭">×</button></div>' +
    '<div class="sb-modal-bd"></div><div class="sb-modal-ft"></div></div>';
  document.body.appendChild(backdrop);
  const body = backdrop.querySelector<HTMLDivElement>('.sb-modal-bd')!;
  const footer = backdrop.querySelector<HTMLDivElement>('.sb-modal-ft')!;
  const close = (): void => {
    window.removeEventListener('keydown', onKey);
    backdrop.remove();
    returnFocus?.focus();
  };
  const onKey = (ev: KeyboardEvent): void => {
    if (ev.key === 'Escape') close();
  };
  window.addEventListener('keydown', onKey);
  backdrop.querySelector('.sb-modal-close')?.addEventListener('click', close);
  backdrop.addEventListener('click', (ev) => {
    if (ev.target === backdrop) close();
  });
  return { backdrop, body, footer, close };
}

// ── 出口 A：字段级差异对比与逐卡覆盖抽屉 ──────────────────────────────────

export interface AdoptDiffDrawerOptions {
  bookHash: string;
  bookTitle: string;
  pickedKeys: string[];
  returnFocus?: HTMLElement | null;
  onDone: () => void;
}

export async function openAdoptDiffDrawer(opts: AdoptDiffDrawerOptions): Promise<void> {
  const shell = createModalShell(`入素材库 · 变更对比（《${opts.bookTitle || opts.bookHash}》）`, opts.returnFocus);
  shell.body.innerHTML = '<p class="sb-note">正在比对素材库现存快照…</p>';
  let items: AdoptDiffItem[] = [];
  const policy = new Map<string, 'replace' | 'skip'>();

  try {
    const res = await adoptDiffRequest(opts.bookHash, opts.pickedKeys);
    items = res.items || [];
    for (const row of items) {
      if (row.status === 'changed') policy.set(`${row.sub_type}/${row.item_id}`, 'replace');
    }
  } catch (err) {
    if (!isAbortError(err)) shell.body.innerHTML = `<p class="sb-err">读取差异失败：${escHtml(errText(err))}</p>`;
    shell.footer.innerHTML = '<span class="sb-note"></span><button class="btn" id="sb-m-cancel" type="button">关闭</button>';
    shell.footer.querySelector('#sb-m-cancel')?.addEventListener('click', shell.close);
    return;
  }

  const paint = (): void => {
    const changed = items.filter((i) => i.status === 'changed');
    const added = items.filter((i) => i.status === 'none').length;
    const replaceCnt = changed.filter((i) => policy.get(`${i.sub_type}/${i.item_id}`) === 'replace').length;
    const skipCnt = changed.length - replaceCnt;

    shell.body.innerHTML =
      `<div class="sb-summary-bar">` +
      `<span class="sb-pill is-create">新增 ${added} 张</span>` +
      `<span class="sb-pill is-update">有变更 ${changed.length} 张</span>` +
      `<span style="margin-left:auto;display:flex;gap:6px">` +
      `<button class="btn" id="sb-all-replace" type="button">全部覆盖</button>` +
      `<button class="btn" id="sb-all-skip" type="button">全部跳过</button></span></div>` +
      (changed.length
        ? changed.map((row) => {
            const key = `${row.sub_type}/${row.item_id}`;
            const cur = policy.get(key) || 'replace';
            return (
              `<div class="sb-diff-card"><div class="sb-diff-hd"><b>${escHtml(row.label)}</b>` +
              `<span class="sb-seg" data-key="${escHtml(key)}">` +
              `<button type="button" data-pol="replace" class="${cur === 'replace' ? 'is-on' : ''}">覆盖更新</button>` +
              `<button type="button" data-pol="skip" class="${cur === 'skip' ? 'is-on' : ''}">保留旧版</button>` +
              `</span></div>` +
              `<table class="sb-diff-tbl"><thead><tr><th style="width:92px">字段</th><th>素材库现存（旧）</th><th>设定集最新（新）</th></tr></thead><tbody>` +
              (row.diffs.length
                ? row.diffs.map((d) =>
                    `<tr><td><b>${escHtml(d.label)}</b></td>` +
                    `<td class="sb-diff-old">${escHtml(d.before || '（空）')}</td>` +
                    `<td class="sb-diff-new">${escHtml(d.after || '（空）')}</td></tr>`,
                  ).join('')
                : '<tr><td colspan="3" class="sb-note">元信息或引证率已更新</td></tr>') +
              '</tbody></table></div>'
            );
          }).join('')
        : '<p class="sb-note">所选卡片均无内容冲突，可直接入库。</p>');

    shell.footer.innerHTML =
      '<span class="sb-note">覆盖更新会先对旧素材落墓碑再追加新快照（历史可追溯）。</span>' +
      `<div style="display:flex;gap:8px"><button class="btn" id="sb-m-cancel" type="button">取消</button>` +
      `<button class="btn btn-primary" id="sb-m-ok" type="button">确认同步（新增 ${added} · 覆盖 ${replaceCnt}${skipCnt ? ` · 跳过 ${skipCnt}` : ''}）</button></div>`;

    shell.body.querySelector('#sb-all-replace')?.addEventListener('click', () => {
      for (const row of changed) policy.set(`${row.sub_type}/${row.item_id}`, 'replace');
      paint();
    });
    shell.body.querySelector('#sb-all-skip')?.addEventListener('click', () => {
      for (const row of changed) policy.set(`${row.sub_type}/${row.item_id}`, 'skip');
      paint();
    });
    shell.body.querySelectorAll<HTMLElement>('.sb-seg button').forEach((btn) => {
      btn.addEventListener('click', () => {
        const key = btn.parentElement?.getAttribute('data-key') || '';
        const pol = btn.getAttribute('data-pol') === 'skip' ? 'skip' : 'replace';
        if (key) policy.set(key, pol);
        paint();
      });
    });
    shell.footer.querySelector('#sb-m-cancel')?.addEventListener('click', shell.close);
    shell.footer.querySelector('#sb-m-ok')?.addEventListener('click', async () => {
      const btn = shell.footer.querySelector<HTMLButtonElement>('#sb-m-ok');
      if (btn) btn.disabled = true;
      try {
        const perItemPolicy: Record<string, 'skip' | 'replace'> = {};
        policy.forEach((v, k) => { perItemPolicy[k] = v; });
        const out = await adoptRequest(opts.bookHash, opts.pickedKeys, { onConflict: 'skip', perItemPolicy });
        showToast(`素材同步完成：新增 ${Number(out.added || 0)} · 覆盖 ${Number(out.updated || 0)}`, 'ok');
        shell.close();
        opts.onDone();
      } catch (err) {
        if (!isAbortError(err)) showToast(`同步失败：${errText(err)}`, 'err');
        if (btn) btn.disabled = false;
      }
    });
  };

  paint();
}

// ── 出口 D：直通 #book 写作台 3 步轻向导 ──────────────────────────────────

export interface ImportBookWizardOptions {
  bookHash: string;
  bookTitle: string;
  pickedKeys: string[];
  returnFocus?: HTMLElement | null;
  onDone: () => void;
}

export async function openImportBookWizard(opts: ImportBookWizardOptions): Promise<void> {
  const shell = createModalShell(`导入 #book 写作台（《${opts.bookTitle || opts.bookHash}》）`, opts.returnFocus);
  shell.body.innerHTML = '<p class="sb-note">正在读取书架清单…</p>';

  let books: BookListItem[] = [];
  try {
    const res = await listBooksRequest();
    books = res.books || [];
  } catch (err) {
    if (!isAbortError(err)) showToast(`读取书架失败：${errText(err)}`, 'err');
  }

  let step: 1 | 2 | 3 = 1;
  let targetKind: 'existing' | 'new' = books.length ? 'existing' : 'new';
  let slug = books[0]?.slug || suggestBookSlug(opts.bookTitle);
  let newTitle = opts.bookTitle ? `${opts.bookTitle}·新稿` : '新书稿';
  let mode: BookImportMode = 'skeleton';
  let onConflict: 'skip' | 'replace' = 'skip';
  let preview: BookImportPreview | null = null;
  let pickedHooks = new Set<string>();
  let hooksInitialized = false;

  const loadPreview = async (): Promise<void> => {
    preview = await bookPreviewRequest(opts.bookHash, {
      slug: targetKind === 'existing' ? slug : '',
      mode,
      onConflict,
      pickedKeys: opts.pickedKeys,
      hookIds: hooksInitialized ? Array.from(pickedHooks) : undefined,
    });
    if (!hooksInitialized) {
      pickedHooks = new Set((preview.hooks || []).filter((h) => h.selected).map((h) => h.id));
      hooksInitialized = true;
    }
  };

  const paintSteps = (): string =>
    '<div class="sb-steps">' +
    `<div class="sb-step ${step === 1 ? 'is-active' : 'is-done'}">1. 目标书稿</div>` +
    `<div class="sb-step ${step === 2 ? 'is-active' : step > 2 ? 'is-done' : ''}">2. 模式与伏笔</div>` +
    `<div class="sb-step ${step === 3 ? 'is-active' : ''}">3. 零落盘预检</div></div>`;

  const paint = (): void => {
    if (step === 1) {
      shell.body.innerHTML =
        paintSteps() +
        '<div class="sb-field-row">' +
        `<label><input type="radio" name="sb-bk-kind" value="existing" ${targetKind === 'existing' ? 'checked' : ''} ${books.length ? '' : 'disabled'}> 导入到已有书稿（${books.length} 本）</label>` +
        (books.length
          ? `<select id="sb-bk-select" ${targetKind === 'existing' ? '' : 'disabled'}>` +
            books.map((b) => `<option value="${escHtml(b.slug)}" ${b.slug === slug ? 'selected' : ''}>${escHtml(b.title || b.slug)}（${escHtml(b.slug)}）</option>`).join('') +
            '</select>'
          : '<p class="sb-note">当前工作区尚无书稿，请新建一本目标书稿。</p>') +
        '</div>' +
        '<div class="sb-field-row">' +
        `<label><input type="radio" name="sb-bk-kind" value="new" ${targetKind === 'new' ? 'checked' : ''}> 新建空白书稿并导入</label>` +
        `<input id="sb-bk-title" type="text" placeholder="新书名" value="${escHtml(newTitle)}" ${targetKind === 'new' ? '' : 'disabled'}>` +
        `<input id="sb-bk-slug" type="text" placeholder="书稿 slug（小写字母/数字/连字符）" value="${escHtml(slug)}" ${targetKind === 'new' ? '' : 'disabled'}>` +
        '</div>';

      shell.footer.innerHTML =
        `<span class="sb-note">已选 ${opts.pickedKeys.length} 张设定卡准备导入</span>` +
        '<div style="display:flex;gap:8px"><button class="btn" id="sb-m-cancel" type="button">取消</button>' +
        '<button class="btn btn-primary" id="sb-m-next" type="button">下一步：模式与伏笔 →</button></div>';

      shell.body.querySelectorAll<HTMLInputElement>('input[name="sb-bk-kind"]').forEach((r) => {
        r.addEventListener('change', () => {
          targetKind = r.value === 'new' ? 'new' : 'existing';
          if (targetKind === 'existing' && books[0]) slug = books[0].slug;
          if (targetKind === 'new') slug = suggestBookSlug(newTitle);
          paint();
        });
      });
      shell.body.querySelector<HTMLSelectElement>('#sb-bk-select')?.addEventListener('change', (e) => {
        slug = (e.target as HTMLSelectElement).value;
      });
      shell.body.querySelector<HTMLInputElement>('#sb-bk-title')?.addEventListener('input', (e) => {
        newTitle = (e.target as HTMLInputElement).value;
      });
      shell.body.querySelector<HTMLInputElement>('#sb-bk-slug')?.addEventListener('input', (e) => {
        slug = (e.target as HTMLInputElement).value.trim();
      });
      shell.footer.querySelector('#sb-m-cancel')?.addEventListener('click', shell.close);
      shell.footer.querySelector('#sb-m-next')?.addEventListener('click', async () => {
        if (!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(slug)) {
          showToast('slug 须为小写字母/数字开头，仅含小写字母、数字、下划线或连字符', 'err');
          return;
        }
        if (targetKind === 'new' && !newTitle.trim()) {
          showToast('请输入新书名', 'err');
          return;
        }
        try {
          await loadPreview();
          step = 2;
          paint();
        } catch (err) {
          if (!isAbortError(err)) showToast(`预检读取失败：${errText(err)}`, 'err');
        }
      });
      return;
    }

    if (step === 2) {
      const hooks = (preview && preview.hooks) || [];
      shell.body.innerHTML =
        paintSteps() +
        '<div class="sb-mode-grid">' +
        `<label class="sb-mode-card ${mode === 'skeleton' ? 'is-picked' : ''}" data-mode="skeleton">` +
        '<b>骨架借鉴（推荐 · 写新书）</b><span>仅导入定位与分类骨架；原著剧情、弧光与引证全部进入 notes（永不进 AI 上下文，彻底防串戏）。</span></label>' +
        `<label class="sb-mode-card ${mode === 'full' ? 'is-picked' : ''}" data-mode="full">` +
        '<b>完整设定（适合同人 / 续写）</b><span>将外貌、性格、关系与规则正文写入 AI 可见字段，供写作台直接检索引用。</span></label></div>' +
        '<div class="sb-field-row"><b>已有同源设定卡冲突策略</b>' +
        `<div style="display:flex;gap:14px"><label><input type="radio" name="sb-conf" value="skip" ${onConflict === 'skip' ? 'checked' : ''}> 跳过已有（保留书稿内改动）</label>` +
        `<label><input type="radio" name="sb-conf" value="replace" ${onConflict === 'replace' ? 'checked' : ''}> 覆盖更新（自动留旧版快照）</label></div></div>` +
        `<div class="sb-field-row"><b>伏笔注册表导入（已选 <span id="sb-hk-cnt">${pickedHooks.size}</span> / 共 ${hooks.length} 条；落为 planned 态零误报）</b>` +
        (hooks.length
          ? `<div style="display:flex;gap:8px"><button class="btn" id="sb-hk-major" type="button">仅选主干（major）</button>` +
            `<button class="btn" id="sb-hk-none" type="button">不导伏笔</button></div>` +
            `<div class="sb-hook-list">` +
            hooks.map((h) =>
              `<label><input type="checkbox" class="sb-hk-pick" value="${escHtml(h.id)}" ${pickedHooks.has(h.id) ? 'checked' : ''}>` +
              `<span>[${escHtml(h.tier)}] ${escHtml(h.title)}</span></label>`,
            ).join('') + '</div>'
          : '<p class="sb-note">该设定集暂无可导入的规范伏笔。</p>') +
        '</div>';

      shell.footer.innerHTML =
        '<button class="btn" id="sb-m-prev" type="button">← 上一步</button>' +
        '<button class="btn btn-primary" id="sb-m-next" type="button">下一步：零落盘预检 →</button>';

      shell.body.querySelectorAll<HTMLElement>('.sb-mode-card').forEach((card) => {
        card.addEventListener('click', () => {
          mode = card.getAttribute('data-mode') === 'full' ? 'full' : 'skeleton';
          paint();
        });
      });
      shell.body.querySelectorAll<HTMLInputElement>('input[name="sb-conf"]').forEach((r) => {
        r.addEventListener('change', () => { onConflict = r.value === 'replace' ? 'replace' : 'skip'; });
      });
      shell.body.querySelector('#sb-hk-major')?.addEventListener('click', () => {
        pickedHooks = new Set(hooks.filter((h) => h.tier === 'major').map((h) => h.id));
        paint();
      });
      shell.body.querySelector('#sb-hk-none')?.addEventListener('click', () => {
        pickedHooks.clear();
        paint();
      });
      shell.body.querySelectorAll<HTMLInputElement>('.sb-hk-pick').forEach((box) => {
        box.addEventListener('change', () => {
          if (box.checked) pickedHooks.add(box.value); else pickedHooks.delete(box.value);
          const cnt = shell.body.querySelector('#sb-hk-cnt');
          if (cnt) cnt.textContent = String(pickedHooks.size);
        });
      });
      shell.footer.querySelector('#sb-m-prev')?.addEventListener('click', () => { step = 1; paint(); });
      shell.footer.querySelector('#sb-m-next')?.addEventListener('click', async () => {
        try {
          await loadPreview();
          step = 3;
          paint();
        } catch (err) {
          if (!isAbortError(err)) showToast(`预检失败：${errText(err)}`, 'err');
        }
      });
      return;
    }

    // Step 3: 零落盘预检与确认提交
    const cc = preview?.codex_counts || { create: 0, update: 0, skip: 0, rename_create: 0, unsupported: 0 };
    const hc = preview?.hook_counts || { create: 0, update: 0, skip: 0 };
    const rows = preview?.codex || [];
    const actionText = (a: string): string => (
      a === 'create' ? '新建' : a === 'update' ? '覆盖（留快照）' : a === 'rename_create' ? '防碰撞改名新建' : '跳过'
    );

    shell.body.innerHTML =
      paintSteps() +
      `<div class="sb-summary-bar">` +
      `<span class="sb-pill is-create">Codex 新建 +${cc.create}</span>` +
      (cc.update ? `<span class="sb-pill is-update">覆盖 ↻${cc.update}</span>` : '') +
      (cc.rename_create ? `<span class="sb-pill is-warn">碰撞改名 ⚠${cc.rename_create}</span>` : '') +
      (cc.skip ? `<span class="sb-pill">跳过 ⊘${cc.skip}</span>` : '') +
      `<span class="sb-pill is-create">规划伏笔 +${hc.create}${hc.update ? ` / ↻${hc.update}` : ''}</span></div>` +
      `<table class="sb-preview-tbl"><thead><tr><th>设定卡</th><th>目标 Codex</th><th>动作</th></tr></thead><tbody>` +
      (rows.length
        ? rows.map((r) =>
            `<tr><td>${escHtml(r.label)}</td>` +
            `<td><code>${escHtml(`${r.codex_type}/${r.codex_id}`)}</code>${r.renamed_from ? ` <span class="sb-note">(避让 ${escHtml(r.renamed_from)})</span>` : ''}</td>` +
            `<td>${escHtml(actionText(r.action))}</td></tr>`,
          ).join('')
        : '<tr><td colspan="3" class="sb-note">无 Codex 实体卡变更（如仅导入伏笔请直接确认）。</td></tr>') +
      '</tbody></table>';

    shell.footer.innerHTML =
      '<button class="btn" id="sb-m-prev" type="button">← 上一步</button>' +
      `<button class="btn btn-primary" id="sb-m-commit" type="button">确认导入到《${escHtml(targetKind === 'new' ? newTitle : slug)}》</button>`;

    shell.footer.querySelector('#sb-m-prev')?.addEventListener('click', () => { step = 2; paint(); });
    shell.footer.querySelector('#sb-m-commit')?.addEventListener('click', async () => {
      const btn = shell.footer.querySelector<HTMLButtonElement>('#sb-m-commit');
      if (btn) btn.disabled = true;
      try {
        const out = await importBookRequest({
          bookHash: opts.bookHash,
          slug,
          createBook: targetKind === 'new' ? { title: newTitle.trim(), kind: 'novel' } : undefined,
          mode,
          onConflict,
          pickedKeys: opts.pickedKeys,
          hookIds: Array.from(pickedHooks),
        });
        const c = (out.codex || {}) as Record<string, number>;
        const h = (out.hooks || {}) as Record<string, number>;
        const jump = String(out.jump_hash || `#book?slug=${slug}&tab=codex`);
        shell.body.innerHTML =
          `<p style="margin:0;font-size:14px"><b>导入完成！</b></p>` +
          `<div class="sb-summary-bar">` +
          `<span class="sb-pill is-create">Codex 新建 ${c.created || 0} · 更新 ${c.updated || 0} · 跳过 ${c.skipped || 0}</span>` +
          `<span class="sb-pill is-create">伏笔 新建 ${h.created || 0} · 更新 ${h.updated || 0}</span></div>` +
          '<p class="sb-note">所有导入条目均已标记 origin=story_bible，可随时在写作台 Codex / 伏笔面板查看与回滚。</p>';
        shell.footer.innerHTML =
          '<button class="btn" id="sb-m-done" type="button">留在拆书页</button>' +
          `<button class="btn btn-primary" id="sb-m-jump" type="button">前往 #book 写作台查看 →</button>`;
        shell.footer.querySelector('#sb-m-done')?.addEventListener('click', () => { shell.close(); opts.onDone(); });
        shell.footer.querySelector('#sb-m-jump')?.addEventListener('click', () => {
          shell.close();
          opts.onDone();
          window.location.hash = jump;
        });
      } catch (err) {
        if (!isAbortError(err)) showToast(`导入失败：${errText(err)}`, 'err');
        if (btn) btn.disabled = false;
      }
    });
  };

  paint();
}
