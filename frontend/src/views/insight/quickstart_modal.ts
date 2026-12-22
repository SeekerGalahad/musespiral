/**
 * `#insight` 极速启动弹窗（原生 TS 实现，彻底取代 `assets/quickstart.js` 的 MutationObserver 补丁）。
 * 路径：选题雷达候选 → 勾选轻量素材 + 选骨架模式 → `compose/new + add + generate` →
 * 流式 partial 轮询展示 → 一键 `keep + adopt` → `#article?path=...&tab=edit`。
 */

import { escHtml } from '../../core/dom';
import type { InsightApiClient, InsightJobItem } from './api';
import { QS_MODES, qsSlug, qsWriteHash } from './store';

function renderBlockHtml(b: { kind?: string; text?: string }): string {
  const t = escHtml(b.text || '').replace(/\n/g, '<br>');
  return b.kind === 'heading' ? `<h4>${t}</h4>` : `<p>${t}</p>`;
}

export async function openQuickstartModal(
  api: InsightApiClient,
  title: string,
): Promise<void> {
  const mats = await api.getSlimMaterials(12, 'score').catch(() => []);
  let mode: string = QS_MODES[0];
  let running = false;

  const overlay = document.createElement('div');
  overlay.className = 'ms-ins2-qs-ov';
  overlay.setAttribute('role', 'dialog');
  overlay.setAttribute('aria-modal', 'true');

  const close = (): void => {
    document.removeEventListener('keydown', onKey);
    window.removeEventListener('hashchange', close);
    overlay.remove();
  };
  const onKey = (ev: KeyboardEvent): void => {
    if (ev.key === 'Escape' && !ev.isComposing) {
      ev.stopPropagation();
      close();
    }
  };

  const matHtml = mats.length
    ? mats
        .map((m, i) => {
          const p = m.origin?.uri || m.path || m.id || '';
          return `<label class="ms-ins2-qs-mat"><input type="checkbox" data-qs-mat="${escHtml(p)}"${i === 0 ? ' checked' : ''}><span>${escHtml(m.title || p)}</span></label>`;
        })
        .join('')
    : '<p class="action-hint">暂无素材——将用纯选题生成骨架</p>';

  const modeHtml = QS_MODES.map(
    (m) =>
      `<button type="button" class="chip${m === mode ? ' is-active' : ''}" data-qs-mode="${escHtml(m)}">${escHtml(m)}</button>`,
  ).join('');

  overlay.innerHTML = `<div class="ms-ins2-qs-modal">
    <div class="ms-ins2-card-head">
      <h3 class="ms-ins2-card-title">⚡ 极速启动</h3>
      <button class="btn btn-ghost" type="button" data-qs-close aria-label="关闭">✕</button>
    </div>
    <p class="action-hint">选题：<strong>${escHtml(title)}</strong></p>
    <div>
      <div class="action-hint" style="margin-bottom:6px">挂载素材（Top 12 高分）</div>
      <div class="ms-ins2-qs-mats">${matHtml}</div>
    </div>
    <div>
      <div class="action-hint" style="margin-bottom:6px">骨架模式</div>
      <div class="chips">${modeHtml}</div>
    </div>
    <div style="display:flex;justify-content:flex-end;gap:8px">
      <button class="btn" type="button" data-qs-close>取消</button>
      <button class="btn btn-primary" type="button" data-qs-go>30 秒出骨架</button>
    </div>
  </div>`;

  const waitJob = async (
    jobId: string,
    onTick: (j: InsightJobItem) => void,
  ): Promise<InsightJobItem> => {
    for (let i = 0; i < 300; i += 1) {
      const j = await api.getJob(jobId);
      onTick(j);
      if (j.status === 'done') return j;
      if (j.status === 'failed') throw new Error(j.error || '任务失败');
      await new Promise((r) => setTimeout(r, 600));
    }
    throw new Error('生成超时');
  };

  const runGenerate = async (): Promise<void> => {
    if (running) return;
    running = true;
    const picked = Array.from(overlay.querySelectorAll<HTMLInputElement>('[data-qs-mat]:checked'))
      .map((el) => el.dataset.qsMat || '')
      .filter(Boolean);
    const slug = qsSlug();

    const modal = overlay.querySelector<HTMLElement>('.ms-ins2-qs-modal');
    if (modal) {
      modal.innerHTML = `
        <div class="ms-ins2-card-head">
          <h3 class="ms-ins2-card-title">⚡ 生成骨架 · ${escHtml(title)}</h3>
          <button class="btn btn-ghost" type="button" data-qs-close aria-label="关闭">✕</button>
        </div>
        <p class="action-hint" data-qs-status>连接中…</p>
        <div class="ms-ins2-qs-stream" data-qs-stream></div>
        <div style="display:flex;justify-content:flex-end;gap:8px">
          <button class="btn" type="button" data-qs-close>关闭</button>
          <button class="btn btn-primary" type="button" data-qs-ready disabled>生成骨架中…</button>
        </div>
      `;
    }

    const statusEl = overlay.querySelector<HTMLElement>('[data-qs-status]');
    const streamEl = overlay.querySelector<HTMLElement>('[data-qs-stream]');
    const readyBtn = overlay.querySelector<HTMLButtonElement>('[data-qs-ready]');

    const paintBlocks = (blocks: Array<{ kind?: string; text?: string }>): void => {
      if (!streamEl) return;
      streamEl.innerHTML = blocks.map(renderBlockHtml).join('');
      streamEl.scrollTop = streamEl.scrollHeight;
    };

    try {
      await api.createComposeSession(slug, `[${mode}] ${title}`);
      for (const p of picked) {
        await api.addComposeSource(slug, p).catch(() => {});
      }
      const { job_id } = await api.generateCompose(slug);
      let streamed = false;
      const doneJob = await waitJob(job_id, (j) => {
        if (Array.isArray(j.partial) && j.partial.length) {
          streamed = true;
          paintBlocks(j.partial);
          if (statusEl) statusEl.textContent = `生成中 · 已输出 ${j.partial.length} 块`;
        } else if (statusEl) {
          statusEl.textContent = j.phase ? `进度 ${j.phase}` : '生成中…';
        }
      });

      const blocks = doneJob.result?.blocks ?? [];
      const round = doneJob.result?.round ?? 1;
      if (streamed || !blocks.length) {
        paintBlocks(blocks);
      } else {
        for (let i = 0; i < blocks.length; i += 1) {
          paintBlocks(blocks.slice(0, i + 1));
          if (statusEl) statusEl.textContent = `骨架 ${i + 1}/${blocks.length}`;
          await new Promise((r) => setTimeout(r, 140));
        }
      }
      if (statusEl) statusEl.textContent = '骨架就绪';
      if (readyBtn) {
        readyBtn.disabled = false;
        readyBtn.textContent = '骨架就绪 → 开始写作';
        readyBtn.onclick = async () => {
          readyBtn.disabled = true;
          if (statusEl) statusEl.textContent = '入稿中…';
          try {
            for (const b of blocks) {
              await api.decideComposeBlock(slug, round, b.id, 'keep');
            }
            const adopted = await api.adoptCompose(slug);
            close();
            window.location.hash = qsWriteHash(adopted.article || '');
          } catch (err) {
            if (statusEl) {
              statusEl.textContent = `入稿失败：${err instanceof Error ? err.message : String(err)}`;
            }
            readyBtn.disabled = false;
          }
        };
      }
    } catch (err) {
      if (statusEl) {
        statusEl.textContent = `生成失败：${err instanceof Error ? err.message : String(err)}`;
      }
    } finally {
      running = false;
    }
  };

  overlay.addEventListener('click', (ev) => {
    const t = ev.target as HTMLElement;
    if (ev.target === overlay || t.closest('[data-qs-close]')) {
      close();
      return;
    }
    const modeBtn = t.closest<HTMLButtonElement>('[data-qs-mode]');
    if (modeBtn) {
      mode = modeBtn.dataset.qsMode || mode;
      overlay.querySelectorAll<HTMLButtonElement>('[data-qs-mode]').forEach((b) => {
        b.classList.toggle('is-active', b === modeBtn);
      });
      return;
    }
    if (t.closest('[data-qs-go]')) {
      void runGenerate();
    }
  });

  document.addEventListener('keydown', onKey);
  window.addEventListener('hashchange', close);
  document.body.appendChild(overlay);
}
