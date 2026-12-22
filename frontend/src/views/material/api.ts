/**
 * `#material` TS 化视图强类型 API 客户端（Phase 2）。
 *
 * 消费 Phase 1 后端契约：
 * - `GET /api/materials?...&limit=40&slim=1[&cursor=...]`
 * - `GET /api/materials/facets`
 * - `GET /api/materials/search`
 * - `GET /api/materials/detail?id=...`
 * - `GET /api/materials/render?id=...`
 * - `POST /api/materials/{triage,delete,collections,upload}`
 */

import { getJSON, postJSON, type RequestOptions } from '../../core/api';

export interface MaterialTriage {
  starred?: boolean;
  read?: boolean;
  enabled?: boolean;
  verified?: boolean;
  confidence?: number | null;
  tags?: string[];
}

export interface MaterialOrigin {
  source_id?: string;
  uri?: string;
  title?: string;
}

export interface MaterialBookMeta {
  name?: string;
  author?: string;
  chapter_index?: number;
  chapter_title?: string;
  synthesis?: boolean;
  distilled?: boolean;
  chapters?: number;
}

export interface MaterialPayload {
  text?: string;
  excerpt?: string;
  chars?: number;
  text_truncated?: boolean;
  url?: string;
  local_path?: string;
  meta?: {
    sub_type?: string;
    book?: MaterialBookMeta;
    poster?: string;
    duration?: number;
    duration_text?: string;
    platform?: string;
    bytes?: number;
    width?: number;
    height?: number;
    line?: string;
    url?: string;
    summary?: string;
    original_ref?: { path?: string };
    prompt_id?: string;
    prompt_version?: string | number;
    values?: Record<string, unknown>;
    ai_generated?: boolean;
    provider?: string;
    model?: string;
    generated_at?: string;
    [k: string]: unknown;
  };
}

export interface MaterialReference {
  from_id: string;
  op?: string;
  deleted?: boolean;
}

export interface MaterialItem {
  id: string;
  type: string;
  title?: string;
  license?: string;
  fetched_at?: string;
  score?: number | null;
  grade?: string;
  similarity?: number;
  drafted?: boolean;
  score_breakdown?: {
    depth?: number;
    uniqueness?: number;
    readability?: number;
    adaptability?: number;
  };
  origin?: MaterialOrigin;
  triage?: MaterialTriage;
  payload?: MaterialPayload;
  references?: MaterialReference[];
}

export interface MaterialsListResponse {
  items: MaterialItem[];
  total: number;
  has_more?: boolean;
  next_cursor?: string | null;
}

export interface MaterialSearchResponse {
  ok?: boolean;
  items: MaterialItem[];
  semantic_ready?: boolean;
}

export interface FacetSourceItem {
  id: string;
  label: string;
  count: number;
  unread: number;
}

export interface FacetCollectionItem {
  id: string;
  name: string;
  color: string;
  active_member_count: number;
  deleted_member_count: number;
  member_ids?: string[];
}

export interface FacetTagItem {
  name: string;
  count: number;
}

export interface MaterialFacetsResponse {
  ok: boolean;
  total: number;
  triage_unread?: number;
  counts: {
    starred: number;
    unread: number;
    hiunread: number;
    derived: number;
    low_conf: number;
    spark: number;
  };
  by_domain?: Record<string, number>;
  by_source: FacetSourceItem[];
  by_type: Record<string, number>;
  collections: FacetCollectionItem[];
  tags: FacetTagItem[];
}

export interface MaterialRelatedItem {
  id: string;
  title?: string;
  similarity?: number;
}

export interface MaterialDetailResponse {
  material?: MaterialItem;
  id?: string;
  type?: string;
  cascade?: Array<{ id?: string; title?: string }>;
  related?: MaterialRelatedItem[];
  [k: string]: unknown;
}

export interface MaterialRenderResponse {
  ok?: boolean;
  html?: string;
  plain?: string;
  chars?: number;
  truncated?: boolean;
  error?: string;
}

export interface MaterialQueryParams {
  limit?: number;
  slim?: boolean;
  sort?: string;
  cursor?: string | null;
  source?: string;
  exclude_source?: string;
  domain?: string;
  type?: string;
  sub_type?: string;
  confidence?: string;
  tag?: string;
  collection?: string;
  q?: string;
  starred?: boolean;
  read?: boolean;
}

export function buildMaterialsQueryPath(params: MaterialQueryParams): string {
  const qs = new URLSearchParams();
  qs.set('limit', String(params.limit ?? 40));
  if (params.slim !== false) qs.set('slim', '1');
  if (params.sort === 'recent' || params.sort === 'score') qs.set('sort', params.sort);
  if (params.cursor && (params.sort ?? 'recent') === 'recent') qs.set('cursor', params.cursor);
  if (params.source) qs.set('source', params.source);
  if (params.exclude_source) qs.set('exclude_source', params.exclude_source);
  if (params.domain) qs.set('domain', params.domain);
  if (params.type) qs.set('type', params.type);
  if (params.sub_type) qs.set('sub_type', params.sub_type);
  if (params.confidence) qs.set('confidence', params.confidence);
  if (params.tag) qs.set('tag', params.tag);
  if (params.collection) qs.set('collection', params.collection);
  if (params.q) qs.set('q', params.q);
  if (params.starred === true) qs.set('starred', 'true');
  if (params.read === false) qs.set('read', 'false');
  return `/api/materials?${qs.toString()}`;
}

