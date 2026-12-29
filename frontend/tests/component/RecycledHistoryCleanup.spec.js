// C6 H3 回收站快速历史预清理与阻止彻底删除：对话框行为、请求体、各结束路径、迟到响应丢弃，
// 以及 AdminView 回收站行/清理预览标记与 hard-delete 409 文案映射。
// 只替换外部边界（api 对象与 ElMessageBox.confirm）；真实挂载被测组件。
import { describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { ElMessage, ElMessageBox } from 'element-plus';
import AdminView from '../../src/components/AdminView.vue';
import RecycledHistoryCleanupDialog from '../../src/components/RecycledHistoryCleanupDialog.vue';
import { api } from '../../src/composables/useApi.js';
import { body as sharedBody, buttonByText, deferred, dialogByTitle, settle, scriptApi } from './appTestHarness.js';

const SUMMARY_URL = (id) => `/api/admin/recycled-projects/${id}/quick-history`;
const CLEANUP_URL = (id) => `/api/admin/recycled-projects/${id}/quick-history/cleanup`;
const RECYCLE_URL = '/api/admin/projects/recycle-bin';
const POLICY_URL = '/api/admin/recycle-bin/cleanup-policy';
const PREVIEW_URL = '/api/admin/recycle-bin/cleanup/preview';
const ID_A = 'a'.repeat(32);
const ID_B = 'b'.repeat(32);
const ID_C = 'c'.repeat(32);
const ID_D = 'd'.repeat(32);

const USERS = [{ id: 1, username: 'admin', is_admin: true, project_count: 0 }];
const POLICY = {
  interval_minutes: 60,
  min_retain_hours: 24,
  age: { enabled: false, value: 30, unit: 'day' },
  size: { enabled: false, value: 500, unit: 'MB' },
  total_estimated_size_bytes: 4096,
  recycled_project_count: 1,
};

function summary(overrides = {}) {
  const { batch: batchOverrides = {}, ...rest } = overrides;
  return {
    project_id: 41,
    project_name: '已删项目',
    stored_bytes: 600 * 1024 * 1024,
    snapshots: 6,
    reviews: 1,
    receipts: 2,
    scheduled_count: 3,
    protection_count: 3,
    last_capture_seq: 6,
    limit_bytes: 256 * 1024 * 1024,
    limit_rows: 5000,
    purge_block_reason: 'history_bytes',
    pinned_count: 0,
    ...rest,
    batch: {
      snapshot_ids: [ID_A, ID_B],
      count: 2,
      stored_bytes: 2048,
      scheduled_count: 1,
      protection_count: 1,
      first_capture_seq: 4,
      last_capture_seq: 5,
      ...batchOverrides,
    },
  };
}

function body() {
  return sharedBody();
}

function bodyText() {
  return body().text();
}

function bodyButton(label) {
  return body()
    .findAll('button')
    .find((node) => node.text() === label);
}

async function clickBodyButton(label) {
  const target = bodyButton(label);
  expect(target, `应渲染按钮「${label}」`).toBeTruthy();
  await target.trigger('click');
  await settle();
}

function confirmCheckbox() {
  return body().find('[data-test="cleanup-confirm-checkbox"] input[type="checkbox"]');
}

async function checkConfirm() {
  const input = confirmCheckbox();
  expect(input.exists(), '应渲染确认复选框').toBe(true);
  await input.setValue(true);
  await settle();
}

async function openDialog(options = {}) {
  const getSpy = vi.spyOn(api, 'get').mockImplementation(async (url) => {
    const value = options.get?.(url);
    if (value === undefined) throw new Error(`未脚本化 GET: ${url}`);
    return value;
  });
  const postSpy = vi.spyOn(api, 'post').mockImplementation(async (url, payload) => {
    const value = options.post?.(url, payload);
    if (value === undefined) throw new Error(`未脚本化 POST: ${url}`);
    return value;
  });
  const wrapper = mount(RecycledHistoryCleanupDialog, {
    props: { modelValue: false, projectId: options.projectId ?? 41, projectName: options.projectName ?? '已删项目' },
  });
  await wrapper.setProps({ modelValue: true });
  await settle();
  return { wrapper, getSpy, postSpy };
}

function cleanupDialogComponent(wrapper) {
  return wrapper
    .findAllComponents({ name: 'ElDialog' })
    .find((node) => String(node.props('title')).startsWith('清理快速历史'));
}

describe('回收站快速历史清理对话框', () => {
  it('读取摘要并显示快照总数、占用空间、恢复前保护、最高序号与不可恢复说明', async () => {
    const { wrapper, getSpy } = await openDialog({
      get: (url) => (url === SUMMARY_URL(41) ? summary() : undefined),
    });

    expect(getSpy).toHaveBeenCalledWith(SUMMARY_URL(41));
    const text = bodyText();
    expect(text).toContain('已删项目');
    expect(text).toContain('6 条');
    expect(text).toContain('600.0 MB');
    expect(text).toContain('恢复前保护');
    expect(text).toContain('1 条');
    expect(text).toContain('最高序号：#6');
    expect(text).toContain('其中恢复前保护：3 条');
    expect(text).toContain('删除后无法恢复');
    expect(text).toContain('正式留档');
    expect(text).toContain('Word 原件');
    expect(text).toContain('恢复回执');
    expect(text).toContain('项目仍在回收站');
    expect(text).toContain('下一批将清理 2 条快照');
    expect(text).toContain('#4–#5');
    // 390px 可用：对话框宽度受视口约束；进度区为 polite aria-live 状态区。
    const dialog = cleanupDialogComponent(wrapper);
    expect(dialog.props('width')).toContain('calc(100vw - 24px)');
    const progress = body().find('[data-test="cleanup-progress"]');
    expect(progress.attributes('aria-live')).toBe('polite');
    expect(progress.attributes('role')).toBe('status');
    // 键盘焦点落在确认复选框上，可直接用空格勾选后 Tab 到危险按钮。
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(document.activeElement).toBe(confirmCheckbox().element);
  });

  it('未勾选确认时危险按钮禁用，确认后发送精确批次并在低于限制时结束', async () => {
    const underLimit = summary({
      snapshots: 4,
      stored_bytes: 2048,
      purge_block_reason: null,
      batch: {
        snapshot_ids: [],
        count: 0,
        stored_bytes: 0,
        scheduled_count: 0,
        protection_count: 0,
        first_capture_seq: null,
        last_capture_seq: null,
      },
    });
    const getResponses = [summary(), underLimit];
    const postBodies = [];
    const { wrapper, getSpy, postSpy } = await openDialog({
      get: (url) => {
        if (url !== SUMMARY_URL(41)) return undefined;
        return getResponses.shift();
      },
      post: (url, payload) => {
        if (url !== CLEANUP_URL(41)) return undefined;
        postBodies.push(payload);
        return { deleted_count: 2, deleted_bytes: 2048, purge_block_reason: null };
      },
    });

    const danger = bodyButton('确认清理并开始');
    expect(danger).toBeTruthy();
    expect(danger.attributes('disabled')).toBeDefined();
    expect(postSpy).not.toHaveBeenCalled();

    await checkConfirm();
    expect(bodyButton('确认清理并开始').attributes('disabled')).toBeUndefined();
    await clickBodyButton('确认清理并开始');
    await settle();

    expect(getSpy).toHaveBeenCalledTimes(2);
    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(postBodies).toEqual([{ snapshot_ids: [ID_A, ID_B], confirm_history_loss: true }]);
    expect(bodyText()).toContain('快速历史已在限制以内');
    expect(bodyText()).toContain('已清理 2 条');
    expect(bodyButton('确认清理并开始')).toBeUndefined();
    expect(wrapper.emitted('changed')).toHaveLength(1);
  });

  it('摘要提供项目最高序号时可一次确认连续清理多批并在低于限制时结束', async () => {
    const summary2 = summary({
      snapshots: 4,
      batch: {
        snapshot_ids: [ID_C],
        count: 1,
        stored_bytes: 1024,
        scheduled_count: 1,
        protection_count: 0,
        first_capture_seq: 6,
        last_capture_seq: 9,
      },
    });
    const summary3 = summary({
      snapshots: 3,
      stored_bytes: 1024,
      purge_block_reason: null,
      batch: {
        snapshot_ids: [],
        count: 0,
        stored_bytes: 0,
        scheduled_count: 0,
        protection_count: 0,
        first_capture_seq: null,
        last_capture_seq: null,
      },
    });
    const getResponses = [summary({ last_capture_seq: 9 }), summary2, summary3];
    const postBodies = [];
    const { getSpy, postSpy } = await openDialog({
      get: (url) => {
        if (url !== SUMMARY_URL(41)) return undefined;
        return getResponses.shift();
      },
      post: (url, payload) => {
        if (url !== CLEANUP_URL(41)) return undefined;
        postBodies.push(payload);
        return postBodies.length === 1
          ? { deleted_count: 2, deleted_bytes: 2048, purge_block_reason: 'history_bytes' }
          : { deleted_count: 1, deleted_bytes: 1024, purge_block_reason: null };
      },
    });

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await settle();

    expect(getSpy).toHaveBeenCalledTimes(3);
    expect(postSpy).toHaveBeenCalledTimes(2);
    expect(postBodies).toEqual([
      { snapshot_ids: [ID_A, ID_B], confirm_history_loss: true },
      { snapshot_ids: [ID_C], confirm_history_loss: true },
    ]);
    expect(bodyText()).toContain('快速历史已在限制以内');
    expect(bodyText()).toContain('已清理 3 条');
  });

  it('双击确认只发送一次请求，并在处理中显示 aria-live 进度与停止按钮', async () => {
    const pending = deferred();
    let done = false;
    const { postSpy } = await openDialog({
      get: (url) =>
        url === SUMMARY_URL(41)
          ? done
            ? summary({ purge_block_reason: null, batch: { snapshot_ids: [] } })
            : summary()
          : undefined,
      post: () => {
        done = true;
        return pending.promise;
      },
    });

    await checkConfirm();
    const danger = bodyButton('确认清理并开始');
    const first = danger.trigger('click');
    const second = danger.trigger('click');
    await Promise.all([first, second]);
    await settle();

    expect(postSpy).toHaveBeenCalledTimes(1);
    const progress = body().find('[data-test="cleanup-progress"]');
    expect(progress.exists()).toBe(true);
    expect(progress.attributes('aria-live')).toBe('polite');
    expect(progress.attributes('role')).toBe('status');
    expect(progress.text()).toContain('正在清理');
    expect(bodyButton('停止')).toBeTruthy();

    pending.resolve({ deleted_count: 2, deleted_bytes: 2048, purge_block_reason: null });
    await settle();
    expect(postSpy).toHaveBeenCalledTimes(1);
  });

  it('按下停止后在当前批次结束时停下，不再自动发送下一批，重新确认后可继续', async () => {
    const pendingPost = deferred();
    const summary2 = summary({
      last_capture_seq: 9,
      snapshots: 4,
      batch: {
        snapshot_ids: [ID_C, ID_D],
        count: 2,
        stored_bytes: 2048,
        scheduled_count: 2,
        protection_count: 0,
        first_capture_seq: 6,
        last_capture_seq: 9,
      },
    });
    const summary3 = summary({ snapshots: 2, purge_block_reason: null, batch: { snapshot_ids: [] } });
    let gets = 0;
    const postBodies = [];
    const { postSpy } = await openDialog({
      get: (url) => {
        if (url !== SUMMARY_URL(41)) return undefined;
        gets += 1;
        return gets === 1 ? summary({ last_capture_seq: 9 }) : gets === 2 ? summary2 : summary3;
      },
      post: (url, payload) => {
        if (url !== CLEANUP_URL(41)) return undefined;
        postBodies.push(payload);
        if (postBodies.length === 1) return pendingPost.promise;
        return { deleted_count: 2, deleted_bytes: 2048, purge_block_reason: null };
      },
    });

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    expect(bodyButton('停止')).toBeTruthy();
    await clickBodyButton('停止');
    pendingPost.resolve({ deleted_count: 2, deleted_bytes: 2048, purge_block_reason: 'history_bytes' });
    await settle();

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(bodyText()).toContain('已停止清理');
    expect(bodyButton('确认清理并开始')).toBeTruthy();
    expect(confirmCheckbox().element.checked).toBe(false);

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await settle();
    expect(postBodies).toEqual([
      { snapshot_ids: [ID_A, ID_B], confirm_history_loss: true },
      { snapshot_ids: [ID_C, ID_D], confirm_history_loss: true },
    ]);
  });

  it('关闭对话框后丢弃迟到的批次响应，不再继续也不显示结果', async () => {
    const pendingPost = deferred();
    const { wrapper, getSpy, postSpy } = await openDialog({
      get: (url) => (url === SUMMARY_URL(41) ? summary() : undefined),
      post: () => pendingPost.promise,
    });

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    expect(postSpy).toHaveBeenCalledTimes(1);

    await wrapper.setProps({ modelValue: false });
    await settle();
    expect(wrapper.emitted('changed')).toHaveLength(1);
    pendingPost.resolve({ deleted_count: 2, deleted_bytes: 2048, purge_block_reason: 'history_bytes' });
    await settle();

    expect(getSpy).toHaveBeenCalledTimes(1);
    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(bodyText()).not.toContain('已清理 2 条');
    // 关闭时先刷新一次；这一批在关闭之后才提交，必须再刷新一次。
    expect(wrapper.emitted('changed')).toHaveLength(2);
  });

  it('关闭或切换项目后丢弃迟到的摘要读取结果', async () => {
    const oldRead = deferred();
    const newRead = deferred();
    const getSpy = vi.spyOn(api, 'get').mockImplementation((url) => {
      if (url === SUMMARY_URL(41)) return oldRead.promise;
      if (url === SUMMARY_URL(42)) return newRead.promise;
      return Promise.reject(new Error(`未脚本化 GET: ${url}`));
    });
    vi.spyOn(api, 'post').mockResolvedValue({});
    const wrapper = mount(RecycledHistoryCleanupDialog, {
      props: { modelValue: true, projectId: 41, projectName: '旧项目' },
    });
    await settle();
    expect(getSpy).toHaveBeenCalledWith(SUMMARY_URL(41));

    await wrapper.setProps({ projectId: 42, projectName: '新项目' });
    await settle();
    expect(getSpy).toHaveBeenCalledWith(SUMMARY_URL(42));

    oldRead.resolve(summary({ project_id: 41, project_name: '旧项目' }));
    await settle();
    expect(bodyText()).not.toContain('旧项目');

    newRead.resolve(summary({ project_id: 42, project_name: '新项目' }));
    await settle();
    expect(bodyText()).toContain('新项目');
  });

  it.each([
    ['服务器错误（5xx）', Object.assign(new Error('服务器错误'), { status: 500 })],
    ['连接中断', new Error('Failed to fetch')],
  ])('批次结果未确认（%s）时只提供重新读取，重新读取后需重新确认才会继续', async (_label, failure) => {
    let done = false;
    const postBodies = [];
    const { getSpy, postSpy } = await openDialog({
      get: (url) => {
        if (url !== SUMMARY_URL(41)) return undefined;
        return done ? summary({ purge_block_reason: null, batch: { snapshot_ids: [] } }) : summary();
      },
      post: (url, payload) => {
        if (url !== CLEANUP_URL(41)) return undefined;
        postBodies.push(payload);
        if (postBodies.length === 1) throw failure;
        done = true;
        return { deleted_count: 2, deleted_bytes: 2048, purge_block_reason: null };
      },
    });

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await settle();

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(body().find('[data-test="cleanup-unconfirmed"]').exists()).toBe(true);
    expect(bodyText()).toContain('未确认');
    expect(bodyText()).toContain('不会自动重发');
    expect(bodyButton('重新读取')).toBeTruthy();
    expect(bodyButton('确认清理并开始')).toBeUndefined();
    expect(bodyButton('停止')).toBeUndefined();
    expect(getSpy).toHaveBeenCalledTimes(1);

    await clickBodyButton('重新读取');
    expect(getSpy).toHaveBeenCalledTimes(2);
    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(bodyButton('确认清理并开始').attributes('disabled')).toBeDefined();
    expect(confirmCheckbox().element.checked).toBe(false);

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await settle();
    expect(postSpy).toHaveBeenCalledTimes(2);
    expect(postBodies).toEqual([
      { snapshot_ids: [ID_A, ID_B], confirm_history_loss: true },
      { snapshot_ids: [ID_A, ID_B], confirm_history_loss: true },
    ]);
  });

  it('明确拒绝（4xx）时结束并只提供重新读取，不自动重试', async () => {
    const refusal = Object.assign(new Error('快速历史已变化'), { status: 409, code: 'RECYCLED_HISTORY_CHANGED' });
    const { getSpy, postSpy } = await openDialog({
      get: (url) => (url === SUMMARY_URL(41) ? summary() : undefined),
      post: () => {
        throw refusal;
      },
    });

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await settle();

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(bodyText()).toContain('重新读取');
    expect(bodyText()).toContain('发生变化');
    expect(bodyButton('确认清理并开始')).toBeUndefined();
    expect(bodyButton('重新读取')).toBeTruthy();

    await clickBodyButton('重新读取');
    expect(getSpy).toHaveBeenCalledTimes(2);
    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(bodyButton('确认清理并开始').attributes('disabled')).toBeDefined();
  });

  it('批次成功后重新读取失败时结束，不继续下一批', async () => {
    let gets = 0;
    const { postSpy } = await openDialog({
      get: (url) => {
        if (url !== SUMMARY_URL(41)) return undefined;
        gets += 1;
        if (gets === 1) return summary();
        throw new Error('读取超时');
      },
      post: () => ({ deleted_count: 2, deleted_bytes: 2048, purge_block_reason: 'history_bytes' }),
    });

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await settle();

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(bodyText()).toContain('已清理 2 条');
    expect(bodyText()).toContain('重新读取');
    expect(bodyText()).toContain('不会自动继续');
    expect(bodyButton('确认清理并开始')).toBeUndefined();
    expect(bodyButton('重新读取')).toBeTruthy();
  });

  it('恢复回执本身超过条数上限时说明清理无法解决且不提供开始按钮', async () => {
    const { postSpy } = await openDialog({
      get: (url) =>
        url === SUMMARY_URL(41)
          ? summary({
              snapshots: 10,
              receipts: 5001,
              limit_rows: 5000,
              purge_block_reason: 'history_rows',
            })
          : undefined,
    });

    expect(bodyText()).toContain('恢复回执');
    expect(bodyText()).toContain('仅清理快速历史无法解决');
    expect(bodyButton('确认清理并开始')).toBeUndefined();
    expect(postSpy).not.toHaveBeenCalled();
  });

  it('没有可删除的批次时结束并说明占用情况', async () => {
    const { postSpy } = await openDialog({
      get: (url) =>
        url === SUMMARY_URL(41)
          ? summary({
              purge_block_reason: 'history_rows',
              pinned_count: 3,
              batch: { snapshot_ids: [], count: 0, first_capture_seq: null, last_capture_seq: null },
            })
          : undefined,
    });

    expect(bodyText()).toContain('没有可清理的快速快照');
    expect(bodyText()).toContain('3 条');
    expect(bodyButton('确认清理并开始')).toBeUndefined();
    expect(postSpy).not.toHaveBeenCalled();
  });

  it('摘要已低于限制时直接说明可以彻底删除，不提供清理按钮', async () => {
    const { postSpy } = await openDialog({
      get: (url) =>
        url === SUMMARY_URL(41)
          ? summary({ purge_block_reason: null, batch: { snapshot_ids: [], count: 0 } })
          : undefined,
    });

    expect(bodyText()).toContain('快速历史已在限制以内');
    expect(bodyButton('确认清理并开始')).toBeUndefined();
    expect(postSpy).not.toHaveBeenCalled();
  });

  it('后续批次包含高于确认时最高序号的新快照时暂停并要求重新确认', async () => {
    const summary2 = summary({
      last_capture_seq: 10,
      batch: {
        snapshot_ids: [ID_C],
        count: 1,
        stored_bytes: 1024,
        scheduled_count: 1,
        protection_count: 0,
        first_capture_seq: 10,
        last_capture_seq: 10,
      },
    });
    const summary3 = summary({ snapshots: 1, purge_block_reason: null, batch: { snapshot_ids: [] } });
    let gets = 0;
    const postBodies = [];
    const { postSpy } = await openDialog({
      get: (url) => {
        if (url !== SUMMARY_URL(41)) return undefined;
        gets += 1;
        return gets === 1 ? summary({ last_capture_seq: 5 }) : gets === 2 ? summary2 : summary3;
      },
      post: (url, payload) => {
        if (url !== CLEANUP_URL(41)) return undefined;
        postBodies.push(payload);
        return postBodies.length === 1
          ? { deleted_count: 2, deleted_bytes: 2048, purge_block_reason: 'history_bytes' }
          : { deleted_count: 1, deleted_bytes: 1024, purge_block_reason: null };
      },
    });

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await settle();

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(bodyText()).toContain('确认时未显示');
    expect(bodyText()).toContain('#10');
    expect(bodyText()).toContain('#5');
    expect(bodyText()).toContain('重新确认');
    expect(bodyButton('确认清理并开始')).toBeTruthy();
    expect(confirmCheckbox().element.checked).toBe(false);

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await settle();
    expect(postBodies).toEqual([
      { snapshot_ids: [ID_A, ID_B], confirm_history_loss: true },
      { snapshot_ids: [ID_C], confirm_history_loss: true },
    ]);
    expect(bodyText()).toContain('快速历史已在限制以内');
  });

  it('清理一批后没有可删除的快照时结束，不再发送请求', async () => {
    const summary2 = summary({
      purge_block_reason: 'history_rows',
      pinned_count: 2,
      snapshots: 2,
      batch: { snapshot_ids: [], count: 0, first_capture_seq: null, last_capture_seq: null },
    });
    let gets = 0;
    const { wrapper, postSpy } = await openDialog({
      get: (url) => {
        if (url !== SUMMARY_URL(41)) return undefined;
        gets += 1;
        return gets === 1 ? summary() : summary2;
      },
      post: () => ({ deleted_count: 2, deleted_bytes: 2048, purge_block_reason: 'history_rows' }),
    });

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await settle();

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(bodyText()).toContain('没有可清理的快速快照');
    expect(bodyText()).toContain('2 条');
    expect(bodyButton('确认清理并开始')).toBeUndefined();
    expect(wrapper.emitted('changed')).toHaveLength(1);
  });

  it('批次在途时切换项目会丢弃旧项目的迟到响应并读取新项目', async () => {
    const pendingPost = deferred();
    const getSpy = vi.spyOn(api, 'get').mockImplementation((url) => {
      if (url === SUMMARY_URL(41)) return Promise.resolve(summary());
      if (url === SUMMARY_URL(42)) return Promise.resolve(summary({ project_id: 42, project_name: '新项目' }));
      return Promise.reject(new Error(`未脚本化 GET: ${url}`));
    });
    const postSpy = vi.spyOn(api, 'post').mockReturnValue(pendingPost.promise);
    const wrapper = mount(RecycledHistoryCleanupDialog, {
      props: { modelValue: false, projectId: 41, projectName: '旧项目' },
    });
    await wrapper.setProps({ modelValue: true });
    await settle();

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    expect(postSpy).toHaveBeenCalledTimes(1);

    await wrapper.setProps({ projectId: 42, projectName: '新项目' });
    await settle();
    pendingPost.resolve({ deleted_count: 2, deleted_bytes: 2048, purge_block_reason: 'history_bytes' });
    await settle();

    expect(getSpy.mock.calls.filter(([url]) => url === SUMMARY_URL(41))).toHaveLength(1);
    expect(getSpy.mock.calls.filter(([url]) => url === SUMMARY_URL(42))).toHaveLength(1);
    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(bodyText()).toContain('新项目');
    expect(bodyText()).not.toContain('已清理 2 条');
    expect(wrapper.emitted('changed')).toHaveLength(2);
  });

  const httpError = (status, message, extra = {}) => Object.assign(new Error(message), { status, ...extra });

  it.each([
    ['项目已不在回收站', httpError(404, '项目不存在'), '项目不存在或已不在回收站'],
    ['权限已失效', httpError(403, '需要管理员权限'), '清理快速历史被拒绝：需要管理员权限'],
    [
      '历史正被占用',
      httpError(409, '项目留档正在读取、生成或清理', { code: 'BASELINE_BUSY' }),
      '本批未删除；请稍后重新读取',
    ],
    [
      '对象形式的拒绝',
      httpError(409, JSON.stringify({ detail: { code: 'RECYCLED_HISTORY_CHANGED', message: '已变化' } })),
      '快速历史已发生变化，本批未删除',
    ],
    ['其他拒绝', httpError(422, '参数不正确'), '清理未完成：参数不正确'],
    ['无法解析的拒绝正文', httpError(422, '{不是 JSON'), '清理未完成'],
  ])('批次被拒绝（%s）时显示对应原因并停下', async (_label, failure, expected) => {
    const { postSpy } = await openDialog({
      get: (url) => (url === SUMMARY_URL(41) ? summary() : undefined),
      post: () => {
        throw failure;
      },
    });
    await checkConfirm();
    await clickBodyButton('确认清理并开始');

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(body().find('[data-test="cleanup-error"]').text()).toContain(expected);
    expect(bodyText()).toContain('未执行清理。');
    expect(bodyButton('重新读取')).toBeTruthy();
  });

  it.each([
    ['项目已不在回收站', () => Promise.reject(httpError(404, '项目不存在')), '项目不存在或已不在回收站'],
    ['权限已失效', () => Promise.reject(httpError(403, '需要管理员权限')), '快速历史读取被拒绝：需要管理员权限'],
    ['读取失败', () => Promise.reject(httpError(500, '服务器错误')), '快速历史读取失败：服务器错误'],
    ['返回了其他项目', () => summary({ project_id: 99 }), '与该项目不符或格式不正确'],
    ['未知的阻止原因', () => summary({ purge_block_reason: 'something_else' }), '与该项目不符或格式不正确'],
  ])('首次读取异常（%s）时不显示数据也不提供清理按钮', async (_label, respond, expected) => {
    const { postSpy } = await openDialog({ get: respond });

    expect(body().find('[data-test="cleanup-error"]').text()).toContain(expected);
    expect(body().find('[data-test="cleanup-summary"]').exists()).toBe(false);
    expect(bodyButton('确认清理并开始')).toBeUndefined();
    expect(postSpy).not.toHaveBeenCalled();
  });

  it.each([
    ['空响应', null],
    ['数量不合法', { deleted_count: -1, deleted_bytes: 0, purge_block_reason: null }],
    ['未知的阻止原因', { deleted_count: 2, deleted_bytes: 2048, purge_block_reason: 'something_else' }],
  ])('批次返回格式不正确（%s）时视为未确认，不计入已清理', async (_label, response) => {
    const { getSpy, postSpy } = await openDialog({
      get: (url) => (url === SUMMARY_URL(41) ? summary() : undefined),
      post: () => response,
    });
    await checkConfirm();
    await clickBodyButton('确认清理并开始');

    expect(body().find('[data-test="cleanup-unconfirmed"]').exists()).toBe(true);
    expect(bodyText()).not.toContain('此前已确认清理');
    expect(getSpy).toHaveBeenCalledTimes(1);
    expect(postSpy).toHaveBeenCalledTimes(1);
  });

  it('批次成功后重新读取到不符的数据时结束，并保留已清理数量', async () => {
    let gets = 0;
    const { postSpy } = await openDialog({
      get: () => {
        gets += 1;
        return gets === 1 ? summary() : summary({ project_id: 99 });
      },
      post: () => ({ deleted_count: 2, deleted_bytes: 2048, purge_block_reason: 'history_bytes' }),
    });
    await checkConfirm();
    await clickBodyButton('确认清理并开始');

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(body().find('[data-test="cleanup-error"]').text()).toContain('已清理 2 条，但服务器返回的快速历史信息');
    expect(bodyButton('确认清理并开始')).toBeUndefined();
  });

  it.each([
    ['已低于限制', { purge_block_reason: null, batch: { snapshot_ids: [], count: 0 } }, '清理已完成'],
    ['回执超限', { purge_block_reason: 'history_rows', receipts: 5001 }, '仅清理快速历史无法解决'],
    ['没有可删快照', { batch: { snapshot_ids: [], count: 0 } }, '没有可清理的快速快照'],
  ])('停止时最后一批已得出结论（%s），显示结论而不是“已停止”', async (_label, next, expected) => {
    const pendingPost = deferred();
    let gets = 0;
    const { postSpy } = await openDialog({
      get: () => {
        gets += 1;
        return gets === 1 ? summary() : summary(next);
      },
      post: () => pendingPost.promise,
    });
    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await clickBodyButton('停止');
    pendingPost.resolve({ deleted_count: 2, deleted_bytes: 2048, purge_block_reason: null });
    await settle();

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(bodyText()).toContain(expected);
    expect(bodyText()).not.toContain('已停止清理');
    expect(bodyButton('确认清理并开始')).toBeUndefined();
  });

  it.each([
    ['会话失效事件', () => window.dispatchEvent(new CustomEvent('crf:auth-expired'))],
    ['静默会话变化', () => localStorage.setItem('crf_token', 'synthetic-recycled-cleanup-session')],
  ])('批次在途时%s后不再读取、不再发送，也不显示旧结果', async (_label, change) => {
    const pendingPost = deferred();
    const { getSpy, postSpy } = await openDialog({
      get: (url) => (url === SUMMARY_URL(41) ? summary() : undefined),
      post: () => pendingPost.promise,
    });
    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    change();
    pendingPost.resolve({ deleted_count: 2, deleted_bytes: 2048, purge_block_reason: 'history_bytes' });
    await settle();

    expect(getSpy).toHaveBeenCalledTimes(1);
    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(bodyText()).not.toContain('已清理 2 条');
    expect(body().find('[data-test="cleanup-summary"]').exists()).toBe(false);
  });

  it('确认前会话已变化时点击开始不会发送删除请求', async () => {
    const { postSpy } = await openDialog({
      get: (url) => (url === SUMMARY_URL(41) ? summary() : undefined),
      post: () => ({ deleted_count: 2, deleted_bytes: 2048, purge_block_reason: null }),
    });
    await checkConfirm();
    localStorage.setItem('crf_token', 'synthetic-recycled-cleanup-before-start');
    await clickBodyButton('确认清理并开始');
    expect(postSpy).not.toHaveBeenCalled();
  });

  it.each([
    ['迟到的批次失败', 'post'],
    ['迟到的重新读取失败', 'get'],
  ])('关闭后%s不再显示错误', async (_label, stage) => {
    const pending = deferred();
    let gets = 0;
    const { wrapper, postSpy } = await openDialog({
      get: () => {
        gets += 1;
        return gets === 1 ? summary() : pending.promise;
      },
      post: () =>
        stage === 'post'
          ? pending.promise
          : { deleted_count: 2, deleted_bytes: 2048, purge_block_reason: 'history_bytes' },
    });
    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await wrapper.setProps({ modelValue: false });
    pending.reject(httpError(500, '服务器错误'));
    await settle();

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(body().find('[data-test="cleanup-error"]').exists()).toBe(false);
    expect(body().find('[data-test="cleanup-unconfirmed"]').exists()).toBe(false);
    expect(wrapper.emitted('changed').length).toBeGreaterThanOrEqual(1);
  });

  it('点击关闭按钮或标题栏关闭时通知宿主收起对话框', async () => {
    const { wrapper } = await openDialog({ get: () => summary() });
    await clickBodyButton('关闭');
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]]);
    await cleanupDialogComponent(wrapper).props('beforeClose')();
    expect(wrapper.emitted('update:modelValue')).toEqual([[false], [false]]);
  });

  it('关闭后改为打开另一个项目时只读取新项目', async () => {
    const { wrapper, getSpy } = await openDialog({
      get: (url) => summary(url === SUMMARY_URL(42) ? { project_id: 42, project_name: '新项目' } : {}),
    });
    await wrapper.setProps({ modelValue: false });
    await settle();
    getSpy.mockClear();

    await wrapper.setProps({ modelValue: true, projectId: 42, projectName: '新项目' });
    await settle();

    expect(getSpy.mock.calls).toEqual([[SUMMARY_URL(42)]]);
    expect(body().find('[data-test="cleanup-facts"]').text()).toContain('项目：新项目');
  });

  it('缺少可选字段的摘要仍可显示且进度区可访问', async () => {
    await openDialog({
      get: (url) =>
        url === SUMMARY_URL(41)
          ? {
              project_id: 41,
              stored_bytes: 1024,
              snapshots: 2,
              receipts: 0,
              limit_bytes: 2048,
              limit_rows: 5000,
              purge_block_reason: 'history_bytes',
              batch: { snapshot_ids: [ID_A], count: 1, last_capture_seq: 3 },
            }
          : undefined,
    });

    const text = bodyText();
    expect(text).toContain('2 条');
    expect(text).toContain('1.0 KB');
    expect(text).toContain('最高序号：#3');
    const progress = body().find('[data-test="cleanup-progress"]');
    expect(progress.attributes('aria-live')).toBe('polite');
    expect(progress.attributes('role')).toBe('status');
    const input = confirmCheckbox();
    input.element.focus();
    expect(document.activeElement).toBe(input.element);
    expect(bodyButton('确认清理并开始').attributes('disabled')).toBeDefined();
  });
});

