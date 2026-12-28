import { describe, it, expect, vi, afterEach } from 'vitest';
import { effectScope, nextTick, ref } from 'vue';
import { flushPromises } from '@vue/test-utils';
import { ElMessage } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import {
  useRowResize,
  getUnifiedRegularRowKey,
  getUnifiedFullRowKey,
} from '../../src/composables/useRowResize.js';
import {
  useQuickHistoryStatus,
  useQuickCleanupPreview,
} from '../../src/composables/useQuickHistoryControls.js';
import { useQuickHistorySafety } from '../../src/composables/useQuickHistorySafety.js';
import { useDesignBaselines } from '../../src/composables/useDesignBaselines.js';
import { comparisonGroups } from '../../src/composables/useDesignBaselineComparison.js';

const MIB = 1000000;
const POLICY_URL = '/api/admin/quick-history/policy';

const scopes = [];
afterEach(() => {
  for (const scope of scopes.splice(0)) scope.stop();
});

function withScope(factory) {
  const scope = effectScope();
  const state = scope.run(factory);
  scopes.push(scope);
  return state;
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((done, fail) => {
    resolve = done;
    reject = fail;
  });
  return { promise, resolve, reject };
}

function quickPolicy() {
  return { age: { enabled: true, days: 7 }, size: { enabled: false, bytes: null }, interval_seconds: 300 };
}

function statusPage() {
  return {
    automatic_capture_available: true,
    round: { recorded: true, status: 'completed', checked_at: '2026-12-04T01:05:30.000000Z' },
    policy: quickPolicy(),
    items: [],
    total: 0,
  };
}

function safetyView() {
  return {
    accounting_state: 'valid',
    configured: true,
    scheduled_limit_bytes: 10 * MIB,
    protection_limit_bytes: 20 * MIB,
    scheduled_stored_bytes: 3 * MIB,
    protection_stored_bytes: 4 * MIB,
    scheduled_snapshot_count: 5,
    protection_snapshot_count: 2,
    scheduled_headroom_bytes: 7 * MIB,
    protection_headroom_bytes: 16 * MIB,
    capture_admission: 'advisory_ready',
    restore_admission: 'advisory_ready',
    observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
  };
}

function confirmationRequired() {
  return Object.assign(new Error('需要确认'), { status: 409, code: 'QUICK_SAFETY_CONFIRMATION_REQUIRED' });
}

async function prepareRefusedSave(getImpl, putImpl, lost) {
  vi.spyOn(api, 'get').mockImplementation(getImpl);
  vi.spyOn(api, 'put').mockImplementation(putImpl);
  const state = withScope(() => useQuickHistorySafety(ref(true), lost));
  await state.load();
  state.openEditor();
  state.editField('scheduledLimit', '12000000');
  state.editField('protectionLimit', '22000000');
  return state;
}

function resizeEvent(rowElement, clientY) {
  return {
    currentTarget: { closest: () => rowElement },
    preventDefault: vi.fn(),
    clientY,
  };
}

describe('useRowResize 覆盖补充', () => {
  it('should read function sources and rehydrate when the form changes', async () => {
    localStorage.setItem('crf:designer:row-heights:7:inst', JSON.stringify({ r1: 60 }));
    localStorage.setItem('crf:designer:row-heights:8:inst', JSON.stringify({ r1: 90 }));
    const formId = ref(7);
    const kind = ref('inst');
    const hook = withScope(() => useRowResize(() => formId.value, () => kind.value));
    expect(hook.rowHeights).toEqual({ r1: 60 });
    formId.value = 8;
    await nextTick();
    expect(hook.rowHeights).toEqual({ r1: 90 });
  });

  it('should fall back to unknown keys for unified rows without a field id', () => {
    expect(getUnifiedRegularRowKey(null)).toBe('unified-regular:unknown');
    expect(getUnifiedFullRowKey(undefined)).toBe('unified-full:unknown');
  });

  it('should clamp and skip persistence when resizing without a storage key', () => {
    const row = { getBoundingClientRect: () => ({ height: 40 }) };
    const hook = withScope(() => useRowResize(null, 'inst'));
    const start = resizeEvent(row, 100);
    hook.onResizeStart('r1', start);
    try {
      for (const [clientY, expected] of [[0, 28], [500, 240], [110, 50]]) {
        const move = new Event('pointermove');
        Object.defineProperty(move, 'clientY', { value: clientY });
        window.dispatchEvent(move);
        expect(hook.rowHeights.r1).toBe(expected);
      }
    } finally {
      window.dispatchEvent(new Event('pointerup'));
    }
    expect(start.preventDefault).toHaveBeenCalledTimes(1);
    expect(hook.rowHeights).toEqual({ r1: 50 });
    expect(localStorage.length).toBe(0);
  });
});

