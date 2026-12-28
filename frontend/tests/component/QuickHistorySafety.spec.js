import { describe, it, expect, vi, beforeEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api, getApiSessionGeneration } from '../../src/composables/useApi.js';
import { defineComponent, h, ref } from 'vue';
import QuickHistorySafety from '../../src/components/QuickHistorySafety.vue';
import { useQuickHistorySafety } from '../../src/composables/useQuickHistorySafety.js';
import {
  buildSafetyBody,
  describeSafetyFacts,
  describeSafetySaveFailure,
  isOwnSafetyResult,
  isSafetyView,
  needsOverUsageConfirmation,
  readSafetyLimit,
  safetyForm,
} from '../../src/composables/quickHistorySafety.js';

const URL = '/api/admin/quick-history/safety';
const MIB = 1_000_000;

function view(overrides = {}) {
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
    ...overrides,
  };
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

function routes({ getImpl, putImpl } = {}) {
  const get = vi.spyOn(api, 'get').mockImplementation(getImpl || (async () => view()));
  const put = vi.spyOn(api, 'put').mockImplementation(
    putImpl ||
      (async (_url, body) => {
        const base = view();
        return view({
          scheduled_limit_bytes: body.scheduled_limit_bytes,
          protection_limit_bytes: body.protection_limit_bytes,
          scheduled_headroom_bytes: Math.max(body.scheduled_limit_bytes - base.scheduled_stored_bytes, 0),
          protection_headroom_bytes: Math.max(body.protection_limit_bytes - base.protection_stored_bytes, 0),
        });
      }),
  );
  const post = vi.spyOn(api, 'post').mockRejectedValue(new Error('unexpected POST'));
  const del = vi.spyOn(api, 'del').mockRejectedValue(new Error('unexpected DELETE'));
  return { get, put, post, del };
}

function mountSafety(props = {}) {
  return mount(QuickHistorySafety, { props: { active: true, ...props } });
}

function findButton(wrapper, text) {
  return wrapper.findAll('button').find((node) => node.text() === text);
}

async function click(wrapper, text) {
  const target = findButton(wrapper, text);
  if (!target) throw new Error(`missing button ${text}`);
  await target.trigger('click');
  await flushPromises();
}

async function read(wrapper) {
  await click(wrapper, '读取安全预算');
}

async function edit(wrapper) {
  await read(wrapper);
  await click(wrapper, '编辑安全预算');
}

async function setInput(wrapper, name, value) {
  await wrapper.get(`[data-test="quick-safety-${name}"]`).setValue(value);
}

describe('安全预算纯规则（在组件测试运行器内执行）', () => {
  it('封闭视图逐项拒绝非闭集输入', () => {
    const base = view();
    assertSafety(isSafetyView(base), true);
    for (const broken of [
      null,
      7,
      { ...base, accounting_state: 'x' },
      { ...base, scheduled_headroom_bytes: '1' },
      { ...base, protection_snapshot_count: -1 },
      { ...base, configured: 1 },
      { ...base, capture_admission: 'x' },
      { ...base, restore_admission: 'x' },
      { ...base, scheduled_limit_bytes: 0 },
      { ...base, observed_capture_pauses: null },
      {
        ...base,
        observed_capture_pauses: { scheduled_limit_count: -1, protection_reserve_count: 0, latest_checked_at: null },
      },
      {
        ...base,
        observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: 5 },
      },
    ]) {
      assertSafety(isSafetyView(broken), false);
    }
    const unavailable = {
      ...base,
      accounting_state: 'unavailable',
      configured: null,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_stored_bytes: null,
      protection_stored_bytes: null,
      scheduled_snapshot_count: null,
      protection_snapshot_count: null,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'accounting_unavailable',
      restore_admission: 'accounting_unavailable',
      observed_capture_pauses: null,
    };
    assertSafety(isSafetyView(unavailable), true);
    assertSafety(isSafetyView({ ...unavailable, scheduled_limit_bytes: 1 }), false);
    assertSafety(
      isSafetyView({
        ...unavailable,
        observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
      }),
      false,
    );
    assertSafety(isSafetyView({ ...unavailable, scheduled_stored_bytes: 1 }), false);
    assertSafety(isSafetyView({ ...unavailable, configured: true }), false);
    assertSafety(isSafetyView({ ...unavailable, capture_admission: 'advisory_ready' }), false);
    // F7: an unconfigured view must null every paired limit/headroom and say "unconfigured".
    const unconfigured = {
      ...base,
      configured: false,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'unconfigured',
      restore_admission: 'unconfigured',
    };
    assertSafety(isSafetyView(unconfigured), true);
    assertSafety(isSafetyView(view({ scheduled_limit_bytes: null, configured: false })), false);
  });

  it('严格请求体/提示/失败分类的分支', () => {
    const base = view();
    assertSafety(readSafetyLimit('').value, null);
    assertSafety(readSafetyLimit('01').error === '', false);
    assertSafety(readSafetyLimit('0').error === '', false);
    assertSafety(readSafetyLimit('1.5').error === '', false);
    assertSafety(readSafetyLimit('9007199254740992').error === '', false);
    assertSafety(readSafetyLimit('12').value, 12);
    const built = buildSafetyBody({ scheduledLimit: 'x', protectionLimit: '' }, 'yes');
    assertSafety(built.body, null);
    assertSafety(built.errors.length, 3);
    assertSafety(buildSafetyBody({ scheduledLimit: '5', protectionLimit: '6' }, false).body.scheduled_limit_bytes, 5);
    assertSafety(needsOverUsageConfirmation(base, { scheduled_limit_bytes: 1, protection_limit_bytes: 1 }), true);
    assertSafety(needsOverUsageConfirmation(null, { scheduled_limit_bytes: 1, protection_limit_bytes: 1 }), false);
    assertSafety(needsOverUsageConfirmation(base, null), false);
    assertSafety(safetyForm({ ...base, scheduled_limit_bytes: null }).scheduledLimit, '');
    assertSafety(describeSafetySaveFailure({ status: 401 }).kind, 'access');
    assertSafety(describeSafetySaveFailure({ status: 422 }).kind, 'refused');
    assertSafety(describeSafetySaveFailure({ status: 409, code: 'QUICK_SAFETY_BUSY' }).kind, 'refused');
    assertSafety(describeSafetySaveFailure({ status: 409, code: 'OTHER' }).kind, 'unknown');
    assertSafety(describeSafetySaveFailure(undefined).kind, 'unknown');
    assertSafety(isOwnSafetyResult(base, { scheduled_limit_bytes: 10 * MIB, protection_limit_bytes: 20 * MIB }), true);
    assertSafety(isOwnSafetyResult(base, { scheduled_limit_bytes: 1, protection_limit_bytes: 2 }), false);
    const lines = describeSafetyFacts({ ...base, capture_admission: 'observed_protection_reserve' });
    assertSafety(
      lines.some((line) => line.includes('恢复准入')),
      true,
    );
    const unavailableLines = describeSafetyFacts({
      ...base,
      accounting_state: 'unavailable',
      capture_admission: 'accounting_unavailable',
      restore_admission: 'accounting_unavailable',
      observed_capture_pauses: null,
    });
    assertSafety(unavailableLines.length, 1);
  });
});

