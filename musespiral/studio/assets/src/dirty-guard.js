// A1.1 全站脏态守卫（beforeunload / pagehide / visibilitychange）
//
// 架构五问：
// - Q1 状态归谁：本模块只持有脏源注册表（回调指针），不复制布尔值；各域原始脏态仍归各自持有者。
// - Q2 回调守卫：isDirty() 全同步拉取，无异步竞态；register() 返回 unregister() 且支持同名覆盖。
// - Q3 撤销隔离：只读观测层，不触碰编辑器或画布撤销栈。
// - Q4 落盘义务：beforeunload / pagehide / visibilitychange(hidden) 三路径均同步触发 flushAll()。
// - Q5 并发边界：beforeunload 全同步执行（<2ms），零 await，避免浏览器忽略异步 preventDefault()。

export function createDirtyGuard(win = typeof window !== 'undefined' ? window : null, doc = typeof document !== 'undefined' ? document : null) {
  /** @type {Map<string, { category: string, label: string, isDirty: () => boolean, flush?: () => void }>} */
  const sources = new Map();
  let installed = false;

  function register(key, spec) {
    if (!key || !spec || typeof spec.isDirty !== 'function') {
      throw new TypeError('dirty-guard.register requires (key, { isDirty, ... })');
    }
    const entry = {
      category: String(spec.category || 'editor'),
      label: String(spec.label || key),
      isDirty: spec.isDirty,
      flush: typeof spec.flush === 'function' ? spec.flush : undefined,
    };
    sources.set(String(key), entry);
    refreshIndicator();
    return () => {
      if (sources.get(String(key)) === entry) {
        sources.delete(String(key));
        refreshIndicator();
      }
    };
  }

  function listDirty() {
    const dirty = [];
    for (const [key, entry] of sources.entries()) {
      try {
        if (entry.isDirty()) {
          dirty.push({ key, category: entry.category, label: entry.label });
        }
      } catch (_err) {
        // 单源回调异常不阻断其他脏源守卫
      }
    }
    return dirty;
  }

  function hasDirty() {
    return listDirty().length > 0;
  }

  function flushAll() {
    for (const entry of sources.values()) {
      if (entry.flush) {
        try {
          entry.flush();
        } catch (_err) {
          // 单源落盘异常不阻断后续源落盘
        }
      }
    }
  }

  function refreshIndicator() {
    if (!doc || typeof doc.getElementById !== 'function') return;
    const dot = doc.getElementById('dirty-dot');
    if (!dot) return;
    const dirty = listDirty();
    const active = dirty.length > 0;
    dot.classList.toggle('is-dirty', active);
    dot.hidden = !active;
    dot.title = active ? `未保存/进行中：${dirty.map((d) => d.label).join('、')}` : '';
  }

  function onBeforeUnload(e) {
    flushAll();
    if (hasDirty()) {
      e.preventDefault();
      e.returnValue = '';
      return '';
    }
    return undefined;
  }

  function onPageHide() {
    flushAll();
  }

  function onVisibilityChange() {
    if (doc && doc.visibilityState === 'hidden') {
      flushAll();
    }
  }

  function install() {
    if (installed || !win || typeof win.addEventListener !== 'function') return;
    installed = true;
    win.addEventListener('beforeunload', onBeforeUnload);
    win.addEventListener('pagehide', onPageHide);
    if (doc && typeof doc.addEventListener === 'function') {
      doc.addEventListener('visibilitychange', onVisibilityChange);
    }
  }

  function uninstall() {
    if (!installed || !win || typeof win.removeEventListener !== 'function') return;
    installed = false;
    win.removeEventListener('beforeunload', onBeforeUnload);
    win.removeEventListener('pagehide', onPageHide);
    if (doc && typeof doc.removeEventListener === 'function') {
      doc.removeEventListener('visibilitychange', onVisibilityChange);
    }
  }

  return {
    register,
    hasDirty,
    listDirty,
    flushAll,
    refreshIndicator,
    install,
    uninstall,
  };
}

const dirtyGuard = createDirtyGuard();
dirtyGuard.install();

if (typeof window !== 'undefined' && window.__ms) {
  window.__ms.dirty = dirtyGuard;
}

export const register = dirtyGuard.register;
export const hasDirty = dirtyGuard.hasDirty;
export const listDirty = dirtyGuard.listDirty;
export const flushAll = dirtyGuard.flushAll;
export const refreshIndicator = dirtyGuard.refreshIndicator;

export default dirtyGuard;
