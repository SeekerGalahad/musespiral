/**
 * 设置页 Git 灾备状态。只在进入设置时装载，不进首屏 app.js。
 */

import { getJSON, postJSON, waitForJob } from '../core/api';
import './backup_badge.css';

export interface BackupStatus {
  ok?: boolean;
  initialized?: boolean;
  last_commit_at?: string;
  pending_changes?: number;
  git_available?: boolean;
  remote_configured?: boolean;
  tar_backup_latest?: string | null;
}

export const backupStatusText = (status: BackupStatus): string => {
  if (status.git_available === false) return '本机没有 git，无法做文本灾备';
  const when = status.last_commit_at || '还没有快照';
  const pending = Number(status.pending_changes ?? 0);
  return `上次快照 ${when} · 待同步 ${pending} 个文件`;
};

export const backupMetaText = (status: BackupStatus): string => {
  const remote = status.remote_configured ? '远端已配置' : '仅本地仓库';
  const tarRaw = status.tar_backup_latest || '';
  const tarName = tarRaw ? tarRaw.split(/[\\/]/).pop() || tarRaw : '';
  const tar = tarName ? `压缩包 ${tarName}` : '暂无压缩包备份';
  return `${remote} · ${tar}`;
};

export function mountBackupBadge(host: HTMLElement): { destroy: () => void } {
  let ticket = 0;
  let gitUnavailable = false;
  let running = false;
  host.replaceChildren();
  const summary = document.createElement('p');
  summary.className = 'bkup-summary';
  const meta = document.createElement('p');
  meta.className = 'bkup-meta';
  const run = document.createElement('button');
  run.type = 'button';
  run.className = 'btn';
  run.textContent = '立即 Git 灾备';
  host.append(summary, meta, run);

  const syncDisabled = (): void => {
    run.disabled = running || gitUnavailable;
  };

  const load = async (): Promise<void> => {
    const mine = ++ticket;
    const status = await getJSON<BackupStatus>('/api/backup/status');
    if (mine !== ticket || !host.isConnected) return;
    gitUnavailable = status.git_available === false;
    summary.textContent = backupStatusText(status);
    meta.textContent = backupMetaText(status);
    syncDisabled();
  };

  run.addEventListener('click', () => {
    if (running || gitUnavailable) return;
    const mine = ++ticket;
    running = true;
    syncDisabled();
    summary.textContent = '正在提交灾备任务…';
    void postJSON<{ job_id?: string }>('/api/backup/run', { confirm: true, push: false }).then(async (out) => {
      if (mine !== ticket || !host.isConnected) return;
      const jobId = String(out.job_id ?? '');
      if (!jobId) return;
      const job = await waitForJob(jobId);
      if (mine !== ticket || !host.isConnected) return;
      const status = String(job.status ?? '');
      summary.textContent = status === 'failed' ? String(job.error ?? '灾备失败') : '灾备任务已完成';
      if (status !== 'failed') await load();
    }).catch((err: unknown) => {
      if (mine !== ticket || !host.isConnected) return;
      summary.textContent = err instanceof Error ? err.message : '灾备失败';
    }).finally(() => {
      running = false;
      if (host.isConnected) syncDisabled();
    });
  });

  void load().catch((err: unknown) => {
    if (!host.isConnected) return;
    summary.textContent = err instanceof Error ? err.message : '灾备状态读取失败';
  });
  return { destroy: () => { ticket += 1; host.replaceChildren(); } };
}
