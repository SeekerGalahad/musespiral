/**
 * Wave E E-S3 · `d1_panels` 枢纽 `loadLanDropDrawer` 的 Vitest 锁（同
 * d1_panels_settings 纪律）。锁死三件事：
 *  ① `d1_panels` 枢纽导出 `loadLanDropDrawer`，解析结果带 `mountCaptureDrawer`
 *     （Integrator 收口单元的分派 `loadD1Panels().then(p => p.loadLanDropDrawer())
 *     .then(m => m.mountCaptureDrawer(host))` 因此可成立——契约面漂移即红）；
 *  ② 懒加载：`import('./d1_panels')` 本身**不**拉 `capture_drawer`，只有调用
 *     `loadLanDropDrawer()` 才拉（这就是 `app.js` +0 B 的机制）；
 *  ③ memoLoader 语义：同模块重复调用只装载一次（同一 promise 实例）。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  drawerLoads: 0,
  mountCaptureDrawer: vi.fn(() => ({ root: {}, refresh: vi.fn(), destroy: vi.fn() })),
}));

vi.mock('../capture_drawer', () => {
  h.drawerLoads += 1;
  return { mountCaptureDrawer: h.mountCaptureDrawer };
});
// 枢纽里其余面板与本切无关，给空模块避免拖入真实依赖。
vi.mock('../voice_distill_panel', () => ({ mountVoiceDistill: vi.fn() }));
vi.mock('../provenance_card', () => ({ mountProvenanceCard: vi.fn() }));
vi.mock('../attribution_panel', () => ({ mountAttributionPanel: vi.fn() }));
vi.mock('../backup_badge', () => ({ mountBackupBadge: vi.fn() }));
vi.mock('../settings_v2', () => ({ mountSettingsV2: vi.fn() }));
vi.mock('../material_highlights', () => ({ mountMaterialHighlights: vi.fn() }));
vi.mock('../evidence_matrix_modal', () => ({ mountEvidenceMatrixModal: vi.fn() }));

const freshD1 = async (): Promise<typeof import('../d1_panels')> => {
  vi.resetModules();
  return import('../d1_panels');
};

beforeEach(() => {
  h.drawerLoads = 0;
  h.mountCaptureDrawer.mockClear();
});

describe('d1_panels 枢纽：loadLanDropDrawer', () => {
  it('导入枢纽不触发 capture_drawer 装载（懒 chunk 边界）', async () => {
    const before = h.drawerLoads;
    const hub = await freshD1();
    expect(typeof hub.loadLanDropDrawer).toBe('function');
    expect(h.drawerLoads).toBe(before); // 枢纽导入本身零装载
  });

  it('调用后才装载，且解析出 mountCaptureDrawer', async () => {
    const hub = await freshD1();
    const mod = await hub.loadLanDropDrawer();
    expect(typeof mod.mountCaptureDrawer).toBe('function');
    expect(h.drawerLoads).toBeGreaterThan(0);
  });

  it('Integrator 分派链可走通：loadLanDropDrawer() → mountCaptureDrawer(host)', async () => {
    const hub = await freshD1();
    const host = { append: vi.fn() } as unknown as HTMLElement;
    await hub.loadLanDropDrawer().then((m) => m.mountCaptureDrawer(host));
    expect(h.mountCaptureDrawer).toHaveBeenCalledWith(host);
  });

  it('二次调用命中缓存（同一 promise，不重复装载）', async () => {
    const hub = await freshD1();
    const p1 = hub.loadLanDropDrawer();
    const p2 = hub.loadLanDropDrawer();
    expect(p1).toBe(p2); // memoLoader 同一实例恒返同一 promise
    await Promise.all([p1, p2]);
  });
});
