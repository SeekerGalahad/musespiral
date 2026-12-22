/**
 * `#prompts`（提示词中心）纯 Node Vitest 单测。
 * 覆盖槽位提取与转义安全预览、前后缀 Diff、标签解析与聚合、表单脏状态、
 * 导入冲突 ID 检测、深链参数解析、媒体档案提取与 API URL 构造。
 */

import { describe, expect, it } from 'vitest';
import { escHtml } from '../src/core/dom';
import { buildPromptsListUrl } from '../src/views/prompts/api';
import {
  buildExportFilename,
  computeBodyDiff,
  currentVersion,
  extractAllTags,
  extractMediaProfiles,
  extractSlots,
  findDuplicateIds,
  isFormDirty,
  parsePromptsHash,
  parseTags,
  renderSlotPreview,
  snapshotFromRecord,
} from '../src/views/prompts/store';

describe('prompts view v2 pure helpers', () => {
  it('extractSlots deduplicates trimmed names and ignores empty placeholders', () => {
    const body = '画一只 {{ 动物 }} 在 {{场景}} 里，再画一只 {{动物}}，保留 {{}} 和 {{   }} 原样';
    expect(extractSlots(body)).toEqual(['动物', '场景']);
  });

  it('renderSlotPreview escapes HTML, highlights filled slots, and collects missing slots', () => {
    const body = '<b>{{主体}}</b> 在 {{地点}} 与 {{主体}} 和 {{ }}';
    const { html, missing } = renderSlotPreview(
      body,
      { 主体: '<黑猫>' },
      escHtml,
    );
    expect(missing).toEqual(['地点']);
    expect(html).toContain('&lt;b&gt;');
    expect(html).toContain('<mark class="ms-pm2-slot-fill">&lt;黑猫&gt;</mark>');
    expect(html).toContain('<span class="ms-pm2-slot-miss">{{地点}}</span>');
    expect(html).toContain('{{ }}');
  });

  it('computeBodyDiff highlights minimal changed middle segment', () => {
    const diff = computeBodyDiff('清晨的森林阳光', '清晨的海边阳光', escHtml);
    expect(diff).toBe('清晨的<del class="ms-pm2-diff-del">森林</del><ins class="ms-pm2-diff-ins">海边</ins>阳光');
    expect(computeBodyDiff('same', 'same', escHtml)).toBe('same');
  });

  it('parseTags splits mixed Chinese/English separators and deduplicates', () => {
    expect(parseTags('封面, 极简，暖色调、封面  插画')).toEqual([
      '封面',
      '极简',
      '暖色调',
      '插画',
    ]);
  });

  it('parsePromptsHash parses q, prompt_id, pick, and legacy_prompts', () => {
    expect(parsePromptsHash('#prompts?q=%E5%B0%81%E9%9D%A2&prompt_id=pm-1')).toEqual({
      q: '封面',
      promptId: 'pm-1',
      pickId: '',
      legacy: false,
    });
    expect(parsePromptsHash('#prompts?pick=pm-2&legacy_prompts=1')).toEqual({
      q: '',
      promptId: '',
      pickId: 'pm-2',
      legacy: true,
    });
  });

  it('isFormDirty accurately tracks edits and clean snapshots', () => {
    const rec = {
      id: 'pm-1',
      title: '封面模板',
      tags: ['封面', '暖色'],
      notes: '用于公众号',
      params: { size: '16:9', profile: '' },
      versions: [{ v: 1, body: '旧正文' }, { v: 2, body: '新正文', negative: '水印' }],
    };
    expect(currentVersion(rec)?.v).toBe(2);
    const snap = snapshotFromRecord(rec);
    expect(isFormDirty(snap, { ...snap, tags: [...snap.tags] })).toBe(false);
    expect(isFormDirty({ ...snap, profile: 'flux' }, snap)).toBe(true);
    expect(isFormDirty({ ...snap, tags: ['封面'] }, snap)).toBe(true);
  });

  it('findDuplicateIds and extractAllTags aggregate accurately', () => {
    const existing = new Set(['a', 'b']);
    expect(findDuplicateIds([{ id: 'b' }, { id: 'c' }, { id: 'b' }, {}], existing)).toEqual(['b']);

    const tags = extractAllTags([
      { id: '1', tags: ['封面', '极简'] },
      { id: '2', tags: ['封面', '插画'] },
    ]);
    expect(tags[0]).toEqual({ tag: '封面', count: 2 });
    expect(tags).toHaveLength(3);
  });

  it('extractMediaProfiles handles both object map and array formats', () => {
    const fromObj = extractMediaProfiles({
      ai: {
        media: {
          default: 'flux',
          profiles: {
            flux: { label: 'Flux Pro', model: 'flux-1.1' },
            mj: { name: 'Midjourney', model: 'v6' },
          },
        },
      },
    });
    expect(fromObj.defaultId).toBe('flux');
    expect(fromObj.profiles).toHaveLength(2);
    expect(fromObj.profiles[0]).toEqual({ id: 'flux', label: 'Flux Pro', model: 'flux-1.1' });

    const fromArr = extractMediaProfiles({
      ai: { media: { default: 'p1', profiles: [{ id: 'p1', label: 'P1', model: 'm1' }] } },
    });
    expect(fromArr.profiles).toEqual([{ id: 'p1', label: 'P1', model: 'm1' }]);
  });

  it('buildExportFilename and buildPromptsListUrl format deterministic outputs', () => {
    const dt = new Date(2026, 11, 16, 9, 5);
    expect(buildExportFilename(dt)).toBe('musespiral-prompts-20261216-0905.json');

    expect(
      buildPromptsListUrl({ kind: 'image', starred: true, tag: '封面', q: '极简' }),
    ).toBe('/api/prompts?sort=updated&kind=image&starred=1&tag=%E5%B0%81%E9%9D%A2&q=%E6%9E%81%E7%AE%80');
  });
});
