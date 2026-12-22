/**
 * `#prompts`（提示词中心）纯状态与数据计算（零 DOM 依赖，便于纯 Node Vitest 单测）。
 */

import type { PromptListItem, PromptRecord, PromptVersion } from './api';

export const PM_SIZES = ['1:1', '16:9', '9:16'] as const;

export const PM_ORIGIN: Record<string, string> = {
  manual: '手写',
  ai: 'AI 起草',
  history: '历史存入',
  import: '导入',
  seed: '模板',
};

export const SLOT_RE = /\{\{([^{}]+)\}\}/g;

export interface PromptFormSnapshot {
  title: string;
  body: string;
  negative: string;
  tags: string[];
  notes: string;
  size: string;
  profile: string;
}

export interface PromptsHashParams {
  q: string;
  promptId: string;
  pickId: string;
  legacy: boolean;
}

export interface MediaProfileOption {
  id: string;
  label: string;
  model: string;
}

export function currentVersion(rec: PromptRecord | null | undefined): PromptVersion | null {
  const vs = rec?.versions;
  if (!Array.isArray(vs) || !vs.length) return null;
  return vs[vs.length - 1] ?? null;
}

export function extractSlots(body: string): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  const re = new RegExp(SLOT_RE.source, 'g');
  let m: RegExpExecArray | null;
  const text = String(body || '');
  while ((m = re.exec(text)) !== null) {
    const name = m[1].trim();
    if (name && !seen.has(name)) {
      seen.add(name);
      out.push(name);
    }
  }
  return out;
}

export function renderSlotPreview(
  body: string,
  values: Record<string, string>,
  esc: (v: unknown) => string,
): { html: string; missing: string[] } {
  const text = String(body || '');
  const re = new RegExp(SLOT_RE.source, 'g');
  const missing: string[] = [];
  const missSeen = new Set<string>();
  let html = '';
  let lastIdx = 0;
  let m: RegExpExecArray | null;

  while ((m = re.exec(text)) !== null) {
    html += esc(text.slice(lastIdx, m.index));
    const rawMatch = m[0];
    const name = m[1].trim();
    if (!name) {
      // 空占位符 {{}} / {{ }} 视为普通字面文本
      html += esc(rawMatch);
    } else {
      const val = String(values[name] ?? '').trim();
      if (val) {
        html += `<mark class="ms-pm2-slot-fill">${esc(val)}</mark>`;
      } else {
        html += `<span class="ms-pm2-slot-miss">${esc(rawMatch)}</span>`;
        if (!missSeen.has(name)) {
          missSeen.add(name);
          missing.push(name);
        }
      }
    }
    lastIdx = m.index + rawMatch.length;
  }
  html += esc(text.slice(lastIdx));
  return { html, missing };
}

export function computeBodyDiff(
  prev: string,
  curr: string,
  esc: (v: unknown) => string,
): string {
  const a = String(prev || '');
  const b = String(curr || '');
  if (a === b) return esc(b);

  let prefix = 0;
  const minLen = Math.min(a.length, b.length);
  while (prefix < minLen && a[prefix] === b[prefix]) {
    prefix += 1;
  }

  let suffix = 0;
  while (
    suffix < minLen - prefix &&
    a[a.length - 1 - suffix] === b[b.length - 1 - suffix]
  ) {
    suffix += 1;
  }

  const head = a.slice(0, prefix);
  const removed = a.slice(prefix, a.length - suffix);
  const added = b.slice(prefix, b.length - suffix);
  const tail = suffix > 0 ? a.slice(a.length - suffix) : '';

  let out = esc(head);
  if (removed) out += `<del class="ms-pm2-diff-del">${esc(removed)}</del>`;
  if (added) out += `<ins class="ms-pm2-diff-ins">${esc(added)}</ins>`;
  out += esc(tail);
  return out;
}

