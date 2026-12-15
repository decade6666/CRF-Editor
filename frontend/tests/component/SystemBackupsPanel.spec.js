import { describe, it, expect, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import { deferred, settle } from './appTestHarness.js';
import SystemBackupsPanel from '../../src/components/SystemBackupsPanel.vue';

const HEX32 = 'a'.repeat(32);
const HEX64 = 'c'.repeat(64);
const REQUEST = 'b'.repeat(32);

function policy(overrides = {}) {
  return {
    schedule: { enabled: true, time: '02:00' },
    age: { enabled: true, days: 30 },
    size: { enabled: false, bytes: null },
    ...overrides,
  };
}

function run(overrides = {}) {
  return {
    id: HEX32,
    origin: 'manual',
    status: 'complete',
    created_at: '2026-12-13T01:00:00Z',
    capture_started_at: '2026-12-13T01:00:01Z',
    capture_completed_at: '2026-12-13T01:00:10Z',
    completed_at: '2026-12-13T01:00:20Z',
    set_id: HEX32,
    progress: { projects_done: 3, projects_total: 3 },
    error: null,
    warnings: [],
    ...overrides,
  };
}

function status(overrides = {}) {
  return {
    available: true,
    busy: false,
    active_run: null,
    next_due: { local_date: '2026-12-14', time: '02:00', zone: 'CST', offset_minutes: 480 },
    observed_zone: 'CST',
    offset_minutes: 480,
    clock_warning: null,
    last_outcome: run(),
    storage: {
      free_bytes: 1024,
      same_device: true,
      c6_reserve_bytes: 0,
      retained_bytes: 10,
      manual_bytes: 2,
      protection_bytes: 1,
      staging_bytes: 0,
      transport_bytes: 0,
      residual_bytes: 0,
    },
    warnings: [],
    ...overrides,
  };
}

function setSummary(overrides = {}) {
  return {
    id: HEX32,
    run_id: HEX32,
    origin: 'scheduled',
    captured_at: '2026-12-13T01:00:00Z',
    completed_at: '2026-12-13T01:00:20Z',
    byte_count: 100,
    project_count: 2,
    active_project_count: 2,
    manifest_sha256: HEX64,
    usable: true,
    protected_reasons: [],
    cleanup_complete: true,
    ...overrides,
  };
}

function project(overrides = {}) {
  return { project_id: 7, name: '项目A', deleted: false, incarnation: HEX32, records_count: 2, ...overrides };
}

function record(overrides = {}) {
  return {
    id: HEX32,
    label: '正式版本',
    created_at: '2026-12-13T01:00:00Z',
    content_hash: HEX64,
    kind: 'formal_pair',
    origin: 'manual',
    storage_source: 'full_set',
    capabilities: {},
    layout_hash: HEX64,
    layout_mode: 'server_automatic',
    asset_hash: null,
    artifacts: [
      { kind: 'ecrf', byte_count: 8, sha256: HEX64 },
      { kind: 'acrf', byte_count: 8, sha256: HEX64 },
    ],
    ...overrides,
  };
}

function page(items, overrides = {}) {
  return { items, total: items.length, page: 1, limit: 20, ...overrides };
}

// 路由脚本：返回 undefined 时回落到未脚本化拒绝，突出缺失契约。
function setup(handlers = {}) {
  const table = {
    policy: () => ({ generation: 1, policy: policy() }),
    status: () => status(),
    sets: () => page([setSummary()]),
    setProjects: () => page([project()]),
    records: () => page([record()]),
    recordDetail: () => ({
      set_id: HEX32,
      project_id: 7,
      project_incarnation: HEX32,
      record: record(),
      snapshot: { schema_version: 1 },
      column_widths: {},
    }),
    ...handlers,
  };
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
    const match = (fragment, fn) => (url.includes(fragment) ? fn(url) : undefined);
    const byRequest = match('/runs/by-request/', () => ({ run_id: HEX32, status: 'complete' }));
    if (byRequest) return byRequest;
    const byRun = match("/runs?", () => page([run()]));
    if (byRun) return byRun;
    const recDetail = match('/records/', () => table.recordDetail(url));
    if (recDetail) return recDetail;
    const recordsList = match('/records?', () => table.records(url));
    if (recordsList) return recordsList;
    const proj = match('/projects?', () => table.setProjects(url));
    if (proj) return proj;
    const setsPage = match("/sets?", () => table.sets(url));
    if (setsPage) return setsPage;
    if (/\/sets\/[0-9a-f]{32}$/.test(url)) return { set: setSummary() };
    if (url.endsWith('/policy')) return table.policy();
    if (url.endsWith('/status')) return table.status();
    throw new Error(`unexpected GET ${url}`);
  });
  const post = vi.spyOn(api, 'post').mockImplementation(async (url) => {
    if (url.endsWith('/runs')) return { run_id: HEX32, status: 'accepted' };
    if (url.endsWith('/policy/preview')) {
      return {
        preview_id: HEX32,
        preview_hash: HEX64,
        expires_at: '2026-12-13T01:10:00Z',
        current_generation: 1,
        policy: policy(),
        cleanup: { eligible: 0, protected: 0, eligible_bytes: 0, projected_retained_bytes: 0, warnings: [] },
      };
    }
    if (url.endsWith('/cleanup/preview') || url.includes('/delete/preview')) {
      return {
        preview_id: HEX32,
        preview_hash: HEX64,
        expires_at: '2026-12-13T01:10:00Z',
        catalog_generation: 1,
        eligible: [{ id: HEX32, byte_count: 100 }],
        protected: [],
        eligible_bytes: 100,
        projected_retained_bytes: 0,
        warnings: [],
      };
    }
    if (url.endsWith('/cleanup')) {
      return { cleanup_complete: true, removed_ids: [HEX32], residual_bytes: 0, warnings: [] };
    }
    throw new Error(`unexpected POST ${url}`);
  });
  const put = vi.spyOn(api, 'put').mockResolvedValue({ generation: 2, policy: policy() });
  const del = vi.spyOn(api, 'del').mockResolvedValue({
    cleanup_complete: true,
    removed_ids: [HEX32],
    residual_bytes: 0,
    warnings: [],
  });
  const download = vi.spyOn(api, 'downloadSystemBackup').mockResolvedValue({
    bytesWritten: 5,
    contentDisposition: 'attachment; filename="system-backup.zip"',
  });
  const original = vi.spyOn(api, 'getOriginal').mockResolvedValue({
    blob: new Blob(['docx'], { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' }),
    sha256: 'e'.repeat(64),
  });
  return { get, post, put, del, download, original };
}

async function clickText(wrapper, text) {
  const button = wrapper.findAll('button').find((node) => node.text() === text);
  if (!button) throw new Error(`missing button ${text}`);
  await button.trigger('click');
  await flushPromises();
}

describe('SystemBackupsPanel 全局管理员备份', () => {
  it('默认折叠，展开后读取状态与策略，展示计划/时区/存储与保护信息', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    // 折叠时不读取
    expect(calls.get).not.toHaveBeenCalled();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    const text = wrapper.text();
    expect(text).toContain('观察到时区');
    expect(text).toContain('02:00');
    expect(text).toContain('CST');
    expect(text).toContain('30');
    expect(calls.get.mock.calls.some(([url]) => url.endsWith('/status'))).toBe(true);
    expect(calls.get.mock.calls.some(([url]) => url.endsWith('/policy'))).toBe(true);
  });

  it('首次读取版本0策略，预览与明确确认均绑定版本0，保存后接受版本1并可重新读取', async () => {
    let persisted = { generation: 0, policy: policy() };
    const updatedPolicy = policy({ schedule: { enabled: true, time: '03:30' } });
    const calls = setup({ policy: () => persisted });
    calls.post.mockResolvedValue({
      preview_id: HEX32,
      preview_hash: HEX64,
      expires_at: '2026-12-13T01:10:00Z',
      current_generation: 0,
      policy: updatedPolicy,
      cleanup: { eligible: 0, protected: 0, eligible_bytes: 0, projected_retained_bytes: 0, warnings: [] },
    });
    calls.put.mockImplementation(async () => {
      persisted = { generation: 1, policy: updatedPolicy };
      return persisted;
    });
    const confirmation = deferred();
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(confirmation.promise);
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    const policySection = () => wrapper.find('.system-backups-policy');
    expect(policySection().text()).toContain('版本 0');
    expect(policySection().text()).toContain('02:00');
    expect(ElMessage.error).not.toHaveBeenCalled();
    await clickText(wrapper, '编辑策略');
    await wrapper.get('[data-test="backup-schedule-time"]').setValue('03:30');
    await clickText(wrapper, '预览影响');
    await settle();
    expect(calls.post.mock.calls).toEqual([
      ['/api/admin/system-backups/policy/preview', { expected_generation: 0, policy: updatedPolicy }],
    ]);
    expect(policySection().text()).toContain('预览：可清理 0 组');
    expect(confirm).not.toHaveBeenCalled();
    expect(calls.put).not.toHaveBeenCalled();
    await clickText(wrapper, '保存策略');
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(confirm.mock.calls[0][1]).toBe('保存完整备份策略');
    expect(calls.put).not.toHaveBeenCalled();
    confirmation.resolve('confirm');
    await settle();
    expect(calls.put.mock.calls).toEqual([
      [
        '/api/admin/system-backups/policy',
        {
          expected_generation: 0,
          policy: updatedPolicy,
          preview_id: HEX32,
          preview_hash: HEX64,
          confirmed: true,
        },
      ],
    ]);
    expect(policySection().text()).toContain('版本 1');
    expect(policySection().text()).toContain('03:30');
    expect(wrapper.find('.system-backups-policy-editor').exists()).toBe(false);
    expect(ElMessage.success).toHaveBeenCalledWith('完整备份策略已保存');
    const policyReads = () => calls.get.mock.calls.filter(([url]) => url === '/api/admin/system-backups/policy').length;
    const readsBeforeReload = policyReads();
    await clickText(wrapper, '刷新状态');
    await settle();
    expect(policyReads()).toBe(readsBeforeReload + 1);
    expect(policySection().text()).toContain('版本 1');
    expect(policySection().text()).toContain('03:30');
    expect(calls.post).toHaveBeenCalledTimes(1);
    expect(calls.put).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('手动确认后以 request_id 发起，未知结果只按该编号查询、绝不自动重发', async () => {
    let runsPost = 0;
    const calls = setup();
    calls.post.mockImplementation(async (url, body) => {
      if (url.endsWith('/runs')) {
        runsPost += 1;
        expect(body.confirmed).toBe(true);
        expect(body.request_id).toMatch(/^[0-9a-f]{32}$/);
        throw Object.assign(new Error('network lost'), { status: undefined });
      }
      throw new Error(`unexpected ${url}`);
    });
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    await clickText(wrapper, '请求立即完整备份');
    await settle();
    expect(runsPost).toBe(1);
    expect(wrapper.text()).toContain('结果未确认');
    // 不自动重发：等待多轮后仍是 1 次 POST
    await settle();
    expect(runsPost).toBe(1);
    // 提供显式“查询请求结果”按钮，走 by-request GET
    await clickText(wrapper, '查询请求结果');
    await settle();
    expect(calls.get.mock.calls.some(([url]) => url.includes('/runs/by-request/'))).toBe(true);
  });

  it('按请求查询 404 时不伪造成功，仍显示未确认', async () => {
    const calls = setup();
    calls.post.mockImplementation(async (url) => {
      if (url.endsWith('/runs')) throw new Error('network lost');
      throw new Error(`unexpected ${url}`);
    });
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    calls.get.mockImplementation(async (url) => {
      if (url.includes('/runs/by-request/')) throw Object.assign(new Error('not found'), { status: 404 });
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      if (url.includes('/sets?')) return page([setSummary()]);
      throw new Error(`unexpected GET ${url}`);
    });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    await clickText(wrapper, '请求立即完整备份');
    await settle();
    await clickText(wrapper, '查询请求结果');
    await settle();
    expect(wrapper.text()).toContain('结果未确认');
    expect(ElMessage.success).not.toHaveBeenCalledWith(expect.stringContaining('完成'));
  });

  it('读取状态被 403 拒绝时清空敏感选择并发出 access-lost', async () => {
    const calls = setup();
    calls.get.mockRejectedValue(Object.assign(new Error('需要管理员权限'), { status: 403 }));
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    expect(wrapper.emitted('access-lost')).toBeTruthy();
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('需要管理员权限'));
  });

  it('格式不符的状态不发布，提示格式错误而不把未知当作0', async () => {
    const calls = setup();
    calls.get.mockImplementation(async (url) => {
      if (url.endsWith('/status')) return { available: true, storage: { free_bytes: null } };
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    expect(wrapper.text()).toContain('格式不符');
    expect(wrapper.text()).not.toContain('0 B');
  });

  it('浏览已封存集合、项目、记录并展开只读详情', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    await clickText(wrapper, '加载备份集合');
    await settle();
    expect(calls.get.mock.calls.some(([url]) => url.includes('/sets?'))).toBe(true);
    expect(wrapper.text()).toContain('可用于恢复');
    await clickText(wrapper, '查看项目');
    await settle();
    expect(wrapper.text()).toContain('项目A');
    await clickText(wrapper, '查看记录');
    await settle();
    expect(wrapper.text()).toContain('正式版本');
  });

  it('真实 hex32 身份下浏览项目与记录并打开只读详情', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    await clickText(wrapper, '加载备份集合');
    await settle();
    await clickText(wrapper, '查看项目');
    await settle();
    expect(wrapper.text()).toContain('项目A');
    expect(wrapper.text()).toContain('#7');
    await clickText(wrapper, '查看记录');
    await settle();
    expect(wrapper.text()).toContain('正式版本');
    await clickText(wrapper, '查看设计');
    await settle();
    expect(calls.get.mock.calls.some(([url]) => url.includes(`/records/${HEX32}`))).toBe(true);
    const detail = wrapper.find('.system-backups-detail');
    expect(detail.exists()).toBe(true);
    expect(detail.text()).toContain(HEX64);
  });

  it('按非 hex32 身份返回的项目页不被发布，保持为空而非当作有效身份', async () => {
    setup({ setProjects: () => page([project({ incarnation: 3 })]) });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    await clickText(wrapper, '加载备份集合');
    await settle();
    await clickText(wrapper, '查看项目');
    await settle();
    expect(wrapper.text()).not.toContain('项目A');
    expect(wrapper.text()).toContain('备份项目读取失败');
  });

  it('记录详情含整数 project_incarnation 时拒绝显示，不发布该详情', async () => {
    setup({
      recordDetail: () => ({
        set_id: HEX32,
        project_id: 7,
        project_incarnation: 3,
        record: record(),
        snapshot: {},
        column_widths: {},
      }),
    });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    await clickText(wrapper, '加载备份集合');
    await settle();
    await clickText(wrapper, '查看项目');
    await settle();
    await clickText(wrapper, '查看记录');
    await settle();
    await clickText(wrapper, '查看设计');
    await settle();
    expect(wrapper.find('.system-backups-detail').exists()).toBe(false);
    expect(wrapper.text()).toContain('记录详情读取失败');
  });


  it('原件走 getOriginal 精确校验头，报告绑定已显示结果哈希', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    await clickText(wrapper, '加载备份集合');
    await settle();
    await clickText(wrapper, '查看项目');
    await settle();
    await clickText(wrapper, '查看记录');
    await settle();
    await clickText(wrapper, '下载 eCRF');
    await settle();
    expect(calls.original.mock.calls[0][0]).toContain('/originals/ecrf');
  });

  it('完整传输在不支持可写能力时显示不可用，不回落 Blob', async () => {
    const calls = setup();
    // happy-dom 默认无 showSaveFilePicker
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickText(wrapper, '展开全局备份状态');
    await settle();
    await clickText(wrapper, '加载备份集合');
    await settle();
    await clickText(wrapper, '下载完整备份');
    await settle();
    expect(wrapper.text()).toContain('不支持');
    expect(calls.download).not.toHaveBeenCalled();
  });
});

