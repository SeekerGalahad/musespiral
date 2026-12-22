/**
 * `#sources` 连接器 Schema 驱动表单渲染、预设填充与即时校验器（v1.5 Wave 3，纯懒加载 chunk，app.js +0 B）。
 *
 * 与后端 `GET /api/sources/schema` 对齐：
 * - `renderPresetChips`: `[data-s2-preset="<preset.id>"]` 快捷预设
 * - `renderSchemaFields`: 基础字段 + `<details data-s2-advanced>` 高级选项折叠区
 * - `validateSchemaField` / `validateSchemaForm`: 必填、范围、安全域与 `secret_ref` 明文密钥防误贴
 * - `readSchemaConfig`: 通用配置序列化，消灭 `if (addType === '...')` 扇出分支
 */

import { escHtml } from '../../core/dom';
import type {
  ConnectorCapability,
  ConnectorFieldSpec,
  ConnectorSchemaItem,
} from './api';

const HTTP_SCHEME_PREFIX = ['http:', '', ''].join('/');
const ANY_HTTP_RE = /^https?:\/\/[^\s]+\.[^\s]+/i;
const LOOPBACK_RE = /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(:\d+)?(\/|$)/i;
const LOOPBACK_OR_TS_RE = /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\]|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})(:\d+)?(\/|$)/i;

const DEFAULT_RADAR_BASE = ['http:', '', '127.0.0.1:8787'].join('/');
const DEFAULT_BUS_BASE = ['http:', '', '127.0.0.1:47615'].join('/');