export function parseTags(raw: string): string[] {
  const parts = String(raw || '')
    .split(/[,，、\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  const out: string[] = [];
  const seen = new Set<string>();
  for (const t of parts) {
    if (!seen.has(t)) {
      seen.add(t);
      out.push(t);
    }
  }
  return out;
}

export function parsePromptsHash(hash: string): PromptsHashParams {
  const raw = String(hash || '').replace(/^#/, '');
  const qIdx = raw.indexOf('?');
  if (qIdx < 0) {
    return { q: '', promptId: '', pickId: '', legacy: false };
  }
  const sp = new URLSearchParams(raw.slice(qIdx + 1));
  const leg = sp.get('legacy_prompts') || '';
  return {
    q: sp.get('q') || '',
    promptId: sp.get('prompt_id') || '',
    pickId: sp.get('pick') || '',
    legacy: leg === '1' || leg.toLowerCase() === 'true',
  };
}

export function extractAllTags(
  items: PromptListItem[],
): Array<{ tag: string; count: number }> {
  const counts = new Map<string, number>();
  for (const item of items) {
    const tags = Array.isArray(item.tags) ? item.tags : [];
    for (const t of tags) {
      const clean = String(t || '').trim();
      if (!clean) continue;
      counts.set(clean, (counts.get(clean) ?? 0) + 1);
    }
  }
  return Array.from(counts.entries())
    .map(([tag, count]) => ({ tag, count }))
    .sort((a, b) => b.count - a.count || a.tag.localeCompare(b.tag));
}

export function isFormDirty(
  form: PromptFormSnapshot,
  baseline: PromptFormSnapshot,
): boolean {
  if (form.title !== baseline.title) return true;
  if (form.body !== baseline.body) return true;
  if (form.negative !== baseline.negative) return true;
  if (form.notes !== baseline.notes) return true;
  if (form.size !== baseline.size) return true;
  if (form.profile !== baseline.profile) return true;
  if (form.tags.length !== baseline.tags.length) return true;
  for (let i = 0; i < form.tags.length; i += 1) {
    if (form.tags[i] !== baseline.tags[i]) return true;
  }
  return false;
}

export function snapshotFromRecord(rec: PromptRecord | null): PromptFormSnapshot {
  if (!rec) {
    return {
      title: '',
      body: '',
      negative: '',
      tags: [],
      notes: '',
      size: '',
      profile: '',
    };
  }
  const ver = currentVersion(rec);
  return {
    title: String(rec.title ?? ''),
    body: String(ver?.body ?? ''),
    negative: String(ver?.negative ?? ''),
    tags: Array.isArray(rec.tags) ? rec.tags.map(String) : [],
    notes: String(rec.notes ?? ''),
    size: String(rec.params?.size ?? ''),
    profile: String(rec.params?.profile ?? ''),
  };
}

export function findDuplicateIds(
  incoming: Array<{ id?: unknown }>,
  existingIds: Set<string>,
): string[] {
  const dups: string[] = [];
  const seen = new Set<string>();
  for (const item of incoming) {
    const id = typeof item?.id === 'string' ? item.id.trim() : '';
    if (id && existingIds.has(id) && !seen.has(id)) {
      seen.add(id);
      dups.push(id);
    }
  }
  return dups;
}

export function buildExportFilename(now: Date = new Date()): string {
  const pad = (n: number): string => String(n).padStart(2, '0');
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}`;
  return `musespiral-prompts-${stamp}.json`;
}

export function extractMediaProfiles(
  settings: Record<string, unknown> | null | undefined,
): { profiles: MediaProfileOption[]; defaultId: string } {
  const ai = (settings?.ai ?? {}) as Record<string, unknown>;
  const media = (ai.media ?? {}) as Record<string, unknown>;
  const defaultId = typeof media.default === 'string' ? media.default : '';
  const rawProfiles = media.profiles;
  const profiles: MediaProfileOption[] = [];

  if (Array.isArray(rawProfiles)) {
    for (const p of rawProfiles) {
      if (!p || typeof p !== 'object') continue;
      const rec = p as Record<string, unknown>;
      const id = String(rec.id || rec.name || '').trim();
      if (!id) continue;
      const model = String(rec.model || '').trim();
      const label = String(rec.label || rec.name || id).trim();
      profiles.push({ id, label, model });
    }
  } else if (rawProfiles && typeof rawProfiles === 'object') {
    for (const [id, val] of Object.entries(rawProfiles as Record<string, unknown>)) {
      if (!val || typeof val !== 'object') continue;
      const rec = val as Record<string, unknown>;
      const model = String(rec.model || '').trim();
      const label = String(rec.label || rec.name || id).trim();
      profiles.push({ id, label, model });
    }
  }

  return { profiles, defaultId };
}
