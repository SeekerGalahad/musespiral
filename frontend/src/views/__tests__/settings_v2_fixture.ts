/**
 * `settings_v2*.test.ts` 共用夹具：GET /api/settings 读面样例 + SettingsPanelCtx 假件。
 *
 * 夹具形状 = 正典 §2.3 增量读面（routing_groups 四组 / profiles.is_local / tts /
 * embedding / mcp_snippet），与本轨 S2 的 `tests/test_settings_v2_api.py` 同形。
 */
import { vi } from 'vitest';

import { hostEl, memoryStorage, type FakeEl } from './settings_v2_test_dom';

export const flush = (): Promise<void> => new Promise((r) => setTimeout(r, 0));

export const SETTINGS_FIXTURE = {
  kb: {
    root: '/Users/demo/kb', root_exists: true, origin: 'kb_sources.json',
    sources: [
      { key: 'src-analysis', label: '源码分析', relpath: '13-source-analysis', exists: true },
      { key: 'src-missing', label: '缺失源', relpath: 'docs/missing', exists: false },
    ],
  },
  ai: {
    profiles: {
      default: 'cloud-main',
      routing: { compose: 'cloud-main', digest: 'local-free' },
      tasks: ['compose', 'digest', 'title', 'book_digest'],
      profiles: {
        'cloud-main': { base_url: 'https://api.example.com/v1', model: 'm-large', has_key: true, is_local: false },
        'local-free': { base_url: 'http://127.0.0.1:11434/v1', model: 'm-small', has_key: false, is_local: true },
      },
      routing_groups: [
        { id: 'writing_core', label: '主笔写作与深度审改', desc: '起草', tasks: ['compose'], current_profile: 'cloud-main', mixed: false },
        { id: 'bulk_extract', label: '大批量提取与拆书扫描', desc: '提取', tasks: ['digest'], current_profile: 'local-free', mixed: false },
        { id: 'fast_assist', label: '轻快行内辅助', desc: '辅助', tasks: ['title'], current_profile: 'cloud-main', mixed: true },
        { id: 'analysis_reduce', label: '跨源综合与全局汇总', desc: '汇总', tasks: ['book_digest'], current_profile: 'cloud-main', mixed: false },
      ],
    },
    media: {
      default: 'imgbox',
      profiles: { imgbox: { base_url: 'https://img.example.com/v1', model: 'm-img', has_key: true } },
    },
    style: { content: '我的写作习惯', habits_count: 3 },
    prompts: {
      tasks: ['compose', 'digest'],
      overrides: { compose: '我的 compose 覆盖' },
      slots: ['{{style}}', '{{sources}}'],
    },
  },
  tts: { engine: 'edge_tts', voices_count: 14, local_endpoint: null },
  embedding: { host: 'http://127.0.0.1:11434', model: 'bge-m3', install_hint: 'Ollama 未运行或未就绪。' },
  mcp_snippet: {
    command: 'musespiral',
    args_readonly: ['mcp', 'serve', '--read-only'],
    args_candidates: ['mcp', 'serve', '--allow-candidates'],
  },
};

export const makeCtx = (post = vi.fn(async () => ({}))) => {
  const storage = memoryStorage();
  return {
    storage,
    getSettings: vi.fn(async () => SETTINGS_FIXTURE),
    postSettingsAi: post,
    api: {
      getJSON: vi.fn(async (path: string) => {
        if (path.startsWith('/api/ai/usage')) {
          return { rows: [{ task: 'compose', profile: 'cloud-main', calls: 5 }] };
        }
        if (path === '/api/ai/budget') return { budget: { daily_calls: 200, daily_out_chars: 40000 } };
        return {};
      }),
      postJSON: vi.fn(async () => ({ ok: true, indexed: 3, skipped_unchanged: 7 })),
    },
    toast: vi.fn(),
    openModal: vi.fn(),
    adoptLegacy: vi.fn((id: string) => ({ node: hostEl(id), release: vi.fn() })),
    loaders: {
      voiceDistill: vi.fn(async () => ({ mountVoiceDistill: () => ({ destroy: vi.fn() }) })),
      backupBadge: vi.fn(async () => ({ mountBackupBadge: () => ({ destroy: vi.fn() }) })),
      lanDropDrawer: vi.fn(async () => ({ mountCaptureDrawer: () => ({ destroy: vi.fn() }) })),
    },
  };
};

/** 整棵子树文本拼接——断言「用户能看到这些字」（textarea 内容走 value，不在此列）。 */
export const fullText = (node: FakeEl): string => node.all().map((n) => n.textContent).join(' ');

export const findBtn = (root: FakeEl, text: string): FakeEl =>
  root.all().find((n) => n.tagName === 'BUTTON' && n.textContent === text) as FakeEl;