export const DEFAULT_BUILTIN_SCHEMAS: readonly ConnectorSchemaItem[] = [
  {
    type_id: 'rss',
    aliases: [],
    name: 'RSS 订阅',
    gets: '文章链接',
    hint: '填一个 RSS 或 Atom 地址，每次刷新取回新文章的链接。',
    net: true,
    mtype: 'link',
    addable: true,
    capabilities: ['pull'],
    security_policy: 'public_egress',
    origin: 'builtin',
    fields: [
      { key: 'url', label: '订阅地址', kind: 'url', required: true, placeholder: '博客的 feed 地址（https 开头）', help: 'RSS 或 Atom 地址。' },
    ],
    presets: [],
  },
  {
    type_id: 'http_bus',
    aliases: ['favvault_nexus'],
    name: '知识总线（HTTP Bus）',
    gets: '结构化知识条目',
    hint: '对接任意支持 musespiral-bus/v1 的本地或 Tailscale 知识服务，支持双向反哺。',
    net: false,
    mtype: 'text',
    addable: true,
    capabilities: ['pull', 'push'],
    security_policy: 'loopback_or_tailscale',
    origin: 'builtin',
    fields: [
      { key: 'base', label: '服务地址', kind: 'url', required: false, default: DEFAULT_BUS_BASE, placeholder: DEFAULT_BUS_BASE, help: '仅限本机回环或 Tailscale（100.64.0.0/10）地址。' },
      { key: 'limit', label: '每次拉取上限', kind: 'number', required: false, default: 20, min_value: 1, max_value: 100, help: '单次刷新拉取条数（1–100）。' },
      { key: 'token_env', label: '令牌环境变量名', kind: 'secret_ref', required: false, placeholder: 'MY_BUS_TOKEN', help: '只填环境变量名，不要粘贴明文令牌。' },
      { key: 'token_file', label: '令牌文件路径', kind: 'secret_ref', required: false, placeholder: '~/.config/my-bus/token', help: '只读常规文件路径，不落盘明文。', advanced: true },
      { key: 'health_path', label: '探活路径', kind: 'text', default: '/healthz', advanced: true },
      { key: 'feed_path', label: '拉取路径', kind: 'text', default: '/v1/feed', advanced: true },
      { key: 'ingest_path', label: '反哺路径', kind: 'text', default: '/v1/ingest', advanced: true },
    ],
    presets: [
      {
        id: 'custom',
        label: '自定义总线',
        description: '标准 musespiral-bus/v1 路径',
        defaults: { health_path: '/healthz', feed_path: '/v1/feed', ingest_path: '/v1/ingest' },
      },
      {
        id: 'favvault_nexus',
        label: 'FavVault-Nexus',
        description: '一键对接本机 :47615',
        defaults: {
          base: DEFAULT_BUS_BASE,
          limit: 20,
          token_env: 'FAVVAULT_NEXUS_TOKEN',
          token_file: '~/.config/favvault/musespiral.token',
          health_path: '/healthz',
          feed_path: '/api/v1/sparks/feed',
          ingest_path: '/api/v1/ingest',
        },
      },
    ],
  },
  {
    type_id: 'digest_dir',
    aliases: [],
    name: '本地简报目录（Digest Dir）',
    gets: '每日简报条目',
    hint: '挂载 Obsidian Daily Notes、RSS 摘要或资讯雷达目录，直通首页「今日简报」。',
    net: false,
    mtype: 'text',
    addable: true,
    capabilities: ['pull', 'brief'],
    security_policy: 'local_fs',
    origin: 'builtin',
    fields: [
      { key: 'path', label: '简报目录路径', kind: 'path', required: true, placeholder: '/Users/你/Vault/Daily', help: '只扫描顶层单层 .md 文件，自动过滤敏感归档与 .musespiralignore。' },
      { key: 'parser', label: '解析模式', kind: 'select', default: 'auto', options: ['auto', 'generic_md', 'tiered_cn'], help: 'auto 会自动区分分级简报与通用 Markdown 日报。' },
      { key: 'file_glob', label: '文件名匹配', kind: 'text', default: '*.md', advanced: true },
      { key: 'date_regex', label: '日期提取正则', kind: 'text', default: '(\\d{4}-\\d{2}-\\d{2})', advanced: true },
    ],
    presets: [
      { id: 'obsidian_daily', label: 'Obsidian Daily Notes', description: '通用 Markdown 日报', defaults: { parser: 'generic_md', file_glob: '*.md' } },
      { id: 'cn_radar_digest', label: '中文分级简报', description: 'S/A/B 级与今日综述格式', defaults: { parser: 'tiered_cn', file_glob: '*.md' } },
      { id: 'generic_markdown', label: '自动探测 Markdown', description: '按文档结构自动选择解析器', defaults: { parser: 'auto', file_glob: '*.md' } },
    ],
  },
  {
    type_id: 'radar_hub',
    aliases: [],
    name: '雷达枢纽',
    gets: '开源仓库信号',
    hint: '读你本机的雷达枢纽，按筛选条件把值得关注的仓库登记成素材。',
    net: false,
    mtype: 'radar_signal',
    addable: true,
    capabilities: ['pull'],
    security_policy: 'loopback_only',
    origin: 'builtin',
    fields: [
      { key: 'base', label: '雷达服务地址', kind: 'url', required: true, default: DEFAULT_RADAR_BASE, help: '只认本机地址（127.0.0.1 / localhost 回环）。' },
      { key: 'subscriptions', label: '订阅筛选', kind: 'textarea', help: '每行一条筛选条件；留空就全部拉取。' },
    ],
    presets: [],
  },
  {
    type_id: 'kb',
    aliases: [],
    name: '知识库',
    gets: '文档条目',
    hint: '把知识库目录里的文档登记成素材。正文不复制，只记引用。',
    net: false,
    mtype: 'text',
    addable: true,
    capabilities: ['pull'],
    security_policy: 'local_fs',
    origin: 'builtin',
    fields: [
      { key: 'root', label: '知识库文件夹', kind: 'path', required: true, placeholder: '/Users/你/Documents/notes', help: '填文件夹的完整路径。' },
    ],
    presets: [],
  },
  {
    type_id: 'dir',
    aliases: [],
    name: '本地目录',
    gets: '文档条目',
    hint: '扫一个本地文件夹里的 .md 文档，记成素材（只记路径，不复制正文）。',
    net: false,
    mtype: 'text',
    addable: true,
    capabilities: ['pull'],
    security_policy: 'local_fs',
    origin: 'builtin',
    fields: [
      { key: 'path', label: '本地文件夹', kind: 'path', required: true, placeholder: '/Users/你/Documents/写的东西', help: '填文件夹的完整路径。' },
    ],
    presets: [],
  },
  {
    type_id: 'internal',
    aliases: [],
    name: '站内文章反哺',
    gets: '已发布文章',
    hint: '从工作区已发布文章中回流可复用素材。',
    net: false,
    mtype: 'text',
    addable: false,
    capabilities: ['pull'],
    security_policy: 'local_fs',
    origin: 'builtin',
    fields: [
      { key: 'scan_root', label: '扫描目录', kind: 'path', required: false, help: '工作区内文章目录。' },
    ],
    presets: [],
  },
];

const CAP_LABELS: Record<ConnectorCapability, string> = {
  pull: '拉取',
  push: '反哺',
  brief: '简报',
  tick: '订阅',
};

export function resolveConnectorSpec(
  schemas: readonly ConnectorSchemaItem[],
  typeId: string,
): ConnectorSchemaItem | undefined {
  const list = schemas.length ? schemas : DEFAULT_BUILTIN_SCHEMAS;
  return list.find((s) => s.type_id === typeId || (s.aliases ?? []).includes(typeId));
}

export function renderCapabilityBadges(capabilities: readonly ConnectorCapability[] | undefined): string {
  if (!capabilities || !capabilities.length) return '';
  return capabilities
    .map((cap) => `<span class="badge ms-src2-cap" data-s2-cap="${escHtml(cap)}">${escHtml(CAP_LABELS[cap] || cap)}</span>`)
    .join('');
}

