/**
 * 设置页文风蒸馏面板。只在点击后装载，不进首屏 app.js。
 */

import { getJSON, postJSON, waitForJob } from '../core/api';
import './voice_distill_panel.css';

export const MIN_VOICE_SAMPLES = 5;

export interface VoiceSignals {
  sample_count?: number;
  sufficient?: boolean;
  min_samples?: number;
}

export interface VoiceProposalItem {
  id?: string;
  kind?: string;
  value?: string;
  examples?: string[];
}

export interface VoiceProposalSummary {
  id?: string;
  status?: string;
  item_count?: number;
  items?: VoiceProposalItem[];
}

export interface VoicePayload {
  ok?: boolean;
  personas_list?: Array<{ id?: string; label?: string; is_active?: boolean }>;
  diff_signals_preview?: VoiceSignals;
  proposals?: VoiceProposalSummary[];
}

const KIND_LABELS: Record<string, string> = {
  blacklist: '禁用词',
  rhetoric: '修辞',
  cadence: '节奏',
  replacement: '替换',
  tone: '语气',
};

export const progressText = (count: number, min = MIN_VOICE_SAMPLES): string =>
  `${Math.max(0, count)} / ${min}`;

export const acceptedSaveBody = (proposalId: string, acceptedIds: string[]): Record<string, unknown> => ({
  confirm: true,
  proposal_id: proposalId,
  accepted_ids: acceptedIds,
});

export const formatProposalItemLabel = (item: VoiceProposalItem): string => {
  const kind = item.kind ? `[${KIND_LABELS[item.kind] ?? item.kind}] ` : '';
  return `${kind}${String(item.value ?? '')}`;
};

const textOf = (node: HTMLElement, value: string): void => {
  node.textContent = value;
};

export function mountVoiceDistill(host: HTMLElement): { destroy: () => void } {
  let ticket = 0;
  host.replaceChildren();
  const progress = document.createElement('p');
  progress.className = 'vd-progress';
  const openHint = document.createElement('p');
  openHint.className = 'vd-open-hint';
  openHint.hidden = true;
  const personaSel = document.createElement('select');
  personaSel.className = 'input vd-persona';
  personaSel.setAttribute('aria-label', '目标人设');
  personaSel.hidden = true;
  const list = document.createElement('div');
  list.className = 'vd-list';
  const distill = document.createElement('button');
  distill.type = 'button';
  distill.className = 'btn';
  distill.textContent = '从改稿历史蒸馏提案';
  const save = document.createElement('button');
  save.type = 'button';
  save.className = 'btn btn-primary';
  save.textContent = '保存勾选';
  save.hidden = true;
  host.append(progress, openHint, personaSel, distill, list, save);

  let proposalId = '';

  const renderItems = (id: string, items: VoiceProposalItem[]): void => {
    proposalId = id;
    list.replaceChildren();
    for (const item of items) {
      const row = document.createElement('label');
      row.className = 'vd-item';
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.value = String(item.id ?? '');
      const body = document.createElement('span');
      body.className = 'vd-item-body';
      const name = document.createElement('span');
      name.textContent = formatProposalItemLabel(item);
      body.append(name);
      const examples = (item.examples ?? []).filter(Boolean);
      if (examples.length) {
        const ex = document.createElement('small');
        ex.className = 'vd-examples';
        ex.textContent = ` 例：${examples.slice(0, 2).join(' / ')}`;
        body.append(ex);
      }
      row.append(box, body);
      list.append(row);
    }
    save.hidden = !proposalId || items.length === 0;
  };

  const paint = (payload: VoicePayload): void => {
    const count = Number(payload.diff_signals_preview?.sample_count ?? 0);
    const min = Number(payload.diff_signals_preview?.min_samples ?? MIN_VOICE_SAMPLES);
    textOf(progress, `改稿样本 ${progressText(count, min)}`);

    personaSel.replaceChildren();
    const personas = payload.personas_list ?? [];
    if (personas.length) {
      for (const p of personas) {
        const opt = document.createElement('option');
        opt.value = String(p.id ?? '');
        opt.textContent = String(p.label || p.id || '');
        if (p.is_active) opt.selected = true;
        personaSel.append(opt);
      }
      personaSel.hidden = false;
    } else {
      personaSel.hidden = true;
    }

    const openProposals = (payload.proposals ?? []).filter((p) => p.status === 'open');
    if (openProposals.length) {
      const latest = openProposals[0];
      openHint.hidden = false;
      textOf(
        openHint,
        `待审提案 ${openProposals.length} 个（最新 ${latest.id ?? ''}，${latest.item_count ?? latest.items?.length ?? 0} 条）`,
      );
      if (latest.id && latest.items?.length) {
        renderItems(String(latest.id), latest.items);
      }
    } else {
      openHint.hidden = true;
      textOf(openHint, '');
    }
  };

  const load = async (): Promise<void> => {
    const mine = ++ticket;
    const payload = await getJSON<VoicePayload>('/api/voice');
    if (mine !== ticket || !host.isConnected) return;
    paint(payload);
  };

  distill.addEventListener('click', () => {
    const mine = ++ticket;
    distill.disabled = true;
    const body: Record<string, unknown> = { confirm: true };
    if (!personaSel.hidden && personaSel.value) body.persona_id = personaSel.value;
    void postJSON<Record<string, unknown>>('/api/voice/distill', body).then(async (out) => {
      if (mine !== ticket || !host.isConnected) return;
      if (out.sufficient === false) {
        const signals = (out.signals ?? {}) as VoiceSignals;
        textOf(progress, `改稿样本 ${progressText(Number(signals.sample_count ?? 0))}，还不够`);
        return;
      }
      const jobId = String(out.job_id ?? '');
      if (!jobId) return;
      const job = await waitForJob(jobId);
      if (mine !== ticket || !host.isConnected) return;
      if (String(job.status ?? '') === 'failed') {
        proposalId = '';
        list.replaceChildren();
        save.hidden = true;
        textOf(progress, `蒸馏失败：${String(job.error ?? '未知错误')}`);
        return;
      }
      const result = (job.result ?? {}) as { proposal_id?: string; proposal?: { items?: VoiceProposalItem[] } };
      renderItems(String(result.proposal_id ?? ''), result.proposal?.items ?? []);
    }).catch((err: unknown) => {
      if (mine !== ticket || !host.isConnected) return;
      textOf(progress, err instanceof Error ? err.message : '蒸馏失败');
    }).finally(() => {
      if (host.isConnected) distill.disabled = false;
    });
  });

  save.addEventListener('click', () => {
    const ids = [...list.querySelectorAll<HTMLInputElement>('input:checked')].map((box) => box.value).filter(Boolean);
    if (!proposalId || !ids.length) {
      textOf(progress, '请先勾选要写入的条目');
      return;
    }
    const mine = ++ticket;
    save.disabled = true;
    void postJSON('/api/voice/save', acceptedSaveBody(proposalId, ids)).then(() => {
      if (mine !== ticket || !host.isConnected) return;
      proposalId = '';
      list.replaceChildren();
      save.hidden = true;
      openHint.hidden = true;
      textOf(progress, '已写入文风档案');
    }).catch((err: unknown) => {
      if (mine !== ticket || !host.isConnected) return;
      textOf(progress, err instanceof Error ? err.message : '保存失败');
    }).finally(() => {
      if (host.isConnected) save.disabled = false;
    });
  });

  void load().catch((err: unknown) => {
    if (!host.isConnected) return;
    textOf(progress, err instanceof Error ? err.message : '文风读取失败');
  });
  return { destroy: () => { ticket += 1; host.replaceChildren(); } };
}