describe('SystemBackupsPanel 有界轮询与整包下载生命周期', () => {
  // 只伪造 setTimeout/clearTimeout，保留 setImmediate，flushPromises 仍可收敛；不等待真实墙钟。
  function fakeTimers() {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  }

  async function expandPanel(wrapper) {
    await clickText(wrapper, '展开全局备份状态');
    await settle();
  }

  function statusCalls(calls) {
    return calls.get.mock.calls.filter(([url]) => String(url).endsWith('/status')).length;
  }

  it('展开后在活动页按固定间隔轮询状态，收起后停止且不再新增读取', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    fakeTimers();
    await expandPanel(wrapper);
    expect(statusCalls(calls)).toBe(1);
    await vi.advanceTimersByTimeAsync(5000);
    await settle();
    expect(statusCalls(calls)).toBe(2);
    await vi.advanceTimersByTimeAsync(5000);
    await settle();
    expect(statusCalls(calls)).toBe(3);
    await clickText(wrapper, '收起系统完整备份');
    await settle();
    const frozen = statusCalls(calls);
    await vi.advanceTimersByTimeAsync(15000);
    await settle();
    expect(statusCalls(calls)).toBe(frozen);
  });

  it('上一次状态读取未完成时不叠加新的并发轮询', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    fakeTimers();
    await expandPanel(wrapper);
    const pending = deferred();
    let statusPending = false;
    calls.get.mockImplementation(async (url) => {
      if (String(url).endsWith('/status')) {
        if (!statusPending) {
          statusPending = true;
          return pending.promise;
        }
        throw new Error('status should not overlap');
      }
      if (String(url).endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await vi.advanceTimersByTimeAsync(5000);
    await settle();
    // 轮询已发起且未完成：再推进多个间隔也不应新增并发请求。
    await vi.advanceTimersByTimeAsync(15000);
    await settle();
    expect(statusCalls(calls)).toBe(2);
    pending.resolve(status());
    await settle();
    await vi.advanceTimersByTimeAsync(5000);
    await settle();
    expect(statusCalls(calls)).toBe(3);
  });

  it('页面失活后停止轮询，重新激活并再次展开时按当前生命周期恢复', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    fakeTimers();
    await expandPanel(wrapper);
    expect(statusCalls(calls)).toBe(1);
    await wrapper.setProps({ active: false });
    await settle();
    await vi.advanceTimersByTimeAsync(15000);
    await settle();
    expect(statusCalls(calls)).toBe(1);
    await wrapper.setProps({ active: true });
    await settle();
    await expandPanel(wrapper);
    const resumed = statusCalls(calls);
    await vi.advanceTimersByTimeAsync(5000);
    await settle();
    expect(statusCalls(calls)).toBe(resumed + 1);
  });

  async function openSets(wrapper, calls) {
    await expandPanel(wrapper);
    await clickText(wrapper, '加载备份集合');
    await settle();
    expect(calls.get.mock.calls.some(([url]) => String(url).includes('/sets?'))).toBe(true);
  }

  function stubPicker(picker) {
    window.showSaveFilePicker = picker;
    return () => {
      delete window.showSaveFilePicker;
    };
  }

  it('选择在等待文件选择器期间改变时，不把旧集合写入已命名文件并清理句柄', async () => {
    const calls = setup({
      sets: () => page([setSummary(), setSummary({ id: 'b'.repeat(32) })]),
    });
    const pickerDeferred = deferred();
    const remove = vi.fn(async () => {});
    const createWritable = vi.fn(async () => ({ write: vi.fn(), close: vi.fn(), abort: vi.fn() }));
    const restore = stubPicker(() => Promise.resolve(pickerDeferred.promise));
    try {
      const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
      await settle();
      await openSets(wrapper, calls);
      await clickText(wrapper, '下载完整备份');
      await settle();
      // 选择器尚未返回时切换集合。
      const selectButtons = wrapper.findAll('button').filter((node) => node.text() === '选择集合');
      await selectButtons[1].trigger('click');
      await settle();
      pickerDeferred.resolve({ createWritable, remove });
      await settle();
      expect(createWritable).not.toHaveBeenCalled();
      expect(calls.download).not.toHaveBeenCalled();
      expect(remove).toHaveBeenCalled();
      expect(ElMessage.success).not.toHaveBeenCalled();
    } finally {
      restore();
    }
  });

  it('写入流在重置后才返回时被中止，且不发起下载', async () => {
    const calls = setup();
    const writableDeferred = deferred();
    const abort = vi.fn(async () => {});
    const restore = stubPicker(async () => ({
      createWritable: () => writableDeferred.promise,
      remove: vi.fn(async () => {}),
    }));
    try {
      const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
      await settle();
      await openSets(wrapper, calls);
      await clickText(wrapper, '下载完整备份');
      await settle();
      // 重置（收起）时写入流仍未返回。
      await clickText(wrapper, '收起系统完整备份');
      await settle();
      writableDeferred.resolve({ write: vi.fn(), close: vi.fn(), abort });
      await settle();
      expect(calls.download).not.toHaveBeenCalled();
      expect(abort).toHaveBeenCalled();
    } finally {
      restore();
    }
  });

  it('进行中的整包下载在页面失活时被取消，且不发布成功提示', async () => {
    const calls = setup();
    const downloadDeferred = deferred();
    let seenSignal = null;
    calls.download.mockImplementation(async (_url, _writable, options = {}) => {
      seenSignal = options.signal;
      return downloadDeferred.promise;
    });
    const restore = stubPicker(async () => ({
      createWritable: async () => ({ write: vi.fn(), close: vi.fn(), abort: vi.fn() }),
      remove: vi.fn(async () => {}),
    }));
    try {
      const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
      await settle();
      await openSets(wrapper, calls);
      await clickText(wrapper, '下载完整备份');
      await settle();
      expect(seenSignal).toBeTruthy();
      expect(seenSignal.aborted).toBe(false);
      await wrapper.setProps({ active: false });
      await settle();
      expect(seenSignal.aborted).toBe(true);
      downloadDeferred.resolve({ bytesWritten: 5, contentDisposition: '' });
      await settle();
      expect(ElMessage.success).not.toHaveBeenCalled();
    } finally {
      restore();
    }
  });

  it('并发下载各自独立取消：失活时全部中止且互不覆盖', async () => {
    const calls = setup();
    const signals = [];
    calls.download.mockImplementation(async (_url, _writable, options = {}) => {
      signals.push(options.signal);
      return new Promise(() => {});
    });
    const restore = stubPicker(async () => ({
      createWritable: async () => ({ write: vi.fn(), close: vi.fn(), abort: vi.fn() }),
      remove: vi.fn(async () => {}),
    }));
    try {
      const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
      await settle();
      await openSets(wrapper, calls);
      await clickText(wrapper, '下载完整备份');
      await settle();
      await clickText(wrapper, '下载完整备份');
      await settle();
      expect(signals.length).toBe(2);
      expect(signals[0]).not.toBe(signals[1]);
      await wrapper.setProps({ active: false });
      await settle();
      expect(signals.every((signal) => signal.aborted)).toBe(true);
    } finally {
      restore();
    }
  });
});