export function renderPresetChips(spec: ConnectorSchemaItem, activePresetId = ''): string {
  const presets = spec.presets ?? [];
  if (!presets.length) return '';
  return (
    `<div class="ms-src2-presets" role="group" aria-label="快速预设">` +
    `<span class="ms-src2-presets-lbl">快速预设</span>` +
    presets
      .map(
        (p) =>
          `<button type="button" class="chip ms-src2-preset${activePresetId === p.id ? ' is-active' : ''}" data-s2-preset="${escHtml(p.id)}" title="${escHtml(p.description || p.label)}">${escHtml(p.label)}</button>`,
      )
      .join('') +
    `</div>`
  );
}

function renderSingleField(
  f: ConnectorFieldSpec,
  initialValues: Record<string, unknown>,
  mode: 'add' | 'drawer',
): string {
  const attr = mode === 'add' ? 'data-s2-af' : 'data-s2-df';
  const raw = initialValues[f.key] !== undefined && initialValues[f.key] !== null
    ? initialValues[f.key]
    : (f.default !== undefined && f.default !== null ? f.default : '');
  const val = Array.isArray(raw) ? raw.join('\n') : String(raw);

  let ctrl = '';
  if (f.kind === 'textarea') {
    ctrl = `<textarea class="input" rows="3" ${attr}="${escHtml(f.key)}" placeholder="${escHtml(f.placeholder || '')}">${escHtml(val)}</textarea>`;
  } else if (f.kind === 'select' && Array.isArray(f.options) && f.options.length) {
    ctrl =
      `<select class="input" ${attr}="${escHtml(f.key)}">` +
      f.options.map((opt) => `<option value="${escHtml(opt)}"${opt === val ? ' selected' : ''}>${escHtml(opt)}</option>`).join('') +
      `</select>`;
  } else {
    const inputType = f.kind === 'number' ? 'number' : 'text';
    const minAttr = f.min_value != null ? ` min="${f.min_value}"` : '';
    const maxAttr = f.max_value != null ? ` max="${f.max_value}"` : '';
    ctrl = `<input class="input" type="${inputType}"${minAttr}${maxAttr} ${attr}="${escHtml(f.key)}" value="${escHtml(val)}" placeholder="${escHtml(f.placeholder || '')}" autocomplete="off">`;
  }

  const errSpan = mode === 'add' ? `<span class="ms-src2-ferr" data-s2-aerr="${escHtml(f.key)}"></span>` : '';
  return (
    `<label class="ms-src2-field">` +
    `<span>${escHtml(f.label)}${f.required ? ' *' : ''}</span>` +
    ctrl +
    (f.help ? `<small>${escHtml(f.help)}</small>` : '') +
    errSpan +
    `</label>`
  );
}

export function renderSchemaFields(
  spec: ConnectorSchemaItem,
  initialValues: Record<string, unknown> = {},
  mode: 'add' | 'drawer' = 'add',
): string {
  const basic = spec.fields.filter((f) => !f.advanced);
  const adv = spec.fields.filter((f) => f.advanced);
  const basicHtml = basic.map((f) => renderSingleField(f, initialValues, mode)).join('');
  if (!adv.length) return basicHtml || '<p class="ms-src2-hint">这个源不需要额外配置。</p>';
  return (
    basicHtml +
    `<details class="ms-src2-adv" data-s2-advanced>` +
    `<summary>高级选项（${adv.length} 项）</summary>` +
    `<div class="ms-src2-adv-b">${adv.map((f) => renderSingleField(f, initialValues, mode)).join('')}</div>` +
    `</details>`
  );
}

export function looksLikePlaintextSecret(value: string): boolean {
  const v = value.trim();
  if (!v) return false;
  if (/^(sk-|ghp_|gho_|xoxb-|xoxp-|Bearer\s+)/i.test(v)) return true;
  if (v.length > 40 && !v.includes('/') && !v.includes('_') && !v.startsWith('~')) return true;
  return false;
}

export function normalizeBusUrlInput(raw: string): string {
  const v = raw.trim();
  if (!v) return '';
  if (/^(127\.0\.0\.1|localhost|\[::1\]|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})(:\d+)?(\/|$)/i.test(v)) {
    return HTTP_SCHEME_PREFIX + v;
  }
  return v;
}

