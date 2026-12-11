/**
 * 移动端独立壳产物（`musespiral/studio/assets/mobile.js` / `sw.js`）的类型面。
 *
 * 产物是零构建手写 ES module（零外部 CDN 红线——不进 Vite 管线、不带类型），
 * vitest 直测其导出面（`mobile_pwa.test.ts`）；本声明给 `tsc --noEmit` 一个
 * 同形类型。签名中的可注入实现（fetch/XHR/IndexedDB）按 `unknown` 收——测试
 * 传 vi.fn 假件，产物本体在浏览器拿全局实现。
 */
declare module '*/assets/mobile.js' {
  export const TOKEN_STORAGE_KEY: string;
  export const MAX_BOOK_BYTES: number;
  export const MAX_MEDIA_BYTES: number;
  export const BOOK_SUFFIXES: string[];
  export const PAIR_CODE_RE: RegExp;

  export function pairCodeFromHash(hash: string): string | null;
  export function classifyPick(file: {
    name?: string;
    type?: string;
    size?: number;
  }): { kind: 'book' | 'media' | 'reject'; reason?: string };
  export function tagList(raw: string): string[];
}

declare module '*/assets/mobile.io.js' {
  export const DB_NAME: string;
  export const DB_VERSION: number;
  export const STORE_OUTBOX: string;
  export const STORE_KV: string;
  export const TOKEN_KEY: string;
  export const CLIENT_ID: string;

  export function authHeaders(token: string): Record<string, string>;
  export interface CaptureItemInput {
    text?: string;
    url?: string;
    title?: string;
    tags?: string[];
    client?: string;
  }
  export function captureBody(input: CaptureItemInput): Record<string, unknown>;
  export function uploadUrl(
    name: string,
    opts: { autoBundle?: boolean; autoDeconstruct?: boolean } | undefined,
  ): string;
  export function mediaUrl(name: string): string;

  export interface OutboxDB {
    transaction(store: string, mode?: string): unknown;
  }
  export interface OutboxRecord {
    id?: number;
    kind: string;
    [key: string]: unknown;
  }
  export function openOutbox(idb: unknown): Promise<OutboxDB>;
  export function enqueue(db: OutboxDB, record: OutboxRecord): Promise<void>;
  export function allRecords(db: OutboxDB): Promise<OutboxRecord[]>;
  export function deleteRecord(db: OutboxDB, id: number): Promise<void>;
  export function kvSet(db: OutboxDB, key: string, value: unknown): Promise<void>;
  export function kvGet(db: OutboxDB, key: string): Promise<unknown>;

  export function sendItem(
    token: string,
    item: CaptureItemInput,
    fetchImpl?: unknown,
  ): Promise<Record<string, unknown>>;
  export function pairWithCode(
    code: string,
    fetchImpl?: unknown,
  ): Promise<Record<string, unknown>>;
  export function sendUpload(
    token: string,
    pick: { name: string; blob: unknown; kind: 'book' | 'media'; opts?: Record<string, unknown> },
    opts: { onProgress?: (ratio: number) => void } | undefined,
    XHRImpl?: unknown,
  ): Promise<Record<string, unknown>>;
  export function replayAll(
    db: OutboxDB,
    token: string,
    senders?: { sendItem?: unknown; sendUpload?: unknown },
  ): Promise<{ sent: number; stopped: boolean; failed: Error | null }>;
  export function __resetReplayGuard(): void;
}

declare module '*/assets/sw.js' {
  export function readToken(idb?: unknown): Promise<string | null>;
  export function uploadBook(token: string, file: unknown, fetchImpl?: unknown): Promise<void>;
  export function captureSharedText(
    token: string,
    data: FormData,
    fetchImpl?: unknown,
  ): Promise<void>;
  export function handleShare(
    request: { formData: () => Promise<FormData> },
    deps?: { idb?: unknown; fetch?: unknown; base?: string },
  ): Promise<Response>;
}
