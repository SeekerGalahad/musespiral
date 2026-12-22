/**
 * Studio 2.0 Phase 1 · S3 纯模型与契约面 Vitest 锁（正典 §6.1 S3 验收 ③④ 的数据基础）。
 *
 * 锁死：档案 key 三态、预设挑档案（与后端同规则）、4 场景预设变更预览
 * （Q3 撤销隔离：缺侧拒生成、不改即不写）、用量条聚合、KB 三态、MCP 串、
 * 发布通道灯、六分区表与 `ms:set2:` 记忆容错。
 */
import { describe, expect, it } from 'vitest';

import {
  SECTION_STORAGE_KEY,
  SETTINGS_SECTIONS,
  normalizeSectionId,
  readStoredSection,
  storeSection,
} from '../settings_v2_contract';
import {
  budgetText,
  buildPresetPreview,
  healthLights,
  kbRows,
  mcpSnippet,
  pickProfile,
  isPlaceholderEndpoint,
  profileRows,
  profileState,
  usageBars,
} from '../settings_v2_model';
import { SETTINGS_FIXTURE } from './settings_v2_fixture';
import { memoryStorage } from './settings_v2_test_dom';

const GROUPS = SETTINGS_FIXTURE.ai.profiles.routing_groups;

describe('settings_v2_model：档案三态与分组路由', () => {
  it('key 三态：有 key=已配置 · 本地无 key=免凭据 · 云端无 key=未配置', () => {
    expect(profileState({ has_key: true })).toBe('ok');
    expect(profileState({ has_key: false, is_local: true })).toBe('free');
    expect(profileState({ has_key: false, base_url: 'http://localhost:11434/v1' })).toBe('free');
    expect(profileState({ has_key: false, base_url: 'https://api.example.com' })).toBe('miss');
  });

  it('档案行标出默认档案与本机免费', () => {
    const rows = profileRows(SETTINGS_FIXTURE);
    expect(rows.map((r) => r.name)).toEqual(['cloud-main', 'local-free']);
    expect(rows[0]).toMatchObject({ isDefault: true, local: false, state: 'ok' });
    expect(rows[1]).toMatchObject({ isDefault: false, local: true, state: 'free' });
  });

  it('预设挑档案与后端同规则（默认命中该侧 → 用它，否则名字序最小）', () => {
    const profiles = {
      zeta: { is_local: true }, alpha: { is_local: true }, cloud: { is_local: false },
    };
    expect(pickProfile(profiles, true, 'zeta')).toBe('zeta');
    expect(pickProfile(profiles, true, 'cloud')).toBe('alpha');
    expect(pickProfile({ cloud: { is_local: false } }, true, 'cloud')).toBeNull();
  });
});

describe('settings_v2_model：4 场景预设变更预览（Q3 撤销隔离）', () => {
  it('local_hybrid 四组全覆盖，目标侧与后端 PRESETS.targets 一致', () => {
    const preview = buildPresetPreview('local_hybrid', GROUPS, SETTINGS_FIXTURE);
    expect(preview.rows.map((r) => [r.groupId, r.to])).toEqual([
      ['writing_core', 'cloud-main'],
      ['bulk_extract', 'local-free'],
      ['fast_assist', 'local-free'],
      ['analysis_reduce', 'cloud-main'],
    ]);
    expect(Object.keys(preview.routes).sort()).toEqual(['book_digest', 'compose', 'digest', 'title']);
    expect(preview.routes.digest).toBe('local-free');
  });

  it('cloud_quality 全组走主笔档案；混合组 from 显示「混合」且计为已改动', () => {
    const preview = buildPresetPreview('cloud_quality', GROUPS, SETTINGS_FIXTURE);
    expect(new Set(Object.values(preview.routes))).toEqual(new Set(['cloud-main']));
    const fast = preview.rows.find((r) => r.groupId === 'fast_assist');
    expect(fast?.from).toBe('混合');
    expect(fast?.changed).toBe(true);
  });

  it('缺本机档案时拒绝生成预览（绝不静默退化成全走默认）', () => {
    const payload = {
      ai: { profiles: { default: 'cloud', profiles: { cloud: { is_local: false } }, routing_groups: [] } },
    };
    expect(() => buildPresetPreview('local_hybrid', [], payload)).toThrow(/本机回环端点档案/);
  });

  it('未知预设 id 直接报错', () => {
    expect(() => buildPresetPreview('nope', GROUPS, SETTINGS_FIXTURE)).toThrow(/未知预设/);
  });
});

