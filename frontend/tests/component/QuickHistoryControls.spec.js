import { describe, it, expect, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { effectScope, ref } from 'vue';
import { ElButton, ElMessage, ElMessageBox, ElOption, ElPagination, ElSelect, ElSwitch } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import { useQuickHistoryStatus } from '../../src/composables/useQuickHistoryControls.js';
import QuickHistoryControls from '../../src/components/QuickHistoryControls.vue';
import QuickCleanupPreview from '../../src/components/QuickCleanupPreview.vue';
import DesignBaselinesView from '../../src/components/DesignBaselinesView.vue';

const STATUS_URL = '/api/admin/quick-history/status?limit=20&offset=0';
const POLICY_URL = '/api/admin/quick-history/policy';

function policy(overrides = {}) {
  return {
    age: { enabled: true, days: 7 },
    size: { enabled: false, bytes: null },
    interval_seconds: 300,
    ...overrides,
  };
}

function stats(overrides = {}) {
  return { count: 3, stored_bytes: 1_500_000, expanded_bytes: 4_000_000, past_age_count: 1, ...overrides };
}

function projectStatus(overrides = {}) {
  return {
    project_id: 11,
    project_name: '项目A',
    lifecycle: 'active',
    recorded: true,
    last_capture_seq: 12,
    last_checked_revision: '"crf-design-v1:p11:original:r3"',
    checked_at: '2026-12-04T01:05:00.000000Z',
    last_captured_at: '2026-12-04T01:00:00.000000Z',
    capture_status: 'captured',
    cleanup_status: 'cleanup_complete',
    cleanup_reason: null,
    active_pins: 0,
    origins: {
      scheduled: stats(),
      restore_protection: stats({ count: 1, stored_bytes: 2_000, expanded_bytes: 5_000, past_age_count: 0 }),
    },
    ...overrides,
  };
}

function statusPage(items = [projectStatus()], overrides = {}) {
  return {
    automatic_capture_available: true,
    round: { recorded: true, status: 'completed', checked_at: '2026-12-04T01:05:30.000000Z' },
    policy: policy(),
    items,
    total: items.length,
    limit: 20,
    offset: 0,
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

function routes({ status = statusPage(), serverPolicy = policy() } = {}) {
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
    if (url.startsWith('/api/admin/quick-history/status?')) return status;
    if (url === POLICY_URL) return serverPolicy;
    throw new Error(`unexpected GET ${url}`);
  });
  const put = vi.spyOn(api, 'put').mockImplementation(async (_url, body) => ({ ...body, interval_seconds: 300 }));
  const post = vi.spyOn(api, 'post').mockRejectedValue(new Error('unexpected POST'));
  const del = vi.spyOn(api, 'del').mockRejectedValue(new Error('unexpected DELETE'));
  return { get, put, post, del };
}

function mountCard(props = {}) {
  return mount(QuickHistoryControls, { props: { active: true, ...props } });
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

// 绕过按钮的禁用状态直接调用点击处理函数：验证代码层守卫，而不只是界面禁用。
async function emitClick(wrapper, text) {
  const target = wrapper.findAllComponents(ElButton).find((node) => node.text() === text);
  if (!target) throw new Error(`missing button ${text}`);
  target.vm.$emit('click', new MouseEvent('click'));
  await flushPromises();
}

const policyReads = (calls) => calls.get.mock.calls.filter(([url]) => url === POLICY_URL).length;
const UNCONFIRMED_AFTER_RESET = '未确认是否已保存';

async function expand(wrapper) {
  await click(wrapper, '展开自动快照状态');
}

async function editDays(wrapper, days) {
  await click(wrapper, '编辑策略');
  await wrapper.get('[data-test="quick-age-days"]').setValue(days);
}

async function toggleSize(wrapper, enabled) {
  const target = wrapper.findAllComponents(ElSwitch).find((node) => node.props('ariaLabel') === '按容量清理');
  target.vm.$emit('update:modelValue', enabled);
  await flushPromises();
}

describe('自动快照全局状态卡', () => {
  it('折叠时不发请求、不渲染状态内容，只显示全局展开入口', async () => {
    const calls = routes();
    const wrapper = mountCard();
    await flushPromises();
    expect(calls.get).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain('自动快照状态（全局）');
    expect(wrapper.findAll('button').map((node) => node.text())).toEqual(['展开自动快照状态']);
    expect(wrapper.get('button').attributes('aria-expanded')).toBe('false');
  });

  it('展开后只读取一次状态，展示运行、轮次、策略与逐项目结果', async () => {
    const calls = routes();
    const wrapper = mountCard();
    await expand(wrapper);
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(calls.get).toHaveBeenCalledWith(STATUS_URL);
    expect(wrapper.get('button').attributes('aria-expanded')).toBe('true');
    const text = wrapper.text();
    expect(text).toContain('自动快照任务：在本服务进程中运行');
    expect(text).toContain('最近一轮：已完成 · 2026-12-04T01:05:30.000000Z（UTC）');
    expect(text).toContain('按天数清理：已开启，保留最近 7 天');
    expect(text).toContain('按容量清理：已关闭');
    expect(text).toContain('项目A（#11）');
    expect(text).toContain('最高序号：12');
    expect(text).toContain('核对时间：2026-12-04T01:05:00.000000Z');
    expect(text).toContain('最近生成：2026-12-04T01:00:00.000000Z');
    expect(text).toContain('定时：3 条 · 存储 1,500,000 字节（1.5 MB）');
    expect(text).toContain('恢复前保护：1 条 · 存储 2,000 字节（0.002 MB）');
    expect(wrapper.findAll('.quick-capture').map((node) => node.text())).toEqual(['已生成新快照']);
    expect(wrapper.findAll('.quick-cleanup').map((node) => node.text())).toEqual(['清理完成，规则已满足']);
    expect(calls.put).not.toHaveBeenCalled();
    expect(calls.post).not.toHaveBeenCalled();
    expect(calls.del).not.toHaveBeenCalled();
  });

  it('未记录的轮次与空结果显示无记录，任务未运行时不暗示已采集或清理', async () => {
    const empty = { past_age_count: null };
    routes({
      status: statusPage(
        [
          projectStatus({
            recorded: false,
            last_capture_seq: null,
            checked_at: null,
            last_captured_at: null,
            capture_status: null,
            cleanup_status: null,
            origins: { scheduled: stats(empty), restore_protection: stats({ ...empty, count: 0 }) },
          }),
          projectStatus({
            project_id: 12,
            project_name: '项目B',
            last_capture_seq: 0,
            checked_at: null,
            last_captured_at: null,
            capture_status: null,
            cleanup_status: null,
          }),
        ],
        { automatic_capture_available: false, round: { recorded: false, status: null, checked_at: null } },
      ),
    });
    const wrapper = mountCard();
    await expand(wrapper);
    const text = wrapper.text();
    expect(text).toContain('自动快照任务：未在本服务进程中运行；未运行时不会自动生成或清理快速记录');
    expect(text).toContain('最近一轮：尚无轮次记录');
    expect(text).toContain('超出保留天数：不适用');
    expect(wrapper.findAll('.quick-capture').map((node) => node.text())).toEqual(['尚无记录', '无记录']);
    expect(wrapper.findAll('.quick-cleanup').map((node) => node.text())).toEqual(['无记录', '无记录']);
    expect(text).not.toContain('已完成');
    expect(text).not.toContain('已生成新快照');
    expect(text).not.toContain('清理完成');
  });

  it('未知代码显示为其他并保留原文，不当作成功', async () => {
    routes({
      status: statusPage(
        [
          projectStatus({
            lifecycle: 'future_life',
            capture_status: 'future_code',
            cleanup_status: 'future_cleanup',
            cleanup_reason: 'new_reason',
            active_pins: 2,
          }),
        ],
        { round: { recorded: true, status: 'future_round', checked_at: null } },
      ),
    });
    const wrapper = mountCard();
    await expand(wrapper);
    const text = wrapper.text();
    expect(text).toContain('最近一轮：其他（future_round） · 无时间记录');
    expect(text).toContain('其他（future_life）');
    expect(text).toContain('其他（future_code）');
    expect(text).toContain('其他（future_cleanup）');
    expect(text).toContain('原因：其他（new_reason）');
    expect(text).toContain('2 个进行中的恢复审阅');
  });

  it('超过 20 个项目时按 20 条偏移分页读取', async () => {
    const calls = routes({ status: statusPage([projectStatus()], { total: 25 }) });
    const wrapper = mountCard();
    await expand(wrapper);
    wrapper.findComponent(ElPagination).vm.$emit('current-change', 2);
    await flushPromises();
    expect(calls.get).toHaveBeenLastCalledWith('/api/admin/quick-history/status?limit=20&offset=20');
    expect(wrapper.findComponent(ElPagination).props('currentPage')).toBe(2);
  });

  it('格式不符的状态不发布', async () => {
    routes({ status: { ...statusPage(), items: null } });
    const wrapper = mountCard();
    await expand(wrapper);
    expect(wrapper.text()).toContain('自动快照状态格式不符，未更新显示');
    expect(wrapper.find('.quick-status-table').exists()).toBe(false);
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('格式不符'));
  });

  it('收起后迟到的状态不发布，再次展开时也不会在新读取完成前出现', async () => {
    const calls = routes();
    const wrapper = mountCard();
    const delayed = deferred();
    calls.get.mockReturnValueOnce(delayed.promise);
    await expand(wrapper);
    await click(wrapper, '收起自动快照状态');
    delayed.resolve(statusPage([projectStatus({ project_name: '迟到项目' })]));
    await flushPromises();
    expect(wrapper.text()).not.toContain('迟到项目');
    expect(ElMessage.error).not.toHaveBeenCalled();
    const reread = deferred();
    calls.get.mockReturnValueOnce(reread.promise);
    await expand(wrapper);
    expect(wrapper.text()).not.toContain('迟到项目');
    reread.resolve(statusPage());
    await flushPromises();
    expect(calls.get).toHaveBeenCalledTimes(2);
    expect(wrapper.text()).toContain('项目A');
    expect(wrapper.text()).not.toContain('迟到项目');
  });

  it('离开页面后收起并清空，返回时不自动读取', async () => {
    const calls = routes();
    const wrapper = mountCard();
    await expand(wrapper);
    await wrapper.setProps({ active: false });
    await flushPromises();
    expect(wrapper.text()).not.toContain('项目A');
    await wrapper.setProps({ active: true });
    await flushPromises();
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(wrapper.get('button').text()).toBe('展开自动快照状态');
  });

  const departures = [
    ['页面停用', async (wrapper) => wrapper.setProps({ active: false })],
    ['会话失效', async () => window.dispatchEvent(new CustomEvent('crf:auth-expired'))],
    ['跨标签页退出', async () => window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' }))],
    ['静默会话变化', async () => localStorage.setItem('crf_token', 'quick-status-session-change')],
    ['卸载', async (wrapper) => wrapper.unmount()],
  ];
  it.each(departures)('%s后迟到的状态不发布，再次展开前后都不出现', async (_name, depart) => {
    const calls = routes();
    const wrapper = mountCard();
    const delayed = deferred();
    calls.get.mockReturnValueOnce(delayed.promise);
    await expand(wrapper);
    await depart(wrapper);
    delayed.resolve(statusPage([projectStatus({ project_name: '迟到项目' })]));
    await flushPromises();
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).not.toHaveBeenCalled();
    if (!wrapper.exists()) return;
    expect(wrapper.text()).not.toContain('迟到项目');
    if (!wrapper.props('active')) await wrapper.setProps({ active: true });
    calls.get.mockReturnValueOnce(new Promise(() => {}));
    if (findButton(wrapper, '展开自动快照状态')) await expand(wrapper);
    expect(wrapper.text()).not.toContain('迟到项目');
  });

  it.each([401, 403])('状态读取被 %s 拒绝时清空并通知宿主', async (status) => {
    const calls = routes();
    const wrapper = mountCard();
    await expand(wrapper);
    calls.get.mockRejectedValueOnce(Object.assign(new Error('需要重新认证'), { status }));
    await click(wrapper, '刷新状态');
    expect(wrapper.text()).not.toContain('项目A');
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('需要重新认证'));
  });

  it.each([404, 409, 500, null])('状态读取失败（%s）保留旧状态并提示，不自动重试', async (status) => {
    const calls = routes();
    const wrapper = mountCard();
    await expand(wrapper);
    calls.get.mockRejectedValueOnce(Object.assign(new Error('状态暂不可读'), status ? { status } : {}));
    await click(wrapper, '刷新状态');
    expect(wrapper.text()).toContain('项目A');
    expect(wrapper.text()).toContain('自动快照状态读取失败：状态暂不可读');
    expect(calls.get).toHaveBeenCalledTimes(2);
    expect(wrapper.emitted('access-lost')).toBeUndefined();
  });

  it('无关 storage 键不清空已展开状态', async () => {
    const calls = routes();
    const wrapper = mountCard();
    await expand(wrapper);
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_theme', newValue: 'dark' }));
    await flushPromises();
    expect(wrapper.text()).toContain('项目A');
    expect(calls.get).toHaveBeenCalledTimes(1);
  });

  it('卸载后不再响应认证事件', () => {
    const scope = effectScope();
    const state = scope.run(() => useQuickHistoryStatus(ref(true)));
    scope.stop();
    state.expanded.value = true;
    state.status.value = statusPage();
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' }));
    expect(state.expanded.value).toBe(true);
    expect(state.status.value).not.toBe(null);
  });
});

