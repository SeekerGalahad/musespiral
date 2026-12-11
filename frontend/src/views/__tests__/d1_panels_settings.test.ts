/**
 * Studio 2.0 Phase 1 · S5 `#settings` 分派链的 Vitest 锁（正典 §4.2 Lane 4）。
 *
 * 锁死三件事：
 *  ① `d1_panels` 枢纽导出 `loadSettingsV2`，解析结果带 `mountSettingsV2`
 *     （main.ts 的一行分派 `loadD1Panels().then(p => p.loadSettingsV2()).then(m => m.mountSettingsV2())`
 *     因此可成立——契约面漂移即红）；
 *  ② 懒加载：`import('./d1_panels')` 本身**不**拉 `settings_v2`，只有调用
 *     `loadSettingsV2()` 才拉（这就是 `app.js` 只多一行分派、体积不涨的机制）；
 *  ③ memoLoader 语义：同模块重复调用只装载一次。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  settingsV2Loads: 0,
  mountSettingsV2: vi.fn(() => ({ root: {}, destroy: vi.fn() })),
}));

vi.mock('../settings_v2', () => {
  h.settingsV2Loads += 1;
  return { mountSettingsV2: h.mountSettingsV2 };
});
// 枢纽里其余四个面板与本切无关，给空模块避免拖入真实依赖。
vi.mock('../voice_distill_panel', () => ({ mountVoiceDistill: vi.fn() }));
vi.mock('../provenance_card', () => ({ mountProvenanceCard: vi.fn() }));
vi.mock('../attribution_panel', () => ({ mountAttributionPanel: vi.fn() }));
vi.mock('../backup_badge', () => ({ mountBackupBadge: vi.fn() }));

const freshD1 = async (): Promise<typeof import('../d1_panels')> => {
  vi.resetModules();
  return import('../d1_panels');
};

beforeEach(() => {
  h.settingsV2Loads = 0;
  h.mountSettingsV2.mockClear();
});

describe('d1_panels 枢纽：loadSettingsV2', () => {
  it('导入枢纽不触发 settings_v2 装载（懒 chunk 边界）', async () => {
    const before = h.settingsV2Loads;
    const hub = await freshD1();
    expect(typeof hub.loadSettingsV2).toBe('function');
    expect(h.settingsV2Loads).toBe(before); // 枢纽导入本身零装载
  });

  it('调用后才装载，且解析出 mountSettingsV2', async () => {
    const hub = await freshD1();
    const mod = await hub.loadSettingsV2();
    expect(typeof mod.mountSettingsV2).toBe('function');
    expect(h.settingsV2Loads).toBeGreaterThan(0);
  });

  it('main.ts 分派链可走通：loadSettingsV2() → mountSettingsV2()', async () => {
    const hub = await freshD1();
    await hub.loadSettingsV2().then((m) => m.mountSettingsV2());
    expect(h.mountSettingsV2).toHaveBeenCalledTimes(1);
  });

  it('二次调用命中缓存（同一 promise，不重复装载）', async () => {
    const hub = await freshD1();
    const p1 = hub.loadSettingsV2();
    const p2 = hub.loadSettingsV2();
    expect(p1).toBe(p2); // memoLoader 同一实例恒返同一 promise
    await Promise.all([p1, p2]);
  });
});
