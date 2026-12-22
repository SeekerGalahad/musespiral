/**
 * P2-3 接线纯函数锁（node 环境无 jsdom，同 material_highlights / settings_v2 纪律）。
 *
 * 锁死两件事：
 *  ① `material_highlights_shell.textualSelection`：从经典壳多选 + 素材表筛出
 *     「有正文面」的素材 id（保序去重；image/video 等无正文类型被排除）——
 *     这是「📊 对比矩阵」按钮可用性与入参的唯一判定源；
 *  ② `staging_tray_ui.collectTrayMaterialIds`：篮内去重父素材 id（普通 material
 *     取 ref.materialId；highlight 子项取 ref.material_id）——这是从创作篮建
 *     矩阵的入参源（`trayInputForHighlight` 的 ref 形状）。
 */
import { describe, expect, it } from 'vitest';
import {
  MATRIX_MAX,
  MATRIX_MIN,
  collectHighlightedMaterialIds,
  resolveDrawerDisplayTitle,
  textualSelection,
} from '../material_highlights_shell';
import { collectTrayMaterialIds } from '../staging_tray_ui';
import type { TrayItem } from '../../core/staging_tray';

const item = (id: string, ref: Record<string, unknown>): TrayItem => ({
  id, kind: 'material', title: id, ref, addedAt: '2026-12-11T00:00:00',
});

describe('textualSelection：有正文面素材筛选', () => {
  it('保序去重且排除 image/video 无正文类型', () => {
    const state = {
      msel: ['m1', 'm2', 'm1', 'm3', 'm4'],
      mats: [
        { id: 'm1', type: 'text' },
        { id: 'm2', type: 'image' },
        { id: 'm3', type: 'derived' },
        { id: 'm4', type: 'video' },
      ],
    };
    expect(textualSelection(state)).toEqual(['m1', 'm3']);
  });

  it('素材表缺该 id 时按缺省 text 放行（保守：宁多不过滤）', () => {
    expect(textualSelection({ msel: ['unknown'] })).toEqual(['unknown']);
  });

  it('空多选 → 空结果；矩阵上下界为 2 / 7', () => {
    expect(textualSelection({})).toEqual([]);
    expect(MATRIX_MIN).toBe(2);
    expect(MATRIX_MAX).toBe(7);
  });
});

describe('collectTrayMaterialIds：篮内去重父素材 id', () => {
  it('普通 material 取 ref.materialId；highlight 子项取 ref.material_id', () => {
    const items = [
      item('mat:m1', { materialId: 'm1', mtype: 'text' }),
      item('hl:m1:hl_aaaaaaaaaaaa', { material_id: 'm1', highlight_id: 'hl_aaaaaaaaaaaa', sub_kind: 'highlight' }),
      item('hl:m2:hl_bbbbbbbbbbbb', { material_id: 'm2', highlight_id: 'hl_bbbbbbbbbbbb', sub_kind: 'highlight' }),
      item('book:b1', { bookKey: 'b1' }),
    ];
    expect(collectTrayMaterialIds(items)).toEqual(['m1', 'm2']);
  });

  it('非素材类条目（book/prompt）不产生 id', () => {
    expect(collectTrayMaterialIds([item('prompt:p1', { promptId: 'p1' })])).toEqual([]);
  });
});

describe('collectHighlightedMaterialIds：全部高亮主列表过滤集合', () => {
  it('去重提取有效 material_id，排除已删素材与空值', () => {
    const ids = collectHighlightedMaterialIds([
      { id: 'h1', material_id: 'm1' },
      { id: 'h2', material_id: 'm1' },
      { id: 'h3', material_id: 'm2', material_deleted: true },
      { id: 'h4', material_id: 'm3' },
      { id: 'h5' },
    ]);
    expect([...ids]).toEqual(['m1', 'm3']);
  });
});

describe('resolveDrawerDisplayTitle：详情弹窗可读标题优先', () => {
  it('优先展示可读素材标题，带星标前缀', () => {
    expect(
      resolveDrawerDisplayTitle({
        id: 'mat_12345678',
        title: '第一章 风起青萍',
        triage: { starred: true },
      }),
    ).toBe('★ 第一章 风起青萍');
  });

  it('标题为机器 ID（localbook:...）时回退书名与章节标题', () => {
    expect(
      resolveDrawerDisplayTitle({
        id: 'localbook:f6dabd70c958#2',
        title: 'localbook:f6dabd70c958#2',
        payload: {
          meta: {
            book: { name: '系统很抽象', chapter_title: '第 2 章 初入仙门', chapter_index: 2 },
          },
        },
      }),
    ).toBe('《系统很抽象》第 2 章 初入仙门');
  });

  it('缺章节标题时回退《书名》第 N 章，全缺时回退原始 ID', () => {
    expect(
      resolveDrawerDisplayTitle({
        id: 'localbook:abcdef123456#5',
        payload: { meta: { book: { name: '绍宋', chapter_index: 5 } } },
      }),
    ).toBe('《绍宋》第 5 章');
    expect(resolveDrawerDisplayTitle({ id: 'localbook:abcdef123456#5' })).toBe('localbook:abcdef123456#5');
  });
});