describe('安全预算卡挂载', () => {
  it('展开状态卡后挂载安全预算卡，但安全预算需在卡内显式读取', async () => {
    const calls = routes();
    const wrapper = mountCard();
    await expand(wrapper);
    expect(wrapper.find('[aria-labelledby="quick-safety-title"]').exists()).toBe(true);
    expect(wrapper.findAll('button').map((node) => node.text())).toContain('读取安全预算');
    // 展开只触发状态读取；安全预算读取由卡内按钮触发。
    expect(calls.get.mock.calls.filter(([url]) => url.includes('/quick-history/safety'))).toEqual([]);
  });
});

describe('自动快照保留策略编辑', () => {
  it('放宽策略直接保存完整请求体，并以服务器响应更新摘要，不写浏览器存储', async () => {
    const calls = routes();
    const confirm = vi.spyOn(ElMessageBox, 'confirm');
    const wrapper = mountCard();
    await expand(wrapper);
    await click(wrapper, '编辑策略');
    expect(wrapper.get('[data-test="quick-age-days"]').element.value).toBe('7');
    expect(wrapper.get('[data-test="quick-size-bytes"]').element.value).toBe('');
    expect(wrapper.text()).toContain('检查间隔固定为 300 秒');
    expect(wrapper.text()).toContain('以最后一次保存为准');
    await wrapper.get('[data-test="quick-age-days"]').setValue('30');
    await click(wrapper, '保存策略');
    expect(confirm).not.toHaveBeenCalled();
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.put).toHaveBeenCalledWith(POLICY_URL, {
      age: { enabled: true, days: 30 },
      size: { enabled: false, bytes: null },
    });
    expect(ElMessage.success).toHaveBeenCalledWith(expect.stringContaining('从下一轮开始应用'));
    expect(wrapper.find('.quick-policy-summary').text()).toContain('按天数清理：已开启，保留最近 30 天');
    expect(wrapper.find('[data-test="quick-age-days"]').exists()).toBe(false);
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it('收紧策略需要二次确认，取消时不发送并保留输入', async () => {
    const calls = routes();
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '3');
    await click(wrapper, '保存策略');
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(confirm.mock.calls[0][0]).toContain('新策略比当前显示的策略更严格');
    expect(confirm.mock.calls[0][0]).toContain('无法找回');
    expect(confirm.mock.calls[0][0]).toContain('可能删除更多定时快照');
    expect(calls.put).not.toHaveBeenCalled();
    expect(wrapper.get('[data-test="quick-age-days"]').element.value).toBe('3');
  });

  it('确认收紧后只发送一次保存，容量以精确字节提交并显示十进制 MB', async () => {
    const calls = routes();
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '3');
    await toggleSize(wrapper, true);
    await wrapper.get('[data-test="quick-size-bytes"]').setValue('500000000');
    expect(wrapper.text()).toContain('500 MB（十进制，1 MB = 1,000,000 字节）');
    await click(wrapper, '保存策略');
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.put).toHaveBeenCalledWith(POLICY_URL, {
      age: { enabled: true, days: 3 },
      size: { enabled: true, bytes: 500000000 },
    });
    expect(wrapper.find('.quick-policy-summary').text()).toContain(
      '按容量清理：已开启，每个项目的定时快照存储上限 500,000,000 字节（500 MB）',
    );
  });

  it('确认框返回前离开页面：不发送，并提示策略未保存', async () => {
    const calls = routes();
    const pending = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(pending.promise);
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '3');
    await click(wrapper, '保存策略');
    await wrapper.setProps({ active: false });
    pending.resolve('confirm');
    await flushPromises();
    expect(calls.put).not.toHaveBeenCalled();
    expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringContaining('保存请求未发送'));
  });

  it('确认框返回前卸载：不发送也不提示', async () => {
    const calls = routes();
    const pending = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(pending.promise);
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '3');
    await click(wrapper, '保存策略');
    wrapper.unmount();
    pending.resolve('confirm');
    await flushPromises();
    expect(calls.put).not.toHaveBeenCalled();
    expect(ElMessage.warning).not.toHaveBeenCalled();
  });

  it('开启容量规则必须填写合法字节数，非法输入不能保存', async () => {
    const calls = routes();
    const wrapper = mountCard();
    await expand(wrapper);
    await click(wrapper, '编辑策略');
    await toggleSize(wrapper, true);
    expect(wrapper.text()).toContain('开启按容量清理时必须填写存储上限');
    expect(findButton(wrapper, '保存策略').attributes('disabled')).toBeDefined();
    await wrapper.get('[data-test="quick-size-bytes"]').setValue('1.5');
    expect(wrapper.text()).toContain('存储上限必须是 1 到 9,007,199,254,740,991');
    await wrapper.get('[data-test="quick-age-days"]').setValue('0');
    expect(wrapper.text()).toContain('保留天数必须是 1 到 9,007,199,254,740,991');
    expect(findButton(wrapper, '保存策略').attributes('disabled')).toBeDefined();
    expect(calls.put).not.toHaveBeenCalled();
  });

  it('422 拒绝时保留输入并显示服务器说明，不读取策略也不重发', async () => {
    const calls = routes();
    calls.put.mockRejectedValueOnce(Object.assign(new Error('快速历史策略必须完整指定每项规则'), { status: 422 }));
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(wrapper.get('[data-test="quick-age-days"]').element.value).toBe('30');
    expect(wrapper.text()).toContain('策略未保存：快速历史策略必须完整指定每项规则');
    expect(wrapper.find('.quick-policy-summary').text()).toContain('保留最近 7 天');
  });

  it.each([
    [
      '服务器写入失败',
      Object.assign(new Error('策略保存失败，请重新读取策略并核查，不要自动重试'), {
        status: 500,
        code: 'QUICK_POLICY_SAVE_FAILED',
      }),
    ],
    ['网关错误', Object.assign(new Error('Bad Gateway'), { status: 502 })],
    ['连接中断', new TypeError('Failed to fetch')],
  ])('%s时结果未确认：保留输入，只读取一次服务器策略，不重发', async (_name, failure) => {
    const calls = routes({ serverPolicy: policy({ age: { enabled: true, days: 30 } }) });
    calls.put.mockRejectedValueOnce(failure);
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.get).toHaveBeenCalledTimes(2);
    expect(calls.get).toHaveBeenLastCalledWith(POLICY_URL);
    expect(wrapper.text()).toContain('保存结果未确认');
    expect(wrapper.text()).toContain('此前的保存结果未确认：服务器没有给出可确认的结果');
    expect(wrapper.find('.quick-server-policy').text()).toContain('服务器当前读取到的策略');
    expect(wrapper.find('.quick-server-policy').text()).toContain('保留最近 30 天');
    expect(wrapper.get('[data-test="quick-age-days"]').element.value).toBe('30');
    expect(wrapper.find('.quick-policy-summary').text()).toContain('保留最近 7 天');
    expect(ElMessage.success).not.toHaveBeenCalled();
  });

  it('200 响应与请求不一致时按结果未确认处理', async () => {
    const calls = routes();
    calls.put.mockResolvedValueOnce(policy({ age: { enabled: true, days: 99 } }));
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    expect(wrapper.text()).toContain('保存结果未确认');
    expect(calls.get).toHaveBeenLastCalledWith(POLICY_URL);
    expect(wrapper.find('.quick-policy-summary').text()).toContain('保留最近 7 天');
    expect(ElMessage.success).not.toHaveBeenCalled();
  });

  it('读取服务器策略失败时提示，只能手动重新读取，仍不重发保存', async () => {
    const calls = routes({ serverPolicy: policy({ age: { enabled: true, days: 30 } }) });
    calls.put.mockRejectedValueOnce(Object.assign(new Error('网关超时'), { status: 504 }));
    const policyRead = calls.get.getMockImplementation();
    calls.get.mockImplementation(async (url) => {
      if (url === POLICY_URL && calls.get.mock.calls.filter(([item]) => item === POLICY_URL).length === 1)
        throw Object.assign(new Error('策略暂不可读'), { status: 500 });
      return policyRead(url);
    });
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    expect(wrapper.text()).toContain('未能读取服务器当前策略：策略暂不可读');
    await click(wrapper, '重新读取服务器策略');
    expect(wrapper.find('.quick-server-policy').text()).toContain('保留最近 30 天');
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(calls.get.mock.calls.filter(([url]) => url === POLICY_URL)).toHaveLength(2);
  });

  it('保存进行中重复点击只发送一次（第二次点击在按钮禁用前到达）', async () => {
    const calls = routes();
    const pending = deferred();
    calls.put.mockReturnValueOnce(pending.promise);
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    const save = findButton(wrapper, '保存策略');
    save.element.click();
    expect(save.attributes('disabled')).toBeUndefined();
    save.element.click();
    await flushPromises();
    expect(calls.put).toHaveBeenCalledTimes(1);
    pending.resolve(policy({ age: { enabled: true, days: 30 } }));
    await flushPromises();
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(ElMessage.success).toHaveBeenCalledTimes(1);
  });

  it('保存返回前收起卡片：结果不发布、不读取，只提示本页未确认', async () => {
    const calls = routes();
    const pending = deferred();
    calls.put.mockReturnValueOnce(pending.promise);
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    await click(wrapper, '收起自动快照状态');
    pending.reject(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    await flushPromises();
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(ElMessage.success).not.toHaveBeenCalled();
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringContaining(UNCONFIRMED_AFTER_RESET));
    expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringContaining('刷新状态'));
    expect(wrapper.text()).not.toContain('保存结果未确认');
    await expand(wrapper);
    expect(wrapper.text()).not.toContain('此摘要可能早于该保存');
    expect(findButton(wrapper, '编辑策略').attributes('disabled')).toBeUndefined();
  });

  const saveDepartures = [
    ['页面停用', async (wrapper) => wrapper.setProps({ active: false }), true],
    ['会话失效', async () => window.dispatchEvent(new CustomEvent('crf:auth-expired')), true],
    ['其他标签页更换令牌', async () => window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' })), true],
    ['静默会话变化', async () => localStorage.setItem('crf_token', 'quick-policy-session-change'), true],
    ['卸载', async (wrapper) => wrapper.unmount(), false],
  ];
  it.each(saveDepartures)('保存返回前%s：不发布成功结果，仍挂载时提示本页未确认', async (_name, depart, notice) => {
    const calls = routes();
    const pending = deferred();
    calls.put.mockReturnValueOnce(pending.promise);
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    await depart(wrapper);
    pending.resolve(policy({ age: { enabled: true, days: 30 } }));
    await flushPromises();
    expect(ElMessage.success).not.toHaveBeenCalled();
    expect(calls.get).toHaveBeenCalledTimes(1);
    if (notice) expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringContaining(UNCONFIRMED_AFTER_RESET));
    else expect(ElMessage.warning).not.toHaveBeenCalled();
  });

  it('收起时保存仍在进行：重新展开并打开编辑后，第一次保存结束前不能再次保存', async () => {
    const calls = routes();
    const pending = deferred();
    calls.put.mockReturnValueOnce(pending.promise);
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    await click(wrapper, '收起自动快照状态');
    await expand(wrapper);
    await click(wrapper, '编辑策略');
    expect(findButton(wrapper, '保存策略').attributes('disabled')).toBeDefined();
    await emitClick(wrapper, '保存策略');
    expect(calls.put).toHaveBeenCalledTimes(1);
    pending.resolve(policy({ age: { enabled: true, days: 30 } }));
    await flushPromises();
    const stale = wrapper.find('.quick-policy-summary').text();
    expect(stale).toContain('保留最近 7 天');
    expect(stale).toContain('此摘要可能早于该保存');
    expect(findButton(wrapper, '保存策略').attributes('disabled')).toBeDefined();
    await emitClick(wrapper, '保存策略');
    expect(calls.put).toHaveBeenCalledTimes(1);
    calls.get.mockResolvedValueOnce(
      statusPage([projectStatus()], { policy: policy({ age: { enabled: true, days: 30 } }) }),
    );
    await click(wrapper, '刷新状态');
    expect(wrapper.find('.quick-policy-summary').text()).toContain('保留最近 30 天');
    expect(wrapper.text()).not.toContain('此摘要可能早于该保存');
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    await click(wrapper, '保存策略');
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(calls.put).toHaveBeenCalledTimes(1);
  });

  it('旧保存在重新展开的卡片上返回：迟到前发出的读取也不解除待核对，刷新后才能编辑', async () => {
    const calls = routes();
    const pending = deferred();
    calls.put.mockReturnValueOnce(pending.promise);
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' }));
    await flushPromises();
    const reading = deferred();
    calls.get.mockReturnValueOnce(reading.promise);
    await expand(wrapper);
    pending.resolve(policy({ age: { enabled: true, days: 30 } }));
    await flushPromises();
    expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringContaining('刷新状态'));
    reading.resolve(statusPage());
    await flushPromises();
    const summary = wrapper.find('.quick-policy-summary').text();
    expect(summary).toContain('此摘要可能早于该保存');
    expect(summary).toContain('此前的保存结果未在本页确认');
    expect(summary).toContain('刷新成功前不能编辑或保存策略');
    expect(findButton(wrapper, '编辑策略').attributes('disabled')).toBeDefined();
    await emitClick(wrapper, '编辑策略');
    expect(wrapper.find('[data-test="quick-age-days"]').exists()).toBe(false);
    await click(wrapper, '刷新状态');
    expect(wrapper.text()).not.toContain('此摘要可能早于该保存');
    await click(wrapper, '编辑策略');
    expect(wrapper.find('[data-test="quick-age-days"]').exists()).toBe(true);
  });

  it('状态读取进行中不能保存策略', async () => {
    const calls = routes();
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    const reading = deferred();
    calls.get.mockReturnValueOnce(reading.promise);
    await click(wrapper, '刷新状态');
    expect(findButton(wrapper, '保存策略').attributes('disabled')).toBeDefined();
    await emitClick(wrapper, '保存策略');
    expect(calls.put).not.toHaveBeenCalled();
    reading.resolve(statusPage());
    await flushPromises();
    expect(findButton(wrapper, '保存策略').attributes('disabled')).toBeUndefined();
  });

  it('保存进行中不能刷新或翻页；保存成功后，此前发出的旧状态读取不会覆盖已确认的策略', async () => {
    const calls = routes({ status: statusPage([projectStatus()], { total: 45 }) });
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    const saving = deferred();
    calls.put.mockReturnValueOnce(saving.promise);
    await click(wrapper, '保存策略');
    expect(findButton(wrapper, '刷新状态').attributes('disabled')).toBeDefined();
    expect(wrapper.findComponent(ElPagination).props('disabled')).toBe(true);
    const stale = deferred();
    calls.get.mockReturnValueOnce(stale.promise);
    wrapper.findComponent(ElPagination).vm.$emit('current-change', 2);
    await flushPromises();
    saving.resolve(policy({ age: { enabled: true, days: 30 } }));
    await flushPromises();
    expect(wrapper.find('.quick-policy-summary').text()).toContain('保留最近 30 天');
    stale.resolve(statusPage([projectStatus({ project_name: '旧状态' })], { total: 45 }));
    await flushPromises();
    expect(wrapper.find('.quick-policy-summary').text()).toContain('保留最近 30 天');
    expect(wrapper.text()).not.toContain('旧状态');
    expect(findButton(wrapper, '刷新状态').attributes('disabled')).toBeUndefined();
  });

  it('保存进行中不能手动重新读取服务器策略', async () => {
    const calls = routes();
    calls.put.mockRejectedValueOnce(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    expect(findButton(wrapper, '重新读取服务器策略').attributes('disabled')).toBeUndefined();
    const second = deferred();
    calls.put.mockReturnValueOnce(second.promise);
    await click(wrapper, '保存策略');
    expect(findButton(wrapper, '重新读取服务器策略').attributes('disabled')).toBeDefined();
    second.resolve(policy({ age: { enabled: true, days: 30 } }));
    await flushPromises();
    expect(calls.put).toHaveBeenCalledTimes(2);
    expect(wrapper.find('.quick-policy-summary').text()).toContain('保留最近 30 天');
  });

  it('再次保存结果未确认时，在保存结束后重新读取，不沿用保存前的读数', async () => {
    const calls = routes({ serverPolicy: policy({ age: { enabled: true, days: 30 } }) });
    calls.put.mockRejectedValueOnce(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    expect(policyReads(calls)).toBe(1);
    const second = deferred();
    calls.put.mockReturnValueOnce(second.promise);
    await click(wrapper, '保存策略');
    const beforeSettle = deferred();
    calls.get.mockReturnValueOnce(beforeSettle.promise);
    calls.get.mockResolvedValueOnce(policy({ age: { enabled: true, days: 45 } }));
    await emitClick(wrapper, '重新读取服务器策略');
    second.reject(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    await flushPromises();
    expect(calls.put).toHaveBeenCalledTimes(2);
    expect(policyReads(calls)).toBe(3);
    beforeSettle.resolve(policy({ age: { enabled: true, days: 12 } }));
    await flushPromises();
    const server = wrapper.find('.quick-server-policy').text();
    expect(server).toContain('保留最近 45 天');
    expect(server).not.toContain('保留最近 12 天');
  });

  it('结果未确认后再次保存：以保存结束后读取的服务器策略为收紧基准', async () => {
    const calls = routes({ serverPolicy: policy({ age: { enabled: true, days: 30 } }) });
    calls.put.mockRejectedValueOnce(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    await wrapper.get('[data-test="quick-age-days"]').setValue('10');
    await click(wrapper, '保存策略');
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(confirm.mock.calls[0][0]).toContain('新策略比页面上已读取到的策略更严格');
    expect(calls.put).toHaveBeenCalledTimes(1);
  });

  it('结果未确认后刷新状态读到更新的策略：再次保存也按刷新后的摘要判断收紧', async () => {
    const calls = routes();
    calls.put.mockRejectedValueOnce(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    expect(wrapper.find('.quick-server-policy').text()).toContain('保留最近 7 天');
    calls.get.mockResolvedValueOnce(
      statusPage([projectStatus()], { policy: policy({ age: { enabled: true, days: 30 } }) }),
    );
    await click(wrapper, '刷新状态');
    await wrapper.get('[data-test="quick-age-days"]').setValue('10');
    await click(wrapper, '保存策略');
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(confirm.mock.calls[0][0]).toContain('新策略比页面上已读取到的策略更严格');
    expect(calls.put).toHaveBeenCalledTimes(1);
  });

  it('手动重新读取服务器策略进行中不能保存', async () => {
    const calls = routes();
    calls.put.mockRejectedValueOnce(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    const reading = deferred();
    calls.get.mockReturnValueOnce(reading.promise);
    await click(wrapper, '重新读取服务器策略');
    expect(findButton(wrapper, '保存策略').attributes('disabled')).toBeDefined();
    await emitClick(wrapper, '保存策略');
    expect(calls.put).toHaveBeenCalledTimes(1);
    reading.resolve(policy({ age: { enabled: true, days: 30 } }));
    await flushPromises();
    expect(findButton(wrapper, '保存策略').attributes('disabled')).toBeUndefined();
  });

  it('结果未确认后再次保存被明确拒绝：提示策略未保存，摘要仍按此前未确认的保存标记', async () => {
    const calls = routes({ serverPolicy: policy({ age: { enabled: true, days: 30 } }) });
    calls.put.mockRejectedValueOnce(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    calls.put.mockRejectedValueOnce(Object.assign(new Error('快速历史策略必须完整指定每项规则'), { status: 422 }));
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    await click(wrapper, '保存策略');
    expect(calls.put).toHaveBeenCalledTimes(2);
    expect(wrapper.text()).toContain('策略未保存：快速历史策略必须完整指定每项规则');
    const summary = wrapper.find('.quick-policy-summary').text();
    expect(summary).toContain('此前的保存结果未确认');
    expect(summary).toContain('此摘要可能早于该保存');
  });

  it('结果未确认且读不到服务器策略：再次保存一律先确认', async () => {
    const calls = routes();
    calls.put.mockRejectedValueOnce(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    const statusRead = calls.get.getMockImplementation();
    calls.get.mockImplementation(async (url) => {
      if (url === POLICY_URL) throw Object.assign(new Error('策略暂不可读'), { status: 500 });
      return statusRead(url);
    });
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    expect(wrapper.text()).toContain('未能读取服务器当前策略');
    await click(wrapper, '保存策略');
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(confirm.mock.calls[0][0]).toContain('未能确认服务器当前策略');
    expect(calls.put).toHaveBeenCalledTimes(1);
  });

  it('结果未确认时摘要标记待核对；取消编辑后须刷新状态才能再编辑', async () => {
    const calls = routes({ serverPolicy: policy({ age: { enabled: true, days: 30 } }) });
    calls.put.mockRejectedValueOnce(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    expect(wrapper.find('.quick-policy-summary').text()).toContain('此摘要可能早于该保存');
    await click(wrapper, '取消编辑');
    expect(wrapper.find('.quick-policy-summary').text()).toContain('此摘要可能早于该保存');
    expect(findButton(wrapper, '编辑策略').attributes('disabled')).toBeDefined();
    await emitClick(wrapper, '编辑策略');
    expect(wrapper.find('[data-test="quick-age-days"]').exists()).toBe(false);
    calls.get.mockResolvedValueOnce(
      statusPage([projectStatus()], { policy: policy({ age: { enabled: true, days: 30 } }) }),
    );
    await click(wrapper, '刷新状态');
    expect(wrapper.text()).not.toContain('此摘要可能早于该保存');
    await click(wrapper, '编辑策略');
    expect(wrapper.get('[data-test="quick-age-days"]').element.value).toBe('30');
  });

  it('结果未确认后刷新状态成功即解除标记，之后取消编辑不再标记', async () => {
    const calls = routes({ serverPolicy: policy({ age: { enabled: true, days: 30 } }) });
    calls.put.mockRejectedValueOnce(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    calls.get.mockResolvedValueOnce(
      statusPage([projectStatus()], { policy: policy({ age: { enabled: true, days: 30 } }) }),
    );
    await click(wrapper, '刷新状态');
    expect(wrapper.find('.quick-policy-summary').text()).toContain('保留最近 30 天');
    expect(wrapper.text()).not.toContain('此摘要可能早于该保存');
    await click(wrapper, '取消编辑');
    expect(wrapper.text()).not.toContain('此摘要可能早于该保存');
    expect(findButton(wrapper, '编辑策略').attributes('disabled')).toBeUndefined();
  });

  it('结果未确认后再次保存成功：摘要更新为已确认的策略并解除标记', async () => {
    const calls = routes({ serverPolicy: policy({ age: { enabled: true, days: 30 } }) });
    calls.put.mockRejectedValueOnce(Object.assign(new Error('Bad Gateway'), { status: 502 }));
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    await click(wrapper, '保存策略');
    expect(calls.put).toHaveBeenCalledTimes(2);
    expect(wrapper.find('.quick-policy-summary').text()).toContain('保留最近 30 天');
    expect(wrapper.text()).not.toContain('此摘要可能早于该保存');
    expect(findButton(wrapper, '编辑策略').attributes('disabled')).toBeUndefined();
  });

  it('保存返回前收起并重新展开、服务器明确拒绝：只提示策略未保存，不标记摘要', async () => {
    const calls = routes();
    const pending = deferred();
    calls.put.mockReturnValueOnce(pending.promise);
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    await click(wrapper, '收起自动快照状态');
    await expand(wrapper);
    pending.reject(Object.assign(new Error('快速历史策略必须完整指定每项规则'), { status: 422 }));
    await flushPromises();
    expect(ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(ElMessage.warning).toHaveBeenCalledWith(
      expect.stringContaining('策略未保存：快速历史策略必须完整指定每项规则'),
    );
    expect(ElMessage.warning).not.toHaveBeenCalledWith(expect.stringContaining(UNCONFIRMED_AFTER_RESET));
    expect(wrapper.text()).not.toContain('此摘要可能早于该保存');
    expect(findButton(wrapper, '编辑策略').attributes('disabled')).toBeUndefined();
  });

  it('保存返回前卸载、服务器明确拒绝：不提示', async () => {
    const calls = routes();
    const pending = deferred();
    calls.put.mockReturnValueOnce(pending.promise);
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    wrapper.unmount();
    pending.reject(Object.assign(new Error('快速历史策略必须完整指定每项规则'), { status: 422 }));
    await flushPromises();
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(ElMessage.warning).not.toHaveBeenCalled();
  });

  it.each([401, 403])('保存被 %s 拒绝时清空并通知宿主', async (status) => {
    const calls = routes();
    calls.put.mockRejectedValueOnce(Object.assign(new Error('需要重新认证'), { status }));
    const wrapper = mountCard();
    await expand(wrapper);
    await editDays(wrapper, '30');
    await click(wrapper, '保存策略');
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(wrapper.find('[data-test="quick-age-days"]').exists()).toBe(false);
    expect(wrapper.text()).not.toContain('项目A');
    expect(calls.get).toHaveBeenCalledTimes(1);
  });
});

describe('备份与留档宿主中的自动快照入口', () => {
  function hostRoutes() {
    const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url.startsWith('/api/admin/design-baseline-projects'))
        return {
          items: [
            { id: 11, name: '项目A', owner_username: '用户A' },
            { id: 12, name: '项目B', owner_username: '用户B' },
          ],
          total: 2,
        };
      if (url.includes('/design-history?'))
        return { items: [], total: 0, formal_total: 0, quick_total: 0, limit: 20, offset: 0 };
      if (url.startsWith('/api/admin/quick-history/status?')) return statusPage();
      throw new Error(`unexpected GET ${url}`);
    });
    vi.spyOn(api, 'post').mockRejectedValue(new Error('unexpected POST'));
    vi.spyOn(api, 'put').mockRejectedValue(new Error('unexpected PUT'));
    vi.spyOn(api, 'del').mockRejectedValue(new Error('unexpected DELETE'));
    return { get };
  }

  async function selected(wrapper, id = 11) {
    const select = wrapper
      .findAllComponents(ElSelect)
      .find((item) => item.attributes('data-test') === 'archive-project');
    select.vm.$emit('update:modelValue', id);
    await flushPromises();
  }

  function projectSelect(wrapper) {
    return wrapper.findAllComponents(ElSelect).find((item) => item.attributes('data-test') === 'archive-project');
  }

  it('如实说明快速记录来自后台自动任务，选择项目不额外读取状态或清理预估', async () => {
    const calls = hostRoutes();
    const wrapper = mount(DesignBaselinesView);
    await flushPromises();
    await selected(wrapper);
    const text = wrapper.text();
    expect(text).toContain('快速记录由服务器后台的自动快照任务生成');
    expect(text).toContain('本页可查看快速记录、逐条永久删除，或预览后经二次确认恢复到某条快速记录');
    expect(text).not.toContain('只读查看');
    expect(text).not.toContain('暂不提供恢复');
    expect(text).not.toContain('当前不会自动生成快速记录');
    expect(wrapper.findComponent(QuickHistoryControls).props('active')).toBe(true);
    expect(wrapper.findComponent(QuickCleanupPreview).props('projectId')).toBe(11);
    expect(calls.get.mock.calls.some(([url]) => url.includes('quick-history'))).toBe(false);
  });

  it('未选择项目时不显示清理预估', async () => {
    hostRoutes();
    const wrapper = mount(DesignBaselinesView);
    await flushPromises();
    expect(wrapper.findComponent(QuickCleanupPreview).exists()).toBe(false);
  });

  it.each([401, 403])('全局状态被 %s 拒绝时宿主清空项目选择和项目列表', async (status) => {
    const calls = hostRoutes();
    const wrapper = mount(DesignBaselinesView);
    await flushPromises();
    await selected(wrapper);
    expect(projectSelect(wrapper).findAllComponents(ElOption)).toHaveLength(2);
    calls.get.mockRejectedValueOnce(Object.assign(new Error('需要重新认证'), { status }));
    await click(wrapper, '展开自动快照状态');
    expect(projectSelect(wrapper).props('modelValue')).toBe(null);
    expect(projectSelect(wrapper).findAllComponents(ElOption)).toHaveLength(0);
    expect(wrapper.findComponent(QuickCleanupPreview).exists()).toBe(false);
  });

  it.each([401, 403])('清理预估被 %s 拒绝时宿主清空项目选择和项目列表', async (status) => {
    const calls = hostRoutes();
    const wrapper = mount(DesignBaselinesView);
    await flushPromises();
    await selected(wrapper);
    expect(projectSelect(wrapper).findAllComponents(ElOption)).toHaveLength(2);
    calls.get.mockRejectedValueOnce(Object.assign(new Error('需要重新认证'), { status }));
    await click(wrapper, '读取清理预估');
    expect(projectSelect(wrapper).props('modelValue')).toBe(null);
    expect(projectSelect(wrapper).findAllComponents(ElOption)).toHaveLength(0);
    expect(wrapper.findComponent(QuickCleanupPreview).exists()).toBe(false);
  });
});

describe('F9 项目行暂停与真实清理结果独立呈现', () => {
  const expandStatus = async (item) => {
    routes({ status: statusPage([item]) });
    const wrapper = mountCard();
    await expand(wrapper);
    return wrapper;
  };

  it('配额暂停且清理成功：采集列显示已知暂停并保留实际清理结果', async () => {
    const wrapper = await expandStatus(
      projectStatus({
        capture_status: null,
        cleanup_status: 'cleanup_complete',
        cleanup_reason: 'safety_scheduled_limit',
      }),
    );
    const capture = wrapper.find('.quick-capture').text();
    expect(capture).toMatch(/定时快照预算已用尽/);
    expect(capture).not.toBe('无记录');
    expect(capture).not.toContain('其他（');
    const cleanup = wrapper.find('.quick-cleanup').text();
    expect(cleanup).toContain('清理完成');
  });

  it('策略关闭时的预算暂停仍显示暂停，不显示“尚无记录”', async () => {
    const wrapper = await expandStatus(
      projectStatus({
        capture_status: null,
        cleanup_status: null,
        cleanup_reason: 'safety_protection_reserve',
      }),
    );
    const capture = wrapper.find('.quick-capture').text();
    expect(capture).toMatch(/保护预算保留空间/);
    expect(capture).not.toBe('尚无记录');
  });

  it('锚点不可用/清理出错后缀显示具体原因，未知原因保留其他', async () => {
    const anchor = await expandStatus(
      projectStatus({
        capture_status: null,
        cleanup_status: 'cleanup_suspended',
        cleanup_reason: 'safety_scheduled_limit_latest_unusable',
      }),
    );
    expect(anchor.find('.quick-capture').text()).toMatch(/最新定时快照不可用/);
    expect(anchor.find('.quick-capture').text()).not.toContain('其他（');

    const fault = await expandStatus(
      projectStatus({
        capture_status: null,
        cleanup_status: 'cleanup_suspended',
        cleanup_reason: 'safety_protection_reserve_cleanup_failed',
      }),
    );
    expect(fault.find('.quick-capture').text()).toMatch(/自动清理出错/);

    const unknown = await expandStatus(
      projectStatus({ capture_status: null, cleanup_status: 'cleanup_suspended', cleanup_reason: 'mystery_reason' }),
    );
    expect(unknown.find('.quick-capture').text()).toContain('其他（mystery_reason）');
  });

  it('真实失败状态优先级高于原因，不被当作暂停成功', async () => {
    const wrapper = await expandStatus(
      projectStatus({
        capture_status: 'failed_internal',
        cleanup_status: 'cleanup_suspended',
        cleanup_reason: 'safety_scheduled_limit',
      }),
    );
    expect(wrapper.find('.quick-capture').text()).toBe('内部错误，未生成');
  });
});

describe('F9r2 实际清理原因单元格', () => {
  const expandWith = async (cleanup_status, cleanup_reason, capture_status = null) => {
    routes({
      status: statusPage([projectStatus({ capture_status, cleanup_status, cleanup_reason })]),
    });
    const wrapper = mountCard();
    await expand(wrapper);
    return wrapper;
  };

  for (const reason of [
    'safety_scheduled_limit',
    'safety_scheduled_limit_latest_unusable',
    'safety_scheduled_limit_cleanup_failed',
    'safety_protection_reserve',
    'safety_protection_reserve_latest_unusable',
    'safety_protection_reserve_cleanup_failed',
  ]) {
    it(`清理原因单元格解释已知原因 ${reason}，不显示其他`, async () => {
      const wrapper = await expandWith('cleanup_suspended', reason);
      const cause = wrapper.find('.quick-cleanup').element.parentElement.textContent;
      expect(cause).toMatch(/原因：.*预算/);
      expect(cause).not.toContain('其他（');
    });
  }

  it('真实 failed_internal 行的清理原因仍解释清理失败，不被当作暂停成功', async () => {
    const wrapper = await expandWith('cleanup_suspended', 'safety_scheduled_limit_cleanup_failed', 'failed_internal');
    expect(wrapper.find('.quick-capture').text()).toBe('内部错误，未生成');
    expect(wrapper.find('.quick-cleanup').element.parentElement.textContent).toContain('预算');
  });

  it('策略关闭时已知预算原因不暗示真的删除了记录', async () => {
    const wrapper = await expandWith('limits_unmet', 'safety_protection_reserve');
    const cause = wrapper.find('.quick-cleanup').element.parentElement.textContent;
    expect(cause).toMatch(/预算/);
    // The base reason must not claim a specific deletion actually happened.
    expect(cause).toMatch(/按现有策略/);
    expect(cause).not.toContain('已删除');
  });
});
