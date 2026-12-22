/**
 * #book 写作台 · 书稿树操作与撤销栈子模块（从 book_desk.ts 拆出，ENG-02）。
 */

import { postJSON } from '../core/api';
import { qs } from '../core/dom';
import type { PanelFaceState } from './book_panels';
import { paintBookTree, type BookTreeOpts } from './book_tree';
import type {
  BookDeskOptions,
  BookTab,
  BookTreeNode,
  BookViewPayload,
  TreeAct,
  UndoEntry,
} from './book_desk_types';

export interface TreeOpsDeps {
  slug: string;
  hosts: BookDeskOptions['hosts'];
  msg: BookDeskOptions['msg'];
  faces: PanelFaceState;
  getBook: () => BookViewPayload | null;
  getCurNodeId: () => string;
  setCurTitle: (t: string) => void;
  getDirty: () => boolean;
  getDeriveStale: () => boolean;
  loadBook: () => Promise<BookViewPayload>;
  saveNow: () => Promise<boolean>;
  openNode: (id: string) => Promise<void>;
  paintHead: () => void;
  onSelectTab: (tab: BookTab) => void;
}

export function createBookTreeOps(deps: TreeOpsDeps) {
  const undoStack: UndoEntry[] = [];

  function bookTitle(): string {
    const book = deps.getBook();
    return (book && book.book && book.book.title) || deps.slug;
  }

  function findNode(id: string): { node: BookTreeNode; parent: BookTreeNode | null } | null {
    const book = deps.getBook();
    const nodes = (book && book.tree) || [];
    for (const vol of nodes) {
      if (vol.id === id) return { node: vol, parent: null };
      for (const ch of vol.children || []) {
        if (ch.id === id) return { node: ch, parent: vol };
      }
    }
    return null;
  }

  function flatChapters(): BookTreeNode[] {
    const book = deps.getBook();
    const out: BookTreeNode[] = [];
    for (const vol of (book && book.tree) || []) {
      if (vol.kind === 'chapter') out.push(vol);
      for (const ch of vol.children || []) out.push(ch);
    }
    return out;
  }

  function treeNodesWithChars(): BookTreeNode[] {
    const book = deps.getBook();
    const statsNodes = (book && book.stats && book.stats.nodes) || {};
    const withChars = (n: BookTreeNode): BookTreeNode => ({
      ...n,
      chars: Number((statsNodes[n.id] && statsNodes[n.id].chars) || 0),
      children: (n.children || []).map(withChars),
    });
    return ((book && book.tree) || []).map(withChars);
  }

  function overdueNodeIdSet(): Set<string> {
    const chapters = flatChapters();
    const out = new Set<string>();
    for (const h of deps.faces.hooks.data?.hooks || []) {
      const idx = Number(h.planted_chapter_display);
      const ch = Number.isFinite(idx) && idx >= 1 ? chapters[idx - 1] : undefined;
      if (h.derived === 'overdue' && ch) out.add(ch.id);
    }
    return out;
  }

  function paintTree(): void {
    const book = deps.getBook();
    if (!book) return;
    const treeOpts: BookTreeOpts = {
      bookTitle: bookTitle(),
      totalChars: Number((book.stats && book.stats.total_chars) || 0),
      totalTarget: Number((book.book && book.book.targets && book.book.targets.total_chars) || 0),
      nodes: treeNodesWithChars(),
      currentNodeId: deps.getCurNodeId(),
      onOpen: (id) => {
        void openChapter(id);
      },
      onMenuAction: (act, id) => {
        void treeAction(act, id);
      },
      onRename: (id, title) => {
        void renameNode(id, title);
      },
      overdueNodeIds: overdueNodeIdSet(),
      deriveStale: deps.getDeriveStale(),
      onOpenCompile: () => {
        qs<HTMLButtonElement>('#bk-compile-btn', deps.hosts.head)?.click();
      },
      onOpenDerive: () => {
        deps.onSelectTab('derive');
      },
    };
    paintBookTree(deps.hosts.tree, treeOpts);
  }

  async function openChapter(id: string): Promise<void> {
    if (id === deps.getCurNodeId()) return;
    if (deps.getDirty()) {
      const ok = await deps.saveNow();
      if (!ok && deps.getDirty()) {
        deps.msg('这一章还有未保存的修改，先解决保存再换章', 'err');
        return;
      }
    }
    await deps.openNode(id);
  }

  async function refreshTree(): Promise<void> {
    try {
      await deps.loadBook();
      paintTree();
      deps.paintHead();
    } catch (err) {
      deps.msg(`树刷新失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  function announceUndo(): void {
    const top = undoStack[undoStack.length - 1];
    if (!top) return;
    deps.msg(top.doneLabel, 'ok', {
      label: '撤销',
      run: () => {
        void (async () => {
          const op = undoStack.pop();
          if (!op) return;
          try {
            await op.inverse();
            await deps.loadBook();
            paintTree();
            announceUndo();
          } catch (err) {
            deps.msg(`撤销失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
          }
        })();
      },
    });
  }

  function pushUndo(doneLabel: string, inverse: () => Promise<unknown>): void {
    undoStack.push({ doneLabel, inverse });
    if (undoStack.length > 20) undoStack.shift();
    announceUndo();
  }

  async function treeAction(act: TreeAct, id: string): Promise<void> {
    const found = findNode(id);
    if (!found) return;
    const { node, parent } = found;
    const book = deps.getBook();
    try {
      if (act === 'up' || act === 'down') {
        if (!parent) return;
        const kids = parent.children || [];
        const idx = kids.findIndex((k) => k.id === id);
        const to = act === 'up' ? idx - 1 : idx + 1;
        if (to < 0 || to >= kids.length) return;
        await postJSON('/api/book/node/move', {
          confirm: true,
          slug: deps.slug,
          node_id: id,
          parent_id: parent.id,
          index: to,
        });
        await deps.loadBook();
        paintTree();
        pushUndo(
          `已${act === 'up' ? '上移' : '下移'}「${node.title}」`,
          () =>
            postJSON('/api/book/node/move', {
              confirm: true,
              slug: deps.slug,
              node_id: id,
              parent_id: parent.id,
              index: idx,
            }),
        );
      } else if (act === 'new-after') {
        const kids = parent ? parent.children || [] : (book && book.tree) || [];
        const idx = kids.findIndex((k) => k.id === id);
        const res = await postJSON<{ node_id?: string; node?: { id?: string } }>('/api/book/node/create', {
          confirm: true,
          slug: deps.slug,
          ...(parent ? { parent_id: parent.id } : {}),
          kind: 'chapter',
          index: idx >= 0 ? idx + 1 : kids.length,
          title: '未命名章',
        });
        await deps.loadBook();
        paintTree();
        const nid = res.node_id || (res.node && res.node.id) || '';
        if (nid) {
          pushUndo(`已新建一章（${nid}）`, () =>
            postJSON('/api/book/node/delete', { confirm: true, slug: deps.slug, node_id: nid }),
          );
          await openChapter(nid);
        }
      } else if (act === 'snapshot') {
        await postJSON('/api/book/snapshot/create', { confirm: true, slug: deps.slug, node_id: id });
        deps.msg(`已为「${node.title}」存快照`, 'ok');
      }
    } catch (err) {
      deps.msg(`操作失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  async function renameNode(id: string, title: string): Promise<void> {
    try {
      await postJSON('/api/book/node/update', { confirm: true, slug: deps.slug, node_id: id, patch: { title } });
      await deps.loadBook();
      if (id === deps.getCurNodeId()) deps.setCurTitle(title);
      paintTree();
      deps.paintHead();
    } catch (err) {
      deps.msg(`重命名失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  async function createFirstChapter(): Promise<void> {
    const book = deps.getBook();
    const nodes = (book && book.tree) || [];
    const vol = nodes.find((n) => n.kind === 'volume');
    try {
      const res = await postJSON<{ node_id?: string; node?: { id?: string } }>('/api/book/node/create', {
        confirm: true,
        slug: deps.slug,
        ...(vol ? { parent_id: vol.id } : {}),
        kind: 'chapter',
        title: '第一章',
      });
      await deps.loadBook();
      paintTree();
      const nid = res.node_id || (res.node && res.node.id) || '';
      if (nid) await openChapter(nid);
    } catch (err) {
      deps.msg(`新建章失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  return {
    bookTitle,
    findNode,
    flatChapters,
    treeNodesWithChars,
    overdueNodeIdSet,
    paintTree,
    openChapter,
    refreshTree,
    treeAction,
    renameNode,
    createFirstChapter,
  };
}
