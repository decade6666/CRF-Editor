import { afterEach, describe, it, expect, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { ElMessage, ElMessageBox, ElSwitch } from 'element-plus';
import { effectScope, ref } from 'vue';
import { api } from '../../src/composables/useApi.js';
import * as backups from '../../src/composables/useSystemBackups.js';
import { captureDownloads, deferred, settle } from './appTestHarness.js';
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

const openScopes = [];
afterEach(() => {
  for (const scope of openScopes.splice(0)) scope.stop();
});

function isolatedBackups(active = ref(true), onAccessLost = vi.fn()) {
  const scope = effectScope();
  openScopes.push(scope);
  const state = scope.run(() => backups.useSystemBackups(active, onAccessLost));
  return { scope, active, state, onAccessLost };
}

async function expandedBackups(active = ref(true), onAccessLost = vi.fn()) {
  const ctx = isolatedBackups(active, onAccessLost);
  ctx.state.toggle();
  await settle();
  return ctx;
}

async function selectedBackups(handlers = {}, onAccessLost = vi.fn()) {
  const calls = setup(handlers);
  const ctx = await expandedBackups(ref(true), onAccessLost);
  await ctx.state.loadSets();
  await ctx.state.loadSetProjects();
  ctx.state.openProject(ctx.state.projects.value[0]);
  await settle();
  return { ...ctx, calls };
}

function cleanupPreview(overrides = {}) {
  return {
    preview_id: HEX32,
    preview_hash: HEX64,
    expires_at: '2026-12-13T01:10:00Z',
    catalog_generation: 4,
    eligible: [{ id: HEX32, byte_count: 100 }],
    protected: [{ id: 'd'.repeat(32), reasons: ['latest_good'] }],
    eligible_bytes: 100,
    projected_retained_bytes: 50,
    warnings: [],
    ...overrides,
  };
}

function cleanupResult(overrides = {}) {
  return { cleanup_complete: true, removed_ids: [HEX32], residual_bytes: 0, warnings: [], ...overrides };
}

function policyPreview(overrides = {}) {
  return {
    preview_id: HEX32,
    preview_hash: HEX64,
    expires_at: '2026-12-13T01:10:00Z',
    current_generation: 1,
    policy: policy(),
    cleanup: { eligible: 1, protected: 1, eligible_bytes: 10, projected_retained_bytes: 5, warnings: [] },
    ...overrides,
  };
}

function installSavePicker(picker) {
  window.showSaveFilePicker = picker;
  return () => {
    delete window.showSaveFilePicker;
  };
}

async function openPanelSets(wrapper) {
  await clickText(wrapper, '展开全局备份状态');
  await settle();
  await clickText(wrapper, '加载备份集合');
  await settle();
}

async function openPanelRecords(wrapper) {
  await openPanelSets(wrapper);
  await clickText(wrapper, '查看项目');
  await settle();
  await clickText(wrapper, '查看记录');
  await settle();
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
    setDetail: (url) => ({ set: setSummary({ id: url.split('/').pop() }) }),
    comparison: () => ({ result_hash: HEX64 }),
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
    const comparison = match('/comparison?', () => table.comparison(url));
    if (comparison) return comparison;
    const proj = match('/projects?', () => table.setProjects(url));
    if (proj) return proj;
    const setsPage = match("/sets?", () => table.sets(url));
    if (setsPage) return setsPage;
    if (/\/sets\/[0-9a-f]{32}$/.test(url)) return table.setDetail(url);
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
  const matches = wrapper.findAll('button').filter((node) => node.text() === text);
  const button = matches.find((node) => node.attributes('disabled') === undefined) ?? matches[0];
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

describe('SystemBackupsPanel 冻结契约校验与策略纯规则', () => {
  it('策略与运行响应校验器逐项拒绝畸形字段并接受合法边界', () => {
    expect(backups.isPolicyBody(null)).toBe(false);
    expect(backups.isPolicyBody(policy({ schedule: null }))).toBe(false);
    expect(backups.isPolicyBody(policy({ age: [] }))).toBe(false);
    expect(backups.isPolicyBody(policy({ size: 'nope' }))).toBe(false);
    expect(backups.isPolicyBody(policy({ schedule: { enabled: 'yes', time: '02:00' } }))).toBe(false);
    expect(backups.isPolicyBody(policy({ schedule: { enabled: true, time: '24:00' } }))).toBe(false);
    expect(backups.isPolicyBody(policy({ age: { enabled: 1, days: 30 } }))).toBe(false);
    expect(backups.isPolicyBody(policy({ age: { enabled: true, days: 0 } }))).toBe(false);
    expect(backups.isPolicyBody(policy({ size: { enabled: 'no', bytes: null } }))).toBe(false);
    expect(backups.isPolicyBody(policy({ size: { enabled: false, bytes: 0 } }))).toBe(false);
    expect(backups.isPolicyBody(policy({ size: { enabled: true, bytes: null } }))).toBe(false);
    expect(backups.isPolicyBody(policy())).toBe(true);
    expect(backups.isPolicyBody(policy({ size: { enabled: true, bytes: 10 } }))).toBe(true);

    expect(backups.isPolicyResponse(null)).toBe(false);
    expect(backups.isPolicyResponse({ generation: -1, policy: policy() })).toBe(false);
    expect(backups.isPolicyResponse({ generation: 0, policy: null })).toBe(false);
    expect(backups.isPolicyResponse({ generation: 0, policy: policy() })).toBe(true);

    const validRun = run();
    expect(backups.isRunRecord(null)).toBe(false);
    expect(
      backups.isRunRecord(
        run({
          error: { code: 'X', detail: 'y' },
          set_id: null,
          capture_started_at: null,
          capture_completed_at: null,
          completed_at: null,
          progress: { projects_done: 0, projects_total: null },
          warnings: [{ code: 'W', detail: 'd' }],
        }),
      ),
    ).toBe(true);
    for (const malformed of [
      run({ id: 'short' }),
      run({ origin: 'other' }),
      run({ status: 'other' }),
      run({ created_at: 5 }),
      run({ capture_started_at: 5 }),
      run({ completed_at: 5 }),
      run({ set_id: 'short' }),
      run({ progress: null }),
      run({ progress: { projects_done: 0.5, projects_total: null } }),
      run({ progress: { projects_done: 0, projects_total: '3' } }),
      run({ error: 'oops' }),
      run({ error: { code: 'X' } }),
      run({ warnings: 'oops' }),
      run({ warnings: [null] }),
      run({ warnings: [{ code: 1, detail: 'd' }] }),
      run({ warnings: [{ code: 'W', detail: 2 }] }),
    ]) {
      expect(backups.isRunRecord(malformed)).toBe(false);
    }

    expect(backups.isRunResult(null)).toBe(false);
    expect(backups.isRunResult({ run_id: 'short', status: 'complete' })).toBe(false);
    expect(backups.isRunResult({ run_id: HEX32, status: 'made-up' })).toBe(false);
    expect(backups.isRunResult({ run_id: HEX32, status: 'accepted' })).toBe(true);

    const unknownStorage = {
      ...status().storage,
      free_bytes: null,
      same_device: null,
      c6_reserve_bytes: null,
    };
    expect(
      backups.isStatusResponse(
        status({
          active_run: run(),
          last_outcome: null,
          next_due: null,
          clock_warning: 'clock held',
          storage: unknownStorage,
          warnings: [{ code: 'W', detail: 'd' }],
        }),
      ),
    ).toBe(true);
    for (const malformed of [
      null,
      status({ available: 'yes' }),
      status({ busy: 1 }),
      status({ active_run: 'nope' }),
      status({ last_outcome: { id: 'short' } }),
      status({ next_due: 'nope' }),
      status({ next_due: { local_date: 1, time: '02:00', zone: 'CST', offset_minutes: 0 } }),
      status({ next_due: { local_date: '2026-12-14', time: '24:00', zone: 'CST', offset_minutes: 0 } }),
      status({ next_due: { local_date: '2026-12-14', time: '02:00', zone: 1, offset_minutes: 0 } }),
      status({ next_due: { local_date: '2026-12-14', time: '02:00', zone: 'CST', offset_minutes: 0.5 } }),
      status({ observed_zone: 1 }),
      status({ offset_minutes: '480' }),
      status({ clock_warning: 5 }),
      status({ storage: null }),
      status({ storage: { ...status().storage, retained_bytes: null } }),
      status({ storage: { ...status().storage, same_device: 'yes' } }),
      status({ storage: { ...status().storage, free_bytes: -1 } }),
      status({ warnings: null }),
    ]) {
      expect(backups.isStatusResponse(malformed)).toBe(false);
    }

    expect(backups.isPaged(null, backups.isRunRecord)).toBe(false);
    expect(backups.isPaged({ items: 'nope', total: 0, page: 1, limit: 20 }, backups.isRunRecord)).toBe(false);
    expect(backups.isPaged({ items: [], total: -1, page: 1, limit: 20 }, backups.isRunRecord)).toBe(false);
    expect(backups.isPaged({ items: [], total: 0, page: 0, limit: 20 }, backups.isRunRecord)).toBe(false);
    expect(backups.isPaged({ items: [], total: 0, page: 1, limit: 0 }, backups.isRunRecord)).toBe(false);
    expect(backups.isPaged({ items: [], total: 0, page: 1, limit: 101 }, backups.isRunRecord)).toBe(false);
    expect(backups.isPaged({ items: [], total: 0, page: 1, limit: 1.5 }, backups.isRunRecord)).toBe(false);
    expect(backups.isPaged({ items: [{}], total: 1, page: 1, limit: 20 }, backups.isRunRecord)).toBe(false);
    expect(backups.isPaged({ items: [run()], total: 1, page: 1, limit: 20 }, backups.isRunRecord)).toBe(true);
  });

  it('集合、项目、记录与清理预览/结果的校验器区分未知与无效值', () => {
    expect(backups.isSetSummary(null)).toBe(false);
    expect(backups.isSetSummary(setSummary({ completed_at: null }))).toBe(true);
    for (const malformed of [
      setSummary({ id: 'short' }),
      setSummary({ run_id: 'short' }),
      setSummary({ origin: 'other' }),
      setSummary({ captured_at: 5 }),
      setSummary({ completed_at: 5 }),
      setSummary({ byte_count: -1 }),
      setSummary({ project_count: 1.5 }),
      setSummary({ active_project_count: null }),
      setSummary({ manifest_sha256: 'bad' }),
      setSummary({ usable: 'yes' }),
      setSummary({ protected_reasons: 'none' }),
      setSummary({ protected_reasons: [1] }),
      setSummary({ cleanup_complete: 'yes' }),
    ]) {
      expect(backups.isSetSummary(malformed)).toBe(false);
    }

    expect(backups.isSetProject(null)).toBe(false);
    for (const malformed of [
      project({ project_id: 0 }),
      project({ name: 5 }),
      project({ deleted: 'no' }),
      project({ incarnation: 'short' }),
      project({ records_count: -1 }),
    ]) {
      expect(backups.isSetProject(malformed)).toBe(false);
    }
    expect(backups.isSetProject(project())).toBe(true);

    expect(backups.isHistoryRecordInfo(null)).toBe(false);
    expect(backups.isHistoryRecordInfo(record({ layout_hash: null, asset_hash: 'd'.repeat(64) }))).toBe(true);
    for (const malformed of [
      record({ id: '' }),
      record({ label: 5 }),
      record({ created_at: null }),
      record({ content_hash: 'bad' }),
      record({ kind: 'live' }),
      record({ origin: 'automatic' }),
      record({ storage_source: 'other' }),
      record({ capabilities: null }),
      record({ layout_hash: 'bad' }),
      record({ layout_mode: 'manual' }),
      record({ asset_hash: 'bad' }),
      record({ artifacts: null }),
      record({ artifacts: [null] }),
      record({ artifacts: [{ kind: 'other', byte_count: 1, sha256: HEX64 }] }),
      record({ artifacts: [{ kind: 'ecrf', byte_count: -1, sha256: HEX64 }] }),
      record({ artifacts: [{ kind: 'ecrf', byte_count: 1, sha256: 'bad' }] }),
    ]) {
      expect(backups.isHistoryRecordInfo(malformed)).toBe(false);
    }

    const detail = {
      set_id: HEX32,
      project_id: 7,
      project_incarnation: HEX32,
      record: record(),
      snapshot: {},
      column_widths: {},
    };
    expect(backups.isRecordDetail(null)).toBe(false);
    expect(backups.isRecordDetail(detail)).toBe(true);
    for (const malformed of [
      { ...detail, project_id: 0 },
      { ...detail, record: null },
      { ...detail, snapshot: [] },
      { ...detail, column_widths: null },
    ]) {
      expect(backups.isRecordDetail(malformed)).toBe(false);
    }

    const preview = cleanupPreview();
    expect(backups.isCleanupPreview(preview)).toBe(true);
    expect(backups.isCleanupPreview(cleanupPreview({ warnings: [{ code: 'W', detail: 'd' }] }))).toBe(true);
    for (const malformed of [
      null,
      cleanupPreview({ preview_id: 'short' }),
      cleanupPreview({ preview_hash: 'bad' }),
      cleanupPreview({ expires_at: 5 }),
      cleanupPreview({ catalog_generation: -1 }),
      cleanupPreview({ eligible_bytes: -1 }),
      cleanupPreview({ projected_retained_bytes: null }),
      cleanupPreview({ eligible: 'none' }),
      cleanupPreview({ eligible: [null] }),
      cleanupPreview({ eligible: [{ id: 'short', byte_count: 1 }] }),
      cleanupPreview({ eligible: [{ id: HEX32, byte_count: -1 }] }),
      cleanupPreview({ protected: 'none' }),
      cleanupPreview({ protected: [null] }),
      cleanupPreview({ protected: [{ id: 'short', reasons: [] }] }),
      cleanupPreview({ protected: [{ id: HEX32, reasons: 'none' }] }),
      cleanupPreview({ protected: [{ id: HEX32, reasons: [1] }] }),
      cleanupPreview({ warnings: null }),
    ]) {
      expect(backups.isCleanupPreview(malformed)).toBe(false);
    }

    const policyResult = policyPreview();
    expect(backups.isPolicyPreview(policyResult)).toBe(true);
    for (const malformed of [
      null,
      policyPreview({ preview_id: 'short' }),
      policyPreview({ preview_hash: 'bad' }),
      policyPreview({ expires_at: 5 }),
      policyPreview({ current_generation: -1 }),
      policyPreview({ policy: null }),
      policyPreview({ cleanup: null }),
      policyPreview({
        cleanup: {
          eligible: -1,
          protected: 1,
          eligible_bytes: 1,
          projected_retained_bytes: 1,
          warnings: [],
        },
      }),
      policyPreview({
        cleanup: {
          eligible: 1,
          protected: -1,
          eligible_bytes: 1,
          projected_retained_bytes: 1,
          warnings: [],
        },
      }),
      policyPreview({
        cleanup: {
          eligible: 1,
          protected: 1,
          eligible_bytes: -1,
          projected_retained_bytes: 1,
          warnings: [],
        },
      }),
      policyPreview({
        cleanup: {
          eligible: 1,
          protected: 1,
          eligible_bytes: 1,
          projected_retained_bytes: -1,
          warnings: [],
        },
      }),
      policyPreview({
        cleanup: {
          eligible: 1,
          protected: 1,
          eligible_bytes: 1,
          projected_retained_bytes: 1,
          warnings: null,
        },
      }),
    ]) {
      expect(backups.isPolicyPreview(malformed)).toBe(false);
    }

    const result = cleanupResult();
    expect(backups.isCleanupResult(result)).toBe(true);
    expect(backups.isCleanupResult(cleanupResult({ warnings: [{ code: 'W', detail: 'd' }] }))).toBe(true);
    for (const malformed of [
      null,
      cleanupResult({ cleanup_complete: 'yes' }),
      cleanupResult({ residual_bytes: -1 }),
      cleanupResult({ removed_ids: 'none' }),
      cleanupResult({ removed_ids: ['short'] }),
      cleanupResult({ warnings: null }),
    ]) {
      expect(backups.isCleanupResult(malformed)).toBe(false);
    }
  });

  it('策略表单往返、同策略比较与失败分类覆盖默认和边界输入', () => {
    expect(backups.failureText(null)).toBe('请求失败');
    expect(backups.failureText({})).toBe('请求失败');
    expect(backups.failureText({ message: 'boom' })).toBe('boom');
    expect(backups.isAccessLoss(null)).toBe(false);
    expect(backups.isAccessLoss({ status: 403 })).toBe(true);
    expect(backups.isDefiniteRefusal({ status: 200 })).toBe(false);
    expect(backups.isDefiniteRefusal({ status: 400 })).toBe(true);
    expect(backups.isDefiniteRefusal({ status: 499 })).toBe(true);
    expect(backups.isDefiniteRefusal({ status: 500 })).toBe(false);
    expect(backups.isDefiniteRefusal({})).toBe(false);

    const form = backups.policyFormFrom(policy({ size: { enabled: false, bytes: 4096 } }));
    expect(form).toEqual({
      scheduleEnabled: true,
      scheduleTime: '02:00',
      ageEnabled: true,
      ageDays: '30',
      sizeEnabled: false,
      sizeBytes: '4096',
    });
    expect(backups.policyFormFrom(policy()).sizeBytes).toBe('');

    const body = backups.policyRequestBodyFrom({ ...form, scheduleEnabled: false, ageEnabled: false, sizeEnabled: true });
    expect(body.errors).toEqual([]);
    expect(body.body).toEqual({
      schedule: { enabled: false, time: '02:00' },
      age: { enabled: false, days: 30 },
      size: { enabled: true, bytes: 4096 },
    });
    expect(backups.policyRequestBodyFrom({ ...form, sizeBytes: null }).body.size.bytes).toBeNull();
    expect(backups.policyRequestBodyFrom({ ...form, sizeBytes: ' 77 ' }).body.size.bytes).toBe(77);

    for (const invalid of [
      { ...form, scheduleTime: '2:00' },
      { ...form, ageDays: '0' },
      { ...form, ageDays: '1.5' },
      { ...form, ageDays: '9007199254740992' },
      { ...form, sizeBytes: '0' },
      { ...form, sizeBytes: 'abc' },
      { ...form, sizeBytes: '9007199254740992' },
      { ...form, sizeBytes: '', sizeEnabled: true },
      { ...form, scheduleTime: '25:00', ageDays: '0', sizeBytes: 'abc', sizeEnabled: true },
    ]) {
      const result = backups.policyRequestBodyFrom(invalid);
      expect(result.body).toBeNull();
      expect(result.errors.length).toBeGreaterThan(0);
    }

    const left = policy({ size: { enabled: false, bytes: null } });
    expect(backups.samePolicyBody(left, policy({ size: { enabled: false, bytes: null } }))).toBe(true);
    expect(
      backups.samePolicyBody(left, policy({ schedule: { enabled: false, time: '02:00' }, size: { enabled: false, bytes: null } })),
    ).toBe(false);
    expect(
      backups.samePolicyBody(left, policy({ schedule: { enabled: true, time: '03:00' }, size: { enabled: false, bytes: null } })),
    ).toBe(false);
    expect(
      backups.samePolicyBody(left, policy({ age: { enabled: false, days: 30 }, size: { enabled: false, bytes: null } })),
    ).toBe(false);
    expect(
      backups.samePolicyBody(left, policy({ age: { enabled: true, days: 31 }, size: { enabled: false, bytes: null } })),
    ).toBe(false);
    expect(
      backups.samePolicyBody(left, policy({ size: { enabled: true, bytes: null } })),
    ).toBe(false);
    expect(
      backups.samePolicyBody(left, policy({ size: { enabled: false, bytes: 10 } })),
    ).toBe(false);
  });
});

describe('SystemBackups 组合函数有界读取、会话与手动请求', () => {
  it('未展开时读取状态/集合/记录直接返回；展开后静默会话变化会重置且不发送新请求', async () => {
    const calls = setup();
    const { active, state, onAccessLost } = isolatedBackups(ref(true));
    await state.loadStatus();
    expect(calls.get).not.toHaveBeenCalled();
    await state.loadSets();
    await state.loadRecords();
    await state.openRecord(record());
    await state.downloadOriginal(record(), 'ecrf');
    await state.compare();
    expect(calls.get).not.toHaveBeenCalled();
    expect(calls.original).not.toHaveBeenCalled();
    state.toggle();
    await settle();
    expect(state.expanded.value).toBe(true);
    expect(state.status.value?.available).toBe(true);
    const reads = calls.get.mock.calls.length;
    localStorage.setItem('crf_token', 'rotated-backup-session');
    await state.loadSets();
    expect(state.expanded.value).toBe(false);
    expect(calls.get.mock.calls.length).toBe(reads);
    expect(onAccessLost).not.toHaveBeenCalled();
    expect(state.error.value).toBe('');
    expect(active.value).toBe(true);
  });

  it('静默会话变化在 loadStatus 入口被检测并重置，不读取新状态也不发错误提示', async () => {
    const calls = setup();
    const { state } = await expandedBackups();
    const reads = calls.get.mock.calls.length;
    localStorage.setItem('crf_token', 'rotated-status-session');
    await state.loadStatus({ silent: true });
    expect(state.expanded.value).toBe(false);
    expect(state.status.value).toBe(null);
    expect(calls.get.mock.calls.length).toBe(reads);
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('认证失效事件清空状态；无关 storage 键不触发重置', async () => {
    const calls = setup();
    const { state, active } = await expandedBackups();
    await state.loadSets();
    expect(state.sets.value).toHaveLength(1);
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_theme', newValue: 'dark' }));
    await settle();
    expect(state.expanded.value).toBe(true);
    expect(state.sets.value).toHaveLength(1);
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    await settle();
    expect(state.expanded.value).toBe(false);
    expect(state.sets.value).toEqual([]);
    expect(active.value).toBe(true);
    active.value = false;
    await settle();
    expect(calls.get.mock.calls.length).toBeGreaterThan(0);
  });

  it('默认的访问丢失回调可安全执行；401/403 状态或策略读取会清空并通知宿主', async () => {
    const scope = effectScope();
    openScopes.push(scope);
    const active = ref(true);
    const state = scope.run(() => backups.useSystemBackups(active));
    const calls = setup();
    calls.get.mockRejectedValue(Object.assign(new Error('需要管理员'), { status: 401 }));
    state.toggle();
    await settle();
    expect(state.expanded.value).toBe(false);
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('系统备份状态读取被拒绝：需要管理员'));

    calls.get.mockImplementation(async (url) => {
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      if (url.endsWith('/status')) return status();
      throw new Error(`unexpected GET ${url}`);
    });
    state.toggle();
    await settle();
    expect(state.status.value?.available).toBe(true);
    calls.get.mockImplementation(async (url) => {
      if (url.endsWith('/policy')) return { policy: 'bad' };
      if (url.endsWith('/status')) return status();
      throw new Error(`unexpected GET ${url}`);
    });
    await state.loadStatus();
    expect(state.error.value).toBe('系统备份状态读取失败：系统备份策略格式不符，未更新显示');
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('策略格式不符'));
  });

  it('静默轮询失败只记录错误，不显示错误提示；状态失效的迟到响应不发布', async () => {
    const calls = setup();
    const { state } = await expandedBackups();
    calls.get.mockRejectedValue(Object.assign(new Error('暂时不可用'), { status: 503 }));
    await state.loadStatus({ silent: true });
    expect(state.error.value).toBe('系统备份状态读取失败：暂时不可用');
    expect(ElMessage.error).not.toHaveBeenCalled();
    const delayed = deferred();
    calls.get.mockImplementation(async (url) => {
      if (url.endsWith('/status')) return delayed.promise;
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    const reading = state.loadStatus({ silent: true });
    await settle();
    state.toggle();
    delayed.resolve(status({ observed_zone: 'LATE' }));
    await reading;
    expect(state.expanded.value).toBe(false);
    expect(state.status.value).toBe(null);
    expect(state.error.value).toBe('');
  });

  it('手动备份确认取消时不发送请求；失效页面、已展开未确认和忙碌守卫均阻断', async () => {
    const calls = setup();
    const { active, state } = isolatedBackups(ref(true));
    await state.requestManualBackup();
    expect(calls.post).not.toHaveBeenCalled();
    const inactive = isolatedBackups(ref(false));
    inactive.state.toggle();
    await settle();
    expect(inactive.state.expanded.value).toBe(false);
    await inactive.state.requestManualBackup();
    expect(calls.post).not.toHaveBeenCalled();

    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    state.toggle();
    await settle();
    await state.requestManualBackup();
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(calls.post).not.toHaveBeenCalled();
    active.value = false;
    await settle();
    await state.requestManualBackup();
    expect(calls.post).not.toHaveBeenCalled();
  });

  it('确认期间页面被重置时提示未发送且保留取消语义', async () => {
    const calls = setup();
    const confirmation = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(confirmation.promise);
    const { state } = await expandedBackups();
    const pending = state.requestManualBackup();
    await settle();
    state.toggle();
    confirmation.resolve('confirm');
    await pending;
    expect(ElMessage.warning).toHaveBeenCalledWith('确认期间本页已切换或重置，备份请求未发送');
    expect(calls.post).not.toHaveBeenCalled();
  });

  it('手工备份成功后发布运行编号与状态并刷新状态；忙碌时不并发重发', async () => {
    const calls = setup();
    const approval = deferred();
    const response = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(approval.promise);
    calls.post.mockReturnValueOnce(response.promise);
    const { state } = await expandedBackups();
    const readsBefore = calls.get.mock.calls.filter(([url]) => url.endsWith('/status')).length;
    const pending = state.requestManualBackup();
    await settle();
    expect(calls.post).not.toHaveBeenCalled();
    approval.resolve('confirm');
    await settle();
    expect(calls.post).toHaveBeenCalledTimes(1);
    expect(state.manualBusy.value).toBe(true);
    await state.requestManualBackup();
    expect(ElMessageBox.confirm).toHaveBeenCalledTimes(1);
    expect(calls.post).toHaveBeenCalledTimes(1);
    response.resolve({ run_id: HEX32, status: 'accepted' });
    await pending;
    await settle();
    expect(calls.post.mock.calls[0]).toEqual([
      '/api/admin/system-backups/runs',
      { request_id: expect.stringMatching(/^[0-9a-f]{32}$/), confirmed: true },
    ]);
    expect(state.manualRunId.value).toBe(HEX32);
    expect(state.manualStatus.value).toBe('accepted');
    expect(state.manualBusy.value).toBe(false);
    expect(state.manualUnknown.value).toBe(false);
    expect(ElMessage.success).toHaveBeenCalledWith('已受理完整备份请求');
    const readsAfter = calls.get.mock.calls.filter(([url]) => url.endsWith('/status')).length;
    expect(readsAfter).toBe(readsBefore + 1);
  });

  it('手动备份明确拒绝（4xx）显示未受理；响应格式不符或 5xx 记为未确认且不自动重试', async () => {
    const calls = setup();
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const { state } = await expandedBackups();
    calls.post.mockRejectedValueOnce(Object.assign(new Error('已有备份进行中'), { status: 409 }));
    await state.requestManualBackup();
    expect(state.error.value).toBe('备份请求未受理：已有备份进行中');
    expect(ElMessage.error).toHaveBeenCalledWith('备份请求未受理：已有备份进行中');
    expect(state.manualUnknown.value).toBe(false);
    expect(state.manualBusy.value).toBe(false);

    calls.post.mockResolvedValueOnce({});
    await state.requestManualBackup();
    expect(state.manualUnknown.value).toBe(true);
    expect(state.manualRunId.value).toBe('');
    expect(ElMessage.warning).toHaveBeenCalledWith(
      '备份请求结果未确认，页面不会自动重试；请点击「查询请求结果」核对',
    );
    expect(state.manualRequestId.value).toMatch(/^[0-9a-f]{32}$/);
    const requestId = state.manualRequestId.value;
    await settle();
    const runPosts = calls.post.mock.calls.filter(([url]) => url.endsWith('/runs'));
    expect(runPosts).toHaveLength(2);
    expect(runPosts.every(([, body]) => body.confirmed === true && /^[0-9a-f]{32}$/.test(body.request_id))).toBe(true);
    expect(runPosts[1][1].request_id).toBe(requestId);
  });

  it('手动备份被 403 拒绝时清空状态、发出 access-lost 并提示', async () => {
    const calls = setup();
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const { state, onAccessLost } = await expandedBackups();
    calls.post.mockRejectedValue(Object.assign(new Error('需要管理员权限'), { status: 403 }));
    await state.requestManualBackup();
    expect(state.expanded.value).toBe(false);
    expect(state.manualBusy.value).toBe(false);
    expect(onAccessLost).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).toHaveBeenCalledWith('备份请求被拒绝：需要管理员权限');
  });

  it('按请求编号查询成功会清除未确认标记并刷新状态；无编号或缺页面时不查询', async () => {
    const calls = setup();
    const { state } = await expandedBackups();
    await state.lookupRequest();
    expect(calls.get.mock.calls.some(([url]) => url.includes('/runs/by-request/'))).toBe(false);
    state.manualRequestId.value = REQUEST;
    await state.lookupRequest();
    expect(calls.get.mock.calls.some(([url]) => url === `/api/admin/system-backups/runs/by-request/${REQUEST}`)).toBe(
      true,
    );
    expect(state.manualUnknown.value).toBe(false);
    expect(state.manualRunId.value).toBe(HEX32);
    expect(state.manualStatus.value).toBe('complete');
    expect(ElMessage.success).toHaveBeenCalledWith('已按编号查询到备份请求');
    expect(calls.get.mock.calls.filter(([url]) => url.endsWith('/status')).length).toBeGreaterThanOrEqual(2);
  });

  it('按请求查询 404 保留未确认并报错；5xx 显示警告；格式不符仍为未确认', async () => {
    const calls = setup();
    const { state } = await expandedBackups();
    state.manualRequestId.value = REQUEST;
    calls.get.mockImplementation(async (url) => {
      if (url.includes('/runs/by-request/')) throw Object.assign(new Error('not found'), { status: 404 });
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.lookupRequest();
    expect(state.manualUnknown.value).toBe(true);
    expect(state.error.value).toBe('未按该请求编号查到记录，结果仍未确认，页面不会自动重发');
    expect(ElMessage.error).toHaveBeenCalledWith('未按该请求编号查到记录，结果仍未确认，页面不会自动重发');

    calls.get.mockImplementation(async (url) => {
      if (url.includes('/runs/by-request/')) throw Object.assign(new Error('网关超时'), { status: 504 });
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.lookupRequest();
    expect(state.manualUnknown.value).toBe(true);
    expect(ElMessage.warning).toHaveBeenCalledWith('查询失败，结果仍未确认：网关超时');

    calls.get.mockImplementation(async (url) => {
      if (url.includes('/runs/by-request/')) return { run_id: 'bad', status: 'complete' };
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.lookupRequest();
    expect(state.manualUnknown.value).toBe(true);
    expect(state.manualBusy.value).toBe(false);
    expect(ElMessage.warning).toHaveBeenCalledWith('查询失败，结果仍未确认：请求结果格式不符');
  });

  it('按请求查询被 403 拒绝时清空并通知宿主', async () => {
    const calls = setup();
    const { state, onAccessLost } = await expandedBackups();
    state.manualRequestId.value = REQUEST;
    calls.get.mockImplementation(async (url) => {
      if (url.includes('/runs/by-request/')) throw Object.assign(new Error('权限失效'), { status: 403 });
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.lookupRequest();
    expect(state.expanded.value).toBe(false);
    expect(onAccessLost).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).toHaveBeenCalledWith('请求结果查询被拒绝：权限失效');
  });
});

describe('SystemBackups 集合/项目/记录目录与分页', () => {
  it('集合分页携带 page/limit，首个集合自动打开；收起/失活/缺页面与格式不符守卫', async () => {
    const calls = setup({
      sets: (url) => {
        if (url.includes('page=2')) return page([setSummary({ id: 'b'.repeat(32) })], { page: 2, total: 25 });
        return page([setSummary()], { total: 25 });
      },
    });
    const { state, active } = await expandedBackups();
    await state.loadSets(2);
    expect(calls.get.mock.calls.some(([url]) => url === '/api/admin/system-backups/sets?page=2&limit=20')).toBe(true);
    expect(state.setsPage.value).toBe(2);
    expect(state.setsTotal.value).toBe(25);
    expect(state.sets.value[0].id).toBe('b'.repeat(32));
    expect(state.selectedSet.value.id).toBe('b'.repeat(32));
    const firstPageReads = calls.get.mock.calls.filter(([url]) => url.includes('/sets?page=1')).length;
    active.value = false;
    await settle();
    expect(state.expanded.value).toBe(false);
    await state.loadSets(1);
    expect(calls.get.mock.calls.filter(([url]) => url.includes('/sets?page=1')).length).toBe(firstPageReads);
    active.value = true;
    await state.loadSets(1);
    expect(state.expanded.value).toBe(false);
    expect(calls.get.mock.calls.filter(([url]) => url.includes('/sets?page=1')).length).toBe(firstPageReads);
  });

  it('集合列表为空时不自动打开集合；格式不符拒绝发布列表；403 清空并通知宿主', async () => {
    const calls = setup({ sets: () => page([]) });
    const { state, onAccessLost } = await expandedBackups();
    await state.loadSets();
    expect(state.sets.value).toEqual([]);
    expect(state.selectedSet.value).toBe(null);
    expect(calls.get.mock.calls.some(([url]) => /\/sets\/[0-9a-f]{32}$/.test(url))).toBe(false);
    calls.get.mockImplementation(async (url) => {
      if (url.includes('/sets?')) return { items: null, total: 0, page: 1, limit: 20 };
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.loadSets();
    expect(state.sets.value).toEqual([]);
    expect(state.error.value).toBe('备份集合读取失败：备份集合格式不符，未更新列表');
    expect(ElMessage.error).toHaveBeenCalledWith('备份集合读取失败：备份集合格式不符，未更新列表');
    calls.get.mockImplementation(async (url) => {
      if (url.includes('/sets?')) throw Object.assign(new Error('需要管理员权限'), { status: 403 });
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.loadSets();
    expect(state.expanded.value).toBe(false);
    expect(onAccessLost).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).toHaveBeenCalledWith('备份集合读取被拒绝：需要管理员权限');
  });

  it('集合详情不匹配置于错误且保留旧选择；403 清空并通知宿主', async () => {
    const calls = setup({
      sets: () => page([setSummary(), setSummary({ id: 'b'.repeat(32) })]),
    });
    const { state, onAccessLost } = await expandedBackups();
    await state.loadSets();
    expect(state.selectedSet.value.id).toBe(HEX32);
    calls.get.mockImplementation(async (url) => {
      if (/\/sets\/[0-9a-f]{32}$/.test(url)) return { set: setSummary({ id: 'f'.repeat(32) }) };
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.openSet('b'.repeat(32));
    expect(state.error.value).toBe('备份集合详情读取失败：备份集合详情与所选不一致，未更新');
    expect(state.selectedSet.value.id).toBe(HEX32);
    calls.get.mockImplementation(async (url) => {
      if (/\/sets\/[0-9a-f]{32}$/.test(url)) throw Object.assign(new Error('权限丢失'), { status: 403 });
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.openSet('b'.repeat(32));
    expect(state.expanded.value).toBe(false);
    expect(onAccessLost).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).toHaveBeenCalledWith('备份集合详情读取被拒绝：权限丢失');
  });

  it('项目页与记录页按页码读取、格式不符与 403 失败语义', async () => {
    const calls = setup();
    const { state, onAccessLost } = await expandedBackups();
    await state.loadSets();
    calls.get.mockImplementation(async (url) => {
      if (url.includes('/projects?page=2')) return page([project({ project_id: 9, name: '项目B' })], { page: 2, total: 25 });
      if (url.includes('/projects?')) return page([project()]);
      if (/\/sets\/[0-9a-f]{32}$/.test(url)) return { set: setSummary() };
      if (url.includes('/records?')) return page([record()], { page: 2, total: 25 });
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.loadSetProjects(2);
    expect(calls.get.mock.calls.some(([url]) => url.includes('/projects?page=2&limit=20'))).toBe(true);
    expect(state.projectsPage.value).toBe(2);
    expect(state.selectedProject.value).toBe(null);
    state.openProject(state.projects.value[0]);
    await settle();
    await state.loadRecords(2);
    expect(calls.get.mock.calls.some(([url]) => url.includes('/records?page=2&limit=20'))).toBe(true);
    expect(state.recordsPage.value).toBe(2);
    calls.get.mockImplementation(async (url) => {
      if (url.includes('/records?')) return { items: 'bad', total: 1, page: 1, limit: 20 };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.loadRecords();
    expect(state.error.value).toBe('备份记录读取失败：备份记录格式不符，未更新列表');
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('记录格式不符'));
    calls.get.mockImplementation(async (url) => {
      if (url.includes('/projects?')) throw Object.assign(new Error('项目权限丢失'), { status: 401 });
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.loadSetProjects();
    expect(state.expanded.value).toBe(false);
    expect(onAccessLost).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).toHaveBeenCalledWith('备份项目读取被拒绝：项目权限丢失');
  });

  it('未选择集合时项目/记录/比较/下载不请求；记录读取 403 清空并通知宿主', async () => {
    const calls = setup();
    const { state, onAccessLost } = await expandedBackups();
    await state.loadSetProjects();
    state.openProject(project());
    await settle();
    await state.loadRecords();
    await state.openRecord(record());
    await state.downloadOriginal(record(), 'ecrf');
    await state.compare();
    expect(calls.get.mock.calls.some(([url]) => url.includes('/projects?'))).toBe(false);
    expect(state.selectedProject.value.project_id).toBe(7);
    await state.loadSets();
    await state.loadSetProjects();
    state.openProject(state.projects.value[0]);
    await settle();
    calls.get.mockImplementation(async (url) => {
      if (url.includes('/records?')) throw Object.assign(new Error('记录权限丢失'), { status: 403 });
      if (url.endsWith('/status')) return status();
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      throw new Error(`unexpected GET ${url}`);
    });
    await state.loadRecords();
    expect(state.expanded.value).toBe(false);
    expect(onAccessLost).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).toHaveBeenCalledWith('备份记录读取被拒绝：记录权限丢失');
  });

  it('未选择项目时记录/原件的入口守卫不请求；边界用例直接验证组合函数前置条件', async () => {
    const calls = setup();
    const { state } = await expandedBackups();
    state.selectedSet.value = setSummary();
    await state.openRecord(record());
    await state.downloadOriginal(record(), 'acrf');
    expect(calls.get.mock.calls.some(([url]) => url.includes('/records'))).toBe(false);
    expect(calls.original).not.toHaveBeenCalled();
    expect(state.selectedRecord.value).toBe(null);
  });
});

describe('SystemBackups 原件、比较与修订摘要', () => {
  it('原件下载校验索引和响应哈希/字节数后创建并回收临时下载地址，拒绝不匹配与失败', async () => {
    const { state, onAccessLost, calls } = await selectedBackups();
    const files = captureDownloads();
    const row = state.records.value[0];
    calls.original.mockResolvedValue({ blob: new Blob(['12345678']), sha256: HEX64 });
    await state.downloadOriginal(row, 'acrf');
    expect(calls.original).toHaveBeenCalledWith(`${backups.SYSTEM_BACKUPS_BASE}/sets/${HEX32}/projects/7/records/${row.id}/originals/acrf`);
    expect(files.clicks).toEqual([
      { href: 'blob:crf-download', download: `system-backup-${row.id}-acrf.docx`, attached: false },
    ]);
    expect(files.revoke).toHaveBeenCalledWith('blob:crf-download');
    expect(ElMessage.error).not.toHaveBeenCalled();

    files.create.mockClear();
    calls.original.mockResolvedValueOnce({ blob: new Blob(['12345678']), sha256: 'f'.repeat(64) });
    await state.downloadOriginal(row, 'acrf');
    expect(state.error.value).toBe('原件下载失败：原件与当前索引不一致，未下载文件');
    expect(files.create).not.toHaveBeenCalled();
    expect(ElMessage.error).toHaveBeenCalledWith('原件下载失败：原件与当前索引不一致，未下载文件');

    calls.original.mockResolvedValueOnce({ blob: new Blob(['short']), sha256: HEX64 });
    await state.downloadOriginal(row, 'acrf');
    expect(state.error.value).toBe('原件下载失败：原件与当前索引不一致，未下载文件');
    expect(files.create).not.toHaveBeenCalled();

    calls.original.mockResolvedValueOnce({ blob: new Blob(['12345678']), sha256: 'g'.repeat(64) });
    await state.downloadOriginal({ ...row, artifacts: null }, 'acrf');
    expect(state.error.value).toBe('原件下载失败：原件与当前索引不一致，未下载文件');

    calls.original.mockRejectedValueOnce(Object.assign(new Error(), { status: 500 }));
    await state.downloadOriginal(row, 'acrf');
    expect(state.error.value).toBe('原件下载失败：请求失败');
    expect(ElMessage.error).toHaveBeenCalledWith('原件下载失败：请求失败');
    expect(onAccessLost).not.toHaveBeenCalled();
  });

  it('原件响应在收起后才返回时不创建下载链接', async () => {
    const { state, calls } = await selectedBackups();
    const delayed = deferred();
    const files = captureDownloads();
    calls.original.mockReturnValue(delayed.promise);
    const pending = state.downloadOriginal(state.records.value[0], 'ecrf');
    await settle();
    state.toggle();
    delayed.resolve({ blob: new Blob(['12345678']), sha256: HEX64 });
    await pending;
    expect(files.create).not.toHaveBeenCalled();
    expect(state.expanded.value).toBe(false);
  });

  it('比较请求绑定前后记录与可选筛选，加载中禁止重复提交，成功后显示结果哈希并允许下载摘要', async () => {
    const { state, calls } = await selectedBackups();
    state.beforeId.value = HEX32;
    state.afterId.value = REQUEST;
    expect(state.canCompare.value).toBe(true);
    const pending = deferred();
    calls.get.mockImplementationOnce(() => pending.promise);
    const comparison = state.compare(12, 'layout');
    await settle();
    expect(state.comparisonLoading.value).toBe(true);
    await state.compare();
    expect(calls.get.mock.calls.filter(([url]) => url.includes('/comparison?')).length).toBe(1);
    pending.resolve({ result_hash: HEX64 });
    await comparison;
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.comparison.value).toEqual({ result_hash: HEX64 });
    const url = calls.get.mock.calls.find(([u]) => u.includes('/comparison?'))[0];
    expect(url).toContain(`/sets/${HEX32}/projects/7/comparison?`);
    expect(url).toContain(`before_id=${HEX32}`);
    expect(url).toContain(`after_id=${REQUEST}`);
    expect(url).toContain('form_id=12');
    expect(url).toContain('category=layout');
    expect(state.error.value).toBe('');

    const files = captureDownloads();
    calls.original.mockResolvedValue({
      blob: new Blob(['report']),
      sha256: '9'.repeat(64),
    });
    await state.downloadReport();
    expect(calls.original).toHaveBeenCalledWith(
      `/api/admin/system-backups/sets/${HEX32}/projects/7/comparison/report?before_id=${HEX32}&after_id=${REQUEST}&result_hash=${HEX64}`,
    );
    expect(files.clicks).toEqual([
      { href: 'blob:crf-download', download: 'system-backup-comparison.docx', attached: false },
    ]);
    expect(files.revoke).toHaveBeenCalledWith('blob:crf-download');
  });

  it('比较结果空或哈希无效拒绝显示；失败提示与 403 清空；比较前缺少记录不发请求', async () => {
    const { state, onAccessLost, calls } = await selectedBackups();
    await state.compare();
    expect(calls.get.mock.calls.some(([url]) => url.includes('/comparison?'))).toBe(false);
    state.beforeId.value = HEX32;
    state.afterId.value = REQUEST;
    calls.get.mockImplementationOnce(async () => ({ result_hash: 'bad' }));
    await state.compare();
    expect(state.error.value).toBe('比较失败：比较结果格式不符，未显示');
    expect(state.comparison.value).toBe(null);
    expect(ElMessage.error).toHaveBeenCalledWith('比较失败：比较结果格式不符，未显示');

    calls.get.mockImplementationOnce(async () => null);
    await state.compare();
    expect(state.error.value).toBe('比较失败：比较结果格式不符，未显示');

    calls.get.mockImplementationOnce(async () => {
      throw Object.assign(new Error(), { status: 500 });
    });
    await state.compare();
    expect(state.error.value).toBe('比较失败：请求失败');

    calls.get.mockImplementationOnce(async () => {
      throw Object.assign(new Error('权限失效'), { status: 403 });
    });
    await state.compare();
    expect(state.expanded.value).toBe(false);
    expect(onAccessLost).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).toHaveBeenCalledWith('备份比较被拒绝：权限失效');
  });

  it('比较在响应前失活：结果不发布，已显示比较为空时不下载摘要', async () => {
    const { state, calls } = await selectedBackups();
    state.beforeId.value = HEX32;
    state.afterId.value = REQUEST;
    const pending = deferred();
    calls.get.mockImplementationOnce(() => pending.promise);
    const running = state.compare();
    await settle();
    state.toggle();
    pending.resolve({ result_hash: HEX64 });
    await running;
    expect(state.comparison.value).toBe(null);
    expect(state.expanded.value).toBe(false);
    expect(state.error.value).toBe('');
    await state.downloadReport();
    expect(calls.original).not.toHaveBeenCalled();
  });

  it('修订摘要失败时报未确认错误；等待期间收起不下载旧结果', async () => {
    const { state, calls } = await selectedBackups();
    state.beforeId.value = HEX32;
    state.afterId.value = REQUEST;
    await state.compare();
    const files = captureDownloads();
    calls.original.mockRejectedValueOnce(Object.assign(new Error(), { status: 500 }));
    await state.downloadReport();
    expect(state.error.value).toBe('修订摘要下载失败：请求失败');
    expect(ElMessage.error).toHaveBeenCalledWith('修订摘要下载失败：请求失败');

    const delayed = deferred();
    calls.original.mockReturnValueOnce(delayed.promise);
    const pending = state.downloadReport();
    await settle();
    state.toggle();
    delayed.resolve({ blob: new Blob(['report']), sha256: HEX64 });
    await pending;
    expect(files.create).not.toHaveBeenCalled();
    expect(state.expanded.value).toBe(false);
  });
});

describe('SystemBackups 策略编辑、清理预览与删除确认', () => {
  it('状态与策略展示覆盖关闭/未知/活跃进度/警告/同盘三态与刷新响应', async () => {
    const baseStorage = {
      free_bytes: null,
      same_device: false,
      c6_reserve_bytes: 0,
      retained_bytes: 0,
      manual_bytes: 0,
      protection_bytes: 0,
      staging_bytes: 1234567,
      transport_bytes: 0,
      residual_bytes: 0,
    };
    const firstStatus = status({
      available: false,
      busy: true,
      active_run: run({
        origin: 'scheduled',
        status: 'capturing',
        progress: { projects_done: 2, projects_total: null },
      }),
      next_due: null,
      clock_warning: '时钟回拨',
      last_outcome: run({ origin: 'scheduled', status: 'failed', completed_at: null }),
      storage: baseStorage,
      warnings: [{ code: 'SYSTEM_BACKUP_STORAGE_UNKNOWN', detail: '无法确认空闲空间' }],
    });
    const secondStatus = status({
      available: true,
      busy: false,
      active_run: run({
        origin: 'manual',
        status: 'complete',
        progress: { projects_done: 2, projects_total: 5 },
      }),
      last_outcome: null,
      storage: { ...baseStorage, free_bytes: 0, same_device: true },
    });
    const thirdStatus = status({
      available: true,
      busy: false,
      active_run: null,
      last_outcome: null,
      storage: { ...baseStorage, free_bytes: null, same_device: null },
    });
    let currentStatus = firstStatus;
    const calls = setup({
      status: () => currentStatus,
      policy: () => ({
        generation: 1,
        policy: policy({
          schedule: { enabled: false, time: '09:00' },
          age: { enabled: false, days: 30 },
          size: { enabled: true, bytes: 4096 },
        }),
      }),
    });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    let text = wrapper.text();
    expect(text).toContain('服务可用：否');
    expect(text).toContain('状态：正忙');
    expect(text).toContain('定时 · 采集数据 · 2 个项目已处理（总数未知）');
    expect(text).toContain('无（定时未启用或无到期点）');
    expect(text).toContain('时钟告警：时钟回拨');
    expect(text).toContain('定时 · 失败 · 2026-12-13T01:00:00Z');
    expect(text).toContain('未知（服务器未提供）');
    expect(text).toContain('1,234,567 字节');
    expect(text).toContain('SYSTEM_BACKUP_STORAGE_UNKNOWN：无法确认空闲空间');
    expect(text).toContain('4,096 字节（0.004096 MB）');
    expect(wrapper.findComponent(ElSwitch).exists()).toBe(false);
    expect(calls.get.mock.calls.some(([url]) => url.endsWith('/policy'))).toBe(true);

    currentStatus = secondStatus;
    await clickText(wrapper, '刷新状态');
    await settle();
    text = wrapper.text();
    expect(text).toContain('服务可用：是');
    expect(text).toContain('状态：空闲');
    expect(text).toContain('手动 · 已完成 · 2/5 个项目');
    expect(text).toContain('最近结果：尚无运行结果');
    expect(text).toContain('0 字节');

    currentStatus = thirdStatus;
    await clickText(wrapper, '刷新状态');
    await settle();
    text = wrapper.text();
    expect(text).toContain('进行中：无进行中的运行');
    expect(text).toContain('未知（服务器未提供）');
    expect(text).toContain('未知');
  });

  it('策略编辑表单接受开关与输入，预览后保存绑定版本和预览哈希，成功后退出编辑并更新显示', async () => {
    const calls = setup();
    calls.put.mockResolvedValue({
      generation: 2,
      policy: policy({
        schedule: { enabled: false, time: '04:15' },
        age: { enabled: false, days: 45 },
        size: { enabled: true, bytes: 2048 },
      }),
    });
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    await clickText(wrapper, '编辑策略');
    expect(wrapper.find('.system-backups-policy-editor').exists()).toBe(true);
    await wrapper.get('[data-test="backup-schedule-time"]').setValue('04:15');
    await wrapper.get('[data-test="backup-age-days"]').setValue('45');
    await wrapper.get('[data-test="backup-size-bytes"]').setValue('2048');
    const switches = wrapper.findAllComponents(ElSwitch);
    expect(switches).toHaveLength(3);
    for (const [index, value] of [
      [0, false],
      [1, false],
      [2, true],
    ]) {
      switches[index].vm.$emit('update:modelValue', value);
      await settle();
    }
    calls.post.mockResolvedValueOnce(
      policyPreview({
        policy: policy({
          schedule: { enabled: false, time: '04:15' },
          age: { enabled: false, days: 45 },
          size: { enabled: true, bytes: 2048 },
        }),
      }),
    );
    await clickText(wrapper, '预览影响');
    await settle();
    expect(calls.post.mock.calls[0]).toEqual([
      '/api/admin/system-backups/policy/preview',
      {
        expected_generation: 1,
        policy: {
          schedule: { enabled: false, time: '04:15' },
          age: { enabled: false, days: 45 },
          size: { enabled: true, bytes: 2048 },
        },
      },
    ]);
    expect(wrapper.find('.system-backups-preview').text()).toContain('可清理 1 组');
    await clickText(wrapper, '保存策略');
    await settle();
    expect(calls.put.mock.calls[0][1]).toEqual({
      expected_generation: 1,
      policy: {
        schedule: { enabled: false, time: '04:15' },
        age: { enabled: false, days: 45 },
        size: { enabled: true, bytes: 2048 },
      },
      preview_id: HEX32,
      preview_hash: HEX64,
      confirmed: true,
    });
    expect(wrapper.find('.system-backups-policy-editor').exists()).toBe(false);
    expect(wrapper.text()).toContain('04:15');
    expect(wrapper.text()).toContain('45 天');
    expect(wrapper.text()).toContain('2,048 字节');
    expect(ElMessage.success).toHaveBeenCalledWith('完整备份策略已保存');
  });

  it('策略表单无效、未预览、确认取消、确认期间重置与失败响应均不发错误保存', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    await clickText(wrapper, '编辑策略');
    const timeInput = wrapper.get('[data-test="backup-schedule-time"]');
    await timeInput.setValue('25:00');
    await clickText(wrapper, '预览影响');
    expect(calls.post).not.toHaveBeenCalled();
    await timeInput.setValue('02:00');
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    await clickText(wrapper, '保存策略');
    expect(confirm).not.toHaveBeenCalled();

    calls.post.mockResolvedValueOnce(policyPreview());
    await clickText(wrapper, '预览影响');
    await settle();
    expect(wrapper.find('.system-backups-preview').exists()).toBe(true);
    await clickText(wrapper, '保存策略');
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(calls.put).not.toHaveBeenCalled();

    const confirmation = deferred();
    confirm.mockReturnValue(confirmation.promise);
    const saving = clickText(wrapper, '保存策略');
    await settle();
    await wrapper.findAll('button').find((node) => node.text() === '收起系统完整备份').trigger('click');
    await settle();
    confirmation.resolve('confirm');
    await saving;
    await settle();
    expect(calls.put).not.toHaveBeenCalled();
    expect(ElMessage.warning).toHaveBeenCalledWith('确认期间本页已切换或重置，策略保存请求未发送');
  });

  it('策略预览/保存失败区分访问丢失、未确认与格式不符，并允许关闭编辑器重置状态', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    await clickText(wrapper, '编辑策略');
    calls.post.mockRejectedValueOnce(Object.assign(new Error('预览超时'), { status: 500 }));
    await clickText(wrapper, '预览影响');
    await settle();
    expect(wrapper.text()).toContain('策略预览失败：预览超时');
    expect(ElMessage.error).toHaveBeenCalledWith('策略预览失败：预览超时');

    calls.post.mockResolvedValueOnce({ preview_id: 'bad' });
    await clickText(wrapper, '预览影响');
    await settle();
    expect(wrapper.text()).toContain('策略预览失败：策略预览格式不符');

    calls.post.mockResolvedValueOnce(policyPreview());
    await clickText(wrapper, '预览影响');
    await settle();
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    calls.put.mockRejectedValueOnce(Object.assign(new Error('保存失败'), { status: 502 }));
    await clickText(wrapper, '保存策略');
    await settle();
    expect(wrapper.text()).toContain('策略保存结果未确认：保存失败');
    expect(ElMessage.error).toHaveBeenCalledWith('策略保存结果未确认：保存失败');

    calls.put.mockResolvedValueOnce({ generation: 'bad' });
    await clickText(wrapper, '保存策略');
    await settle();
    expect(wrapper.text()).toContain('策略保存结果未确认：策略保存响应格式不符');

    calls.put.mockRejectedValueOnce(Object.assign(new Error('权限失效'), { status: 403 }));
    await clickText(wrapper, '保存策略');
    await settle();
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(ElMessage.error).toHaveBeenCalledWith('策略保存被拒绝：权限失效');

    calls.put.mockRejectedValueOnce(Object.assign(new Error(), { status: 500 }));
    await openPanelSets(wrapper);
    await clickText(wrapper, '编辑策略');
    calls.post.mockResolvedValueOnce(policyPreview());
    await clickText(wrapper, '预览影响');
    await settle();
    await clickText(wrapper, '保存策略');
    await settle();
    expect(wrapper.text()).toContain('策略保存结果未确认：请求失败');
    await clickText(wrapper, '取消');
    expect(wrapper.find('.system-backups-policy-editor').exists()).toBe(false);
  });

  it('清理预览展示分组与字节数，确认后执行一次清理并重读当前页集合', async () => {
    const calls = setup();
    calls.post.mockImplementation(async (url) => {
      if (url.endsWith('/cleanup/preview')) return cleanupPreview();
      if (url.endsWith('/cleanup')) return cleanupResult();
      throw new Error(`unexpected POST ${url}`);
    });
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    calls.post.mockClear();
    await clickText(wrapper, '预览定时清理');
    await settle();
    const preview = wrapper.find('.system-backups-cleanup .system-backups-preview');
    expect(preview.exists()).toBe(true);
    expect(preview.text()).toContain('可清理 1 组，受保护 1 组');
    expect(preview.text()).toContain('100 字节');
    expect(preview.text()).toContain('预计保留');
    expect(preview.text()).toContain('50 字节');
    const readsBefore = calls.get.mock.calls.filter(([url]) => url.includes('/sets?')).length;
    await clickText(wrapper, '执行定时清理');
    await settle();
    expect(calls.post.mock.calls).toEqual([
      ['/api/admin/system-backups/cleanup/preview', {}],
      [
        '/api/admin/system-backups/cleanup',
        { preview_id: HEX32, preview_hash: HEX64, confirmed: true },
      ],
    ]);
    expect(wrapper.find('.system-backups-cleanup .system-backups-preview').exists()).toBe(false);
    expect(ElMessage.success).toHaveBeenCalledWith('定时清理已执行');
    expect(calls.get.mock.calls.filter(([url]) => url.includes('/sets?')).length).toBe(readsBefore + 1);
  });

  it('清理预览与执行失败分支覆盖取消、429/5xx、403、无效预览与无效结果', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    calls.post.mockRejectedValueOnce(Object.assign(new Error('拒绝'), { status: 500 }));
    await clickText(wrapper, '预览定时清理');
    await settle();
    expect(wrapper.text()).toContain('清理预览失败：拒绝');
    calls.post.mockResolvedValueOnce({ preview_id: 'bad' });
    await clickText(wrapper, '预览定时清理');
    await settle();
    expect(wrapper.text()).toContain('清理预览失败：清理预览格式不符');
    calls.post.mockResolvedValueOnce(cleanupPreview());
    await clickText(wrapper, '预览定时清理');
    await settle();
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    await clickText(wrapper, '执行定时清理');
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(calls.post.mock.calls.filter(([url]) => url.endsWith('/cleanup'))).toHaveLength(0);
    confirm.mockResolvedValue('confirm');
    calls.post.mockResolvedValueOnce({ cleanup_complete: 'bad' });
    await clickText(wrapper, '执行定时清理');
    await settle();
    expect(wrapper.text()).toContain('清理结果未确认：清理结果格式不符');
    calls.post.mockRejectedValueOnce(Object.assign(new Error('执行失败'), { status: 503 }));
    await clickText(wrapper, '执行定时清理');
    await settle();
    expect(wrapper.text()).toContain('清理结果未确认：执行失败');
    calls.post.mockRejectedValueOnce(Object.assign(new Error('权限丢失'), { status: 403 }));
    await clickText(wrapper, '执行定时清理');
    await settle();
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(ElMessage.error).toHaveBeenCalledWith('清理执行被拒绝：权限丢失');

    calls.post.mockRejectedValueOnce(Object.assign(new Error('预览权限'), { status: 403 }));
    await openPanelSets(wrapper);
    await clickText(wrapper, '预览定时清理');
    await settle();
    expect(ElMessage.error).toHaveBeenCalledWith('清理预览被拒绝：预览权限');
  });

  it('删除集合先预览再二次确认，成功后重读第一页', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    await clickText(wrapper, '删除集合');
    await settle();
    expect(calls.post.mock.calls.find(([url]) => url.includes('/delete/preview'))).toEqual([
      `/api/admin/system-backups/sets/${HEX32}/delete/preview`,
      {},
    ]);
    expect(confirm.mock.calls[0][0]).toContain('永久删除该完整备份集合');
    expect(calls.del.mock.calls[0]).toEqual([
      `/api/admin/system-backups/sets/${HEX32}`,
      {
        data: { preview_id: HEX32, preview_hash: HEX64, confirmed: true },
        withResponse: true,
      },
    ]);
    expect(ElMessage.success).toHaveBeenCalledWith('完整备份集合已删除');
  });
});

describe('SystemBackups useApi 真实流式传输分支', () => {
  const DOWNLOAD_URL = '/api/admin/system-backups/sets/11111111111111111111111111111111/download';

  function streamBody(chunks, overrides = {}) {
    let index = 0;
    const reader = {
      read: vi.fn(async () => {
        if (overrides.readImpl) return overrides.readImpl(index++);
        if (index >= chunks.length) return { done: true, value: undefined };
        return { done: false, value: chunks[index++] };
      }),
      cancel: vi.fn(overrides.cancel ?? (async () => {})),
      releaseLock: vi.fn(overrides.releaseLock ?? (() => {})),
    };
    return {
      reader,
      body: {
        getReader: vi.fn(() => reader),
        cancel: vi.fn(overrides.bodyCancel ?? (async () => {})),
      },
    };
  }

  function transportResponse({
    status = 200,
    ok = status >= 200 && status < 300,
    headers = { 'Content-Type': 'application/zip', 'Content-Length': '3' },
    chunks = [new Uint8Array([1, 2, 3])],
    body,
    text = '',
    stream = {},
  } = {}) {
    const built = streamBody(chunks, stream);
    return {
      response: {
        ok,
        status,
        headers: new Headers(headers),
        body: body === undefined ? built.body : body,
        text: async () => text,
        blob: async () => {
          throw new Error('no blob');
        },
        arrayBuffer: async () => {
          throw new Error('no arraybuffer');
        },
      },
      built,
    };
  }

  function sink(overrides = {}) {
    const writes = [];
    const events = [];
    return {
      writes,
      events,
      async write(chunk) {
        if (overrides.write) return overrides.write(chunk, writes.length);
        writes.push(chunk);
      },
      async close() {
        events.push('close');
        if (overrides.close) return overrides.close();
      },
      async abort() {
        events.push('abort');
        if (overrides.abort) return overrides.abort();
      },
    };
  }

  function mockFetch(responseOrFn) {
    return vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
      if (typeof responseOrFn === 'function') return responseOrFn(url, init);
      return responseOrFn;
    });
  }

  it('以无缓存流式写入并关闭 sink，回传字节数和 Content-Disposition，支持进度与默认选项', async () => {
    localStorage.setItem('crf_token', 'synthetic-stream-token');
    const chunks = [new Uint8Array([80, 75]), new Uint8Array([1])];
    const built = streamBody(chunks);
    const fetchSpy = mockFetch({
      ok: true,
      status: 200,
      headers: new Headers({
        'Content-Type': 'application/zip',
        'Content-Length': '3',
        'Content-Disposition': 'attachment; filename="backup.zip"',
      }),
      body: built.body,
      text: async () => '',
      blob: async () => {
        throw new Error('no blob');
      },
      arrayBuffer: async () => {
        throw new Error('no arraybuffer');
      },
    });
    const target = sink();
    const progress = [];
    const result = await api.downloadSystemBackup(DOWNLOAD_URL, target, {
      onProgress: (value) => progress.push(value),
    });
    expect(fetchSpy).toHaveBeenCalledWith(DOWNLOAD_URL, expect.objectContaining({ cache: 'no-store' }));
    const [, init] = fetchSpy.mock.calls[0];
    expect(init.headers.Authorization).toBe('Bearer synthetic-stream-token');
    expect(target.writes).toHaveLength(2);
    expect(target.events).toEqual(['close']);
    expect(result).toEqual({ bytesWritten: 3, contentDisposition: 'attachment; filename="backup.zip"' });
    expect(progress).toEqual([
      { received: 2, total: 3 },
      { received: 3, total: 3 },
    ]);
    expect(built.reader.releaseLock).toHaveBeenCalledTimes(1);
  });

  it('在预取消、无效 sink 和无效取消清理时拒绝且不请求网络', async () => {
    const fetchSpy = mockFetch(transportResponse().response);
    const controller = new AbortController();
    controller.abort();
    const abort = vi.fn(async () => {
      throw new Error('sink abort failed');
    });
    await expect(
      api.downloadSystemBackup(DOWNLOAD_URL, { write: vi.fn(), close: vi.fn(), abort }, { signal: controller.signal }),
    ).rejects.toMatchObject({ status: 499 });
    await expect(
      api.downloadSystemBackup(DOWNLOAD_URL, { write: vi.fn(), close: vi.fn() }, { signal: controller.signal }),
    ).rejects.toMatchObject({ status: 499 });
    for (const badSink of [null, {}, { write: vi.fn() }, { close: vi.fn() }]) {
      await expect(api.downloadSystemBackup(DOWNLOAD_URL, badSink)).rejects.toMatchObject({
        status: 422,
        code: 'SYSTEM_BACKUP_UNSUPPORTED',
      });
    }
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('网络失败、非 ZIP、无效长度、不可流式与短流/溢出都会中止 sink 并保留错误', async () => {
    const target = sink();
    mockFetch(() => Promise.reject(new TypeError('network down')));
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target)).rejects.toThrow('network down');
    expect(target.events).toEqual(['abort']);

    for (const [response, expectedStatus] of [
      [transportResponse({ headers: { 'Content-Length': '3', 'Content-Type': 'text/html' } }).response, 422],
      [transportResponse({ headers: { 'Content-Length': '3' } }).response, 422],
      [transportResponse({ headers: { 'Content-Type': 'application/zip' } }).response, 500],
      [transportResponse({ headers: { 'Content-Length': '0', 'Content-Type': 'application/zip' } }).response, 500],
      [transportResponse({ headers: { 'Content-Length': '-1', 'Content-Type': 'application/zip' } }).response, 500],
      [transportResponse({ headers: { 'Content-Length': '999999', 'Content-Type': 'application/zip' } }).response, 500],
      [transportResponse({ headers: { 'Content-Length': '3', 'Content-Type': 'application/zip' }, body: null }).response, 422],
    ]) {
      mockFetch(response);
      const failed = sink();
      await expect(api.downloadSystemBackup(DOWNLOAD_URL, failed, { maxBytes: 10 })).rejects.toMatchObject({
        status: expectedStatus,
      });
      expect(failed.events).toContain('abort');
    }

    const overflow = sink();
    mockFetch(
      transportResponse({
        headers: { 'Content-Length': '4', 'Content-Type': 'application/zip' },
        chunks: [new Uint8Array(4), new Uint8Array(4)],
      }).response,
    );
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, overflow, { maxBytes: 4 })).rejects.toThrow('上限');
    expect(overflow.events).toContain('abort');

    const shortStream = sink();
    mockFetch(transportResponse({ headers: { 'Content-Length': '8', 'Content-Type': 'application/zip' }, chunks: [new Uint8Array([1])] }).response);
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, shortStream)).rejects.toThrow('声明');
    expect(shortStream.events).toContain('abort');
    expect(shortStream.events).not.toContain('close');
  });

  it('源取消与 sink 中止清理失败不掩盖原始错误，且缺少 releaseLock 可安全结束', async () => {
    const readerLike = {
      read: vi.fn(async () => ({ done: false, value: new Uint8Array(2) })),
      cancel: vi.fn(async () => {
        throw new Error('reader cancel failed');
      }),
      releaseLock: vi.fn(() => {
        throw new Error('release failed');
      }),
    };
    const body = { getReader: () => readerLike, cancel: vi.fn(async () => { throw new Error('body cancel failed'); }) };
    mockFetch(transportResponse({ headers: { 'Content-Length': '2', 'Content-Type': 'application/zip' }, body }).response);
    const failed = sink({
      write: async () => {
        throw new Error('disk write failed');
      },
      abort: async () => {
        throw new Error('abort failed');
      },
    });
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, failed)).rejects.toThrow('disk write failed');
    expect(readerLike.cancel).toHaveBeenCalled();
    expect(readerLike.releaseLock).toHaveBeenCalled();
    expect(failed.events).toContain('abort');

    mockFetch(transportResponse({ headers: { 'Content-Length': '3', 'Content-Type': 'text/plain' }, body: { cancel: vi.fn(async () => { throw new Error('cancel failed'); }) } }).response);
    const invalid = { write: vi.fn(), close: vi.fn() };
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, invalid)).rejects.toMatchObject({ status: 422 });
    const bodyWithoutReader = { cancel: vi.fn(async () => {}) };
    mockFetch(transportResponse({ headers: { 'Content-Length': '3', 'Content-Type': 'application/zip' }, body: bodyWithoutReader }).response);
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, invalid)).rejects.toMatchObject({ status: 422 });
    expect(bodyWithoutReader.cancel).toHaveBeenCalled();
  });

  it('运行中取消通过 AbortSignal 竞速中止读取并拒绝，且不关闭 sink', async () => {
    let releaseRead;
    const readerLike = {
      read: vi.fn(
        () =>
          new Promise((resolve) => {
            releaseRead = resolve;
          }),
      ),
      cancel: vi.fn(async () => {}),
      releaseLock: vi.fn(),
    };
    // read 挂起后由显式 abort 触发竞速拒绝；由 waitFor 确保读已开始再取消。
    mockFetch(
      transportResponse({ headers: { 'Content-Length': '3', 'Content-Type': 'application/zip' }, body: { getReader: () => readerLike } }).response,
    );
    const controller = new AbortController();
    const target = sink();
    const running = api.downloadSystemBackup(DOWNLOAD_URL, target, { signal: controller.signal });
    await flushPromises();
    expect(readerLike.read).toHaveBeenCalled();
    controller.abort();
    if (releaseRead) releaseRead({ done: false, value: new Uint8Array([1]) });
    await expect(running).rejects.toMatchObject({ status: 499 });
    expect(target.events).toContain('abort');
    expect(target.events).not.toContain('close');
  });

  it('取消信号在写入最后一块后到达时，读循环或关闭边界拒绝且不关闭 sink', async () => {
    const controller = new AbortController();
    mockFetch(
      transportResponse({
        headers: { 'Content-Length': '2', 'Content-Type': 'application/zip' },
        chunks: [new Uint8Array([1, 2])],
      }).response,
    );
    const target = sink({
      write: async (chunk, index) => {
        if (index === 0) controller.abort();
      },
    });
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target, { signal: controller.signal })).rejects.toMatchObject({
      status: 499,
    });
    expect(target.events).not.toContain('close');
  });

  it('HTTP 401/403 与非 ZIP 错误响应通过统一错误解析拒绝，401 触发会话失效', async () => {
    localStorage.setItem('crf_token', 'synthetic-expire-token');
    const expired = vi.fn();
    window.addEventListener('crf:auth-expired', expired);
    mockFetch(() => Promise.resolve(transportResponse({ status: 401, ok: false, text: '{}' }).response));
    const target = sink();
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target)).rejects.toMatchObject({ status: 401 });
    expect(localStorage.getItem('crf_token')).toBeNull();
    expect(expired).toHaveBeenCalledTimes(1);

    window.removeEventListener('crf:auth-expired', expired);
    localStorage.setItem('crf_token', 'synthetic-403-token');
    mockFetch(
      () =>
        Promise.resolve(
          transportResponse({
            status: 403,
            ok: false,
            headers: { 'Content-Type': 'application/json' },
            text: JSON.stringify({ detail: '需要管理员权限' }),
          }).response,
        ),
    );
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target)).rejects.toMatchObject({
      status: 403,
      message: '需要管理员权限',
    });

    mockFetch(
      () =>
        Promise.resolve(
          transportResponse({
            status: 422,
            ok: false,
            headers: { 'Content-Type': 'application/json' },
            text: JSON.stringify({
              detail: [{ loc: ['body', 'request_id'], msg: 'field required' }, { msg: 'bad' }],
              code: 'VALIDATION',
            }),
          }).response,
        ),
    );
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target)).rejects.toMatchObject({
      status: 422,
      code: 'VALIDATION',
      message: 'body → request_id: field required；bad',
    });

    mockFetch(
      () =>
        Promise.resolve(
          transportResponse({
            status: 400,
            ok: false,
            headers: { 'Content-Type': 'application/json' },
            text: JSON.stringify({ code: 'NO_DETAIL' }),
          }).response,
        ),
    );
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target)).rejects.toMatchObject({
      status: 400,
      code: 'NO_DETAIL',
      message: JSON.stringify({ code: 'NO_DETAIL' }),
    });

    mockFetch(() => Promise.resolve(transportResponse({ status: 429, ok: false, headers: {}, text: '' }).response));
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target)).rejects.toMatchObject({
      status: 429,
      message: '操作过于频繁，请稍后重试',
    });

    mockFetch(() => Promise.resolve(transportResponse({ status: 400, ok: false, headers: {}, text: '' }).response));
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target)).rejects.toMatchObject({
      status: 400,
      message: '请求失败',
    });
  });

  it('流中会话代际变化（读取前/读取后/关闭前）均拒绝并中止 sink', async () => {
    localStorage.setItem('crf_token', 'synthetic-gen-token');
    mockFetch(
      transportResponse({
        headers: { 'Content-Length': '2', 'Content-Type': 'application/zip' },
        chunks: [new Uint8Array([1, 2])],
      }).response,
    );
    const target = sink({
      write: async () => {
        localStorage.setItem('crf_token', `synthetic-rotated-${Math.random()}`);
      },
    });
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target)).rejects.toMatchObject({ status: 401 });
    expect(target.events).toContain('abort');

    localStorage.setItem('crf_token', 'synthetic-gen-token-2');
    const firstRead = vi
      .fn()
      .mockImplementationOnce(async () => ({ done: false, value: new Uint8Array([1, 2]) }))
      .mockImplementationOnce(async () => ({ done: true, value: undefined }));
    const readerLike = {
      read: firstRead,
      cancel: vi.fn(async () => {}),
      releaseLock: vi.fn(),
    };
    mockFetch(
      transportResponse({ headers: { 'Content-Length': '2', 'Content-Type': 'application/zip' }, body: { getReader: () => readerLike } }).response,
    );
    const target2 = sink({
      write: async () => {
        localStorage.setItem('crf_token', `synthetic-second-${Math.random()}`);
      },
    });
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target2)).rejects.toMatchObject({ status: 401 });
    expect(target2.events).toContain('abort');

    localStorage.setItem('crf_token', `synthetic-read-${Math.random()}`);
    const mutatingReader = {
      read: vi.fn(async () => {
        localStorage.setItem('crf_token', `synthetic-read-rotated-${Math.random()}`);
        return { done: false, value: new Uint8Array([1, 2]) };
      }),
      cancel: vi.fn(async () => {}),
      releaseLock: vi.fn(),
    };
    mockFetch(
      transportResponse({ headers: { 'Content-Length': '2', 'Content-Type': 'application/zip' }, body: { getReader: () => mutatingReader } }).response,
    );
    const target3 = sink();
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target3)).rejects.toMatchObject({ status: 401 });
    expect(target3.events).toContain('abort');

    localStorage.setItem('crf_token', `synthetic-final-${Math.random()}`);
    let finalReads = 0;
    const finalReader = {
      read: vi.fn(async () => {
        finalReads += 1;
        if (finalReads === 1) return { done: false, value: new Uint8Array([1, 2]) };
        localStorage.setItem('crf_token', `synthetic-final-rotated-${Math.random()}`);
        return { done: true, value: undefined };
      }),
      cancel: vi.fn(async () => {}),
      releaseLock: vi.fn(),
    };
    mockFetch(
      transportResponse({ headers: { 'Content-Length': '2', 'Content-Type': 'application/zip' }, body: { getReader: () => finalReader } }).response,
    );
    const target4 = sink();
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target4)).rejects.toMatchObject({ status: 401 });
    expect(target4.events).toContain('abort');
    expect(target4.events).not.toContain('close');

    localStorage.setItem('crf_token', `synthetic-close-${Math.random()}`);
    const controller = new AbortController();
    let closeReads = 0;
    const closeReader = {
      read: vi.fn(async () => {
        closeReads += 1;
        if (closeReads === 1) return { done: false, value: new Uint8Array([1, 2]) };
        controller.abort();
        return { done: true, value: undefined };
      }),
      cancel: vi.fn(async () => {}),
      releaseLock: vi.fn(),
    };
    mockFetch(
      transportResponse({ headers: { 'Content-Length': '2', 'Content-Type': 'application/zip' }, body: { getReader: () => closeReader } }).response,
    );
    const target5 = sink();
    await expect(api.downloadSystemBackup(DOWNLOAD_URL, target5, { signal: controller.signal })).rejects.toMatchObject({
      status: 499,
    });
    expect(target5.events).toContain('abort');
    expect(target5.events).not.toContain('close');
  });
});

