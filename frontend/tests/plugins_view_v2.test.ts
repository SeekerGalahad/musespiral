/**
 * `#plugins`（插件中心）纯 Node Vitest 单测。
 */

import { describe, expect, it } from 'vitest';
import { escHtml } from '../src/core/dom';
import type { PluginManifest } from '../src/views/plugins/api';
import {
  buildOrderedDraftNodes,
  highlightManifestJson,
  parsePluginsHash,
  pluginDescBrief,
  pluginIoSummary,
  slugifyPipelineName,
  validatePipelineChain,
} from '../src/views/plugins/store';

const srcPlugin: PluginManifest = {
  id: 'src-audio',
  kind: 'source',
  name: { zh: '音频输入' },
  outputs: { audio: { type: 'audio' } },
};

const procPlugin: PluginManifest = {
  id: 'asr-whisper',
  kind: 'process',
  name: { zh: '语音转写' },
  inputs: { audio: { type: 'audio', required: true } },
  outputs: { segs: { type: 'segments' } },
};

const sinkPlugin: PluginManifest = {
  id: 'md-export',
  kind: 'sink',
  name: { zh: 'Markdown 导出' },
  inputs: { segs: { type: 'segments', required: true } },
};

describe('plugins view v2 pure helpers', () => {
  it('validates pipeline contract rules (order, uniqueness, port satisfaction)', () => {
    expect(validatePipelineChain([])).toEqual(['流水线至少需要一个节点']);

    const valid = buildOrderedDraftNodes(['md-export', 'asr-whisper', 'src-audio'], {
      'src-audio': srcPlugin,
      'asr-whisper': procPlugin,
      'md-export': sinkPlugin,
    });
    expect(valid.map((n) => n.id)).toEqual(['src-audio', 'asr-whisper', 'md-export']);
    expect(validatePipelineChain(valid)).toEqual([]);

    // Missing upstream output type
    const missingFeed = validatePipelineChain([
      { id: 'src-audio', plugin: srcPlugin },
      { id: 'md-export', plugin: sinkPlugin },
    ]);
    expect(missingFeed[0]).toContain('必需输入端口 segs');

    // Source not first & sink not last
    const badPos = validatePipelineChain([
      { id: 'md-export', plugin: sinkPlugin },
      { id: 'src-audio', plugin: srcPlugin },
    ]);
    expect(badPos.some((e) => e.includes('sink，只能位于流水线结尾'))).toBe(true);
    expect(badPos.some((e) => e.includes('source，只能位于流水线开头'))).toBe(true);
  });

  it('strips engineering jargon in pluginDescBrief and formats I/O summary', () => {
    const m: PluginManifest = {
      id: 'p1',
      kind: 'process',
      description: { zh: '自动提炼核心观点（task=summarize）。其余细节见 `config.ai.model` 与 MISSING_DEP。' },
      inputs: { text: { type: 'text' } },
      outputs: { article: { type: 'article' } },
    };
    expect(pluginDescBrief(m)).toBe('自动提炼核心观点');
    expect(pluginIoSummary(m)).toBe('text → article');
  });

  it('highlights manifest JSON safely after HTML escaping', () => {
    const html = highlightManifestJson('{\n  "id": "<script>"\n}', escHtml);
    expect(html).toContain('<span class="ms-pg2-k">&quot;id&quot;</span>');
    expect(html).toContain('&lt;script&gt;');
    expect(html).not.toContain('<script>');
  });

  it('parses plugins hash routes and generates deterministic slugs', () => {
    expect(parsePluginsHash('#plugins?d=asr-whisper')).toEqual({
      mode: 'detail',
      detailId: 'asr-whisper',
      seed: '',
      legacy: false,
    });
    expect(parsePluginsHash('#plugins?new=1&seed=src-audio&legacy_plugins=1')).toEqual({
      mode: 'build',
      detailId: '',
      seed: 'src-audio',
      legacy: true,
    });
    expect(slugifyPipelineName('My Flow 01')).toBe('my-flow-01');
    expect(slugifyPipelineName('中文名称', 1000)).toBe('pl-rs');
  });
});