describe('useQuickHistoryStatus 覆盖补充', () => {
  it('should ignore toggle while inactive and use the default handler on load rejection', async () => {
    const active = ref(false);
    const state = withScope(() => useQuickHistoryStatus(active));
    const get = vi.spyOn(api, 'get').mockRejectedValue(Object.assign(new Error('需要重新认证'), { status: 401 }));
    state.toggle();
    expect(state.expanded.value).toBe(false);
    expect(get).not.toHaveBeenCalled();
    active.value = true;
    state.toggle();
    await flushPromises();
    expect(get).toHaveBeenCalledTimes(1);
    expect(state.expanded.value).toBe(false);
    expect(state.status.value).toBeNull();
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('自动快照状态读取被拒绝'));
  });

  it('should skip policy reread without an editor and reject an invalid policy response', async () => {
    const get = vi.spyOn(api, 'get').mockImplementation((url) => {
      if (url === POLICY_URL) return Promise.resolve({ invalid: true });
      return Promise.resolve(statusPage());
    });
    const state = withScope(() => useQuickHistoryStatus(ref(true)));
    state.toggle();
    await flushPromises();
    await state.rereadPolicy();
    expect(get).toHaveBeenCalledTimes(1);
    state.openEditor();
    await state.rereadPolicy();
    expect(get).toHaveBeenCalledTimes(2);
    expect(state.serverPolicy.value).toBeNull();
    expect(state.serverPolicyError.value).toContain('服务器策略格式不符');
    expect(state.editing.value).toBe(true);
  });

  it('should discard a late policy reread failure after auth reset', async () => {
    const pending = deferred();
    vi.spyOn(api, 'get').mockImplementation((url) => {
      if (url === POLICY_URL) return pending.promise;
      return Promise.resolve(statusPage());
    });
    const state = withScope(() => useQuickHistoryStatus(ref(true)));
    state.toggle();
    await flushPromises();
    state.openEditor();
    const reread = state.rereadPolicy();
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    pending.reject(new Error('late policy failure'));
    await reread;
    await flushPromises();
    expect(state.editing.value).toBe(false);
    expect(state.serverPolicyError.value).toBe('');
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('should clear state and notify the host when policy reread is denied', async () => {
    const lost = vi.fn();
    vi.spyOn(api, 'get').mockImplementation((url) => {
      if (url === POLICY_URL) return Promise.reject(Object.assign(new Error('无权限'), { status: 403 }));
      return Promise.resolve(statusPage());
    });
    const state = withScope(() => useQuickHistoryStatus(ref(true), lost));
    state.toggle();
    await flushPromises();
    state.openEditor();
    await state.rereadPolicy();
    expect(lost).toHaveBeenCalledTimes(1);
    expect(state.editing.value).toBe(false);
    expect(state.status.value).toBeNull();
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('策略读取被拒绝'));
  });
});

describe('useQuickCleanupPreview 覆盖补充', () => {
  it('should skip load without a valid active project and drop a late rejection after auth reset', async () => {
    const pending = deferred();
    const spy = vi.spyOn(api, 'get').mockReturnValue(pending.promise);
    const projectId = ref(null);
    const active = ref(true);
    const state = withScope(() => useQuickCleanupPreview({ projectId, active }));
    await state.load();
    expect(spy).not.toHaveBeenCalled();
    active.value = false;
    projectId.value = 11;
    await state.load();
    expect(spy).not.toHaveBeenCalled();
    active.value = true;
    const loading = state.load();
    expect(spy).toHaveBeenCalledTimes(1);
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    pending.reject(new Error('late cleanup failure'));
    await loading;
    await flushPromises();
    expect(state.error.value).toBe('');
    expect(ElMessage.error).not.toHaveBeenCalled();
  });
});

