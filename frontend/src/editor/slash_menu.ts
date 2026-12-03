/**
 * B1-2 CM6 斜杠命令菜单（/cite /img /callout /ai，Doc 02 §1.2–1.3）。
 */

import {
  autocompletion,
  type Completion,
  type CompletionContext,
  type CompletionResult,
} from '@codemirror/autocomplete';
import type { Extension } from '@codemirror/state';
import type { EditorView } from '@codemirror/view';

export type SlashCommandId = 'cite' | 'img' | 'callout' | 'ai';

export interface SlashCommandSpec {
  id: SlashCommandId;
  label: string;
  detail: string;
  snippet: string;
}

export const SLASH_COMMANDS: readonly SlashCommandSpec[] = Object.freeze([
  {
    id: 'cite',
    label: '/cite',
    detail: '插入可验证素材引用 [@src_id]',
    snippet: '[@src_id]',
  },
  {
    id: 'img',
    label: '/img',
    detail: '插入配图或触发文生图',
    snippet: '![配图说明](assets/)',
  },
  {
    id: 'callout',
    label: '/callout',
    detail: '插入提示引文块',
    snippet: '> [!NOTE]\n> ',
  },
  {
    id: 'ai',
    label: '/ai',
    detail: '唤起编辑器 AI 微动作',
    snippet: '',
  },
]);

export type SlashActionHandler = (
  command: SlashCommandSpec,
  view: EditorView,
  from: number,
  to: number,
) => boolean | void;

export function matchSlashCommands(prefix: string): SlashCommandSpec[] {
  const q = prefix.trim().toLowerCase();
  if (!q.startsWith('/')) return [];
  return SLASH_COMMANDS.filter(
    (cmd) => cmd.label.startsWith(q) || cmd.id.startsWith(q.slice(1)),
  );
}

export function createSlashMenuExtension(onAction?: SlashActionHandler): Extension {
  const source = (ctx: CompletionContext): CompletionResult | null => {
    const word = ctx.matchBefore(/(?:^|\s)\/[a-z]*$/i);
    if (!word) return null;
    const slashIdx = word.text.lastIndexOf('/');
    const from = word.from + slashIdx;
    const query = word.text.slice(slashIdx);
    const matched = matchSlashCommands(query);
    if (matched.length === 0) return null;

    const options: Completion[] = matched.map((cmd) => ({
      label: cmd.label,
      detail: cmd.detail,
      type: 'keyword',
      apply(view: EditorView, _completion: Completion, applyFrom: number, applyTo: number) {
        const handled = onAction?.(cmd, view, applyFrom, applyTo);
        if (handled) return;
        view.dispatch({
          changes: { from: applyFrom, to: applyTo, insert: cmd.snippet },
          selection: { anchor: applyFrom + cmd.snippet.length },
        });
      },
    }));

    return {
      from,
      options,
      validFor: /^\/[a-z]*$/i,
    };
  };

  return autocompletion({
    override: [source],
    activateOnTyping: true,
  });
}