describe('SystemBackups 完整传输选择器与失败路径', () => {
  it('面板下载完整备份经真实 useApi 流式写入选定 sink，显示已保存字节数并传 no-store 与中止信号', async () => {
    localStorage.setItem('crf_token', 'synthetic-fullset-token');
    const calls = setup();
    calls.download.mockRestore();
    const payload = new Uint8Array([80, 75, 3, 4]);
    const reader = {
      read: vi
        .fn()
        .mockResolvedValueOnce({ done: false, value: new Uint8Array([80, 75, 3, 4]) })
        .mockResolvedValueOnce({ done: true, value: undefined }),
      cancel: vi.fn(async () => {}),
      releaseLock: vi.fn(),
    };
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true,
      status: 200,
      headers: new Headers({ 'Content-Type': 'application/zip', 'Content-Length': '4' }),
      body: { getReader: () => reader, cancel: vi.fn(async () => {}) },
      text: async () => '',
      blob: async () => {
        throw new Error('no blob');
      },
      arrayBuffer: async () => {
        throw new Error('no arraybuffer');
      },
    });
    const sink = {
      chunks: [],
      events: [],
      async write(chunk) {
        this.chunks.push([...chunk]);
      },
      async close() {
        this.events.push('close');
      },
      async abort() {
        this.events.push('abort');
      },
    };
    const remove = vi.fn(async () => {});
    const picker = vi.fn(async () => ({ createWritable: async () => sink, remove }));
    const restore = installSavePicker(picker);
    try {
      const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
      await settle();
      await openPanelSets(wrapper);
      await clickText(wrapper, '下载完整备份');
      await settle();
      expect(picker).toHaveBeenCalledWith({
        suggestedName: `system-backup-${HEX32}.zip`,
        types: [{ description: 'ZIP 备份包', accept: { 'application/zip': ['.zip'] } }],
      });
      expect(fetchSpy).toHaveBeenCalledWith(
        `/api/admin/system-backups/sets/${HEX32}/download`,
        expect.objectContaining({ cache: 'no-store', headers: expect.objectContaining({ Authorization: 'Bearer synthetic-fullset-token' }) }),
      );
      expect(sink.chunks).toEqual([[...payload]]);
      expect(sink.events).toEqual(['close']);
      expect(ElMessage.success).toHaveBeenCalledWith('完整备份已保存（4 字节）');
    } finally {
      restore();
    }
  });

  it('完整传输遇 401/403 清空并通知宿主，499 取消静默，5xx/写入失败报错并中止 sink', async () => {
    const calls = setup();
    const abort = vi.fn(async () => {});
    const restore = installSavePicker(async () => ({
      createWritable: async () => ({ write: vi.fn(), close: vi.fn(), abort }),
      remove: vi.fn(async () => {}),
    }));
    try {
      const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
      await settle();
      await openPanelSets(wrapper);
      calls.download.mockRejectedValueOnce(Object.assign(new Error('需要管理员权限'), { status: 403 }));
      await clickText(wrapper, '下载完整备份');
      await settle();
      expect(wrapper.emitted('access-lost')).toHaveLength(1);
      expect(ElMessage.error).toHaveBeenCalledWith('完整备份下载被拒绝：需要管理员权限');

      await openPanelSets(wrapper);
      calls.download.mockRejectedValueOnce(Object.assign(new Error('下载已取消'), { status: 499 }));
      await clickText(wrapper, '下载完整备份');
      await settle();
      expect(wrapper.find('.system-backups-message').exists()).toBe(false);
      expect(ElMessage.error).not.toHaveBeenCalledWith(expect.stringContaining('499'));
      expect(ElMessage.success).not.toHaveBeenCalled();

      calls.download.mockRejectedValueOnce(Object.assign(new Error('磁盘已满'), { status: 500 }));
      await clickText(wrapper, '下载完整备份');
      await settle();
      expect(wrapper.text()).toContain('完整备份下载失败：磁盘已满');
      expect(ElMessage.error).toHaveBeenCalledWith('完整备份下载失败：磁盘已满');
      expect(abort).toHaveBeenCalled();

      calls.download.mockRejectedValueOnce(new Error());
      await clickText(wrapper, '下载完整备份');
      await settle();
      expect(wrapper.text()).toContain('完整备份下载失败：请求失败');

    } finally {
      restore();
    }
  });

  it('下载期间集合被切换或收起时中止并在返回后不提示成功；选择器拒绝时报下载失败', async () => {
    const calls = setup({
      sets: () => page([setSummary(), setSummary({ id: 'b'.repeat(32) })]),
    });
    const downloadDeferred = deferred();
    const abort = vi.fn(async () => {});
    let signalSeen = null;
    calls.download.mockImplementation((_url, _writable, options = {}) => {
      signalSeen = options.signal;
      return new Promise((resolve, reject) => {
        options.signal.addEventListener('abort', () => {
          abort();
          reject(Object.assign(new Error('下载已取消'), { status: 499 }));
        });
        downloadDeferred.promise.then(resolve, reject);
      });
    });
    const restore = installSavePicker(async () => ({
      createWritable: async () => ({ write: vi.fn(), close: vi.fn(), abort }),
      remove: vi.fn(async () => {}),
    }));
    try {
      const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
      await settle();
      await openPanelSets(wrapper);
      await clickText(wrapper, '下载完整备份');
      await settle();
      expect(signalSeen.aborted).toBe(false);
      const selectButtons = wrapper.findAll('button').filter((node) => node.text() === '选择集合');
      await selectButtons[1].trigger('click');
      await settle();
      expect(signalSeen.aborted).toBe(true);
      expect(abort).toHaveBeenCalled();
      downloadDeferred.resolve({ bytesWritten: 5, contentDisposition: '' });
      await settle();
      expect(ElMessage.success).not.toHaveBeenCalled();

      const rejectingPicker = installSavePicker(async () => {
        throw new DOMException('取消选择', 'AbortError');
      });
      await clickText(wrapper, '下载完整备份');
      await settle();
      expect(wrapper.text()).toContain('完整备份下载失败');
      rejectingPicker();
    } finally {
      restore();
    }
  });

  it('选择器返回后页面失活：清理句柄后不创建写入流；中止失败的写入流不会掩盖后续取消', async () => {
    const calls = setup();
    const pickerDeferred = deferred();
    const remove = vi.fn(async () => {
      throw new Error('remove failed');
    });
    const createWritable = vi.fn(async () => ({ write: vi.fn(), close: vi.fn(), abort: vi.fn() }));
    const restore = installSavePicker(() => pickerDeferred.promise);
    try {
      const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
      await settle();
      await openPanelSets(wrapper);
      await clickText(wrapper, '下载完整备份');
      await settle();
      await wrapper.setProps({ active: false });
      await settle();
      pickerDeferred.resolve({ createWritable, remove });
      await settle();
      await settle();
      expect(createWritable).not.toHaveBeenCalled();
      expect(remove).toHaveBeenCalled();
      expect(calls.download).not.toHaveBeenCalled();
      expect(ElMessage.error).not.toHaveBeenCalled();
    } finally {
      restore();
    }
  });

  it('写入流返回后页面失活时调用 abort，中止失败不抛出新的拒绝', async () => {
    const calls = setup();
    const writableDeferred = deferred();
    const abort = vi.fn(async () => {
      throw new Error('abort failed');
    });
    const restore = installSavePicker(async () => ({
      createWritable: () => writableDeferred.promise,
      remove: vi.fn(async () => {}),
    }));
    try {
      const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
      await settle();
      await openPanelSets(wrapper);
      await clickText(wrapper, '下载完整备份');
      await settle();
      await wrapper.setProps({ active: false });
      await settle();
      writableDeferred.resolve({ write: vi.fn(), close: vi.fn(), abort });
      await settle();
      await settle();
      expect(abort).toHaveBeenCalled();
      expect(calls.download).not.toHaveBeenCalled();
    } finally {
      restore();
    }
  });
});

