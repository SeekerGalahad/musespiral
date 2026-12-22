/**
 * `#compose`（创作工坊）类型化 API 客户端。
 * 统一收口会话列表/详情、素材池（发现候选 + 轻量 slim 我的素材）、分块三态裁决、
 * 大纲、双档案对比、滚动摘要、小说提要/人物卡/伏笔、智能组稿与封面工坊端点。
 */

import { getJSON, postJSON, type RequestOptions } from '../../core/api';

export interface ComposeSessionSummary {
  slug: string;
  title?: string;
  status?: 'composing' | 'adopted' | string;
  sources?: number;
  rounds?: number;
  kind?: 'article' | 'novel' | string;
  updated_at?: string;
}

export interface ComposeSourceItem {
  path: string;
  sections: string[];
}

export interface ComposeBlock {
  id: string;
  kind?: string;
  text: string;
  loc?: boolean;
}

export interface ComposeDecision {
  block: string;
  action: 'keep' | 'adopt_edited' | 'discard' | string;
  direction?: string;
  text?: string;
}

export interface ComposeRound {
  n: number;
  blocks: ComposeBlock[];
  decisions?: ComposeDecision[];
}

export interface ComposeOutlineSection {
  id: string;
  title: string;
  direction?: string;
  points?: string[];
  target_chars?: number;
  status?: 'pending' | 'approved' | 'expanded' | string;
  material_ids?: string[];
}

export interface ComposeRelation {
  to: string;
  relation?: string;
}

export interface ComposeCharacter {
  id: string;
  name: string;
  role?: string;
  appearance?: string;
  speech_style?: string;
  key_events?: string[];
  relations?: ComposeRelation[];
}

export interface ComposeForeshadowItem {
  id: string;
  note: string;
  chapter?: string;
  status?: 'planted' | 'escalated' | 'payoff' | string;
}

export interface ComposeSessionDetail {
  slug: string;
  title: string;
  status: 'composing' | 'adopted' | string;
  kind?: 'article' | 'novel' | string;
  voice_persona?: string;
  final_article?: string;
  sources: ComposeSourceItem[];
  materials?: Array<{ id?: string }>;
  rounds: ComposeRound[];
  draft?: ComposeBlock[];
  outline?: { sections?: ComposeOutlineSection[] } | null;
  rolling_summary?: string;
  rolling_summary_chars?: number;
  rolling_summary_level?: number;
  novel_summary?: string;
  novel_summary_chapters?: number;
  novel?: { chapters?: number } | null;
  characters?: ComposeCharacter[];
  foreshadowing?: ComposeForeshadowItem[];
}

export interface DiscoverCandidate {
  path: string;
  title?: string;
  score: number;
}

export interface MyMaterialCandidate {
  id: string;
  title?: string;
  score?: number | null;
  type?: string;
  origin?: { title?: string; uri?: string; source_id?: string };
  payload?: { text?: string; meta?: { sub_type?: string; name?: string } };
  preview?: string;
}

export interface SmartSuggestion {
  id: string;
  title?: string;
  preview?: string;
  uri?: string;
  source_id?: string;
  similarity?: number;
  matched_lanes?: string[];
}

export interface ComposeConflict {
  block?: string;
  character?: string;
  rule?: string;
  snippet?: string;
  message?: string;
}

export interface JobStatusResult {
  id: string;
  status: 'queued' | 'running' | 'done' | 'failed' | string;
  error?: string;
  result?: Record<string, unknown>;
}

export interface DualGenerateResponse {
  text_a?: string;
  text_b?: string;
  usage_a?: { profile?: string; chars_in?: number; chars_out?: number; cache_hit?: boolean };
  usage_b?: { profile?: string; chars_in?: number; chars_out?: number; cache_hit?: boolean };
}

export interface VisualPresetItem {
  id: string;
  label?: string;
  kind?: string;
  template?: string;
}