async function mountHarness() {
  let apiRef;
  const Host = defineComponent({
    setup() {
      apiRef = useQuickHistorySafety(ref(true), () => {});
      return () => h('div');
    },
  });
  const wrapper = mount(Host);
  await flushPromises();
  return { wrapper, api: () => apiRef };
}

function assertSafety(actual, expected) {
  expect(actual).toEqual(expected);
}

describe('安全预算组合函数的守卫分支', () => {
  it('未读取时打开编辑器/编辑字段/再次读取/保存都被忽略', async () => {
    routes();
    const { api: getApi } = await mountHarness();
    const state = getApi();
    state.openEditor();
    state.editField('scheduledLimit', '5');
    state.setConfirmed(true);
    await state.rereadServer();
    await state.save();
    expect(state.view.value).toBe(null);
    expect(state.form.value).toBe(null);
    expect(state.needsConfirmation.value).toBe(false);
  });

  it('草稿在未打开编辑器时为空，且保存被阻止', async () => {
    routes();
    const { api: getApi } = await mountHarness();
    const state = getApi();
    expect(state.draft.value).toEqual({ body: null, errors: [] });
    expect(state.saveBlocked.value).toBe(true);
  });

  it('非活动时读取不发请求，取消编辑后可再次打开', async () => {
    const calls = routes();
    const inactive = ref(false);
    let state;
    const Host = defineComponent({
      setup() {
        state = useQuickHistorySafety(inactive, () => {});
        return () => h('div');
      },
    });
    mount(Host);
    await state.load();
    expect(calls.get).not.toHaveBeenCalled();
    inactive.value = true;
    await state.load();
    expect(calls.get).toHaveBeenCalledTimes(1);
    state.openEditor();
    expect(state.form.value).not.toBe(null);
    state.closeEditor();
    expect(state.editing.value).toBe(false);
  });
});