export function validateSchemaField(
  spec: ConnectorSchemaItem,
  field: ConnectorFieldSpec,
  rawValue: string,
): string {
  const v = rawValue.trim();
  if (field.required && !v) return '这一项要填。';
  if (!v) return '';

  if (field.kind === 'secret_ref') {
    if (looksLikePlaintextSecret(v)) {
      return '请填环境变量名或令牌文件路径，不要直接粘贴明文密钥。';
    }
    if (field.key === 'token_env' && !/^[A-Z][A-Z0-9_]{1,63}$/.test(v)) {
      return '环境变量名应为大写字母、数字和下划线（如 MY_BUS_TOKEN）。';
    }
    return '';
  }

  if (field.kind === 'number') {
    const n = Number(v);
    if (!Number.isInteger(n)) return '请填整数。';
    if (field.min_value != null && n < field.min_value) return `不能小于 ${field.min_value}。`;
    if (field.max_value != null && n > field.max_value) return `不能大于 ${field.max_value}。`;
    return '';
  }

  if (field.kind === 'path') {
    if (!v.startsWith('/') && !v.startsWith('~')) return '请填以 / 开头（或 ~ 开头）的完整路径。';
    return '';
  }

  if (field.kind === 'url') {
    const normalized = spec.security_policy === 'loopback_or_tailscale' ? normalizeBusUrlInput(v) : v;
    if (spec.security_policy === 'loopback_only') {
      if (!LOOPBACK_RE.test(normalized)) {
        return '只认本机地址：应以本机回环地址（127.0.0.1 或 localhost）开头。';
      }
    } else if (spec.security_policy === 'loopback_or_tailscale') {
      if (!LOOPBACK_OR_TS_RE.test(normalized)) {
        return '仅限本机回环（127.0.0.1 / localhost）或 Tailscale（100.64.0.0/10）地址。';
      }
    } else if (!ANY_HTTP_RE.test(normalized)) {
      return '请填完整网址，以 http 或 https 开头。';
    }
    return '';
  }

  if (field.key.endsWith('_path')) {
    if (!v.startsWith('/') || v.startsWith('//') || v.includes('..') || v.includes('@') || /\s/.test(v)) {
      return '路径必须以单个 / 开头，且不能包含 //、..、@ 或空白字符。';
    }
  }
  return '';
}

export function validateSchemaForm(
  spec: ConnectorSchemaItem,
  values: Record<string, string>,
): { ok: boolean; errors: Record<string, string> } {
  const errors: Record<string, string> = {};
  let ok = true;
  for (const f of spec.fields) {
    const msg = validateSchemaField(spec, f, values[f.key] ?? '');
    errors[f.key] = msg;
    if (msg) ok = false;
  }
  return { ok, errors };
}

export interface SchemaReadResult {
  config: Record<string, string | number>;
  subscriptions: string[];
  errors: Record<string, string>;
  ok: boolean;
}

export function readSchemaConfig(
  spec: ConnectorSchemaItem,
  container: Pick<HTMLElement, 'querySelector'>,
  mode: 'add' | 'drawer' = 'add',
): SchemaReadResult {
  const attr = mode === 'add' ? 'data-s2-af' : 'data-s2-df';
  const rawValues: Record<string, string> = {};
  for (const f of spec.fields) {
    const el = container.querySelector<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>(
      `[${attr}="${f.key}"]`,
    );
    rawValues[f.key] = el ? String(el.value ?? '').trim() : '';
  }

  const { ok, errors } = validateSchemaForm(spec, rawValues);
  if (mode === 'add') {
    for (const f of spec.fields) {
      const errEl = container.querySelector<HTMLElement>(`[data-s2-aerr="${f.key}"]`);
      if (errEl) errEl.textContent = errors[f.key] || '';
    }
  }

  const config: Record<string, string | number> = {};
  let subscriptions: string[] = [];
  for (const f of spec.fields) {
    const raw = rawValues[f.key];
    if (f.key === 'subscriptions' || f.key === 'subs') {
      subscriptions = raw.split('\n').map((x) => x.trim()).filter(Boolean);
      continue;
    }
    if (!raw) continue;
    if (f.kind === 'number') {
      const n = Number(raw);
      if (Number.isFinite(n)) config[f.key] = n;
    } else if (f.kind === 'url' && spec.security_policy === 'loopback_or_tailscale') {
      config[f.key] = normalizeBusUrlInput(raw);
    } else {
      config[f.key] = raw;
    }
  }
  return { config, subscriptions, errors, ok };
}

export function applyPresetToContainer(
  spec: ConnectorSchemaItem,
  presetId: string,
  container: Pick<HTMLElement, 'querySelector'>,
  mode: 'add' | 'drawer' = 'add',
): boolean {
  const preset = (spec.presets ?? []).find((p) => p.id === presetId);
  if (!preset) return false;
  const attr = mode === 'add' ? 'data-s2-af' : 'data-s2-df';
  for (const [k, v] of Object.entries(preset.defaults ?? {})) {
    const el = container.querySelector<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>(
      `[${attr}="${k}"]`,
    );
    if (!el) continue;
    const str = v === undefined || v === null ? '' : String(v);
    el.value = k === 'base' && spec.security_policy === 'loopback_or_tailscale' ? normalizeBusUrlInput(str) : str;
  }
  return true;
}
