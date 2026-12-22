/**
 * 轨道 C2：读者反馈 → 写作约束与选题回流闭环面板（挂载于 `#insight` 反馈面板下方）。
 *
 * 严格遵循预览先行 + 显式确认红线：
 *  - POST /api/feedback/distill_actions     → 预览候选约束与候选选题（零写盘）
 *  - POST /api/feedback/promote_constraints → 显式采纳勾选的写作约束
 *  - POST /api/feedback/promote_topics      → 显式采纳勾选的选题至素材库
 *  - GET  /api/feedback/constraints         → 展示当前已启用的写作约束清单
 */
import { getJSON, postJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { buildWorkflowHash } from '../core/workflow_context';

export interface DistilledConstraint {
  id: string;
  rule_text: string;
  category: string;
  evidence_quotes?: string[];
  confidence?: number;
  source_feedback_ids?: string[];
}

export interface DistilledTopic {
  title: string;
  angle: string;
  target_audience: string;
  source_feedback_ids?: string[];
}

export interface DistillActionsResponse {
  ok: boolean;
  mode: string;
  comments_used: number;
  spam_filtered: number;
  writing_constraints: DistilledConstraint[];
  next_topics: DistilledTopic[];
}

export function mountActiveConstraintsList(activeEl: HTMLElement): () => Promise<void> {
  const refreshActive = async (): Promise<void> => {
    try {
      const res = await getJSON<{ ok: boolean; items: (DistilledConstraint & { enabled?: boolean; scope?: string })[]; total: number }>(
        '/api/feedback/constraints',
      );
      const items = res.items || [];
      if (!items.length) {
        activeEl.innerHTML = '<p class="action-hint">当前尚无已采纳的读者反馈写作约束（可在上方点击「导入受众反馈」提炼并采纳）。</p>';
        return;
      }
      const enabledCount = items.filter((c) => c.enabled !== false).length;
      activeEl.innerHTML = `
        <div class="muted" style="font-size:12px;margin-bottom:6px">已采纳读者反馈约束（共 ${items.length} 条 · 生效中 ${enabledCount} 条，起稿最多注入 Top 8）：</div>
        <div style="display:flex;flex-direction:column;gap:6px">
          ${items.map((c) => {
            const isOn = c.enabled !== false;
            return `
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:6px 10px;border:1px solid var(--line-1,var(--line));border-radius:var(--radius-btn,6px);background:var(--paper-0,transparent)">
              <div style="min-width:0;flex:1;font-size:13px;line-height:1.5">
                <span class="badge ${isOn ? 'reviewed' : 'draft'}">${isOn ? '生效中' : '已暂停'}</span>
                <span class="badge" style="margin-left:4px">${escHtml(c.category)}</span>
                <span style="margin-left:6px;${isOn ? '' : 'text-decoration:line-through;color:var(--ink-2)'}">${escHtml(c.rule_text)}</span>
              </div>
              <div style="display:flex;align-items:center;gap:6px;flex:none">
                <button type="button" class="btn btn-sm" data-fb-toggle-id="${escHtml(c.id)}" data-fb-toggle-next="${isOn ? '0' : '1'}" style="min-height:28px;min-width:52px">${isOn ? '暂停' : '启用'}</button>
                <button type="button" class="btn btn-ghost btn-sm" data-fb-delete-id="${escHtml(c.id)}" style="min-height:28px;min-width:48px">删除</button>
              </div>
            </div>`;
          }).join('')}
        </div>
      `;
    } catch {
      // 静默容错
    }
  };

  if (activeEl.dataset.fbConstraintsBound !== '1') {
    activeEl.dataset.fbConstraintsBound = '1';
    activeEl.addEventListener('click', async (ev) => {
      const target = ev.target as HTMLElement | null;
      if (!target) return;
      const toggleBtn = target.closest<HTMLButtonElement>('[data-fb-toggle-id]');
      if (toggleBtn) {
        const id = toggleBtn.getAttribute('data-fb-toggle-id') || '';
        const nextEnabled = toggleBtn.getAttribute('data-fb-toggle-next') === '1';
        if (!id) return;
        toggleBtn.disabled = true;
        try {
          await postJSON('/api/feedback/constraints/update', {
            confirm: true,
            id,
            enabled: nextEnabled,
          });
          showToast(nextEnabled ? '已重新启用该写作约束' : '已暂停该写作约束（起稿将不再注入）', 'ok');
          window.dispatchEvent(new CustomEvent('ms:constraints-changed'));
          await refreshActive();
        } catch (err) {
          showToast(`更新约束失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        } finally {
          toggleBtn.disabled = false;
        }
        return;
      }
      const delBtn = target.closest<HTMLButtonElement>('[data-fb-delete-id]');
      if (delBtn) {
        const id = delBtn.getAttribute('data-fb-delete-id') || '';
        if (!id) return;
        delBtn.disabled = true;
        try {
          await postJSON('/api/feedback/constraints/delete', { confirm: true, id });
          showToast('已删除该写作约束', 'ok');
          window.dispatchEvent(new CustomEvent('ms:constraints-changed'));
          await refreshActive();
        } catch (err) {
          showToast(`删除约束失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        } finally {
          delBtn.disabled = false;
        }
      }
    });
    window.addEventListener('ms:constraints-changed', () => {
      if (activeEl.isConnected) void refreshActive();
    });
  }

  void refreshActive();
  return refreshActive;
}

export function mountFeedbackLoopSection(
  host: HTMLElement,
  getRawText: () => string,
): void {
  if (host.querySelector('#fb-loop-root')) return;
  const wrap = document.createElement('div');
  wrap.id = 'fb-loop-root';
  wrap.style.cssText = 'margin-top:14px;padding-top:12px;border-top:1px dashed var(--line)';
  wrap.innerHTML = `
    <div class="action-row" style="margin-bottom:8px">
      <strong style="font-size:14px">写作约束与选题回流闭环（预览确认后生效）</strong>
      <button type="button" class="btn btn-primary" id="fb-distill-btn" style="margin-left:auto">提炼写作约束与选题</button>
    </div>
    <div id="fb-distill-preview"></div>
    <div id="fb-active-constraints" style="margin-top:10px"></div>
  `;
  host.appendChild(wrap);

  const distillBtn = wrap.querySelector<HTMLButtonElement>('#fb-distill-btn');
  const previewEl = wrap.querySelector<HTMLElement>('#fb-distill-preview');
  const activeEl = wrap.querySelector<HTMLElement>('#fb-active-constraints');

  let lastDistilled: DistillActionsResponse | null = null;
  const refreshActive = activeEl ? mountActiveConstraintsList(activeEl) : async () => {};

  const renderPreview = (res: DistillActionsResponse): void => {
    if (!previewEl) return;
    const cHtml = res.writing_constraints.length
      ? res.writing_constraints.map((c, idx) => `
          <label style="display:flex;gap:8px;align-items:flex-start;margin:6px 0;font-size:13px">
            <input type="checkbox" data-fb-c-idx="${idx}" checked>
            <span><span class="badge">${escHtml(c.category)}</span> ${escHtml(c.rule_text)}</span>
          </label>
        `).join('')
      : '<p class="action-hint">未提炼出新的写作约束。</p>';

    const tHtml = res.next_topics.length
      ? res.next_topics.map((t, idx) => `
          <div style="display:flex;gap:8px;align-items:center;margin:6px 0;font-size:13px">
            <label style="display:flex;gap:6px;align-items:center;flex:1">
              <input type="checkbox" data-fb-t-idx="${idx}" checked>
              <span><strong>${escHtml(t.title)}</strong> <span class="muted">${escHtml(t.angle)}</span></span>
            </label>
            <button type="button" class="btn btn-ghost" data-fb-compose-topic="${idx}">带约束去起稿</button>
          </div>
        `).join('')
      : '<p class="action-hint">未提炼出新的候选选题。</p>';

    previewEl.innerHTML = `
      <div style="border:1px solid var(--line);border-radius:10px;padding:12px;background:var(--surface-2,transparent)">
        <p class="action-hint" style="margin-top:0">有效评论 ${res.comments_used} 条（已过滤水军 ${res.spam_filtered} 条）· 以下为预览，勾选并确认后才会落盘：</p>
        <div style="margin-bottom:10px">
          <strong style="font-size:13px">候选写作约束</strong>
          ${cHtml}
          <div class="action-row" style="margin-top:6px">
            <button type="button" class="btn btn-primary" id="fb-promote-c-btn">确认采纳选中约束</button>
          </div>
        </div>
        <div>
          <strong style="font-size:13px">候选新选题</strong>
          ${tHtml}
          <div class="action-row" style="margin-top:6px">
            <button type="button" class="btn" id="fb-promote-t-btn">确认采纳选中选题入库</button>
          </div>
        </div>
      </div>
    `;
  };

  previewEl?.addEventListener('click', async (ev) => {
    const target = ev.target as Element | null;
    if (target?.id === 'fb-promote-c-btn' && lastDistilled) {
      const checked = Array.from(previewEl.querySelectorAll<HTMLInputElement>('[data-fb-c-idx]:checked'))
        .map((el) => lastDistilled!.writing_constraints[Number(el.getAttribute('data-fb-c-idx'))])
        .filter(Boolean);
      if (!checked.length) { showToast('请至少勾选一条写作约束', 'err'); return; }
      try {
        const out = await postJSON<{ ok: boolean; added_ids: string[] }>('/api/feedback/promote_constraints', {
          confirm: true,
          constraints: checked,
        });
        showToast(`已采纳 ${checked.length} 条写作约束（新增 ${out.added_ids.length} 条），下次起稿自动生效`, 'ok');
        await refreshActive();
      } catch (err) {
        showToast(`采纳约束失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
      return;
    }
    if (target?.id === 'fb-promote-t-btn' && lastDistilled) {
      const checked = Array.from(previewEl.querySelectorAll<HTMLInputElement>('[data-fb-t-idx]:checked'))
        .map((el) => lastDistilled!.next_topics[Number(el.getAttribute('data-fb-t-idx'))])
        .filter(Boolean);
      if (!checked.length) { showToast('请至少勾选一个候选选题', 'err'); return; }
      try {
        const out = await postJSON<{ ok: boolean; total: number }>('/api/feedback/promote_topics', {
          confirm: true,
          topics: checked,
        });
        showToast(`已将 ${out.total} 个候选选题写入素材选题池`, 'ok');
      } catch (err) {
        showToast(`采纳选题失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
      return;
    }
    const composeBtn = target?.closest<HTMLElement>('[data-fb-compose-topic]');
    if (composeBtn && lastDistilled) {
      const topic = lastDistilled.next_topics[Number(composeBtn.getAttribute('data-fb-compose-topic'))];
      if (topic) {
        window.location.hash = buildWorkflowHash('compose', { from: 'insight', title: topic.title });
      }
    }
  });

  distillBtn?.addEventListener('click', async () => {
    const text = getRawText().trim();
    distillBtn.disabled = true;
    try {
      const res = await postJSON<DistillActionsResponse>('/api/feedback/distill_actions', {
        confirm: true,
        text,
        use_ai: true,
      });
      lastDistilled = res;
      renderPreview(res);
      showToast(`已提炼 ${res.writing_constraints.length} 条候选约束与 ${res.next_topics.length} 个候选选题`, 'ok');
    } catch (err) {
      showToast(`提炼失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      distillBtn.disabled = false;
    }
  });

  void refreshActive();
}
