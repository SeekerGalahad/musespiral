/**
 * Tier C F2：#book 右栏「设定 / 伏笔 / 提案」数据面 + 定稿前检查 / 重开影响分析对话框
 * 薄门面（Phase 5C-4 拆分）：保持既有导出契约不变，实际实现分布在 5 个子模块中：
 *   - book_panels_types.ts   类型定义与 DOM 窄包装
 *   - book_panels_pure.ts    纯函数（vitest 锁行为）
 *   - book_panels_shell.ts   页签骨架与视角审计卡
 *   - book_panels_faces.ts   设定 / 伏笔 / 提案三页签数据面
 *   - book_panels_dialogs.ts 定稿前检查 / 重开影响分析 / 实体与伏笔编辑对话框
 */

export type {
  AuditActions,
  AuditState,
  BookPanelOpts,
  CheckRow,
  CodexCardView,
  CodexFaceState,
  FaceStateBase,
  HookAlertView,
  HookEventView,
  HooksFaceState,
  HooksPayload,
  HookView,
  MatrixGrid,
  PanelFaceActions,
  PanelFaceState,
  PovAuditPayload,
  PovFinding,
  ProposalView,
  PropsFaceState,
  ReopenImpactPayload,
  TimelineLayout,
  TimelineRow,
} from './book_panels_types';

export {
  auditToAnnotations,
  CODEX_TYPES,
  codexTypeLabel,
  confBadge,
  exemptKey,
  finalizeCheckRows,
  findQuoteLine,
  HIGH_CONFIDENCE,
  highConfidenceIds,
  hookCardLine,
  hookStateBadge,
  impactRows,
  isExempted,
  kindLabel,
  proposalDiffLine,
  proposalSummary,
  timelineLayout,
} from './book_panels_pure';

export { renderAuditCard, renderBookPanel } from './book_panels_shell';

export { buildMatrix, renderPanelData } from './book_panels_faces';

export {
  dlgClose,
  openEntityEditDialog,
  openFinalizeDialog,
  openHookEditDialog,
  openReopenDialog,
} from './book_panels_dialogs';
