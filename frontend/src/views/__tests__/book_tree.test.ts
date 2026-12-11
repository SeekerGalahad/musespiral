/**
 * B1-S3 书稿树过滤（book_tree）——判例回归（#5）：过滤档生效时，命中章所在卷不得被上一次
 * 手动折叠的 `collapsedVols` 遮住（否则「仅看草稿 / 含超期伏笔」看不出命中章）。
 *
 * vitest node 环境、无 jsdom：只测纯函数（`filterTreeNodes` / `treeFilterCount` /
 * `volumeCollapsed`），DOM 渲染由 §八 走查清单覆盖。
 */
import { describe, expect, it } from 'vitest';

import {
  filterTreeNodes,
  treeExitSpecs,
  treeFilterCount,
  volumeCollapsed,
  type TreeFilter,
} from '../book_tree';
import type { BookTreeNode } from '../book_desk';

const chapter = (id: string, status: string): BookTreeNode => ({
  id, kind: 'chapter', title: id, status,
});
const volume = (id: string, kids: BookTreeNode[]): BookTreeNode => ({
  id, kind: 'volume', title: id, status: 'drafting', children: kids,
});

describe('filterTreeNodes / treeFilterCount', () => {
  const nodes = [
    volume('v1', [chapter('c1', 'drafting'), chapter('c2', 'published')]),
    chapter('c3', 'outline'),
  ];

  it('全部档原样返回', () => {
    expect(filterTreeNodes(nodes, 'all')).toEqual(nodes);
  });

  it('仅看草稿：只留 drafting/outline；空卷整卷丢弃', () => {
    const out = filterTreeNodes(nodes, 'draft');
    expect(out.map((n) => n.id)).toEqual(['v1', 'c3']);
    expect(out[0].children?.map((c) => c.id)).toEqual(['c1']);
  });

  it('含超期伏笔：按 overdueNodeIds 判定', () => {
    const out = filterTreeNodes(nodes, 'overdue', new Set(['c2']));
    expect(out.map((n) => n.id)).toEqual(['v1']);
    expect(treeFilterCount(nodes, 'overdue', new Set(['c2']))).toBe(1);
  });
});

describe('volumeCollapsed：过滤档生效时卷恒展开（#5）', () => {
  const cases: Array<[TreeFilter, boolean, boolean]> = [
    ['all', true, true],   // 全部档：尊重手动折叠
    ['all', false, false],
    ['draft', true, false],   // 命中章所在卷必须展开
    ['draft', false, false],
    ['overdue', true, false],
    ['overdue', false, false],
  ];
  it.each(cases)('filter=%s, collapsed=%s → %s', (filter, collapsed, expected) => {
    expect(volumeCollapsed(filter, collapsed)).toBe(expected);
  });
});

describe('treeExitSpecs：树脚双出口规格（B1-S3，#7-④）', () => {
  const cb = (): void => {};

  it('两回调齐备 → 编译 + 衍生两枚，label/title 与源一致', () => {
    expect(treeExitSpecs({ onOpenCompile: cb, onOpenDerive: cb })).toEqual([
      { kind: 'compile', label: '📖 编译成书', title: 'TXT / EPUB / DOCX / PDF（走既有编译对话框）', stale: false },
      { kind: 'derive', label: '🎬 IP 衍生台', title: '分镜 / 关键帧 / 动态分镜 / 有声书', stale: false },
    ]);
  });

  it('仅给其一回调 → 只出一枚（缺回调不画按钮）', () => {
    expect(treeExitSpecs({ onOpenCompile: cb }).map((s) => s.kind)).toEqual(['compile']);
    expect(treeExitSpecs({ onOpenDerive: cb }).map((s) => s.kind)).toEqual(['derive']);
  });

  it('deriveStale → 衍生钮 title 切到过期文案且 stale 置真（角标位）', () => {
    const s = treeExitSpecs({ onOpenCompile: cb, onOpenDerive: cb, deriveStale: true })[1];
    expect(s.stale).toBe(true);
    expect(s.title).toContain('过期');
  });

  it('无任何回调 → 空数组（不画出口）', () => {
    expect(treeExitSpecs({})).toEqual([]);
  });
});