describe('SystemBackups 面板记录操作与删除失败分支', () => {
  it('面板记录区可下载 aCRF、填入比较记录并提交比较与下载修订摘要', async () => {
    const calls = setup();
    calls.original.mockResolvedValue({ blob: new Blob(['12345678']), sha256: HEX64 });
    const files = captureDownloads();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelRecords(wrapper);
    await clickText(wrapper, '下载 aCRF');
    await settle();
    expect(calls.original.mock.calls[0][0]).toContain('/originals/acrf');
    expect(files.clicks[0]).toMatchObject({ download: `system-backup-${HEX32}-acrf.docx` });

    await wrapper.get('input[aria-label="比较前记录 ID"]').setValue(HEX32);
    await wrapper.get('input[aria-label="比较后记录 ID"]').setValue(REQUEST);
    await settle();
    await clickText(wrapper, '比较');
    await settle();
    const compared = calls.get.mock.calls.find(([url]) => String(url).includes('/comparison?'));
    expect(compared[0]).toContain(`before_id=${HEX32}`);
    expect(compared[0]).toContain(`after_id=${REQUEST}`);
    expect(wrapper.text()).toContain(`比较结果校验值：${HEX64}`);
    await clickText(wrapper, '下载修订摘要');
    await settle();
    expect(calls.original.mock.calls.at(-1)[0]).toContain('/comparison/report?');
    expect(files.clicks.at(-1).download).toBe('system-backup-comparison.docx');
  });

  it('删除集合取消时不删除，无效预览/结果、5xx 与 403 均不成功删除', async () => {
    const calls = setup();
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    await clickText(wrapper, '删除集合');
    await settle();
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(calls.del).not.toHaveBeenCalled();

    confirm.mockResolvedValue('confirm');
    calls.post.mockResolvedValueOnce({ preview_id: 'bad' });
    await clickText(wrapper, '删除集合');
    await settle();
    expect(wrapper.text()).toContain('删除预览格式不符');
    expect(calls.del).not.toHaveBeenCalled();

    calls.post.mockResolvedValueOnce(cleanupPreview());
    calls.del.mockResolvedValueOnce({ cleanup_complete: true });
    await clickText(wrapper, '删除集合');
    await settle();
    expect(wrapper.text()).toContain('删除结果格式不符');

    calls.post.mockResolvedValueOnce(cleanupPreview());
    calls.del.mockRejectedValueOnce(Object.assign(new Error('删除失败'), { status: 503 }));
    await clickText(wrapper, '删除集合');
    await settle();
    expect(wrapper.text()).toContain('删除结果未确认：删除失败');

    calls.post.mockResolvedValueOnce(cleanupPreview());
    calls.del.mockRejectedValueOnce(Object.assign(new Error('权限丢失'), { status: 403 }));
    await clickText(wrapper, '删除集合');
    await settle();
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(ElMessage.error).toHaveBeenCalledWith('删除集合被拒绝：权限丢失');
  });

  it('记录详情不匹配和 403 不发布/清空选择，迟到详情在收起后丢弃', async () => {
    const { state, onAccessLost, calls } = await selectedBackups();
    await state.openRecord({ ...state.records.value[0], id: REQUEST });
    expect(state.selectedRecord.value).toBe(null);
    expect(state.error.value).toBe('记录详情读取失败：记录详情与所选不一致，未显示');
    expect(ElMessage.error).toHaveBeenCalledWith('记录详情读取失败：记录详情与所选不一致，未显示');

    const delayed = deferred();
    calls.get.mockImplementationOnce(() => delayed.promise);
    const pending = state.openRecord(state.records.value[0]);
    await settle();
    state.toggle();
    delayed.resolve({
      set_id: HEX32,
      project_id: 7,
      project_incarnation: HEX32,
      record: record(),
      snapshot: {},
      column_widths: {},
    });
    await pending;
    expect(state.selectedRecord.value).toBe(null);
    expect(state.expanded.value).toBe(false);

    state.toggle();
    await settle();
    await state.loadSets();
    await state.loadSetProjects();
    state.openProject(state.projects.value[0]);
    await settle();
    calls.get.mockRejectedValueOnce(Object.assign(new Error('记录详情权限'), { status: 403 }));
    await state.openRecord(state.records.value[0]);
    expect(state.expanded.value).toBe(false);
    expect(onAccessLost).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).toHaveBeenCalledWith('记录详情读取被拒绝：记录详情权限');
  });
});

