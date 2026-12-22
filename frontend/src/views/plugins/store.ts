/**
 * `#plugins`（插件中心）纯状态、契约校验与展示助手（零 DOM 依赖）。
 */

import type { PluginManifest } from './api';

export const PG_PERM: Record<string, string> = {
  'fs:read': '读输入文件（workspace 与 inputs 路径）',
  'fs:write:tmp': '写临时目录',
  'fs:write:output': '写产物目录',
  'net:none': '零外联',
  'net:http': '允许 HTTP 出网（安装时需明确批准）',
  'exec:subprocess': '可启动子进程（安装时需明确批准）',
};

export const PG_KINDS: Record<string, string> = {
  source: '输入',
  process: '处理',
  sink: '输出',
};

export interface PipelineDraftNode {
  id: string;
  plugin: PluginManifest | null;
}

export interface PluginsHashParams {
  mode: 'list' | 'detail' | 'build';
  detailId: string;
  seed: string;
  legacy: boolean;
}

export function pluginName(m: PluginManifest | null | undefined): string {
  return (m?.name?.zh || m?.id || '').trim();
}

export function pluginDesc(m: PluginManifest | null | undefined): string {
  return (m?.description?.zh || '').trim();
}

export function pluginDescBrief(m: PluginManifest | null | undefined): string {
  let s = pluginDesc(m).replace(/\r/g, '');
  s = s.split(/[\n。；;]/)[0] || s;
  s = s.replace(/`[^`]*`/g, '').replace(/\[[^\]]*\]\([^)]*\)/g, '');
  s = s.replace(/[（(][^）)]*(task=|JSON|dep|node_id|v1\s*契约)[^）)]*[）)]/gi, '');
  s = s.replace(/\b(MISSING_DEP|JSON\s+anchors?|frontmatter|artifacts?|config\.[a-z_.]+)\b/gi, '');
  s = s.replace(/\s{2,}/g, ' ').replace(/^[，,、\s]+|[，,、\s]+$/g, '').trim();
  if (s.length > 52) {
    s = `${s.slice(0, 52).replace(/[，,、\s]\S*$/, '')}…`;
  }
  return s || '见详情';
}

export function pluginIoSummary(m: PluginManifest | null | undefined): string {
  const ins = Object.values(m?.inputs ?? {}).map((p) => p.type);
  const outs = Object.values(m?.outputs ?? {}).map((p) => p.type);
  return `${ins.join('+') || '—'} → ${outs.join('+') || '—'}`;
}

export function pluginIoRows(
  m: PluginManifest | null | undefined,
): Array<{ dir: 'in' | 'out'; name: string; type: string; note: string }> {
  const rows: Array<{ dir: 'in' | 'out'; name: string; type: string; note: string }> = [];
  for (const [k, p] of Object.entries(m?.inputs ?? {})) {
    rows.push({
      dir: 'in',
      name: k,
      type: p?.type || '',
      note: p?.required === false ? '输入 · 可选' : '输入 · 必需',
    });
  }
  for (const [k, p] of Object.entries(m?.outputs ?? {})) {
    rows.push({
      dir: 'out',
      name: k,
      type: p?.type || '',
      note: '输出',
    });
  }
  return rows;
}

export function highlightManifestJson(
  json: string,
  esc: (v: unknown) => string,
): string {
  return esc(json)
    .split('\n')
    .map((line) => {
      const m = line.match(/^(\s*)&quot;([^&]+)&quot;:(\s)(.*)$/);
      if (!m) return line;
      const val = m[4];
      const strMatch = val.match(/^(&quot;.*&quot;)(,?)$/);
      return (
        `${m[1]}<span class="ms-pg2-k">&quot;${m[2]}&quot;</span>:${m[3]}` +
        (strMatch ? `<span class="ms-pg2-s">${strMatch[1]}</span>${strMatch[2]}` : val)
      );
    })
    .join('\n');
}

export function typesCompatible(a: unknown, b: unknown): boolean {
  return typeof a === 'string' && typeof b === 'string' && a === b;
}

/**
 * 流水线静态契约校验（镜像后端 `validate_pipeline_contract`）：
 * 1) 至少 1 个节点且 node.id 非空唯一；
 * 2) source 仅能位于开头（index 0）；
 * 3) sink 仅能位于结尾（index n-1）；
 * 4) index > 0 的每个必需输入端口必须由更早节点的某个输出端口供给（类型完全相等）。
 */
export function validatePipelineChain(nodes: PipelineDraftNode[]): string[] {
  const errs: string[] = [];
  const n = nodes.length;
  if (!n) {
    errs.push('流水线至少需要一个节点');
    return errs;
  }

  const seen = new Set<string>();
  for (let i = 0; i < n; i += 1) {
    const id = String(nodes[i]?.id ?? '').trim();
    if (!id) {
      errs.push(`节点[${i}] 缺少非空 id`);
    } else if (seen.has(id)) {
      errs.push(`节点 id 重复: ${id}（workspace 按 node_id 存取，重复会互相覆盖）`);
    } else {
      seen.add(id);
    }
  }

  for (let i = 0; i < n; i += 1) {
    const m = nodes[i]?.plugin;
    if (!m) continue;
    const label =
      nodes[i].id && nodes[i].id !== m.id
        ? `${nodes[i].id}（${m.id}）`
        : nodes[i].id || `#${i}`;

    if (m.kind === 'source' && i !== 0) {
      errs.push(`节点[${i}] ${label} 是 source，只能位于流水线开头`);
    }
    if (m.kind === 'sink' && i !== n - 1) {
      errs.push(`节点[${i}] ${label} 是 sink，只能位于流水线结尾`);
    }
    if (i === 0) continue;

    const earlierOuts: string[] = [];
    for (let j = 0; j < i; j += 1) {
      const pm = nodes[j]?.plugin;
      if (!pm?.outputs) continue;
      for (const outDef of Object.values(pm.outputs)) {
        if (outDef?.type) earlierOuts.push(outDef.type);
      }
    }

    for (const [pk, p] of Object.entries(m.inputs ?? {})) {
      if (p?.required === false) continue;
      const fed = earlierOuts.some((t) => typesCompatible(t, p?.type));
      if (!fed) {
        errs.push(`节点[${i}] ${label} 必需输入端口 ${pk}（type=${p?.type ?? ''}）未被任何更早节点的输出供给`);
      }
    }
  }

  return errs;
}

