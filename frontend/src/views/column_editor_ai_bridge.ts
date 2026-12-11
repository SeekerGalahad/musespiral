/**
 * B2-S5 `#article` 编辑器 AI 语境桥（自 `column_workbench_panels.ts` 拆出的兄弟块，
 * 为守住单文件 ≤400 行红线；同属 `#article` 工作台懒加载面）。
 *
 * 职责单一：给 classic `editor.js` 的 AI 端点（`/api/editor/ai-action` /
 * `/api/editor/ghost-write`）请求体补本文 `article` 路径——只在这两条路径、只在缺
 * `article` 时改写，其余请求逐字节原样透传（B2-S1 后端已收该字段，缺省即按旧行为）。
 * 纯函数 + 一次 fetch 包装，零副作用（可重入、可卸载）。
 */

/**
 * 给 classic editor.js 的两个 AI 端点请求体补 `article`（B2-S1 后端已收该字段，
 * 缺省即按旧行为）——只在这两条路径、只在缺 `article` 时改写，其余请求原样透传。
 */
export function enrichEditorAiBody(url: string, body: unknown, article: string): unknown {
  const paths = ['/api/editor/ai-action', '/api/editor/ghost-write'];
  if (!article || !paths.includes(String(url)) || typeof body !== 'string') return body;
  try {
    const parsed: unknown = JSON.parse(body);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return body;
    const rec = parsed as Record<string, unknown>;
    if (rec.article) return body;
    return JSON.stringify({ ...rec, article });
  } catch {
    return body;
  }
}

/**
 * 安装语境桥（幂等：以 window 上的标记防重复包装）。返回卸载函数便于测试与热重载。
 */
export function installEditorAiContextBridge(
  getArticle: () => string,
  target: Window | undefined = typeof window === 'undefined' ? undefined : window,
): () => void {
  if (!target || typeof target.fetch !== 'function') return () => undefined;
  const mark = target as unknown as { __colAiBridge?: boolean };
  if (mark.__colAiBridge) return () => undefined;
  const original = target.fetch;
  mark.__colAiBridge = true;
  target.fetch = function patched(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    const body = enrichEditorAiBody(url, init?.body, getArticle());
    return original.call(target, input, body === init?.body ? init : { ...init, body: body as BodyInit });
  } as typeof fetch;
  return () => {
    target.fetch = original;
    mark.__colAiBridge = false;
  };
}