describe('SystemBackups 策略/清理/下载直接入口守卫', () => {
  it('未加载策略或编辑器已打开时不重复打开；关闭编辑器重置进行中状态', async () => {
    setup();
    const { state } = isolatedBackups(ref(true));
    state.openPolicyEditor();
    expect(state.editorOpen.value).toBe(false);
    state.toggle();
    await settle();
    state.openPolicyEditor();
    expect(state.editorOpen.value).toBe(true);
    expect(state.policyForm.value).not.toBe(null);
    const firstForm = state.policyForm.value;
    state.openPolicyEditor();
    expect(state.policyForm.value).toBe(firstForm);
    state.closePolicyEditor();
    expect(state.editorOpen.value).toBe(false);
    expect(state.policyForm.value).toBe(null);
    expect(state.policyPreview.value).toBe(null);
    expect(state.policySaving.value).toBe(false);
  });

  it('清理入口在没有预览或页面未展开时直接返回；清理预览/删除被忙状态阻止', async () => {
    const calls = setup();
    const { state, active } = await expandedBackups();
    await state.confirmCleanup();
    expect(calls.post).not.toHaveBeenCalled();
    state.cleanupPreview.value = cleanupPreview();
    state.toggle();
    await settle();
    await state.confirmCleanup();
    expect(calls.post).not.toHaveBeenCalled();
    state.toggle();
    await settle();
    state.cleanupBusy.value = true;
    await state.previewCleanup();
    await state.confirmCleanup();
    await state.deleteSet(HEX32);
    expect(calls.post).not.toHaveBeenCalled();
    state.cleanupBusy.value = false;
    active.value = false;
    await settle();
    await state.previewCleanup();
    await state.deleteSet(HEX32);
    expect(calls.post).not.toHaveBeenCalled();
  });

  it('删除预览等待期间收起：不确认不删除；下载完整集在未选集合或失活时不打开选择器', async () => {
    const calls = setup();
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const delayed = deferred();
    const { state } = await expandedBackups();
    calls.post.mockImplementationOnce(() => delayed.promise);
    const pending = state.deleteSet(HEX32);
    await settle();
    state.toggle();
    delayed.resolve(cleanupPreview());
    await pending;
    expect(calls.del).not.toHaveBeenCalled();
    expect(confirm).not.toHaveBeenCalled();
    const picker = vi.fn();
    const restore = installSavePicker(picker);
    try {
      await state.downloadFullSet();
      expect(picker).not.toHaveBeenCalled();
      state.selectedSet.value = setSummary();
      await state.downloadFullSet();
      expect(picker).not.toHaveBeenCalled();
    } finally {
      restore();
    }
  });

  it('清理执行前预览已失效或等待确认期间收起时返回，不发送执行请求', async () => {
    const calls = setup();
    const confirmation = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(confirmation.promise);
    const { state } = await expandedBackups();
    state.cleanupPreview.value = cleanupPreview();
    const pending = state.confirmCleanup();
    await settle();
    state.toggle();
    confirmation.resolve('confirm');
    await pending;
    expect(calls.post).not.toHaveBeenCalled();
    expect(state.cleanupBusy.value).toBe(false);
    expect(state.expanded.value).toBe(false);
  });

  it('清理预览已有请求在途时不重叠；完成后只发布格式正确的预览', async () => {
    const calls = setup();
    const pending = deferred();
    calls.post.mockReturnValueOnce(pending.promise);
    const { state } = await expandedBackups();
    const running = state.previewCleanup();
    await settle();
    await state.previewCleanup();
    expect(calls.post).toHaveBeenCalledTimes(1);
    pending.resolve(cleanupPreview());
    await running;
    expect(state.cleanupPreview.value).not.toBe(null);
    expect(state.cleanupBusy.value).toBe(false);
  });

  it('策略编辑器保存/预览忙碌状态期间的重复调用被忽略', async () => {
    const calls = setup();
    const previewDeferred = deferred();
    calls.post.mockReturnValueOnce(previewDeferred.promise);
    const { state } = await expandedBackups();
    state.openPolicyEditor();
    const running = state.previewPolicy();
    await settle();
    expect(state.policySaving.value).toBe(true);
    await state.previewPolicy();
    expect(calls.post).toHaveBeenCalledTimes(1);
    previewDeferred.resolve(policyPreview());
    await running;
    expect(state.policySaving.value).toBe(false);
    expect(state.policyPreview.value).not.toBe(null);
    await state.previewPolicy();
    expect(calls.post).toHaveBeenCalledTimes(2);
  });

  it('保存策略在等待确认期间收起：不发送 PUT，编辑状态重置', async () => {
    const calls = setup();
    calls.post.mockResolvedValueOnce(policyPreview());
    const confirmation = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(confirmation.promise);
    const { state } = await expandedBackups();
    state.openPolicyEditor();
    await state.previewPolicy();
    const running = state.savePolicy();
    await settle();
    state.toggle();
    await settle();
    confirmation.resolve('confirm');
    await running;
    expect(calls.put).not.toHaveBeenCalled();
    expect(state.editorOpen.value).toBe(false);
    expect(state.policySaving.value).toBe(false);
  });
});