export function buildOrderedDraftNodes(
  order: string[],
  byId: Record<string, PluginManifest>,
): PipelineDraftNode[] {
  let src: PluginManifest | null = null;
  let sink: PluginManifest | null = null;
  const procs: PluginManifest[] = [];
  for (const id of order) {
    const m = byId[id];
    if (!m) continue;
    if (m.kind === 'source') src = m;
    else if (m.kind === 'sink') sink = m;
    else procs.push(m);
  }
  const out: PipelineDraftNode[] = [];
  if (src) out.push({ id: src.id, plugin: src });
  for (const p of procs) out.push({ id: p.id, plugin: p });
  if (sink) out.push({ id: sink.id, plugin: sink });
  return out;
}

export function slugifyPipelineName(name: string, nowMs = Date.now()): string {
  const s = String(name || '')
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/^-+|-+$/g, '');
  return s || `pl-${nowMs.toString(36)}`;
}

export function parsePluginsHash(hash: string): PluginsHashParams {
  const raw = String(hash || '').replace(/^#/, '');
  const qIdx = raw.indexOf('?');
  if (qIdx < 0) {
    return { mode: 'list', detailId: '', seed: '', legacy: false };
  }
  const sp = new URLSearchParams(raw.slice(qIdx + 1));
  const leg = sp.get('legacy_plugins') || '';
  const legacy = leg === '1' || leg.toLowerCase() === 'true';
  if (sp.has('new')) {
    return { mode: 'build', detailId: '', seed: sp.get('seed') || '', legacy };
  }
  const d = sp.get('d') || '';
  if (d) {
    return { mode: 'detail', detailId: d, seed: '', legacy };
  }
  return { mode: 'list', detailId: '', seed: '', legacy };
}