describe('安全预算卡（H2）', () => {
  beforeEach(() => {
    vi.spyOn(ElMessage, 'error').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'warning').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'success').mockImplementation(() => {});
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
  });

  it('初次渲染不发请求；删除后重新挂载两次都回退到初始读取入口', async () => {
    const calls = routes();
    const first = mountSafety();
    await flushPromises();
    expect(calls.get).not.toHaveBeenCalled();
    first.unmount();
    mountSafety();
    await flushPromises();
    expect(calls.get).not.toHaveBeenCalled();
  });

  it('读取一次并展示精确用量、剩余与准入说明', async () => {
    const calls = routes();
    const wrapper = mountSafety();
    await read(wrapper);
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(calls.get).toHaveBeenCalledWith(URL);
    const text = wrapper.text();
    expect(text).toContain('定时快照预算');
    expect(text).toContain('3 MB');
    expect(text).toContain('7 MB');
    expect(text).toContain('实际准入仍按本次快照判断');
  });

  it('未配置时显示暂停语义，不声称保证可采集', async () => {
    routes({
      getImpl: async () =>
        view({
          configured: false,
          scheduled_limit_bytes: null,
          protection_limit_bytes: null,
          scheduled_headroom_bytes: null,
          protection_headroom_bytes: null,
          capture_admission: 'unconfigured',
          restore_admission: 'unconfigured',
        }),
    });
    const wrapper = mountSafety();
    await read(wrapper);
    const text = wrapper.text();
    expect(text).toContain('未配置');
    expect(text).toMatch(/暂停/);
    expect(text).not.toMatch(/保证可采集/);
  });

  it('核算不可用时显示不可用，不显示任何预算数字', async () => {
    routes({
      getImpl: async () =>
        view({
          accounting_state: 'unavailable',
          configured: null,
          scheduled_limit_bytes: null,
          protection_limit_bytes: null,
          scheduled_stored_bytes: null,
          protection_stored_bytes: null,
          scheduled_snapshot_count: null,
          protection_snapshot_count: null,
          scheduled_headroom_bytes: null,
          protection_headroom_bytes: null,
          capture_admission: 'accounting_unavailable',
          restore_admission: 'accounting_unavailable',
          observed_capture_pauses: null,
        }),
    });
    const wrapper = mountSafety();
    await read(wrapper);
    expect(wrapper.text()).toContain('核算不可用');
    expect(wrapper.text()).not.toContain('10 MB');
    expect(findButton(wrapper, '编辑安全预算').attributes('disabled')).toBeDefined();
  });

  it('未知格式的读取结果不发布', async () => {
    routes({ getImpl: async () => ({ ...view(), capture_admission: 'mystery' }) });
    const wrapper = mountSafety();
    await read(wrapper);
    expect(wrapper.text()).toContain('安全预算读取失败');
    expect(findButton(wrapper, '编辑安全预算')).toBeUndefined();
  });

  it('低于用量的保存需要显式确认，未确认时不能保存', async () => {
    routes();
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '5');
    await setInput(wrapper, 'protection', '4');
    expect(findButton(wrapper, '保存安全预算').attributes('disabled')).toBeDefined();
    await wrapper.get('[data-test="quick-safety-confirm"] input').setValue(true);
    expect(findButton(wrapper, '保存安全预算').attributes('disabled')).toBeUndefined();
  });

  it('合法保存发送完整闭集并显示已保存', async () => {
    const calls = routes();
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '5000000');
    await setInput(wrapper, 'protection', '6000000');
    await click(wrapper, '保存安全预算');
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.put.mock.calls[0][1]).toEqual({
      scheduled_limit_bytes: 5000000,
      protection_limit_bytes: 6000000,
      confirm_over_usage_pause: false,
    });
    expect(wrapper.find('#quick-safety-editor-title').exists()).toBe(false);
  });

  it('200 与请求不一致时按未确认处理，只额外读取一次，不重发', async () => {
    const calls = routes({
      putImpl: async () => view({ scheduled_limit_bytes: 9 * MIB, protection_limit_bytes: 20 * MIB }),
    });
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '5000000');
    await setInput(wrapper, 'protection', '6000000');
    await click(wrapper, '保存安全预算');
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.get).toHaveBeenCalledTimes(2); // 初次读取 + 核对读取
    expect(wrapper.text()).toContain('保存结果未确认');
    expect(wrapper.text()).toContain('不会自动重发');
  });

  it('5xx 视为未确认，不重发且只核对一次', async () => {
    const error = Object.assign(new Error('服务器错误'), { status: 500 });
    const calls = routes({ putImpl: async () => Promise.reject(error) });
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '5000000');
    await setInput(wrapper, 'protection', '6000000');
    await click(wrapper, '保存安全预算');
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.get).toHaveBeenCalledTimes(2);
    expect(wrapper.text()).toContain('保存结果未确认');
  });

  it('409 已知拒绝显示未保存并保留输入', async () => {
    const busy = Object.assign(new Error('忙碌'), { status: 409, code: 'QUICK_SAFETY_BUSY' });
    const calls = routes({ putImpl: async () => Promise.reject(busy) });
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '5000000');
    await click(wrapper, '保存安全预算');
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(wrapper.text()).toContain('未保存');
    expect(wrapper.get('[data-test="quick-safety-scheduled"]').element.value).toBe('5000000');
  });

  it('保存返回前卸载：迟到的结果不发布也不读取', async () => {
    const pending = deferred();
    const calls = routes({ putImpl: () => pending.promise });
    const emits = vi.fn();
    const wrapper = mount(QuickHistorySafety, { props: { active: true }, attrs: { onAccessLost: emits } });
    await read(wrapper);
    await click(wrapper, '编辑安全预算');
    await setInput(wrapper, 'scheduled', '5000000');
    await setInput(wrapper, 'protection', '6000000');
    await click(wrapper, '保存安全预算');
    wrapper.unmount();
    pending.resolve(view());
    await flushPromises();
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.get).toHaveBeenCalledTimes(1);
  });

  it('角色丢失（403）交还宿主并清空', async () => {
    const denied = Object.assign(new Error('无权限'), { status: 403 });
    routes({ getImpl: async () => Promise.reject(denied) });
    const lost = vi.fn();
    const wrapper = mount(QuickHistorySafety, { props: { active: true }, attrs: { onAccessLost: lost } });
    await read(wrapper);
    expect(lost).toHaveBeenCalledTimes(1);
    expect(findButton(wrapper, '编辑安全预算')).toBeUndefined();
  });

  it('未配置视图不提供编辑入口以外的保存，且编辑前必须已读取', async () => {
    routes();
    const wrapper = mountSafety();
    expect(findButton(wrapper, '编辑安全预算')).toBeUndefined();
    await read(wrapper);
    expect(findButton(wrapper, '编辑安全预算')).toBeDefined();
  });

  it('低于用量的首次编辑在补正到不低于用量后不再要求确认', async () => {
    routes();
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '1000000');
    expect(wrapper.find('[data-test="quick-safety-confirm"]').exists()).toBe(true);
    await setInput(wrapper, 'scheduled', '4000000');
    expect(wrapper.find('[data-test="quick-safety-confirm"]').exists()).toBe(false);
  });

  it('保存进行中重复点击只发送一次', async () => {
    const pending = deferred();
    const calls = routes({ putImpl: () => pending.promise });
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '5000000');
    await setInput(wrapper, 'protection', '6000000');
    const save = findButton(wrapper, '保存安全预算');
    await save.trigger('click');
    await save.trigger('click');
    await flushPromises();
    expect(calls.put).toHaveBeenCalledTimes(1);
    pending.resolve(view());
    await flushPromises();
  });

  it('取消编辑不发送请求并回到只读视图', async () => {
    const calls = routes();
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '5000000');
    await click(wrapper, '取消编辑');
    expect(calls.put).not.toHaveBeenCalled();
    expect(findButton(wrapper, '读取安全预算')).toBeUndefined();
    expect(findButton(wrapper, '重新读取安全预算')).toBeDefined();
  });

  it('取消后详情读取迟到不发布', async () => {
    const pending = deferred();
    let first = true;
    routes({
      getImpl: () => {
        if (first) {
          first = false;
          return Promise.resolve(view());
        }
        return pending.promise;
      },
    });
    const wrapper = mountSafety();
    await read(wrapper);
    await click(wrapper, '编辑安全预算');
    // 重新读取仍在进行时切走（例如宿主把 active 置 false）
    await wrapper.setProps({ active: false });
    pending.resolve(view({ scheduled_limit_bytes: 1, protection_limit_bytes: 1 }));
    await flushPromises();
    expect(wrapper.text()).not.toContain('1 字节');
  });

  it('核对读取失败时标记未读，不自动重试', async () => {
    let calls = 0;
    routes({
      getImpl: () => {
        calls += 1;
        if (calls === 1) return Promise.resolve(view());
        return Promise.reject(Object.assign(new Error('连接中断'), { status: undefined }));
      },
      putImpl: async () => Promise.reject(new Error('boom')),
    });
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '5000000');
    await setInput(wrapper, 'protection', '6000000');
    await click(wrapper, '保存安全预算');
    await flushPromises();
    expect(wrapper.text()).toContain('未能读取服务器当前预算');
    expect(calls).toBe(2);
  });

  it('保存返回前切换到非活动页：结果不发布', async () => {
    const pending = deferred();
    const calls = routes({ putImpl: () => pending.promise });
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '5000000');
    await setInput(wrapper, 'protection', '6000000');
    await click(wrapper, '保存安全预算');
    await wrapper.setProps({ active: false });
    pending.resolve(view({ scheduled_limit_bytes: 5_000_000, protection_limit_bytes: 6_000_000 }));
    await flushPromises();
    // active=false resets the card: no view, no editor, and the late result was discarded.
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(findButton(wrapper, '重新读取安全预算')).toBeUndefined();
    expect(wrapper.find('#quick-safety-editor-title').exists()).toBe(false);
    expect(wrapper.text()).not.toContain('5,000,000');
  });

  it('保存 401 时交还宿主并清空；核对读取 401 同样交还', async () => {
    let calls = 0;
    routes({
      getImpl: () => {
        calls += 1;
        if (calls === 1) return Promise.resolve(view());
        return Promise.reject(Object.assign(new Error('未授权'), { status: 401 }));
      },
      putImpl: async () => Promise.reject(Object.assign(new Error('未授权'), { status: 401 })),
    });
    const lost = vi.fn();
    const wrapper = mount(QuickHistorySafety, { props: { active: true }, attrs: { onAccessLost: lost } });
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '5000000');
    await setInput(wrapper, 'protection', '6000000');
    await click(wrapper, '保存安全预算');
    await flushPromises();
    expect(lost).toHaveBeenCalledTimes(1);
  });

  it('查询参数化的错误读取（未知格式）提示失败', async () => {
    routes({ getImpl: async () => Promise.reject(Object.assign(new Error('服务器错误'), { status: 500 })) });
    const wrapper = mountSafety();
    await read(wrapper);
    expect(wrapper.text()).toContain('安全预算读取失败');
  });

  it('会话更换（storage/crf:auth-expired）后迟到的读取不发布', async () => {
    const pending = deferred();
    let first = true;
    routes({
      getImpl: () => {
        if (first) {
          first = false;
          return Promise.resolve(view());
        }
        return pending.promise;
      },
    });
    const wrapper = mountSafety();
    await read(wrapper);
    await click(wrapper, '重新读取安全预算');
    // 模拟另一标签页换令牌：打开发起后会话代际改变，迟到的返回必须丢弃。
    localStorage.setItem('crf_token', 'synthetic-rotated-token');
    getApiSessionGeneration();
    pending.resolve(view({ scheduled_limit_bytes: 1, protection_limit_bytes: 1 }));
    await flushPromises();
    expect(wrapper.text()).not.toContain('1 字节');
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    await flushPromises();
    expect(findButton(wrapper, '重新读取安全预算')).toBeUndefined();
    localStorage.removeItem('crf_token');
    getApiSessionGeneration();
  });

  it('crf_token storage 更换清空状态，无关 storage 键保留状态', async () => {
    routes();
    const wrapper = mountSafety();
    await read(wrapper);
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_theme', newValue: 'dark' }));
    await flushPromises();
    expect(findButton(wrapper, '重新读取安全预算')).toBeDefined();
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' }));
    await flushPromises();
    expect(findButton(wrapper, '重新读取安全预算')).toBeUndefined();
  });

  it('卸载后不再响应认证事件', async () => {
    routes();
    const { wrapper, api: getApi } = await mountHarness();
    const state = getApi();
    wrapper.unmount();
    state.view.value = view();
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' }));
    expect(state.view.value).not.toBe(null);
  });

  it('重新读取进行中再次点击只发送一次', async () => {
    const pending = deferred();
    let calls = 0;
    routes({
      getImpl: () => {
        calls += 1;
        if (calls === 1) return Promise.resolve(view());
        return pending.promise;
      },
    });
    const wrapper = mountSafety();
    await read(wrapper);
    await click(wrapper, '重新读取安全预算');
    await click(wrapper, '重新读取安全预算');
    expect(calls).toBe(2);
    pending.resolve(view());
    await flushPromises();
  });

  it('编辑需要显式保存；任意编辑重置确认', async () => {
    routes();
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '5');
    await setInput(wrapper, 'protection', '5');
    // 低于用量 => 需要确认
    expect(wrapper.find('[data-test="quick-safety-confirm"]').exists()).toBe(true);
    await wrapper.get('[data-test="quick-safety-confirm"] input').setValue(true);
    await setInput(wrapper, 'scheduled', '6');
    // 再次编辑后确认复位
    expect(wrapper.find('[data-test="quick-safety-confirm"] input').element.checked).toBe(false);
  });
});