export interface MaterialApiClient {
  fetchMaterialsSlim(params: MaterialQueryParams, opts?: RequestOptions): Promise<MaterialsListResponse>;
  fetchFacets(opts?: RequestOptions): Promise<MaterialFacetsResponse>;
  fetchSearch(q: string, mode: string, limit?: number, opts?: RequestOptions): Promise<MaterialSearchResponse>;
  fetchDetail(id: string, opts?: RequestOptions): Promise<MaterialDetailResponse>;
  fetchRender(id: string, full?: boolean, opts?: RequestOptions): Promise<MaterialRenderResponse>;
  patchTriage(id: string, changes: Partial<MaterialTriage>): Promise<{ triage?: MaterialTriage }>;
  deleteMaterial(id: string): Promise<{ cascade?: unknown[] }>;
  mutateCollection(body: Record<string, unknown>): Promise<Record<string, unknown>>;
  triggerIngest(sourceId?: string): Promise<{ job_id?: string }>;
  triggerDraft(uri: string): Promise<{ output?: string }>;
  requestTagsSuggest(id: string): Promise<{ tags?: string[]; existing?: string[]; cache_hit?: boolean }>;
  requestRefinePreview(id: string): Promise<{ text?: string }>;
  adoptRefine(id: string, text: string): Promise<{ material?: MaterialItem }>;
  registerVideo(url: string, title?: string): Promise<{ ok?: boolean; id?: string }>;
  uploadFile(file: File): Promise<{ ok?: boolean; dedup?: boolean; error?: string }>;
}

export function createMaterialApiClient(): MaterialApiClient {
  return {
    fetchMaterialsSlim(params, opts) {
      return getJSON<MaterialsListResponse>(buildMaterialsQueryPath(params), opts);
    },
    fetchFacets(opts) {
      return getJSON<MaterialFacetsResponse>('/api/materials/facets', opts);
    },
    fetchSearch(q, mode, limit = 100, opts) {
      const qs = new URLSearchParams({ q, mode, limit: String(limit) });
      return getJSON<MaterialSearchResponse>(`/api/materials/search?${qs.toString()}`, opts);
    },
    fetchDetail(id, opts) {
      return getJSON<MaterialDetailResponse>(`/api/materials/detail?id=${encodeURIComponent(id)}`, opts);
    },
    fetchRender(id, full = false, opts) {
      return getJSON<MaterialRenderResponse>(
        `/api/materials/render?id=${encodeURIComponent(id)}${full ? '&full=1' : ''}`,
        opts,
      );
    },
    patchTriage(id, changes) {
      return postJSON<{ triage?: MaterialTriage }>('/api/materials/triage', {
        id,
        confirm: true,
        ...changes,
      });
    },
    deleteMaterial(id) {
      return postJSON<{ cascade?: unknown[] }>('/api/materials/delete', {
        id,
        confirm: true,
      });
    },
    mutateCollection(body) {
      return postJSON<Record<string, unknown>>('/api/materials/collections', {
        confirm: true,
        ...body,
      });
    },
    triggerIngest(sourceId) {
      return postJSON<{ job_id?: string }>(
        '/api/action/ingest',
        sourceId ? { source_id: sourceId, confirm: true } : { all: true, confirm: true },
      );
    },
    triggerDraft(uri) {
      return postJSON<{ output?: string }>('/api/action/discover_draft', {
        path: uri,
        confirm: true,
      });
    },
    requestTagsSuggest(id) {
      return postJSON('/api/action/tags_suggest', { id, confirm: true });
    },
    requestRefinePreview(id) {
      return postJSON('/api/action/refine', { action: 'preview', id, confirm: true });
    },
    adoptRefine(id, text) {
      return postJSON('/api/action/refine', { action: 'adopt', id, text, confirm: true });
    },
    registerVideo(url, title) {
      return postJSON('/api/materials/register_video', {
        confirm: true,
        url,
        ...(title ? { title } : {}),
      });
    },
    async uploadFile(file: File) {
      const res = await fetch(`/api/materials/upload?confirm=1&name=${encodeURIComponent(file.name)}`, {
        method: 'POST',
        body: file,
      });
      let data: { ok?: boolean; dedup?: boolean; error?: string } = {};
      try {
        data = (await res.json()) as { ok?: boolean; dedup?: boolean; error?: string };
      } catch {
        data = {};
      }
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      return data;
    },
  };
}
