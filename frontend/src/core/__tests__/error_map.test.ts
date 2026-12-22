import { describe, expect, it } from 'vitest';

import { ApiError } from '../api';
import { formatErrorMessage } from '../error_map';

describe('formatErrorMessage (v1.0.1)', () => {
  it('maps HTTP status codes to actionable Chinese messages', () => {
    expect(formatErrorMessage(new ApiError('', 404))).toContain('不存在');
    expect(formatErrorMessage(new ApiError('', 409))).toContain('冲突');
    expect(formatErrorMessage(new ApiError('bad gateway', 502))).toContain('超时');
    expect(formatErrorMessage(new ApiError('Traceback (most recent call last): ...', 500))).toContain(
      '服务端处理异常',
    );
  });

  it('preserves clean server Chinese messages on 4xx/5xx', () => {
    expect(formatErrorMessage(new ApiError('文章已存在: demo.md（请重命名或确认覆盖）', 409))).toBe(
      '文章已存在: demo.md（请重命名或确认覆盖）',
    );
  });

  it('maps raw Python/network error strings cleanly', () => {
    expect(formatErrorMessage(new Error('VideoBusyError: task running'))).toContain('正在执行的任务');
    expect(formatErrorMessage(new Error('Failed to fetch'))).toContain('无法连接本地 Studio 服务');
    expect(formatErrorMessage(new Error('Traceback (most recent call last)\nKeyError'))).toContain(
      '服务端执行异常',
    );
  });
});