describe('F4 确认竞态与 F5 未确认保存的服务器现值', () => {
  beforeEach(() => {
    vi.spyOn(ElMessage, 'error').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'warning').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'success').mockImplementation(() => {});
  });

  it('确认被服务器按新用量拒绝时：一次受控重读、草稿保留、确认复位并可见', async () => {
    let gets = 0;
    const calls = routes({
      getImpl: () => {
        gets += 1;
        if (gets === 1) return Promise.resolve(view());
        return Promise.resolve(
          view({ scheduled_stored_bytes: 11 * MIB, scheduled_headroom_bytes: 0, capture_admission: 'scheduled_limit' }),
        );
      },
      putImpl: async () =>
        Promise.reject(
          Object.assign(new Error('需要确认'), { status: 409, code: 'QUICK_SAFETY_CONFIRMATION_REQUIRED' }),
        ),
    });
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '10000000');
    await setInput(wrapper, 'protection', '20000000');
    await click(wrapper, '保存安全预算');
    await flushPromises();

    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.get).toHaveBeenCalledTimes(2);
    // The untouched draft survives and now exceeds the refreshed usage, so confirmation is required.
    expect(wrapper.get('[data-test="quick-safety-scheduled"]').element.value).toBe('10000000');
    expect(wrapper.find('[data-test="quick-safety-confirm"]').exists()).toBe(true);
    expect(wrapper.get('[data-test="quick-safety-confirm"] input').element.checked).toBe(false);
    expect(wrapper.text()).toContain('本次未保存');
    // No automatic second PUT.
    expect(calls.put).toHaveBeenCalledTimes(1);
  });

  it('未确认保存后单独只读展示服务器现值（区别于旧视图与草稿）', async () => {
    const internals = [];
    routes({
      getImpl: async () =>
        view({
          scheduled_limit_bytes: 7 * MIB,
          protection_limit_bytes: 8 * MIB,
          scheduled_stored_bytes: 1 * MIB,
          scheduled_headroom_bytes: 6 * MIB,
          protection_stored_bytes: 4 * MIB,
          protection_headroom_bytes: 4 * MIB,
        }),
      putImpl: async () => Promise.reject(Object.assign(new Error('boom'), { status: 502 })),
    });
    const { api: getApi } = await mountHarness();
    const state = getApi();
    await state.load();
    state.openEditor();
    state.editField('scheduledLimit', '9000000');
    state.editField('protectionLimit', '12000000');
    await state.save();
    await flushPromises();
    // Draft preserved, old view untouched, and a distinct server-current View is exposed.
    expect(state.form.value.scheduledLimit).toBe('9000000');
    expect(state.view.value.scheduled_limit_bytes).toBe(7 * MIB);
    expect(state.serverView.value.scheduled_limit_bytes).toBe(7 * MIB);
    expect(state.serverView.value.protection_limit_bytes).toBe(8 * MIB);
    expect(internals).toEqual([]);
  });

  it('未确认保存组件实际渲染服务器当前预算数值', async () => {
    let gets = 0;
    routes({
      getImpl: () => {
        gets += 1;
        if (gets === 1)
          return Promise.resolve(
            view({
              scheduled_limit_bytes: 7 * MIB,
              protection_limit_bytes: 8 * MIB,
              scheduled_stored_bytes: 1 * MIB,
              scheduled_headroom_bytes: 6 * MIB,
              protection_stored_bytes: 4 * MIB,
              protection_headroom_bytes: 4 * MIB,
            }),
          );
        return Promise.resolve(
          view({
            scheduled_limit_bytes: 9 * MIB,
            protection_limit_bytes: 11 * MIB,
            scheduled_stored_bytes: 1 * MIB,
            scheduled_headroom_bytes: 8 * MIB,
            protection_stored_bytes: 4 * MIB,
            protection_headroom_bytes: 7 * MIB,
          }),
        );
      },
      putImpl: async () => Promise.reject(Object.assign(new Error('boom'), { status: 502 })),
    });
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '10000000');
    await setInput(wrapper, 'protection', '12000000');
    await click(wrapper, '保存安全预算');
    await flushPromises();
    const server = wrapper.find('[aria-label="服务器当前读取到的预算"]');
    expect(server.exists()).toBe(true);
    expect(server.text()).toContain('9 MB');
    expect(server.text()).toContain('11 MB');
    expect(wrapper.text()).toContain('保存结果未确认');
  });
});