describe('SystemBackups 产品修正回归：状态、残留、结果与行绑定', () => {
  const SECOND = 'b'.repeat(32);

  it('状态展示进行中发布的未知总数与失败结果的错误详情', async () => {
    setup({
      status: () =>
        status({
          active_run: run({
            origin: 'scheduled',
            status: 'publishing',
            set_id: 'f'.repeat(32),
            progress: { projects_done: 0, projects_total: null },
          }),
          last_outcome: run({
            origin: 'scheduled',
            status: 'failed',
            set_id: 'f'.repeat(32),
            progress: { projects_done: 0, projects_total: null },
            error: { code: 'SYSTEM_BACKUP_INTEGRITY_FAILED', detail: '合成发布校验失败' },
          }),
        }),
    });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    const text = wrapper.text();
    expect(text).toContain('定时 · 发布 · 0 个项目已处理（总数未知）');
    expect(text).toContain('SYSTEM_BACKUP_INTEGRITY_FAILED');
    expect(text).toContain('合成发布校验失败');
  });

  it('残留无法完整测量时显示已知下限标记与后端告警', async () => {
    setup({
      status: () =>
        status({
          storage: { ...status().storage, residual_bytes: 123 },
          warnings: [
            {
              code: 'SYSTEM_BACKUP_RESIDUAL_UNKNOWN',
              detail: '部分待回收残留无法完整测量，残留字节仅为已知下限。',
            },
          ],
        }),
    });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    const text = wrapper.text();
    expect(text).toContain('SYSTEM_BACKUP_RESIDUAL_UNKNOWN');
    expect(text).toContain('残留字节仅为已知下限');
    const storageList = wrapper.find('.system-backups-storage-list').text();
    expect(storageList).toContain('123 字节（已知下限');
  });

  it('策略与清理预览都展示后端警告，不隐藏风险提示', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    await clickText(wrapper, '编辑策略');
    calls.post.mockResolvedValueOnce(
      policyPreview({
        cleanup: {
          eligible: 1,
          protected: 1,
          eligible_bytes: 10,
          projected_retained_bytes: 5,
          warnings: [{ code: 'PWARN', detail: '策略预览警告' }],
        },
      }),
    );
    await clickText(wrapper, '预览影响');
    await settle();
    expect(wrapper.find('.system-backups-policy .system-backups-preview').text()).toContain(
      'PWARN：策略预览警告',
    );
    calls.post.mockResolvedValueOnce(
      cleanupPreview({ warnings: [{ code: 'CWARN', detail: '清理预览警告' }] }),
    );
    await clickText(wrapper, '预览定时清理');
    await settle();
    expect(wrapper.find('.system-backups-cleanup .system-backups-preview').text()).toContain(
      'CWARN：清理预览警告',
    );
  });

  it('清理结果区分部分、残留、无安全点、空操作与警告，不伪造成功', async () => {
    const calls = setup();
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    const runCleanup = async (previewPayload, resultPayload) => {
      ElMessage.success.mockClear();
      calls.post.mockResolvedValueOnce(previewPayload);
      calls.post.mockResolvedValueOnce(resultPayload);
      await clickText(wrapper, '预览定时清理');
      await settle();
      await clickText(wrapper, '执行定时清理');
      await settle();
    };
    await runCleanup(
      cleanupPreview({
        eligible: [
          { id: HEX32, byte_count: 100 },
          { id: SECOND, byte_count: 100 },
        ],
      }),
      cleanupResult({ removed_ids: [HEX32], cleanup_complete: false }),
    );
    expect(wrapper.text()).toContain('定时清理未完成：已确认删除 1/2 组');
    expect(ElMessage.success).not.toHaveBeenCalled();

    await runCleanup(
      cleanupPreview(),
      cleanupResult({ removed_ids: [], cleanup_complete: false, residual_bytes: 4096 }),
    );
    expect(wrapper.text()).toContain('定时清理未完成：仍有 4096 字节残留');
    expect(ElMessage.success).not.toHaveBeenCalled();

    await runCleanup(
      cleanupPreview(),
      cleanupResult({
        removed_ids: [],
        cleanup_complete: false,
        warnings: [{ code: 'SYSTEM_BACKUP_NO_SAFE_POINT', detail: '未建立安全保留点' }],
      }),
    );
    expect(wrapper.text()).toContain('定时清理未执行：未建立安全保留点，未删除任何集合');
    expect(ElMessage.success).not.toHaveBeenCalled();

    await runCleanup(
      cleanupPreview({ eligible: [], eligible_bytes: 0 }),
      cleanupResult({ removed_ids: [], cleanup_complete: true }),
    );
    expect(wrapper.text()).toContain('定时清理未执行：没有可清理的集合，未删除任何内容');
    expect(ElMessage.success).not.toHaveBeenCalled();

    await runCleanup(
      cleanupPreview(),
      cleanupResult({
        removed_ids: [HEX32],
        cleanup_complete: true,
        warnings: [{ code: 'WARN', detail: '部分备份无法验证，已保留且不会清理' }],
      }),
    );
    expect(wrapper.text()).toContain('定时清理已完成，但存在警告');
    expect(wrapper.text()).toContain('部分备份无法验证，已保留且不会清理');
    expect(ElMessage.success).not.toHaveBeenCalled();
  });

  it('删除受保护或未知结果标为未执行/未确认并保留选择，只有确认目标移除才清空', async () => {
    const calls = setup({ sets: () => page([setSummary()]) });
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    await clickText(wrapper, '查看项目');
    await settle();
    expect(wrapper.text()).toContain('项目A');
    ElMessage.success.mockClear();
    calls.post.mockResolvedValueOnce(cleanupPreview());
    calls.del.mockRejectedValueOnce(
      Object.assign(new Error('备份仍受保护，不能删除'), {
        status: 409,
        code: 'SYSTEM_BACKUP_PROTECTED',
      }),
    );
    await clickText(wrapper, '删除集合');
    await settle();
    expect(wrapper.text()).toContain('删除未执行：备份仍受保护，不能删除');
    expect(wrapper.text()).toContain('项目A');
    expect(ElMessage.success).not.toHaveBeenCalled();

    calls.post.mockResolvedValueOnce(cleanupPreview());
    calls.del.mockRejectedValueOnce(Object.assign(new Error('状态冲突'), { status: 409 }));
    await clickText(wrapper, '删除集合');
    await settle();
    expect(wrapper.text()).toContain('删除结果未确认：状态冲突');
    expect(wrapper.text()).toContain('项目A');

    calls.post.mockResolvedValueOnce(cleanupPreview());
    calls.del.mockRejectedValueOnce(
      Object.assign(new Error('当前平台不支持安全的备份删除'), {
        status: 422,
        code: 'SYSTEM_BACKUP_UNSUPPORTED',
      }),
    );
    await clickText(wrapper, '删除集合');
    await settle();
    expect(wrapper.text()).toContain('删除结果未确认：当前平台不支持安全的备份删除');
    expect(wrapper.text()).toContain('项目A');

    calls.post.mockResolvedValueOnce(cleanupPreview());
    calls.del.mockResolvedValueOnce(cleanupResult({ removed_ids: [], cleanup_complete: true }));
    await clickText(wrapper, '删除集合');
    await settle();
    expect(wrapper.text()).toContain('删除未完成：未确认目标集合已删除');
    expect(wrapper.text()).toContain('项目A');
    expect(ElMessage.success).not.toHaveBeenCalled();

    calls.post.mockResolvedValueOnce(cleanupPreview());
    calls.del.mockResolvedValueOnce(cleanupResult({ removed_ids: [HEX32], cleanup_complete: true }));
    await clickText(wrapper, '删除集合');
    await settle();
    expect(ElMessage.success).toHaveBeenCalledWith('完整备份集合已删除');
    expect(wrapper.text()).not.toContain('项目A');
    expect(wrapper.text()).not.toContain('删除未完成');
  });

  it('只有显式 removed_ids 命中当前所选集合才取消下载并清空选择，未命中保留', async () => {
    let listed = [setSummary(), setSummary({ id: SECOND })];
    const calls = setup({ sets: () => page(listed) });
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const { state } = await expandedBackups();
    await state.loadSets();
    await state.loadSetProjects();
    state.openProject(state.projects.value[0]);
    await settle();
    state.beforeId.value = HEX32;
    state.afterId.value = SECOND;
    state.comparison.value = { result_hash: HEX64 };
    const abort = vi.fn(async () => {});
    let seenSignal = null;
    calls.download.mockImplementation((_url, _writable, options = {}) => {
      seenSignal = options.signal;
      return new Promise((resolve, reject) => {
        options.signal.addEventListener('abort', () =>
          reject(Object.assign(new Error('下载已取消'), { status: 499 })),
        );
      });
    });
    const restore = installSavePicker(async () => ({
      createWritable: async () => ({ write: vi.fn(), close: vi.fn(), abort }),
      remove: vi.fn(async () => {}),
    }));
    try {
      const pendingDownload = state.downloadFullSet(HEX32);
      await settle();
      expect(seenSignal.aborted).toBe(false);
      calls.post.mockResolvedValueOnce(
        cleanupPreview({ eligible: [{ id: SECOND, byte_count: 100 }], eligible_bytes: 100 }),
      );
      calls.post.mockResolvedValueOnce(cleanupResult({ removed_ids: [SECOND], cleanup_complete: true }));
      await state.previewCleanup();
      await state.confirmCleanup();
      await settle();
      expect(seenSignal.aborted).toBe(false);
      expect(state.selectedSet.value.id).toBe(HEX32);
      expect(state.selectedProject.value).not.toBe(null);
      expect(state.comparison.value).not.toBe(null);
      expect(state.beforeId.value).toBe(HEX32);
      listed = [setSummary({ id: SECOND })];
      calls.post.mockResolvedValueOnce(cleanupPreview());
      calls.post.mockResolvedValueOnce(cleanupResult({ removed_ids: [HEX32], cleanup_complete: true }));
      await state.previewCleanup();
      await state.confirmCleanup();
      await settle();
      pendingDownload.catch(() => {});
      expect(seenSignal.aborted).toBe(true);
      expect(state.beforeId.value).toBe('');
      expect(state.afterId.value).toBe('');
      expect(state.comparison.value).toBe(null);
      expect(state.selectedProject.value).toBe(null);
      expect(state.selectedSet.value.id).toBe(SECOND);
    } finally {
      restore();
    }
  });

  it('两集合表格操作绑定当前已安装集合并提供可见原因、可聚焦描述与选中状态', async () => {
    const calls = setup({ sets: () => page([setSummary(), setSummary({ id: SECOND })]) });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    const buttons = (text) => wrapper.findAll('button').filter((node) => node.text() === text);
    expect(buttons('选择集合')).toHaveLength(2);
    expect(buttons('选择集合')[0].attributes('aria-pressed')).toBe('true');
    expect(buttons('选择集合')[1].attributes('aria-pressed')).toBe('false');
    expect(buttons('查看项目')[0].attributes('disabled')).toBeUndefined();
    expect(buttons('查看项目')[1].attributes('disabled')).toBeDefined();
    expect(buttons('下载完整备份')[0].attributes('disabled')).toBeUndefined();
    expect(buttons('下载完整备份')[1].attributes('disabled')).toBeDefined();
    const hintId = buttons('选择集合')[1].attributes('aria-describedby');
    expect(hintId).toBeTruthy();
    expect(wrapper.find(`#${hintId}`).text()).toContain('请先点击“选择集合”');
    expect(buttons('选择集合')[1].attributes('disabled')).toBeUndefined();
    const detail = deferred();
    calls.get.mockImplementationOnce((url) => {
      if (String(url).endsWith(`/sets/${SECOND}`)) return detail.promise;
      return Promise.reject(new Error(`unexpected GET ${url}`));
    });
    await buttons('选择集合')[1].trigger('click');
    await settle();
    expect(buttons('查看项目')[0].attributes('disabled')).toBeDefined();
    expect(buttons('查看项目')[1].attributes('disabled')).toBeDefined();
    expect(buttons('下载完整备份')[0].attributes('disabled')).toBeDefined();
    expect(buttons('下载完整备份')[1].attributes('disabled')).toBeDefined();
    detail.resolve({ set: setSummary({ id: SECOND }) });
    await settle();
    expect(buttons('选择集合')[0].attributes('aria-pressed')).toBe('false');
    expect(buttons('选择集合')[1].attributes('aria-pressed')).toBe('true');
    expect(buttons('查看项目')[0].attributes('disabled')).toBeDefined();
    expect(buttons('查看项目')[1].attributes('disabled')).toBeUndefined();
    await buttons('查看项目')[1].trigger('click');
    await settle();
    const projectCalls = calls.get.mock.calls
      .map(([url]) => String(url))
      .filter((url) => url.includes('/projects?'));
    expect(projectCalls.at(-1)).toContain(`/sets/${SECOND}/projects?`);
    const picker = vi.fn(async () => ({
      createWritable: async () => ({ write: vi.fn(), close: vi.fn(), abort: vi.fn() }),
      remove: vi.fn(async () => {}),
    }));
    const restore = installSavePicker(picker);
    try {
      await buttons('下载完整备份')[1].trigger('click');
      await settle();
      expect(picker).toHaveBeenCalledWith(
        expect.objectContaining({ suggestedName: `system-backup-${SECOND}.zip` }),
      );
    } finally {
      restore();
    }
  });

  it('行目标处理器直接拒绝未选中/读取中的目标，选择器在任一 await 前同步调用', async () => {
    const calls = setup({ sets: () => page([setSummary(), setSummary({ id: SECOND })]) });
    const { state } = await expandedBackups();
    await state.loadSets();
    const picker = vi.fn(async () => ({
      createWritable: async () => ({ write: vi.fn(), close: vi.fn(), abort: vi.fn() }),
      remove: vi.fn(async () => {}),
    }));
    const restore = installSavePicker(picker);
    try {
      await state.downloadFullSet(SECOND);
      expect(picker).not.toHaveBeenCalled();
      await state.loadSetProjects(1, SECOND);
      expect(
        calls.get.mock.calls.some(([url]) => String(url).includes(`/sets/${SECOND}/projects`)),
      ).toBe(false);
      const detail = deferred();
      calls.get.mockImplementationOnce(() => detail.promise);
      const selecting = state.openSet(SECOND);
      await settle();
      expect(state.selectionLoading.value).toBe(true);
      await state.loadSetProjects(1, HEX32);
      await state.downloadFullSet(HEX32);
      expect(picker).not.toHaveBeenCalled();
      detail.resolve({ set: setSummary({ id: SECOND }) });
      await selecting;
      expect(state.selectionLoading.value).toBe(false);
      await state.loadSetProjects(1, HEX32);
      expect(
        calls.get.mock.calls.some(([url]) => String(url).includes(`/sets/${HEX32}/projects`)),
      ).toBe(false);
      const pending = state.downloadFullSet(SECOND);
      expect(picker).toHaveBeenCalledTimes(1);
      await pending;
    } finally {
      restore();
    }
  });

  it('空清理返回未完成和警告时不显示已完成', async () => {
    const calls = setup();
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelSets(wrapper);
    calls.post.mockResolvedValueOnce(cleanupPreview({ eligible: [], eligible_bytes: 0 }));
    calls.post.mockResolvedValueOnce(cleanupResult({
      removed_ids: [],
      cleanup_complete: false,
      warnings: [{ code: 'WARN', detail: '保护状态改变，未执行清理' }],
    }));
    await clickText(wrapper, '预览定时清理');
    await settle();
    await clickText(wrapper, '执行定时清理');
    await settle();
    expect(wrapper.text()).toContain('定时清理未完成');
    expect(wrapper.text()).not.toContain('定时清理已完成');
    expect(wrapper.text()).toContain('保护状态改变，未执行清理');
    expect(ElMessage.success).not.toHaveBeenCalled();
  });

  it('切换集合立即清除旧项目、记录与比较，保留旧集合身份直到新详情安装', async () => {
    const calls = setup({ sets: () => page([setSummary(), setSummary({ id: SECOND })]) });
    const { state } = await expandedBackups();
    await state.loadSets();
    await state.loadSetProjects();
    state.openProject(state.projects.value[0]);
    await settle();
    state.beforeId.value = HEX32;
    state.afterId.value = SECOND;
    await state.compare();
    expect(state.projects.value).toHaveLength(1);
    expect(state.records.value.length).toBeGreaterThan(0);
    const detail = deferred();
    calls.get.mockImplementationOnce(() => detail.promise);
    const selecting = state.openSet(SECOND);
    await settle();
    expect(state.selectedSet.value.id).toBe(HEX32);
    expect(state.projects.value).toEqual([]);
    expect(state.records.value).toEqual([]);
    expect(state.comparison.value).toBe(null);
    expect(state.beforeId.value).toBe('');
    expect(state.afterId.value).toBe('');
    detail.resolve({ set: setSummary({ id: SECOND }) });
    await selecting;
    expect(state.selectedSet.value.id).toBe(SECOND);
    expect(state.projects.value).toEqual([]);
  });
});
