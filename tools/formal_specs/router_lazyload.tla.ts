/**
 * TLA-ts formal specification (Track 2 optional enhancement):
 * 6-domain navigation, 14 legacy hashes, and lazy-load race protection.
 * Mirrors tests/formal/test_state_machines.py::test_formal_model_3_router_and_legacy_hashes_bfs
 */

export interface PendingLoad {
  view: string;
  seq: number;
}

export interface RouterState {
  currentView: string;
  navSeq: number;
  pending: PendingLoad[];
  mountedView: string;
  mountedSeq: number;
}

export function init(): RouterState {
  return {
    currentView: 'home',
    navSeq: 0,
    pending: [],
    mountedView: 'home',
    mountedSeq: 0,
  };
}

export function noStaleMount(prev: RouterState, next: RouterState): boolean {
  if (next.mountedSeq < prev.mountedSeq) return false;
  if (next.pending.length === 0 && next.navSeq > 0) {
    return next.mountedView === next.currentView && next.mountedSeq === next.navSeq;
  }
  return true;
}