export interface ComposeApiClient {
  listSessions(opts?: RequestOptions): Promise<ComposeSessionSummary[]>;
  getSession(slug: string, opts?: RequestOptions): Promise<ComposeSessionDetail>;
  createSession(slug: string, title: string): Promise<{ slug?: string }>;
  addSource(slug: string, path: string, sections?: string[]): Promise<{ path?: string; known_sections?: string[] }>;
  addMaterialSource(slug: string, materialId: string): Promise<{ path: string }>;
  removeSource(slug: string, path: string): Promise<{ sections?: string[] }>;
  decideBlock(body: {
    slug: string;
    round: number;
    block: string;
    action: string;
    text?: string;
    direction?: string;
  }): Promise<unknown>;
  generateRound(
    slug: string,
    opts?: { feedback?: string; target_chars?: number },
  ): Promise<{ job_id: string }>;
  adoptSession(slug: string): Promise<{ article?: string; habits_learned?: number }>;
  outlineAction(body: Record<string, unknown>): Promise<unknown>;
  dualAction(body: Record<string, unknown>): Promise<Record<string, unknown>>;
  rollingSummaryAction(slug: string, summary?: string): Promise<unknown>;
  novelSummaryAction(slug: string, body: Record<string, unknown>): Promise<Record<string, unknown>>;
  smartStart(body: Record<string, unknown>): Promise<{
    suggestions?: SmartSuggestion[];
    slug?: string;
    attached?: number;
    outline?: { sections?: ComposeOutlineSection[] };
    outline_source?: string;
  }>;
  listDiscover(opts?: RequestOptions): Promise<DiscoverCandidate[]>;
  listMyMaterials(query?: string, opts?: RequestOptions): Promise<MyMaterialCandidate[]>;
  getMaterialDetail?(id: string, opts?: RequestOptions): Promise<MyMaterialCandidate | null>;
  listCharacterMaterials(opts?: RequestOptions): Promise<MyMaterialCandidate[]>;
  listAiProfiles(opts?: RequestOptions): Promise<{ profiles: Record<string, unknown>; defaultProfile: string }>;
  renderVisualCover(body: {
    template: string;
    params: { title: string; hook: string; font_size: string; align: string };
    article: string | null;
  }): Promise<{ svg?: string; params?: { title?: string; hook?: string } }>;
  listVisualPresets(opts?: RequestOptions): Promise<VisualPresetItem[]>;
  saveAndExportCover(body: {
    article: string;
    template: string;
    params: { title: string; hook: string; font_size: string; align: string };
  }): Promise<{ job_id: string }>;
  saveVisualPreset(body: {
    id: string;
    label: string;
    template: string;
    params: { title: string; hook: string; font_size: string; align: string };
  }): Promise<unknown>;
  insertMedia(id: string, path: string): Promise<{ rel: string }>;
  getJob(jobId: string): Promise<JobStatusResult>;
}

