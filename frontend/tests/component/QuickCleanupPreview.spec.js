import { describe, it, expect, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { effectScope, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import { useQuickCleanupPreview } from '../../src/composables/useQuickHistoryControls.js';
import QuickCleanupPreview from '../../src/components/QuickCleanupPreview.vue';

const PREVIEW_URL = '/api/admin/projects/11/quick-history/cleanup-preview';

function stats(overrides = {}) {
  return { count: 3, stored_bytes: 1_500_000, expanded_bytes: 4_000_000, past_age_count: 1, ...overrides };
}

function cleanupPreview(overrides = {}) {
  return {
    project_id: 11,
    evaluated_at: '2026-12-04T02:00:00.000000Z',
    lifecycle: 'active',
    policy: { age: { enabled: true, days: 7 }, size: { enabled: false, bytes: null }, interval_seconds: 300 },
    automatic_cleanup_available: true,
    origins: {
      scheduled: stats(),
      restore_protection: stats({ count: 1, stored_bytes: 2_000, expanded_bytes: 5_000, past_age_count: 0 }),
    },
    latest_scheduled: { id: 'c'.repeat(32), capture_seq: 12, verification: 'valid' },
    exclusion_reason: null,
    projected_cleanup_status: 'cleanup_partial',
    projected_cleanup_reason: null,
    limits_unmet: { age: true, size: null },
    scheduled_bytes_after_plan: 1_000_000,
    scheduled_bytes_after_batch: 1_200_000,
    full_plan: { count: 4, stored_bytes: 500_000 },
    next_batch: { count: 2, stored_bytes: 300_000, first_capture_seq: 3, last_capture_seq: 5, partial: true },
    ...overrides,
  };
}

function excluded(overrides = {}) {
  return cleanupPreview({
    latest_scheduled: null,
    projected_cleanup_status: null,
    limits_unmet: { age: null, size: null },
    full_plan: { count: 0, stored_bytes: 0 },
    next_batch: { count: 0, stored_bytes: 0, first_capture_seq: null, last_capture_seq: null, partial: false },
    ...overrides,
  });
}

function deferred() {
  let resolve;
  const promise = new Promise((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function routes(preview = cleanupPreview()) {
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
    if (url.endsWith('/quick-history/cleanup-preview')) {
      const project = Number(url.match(/projects\/(\d+)/)[1]);
      return { ...preview, project_id: project };
    }
    throw new Error(`unexpected GET ${url}`);
  });
  const put = vi.spyOn(api, 'put').mockRejectedValue(new Error('unexpected PUT'));
  const post = vi.spyOn(api, 'post').mockRejectedValue(new Error('unexpected POST'));
  const del = vi.spyOn(api, 'del').mockRejectedValue(new Error('unexpected DELETE'));
  return { get, put, post, del };
}

function mountPreview(props = {}) {
  return mount(QuickCleanupPreview, { props: { active: true, projectId: 11, ...props } });
}

async function click(wrapper, text) {
  const target = wrapper.findAll('button').find((node) => node.text() === text);
  if (!target) throw new Error(`missing button ${text}`);
  await target.trigger('click');
  await flushPromises();
}

describe('当前项目的快速记录清理预估', () => {
  it('未点击时不读取，并说明预估不会删除记录', async () => {
    const calls = routes();
    const wrapper = mountPreview();
    await flushPromises();
    expect(calls.get).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain('清理预估（当前项目）');
    expect(wrapper.text()).toContain('读取预估不会删除任何记录');
    expect(wrapper.findAll('button').map((node) => node.text())).toEqual(['读取清理预估']);
  });

  it('显式读取后展示完整的假设性预估', async () => {
    const calls = routes();
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(calls.get).toHaveBeenCalledWith(PREVIEW_URL);
    const text = wrapper.text();
    expect(text).toContain('预估时间：2026-12-04T02:00:00.000000Z（UTC）');
    expect(text).toContain('项目状态：活动');
    expect(text).toContain('自动清理任务：在本服务进程中运行');
    expect(text).toContain('依据的保留策略：按天数清理：已开启，保留最近 7 天；按容量清理：已关闭');
    expect(text).toContain('按读取时服务器保存的策略');
    expect(text).toContain('排除原因：无');
    expect(text).toContain('最新定时快照：#12 · 校验有效');
    expect(text).toContain('预计结果：已清理一批，仍有待清理记录');
    expect(text).toContain('按天数规则：未满足');
    expect(text).toContain('按容量规则：不适用（规则未开启）');
    expect(text).toContain('定时：3 条 · 存储 1,500,000 字节（1.5 MB）');
    expect(text).toContain('恢复前保护：1 条');
    expect(text).toContain('完整计划：删除 4 条，共 500,000 字节（0.5 MB）');
    expect(text).toContain('下一批：删除 2 条，共 300,000 字节（0.3 MB）；序号 #3–#5');
    expect(text).toContain('仅为完整计划的一部分');
    expect(text).toContain('执行完整计划后定时快照共 1,000,000 字节（1 MB）');
    expect(text).toContain('执行下一批后共 1,200,000 字节（1.2 MB）');
    expect(wrapper.findAll('button').map((node) => node.text())).toEqual(['重新读取清理预估']);
    expect(calls.put).not.toHaveBeenCalled();
    expect(calls.post).not.toHaveBeenCalled();
    expect(calls.del).not.toHaveBeenCalled();
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it.each([
    ['disabled', 'active', '两项清理规则均已关闭'],
    ['unowned', 'unowned', '项目无归属'],
  ])('排除原因 %s 时不显示预计结果和候选', async (reason, lifecycle, expected) => {
    routes(excluded({ exclusion_reason: reason, lifecycle, automatic_cleanup_available: false }));
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    const text = wrapper.text();
    expect(text).toContain(`排除原因：${expected}`);
    expect(text).toContain('自动清理任务：未在本服务进程中运行；不会自动清理');
    expect(text).toContain('最新定时快照：无定时快照');
    expect(text).toContain('预计结果：不适用');
    expect(text).toContain('按天数规则：不适用（规则未开启）');
    expect(text).toContain('下一批：删除 0 条，共 0 字节（0 MB）；序号 无');
    expect(text).not.toContain('仅为完整计划的一部分');
  });

  it.each([
    ['safety_unconfigured', '安全预算尚未配置'],
    ['accounting_unavailable', '用量核算不可用'],
  ])('安全预算暂停 %s：绝不显示候选删除，且保留当前字节总数', async (reason, label) => {
    routes(
      excluded({
        latest_scheduled: { id: 'c'.repeat(32), capture_seq: 12, verification: 'not_checked' },
        excluded_reason: reason,
        exclusion_reason: reason,
        projected_cleanup_status: 'cleanup_suspended',
        projected_cleanup_reason: reason,
        limits_unmet: { age: null, size: null },
        // 项目当前真实字节总数保持不变（不是 0）。
        scheduled_bytes_after_plan: 1_500_000,
        scheduled_bytes_after_batch: 1_500_000,
        full_plan: { count: 0, stored_bytes: 0 },
        next_batch: { count: 0, stored_bytes: 0, first_capture_seq: null, last_capture_seq: null, partial: false },
        automatic_cleanup_available: true,
      }),
    );
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    const text = wrapper.text();
    expect(text).toContain(label);
    expect(text).toContain('预计结果：清理已暂停');
    expect(text).toContain('自动清理任务：在本服务进程中运行');
    expect(text).toContain('完整计划：删除 0 条');
    expect(text).toContain('下一批：删除 0 条，共 0 字节（0 MB）；序号 无');
    expect(text).toContain('执行完整计划后定时快照共 1,500,000 字节（1.5 MB）');
    expect(text).toContain('按天数规则：不适用（规则未开启）');
    expect(text).toContain('按容量规则：不适用（规则未开启）');
    expect(text).not.toContain('仅为完整计划的一部分');
  });

  it('安全暂停时即使自动任务运行，也不显示任何允许的删除计划', async () => {
    routes(
      excluded({
        exclusion_reason: 'safety_unconfigured',
        projected_cleanup_status: 'cleanup_suspended',
        projected_cleanup_reason: 'safety_unconfigured',
        automatic_cleanup_available: true,
        scheduled_bytes_after_plan: 1_500_000,
        scheduled_bytes_after_batch: 1_500_000,
      }),
    );
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    const text = wrapper.text();
    expect(text).toContain('自动清理任务：在本服务进程中运行');
    expect(text).toContain('预计结果：清理已暂停');
    expect(text.match(/删除 0 条/g)).toBeTruthy();
    expect(text).not.toMatch(/删除 [1-9]/);
  });

  it('配置的配额暂停仍按普通策略显示计划（预览不泄漏预算状态）', async () => {
    routes(
      cleanupPreview({
        full_plan: { count: 4, stored_bytes: 500_000 },
        scheduled_bytes_after_plan: 1_000_000,
      }),
    );
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    expect(wrapper.text()).toContain('完整计划：删除 4 条');
    expect(wrapper.text()).toContain('预计结果：已清理一批，仍有待清理记录');
  });

  it('最新定时快照不可用时显示暂停原因', async () => {
    routes(
      excluded({
        latest_scheduled: { id: 'c'.repeat(32), capture_seq: 12, verification: 'unusable' },
        projected_cleanup_status: 'cleanup_suspended',
        projected_cleanup_reason: 'latest_unusable',
      }),
    );
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    expect(wrapper.text()).toContain('最新定时快照：#12 · 无法使用');
    expect(wrapper.text()).toContain('预计结果：清理已暂停（最新定时快照不可用，为安全起见暂停清理）');
  });

  it('项目历史繁忙时中性提示，不自动重试', async () => {
    const calls = routes();
    calls.get.mockRejectedValueOnce(
      Object.assign(new Error('历史记录正在使用，请稍后重试'), { status: 409, code: 'BASELINE_BUSY' }),
    );
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    expect(wrapper.text()).toContain('项目历史正忙（可能正在恢复或删除记录），请稍后手动重新读取');
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(wrapper.emitted('access-lost')).toBeUndefined();
  });

  it('项目不存在或已进入回收站时说明原因', async () => {
    const calls = routes();
    calls.get.mockRejectedValueOnce(Object.assign(new Error('项目不存在'), { status: 404 }));
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    expect(wrapper.text()).toContain('项目不存在或已进入回收站，无法读取清理预估');
    expect(calls.get).toHaveBeenCalledTimes(1);
  });

  it('重新读取返回 404 时清除已显示的旧预估', async () => {
    const calls = routes();
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    expect(wrapper.text()).toContain('预估时间：2026-12-04T02:00:00.000000Z（UTC）');
    calls.get.mockRejectedValueOnce(Object.assign(new Error('项目不存在'), { status: 404 }));
    await click(wrapper, '重新读取清理预估');
    expect(wrapper.text()).toContain('项目不存在或已进入回收站，无法读取清理预估');
    expect(wrapper.text()).not.toContain('预估时间');
    expect(wrapper.text()).not.toContain('完整计划');
    expect(calls.get).toHaveBeenCalledTimes(2);
  });

  it('依据的策略格式不符时预估不发布', async () => {
    const calls = routes();
    calls.get.mockResolvedValueOnce(
      cleanupPreview({ policy: { age: { enabled: true, days: 7 }, size: { enabled: true, bytes: null } } }),
    );
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    expect(wrapper.text()).toContain('清理预估与当前项目不一致或格式不符，未显示');
    expect(wrapper.text()).not.toContain('预估时间');
    expect(calls.get).toHaveBeenCalledTimes(1);
  });

  it.each([500, null])('重新读取失败（%s）时保留带时间的旧预估并提示，不自动重试', async (status) => {
    const calls = routes();
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    calls.get.mockRejectedValueOnce(Object.assign(new Error('预估暂不可读'), status ? { status } : {}));
    await click(wrapper, '重新读取清理预估');
    expect(wrapper.text()).toContain('清理预估读取失败：预估暂不可读');
    expect(wrapper.text()).toContain('预估时间：2026-12-04T02:00:00.000000Z（UTC）');
    expect(calls.get).toHaveBeenCalledTimes(2);
  });

  it.each([401, 403])('读取被 %s 拒绝时清空并通知宿主', async (status) => {
    const calls = routes();
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    calls.get.mockRejectedValueOnce(Object.assign(new Error('需要重新认证'), { status }));
    await click(wrapper, '重新读取清理预估');
    expect(wrapper.text()).not.toContain('预估时间');
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('需要重新认证'));
  });

  it('与当前项目不一致的预估不发布', async () => {
    const calls = routes();
    calls.get.mockResolvedValueOnce(cleanupPreview({ project_id: 12 }));
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    expect(wrapper.text()).toContain('清理预估与当前项目不一致或格式不符，未显示');
    expect(wrapper.text()).not.toContain('预估时间');
  });

  it('切换项目后清空旧预估且不自动读取新项目', async () => {
    const calls = routes();
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    await wrapper.setProps({ projectId: 12 });
    await flushPromises();
    expect(wrapper.text()).not.toContain('预估时间');
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(wrapper.findAll('button').map((node) => node.text())).toEqual(['读取清理预估']);
  });

  const departures = [
    [
      '项目 A→B→A',
      async (wrapper) => {
        await wrapper.setProps({ projectId: 12 });
        await wrapper.setProps({ projectId: 11 });
      },
    ],
    ['页面停用', async (wrapper) => wrapper.setProps({ active: false })],
    ['会话失效', async () => window.dispatchEvent(new CustomEvent('crf:auth-expired'))],
    ['跨标签页退出', async () => window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' }))],
    ['静默会话变化', async () => localStorage.setItem('crf_token', 'quick-cleanup-session-change')],
    ['卸载', async (wrapper) => wrapper.unmount()],
  ];
  it.each(departures)('%s后迟到的预估不发布', async (_name, depart) => {
    const calls = routes();
    const wrapper = mountPreview();
    const delayed = deferred();
    calls.get.mockReturnValueOnce(delayed.promise);
    await click(wrapper, '读取清理预估');
    await depart(wrapper);
    delayed.resolve(cleanupPreview({ evaluated_at: '2026-12-04T09:09:09.000000Z' }));
    await flushPromises();
    if (wrapper.exists()) expect(wrapper.text()).not.toContain('2026-12-04T09:09:09');
    expect(calls.get).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('无关 storage 键不清空已读取的预估', async () => {
    const calls = routes();
    const wrapper = mountPreview();
    await click(wrapper, '读取清理预估');
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_theme', newValue: 'dark' }));
    await flushPromises();
    expect(wrapper.text()).toContain('预估时间');
    expect(calls.get).toHaveBeenCalledTimes(1);
  });

  it('卸载后不再响应认证事件', () => {
    const scope = effectScope();
    const state = scope.run(() => useQuickCleanupPreview({ projectId: ref(11), active: ref(true) }));
    scope.stop();
    state.preview.value = cleanupPreview();
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' }));
    expect(state.preview.value).not.toBe(null);
  });
});
