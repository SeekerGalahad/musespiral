/**
 * v1.0.1 统一前端错误文案映射：将 ApiError 状态码与常见底层异常转为可读中文提示，
 * 避免原始 Python traceback / 英文网络异常直出在主 Toast 行。
 */

import { ApiError } from './api';

const PATTERN_MAP: ReadonlyArray<readonly [RegExp, string]> = [
  [/VideoBusyError|已有.*正在|already running/i, '当前文章已有正在执行的任务，请等待完成或先取消'],
  [/FileNotFoundError|No such file|文件不存在/i, '目标文件不存在，请刷新列表或重新导入'],
  [/TimeoutError|timed out|AbortError/i, '请求超时，请检查模型或服务连通性后重试'],
  [/Failed to fetch|NetworkError|ECONNREFUSED|Load failed/i, '无法连接本地 Studio 服务，请确认服务仍在运行'],
  [/Traceback \(most recent call last\)/i, '服务端执行异常，请查看控制台或服务端日志'],
];

export function formatErrorMessage(err: unknown, fallback = '操作失败，请稍后重试'): string {
  if (err instanceof ApiError) {
    const raw = (err.message || '').trim();
    const clean = raw && !/Traceback|Error:/i.test(raw) ? raw : '';
    if (err.status === 404) return clean || '目标资源不存在，请刷新后重试';
    if (err.status === 409) return clean || '资源冲突：目标已存在或正在处理中';
    if (err.status === 401 || err.status === 403) return clean || '权限不足或校验未通过';
    if (err.status === 413) return '上传内容超过大小限制，请拆分后重试';
    if (err.status === 429) return '请求过于频繁，请稍后再试';
    if (err.status >= 502 && err.status <= 504) return '模型或上游服务响应超时，请检查配置后重试';
    if (err.status >= 500) return clean || '服务端处理异常，请稍后重试';
    if (clean) return clean;
  }

  const rawText = err instanceof Error ? err.message : String(err ?? '');
  for (const [re, friendly] of PATTERN_MAP) {
    if (re.test(rawText)) return friendly;
  }
  const trimmed = rawText.trim();
  if (!trimmed || /^\[object /.test(trimmed)) return fallback;
  return trimmed.length > 140 ? `${trimmed.slice(0, 140)}…` : trimmed;
}