export const defaultComposeApi: ComposeApiClient = {
  async listSessions(opts) {
    const d = await getJSON<{ sessions?: ComposeSessionSummary[] }>('/api/compose', opts);
    return Array.isArray(d.sessions) ? d.sessions : [];
  },

  getSession(slug, opts) {
    return getJSON<ComposeSessionDetail>(
      `/api/compose/session?slug=${encodeURIComponent(slug)}`,
      opts,
    );
  },

  createSession(slug, title) {
    return postJSON('/api/compose/new', { slug, title: title || slug, confirm: true });
  },

  addSource(slug, path, sections) {
    const body: Record<string, unknown> = { slug, path, confirm: true };
    if (sections) body.sections = sections;
    return postJSON('/api/compose/add', body);
  },

  addMaterialSource(slug, materialId) {
    return postJSON('/api/compose/add', { slug, material_id: materialId, confirm: true });
  },

  removeSource(slug, path) {
    return postJSON('/api/compose/remove_source', { slug, path, confirm: true });
  },

  decideBlock(body) {
    return postJSON('/api/compose/decide', { ...body, confirm: true });
  },

  generateRound(slug, opts) {
    const body: Record<string, unknown> = { slug, confirm: true };
    if (opts?.feedback?.trim()) body.feedback = opts.feedback.trim();
    if (opts?.target_chars && opts.target_chars > 0) body.target_chars = opts.target_chars;
    return postJSON('/api/compose/generate', body);
  },

  adoptSession(slug) {
    return postJSON('/api/compose/adopt', { slug, confirm: true });
  },

  outlineAction(body) {
    return postJSON('/api/compose/outline', { ...body, confirm: true });
  },

  dualAction(body) {
    return postJSON('/api/compose/dual', { ...body, confirm: true });
  },

  rollingSummaryAction(slug, summary) {
    const body: Record<string, unknown> = { slug, confirm: true };
    if (summary !== undefined) body.summary = summary;
    return postJSON('/api/compose/rolling-summary', body);
  },

  novelSummaryAction(slug, body) {
    return postJSON('/api/compose/novel-summary', { ...body, slug, confirm: true });
  },

  smartStart(body) {
    return postJSON('/api/compose/smart-start', { ...body, confirm: true });
  },

  async listDiscover(opts) {
    const d = await getJSON<{ candidates?: DiscoverCandidate[] }>(
      '/api/discover?limit=60&all=1',
      opts,
    );
    return Array.isArray(d.candidates) ? d.candidates : [];
  },

  async listMyMaterials(query = '', opts) {
    const params = new URLSearchParams({ limit: '60', sort: 'score', slim: '1' });
    if (query.trim()) params.set('q', query.trim());
    const d = await getJSON<{ items?: MyMaterialCandidate[] }>(
      `/api/materials?${params.toString()}`,
      opts,
    );
    return Array.isArray(d.items) ? d.items : [];
  },

  async getMaterialDetail(id, opts) {
    const d = await getJSON<{ material?: MyMaterialCandidate }>(
      `/api/materials/detail?id=${encodeURIComponent(id)}`,
      opts,
    );
    return d?.material ?? null;
  },

  async listCharacterMaterials(opts) {
    const d = await getJSON<{ items?: MyMaterialCandidate[] }>(
      '/api/materials?limit=200&sort=score&sub_type=character',
      opts,
    );
    return Array.isArray(d.items) ? d.items : [];
  },

  async listAiProfiles(opts) {
    const d = await getJSON<{
      ai?: { profiles?: { profiles?: Record<string, unknown>; default?: string } };
    }>('/api/settings', opts);
    const st = d?.ai?.profiles ?? {};
    return {
      profiles: st.profiles ?? {},
      defaultProfile: String(st.default ?? ''),
    };
  },

  renderVisualCover(body) {
    return postJSON('/api/visual/render', {
      confirm: true,
      template: body.template,
      params: body.params,
      spec: 'mp',
      article: body.article,
    });
  },

  async listVisualPresets(opts) {
    const d = await getJSON<{ items?: VisualPresetItem[] }>('/api/visual/presets', opts);
    return Array.isArray(d.items) ? d.items : [];
  },

  async saveAndExportCover(body) {
    await postJSON('/api/visual/save', {
      confirm: true,
      article: body.article,
      kind: 'cover',
      template: body.template,
      params: body.params,
      spec: 'mp',
    });
    return postJSON<{ job_id: string }>('/api/visual/export', {
      confirm: true,
      article: body.article,
      kind: 'cover',
    });
  },

  saveVisualPreset(body) {
    return postJSON('/api/visual/preset', {
      confirm: true,
      id: body.id,
      label: body.label || body.id,
      template: body.template,
      params: body.params,
      kind: 'cover',
    });
  },

  insertMedia(id, path) {
    return postJSON('/api/action/insert_media', { id, path, confirm: true });
  },

  getJob(jobId) {
    return getJSON<JobStatusResult>(`/api/jobs/${encodeURIComponent(jobId)}`);
  },
};

export async function waitForComposeJob(
  api: ComposeApiClient,
  jobId: string,
  maxPolls = 900,
): Promise<JobStatusResult> {
  for (let i = 0; i < maxPolls; i += 1) {
    const j = await api.getJob(jobId);
    if (j.status === 'done' || j.status === 'failed') return j;
    await new Promise((resolve) => setTimeout(resolve, 800));
  }
  throw new Error('等待任务超时');
}