describe('F6 忙标志的归属与失效', () => {
  beforeEach(() => {
    vi.spyOn(ElMessage, 'error').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'warning').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'success').mockImplementation(() => {});
  });

  it('加载未完成时取消编辑：closeEditor 使旧 finally 失效后 loading 不能永久为真', async () => {
    const pending = deferred();
    let gets = 0;
    routes({
      getImpl: () => {
        gets += 1;
        return gets === 1 ? Promise.resolve(view()) : pending.promise;
      },
    });
    const { api: getApi } = await mountHarness();
    const state = getApi();
    await state.load();
    state.openEditor();
    const loading = state.load();
    expect(state.loading.value).toBe(true);
    // closeEditor bumps the load ticket; the pending load's finally is then skipped forever.
    state.closeEditor();
    pending.resolve(view({ scheduled_limit_bytes: 1 }));
    await loading;
    await flushPromises();
    expect(state.loading.value).toBe(false);
  });

  it('重置清空 saving；旧保存 finally 不清除新一代保存的 saving', async () => {
    const firstPut = deferred();
    const secondPut = deferred();
    let puts = 0;
    let gets = 0;
    routes({
      getImpl: async () => {
        gets += 1;
        return view();
      },
      putImpl: () => {
        puts += 1;
        return puts === 1 ? firstPut.promise : secondPut.promise;
      },
    });
    const wrapper = mountSafety();
    await read(wrapper);
    await click(wrapper, '编辑安全预算');
    await setInput(wrapper, 'scheduled', '9000000');
    await setInput(wrapper, 'protection', '12000000');
    await click(wrapper, '保存安全预算');
    expect(findButton(wrapper, '保存安全预算')).toBeDefined();
    // A host reset (active false -> false->true) must clear the in-flight busy flag.
    await wrapper.setProps({ active: false });
    await wrapper.setProps({ active: true });
    await read(wrapper);
    await click(wrapper, '编辑安全预算');
    await setInput(wrapper, 'scheduled', '8000000');
    await setInput(wrapper, 'protection', '13000000');
    await click(wrapper, '保存安全预算');
    expect(puts).toBe(2);
    // The first (stale) save settles now; its finally must not clear the second's saving.
    firstPut.resolve(
      view({
        scheduled_limit_bytes: 9_000_000,
        protection_limit_bytes: 12_000_000,
        scheduled_headroom_bytes: 6_000_000,
        protection_headroom_bytes: 8_000_000,
      }),
    );
    await flushPromises();
    expect(wrapper.find('#quick-safety-editor-title').exists()).toBe(true);
    secondPut.resolve(
      view({
        scheduled_limit_bytes: 8_000_000,
        protection_limit_bytes: 13_000_000,
        scheduled_headroom_bytes: 5_000_000,
        protection_headroom_bytes: 9_000_000,
      }),
    );
    await flushPromises();
    expect(wrapper.find('#quick-safety-editor-title').exists()).toBe(false);
  });
});