describe('settings_v2_model：用量 / KB / MCP / 健康灯', () => {
  it('用量条按「任务 · 档案」聚合且相对最大值百分比', () => {
    const bars = usageBars([
      { task: 'compose', profile: 'cloud', calls: 4 },
      { task: 'compose', profile: 'cloud', calls: 2 },
      { task: 'digest', profile: 'local', calls: 3 },
    ]);
    expect(bars[0]).toEqual({ name: 'compose · cloud', calls: 6, pct: 100 });
    expect(bars[1]).toEqual({ name: 'digest · local', calls: 3, pct: 50 });
    expect(budgetText({ daily_calls: 200, daily_out_chars: 40000 })).toBe('日预算 200 次 / 40000 字');
  });

  it('KB 表三态：就绪 / 缺失', () => {
    const rows = kbRows(SETTINGS_FIXTURE);
    expect(rows.map((r) => r.state)).toEqual(['就绪', '缺失']);
    expect(rows[1].missing).toBe(true);
  });

  it('MCP 配置串 = command + 只读参数，候选参数单列', () => {
    const snippet = mcpSnippet(SETTINGS_FIXTURE);
    expect(snippet.line).toBe('musespiral mcp serve --read-only');
    expect(snippet.argsCandidates).toEqual(['mcp', 'serve', '--allow-candidates']);
  });

  it('发布通道灯覆盖凭证/四平台/图床/磁盘，只显示名称与布尔', () => {
    const lights = healthLights({
      credentials: { configured: true, accounts: 2 },
      imagehost: { default: 'local' },
      cookies: { xhs: true },
      disk_free_gb: 3.5,
    });
    expect(lights[0]).toMatchObject({ label: '发布凭证', state: 'ok', detail: '2 个账号' });
    expect(lights.find((l) => l.label === '小红书登录态')?.state).toBe('ok');
    expect(lights.find((l) => l.label === '视频号登录态')?.state).toBe('miss');
    expect(lights.find((l) => l.label === '磁盘')?.state).toBe('warn');
    expect(healthLights(null)[0].state).toBe('err');
    const withBackend = healthLights({ jobs_backend: 'sqlite' });
    expect(withBackend.find((l) => l.label === '任务后端')).toMatchObject({ state: 'ok', detail: 'sqlite' });
  });
});

describe('settings_v2_contract：六分区与 ms:set2: 记忆', () => {
  it('六分区 id/label 齐备且顺序锁定', () => {
    expect(SETTINGS_SECTIONS.map((s) => s.id)).toEqual([
      'ai', 'style', 'knowledge', 'publish', 'maintain', 'appearance',
    ]);
    expect(SETTINGS_SECTIONS.map((s) => s.label)).toEqual([
      'AI 算力与预算', '创作风格与提示词', '知识库与外部桥接',
      '发布通道与图床', '数据维护与灾备', '外观与快捷键',
    ]);
  });

  it('未知分区回落 ai；记忆键固定 ms:set2:section', () => {
    expect(normalizeSectionId('nope')).toBe('ai');
    expect(normalizeSectionId(undefined)).toBe('ai');
    const storage = memoryStorage();
    storeSection('maintain', storage);
    expect(storage.dump()[SECTION_STORAGE_KEY]).toBe('maintain');
    expect(readStoredSection(storage)).toBe('maintain');
    expect(readStoredSection(null)).toBe('ai');
  });

  it('识别 127.0.0.1:9 等占位/不可达端点（OPT-12）', () => {
    expect(isPlaceholderEndpoint('http://127.0.0.1:9/v1')).toBe(true);
    expect(isPlaceholderEndpoint('http://localhost:9')).toBe(true);
    expect(isPlaceholderEndpoint('http://0.0.0.0:8080/v1')).toBe(true);
    expect(isPlaceholderEndpoint('https://stub.invalid/v1')).toBe(true);
    expect(isPlaceholderEndpoint('http://127.0.0.1:11434/v1')).toBe(false);
    expect(isPlaceholderEndpoint('https://api.example.com/v1')).toBe(false);
  });

  it('存储抛错时静默回落（隐私模式不炸设置页）', () => {
    const bad = {
      getItem: (): string | null => { throw new Error('denied'); },
      setItem: (): void => { throw new Error('denied'); },
    };
    expect(readStoredSection(bad)).toBe('ai');
    expect(() => storeSection('style', bad)).not.toThrow();
  });
});
