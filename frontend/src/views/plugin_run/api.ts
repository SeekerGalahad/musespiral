/**
 * `#plugin-run`（流水线运行与预检）类型化 API 客户端。
 */

import { getJSON, postJSON, type RequestOptions } from '../../core/api';

export interface PipelineNodeManifest {
  id?: string;
  kind?: string;
  inputs?: Record<string, { type?: string; required?: boolean }>;
  outputs?: Record<string, { type?: string }>;
}

export interface PipelineNodeDef {
  id: string;
  plugin?: string | PipelineNodeManifest;
  kind?: string;
}

export interface PipelineSummary {
  id: string;
  name?: string;
  nodes?: PipelineNodeDef[];
}

export interface PipelineDefResponse {
  id: string;
  name?: string;
  nodes?: PipelineNodeDef[];
}

export interface PipelineStepItem {
  step: string;
  status?: string;
  detail?: string;
  t?: number;
}

export interface PipelineRunResponse {
  status?: string;
  steps?: PipelineStepItem[];
  artifacts?: Array<string | { name?: string; path?: string }>;
  error?: string;
  plugins?: Array<{ outputs?: Record<string, { type?: string }> }>;
  ai_verdicts?: Record<string, Record<string, string>>;
}

export interface PipelineSegmentItem {
  start: number;
  end: number;
  text: string;
  avg_logprob?: number;
  no_speech_prob?: number;
  edited?: boolean;
}

export interface PipelineRangeItem {
  start: number;
  end: number;
  label?: string;
  status?: string;
}

export interface PipelineSegmentsResponse {
  segments?: PipelineSegmentItem[];
  ranges?: PipelineRangeItem[];
}

export interface PipelineRecipeItem {
  id: string;
  name: string;
  summary?: string;
  accepts_label?: string;
  accepts_material_types?: string[];
  uses_ai?: boolean;
  ai_nodes_count?: number;
  batch_mode?: string;
  ready?: boolean;
  missing_plugins?: string[];
  nodes?: Array<{ id: string; plugin: string }>;
}

export interface PipelinePreflightResponse {
  ok?: boolean;
  can_run?: boolean;
  reason?: string;
  compatible_count?: number;
  skipped_count?: number;
  ai_calls_est?: number;
  ai_profile?: string;
  uses_ai?: boolean;
  suggested_recipes?: Array<{ id: string; name?: string; reason?: string }>;
  [k: string]: unknown;
}

export interface PluginRunApiClient {
  listPipelines(opts?: RequestOptions): Promise<PipelineSummary[]>;
  getPipeline(id: string, opts?: RequestOptions): Promise<PipelineDefResponse>;
  runPipeline(
    id: string,
    configOverrides?: Record<string, Record<string, unknown>>,
  ): Promise<{ run_id?: string; job_id?: string }>;
  getRun(runId: string, opts?: RequestOptions): Promise<PipelineRunResponse>;
  getJob(jobId: string, opts?: RequestOptions): Promise<{ status?: string; error?: string; result?: PipelineRunResponse }>;
  getSegments(runId: string, opts?: RequestOptions): Promise<PipelineSegmentsResponse>;
  saveSegments(body: {
    run_id: string;
    segments: PipelineSegmentItem[];
    ranges: PipelineRangeItem[];
  }): Promise<Record<string, unknown>>;
  adjudicate(
    runId: string,
    action: 'adopt' | 'discard',
    step: 'ks' | 'aw',
    indices?: number[] | null,
  ): Promise<{ changed?: number; total?: number }>;
  regenerate(
    runId: string,
    step: 'ks' | 'aw',
    feedback: string,
  ): Promise<{ job_id?: string }>;
  listRecipes(opts?: RequestOptions): Promise<PipelineRecipeItem[]>;
  getPreflight(
    pipeId: string,
    materialIds: string[],
    opts?: RequestOptions,
  ): Promise<PipelinePreflightResponse>;
  clonePipeline(body: {
    id: string;
    name: string;
    nodes: Array<{ id: string; plugin: string }>;
  }): Promise<Record<string, unknown>>;
  saveMaterial(params: {
    run_id: string;
    artifact?: string;
    node_id?: string;
    port?: string;
    tags?: string[];
  }): Promise<{ ok?: boolean; id: string; dedup?: boolean; title?: string }>;
}

export const defaultPluginRunApi: PluginRunApiClient = {
  async listPipelines(opts) {
    const d = await getJSON<{ pipelines?: PipelineSummary[]; pipes?: PipelineSummary[] }>(
      '/api/pipelines',
      opts,
    );
    return Array.isArray(d?.pipelines) ? d.pipelines : Array.isArray(d?.pipes) ? d.pipes : [];
  },

  getPipeline(id, opts) {
    return getJSON<PipelineDefResponse>(`/api/pipelines/${encodeURIComponent(id)}`, opts);
  },

  runPipeline(id, configOverrides) {
    const body: Record<string, unknown> = { id, confirm: true };
    if (configOverrides && Object.keys(configOverrides).length) {
      body.config_overrides = configOverrides;
    }
    return postJSON<{ run_id?: string; job_id?: string }>('/api/pipelines/run', body);
  },

  getRun(runId, opts) {
    return getJSON<PipelineRunResponse>(`/api/pipelines/runs/${encodeURIComponent(runId)}`, opts);
  },

  getJob(jobId, opts) {
    return getJSON<{ status?: string; error?: string; result?: PipelineRunResponse }>(
      `/api/jobs/${encodeURIComponent(jobId)}`,
      opts,
    );
  },

  getSegments(runId, opts) {
    return getJSON<PipelineSegmentsResponse>(
      `/api/pipelines/runs/${encodeURIComponent(runId)}/segments`,
      opts,
    );
  },

  saveSegments(body) {
    return postJSON<Record<string, unknown>>('/api/pipelines/runs/segments', {
      ...body,
      confirm: true,
    });
  },

  adjudicate(runId, action, step, indices) {
    const body: Record<string, unknown> = { step, confirm: true };
    if (indices != null) body.indices = indices;
    return postJSON<{ changed?: number; total?: number }>(
      `/api/pipelines/runs/${encodeURIComponent(runId)}/${action}`,
      body,
    );
  },

  regenerate(runId, step, feedback) {
    return postJSON<{ job_id?: string }>(
      `/api/pipelines/runs/${encodeURIComponent(runId)}/regenerate`,
      { step, feedback, confirm: true },
    );
  },

  async listRecipes(opts) {
    const d = await getJSON<{ recipes?: PipelineRecipeItem[] }>('/api/pipelines/recipes', opts);
    return Array.isArray(d?.recipes) ? d.recipes : [];
  },

  getPreflight(pipeId, materialIds, opts) {
    const sp = new URLSearchParams();
    sp.set('id', pipeId);
    if (materialIds.length) sp.set('material_ids', materialIds.join(','));
    return getJSON<PipelinePreflightResponse>(`/api/pipelines/preflight?${sp.toString()}`, opts);
  },

  clonePipeline(body) {
    return postJSON<Record<string, unknown>>('/api/pipelines', {
      ...body,
      confirm: true,
    });
  },

  saveMaterial(params) {
    return postJSON<{ ok?: boolean; id: string; dedup?: boolean; title?: string }>(
      '/api/pipelines/runs/save-material',
      { confirm: true, ...params },
    );
  },
};