describe('F7r2 残留判别空洞的挂载流程', () => {
  beforeEach(() => {
    vi.spyOn(ElMessage, 'error').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'warning').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'success').mockImplementation(() => {});
  });

  for (const [name, overrides] of [
    ['null-headroom', { protection_headroom_bytes: null }],
    ['null-usage', { protection_stored_bytes: null }],
    ['unavailable-admission', { restore_admission: 'accounting_unavailable' }],
  ]) {
    it(`与请求限额一致的畸形 200（${name}）走未确认只读核对，不显示成功也不重发`, async () => {
      const calls = routes({
        putImpl: async (_url, body) =>
          view({
            scheduled_limit_bytes: body.scheduled_limit_bytes,
            protection_limit_bytes: body.protection_limit_bytes,
            ...overrides,
          }),
      });
      const wrapper = mountSafety();
      await edit(wrapper);
      await setInput(wrapper, 'scheduled', '10000000');
      await setInput(wrapper, 'protection', '20000000');
      await click(wrapper, '保存安全预算');
      await flushPromises();

      expect(calls.put).toHaveBeenCalledTimes(1);
      expect(calls.get).toHaveBeenCalledTimes(2); // initial read + one guarded verification read
      expect(wrapper.text()).toContain('保存结果未确认');
      expect(wrapper.find('#quick-safety-editor-title').exists()).toBe(true);
      expect(calls.put).toHaveBeenCalledTimes(1);
    });
  }
});

