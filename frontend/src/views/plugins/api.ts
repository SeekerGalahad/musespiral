/**
 * `#plugins`（插件中心）类型化 API 客户端。
 */

import { getJSON, postJSON, type RequestOptions } from '../../core/api';

export interface PluginPortDef {
  type: string;
  required?: boolean;
  description?: string;
}

export interface PluginManifest {
  id: string;
  version?: string;
  kind: 'source' | 'process' | 'sink' | string;
  name?: { zh?: string; en?: string };
  description?: { zh?: string; en?: string };
  uses_ai?: boolean;
  inputs?: Record<string, PluginPortDef>;
  outputs?: Record<string, PluginPortDef>;
  permissions?: string[];
  requires?: string[];
  runtime?: {
    type?: string;
    entry?: string;
    timeout_s?: number;
  };
  [k: string]: unknown;
}

export interface PluginEntry {
  manifest: PluginManifest;
  source?: 'builtin' | 'user' | string;
}

export interface SkippedPlugin {
  dir?: string;
  reason?: string;
}

export interface PluginsListResponse {
  plugins?: PluginEntry[];
  skipped?: SkippedPlugin[];
}

export interface PluginDepItem {
  cmd: string;
  found?: boolean;
  path?: string;
}

export interface PluginCheckResponse {
  deps?: PluginDepItem[];
  err?: string;
}

export interface CreatePipelinePayload {
  id: string;
  name: string;
  nodes: Array<{ id: string; plugin: string }>;
}

export interface PluginsApiClient {
  list(opts?: RequestOptions): Promise<PluginsListResponse>;
  refresh(): Promise<Record<string, unknown>>;
  checkDeps(id: string, opts?: RequestOptions): Promise<PluginCheckResponse>;
  createPipeline(payload: CreatePipelinePayload): Promise<Record<string, unknown>>;
}

export const defaultPluginsApi: PluginsApiClient = {
  list(opts) {
    return getJSON<PluginsListResponse>('/api/plugins', opts);
  },

  refresh() {
    return postJSON<Record<string, unknown>>('/api/plugins/refresh', { confirm: true });
  },

  checkDeps(id, opts) {
    return getJSON<PluginCheckResponse>(`/api/plugins/${encodeURIComponent(id)}/check`, opts);
  },

  createPipeline(payload) {
    return postJSON<Record<string, unknown>>('/api/pipelines', {
      ...payload,
      confirm: true,
    });
  },
};
