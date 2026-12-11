/**
 * BUG-B2-2 **行为断言**（缺口 #23）：`citationsHtml` 消费后端引用卡真实字段并产出
 * 跳转按钮等 HTML（取代 `tests/test_wave_b2_contracts.py` 里原先的源码子串断言
 * `'c.token' in body`）。
 *
 * 边界：`renderCitations` 本体是闭包（写 `citeListEl.innerHTML`，需 DOM）；本轮把
 * 纯字符串部分抽为 `citationsHtml(payload)`（行为逐字节等价），DOM 赋值仍留在
 * `renderCitations`。故「产出什么 HTML」可由本纯函数行为锁，「写进哪个 DOM 节点」
 * 由既有的 `#article` 多模态 e2e 覆盖。
 */
import { describe, expect, it } from 'vitest';

import { citationsHtml, fmtTs, type CitationsPayload } from '../multimodal_panel';

function item(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    token: '[@src_a#p2]',
    src_id: 'src_a',
    span: 'p2',
    kind: 'article',
    line: 5,
    col: 1,
    resolved: true,
    material_id: 'a1b2c3d4e5f6',
    title: '延迟白皮书',
    url: 'https://example.org/p',
    excerpt: '实测延迟降低了 42%。',
    timestamp_s: null,
    ...over,
  };
}

describe('fmtTs（mm:ss）', () => {
  it('格式化合法秒数；非法/null/负数一律空串', () => {
    expect(fmtTs(0)).toBe('0:00');
    expect(fmtTs(65)).toBe('1:05');
    expect(fmtTs(3725)).toBe('62:05');
    expect(fmtTs(null)).toBe('');
    expect(fmtTs(undefined)).toBe('');
    expect(fmtTs(-1)).toBe('');
    expect(fmtTs(Number.NaN)).toBe('');
  });
});

describe('citationsHtml（引用卡真实字段消费，BUG-B2-2）', () => {
  it('逐条消费 token/line/excerpt/url/title/timestamp_s，并渲染真实行号跳转按钮', () => {
    const payload = {
      ok: true,
      broken_count: 1,
      citations: [item(), item({ token: '[@vd1#01:05]', title: '', src_id: 'vd1', timestamp_s: 65, resolved: false, line: 9 })],
    } as unknown as CitationsPayload;
    const html = citationsHtml(payload);
    // broken_count 真实提示
    expect(html).toContain('未解析引用 1 条');
    // 第 1 条：token / span #p2 / 标题 / excerpt / url 外链 / 行号跳转按钮
    expect(html).toContain('[@src_a#p2]');
    expect(html).toContain('<code>#p2</code>');
    expect(html).toContain('延迟白皮书');
    expect(html).toContain('实测延迟降低了 42%。');
    expect(html).toContain('https://example.org/p');
    expect(html).toContain('data-ed-jump="5"');
    // 第 2 条：无 title 回落 src_id；timestamp_s=65 → 1:05 徽章；resolved=false → warn
    expect(html).toContain('vd1');
    expect(html).toContain('1:05');
    expect(html).toContain('data-ed-jump="9"');
    // 旧错配字段不得再被读取（恒 0 的病根）
    expect(html).not.toContain('undefined');
  });

  it('行号为 0 时不渲染跳转按钮；无 excerpt/url 时对应位点留空', () => {
    const html = citationsHtml({ ok: true, broken_count: 0, citations: [item({ line: 0, excerpt: '', url: '' })] } as unknown as CitationsPayload);
    expect(html).not.toContain('data-ed-jump=');
    expect(html).not.toContain('外链');
    expect(html).not.toContain('第 0 行');
  });

  it('空引用 → 如实空态；脏 payload 不抛', () => {
    expect(citationsHtml({ citations: [], broken_count: 0 } as unknown as CitationsPayload))
      .toContain('正文暂无 [@src_id] / [@vid_id#mm:ss] 引用。');
    expect(citationsHtml({ citations: 'nope', broken_count: 'x' } as unknown as CitationsPayload))
      .toContain('正文暂无');
  });

  it('字段做 HTML 转义（token/excerpt 可能含尖括号）', () => {
    const html = citationsHtml({ ok: true, broken_count: 0, citations: [item({ token: '<img onerror=1>', excerpt: '<script>x</script>' })] } as unknown as CitationsPayload);
    expect(html).not.toContain('<script>');
    expect(html).toContain('&lt;script&gt;');
  });

  it('P2-2：拒绝非 http(s) 外链（javascript:/data: 不渲染 <a>，阻断 XSS）', () => {
    const html = citationsHtml({
      ok: true,
      broken_count: 0,
      citations: [
        item({ url: 'javascript:alert(1)' }),
        item({ url: 'data:text/html,<script>alert(1)</script>' }),
        item({ url: '  https://ok.example.org/doc  ' }),
      ],
    } as unknown as CitationsPayload);
    expect(html).not.toContain('javascript:');
    expect(html).not.toContain('data:text/html');
    expect(html).toContain('href="https://ok.example.org/doc"');
  });
});