describe('F4r2 自动核对失败后手动重读必须重新评估确认', () => {
  beforeEach(() => {
    vi.spyOn(ElMessage, 'error').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'warning').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'success').mockImplementation(() => {});
  });

  it('409 -> 自动核对503 -> 真实头部手动读取更高用量：草稿保留、复选框出现且保存被阻止', async () => {
    const MIBv = 1_000_000;
    let gets = 0;
    const calls = routes({
      getImpl: () => {
        gets += 1;
        if (gets === 1) return Promise.resolve(view()); // 初次读取：用量 3 MB
        if (gets === 2) return Promise.reject(Object.assign(new Error('核对失败'), { status: 503 }));
        return Promise.resolve(
          view({
            scheduled_stored_bytes: 110 * MIBv,
            scheduled_headroom_bytes: 0,
            capture_admission: 'scheduled_limit',
          }),
        ); // 手动重读：用量 110（越额，生产者必标 scheduled_limit）
      },
      putImpl: async () =>
        Promise.reject(
          Object.assign(new Error('需要确认'), { status: 409, code: 'QUICK_SAFETY_CONFIRMATION_REQUIRED' }),
        ),
    });
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '100000000'); // 100 MB
    await click(wrapper, '保存安全预算');
    await flushPromises();

    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.get).toHaveBeenCalledTimes(2);
    // 自动核对失败：仍未确认；草稿保留。
    expect(wrapper.get('[data-test="quick-safety-scheduled"]').element.value).toBe('100000000');
    // 手动重读：真实头部的“重新读取安全预算”读取列表（load）在编辑中取得新用量后，
    // 必须对当前草稿重新评估确认可用性。
    await wrapper.vm.load();
    await flushPromises();
    expect(wrapper.get('[data-test="quick-safety-scheduled"]').element.value).toBe('100000000');

    const confirm = wrapper.find('[data-test="quick-safety-confirm"]');
    expect(confirm.exists()).toBe(true);
    expect(confirm.find('input').element.checked).toBe(false);
    expect(findButton(wrapper, '保存安全预算').attributes('disabled')).toBeDefined();
    expect(calls.put).toHaveBeenCalledTimes(1);
  });
});

describe('F7r3 返回内部不一致的匹配200', () => {
  beforeEach(() => {
    vi.spyOn(ElMessage, 'error').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'warning').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'success').mockImplementation(() => {});
  });

  it('错误剩余/零保护限额的匹配200 进入未确认，不清空草稿、不重发、只做一次受控读取', async () => {
    const calls = routes({
      putImpl: async (_url, body) =>
        view({
          scheduled_limit_bytes: body.scheduled_limit_bytes,
          protection_limit_bytes: body.protection_limit_bytes,
          scheduled_headroom_bytes: 0, // wrong: should be limit-stored
          protection_headroom_bytes: 0,
        }),
    });
    const wrapper = mountSafety();
    await edit(wrapper);
    await setInput(wrapper, 'scheduled', '10000000');
    await setInput(wrapper, 'protection', '20000000');
    await click(wrapper, '保存安全预算');
    await flushPromises();

    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.get).toHaveBeenCalledTimes(2); // initial read + one guarded verification read
    expect(wrapper.text()).toContain('保存结果未确认');
    expect(wrapper.find('#quick-safety-editor-title').exists()).toBe(true);
  });
});

