/**
 * `#publish` 视图本地导入与 URL 抓取流程（publish/index.ts 内部拆分）。
 */

import { ApiError } from '../../core/api';
import { showToast } from '../../core/dom';
import { formatErrorMessage } from '../../core/error_map';
import { waitForPublishJob, type PublishApiClient } from './api';

export function readFileAsText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(reader.error || new Error('读取文件失败'));
    reader.readAsText(file);
  });
}

export async function runFetchUrlFlow(
  api: PublishApiClient,
  url: string,
  onDone: () => Promise<void>,
): Promise<void> {
  const res = await api.fetchUrl(url);
  showToast('已入队抓取（进度见右上任务中心）', 'ok');
  const job = await waitForPublishJob(api, res.job_id);
  if (job.status === 'failed') {
    showToast(`抓取失败：${job.error || '未知错误'}`, 'err');
    return;
  }
  showToast('文章抓取完成', 'ok');
  await onDone();
}

export async function runDroppedFilesFlow(
  api: PublishApiClient,
  fileList: FileList | File[],
  onImported: () => Promise<void>,
): Promise<void> {
  const mdFiles = Array.from(fileList).filter((f) => /\.(md|markdown)$/i.test(f.name));
  if (!mdFiles.length) {
    showToast('请拖入 .md 或 .markdown 文件', 'info');
    return;
  }
  let okCount = 0;
  for (const file of mdFiles) {
    let content = '';
    try {
      content = await readFileAsText(file);
      const saved = await api.saveMarkdown(file.name, content, false);
      okCount += 1;
      showToast(`已导入文章：${saved.article || file.name}`, 'ok');
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        showToast(`文章「${file.name}」已存在，可选择覆盖或重命名后重试`, 'err');
        const ms = (
          window as unknown as {
            __ms?: {
              askConfirm?: (o: {
                title: string;
                message: string;
                confirmText: string;
              }) => Promise<boolean>;
            };
          }
        ).__ms;
        const overwrite = ms?.askConfirm
          ? await ms.askConfirm({
              title: '同名文章冲突',
              message: `文章「${file.name}」已存在，是否覆盖？（旧版会自动备份至 .md.bak）`,
              confirmText: '覆盖',
            })
          : typeof window !== 'undefined' && window.confirm(`文章「${file.name}」已存在，是否覆盖？`);
        if (overwrite) {
          try {
            const saved = await api.saveMarkdown(file.name, content, true);
            okCount += 1;
            showToast(`已覆盖文章：${saved.article || file.name}`, 'ok');
            continue;
          } catch (err2) {
            showToast(`覆盖 ${file.name} 失败：${formatErrorMessage(err2)}`, 'err');
            continue;
          }
        }
        showToast(`已跳过同名文章：${file.name}`, 'info');
      } else {
        showToast(`导入 ${file.name} 失败：${formatErrorMessage(err)}`, 'err');
      }
    }
  }
  if (okCount > 0) {
    await onImported();
  }
}
