/**
 * Wave D-1 懒加载面板枢纽（独立轻量 chunk，不进首屏 app.js；Vite 自动注入各块 JS + CSS）。
 */
import { memoLoader } from './views_registry';

export const loadVoiceDistillPanel = memoLoader(() => import('./voice_distill_panel'));
export const loadProvenanceCard = memoLoader(() => import('./provenance_card'));
export const loadAttributionPanel = memoLoader(() => import('./attribution_panel'));
export const loadBackupBadge = memoLoader(() => import('./backup_badge'));
/** Studio 2.0 Phase 1 §4.2-Lane4：`#settings` 设置控制台 2.0（独立懒 chunk，
 *  `app.js` +0 B——只在本枢纽追加导出，不在 `views_registry.ts` 散装注册）。 */
export const loadSettingsV2 = memoLoader(() => import('./settings_v2'));
/** 素材架构 P2（2026-12-11）：文内 Highlight 与证据对比矩阵两个懒 chunk（`app.js` +0 B
 *  ——只在枢纽追加导出；`#material` 面板与创作篮经此按需 `import()`）。 */
export const loadMaterialHighlights = memoLoader(() => import('./material_highlights'));
export const loadEvidenceMatrixModal = memoLoader(() => import('./evidence_matrix_modal'));
/** Wave E 移动端（2026-12-11）：`/m` 传书与碎片捕获的桌面配对抽屉（懒 chunk，
 *  `app.js` +0 B——只在枢纽追加导出；设置入口已于 2026-12-11 验收修复轮接线：
 *  settings_v2 经 `loadD1Panels().then(m => m.loadLanDropDrawer())` 按需装载，
 *  挂点=设置控制台分区 3「知识库与外部桥接」）。 */
export const loadLanDropDrawer = memoLoader(() => import('./capture_drawer'));
