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
import { MATRIX_MAX, MATRIX_MIN, textualSelection } from '../material_highlights_shell';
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
