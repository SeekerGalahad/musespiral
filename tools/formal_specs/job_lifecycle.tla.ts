/**
 * TLA-ts formal specification (Track 2 optional enhancement):
 * JobRunner cooperative cancellation & bounded stream termination.
 * Mirrors tests/formal/test_state_machines.py::test_formal_model_1_job_lifecycle_bfs
 */

export type JobStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled' | 'rate_limited';

export interface JobState {
  status: JobStatus;
  cancelFlag: boolean;
  cancelDictEntry: boolean;
  hasCancelPoint: boolean;
  subprocAlive: boolean;
  wallExceeded: boolean;
  traySettled: boolean;
}

export const TERMINAL: ReadonlySet<JobStatus> = new Set(['done', 'failed', 'cancelled']);
export const NON_CANCELLABLE: ReadonlySet<JobStatus> = new Set([
  'done',
  'failed',
  'cancelled',
  'rate_limited',
]);

export function init(): JobState[] {
  return [
    {
      status: 'queued',
      cancelFlag: false,
      cancelDictEntry: false,
      hasCancelPoint: true,
      subprocAlive: false,
      wallExceeded: false,
      traySettled: false,
    },
    {
      status: 'queued',
      cancelFlag: false,
      cancelDictEntry: false,
      hasCancelPoint: false,
      subprocAlive: false,
      wallExceeded: false,
      traySettled: false,
    },
  ];
}

export function invariants(s: JobState): boolean {
  const noOrphan = !TERMINAL.has(s.status) || !s.subprocAlive;
  const noCancelLeak = !NON_CANCELLABLE.has(s.status) || !s.cancelDictEntry;
  const monotonicTray =
    (s.status !== 'queued' && s.status !== 'running') || !s.traySettled;
  return noOrphan && noCancelLeak && monotonicTray;
}