describe('useQuickHistorySafety 覆盖补充', () => {
  it('should clear state with the default handler when load is denied', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(Object.assign(new Error('无权限'), { status: 403 }));
    const state = withScope(() => useQuickHistorySafety(ref(true)));
    await state.load();
    expect(state.view.value).toBeNull();
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('安全预算读取被拒绝'));
  });

  it('should drop a late safety load rejection after auth reset', async () => {
    const pending = deferred();
    vi.spyOn(api, 'get').mockReturnValue(pending.promise);
    const state = withScope(() => useQuickHistorySafety(ref(true), vi.fn()));
    const loading = state.load();
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    pending.reject(new Error('late load failure'));
    await loading;
    await flushPromises();
    expect(state.view.value).toBeNull();
    expect(state.error.value).toBe('');
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('should reject an invalid safety reread response without replacing the view', async () => {
    let calls = 0;
    vi.spyOn(api, 'get').mockImplementation(() => {
      calls += 1;
      if (calls === 1) return Promise.resolve(safetyView());
      return Promise.resolve({ invalid: true });
    });
    const state = withScope(() => useQuickHistorySafety(ref(true), vi.fn()));
    await state.load();
    state.openEditor();
    await state.rereadServer();
    expect(calls).toBe(2);
    expect(state.serverView.value).toBeNull();
    expect(state.rereading.value).toBe(false);
    expect(state.view.value.scheduled_limit_bytes).toBe(10 * MIB);
    expect(state.error.value).toBe('');
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('should silently clear a valid safety reread when a later reread response is invalid', async () => {
    let calls = 0;
    const valid = Object.assign(safetyView(), {
      scheduled_limit_bytes: 12 * MIB,
      scheduled_headroom_bytes: 9 * MIB,
    });
    vi.spyOn(api, 'get').mockImplementation(() => {
      calls += 1;
      if (calls === 1) return Promise.resolve(safetyView());
      if (calls === 2) return Promise.resolve(valid);
      return Promise.resolve({ invalid: true });
    });
    const state = withScope(() => useQuickHistorySafety(ref(true), vi.fn()));
    await state.load();
    state.openEditor();
    await state.rereadServer();
    expect(calls).toBe(2);
    expect(state.serverView.value).toEqual(valid);
    await state.rereadServer();
    expect(calls).toBe(3);
    expect(state.serverView.value).toBeNull();
    expect(state.rereading.value).toBe(false);
    expect(state.view.value.scheduled_limit_bytes).toBe(10 * MIB);
    expect(state.error.value).toBe('');
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('should discard a late safety reread success after auth reset', async () => {
    const pending = deferred();
    let calls = 0;
    vi.spyOn(api, 'get').mockImplementation(() => {
      calls += 1;
      if (calls === 1) return Promise.resolve(safetyView());
      return pending.promise;
    });
    const state = withScope(() => useQuickHistorySafety(ref(true), vi.fn()));
    await state.load();
    state.openEditor();
    const reread = state.rereadServer();
    expect(calls).toBe(2);
    expect(state.rereading.value).toBe(true);
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    pending.resolve(Object.assign(safetyView(), { scheduled_limit_bytes: 1 }));
    await reread;
    await flushPromises();
    expect(calls).toBe(2);
    expect(state.serverView.value).toBeNull();
    expect(state.view.value).toBeNull();
  });

  it('should discard a late safety reread rejection after auth reset', async () => {
    const pending = deferred();
    let calls = 0;
    vi.spyOn(api, 'get').mockImplementation(() => {
      calls += 1;
      if (calls === 1) return Promise.resolve(safetyView());
      return pending.promise;
    });
    const state = withScope(() => useQuickHistorySafety(ref(true), vi.fn()));
    await state.load();
    state.openEditor();
    const reread = state.rereadServer();
    expect(calls).toBe(2);
    expect(state.rereading.value).toBe(true);
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    pending.reject(new Error('late reread failure'));
    await reread;
    await flushPromises();
    expect(calls).toBe(2);
    expect(state.serverView.value).toBeNull();
    expect(state.error.value).toBe('');
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('should notify the host when safety reread is denied', async () => {
    let calls = 0;
    const lost = vi.fn();
    vi.spyOn(api, 'get').mockImplementation(() => {
      calls += 1;
      if (calls === 1) return Promise.resolve(safetyView());
      return Promise.reject(Object.assign(new Error('无权限'), { status: 403 }));
    });
    const state = withScope(() => useQuickHistorySafety(ref(true), lost));
    await state.load();
    state.openEditor();
    await state.rereadServer();
    expect(lost).toHaveBeenCalledTimes(1);
    expect(state.view.value).toBeNull();
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('安全预算读取被拒绝'));
  });

  it('should keep the draft when confirmation refresh returns an invalid view', async () => {
    let gets = 0;
    const state = await prepareRefusedSave(
      () => {
        gets += 1;
        if (gets === 1) return Promise.resolve(safetyView());
        return Promise.resolve({ invalid: true });
      },
      async () => {
        throw confirmationRequired();
      },
      vi.fn(),
    );
    await state.save();
    expect(gets).toBe(2);
    expect(state.editing.value).toBe(true);
    expect(state.form.value).toMatchObject({ scheduledLimit: '12000000', protectionLimit: '22000000' });
    expect(state.serverView.value).toBeNull();
    expect(state.saveError.value).toContain('本次未保存');
  });

  it('should discard a late confirmation refresh success after auth reset', async () => {
    const pending = deferred();
    let gets = 0;
    const state = await prepareRefusedSave(
      () => {
        gets += 1;
        if (gets === 1) return Promise.resolve(safetyView());
        return pending.promise;
      },
      async () => {
        throw confirmationRequired();
      },
      vi.fn(),
    );
    const saving = state.save();
    await flushPromises();
    expect(gets).toBe(2);
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    pending.resolve(Object.assign(safetyView(), { scheduled_limit_bytes: 1 }));
    await saving;
    await flushPromises();
    expect(state.view.value).toBeNull();
    expect(state.editing.value).toBe(false);
    expect(state.serverView.value).toBeNull();
  });

  it('should discard a late confirmation refresh rejection after auth reset', async () => {
    const pending = deferred();
    let gets = 0;
    const state = await prepareRefusedSave(
      () => {
        gets += 1;
        if (gets === 1) return Promise.resolve(safetyView());
        return pending.promise;
      },
      async () => {
        throw confirmationRequired();
      },
      vi.fn(),
    );
    const saving = state.save();
    await flushPromises();
    expect(gets).toBe(2);
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    pending.reject(new Error('late refresh failure'));
    await saving;
    await flushPromises();
    expect(state.view.value).toBeNull();
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('should clear state and notify the host when confirmation refresh is denied', async () => {
    let gets = 0;
    const lost = vi.fn();
    const state = await prepareRefusedSave(
      () => {
        gets += 1;
        if (gets === 1) return Promise.resolve(safetyView());
        return Promise.reject(Object.assign(new Error('无权限'), { status: 403 }));
      },
      async () => {
        throw confirmationRequired();
      },
      lost,
    );
    await state.save();
    expect(lost).toHaveBeenCalledTimes(1);
    expect(state.view.value).toBeNull();
    expect(state.editing.value).toBe(false);
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('安全预算读取被拒绝'));
  });

  it('should discard a late safety save rejection after auth reset', async () => {
    const pending = deferred();
    const get = vi.spyOn(api, 'get').mockResolvedValue(safetyView());
    const put = vi.spyOn(api, 'put').mockReturnValue(pending.promise);
    const state = withScope(() => useQuickHistorySafety(ref(true), vi.fn()));
    await state.load();
    state.openEditor();
    state.editField('scheduledLimit', '12000000');
    state.editField('protectionLimit', '22000000');
    const saving = state.save();
    expect(get).toHaveBeenCalledTimes(1);
    expect(put).toHaveBeenCalledTimes(1);
    expect(state.saving.value).toBe(true);
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    pending.reject(new Error('late save failure'));
    await saving;
    await flushPromises();
    expect(put).toHaveBeenCalledTimes(1);
    expect(state.view.value).toBeNull();
    expect(state.saving.value).toBe(false);
    expect(ElMessage.error).not.toHaveBeenCalled();
  });
});

describe('useDesignBaselines 与比较分组覆盖补充', () => {
  it('should drop the project list when the session changes while loading', async () => {
    const pending = deferred();
    const get = vi.spyOn(api, 'get').mockReturnValue(pending.promise);
    const state = withScope(() => useDesignBaselines(ref(true)));
    const loading = state.loadProjects();
    expect(get).toHaveBeenCalledTimes(1);
    localStorage.setItem('crf_token', 'changed-session');
    pending.resolve({ items: [{ id: 11, name: '项目A' }], total: 1 });
    await loading;
    expect(get).toHaveBeenCalledTimes(1);
    expect(state.projects.value).toEqual([]);
    expect(state.projectsTotal.value).toBe(0);
  });

  it('should ignore capture preview without a selected project', async () => {
    const getWithMetadata = vi.spyOn(api, 'getWithMetadata').mockResolvedValue({});
    const state = withScope(() => useDesignBaselines(ref(true)));
    await state.openCapture();
    expect(getWithMetadata).not.toHaveBeenCalled();
    expect(state.opening.value).toBe(false);
  });

  it('should remove manual table widths when toggling a table off', () => {
    const state = withScope(() => useDesignBaselines(ref(true)));
    const table = { key: 't1', ratios: [0.5, 0.5] };
    state.toggleWidths(table, true);
    expect(state.manualWeights.value).toEqual({ t1: [50, 50] });
    state.toggleWidths(table, false);
    expect(state.manualWeights.value).toEqual({});
  });

  it('should return no comparison groups for an empty result', () => {
    expect(comparisonGroups(null)).toEqual([]);
  });
});
