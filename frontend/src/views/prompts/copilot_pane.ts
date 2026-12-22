/**
 * `#prompts` AI 助手调用与共享生成面板（MG）桥接（prompts/index.ts 内部拆分）。
 */

import { showToast } from '../../core/dom';
import type { PromptCopilotCandidate, PromptsApiClient } from './api';

export interface LegacyMgWindow {
  mgLoad?: () => Promise<void>;
  MG?: {
    mount: (
      host: HTMLElement,
      opts: {
        context: string;
        promptId?: string;
        values?: Record<string, string>;
        onGen?: () => void;
        onAdopt?: () => void;
        onClose?: () => void;
      },
    ) => unknown;
  };
  state?: { settings?: Record<string, unknown> };
}

export async function mountMgPreviewPanel(opts: {
  mgHost: HTMLElement;
  activeId: string;
  slotValues: Record<string, string>;
  genBtn: HTMLButtonElement | null;
  onGen: () => void;
  onAdopt: () => void;
  onClose: () => void;
}): Promise<void> {
  const w = window as unknown as LegacyMgWindow;
  if (typeof w.mgLoad !== 'function') {
    showToast('当前环境未加载共享生成面板（mgLoad 不可用）', 'err');
    return;
  }
  if (opts.genBtn) opts.genBtn.disabled = true;
  try {
    await w.mgLoad();
    if (!w.MG || typeof w.MG.mount !== 'function') {
      throw new Error('生成面板未就绪');
    }
    opts.mgHost.hidden = false;
    opts.mgHost.innerHTML = '';
    w.MG.mount(opts.mgHost, {
      context: 'prompts',
      promptId: opts.activeId,
      values: { ...opts.slotValues },
      onGen: opts.onGen,
      onAdopt: opts.onAdopt,
      onClose: opts.onClose,
    });
  } catch (err) {
    showToast(`打开生成面板失败：${err instanceof Error ? err.message : String(err)}`, 'err');
  } finally {
    if (opts.genBtn) opts.genBtn.disabled = false;
  }
}

export async function runCopilotRequest(
  api: PromptsApiClient,
  opts: {
    mode: 'compose' | 'refine';
    lang: 'zh' | 'en';
    inputText: string;
    body: string;
    profile: string;
    reroll: boolean;
  },
): Promise<{ candidates: PromptCopilotCandidate[]; critique: string[] }> {
  const res = await api.copilot({
    mode: opts.mode,
    lang: opts.lang,
    idea: opts.mode === 'compose' ? opts.inputText : undefined,
    prompt: opts.mode === 'refine' ? opts.body : undefined,
    feedback: opts.mode === 'refine' ? opts.inputText : undefined,
    profile: opts.profile || undefined,
    reroll: opts.reroll || undefined,
  });
  if (res.ok === false || res.error) {
    throw new Error(res.error || 'AI 生成失败');
  }
  return {
    candidates: Array.isArray(res.candidates) ? res.candidates : [],
    critique: Array.isArray(res.critique) ? res.critique : [],
  };
}
