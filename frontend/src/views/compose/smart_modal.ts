/**
 * `#compose` 二级懒加载弹窗：FEAT-2 智能组稿三步向导（主题 → 素材与预算 → 命名与大纲）。
 * 改进：
 * - Step 1 零命中不死锁，允许进 Step 2 手动检索或一键从「🧺 创作篮」导入；
 * - Step 2 实时计算已选素材篇数与预算字数占比；
 * - Step 3 延迟至确认建会话时才落盘 `smartStart`，中途取消零幽灵会话残留。
 */

import { escHtml, showToast } from '../../core/dom';
import { stagingTray } from '../../core/staging_tray';
import type { ComposeApiClient, ComposeOutlineSection, SmartSuggestion } from './api';
import { PER_SOURCE_BUDGET_CHARS, SESSION_BUDGET_CHARS, slugifyTitle } from './store';

export interface SmartComposeWizardOpts {
  api: ComposeApiClient;
  onCreated: (slug: string) => void;
}

export function openSmartComposeWizard(opts: SmartComposeWizardOpts): void {
  const existing = document.getElementById('ms-cm2-sc-overlay');
  if (existing) existing.remove();

  let step = 1;
  let topic = '';
  let items: SmartSuggestion[] = [];
  const sel: Record<string, boolean> = {};
  let sorted = true;
  let genOutline = true;
  let sections: ComposeOutlineSection[] = [];
  let outlineSource = '';
  let slug = '';
  let customSlug = '';
  let done = false;

  const overlay = document.createElement('div');
  overlay.id = 'ms-cm2-sc-overlay';
  overlay.className = 'modal-overlay';
  overlay.innerHTML =
    `<div class="modal ms-cm2-sc-modal" role="dialog" aria-modal="true" aria-label="智能组稿">` +
    `<h3 class="modal-title">✨ 智能组稿</h3>` +
    `<div class="ms-cm2-sc-steps" data-sc-steps>` +
    `<span class="ms-cm2-sc-step">1 · 主题</span>` +
    `<span class="ms-cm2-sc-step">2 · 素材与预算</span>` +
    `<span class="ms-cm2-sc-step">3 · 命名与大纲</span>` +
    `</div>` +
    `<div data-sc-body></div>` +
    `<div class="modal-actions">` +
    `<button type="button" class="btn" data-sc-back>← 上一步</button>` +
    `<button type="button" class="btn" data-sc-cancel>取消</button>` +
    `<button type="button" class="btn btn-primary" data-sc-next>下一步：搜索素材</button>` +
    `</div>` +
    `</div>`;
  document.body.appendChild(overlay);

  const bodyEl = overlay.querySelector<HTMLElement>('[data-sc-body]')!;
  const stepsEl = overlay.querySelector<HTMLElement>('[data-sc-steps]')!;
  const backBtn = overlay.querySelector<HTMLButtonElement>('[data-sc-back]')!;
  const cancelBtn = overlay.querySelector<HTMLButtonElement>('[data-sc-cancel]')!;
  const nextBtn = overlay.querySelector<HTMLButtonElement>('[data-sc-next]')!;

  const close = (): void => {
    document.removeEventListener('keydown', onEsc);
    overlay.remove();
  };
  const onEsc = (e: KeyboardEvent): void => {
    if (e.key === 'Escape') close();
  };
  document.addEventListener('keydown', onEsc);
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) close();
  });
  cancelBtn.addEventListener('click', close);

  const selectedIds = (): string[] => items.filter((m) => sel[m.id]).map((m) => m.id);
  const titleOf = (mid: string): string => {
    const found = items.find((m) => m.id === mid);
    return found ? String(found.title || mid).slice(0, 24) : mid;
  };

  const mergeItems = (incoming: SmartSuggestion[]): void => {
    const seen = new Set(items.map((m) => m.id));
    for (const m of incoming) {
      if (m.id && !seen.has(m.id)) {
        seen.add(m.id);
        items.push(m);
      }
    }
  };

  const budgetSummaryText = (): string => {
    const n = selectedIds().length;
    const est = n * PER_SOURCE_BUDGET_CHARS;
    const pct = Math.round((est / SESSION_BUDGET_CHARS) * 100);
    return `已选 ${n}/${items.length} 篇 · 预估 ~${est.toLocaleString()} / ${SESSION_BUDGET_CHARS.toLocaleString()} 字 (${pct}%)`;
  };

  const paint = (): void => {
    Array.from(stepsEl.children).forEach((el, idx) => {
      el.className = `ms-cm2-sc-step${idx + 1 === step ? ' is-active' : idx + 1 < step ? ' is-done' : ''}`;
    });
    backBtn.hidden = step === 1 || done;
    cancelBtn.hidden = done;
    nextBtn.textContent =
      step === 1
        ? '下一步：挑选素材'
        : step === 2
          ? '下一步：命名与确认'
          : done
            ? '进入工坊'
            : genOutline
              ? '建会话并生成大纲'
              : '创建会话并进入';

    if (step === 1) {
      bodyEl.innerHTML =
        `<textarea class="input set-area" data-sc-topic rows="3" placeholder="一句话描述想写什么，如「《系统很抽象》双主角喜剧节奏拆解」">${escHtml(topic)}</textarea>` +
        `<p class="ms-cm2-hint">支持任意中英文主题描述；下一步可继续追加搜索或一键从「🧺 创作篮」导入。</p>`;
      bodyEl.querySelector<HTMLTextAreaElement>('[data-sc-topic]')?.focus();
    } else if (step === 2) {
      const list = items.slice();
      if (sorted) list.sort((a, b) => (b.similarity || 0) - (a.similarity || 0));
      const trayCount = stagingTray.list().filter((it) => it.kind === 'material' || it.kind === 'chapter').length;
      const rows = list.length
        ? list
            .map((m) => {
              const sim =
                typeof m.similarity === 'number' && m.similarity > 0
                  ? `${Math.round(m.similarity * 100)}%`
                  : '';
              return (
                `<label class="ms-cm2-sc-row">` +
                `<input type="checkbox" data-sc-mid="${escHtml(m.id)}"${sel[m.id] ? ' checked' : ''}>` +
                `<span style="flex:1;min-width:0">` +
                `<span style="display:block;font-weight:600">${escHtml(m.title || m.id)}</span>` +
                `<span class="ms-cm2-hint" style="display:block">${escHtml(m.preview || m.uri || '')}</span>` +
                `<span class="ms-cm2-hint">${escHtml(m.source_id || '—')}${sim ? ` · ${sim}` : ''}${m.matched_lanes?.length ? ` · ${escHtml(m.matched_lanes.join('+'))}` : ''}</span>` +
                `</span></label>`
              );
            })
            .join('')
        : `<p class="ms-cm2-hint" style="padding:14px;text-align:center">暂无命中候选——请换词搜索，或点击上方「🧺 从创作篮导入」。</p>`;

      bodyEl.innerHTML =
        `<div class="action-row" style="margin-bottom:8px;gap:6px">` +
        `<input class="input" data-sc-q placeholder="追加关键词检索素材…" style="flex:1">` +
        `<button type="button" class="btn btn-sm" data-sc-search>搜索</button>` +
        `<button type="button" class="btn btn-sm" data-sc-tray${trayCount ? '' : ' disabled'}>🧺 导入创作篮 (${trayCount})</button>` +
        `</div>` +
        `<div class="action-row" style="margin-bottom:8px;gap:6px">` +
        `<button type="button" class="btn btn-sm" data-sc-all>全选</button>` +
        `<button type="button" class="btn btn-sm" data-sc-none>取消全选</button>` +
        `<button type="button" class="btn btn-sm${sorted ? ' is-active' : ''}" data-sc-sort>相似度排序</button>` +
        `<span class="ms-cm2-hint tnum" data-sc-count style="margin-left:auto">${budgetSummaryText()}</span>` +
        `</div>` +
        `<div class="ms-cm2-sc-list">${rows}</div>`;
    } else if (!done) {
      if (!customSlug) customSlug = slugifyTitle(topic);
      bodyEl.innerHTML =
        `<div style="display:flex;flex-direction:column;gap:8px">` +
        `<p class="ms-cm2-hint">即将创建会话「<b>${escHtml(topic)}</b>」并入池 ${selectedIds().length} 篇素材（确认后才落盘，取消不会产生空会话）。</p>` +
        `<label class="field" style="width:100%">短名 slug <input class="input" data-sc-slug value="${escHtml(customSlug)}" style="flex:1;font-family:var(--font-mono)"></label>` +
        `<label class="ms-cm2-sec"><input type="checkbox" data-sc-genol${genOutline ? ' checked' : ''}>创建后自动生成三段式 AI 大纲</label>` +
        `</div>`;
    } else {
      const hint = `${
        outlineSource === 'ai' ? 'AI 大纲已生成（基于选中素材内容）' : '已按素材要点生成骨架大纲'
      }——可改标题/删段/调序，进入工坊后逐节裁决再展开。`;
      const olHtml = sections.length
        ? sections
            .map(
              (s, idx) =>
                `<div class="ms-cm2-sc-ol-row">` +
                `<input class="input" data-sc-title="${escHtml(s.id)}" value="${escHtml(s.title)}" placeholder="段落标题">` +
                `<textarea class="input" rows="2" data-sc-pts="${escHtml(s.id)}" placeholder="要点（每行一条）">${escHtml((s.points ?? []).join('\n'))}</textarea>` +
                `<div>${(s.material_ids ?? []).map((mid) => `<span class="tag">${escHtml(titleOf(mid))}</span>`).join(' ')}</div>` +
                `<div class="action-row" style="gap:6px">` +
                `<button type="button" class="btn btn-sm" data-sc-up="${escHtml(s.id)}"${idx === 0 ? ' disabled' : ''}>↑</button>` +
                `<button type="button" class="btn btn-sm" data-sc-dn="${escHtml(s.id)}"${idx === sections.length - 1 ? ' disabled' : ''}>↓</button>` +
                `<button type="button" class="btn btn-sm mat-del" data-sc-del="${escHtml(s.id)}">✕ 删除段落</button>` +
                `</div></div>`,
            )
            .join('')
        : `<p class="ms-cm2-hint">（未生成大纲——进入工坊后可用「生成大纲」）</p>`;
      bodyEl.innerHTML = `<p class="ms-cm2-hint">${escHtml(hint)}</p><div>${olHtml}</div>`;
    }
  };

  const probe = async (q: string): Promise<void> => {
    try {
      const res = await opts.api.smartStart({ topic: q, limit: 10 });
      mergeItems(res.suggestions ?? []);
      if (!items.length) showToast('暂未命中候选，可在第二步换词再搜或导入创作篮', 'info');
      paint();
    } catch (err) {
      showToast(`搜索失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  backBtn.addEventListener('click', () => {
    if (step > 1 && !done) {
      step -= 1;
      paint();
    }
  });

  nextBtn.addEventListener('click', async () => {
    if (step === 1) {
      const ta = bodyEl.querySelector<HTMLTextAreaElement>('[data-sc-topic]');
      topic = (ta?.value || '').trim();
      if (!topic) {
        showToast('先输入主题描述', 'err');
        return;
      }
      nextBtn.disabled = true;
      try {
        await probe(topic);
        step = 2;
        paint();
      } finally {
        nextBtn.disabled = false;
      }
      return;
    }

    if (step === 2) {
      const ids = selectedIds();
      if (!ids.length) {
        showToast('至少勾选一篇素材', 'err');
        return;
      }
      customSlug = slugifyTitle(topic);
      step = 3;
      paint();
      return;
    }

    if (!done) {
      const ids = selectedIds();
      const sInput = (bodyEl.querySelector<HTMLInputElement>('[data-sc-slug]')?.value || customSlug).trim();
      nextBtn.disabled = true;
      try {
        const res = await opts.api.smartStart({
          topic,
          material_ids: ids,
          generate_outline: genOutline,
          ...(sInput ? { slug: sInput } : {}),
        });
        slug = String(res.slug || sInput);
        sections = res.outline?.sections ?? [];
        outlineSource = String(res.outline_source || '');
        done = true;
        showToast(`会话已建：${slug}（素材 ${res.attached ?? ids.length} 篇入池）`, 'ok');
        if (!genOutline || !sections.length) {
          close();
          opts.onCreated(slug);
          return;
        }
        paint();
      } catch (err) {
        showToast(`创建失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        nextBtn.disabled = false;
      }
      return;
    }

    if (!slug) return;
    nextBtn.disabled = true;
    try {
      if (sections.length) {
        await opts.api.outlineAction({ slug, action: 'replace', sections });
      }
      close();
      opts.onCreated(slug);
    } catch (err) {
      showToast(`大纲保存失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      nextBtn.disabled = false;
    }
  });

  bodyEl.addEventListener('click', (ev) => {
    const t = ev.target as HTMLElement | null;
    if (!t) return;
    if (t.closest('[data-sc-search]')) {
      const q = (bodyEl.querySelector<HTMLInputElement>('[data-sc-q]')?.value || '').trim();
      if (q) void probe(q);
    } else if (t.closest('[data-sc-tray]')) {
      const trayItems = stagingTray
        .list()
        .filter((it) => it.kind === 'material' || it.kind === 'chapter')
        .map((it): SmartSuggestion => {
          const ref = it.ref ?? {};
          const raw = String(ref.materialId ?? ref.material_id ?? it.id ?? '');
          const id = raw.startsWith('mat:') ? raw.slice(4) : raw;
          return { id, title: it.title, preview: it.subtitle || '', source_id: '创作篮', similarity: 1 };
        })
        .filter((x) => x.id);
      mergeItems(trayItems);
      trayItems.forEach((m) => {
        sel[m.id] = true;
      });
      paint();
      showToast(`已从创作篮带入 ${trayItems.length} 篇素材`, 'ok');
    } else if (t.closest('[data-sc-all]')) {
      items.forEach((m) => {
        sel[m.id] = true;
      });
      paint();
    } else if (t.closest('[data-sc-none]')) {
      Object.keys(sel).forEach((k) => delete sel[k]);
      paint();
    } else if (t.closest('[data-sc-sort]')) {
      sorted = !sorted;
      paint();
    } else {
      const del = t.closest<HTMLElement>('[data-sc-del]');
      if (del) {
        const id = del.getAttribute('data-sc-del');
        sections = sections.filter((s) => s.id !== id);
        paint();
        return;
      }
      const mv = t.closest<HTMLElement>('[data-sc-up],[data-sc-dn]');
      if (mv) {
        const upId = mv.getAttribute('data-sc-up');
        const dnId = mv.getAttribute('data-sc-dn');
        const id = upId || dnId;
        const idx = sections.findIndex((s) => s.id === id);
        const nextIdx = dnId ? idx + 1 : idx - 1;
        if (idx >= 0 && nextIdx >= 0 && nextIdx < sections.length) {
          const tmp = sections[idx];
          sections[idx] = sections[nextIdx];
          sections[nextIdx] = tmp;
          paint();
        }
      }
    }
  });

  bodyEl.addEventListener('change', (ev) => {
    const input = ev.target as HTMLInputElement | null;
    if (!input) return;
    if (input.hasAttribute('data-sc-genol')) {
      genOutline = input.checked;
      paint();
      return;
    }
    const mid = input.getAttribute('data-sc-mid');
    if (mid && input.type === 'checkbox') {
      if (input.checked) sel[mid] = true;
      else delete sel[mid];
      const cnt = bodyEl.querySelector<HTMLElement>('[data-sc-count]');
      if (cnt) cnt.textContent = budgetSummaryText();
    }
  });

  bodyEl.addEventListener('input', (ev) => {
    const el = ev.target as HTMLInputElement | HTMLTextAreaElement | null;
    if (!el) return;
    if (el.hasAttribute('data-sc-slug')) {
      customSlug = el.value.trim();
      return;
    }
    const titleId = el.getAttribute('data-sc-title');
    if (titleId) {
      const sec = sections.find((s) => s.id === titleId);
      if (sec) sec.title = el.value;
      return;
    }
    const ptsId = el.getAttribute('data-sc-pts');
    if (ptsId) {
      const sec = sections.find((s) => s.id === ptsId);
      if (sec) {
        sec.points = el.value
          .split('\n')
          .map((x) => x.trim())
          .filter(Boolean);
        sec.direction = sec.points.join('；');
      }
    }
  });

  paint();
}
