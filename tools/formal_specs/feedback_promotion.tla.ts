/**
 * TLA-ts formal specification (Track 2 optional enhancement):
 * AI adjudication & reader feedback explicit promotion.
 * Mirrors tests/formal/test_state_machines.py::test_formal_model_2_feedback_and_adjudication_bfs
 */

export type VerdictStatus = 'draft' | 'adopted' | 'discarded';

export interface AdjudicationState {
  status: VerdictStatus;
  userConfirmed: boolean;
  voiceMdWritten: boolean;
  writingConstraintsWritten: boolean;
  versionLen: number;
  cacheBypassed: boolean;
}

export function init(): AdjudicationState {
  return {
    status: 'draft',
    userConfirmed: false,
    voiceMdWritten: false,
    writingConstraintsWritten: false,
    versionLen: 1,
    cacheBypassed: false,
  };
}

export function noSilentPersistence(s: AdjudicationState): boolean {
  if (!s.userConfirmed && s.versionLen === 1) {
    return !s.voiceMdWritten && !s.writingConstraintsWritten;
  }
  return true;
}