describe('AdminView 回收站快速历史阻止与清理入口', () => {
  const BLOCKED_ROW = {
    id: 41,
    name: '大历史项目',
    owner_id: 2,
    estimated_size_bytes: 2048,
    deleted_at: '2026-11-01 10:00:00',
    quick_history_bytes: 600 * 1024 * 1024,
    quick_history_count: 6000,
    purge_block_reason: 'history_bytes',
  };
  const PLAIN_ROW = {
    id: 42,
    name: '普通项目',
    owner_id: 2,
    estimated_size_bytes: 1024,
    deleted_at: '2026-11-02 10:00:00',
  };

  function defaultGet(recycleRows, extra = {}) {
    return (url) => {
      if (url === '/api/admin/users') return USERS.map((u) => ({ ...u }));
      if (url === RECYCLE_URL) return recycleRows.map((row) => ({ ...row }));
      if (url === POLICY_URL) return { ...POLICY, age: { ...POLICY.age }, size: { ...POLICY.size } };
      return extra[url]?.();
    };
  }

  async function mountAdmin({ recycleRows = [BLOCKED_ROW, PLAIN_ROW], extraGet = {}, post } = {}) {
    scriptApi({ get: defaultGet(recycleRows, extraGet), post });
    vi.spyOn(api, 'patch').mockResolvedValue({});
    const wrapper = mount(AdminView);
    await settle();
    await wrapper.find('button[aria-label="回收站"]').trigger('click');
    await settle();
    return wrapper;
  }

  function recycleDialog(wrapper) {
    const node = dialogByTitle(wrapper, '项目回收站');
    expect(node).toBeTruthy();
    return body()
      .findAll('.el-dialog')
      .find((candidate) => candidate.find('.el-dialog__title').text() === '项目回收站');
  }

  it('回收站显示快速历史列，被阻止行显示原因与清理入口且彻底删除禁用，缺少字段的行正常', async () => {
    const wrapper = await mountAdmin();
    const dialog = recycleDialog(wrapper);

    expect(dialog.text()).toContain('快速历史');
    expect(dialog.text()).toContain('600.0 MB');
    expect(dialog.text()).toContain('6000 条');
    const rows = dialog.findAll('.el-table__row');
    const blocked = rows.find((row) => row.text().includes('大历史项目'));
    const plain = rows.find((row) => row.text().includes('普通项目'));
    expect(blocked.text()).toContain('快速历史超过大小上限');
    expect(blocked.findAll('button').some((node) => node.text() === '清理快速历史')).toBe(true);
    const blockedDelete = blocked.findAll('button').find((node) => node.text() === '彻底删除');
    expect(blockedDelete).toBeTruthy();
    expect(blockedDelete.attributes('disabled')).toBeDefined();

    expect(plain.text()).toContain('-');
    expect(plain.findAll('button').some((node) => node.text() === '清理快速历史')).toBe(false);
    const plainDelete = plain.findAll('button').find((node) => node.text() === '彻底删除');
    expect(plainDelete).toBeTruthy();
    expect(plainDelete.attributes('disabled')).toBeUndefined();

    // 回收站弹窗宽度受视口约束，表格在窄屏内横向滚动。
    const recycleDialogNode = dialogByTitle(wrapper, '项目回收站');
    expect(recycleDialogNode.props('width')).toContain('calc(100vw - 24px)');
  });

  it('点击清理快速历史打开对话框读取摘要，清理结束后重新加载回收站且不自动彻底删除', async () => {
    let blocked = true;
    const postCalls = [];
    const wrapper = await mountAdmin({
      recycleRows: [BLOCKED_ROW],
      extraGet: {
        [SUMMARY_URL(41)]: () =>
          blocked
            ? summary({ batch: { snapshot_ids: [ID_A], count: 1, last_capture_seq: 1, first_capture_seq: 1 } })
            : summary({
                purge_block_reason: null,
                snapshots: 1,
                batch: { snapshot_ids: [], count: 0 },
              }),
      },
      post: (url, payload) => {
        postCalls.push([url, payload]);
        if (url === CLEANUP_URL(41)) {
          blocked = false;
          return { deleted_count: 1, deleted_bytes: 1024, purge_block_reason: null };
        }
        return undefined;
      },
    });
    // 清理完成后回收站重新加载时返回未阻止的行。
    const originalGet = api.get.getMockImplementation();
    api.get.mockImplementation(async (url) => {
      if (url === RECYCLE_URL) {
        return [
          blocked
            ? { ...BLOCKED_ROW }
            : { ...BLOCKED_ROW, purge_block_reason: null, quick_history_bytes: 0, quick_history_count: 0 },
        ];
      }
      const value = originalGet(url);
      if (value === undefined) throw new Error(`未脚本化 GET: ${url}`);
      return value;
    });
    const recycleCallsBefore = api.get.mock.calls.filter(([url]) => url === RECYCLE_URL).length;

    const dialog = recycleDialog(wrapper);
    const cleanupEntry = dialog.findAll('button').find((node) => node.text() === '清理快速历史');
    await cleanupEntry.trigger('click');
    await settle();

    expect(api.get).toHaveBeenCalledWith(SUMMARY_URL(41));
    const cleanupDialog = cleanupDialogComponent(wrapper);
    expect(cleanupDialog).toBeTruthy();
    expect(cleanupDialog.props('width')).toContain('calc(100vw - 24px)');
    expect(bodyText()).toContain('大历史项目');

    await checkConfirm();
    await clickBodyButton('确认清理并开始');
    await settle();

    expect(postCalls).toEqual([[CLEANUP_URL(41), { snapshot_ids: [ID_A], confirm_history_loss: true }]]);
    expect(bodyText()).toContain('快速历史已在限制以内');
    expect(api.get.mock.calls.filter(([url]) => url === RECYCLE_URL).length).toBeGreaterThan(recycleCallsBefore);
    expect(api.del).not.toHaveBeenCalled();

    const reloadedRow = recycleDialog(wrapper)
      .findAll('.el-table__row')
      .find((row) => row.text().includes('大历史项目'));
    const enabledDelete = reloadedRow.findAll('button').find((node) => node.text() === '彻底删除');
    expect(enabledDelete.attributes('disabled')).toBeUndefined();

    // 最终彻底删除仍是单独动作，仍需两次确认。
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    await enabledDelete.trigger('click');
    await settle();
    expect(ElMessageBox.confirm).toHaveBeenCalledTimes(2);
    expect(api.del).toHaveBeenCalledWith('/api/admin/projects/41/hard-delete');
  });

  it('清理预览标记被阻止项目为不会删除并显示原因，缺少字段的项目显示将删除', async () => {
    const wrapper = await mountAdmin({
      recycleRows: [PLAIN_ROW],
      post: (url) => {
        if (url !== PREVIEW_URL) return undefined;
        return [
          {
            name: '大历史项目',
            owner_username: 'bob',
            estimated_size_bytes: 2048,
            deleted_at: '2026-11-01 10:00:00',
            matched_rules: ['age'],
            purge_block_reason: 'history_rows',
          },
          {
            name: '普通项目',
            owner_username: 'bob',
            estimated_size_bytes: 1024,
            deleted_at: '2026-11-02 10:00:00',
            matched_rules: ['size'],
          },
        ];
      },
    });
    const recycle = recycleDialog(wrapper);
    await buttonByText(recycle, '清理策略').trigger('click');
    await settle();
    const policyDialog = body()
      .findAll('.el-dialog')
      .find((candidate) => candidate.find('.el-dialog__title').text() === '回收站清理策略');
    await buttonByText(policyDialog, '预览将删除').trigger('click');
    await settle();

    const rows = policyDialog.findAll('.el-table__row');
    const blocked = rows.find((row) => row.text().includes('大历史项目'));
    const plain = rows.find((row) => row.text().includes('普通项目'));
    expect(blocked.text()).toContain('不会删除');
    expect(blocked.text()).toContain('快速历史条数超过上限');
    expect(blocked.text()).toContain('age');
    expect(plain.text()).toContain('将删除');
    expect(plain.text()).not.toContain('不会删除');
    expect(plain.text()).toContain('size');
  });

  it('彻底删除遇到 409 时显示可读中文提示而不是原始 JSON', async () => {
    const wrapper = await mountAdmin({ recycleRows: [PLAIN_ROW] });
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const rawBody = JSON.stringify({
      detail: {
        code: 'PURGE_HISTORY_LIMIT',
        message: '该项目的快速历史过大，需先清理快速历史后再彻底删除',
      },
    });
    api.del.mockRejectedValue(Object.assign(new Error(rawBody), { status: 409 }));

    const dialog = recycleDialog(wrapper);
    const deleteButton = dialog.findAll('button').find((node) => node.text() === '彻底删除');
    await deleteButton.trigger('click');
    await settle();

    expect(ElMessage.error).toHaveBeenCalledWith('删除失败: 该项目的快速历史过大，需先清理快速历史后再彻底删除');
    const shown = ElMessage.error.mock.calls.map(([message]) => String(message)).join('|');
    expect(shown).not.toContain('{"detail"');
    expect(shown).not.toContain('PURGE_HISTORY_LIMIT');
  });

  it('彻底删除遇到占用（BASELINE_BUSY）时显示服务器文案而不是原始 JSON', async () => {
    const wrapper = await mountAdmin({ recycleRows: [PLAIN_ROW] });
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const rawBody = JSON.stringify({
      detail: {
        code: 'BASELINE_BUSY',
        message: '项目留档正在读取、生成或清理，请稍后重试',
      },
    });
    api.del.mockRejectedValue(Object.assign(new Error(rawBody), { status: 409 }));

    const dialog = recycleDialog(wrapper);
    const deleteButton = dialog.findAll('button').find((node) => node.text() === '彻底删除');
    await deleteButton.trigger('click');
    await settle();

    expect(ElMessage.error).toHaveBeenCalledWith('删除失败: 项目留档正在读取、生成或清理，请稍后重试');
    const shown = ElMessage.error.mock.calls.map(([message]) => String(message)).join('|');
    expect(shown).not.toContain('{"detail"');
    expect(shown).not.toContain('BASELINE_BUSY');
  });
});
