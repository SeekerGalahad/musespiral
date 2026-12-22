/**
 * #book 写作台 · F2 右栏数据面操作门面（提案 / 伏笔 / 实体卡 + 审计/定稿组合，ENG-02）。
 */

import { ApiError, postJSON } from '../core/api';
import type { AdoptOutcome } from './book_patch_drawer';
import type {
  CodexCardView,
  HookAlertView,
  HookView,
  PanelFaceActions,
  ProposalView,
} from './book_panels';
import { createBookF2AuditOps, type BookF2AuditDeps } from './book_desk_f2_audit';

export interface BookF2Deps extends BookF2AuditDeps {
  docText: () => string;
  adoptProposals: (ids: string[]) => Promise<AdoptOutcome>;
}

export function createBookF2Ops(deps: BookF2Deps) {
  const { exemptKey, findQuoteLine, openEntityEditDialog, openHookEditDialog } = deps.panels;
  const auditOps = createBookF2AuditOps(deps);

  async function discardProposals(ids: string[]): Promise<void> {
    if (!ids.length) return;
    try {
      await postJSON('/api/book/patch/discard', { confirm: true, slug: deps.slug, ids });
      deps.msg(`已丢弃 ${ids.length} 条提案（设定未动）`, 'ok');
      deps.faces.props.state = 'idle';
      deps.paintPanel();
    } catch (err) {
      if (deps.isDestroyed()) return;
      deps.msg(`丢弃失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
      throw err;
    }
  }

  function locateProposal(p: ProposalView): void {
    const cm = deps.getCm();
    if (!cm) return;
    const quote = p.source && p.source.quote ? p.source.quote : '';
    const line = findQuoteLine(deps.docText(), quote);
    if (line === null) {
      deps.msg('这条提案的原句已不在当前正文里（正文改过）；该条已不可采纳', 'err');
      return;
    }
    cm.jumpToLine(line);
  }

  async function openPatchDrawer(): Promise<void> {
    try {
      const mod = await import('./book_patch_drawer');
      if (!deps.isDestroyed()) {
        mod.openPatchReviewDrawer({
          dialogHost: deps.dialogHost,
          docText: deps.docText(),
          proposals: deps.faces.props.proposals,
          onAdopt: deps.adoptProposals,
          onDiscard: discardProposals,
          onJumpLine: (l) => deps.getCm()?.jumpToLine(l),
        });
      }
    } catch (err) {
      deps.msg(`裁决抽屉装载失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  function hookSaveBody(hook: HookView, extra?: Record<string, unknown>): Record<string, unknown> {
    const body: Record<string, unknown> = {
      id: hook.id, title: hook.title, summary: hook.summary || '', priority: Number(hook.priority) || 2,
      status: hook.status, trigger: hook.trigger || '', implications: hook.implications || '',
      linked_entities: hook.linked_entities || [], plot: hook.plot || '', exempt: hook.exempt || [],
    };
    if (hook.planted) body.planted = hook.planted;
    if (hook.target_chapter_index !== null && hook.target_chapter_index !== undefined) {
      body.target_chapter_index = hook.target_chapter_index;
    }
    return extra ? { ...body, ...extra } : body;
  }

  async function saveHook(data: Record<string, unknown>): Promise<void> {
    try {
      await postJSON('/api/book/hooks/save', { confirm: true, slug: deps.slug, hook: data });
      deps.msg('已保存伏笔记录', 'ok');
      deps.faces.hooks.state = 'idle';
      deps.paintPanel();
    } catch (err) {
      if (!deps.isDestroyed()) deps.msg(`保存失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  async function exemptHook(hook: HookView, alert: HookAlertView): Promise<void> {
    const key = exemptKey(hook.id, alert.code);
    if ((hook.exempt || []).some((e) => e && e.key === key)) return;
    const body = hookSaveBody(hook, { exempt: [...(hook.exempt || []), { key, reason: '这是故意的' }] });
    try {
      await postJSON('/api/book/hooks/save', { confirm: true, slug: deps.slug, hook: body });
      deps.msg('已豁免：这条不会再提醒（改文案、过章节都不复活）', 'ok');
      deps.faces.hooks.state = 'idle';
      deps.paintPanel();
    } catch (err) {
      if (!deps.isDestroyed()) deps.msg(`豁免失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  async function saveEntity(data: Record<string, unknown>): Promise<void> {
    try {
      const revision = Number((data as { revision?: number }).revision) || 0;
      await postJSON('/api/book/codex/save', {
        confirm: true, slug: deps.slug, card: data, ...(revision > 0 ? { base_revision: revision } : {}),
      });
      deps.msg('已保存实体卡', 'ok');
      deps.faces.codex.state = 'idle';
      deps.faces.hooks.state = 'idle';
      deps.paintPanel();
    } catch (err) {
      if (deps.isDestroyed()) return;
      if (err instanceof ApiError && err.status === 409) {
        deps.msg('这张卡在别处被改过（revision 过期）；已重新载入，请再改一次', 'err');
        deps.faces.codex.state = 'idle';
        deps.paintPanel();
      } else {
        deps.msg(`保存失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
      }
    }
  }

  async function deleteEntity(card: CodexCardView): Promise<void> {
    try {
      await postJSON('/api/book/codex/delete', {
        confirm: true, slug: deps.slug, id: card.id, base_revision: Number(card.revision) || 0,
      });
      deps.msg(`已删除「${card.name || card.id}」（删除前已留快照）`, 'ok');
      deps.faces.codex.state = 'idle';
      deps.faces.hooks.state = 'idle';
      deps.paintPanel();
    } catch (err) {
      if (!deps.isDestroyed()) {
        deps.msg(`删除失败：${err instanceof Error ? err.message : '未知错误'}（被引用或 revision 过期时会拒绝）`, 'err');
      }
    }
  }

  async function generatePortrait(card: CodexCardView): Promise<void> {
    const isLoc = card.type === 'location';
    const fieldBits = Object.entries(card.fields || {})
      .map(([k, v]) => (v && v.value ? `${k}:${v.value}` : ''))
      .filter(Boolean)
      .slice(0, 4);
    const lockBits = (card.lock_words || []).slice(0, 4);
    const prompt = [
      isLoc ? '电影级场景概念设定母图，空镜环境光影清晰，无文字水印' : '角色设定立绘，半身像，五官清晰，电影级质感，无文字水印',
      card.name || card.id,
      ...fieldBits,
      ...lockBits,
      (card.body || '').slice(0, 120),
    ]
      .filter(Boolean)
      .join('，');
    deps.msg(`正在为「${card.name || card.id}」生成${isLoc ? '场景母图' : '立绘'}…`, 'info');
    try {
      const gen = await postJSON<{ ok?: boolean; preview_id?: string; error?: string }>(
        '/api/action/generate_image',
        { confirm: true, prompt, size: isLoc ? '1280x720' : '768x1024', book_slug: deps.slug },
      );
      if (!gen.preview_id) {
        deps.msg(`生成失败：${gen.error || '未返回预览图'}`, 'err');
        return;
      }
      const adopted = await postJSON<{ ok?: boolean; material_id?: string; material?: { id?: string } }>(
        '/api/action/adopt_generated',
        { confirm: true, preview_id: gen.preview_id, title: `${card.name || card.id}${isLoc ? '场景母图' : '立绘'}` },
      );
      const mid = String(adopted.material_id || adopted.material?.id || '');
      if (!mid) {
        deps.msg('已生成图片但未返回素材 ID，请到素材库查看', 'info');
        return;
      }
      const nextCard: Record<string, unknown> = {
        id: card.id,
        type: card.type,
        name: card.name,
        aliases: card.aliases || [],
        importance: card.importance ?? 3,
        include: card.include || 'auto',
        lock_words: card.lock_words || [],
        fields: card.fields || {},
        body: card.body || '',
        revision: Number(card.revision) || 0,
      };
      if (isLoc) {
        nextCard.extra = { views: [{ kind: 'master', material_id: mid }] };
      } else {
        const prev = Array.isArray(card.portraits) ? card.portraits : [];
        nextCard.portraits = [{ kind: 'face', material_id: mid }, ...prev.filter((p) => p && p.kind !== 'face')];
      }
      await saveEntity(nextCard);
      deps.msg(`已生成并绑定${isLoc ? '场景母图' : '立绘'}（素材 ${mid}），现在可前往衍生页签生成关键帧`, 'ok');
    } catch (err) {
      if (!deps.isDestroyed()) {
        deps.msg(`生成参考图失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
      }
    }
  }

  async function publishMaterial(card: CodexCardView): Promise<void> {
    const lines = [`【设定卡】${card.name || card.id}（${card.type}）`];
    for (const [k, v] of Object.entries(card.fields || {})) {
      if (v && v.value) lines.push(`- ${k}：${v.value}`);
    }
    if (card.body) lines.push('', card.body);
    try {
      await postJSON('/api/materials/spark', { confirm: true, text: lines.join('\n') });
      deps.msg(`已将「${card.name || card.id}」发布为素材`, 'ok');
      window.dispatchEvent(new CustomEvent('ms:materials-changed', { detail: { source: 'book-codex' } }));
    } catch (err) {
      if (!deps.isDestroyed()) {
        deps.msg(`发布素材失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
      }
    }
  }

  function panelFaceActions(): PanelFaceActions {
    return {
      onCodexFilter: (t) => { deps.faces.codex.filter = t; deps.paintPanel(); },
      onPickEntity: (id) => { deps.faces.codex.picked = id; deps.paintPanel(); },
      onToggleMatrix: () => {
        if (deps.faces.codex.matrix.on) {
          deps.faces.codex.matrix.on = false;
          deps.nextMatrixToken();
          deps.paintPanel();
        } else {
          void auditOps.loadMatrix();
        }
      },
      onEditEntity: (card) => openEntityEditDialog(deps.dialogHost, {
        card,
        onSave: (data) => { void saveEntity(data); },
        onDelete: () => { void deleteEntity(card); },
      }),
      onGeneratePortrait: (card) => { void generatePortrait(card); },
      onPublishMaterial: (card) => { void publishMaterial(card); },
      onEditHook: (hook) => openHookEditDialog(deps.dialogHost, {
        hook,
        onSave: (data) => { void saveHook(data); },
      }),
      onExempt: (hook, alert) => { void exemptHook(hook, alert); },
      onAdopt: (ids) => { void deps.adoptProposals(ids); },
      onDiscard: (ids) => { void discardProposals(ids); },
      onLocate: (p) => locateProposal(p),
      onOpenDrawer: () => { void openPatchDrawer(); },
      onFinalize: () => auditOps.openFinalizeFlow(),
      onRetryFace: (tab) => { deps.faces[tab].state = 'idle'; void deps.loadFace(tab); },
    };
  }

  function auditActions() {
    return {
      onAudit: () => { void auditOps.runPovAudit(); },
      onAuditLlm: () => { void auditOps.runPovAuditLlm(); },
      onLocateLine: (line: number) => { deps.getCm()?.jumpToLine(line); },
    };
  }

  return {
    panelFaceActions,
    auditActions,
    runPovAudit: auditOps.runPovAudit,
    runPovAuditLlm: auditOps.runPovAuditLlm,
    openFinalizeFlow: auditOps.openFinalizeFlow,
    openReopenFlow: auditOps.openReopenFlow,
    saveHook,
  };
}