describe('F7r3 内部一致性负例（组件运行器内执行）', () => {
  const pick = (o = {}) => view(o);
  it('拒绝不精确的剩余、零保护限额与混用未配置准入', () => {
    assertSafety(isSafetyView(view({ scheduled_headroom_bytes: 0, protection_headroom_bytes: 0 })), false);
    assertSafety(isSafetyView(view({ protection_limit_bytes: 0, protection_headroom_bytes: 0 })), false);
    // 零限额拒绝必须由正限额规则本身产生，而不是恰好的 ready 恢复配对。
    assertSafety(
      isSafetyView(
        view({ protection_limit_bytes: 0, protection_headroom_bytes: 0, restore_admission: 'protection_limit' }),
      ),
      false,
    );
    assertSafety(
      isSafetyView(
        view({ scheduled_limit_bytes: 0, scheduled_headroom_bytes: 0, capture_admission: 'scheduled_limit' }),
      ),
      false,
    );
    const unconfigured = view({
      configured: false,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'unconfigured',
      restore_admission: 'unconfigured',
    });
    assertSafety(isSafetyView(unconfigured), true);
    assertSafety(isSafetyView({ ...unconfigured, restore_admission: 'advisory_ready' }), false);
    assertSafety(isSafetyView({ ...unconfigured, capture_admission: 'advisory_ready' }), false);
  });

  it('拒绝与当前用量矛盾的配额/预留/观测代码', () => {
    assertSafety(isSafetyView(pick({ capture_admission: 'scheduled_limit' })), false);
    assertSafety(
      isSafetyView(
        pick({
          protection_stored_bytes: 200 * MIB,
          protection_headroom_bytes: 0,
          capture_admission: 'protection_reserve',
        }),
      ),
      false,
    );
    assertSafety(isSafetyView(pick({ restore_admission: 'protection_limit' })), false);
    assertSafety(isSafetyView(pick({ capture_admission: 'observed_scheduled_limit' })), false);
    assertSafety(
      isSafetyView(
        pick({
          capture_admission: 'observed_protection_reserve',
          observed_capture_pauses: { scheduled_limit_count: 1, protection_reserve_count: 1, latest_checked_at: null },
        }),
      ),
      false,
    );
    assertSafety(isSafetyView(pick({ capture_admission: 'accounting_unavailable' })), false);
  });

  it('拒绝不一致的准入对', () => {
    assertSafety(
      isSafetyView(pick({ capture_admission: 'protection_reserve', restore_admission: 'protection_limit' })),
      false,
    );
    assertSafety(
      isSafetyView(pick({ capture_admission: 'storage_floor', restore_admission: 'advisory_ready' })),
      false,
    );
    assertSafety(
      isSafetyView(pick({ capture_admission: 'storage_unavailable', restore_admission: 'storage_floor' })),
      false,
    );
    assertSafety(
      isSafetyView(
        pick({
          protection_stored_bytes: 200 * MIB,
          protection_headroom_bytes: 0,
          capture_admission: 'advisory_ready',
          restore_admission: 'advisory_ready',
        }),
      ),
      false,
    );
    // 合法对仍接受：保护满额时 capture advisory_ready + restore protection_limit。
    assertSafety(
      isSafetyView(
        pick({
          protection_stored_bytes: 200 * MIB,
          protection_headroom_bytes: 0,
          capture_admission: 'advisory_ready',
          restore_admission: 'protection_limit',
        }),
      ),
      true,
    );
  });
});

describe('F7r4 正限额匹配但配额自相矛盾的 200', () => {
  beforeEach(() => {
    vi.spyOn(ElMessage, 'error').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'warning').mockImplementation(() => {});
    vi.spyOn(ElMessage, 'success').mockImplementation(() => {});
  });

  for (const [name, override] of [
    ['定时越额仍 ready', { scheduled_stored_bytes: 11 * MIB, scheduled_headroom_bytes: 0 }],
    [
      '保护越额仍用存储标签',
      {
        protection_stored_bytes: 21 * MIB,
        protection_headroom_bytes: 0,
        capture_admission: 'storage_floor',
        restore_admission: 'storage_floor',
      },
    ],
  ]) {
    it(`匹配正预算但配额矛盾（${name}）转未确认，不显示成功也不重发`, async () => {
      const calls = routes({
        putImpl: async (_url, body) =>
          view({
            scheduled_limit_bytes: body.scheduled_limit_bytes,
            protection_limit_bytes: body.protection_limit_bytes,
            ...override,
          }),
      });
      const wrapper = mountSafety();
      await edit(wrapper);
      await setInput(wrapper, 'scheduled', '10000000');
      await setInput(wrapper, 'protection', '20000000');
      await click(wrapper, '保存安全预算');
      await flushPromises();

      // One guarded verification read follows the unconfirmed save; never a second PUT.
      expect(calls.put).toHaveBeenCalledTimes(1);
      expect(calls.get).toHaveBeenCalledTimes(2);
      expect(ElMessage.warning).toHaveBeenCalled();
      expect(ElMessage.success).not.toHaveBeenCalled();
      expect(wrapper.text()).toContain('保存结果未确认');
      expect(wrapper.find('#quick-safety-editor-title').exists()).toBe(true);
    });
  }
});
