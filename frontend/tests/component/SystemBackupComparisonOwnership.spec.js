import { afterEach, describe, it, expect, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { ElMessage, ElMessageBox } from 'element-plus';
import { effectScope, ref } from 'vue';
import { api } from '../../src/composables/useApi.js';
import * as backups from '../../src/composables/useSystemBackups.js';
import { captureDownloads, deferred, settle } from './appTestHarness.js';
import SystemBackupsPanel from '../../src/components/SystemBackupsPanel.vue';

const SET_A = 'a'.repeat(32);
const SET_B = 'b'.repeat(32);
const RECORD_A = '1'.repeat(32);
const RECORD_B = '2'.repeat(32);
const OTHER_ID = '3'.repeat(32);
const HASH_A = 'c'.repeat(64);
const HASH_B = 'd'.repeat(64);
const MANIFEST = '9'.repeat(64);
const CONTENT_HASH = '8'.repeat(64);
const ARTIFACT_HASH = '7'.repeat(64);
const INCARNATION = 'e'.repeat(32);
const OTHER_INCARNATION = 'f'.repeat(32);

function policy() {
  return {
    schedule: { enabled: true, time: '02:00' },
    age: { enabled: true, days: 30 },
    size: { enabled: false, bytes: null },
  };
}

function run(overrides = {}) {
  return {
    id: SET_A,
    origin: 'manual',
    status: 'complete',
    created_at: '2026-12-13T01:00:00Z',
    capture_started_at: '2026-12-13T01:00:01Z',
    capture_completed_at: '2026-12-13T01:00:10Z',
    completed_at: '2026-12-13T01:00:20Z',
    set_id: SET_A,
    progress: { projects_done: 1, projects_total: 1 },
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
    id: SET_A,
    run_id: SET_A,
    origin: 'scheduled',
    captured_at: '2026-12-13T01:00:00Z',
    completed_at: '2026-12-13T01:00:20Z',
    byte_count: 100,
    project_count: 2,
    active_project_count: 2,
    manifest_sha256: MANIFEST,
    usable: true,
    protected_reasons: [],
    cleanup_complete: true,
    ...overrides,
  };
}

function project(overrides = {}) {
  return {
    project_id: 7,
    name: '项目A',
    deleted: false,
    incarnation: INCARNATION,
    records_count: 2,
    ...overrides,
  };
}

function record(overrides = {}) {
  return {
    id: RECORD_A,
    label: '正式版本',
    created_at: '2026-12-13T01:00:00Z',
    content_hash: CONTENT_HASH,
    kind: 'formal_pair',
    origin: 'manual',
    storage_source: 'full_set',
    capabilities: {},
    layout_hash: CONTENT_HASH,
    layout_mode: 'server_automatic',
    asset_hash: null,
    artifacts: [
      { kind: 'ecrf', byte_count: 8, sha256: ARTIFACT_HASH },
      { kind: 'acrf', byte_count: 8, sha256: ARTIFACT_HASH },
    ],
    ...overrides,
  };
}

function page(items, overrides = {}) {
  return { items, total: items.length, page: 1, limit: 20, ...overrides };
}

function cleanupPreview(overrides = {}) {
  return {
    preview_id: SET_A,
    preview_hash: HASH_A,
    expires_at: '2026-12-13T01:10:00Z',
    catalog_generation: 4,
    eligible: [{ id: SET_A, byte_count: 100 }],
    protected: [{ id: SET_B, reasons: ['latest_good'] }],
    eligible_bytes: 100,
    projected_retained_bytes: 50,
    warnings: [],
    ...overrides,
  };
}

function cleanupResult(overrides = {}) {
  return { cleanup_complete: true, removed_ids: [SET_A], residual_bytes: 0, warnings: [], ...overrides };
}

const openScopes = [];
afterEach(() => {
  for (const scope of openScopes.splice(0)) scope.stop();
});

function setup(overrides = {}) {
  const table = {
    policy: () => ({ generation: 1, policy: policy() }),
    status: () => status(),
    sets: () => page([setSummary()]),
    setDetail: (url) => ({ set: setSummary({ id: url.split('/').pop() }) }),
    setProjects: () => page([project()]),
    records: () => page([record()]),
    comparison: () => ({ result_hash: HASH_A }),
    ...overrides,
  };
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
    const target = String(url);
    if (target.includes('/comparison?')) return table.comparison(target);
    if (target.includes('/records?')) return table.records(target);
    if (target.includes('/projects?')) return table.setProjects(target);
    if (/\/sets\/[0-9a-f]{32}$/.test(target)) return table.setDetail(target);
    if (target.includes('/sets?')) return table.sets(target);
    if (target.endsWith('/policy')) return table.policy(target);
    if (target.endsWith('/status')) return table.status(target);
    throw new Error(`unexpected GET ${target}`);
  });
  const post = vi.spyOn(api, 'post').mockImplementation(async (url) => {
    const target = String(url);
    if (target.includes('/delete/preview') || target.endsWith('/cleanup/preview')) return cleanupPreview();
    if (target.endsWith('/cleanup')) return cleanupResult();
    throw new Error(`unexpected POST ${target}`);
  });
  const del = vi.spyOn(api, 'del').mockResolvedValue(cleanupResult());
  const original = vi.spyOn(api, 'getOriginal').mockResolvedValue({
    blob: new Blob(['report']),
    sha256: ARTIFACT_HASH,
  });
  return { get, post, del, original, table };
}

function isolatedBackups(active = ref(true), onAccessLost = vi.fn()) {
  const scope = effectScope();
  openScopes.push(scope);
  const state = scope.run(() => backups.useSystemBackups(active, onAccessLost));
  return { scope, active, state, onAccessLost };
}

async function selectedBackups(overrides = {}, onAccessLost = vi.fn()) {
  const calls = setup(overrides);
  const ctx = isolatedBackups(ref(true), onAccessLost);
  ctx.state.toggle();
  await settle();
  await ctx.state.loadSets();
  await settle();
  await ctx.state.loadSetProjects();
  ctx.state.openProject(ctx.state.projects.value[0]);
  await settle();
  return { ...ctx, calls };
}

function buttonsWithText(wrapper, text) {
  return wrapper.findAll('button').filter((node) => node.text() === text);
}

async function clickButton(wrapper, text, index = 0) {
  const button = buttonsWithText(wrapper, text)[index];
  if (!button) throw new Error(`missing button ${text}#${index}`);
  await button.trigger('click');
  await settle();
}

function beforeInput(wrapper) {
  return wrapper.get('input[aria-label="比较前记录 ID"]');
}

function afterInput(wrapper) {
  return wrapper.get('input[aria-label="比较后记录 ID"]');
}

function compareButton(wrapper) {
  return buttonsWithText(wrapper, '比较')[0];
}

function reportButton(wrapper) {
  return buttonsWithText(wrapper, '下载修订摘要')[0];
}

async function openPanelRecords(wrapper) {
  await clickButton(wrapper, '展开全局备份状态');
  await clickButton(wrapper, '加载备份集合');
  await clickButton(wrapper, '查看项目');
  await clickButton(wrapper, '查看记录');
}

describe('SystemBackupsPanel 比较上下文归属（真实挂载）', () => {
  it('切换集合立即清除比较忙碌与输入，旧集合迟到结果不发布且新集合可重新比较', async () => {
    const listed = [setSummary({ id: SET_A }), setSummary({ id: SET_B })];
    const calls = setup({ sets: () => page(listed) });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelRecords(wrapper);
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();

    const oldCompare = deferred();
    calls.table.comparison = () => oldCompare.promise;
    await clickButton(wrapper, '比较');
    expect(calls.get.mock.calls.filter(([url]) => String(url).includes('/comparison?')).length).toBe(1);

    await clickButton(wrapper, '选择集合', 1);
    await clickButton(wrapper, '查看项目', 1);
    await clickButton(wrapper, '查看记录');
    expect(beforeInput(wrapper).element.value).toBe('');
    expect(afterInput(wrapper).element.value).toBe('');
    expect(wrapper.text()).not.toContain(HASH_A);

    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    const newCompare = deferred();
    calls.table.comparison = () => newCompare.promise;
    await clickButton(wrapper, '比较');
    expect(calls.get.mock.calls.filter(([url]) => String(url).includes('/comparison?')).length).toBe(2);
    expect(compareButton(wrapper).attributes('disabled')).toBeDefined();

    oldCompare.resolve({ result_hash: HASH_B });
    await settle();
    expect(wrapper.text()).not.toContain(HASH_B);
    expect(compareButton(wrapper).attributes('disabled')).toBeDefined();

    newCompare.resolve({ result_hash: HASH_A });
    await settle();
    expect(wrapper.text()).toContain(HASH_A);
    expect(compareButton(wrapper).attributes('disabled')).toBeUndefined();
  });

  it('编辑任一比较 ID 立即清除结果并保留编辑，离开再回来不复活旧结果', async () => {
    setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelRecords(wrapper);
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    await clickButton(wrapper, '比较');
    expect(wrapper.text()).toContain(HASH_A);
    expect(reportButton(wrapper).attributes('disabled')).toBeUndefined();

    await beforeInput(wrapper).setValue(OTHER_ID);
    await settle();
    expect(wrapper.text()).not.toContain(HASH_A);
    expect(beforeInput(wrapper).element.value).toBe(OTHER_ID);
    expect(reportButton(wrapper).attributes('disabled')).toBeDefined();

    await beforeInput(wrapper).setValue(RECORD_A);
    await settle();
    expect(wrapper.text()).not.toContain(HASH_A);
    expect(reportButton(wrapper).attributes('disabled')).toBeDefined();

    await clickButton(wrapper, '比较');
    expect(wrapper.text()).toContain(HASH_A);
    await afterInput(wrapper).setValue(OTHER_ID);
    await settle();
    expect(wrapper.text()).not.toContain(HASH_A);
    expect(afterInput(wrapper).element.value).toBe(OTHER_ID);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    expect(wrapper.text()).not.toContain(HASH_A);
    expect(reportButton(wrapper).attributes('disabled')).toBeDefined();
  });

  it('比较进行中编辑输入立即解除忙碌并允许新比较，旧成功不发布且旧 finally 不解锁新请求', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelRecords(wrapper);
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();

    const oldCompare = deferred();
    calls.table.comparison = () => oldCompare.promise;
    await clickButton(wrapper, '比较');
    expect(compareButton(wrapper).attributes('disabled')).toBeDefined();

    await beforeInput(wrapper).setValue(OTHER_ID);
    await settle();
    expect(compareButton(wrapper).attributes('disabled')).toBeUndefined();

    const newCompare = deferred();
    calls.table.comparison = () => newCompare.promise;
    await clickButton(wrapper, '比较');
    expect(calls.get.mock.calls.filter(([url]) => String(url).includes('/comparison?')).length).toBe(2);
    expect(compareButton(wrapper).attributes('disabled')).toBeDefined();

    oldCompare.resolve({ result_hash: HASH_B });
    await settle();
    expect(wrapper.text()).not.toContain(HASH_B);
    expect(compareButton(wrapper).attributes('disabled')).toBeDefined();

    newCompare.resolve({ result_hash: HASH_A });
    await settle();
    expect(wrapper.text()).toContain(HASH_A);
    expect(compareButton(wrapper).attributes('disabled')).toBeUndefined();
  });

  it('迟到比较普通错误不显示也不解除新比较忙碌', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelRecords(wrapper);
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();

    const oldCompare = deferred();
    calls.table.comparison = () => oldCompare.promise;
    await clickButton(wrapper, '比较');
    await beforeInput(wrapper).setValue(OTHER_ID);
    await settle();

    const newCompare = deferred();
    calls.table.comparison = () => newCompare.promise;
    await clickButton(wrapper, '比较');
    expect(compareButton(wrapper).attributes('disabled')).toBeDefined();

    oldCompare.reject(Object.assign(new Error('旧请求失败'), { status: 500 }));
    await settle();
    expect(wrapper.text()).not.toContain('比较失败');
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(compareButton(wrapper).attributes('disabled')).toBeDefined();

    newCompare.resolve({ result_hash: HASH_A });
    await settle();
    expect(wrapper.text()).toContain(HASH_A);
    expect(compareButton(wrapper).attributes('disabled')).toBeUndefined();
  });

  it('修订摘要使用当前显示结果与有序 ID；反转 ID 后旧结果和报告不可用，新报告使用反向顺序', async () => {
    const calls = setup();
    calls.original.mockResolvedValue({ blob: new Blob(['report']), sha256: ARTIFACT_HASH });
    const files = captureDownloads();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelRecords(wrapper);
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    calls.table.comparison = () => ({ result_hash: HASH_A });
    await clickButton(wrapper, '比较');
    expect(wrapper.text()).toContain(HASH_A);
    await clickButton(wrapper, '下载修订摘要');
    expect(calls.original).toHaveBeenLastCalledWith(
      `/api/admin/system-backups/sets/${SET_A}/projects/7/comparison/report?before_id=${RECORD_A}&after_id=${RECORD_B}&result_hash=${HASH_A}`,
    );
    expect(files.clicks).toHaveLength(1);

    await beforeInput(wrapper).setValue(RECORD_B);
    await afterInput(wrapper).setValue(RECORD_A);
    await settle();
    expect(wrapper.text()).not.toContain(HASH_A);
    expect(reportButton(wrapper).attributes('disabled')).toBeDefined();

    calls.table.comparison = () => ({ result_hash: HASH_B });
    await clickButton(wrapper, '比较');
    expect(wrapper.text()).toContain(HASH_B);
    await clickButton(wrapper, '下载修订摘要');
    expect(calls.original).toHaveBeenLastCalledWith(
      `/api/admin/system-backups/sets/${SET_A}/projects/7/comparison/report?before_id=${RECORD_B}&after_id=${RECORD_A}&result_hash=${HASH_B}`,
    );
    expect(files.clicks).toHaveLength(2);
  });

  it('删除当前所选集合会清除比较忙碌/结果/输入，迟到比较不发布且新集合可比较', async () => {
    let listed = [setSummary({ id: SET_A }), setSummary({ id: SET_B })];
    const calls = setup({ sets: () => page(listed) });
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    calls.del.mockImplementation(async () => {
      listed = [setSummary({ id: SET_B })];
      return cleanupResult({ removed_ids: [SET_A], cleanup_complete: true });
    });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelRecords(wrapper);
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    const oldCompare = deferred();
    calls.table.comparison = () => oldCompare.promise;
    await clickButton(wrapper, '比较');

    await clickButton(wrapper, '删除集合', 0);
    await settle();
    expect(wrapper.text()).not.toContain(HASH_A);
    await clickButton(wrapper, '查看项目');
    await clickButton(wrapper, '查看记录');
    expect(beforeInput(wrapper).element.value).toBe('');
    expect(afterInput(wrapper).element.value).toBe('');

    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    const newCompare = deferred();
    calls.table.comparison = () => newCompare.promise;
    await clickButton(wrapper, '比较');
    expect(calls.get.mock.calls.filter(([url]) => String(url).includes('/comparison?')).length).toBe(2);
    expect(compareButton(wrapper).attributes('disabled')).toBeDefined();

    oldCompare.resolve({ result_hash: HASH_B });
    await settle();
    expect(wrapper.text()).not.toContain(HASH_B);
    expect(compareButton(wrapper).attributes('disabled')).toBeDefined();

    newCompare.resolve({ result_hash: HASH_A });
    await settle();
    expect(wrapper.text()).toContain(HASH_A);
  });

  it('同一集合内切换项目清除比较结果/输入/忙碌，重复选择同一项目不打断现有比较', async () => {
    const projectA = project({ project_id: 7, incarnation: INCARNATION });
    const projectB = project({ project_id: 8, name: '项目B', incarnation: OTHER_INCARNATION });
    const calls = setup({ setProjects: () => page([projectA, projectB]) });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await clickButton(wrapper, '展开全局备份状态');
    await clickButton(wrapper, '加载备份集合');
    await clickButton(wrapper, '查看项目');
    await clickButton(wrapper, '查看记录', 0);
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    await clickButton(wrapper, '比较');
    expect(wrapper.text()).toContain(HASH_A);

    await clickButton(wrapper, '查看记录', 1);
    expect(wrapper.text()).not.toContain(HASH_A);
    expect(beforeInput(wrapper).element.value).toBe('');
    expect(afterInput(wrapper).element.value).toBe('');

    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    calls.table.comparison = () => ({ result_hash: HASH_B });
    await clickButton(wrapper, '比较');
    expect(wrapper.text()).toContain(HASH_B);
    await clickButton(wrapper, '查看记录', 1);
    expect(wrapper.text()).toContain(HASH_B);
    expect(beforeInput(wrapper).element.value).toBe(RECORD_A);
    expect(afterInput(wrapper).element.value).toBe(RECORD_B);

    const pendingCompare = deferred();
    calls.table.comparison = () => pendingCompare.promise;
    await clickButton(wrapper, '比较');
    await clickButton(wrapper, '查看记录', 0);
    expect(beforeInput(wrapper).element.value).toBe('');
    expect(afterInput(wrapper).element.value).toBe('');
    expect(reportButton(wrapper).attributes('disabled')).toBeDefined();

    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    const newCompare = deferred();
    calls.table.comparison = () => newCompare.promise;
    await clickButton(wrapper, '比较');
    expect(calls.get.mock.calls.filter(([url]) => String(url).includes('/comparison?')).length).toBe(4);
    expect(compareButton(wrapper).attributes('disabled')).toBeDefined();
    pendingCompare.resolve({ result_hash: HASH_A });
    await settle();
    expect(wrapper.text()).not.toContain(HASH_A);
    expect(compareButton(wrapper).attributes('disabled')).toBeDefined();
    newCompare.resolve({ result_hash: HASH_B });
    await settle();
    expect(wrapper.text()).toContain(HASH_B);
  });

  it('重新加载项目列表清空所选项目并清除比较结果与输入', async () => {
    const calls = setup({ setProjects: () => page([project()]) });
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelRecords(wrapper);
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    await clickButton(wrapper, '比较');
    expect(wrapper.text()).toContain(HASH_A);

    await clickButton(wrapper, '查看项目');
    expect(wrapper.text()).not.toContain(HASH_A);
    await clickButton(wrapper, '查看记录', 0);
    expect(wrapper.text()).not.toContain(HASH_A);
    expect(beforeInput(wrapper).element.value).toBe('');
    expect(afterInput(wrapper).element.value).toBe('');
    expect(reportButton(wrapper).attributes('disabled')).toBeDefined();
    expect(calls.get.mock.calls.some(([url]) => String(url).includes('/comparison?'))).toBe(true);
  });

  it('收起面板重置比较忙碌/结果/输入，迟到比较不发布', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelRecords(wrapper);
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    const pendingCompare = deferred();
    calls.table.comparison = () => pendingCompare.promise;
    await clickButton(wrapper, '比较');
    await clickButton(wrapper, '收起系统完整备份');
    pendingCompare.resolve({ result_hash: HASH_A });
    await settle();
    expect(wrapper.text()).not.toContain(HASH_A);
    expect(buttonsWithText(wrapper, '展开全局备份状态')).toHaveLength(1);
  });

  it('实时面板比较 403 仍按原方式失去访问权限，即使请求已被输入编辑失效', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelRecords(wrapper);
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    const pendingCompare = deferred();
    calls.table.comparison = () => pendingCompare.promise;
    await clickButton(wrapper, '比较');
    await beforeInput(wrapper).setValue(OTHER_ID);
    await settle();
    pendingCompare.reject(Object.assign(new Error('权限失效'), { status: 403 }));
    await settle();
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(buttonsWithText(wrapper, '展开全局备份状态')).toHaveLength(1);
    expect(ElMessage.error).toHaveBeenCalledWith('备份比较被拒绝：权限失效');
  });

  it('会话令牌轮换与 storage 事件会重置面板并丢弃迟到比较结果', async () => {
    const calls = setup();
    const wrapper = mount(SystemBackupsPanel, { props: { active: true } });
    await settle();
    await openPanelRecords(wrapper);
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    const pendingCompare = deferred();
    calls.table.comparison = () => pendingCompare.promise;
    await clickButton(wrapper, '比较');
    localStorage.setItem('crf_token', 'rotated-comparison-session');
    pendingCompare.resolve({ result_hash: HASH_A });
    await settle();
    expect(wrapper.text()).not.toContain(HASH_A);
    expect(buttonsWithText(wrapper, '展开全局备份状态')).toHaveLength(1);
    expect(wrapper.emitted('access-lost')).toBeUndefined();

    await clickButton(wrapper, '展开全局备份状态');
    await clickButton(wrapper, '加载备份集合');
    await clickButton(wrapper, '查看项目');
    await clickButton(wrapper, '查看记录');
    await beforeInput(wrapper).setValue(RECORD_A);
    await afterInput(wrapper).setValue(RECORD_B);
    await settle();
    const secondCompare = deferred();
    calls.table.comparison = () => secondCompare.promise;
    await clickButton(wrapper, '比较');
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token', newValue: 'other-token' }));
    await settle();
    expect(buttonsWithText(wrapper, '展开全局备份状态')).toHaveLength(1);
    secondCompare.resolve({ result_hash: HASH_B });
    await settle();
    expect(wrapper.text()).not.toContain(HASH_B);
    expect(wrapper.emitted('access-lost')).toBeUndefined();
  });
});

describe('useSystemBackups 比较与修订摘要归属（真实组合函数）', () => {
  it('输入任一比较 ID 同步失效结果与忙碌并保留编辑，离开再回来不复活旧结果', async () => {
    const { state, calls } = await selectedBackups();
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    await state.compare();
    expect(state.comparison.value).toEqual({ result_hash: HASH_A });
    state.error.value = '其他操作失败';
    state.beforeId.value = OTHER_ID;
    expect(state.comparison.value).toBe(null);
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.beforeId.value).toBe(OTHER_ID);
    expect(state.error.value).toBe('其他操作失败');
    state.beforeId.value = RECORD_A;
    expect(state.comparison.value).toBe(null);
    await state.compare();
    expect(state.comparison.value).toEqual({ result_hash: HASH_A });
    state.afterId.value = OTHER_ID;
    expect(state.comparison.value).toBe(null);
    state.afterId.value = RECORD_B;
    expect(state.comparison.value).toBe(null);

    const delayed = deferred();
    calls.table.comparison = () => delayed.promise;
    const pending = state.compare();
    await settle();
    expect(state.comparisonLoading.value).toBe(true);
    state.beforeId.value = OTHER_ID;
    expect(state.comparisonLoading.value).toBe(false);
    state.beforeId.value = RECORD_A;
    expect(state.comparisonLoading.value).toBe(false);
    delayed.resolve({ result_hash: HASH_B });
    await pending;
    expect(state.comparison.value).toBe(null);
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.error.value).toBe('其他操作失败');
  });

  it('重复提交比较不递增代数也不发第二请求，迟到成功与 finally 不影响新比较', async () => {
    const { state, calls } = await selectedBackups();
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    const first = deferred();
    calls.table.comparison = () => first.promise;
    const running = state.compare();
    await settle();
    expect(state.comparisonLoading.value).toBe(true);
    await state.compare();
    expect(calls.get.mock.calls.filter(([url]) => String(url).includes('/comparison?')).length).toBe(1);
    first.resolve({ result_hash: HASH_A });
    await running;
    expect(state.comparison.value).toEqual({ result_hash: HASH_A });
    expect(state.comparisonLoading.value).toBe(false);

    const old = deferred();
    calls.table.comparison = () => old.promise;
    const oldRun = state.compare();
    await settle();
    state.beforeId.value = OTHER_ID;
    expect(state.comparisonLoading.value).toBe(false);
    const fresh = deferred();
    calls.table.comparison = () => fresh.promise;
    const freshRun = state.compare();
    await settle();
    expect(state.comparisonLoading.value).toBe(true);
    old.resolve({ result_hash: HASH_B });
    await oldRun;
    expect(state.comparison.value).toBe(null);
    expect(state.comparisonLoading.value).toBe(true);
    fresh.resolve({ result_hash: HASH_A });
    await freshRun;
    expect(state.comparison.value).toEqual({ result_hash: HASH_A });
    expect(state.comparisonLoading.value).toBe(false);
  });

  it('迟到比较普通错误不覆盖提示也不解除新比较忙碌', async () => {
    const { state, calls } = await selectedBackups();
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    const old = deferred();
    calls.table.comparison = () => old.promise;
    const oldRun = state.compare();
    await settle();
    state.beforeId.value = OTHER_ID;
    const fresh = deferred();
    calls.table.comparison = () => fresh.promise;
    const freshRun = state.compare();
    await settle();
    old.reject(Object.assign(new Error('旧请求失败'), { status: 500 }));
    await oldRun;
    expect(state.error.value).toBe('');
    expect(state.comparisonLoading.value).toBe(true);
    expect(ElMessage.error).not.toHaveBeenCalled();
    fresh.resolve({ result_hash: HASH_A });
    await freshRun;
    expect(state.comparison.value).toEqual({ result_hash: HASH_A });
    expect(state.comparisonLoading.value).toBe(false);
  });

  it('同一集合内切换项目清除比较，同一项目不变不打断；切换时迟到响应丢弃', async () => {
    const projectA = project({ project_id: 7, incarnation: INCARNATION });
    const projectB = project({ project_id: 8, name: '项目B', incarnation: OTHER_INCARNATION });
    const { state, calls } = await selectedBackups({ setProjects: () => page([projectA, projectB]) });
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    await state.compare();
    expect(state.comparison.value).toEqual({ result_hash: HASH_A });
    state.openProject({ ...projectA });
    expect(state.comparison.value).toEqual({ result_hash: HASH_A });
    expect(state.beforeId.value).toBe(RECORD_A);
    expect(state.afterId.value).toBe(RECORD_B);
    await settle();
    state.openProject(projectB);
    expect(state.selectedProject.value.project_id).toBe(8);
    expect(state.comparison.value).toBe(null);
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.beforeId.value).toBe('');
    expect(state.afterId.value).toBe('');
    await settle();

    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    const delayed = deferred();
    calls.table.comparison = () => delayed.promise;
    const pending = state.compare();
    await settle();
    state.openProject(projectA);
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.beforeId.value).toBe('');
    expect(state.afterId.value).toBe('');
    delayed.resolve({ result_hash: HASH_B });
    await pending;
    expect(state.comparison.value).toBe(null);
    expect(state.comparisonLoading.value).toBe(false);
  });

  it('项目列表重新加载清空所选项目并清除比较；读取失败保留现有比较', async () => {
    const { state, calls } = await selectedBackups();
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    await state.compare();
    calls.get.mockRejectedValueOnce(Object.assign(new Error('读取失败'), { status: 500 }));
    await state.loadSetProjects();
    expect(state.selectedProject.value).not.toBe(null);
    expect(state.comparison.value).toEqual({ result_hash: HASH_A });
    expect(state.beforeId.value).toBe(RECORD_A);
    expect(state.afterId.value).toBe(RECORD_B);
    await state.loadSetProjects();
    expect(state.selectedProject.value).toBe(null);
    expect(state.comparison.value).toBe(null);
    expect(state.beforeId.value).toBe('');
    expect(state.afterId.value).toBe('');
    expect(state.comparisonLoading.value).toBe(false);

    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    const delayed = deferred();
    calls.table.comparison = () => delayed.promise;
    const pending = state.compare();
    await settle();
    await state.loadSetProjects();
    expect(state.selectedProject.value).toBe(null);
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.beforeId.value).toBe('');
    delayed.resolve({ result_hash: HASH_B });
    await pending;
    expect(state.comparison.value).toBe(null);
  });

  it('收起、失活、认证失效与会话轮换清除比较并丢弃迟到响应', async () => {
    const { active, state, calls, onAccessLost } = await selectedBackups();
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    const first = deferred();
    calls.table.comparison = () => first.promise;
    const running = state.compare();
    await settle();
    state.toggle();
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.comparison.value).toBe(null);
    expect(state.beforeId.value).toBe('');
    expect(state.afterId.value).toBe('');
    first.resolve({ result_hash: HASH_A });
    await running;
    expect(state.comparison.value).toBe(null);

    state.toggle();
    await settle();
    await state.loadSets();
    await settle();
    await state.loadSetProjects();
    state.openProject(state.projects.value[0]);
    await settle();
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    const second = deferred();
    calls.table.comparison = () => second.promise;
    const running2 = state.compare();
    await settle();
    active.value = false;
    await settle();
    expect(state.expanded.value).toBe(false);
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.beforeId.value).toBe('');
    expect(state.afterId.value).toBe('');
    second.resolve({ result_hash: HASH_B });
    await running2;
    expect(state.comparison.value).toBe(null);

    active.value = true;
    await settle();
    state.toggle();
    await settle();
    await state.loadSets();
    await settle();
    await state.loadSetProjects();
    state.openProject(state.projects.value[0]);
    await settle();
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    const third = deferred();
    calls.table.comparison = () => third.promise;
    const running3 = state.compare();
    await settle();
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    expect(state.expanded.value).toBe(false);
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.beforeId.value).toBe('');
    third.resolve({ result_hash: HASH_A });
    await running3;
    expect(state.comparison.value).toBe(null);

    state.toggle();
    await settle();
    await state.loadSets();
    await settle();
    await state.loadSetProjects();
    state.openProject(state.projects.value[0]);
    await settle();
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    const fourth = deferred();
    calls.table.comparison = () => fourth.promise;
    const running4 = state.compare();
    await settle();
    localStorage.setItem('crf_token', 'rotated-comparison-session');
    fourth.resolve({ result_hash: HASH_B });
    await running4;
    expect(state.expanded.value).toBe(false);
    expect(state.comparison.value).toBe(null);
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.beforeId.value).toBe('');
    expect(state.afterId.value).toBe('');
    expect(onAccessLost).not.toHaveBeenCalled();
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('清理确认明确删除当前集合时同步清除比较忙碌/结果/输入，迟到响应不发布', async () => {
    const { state, calls } = await selectedBackups();
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    calls.table.sets = () => page([]);
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    const delayed = deferred();
    calls.table.comparison = () => delayed.promise;
    const running = state.compare();
    await settle();
    calls.post.mockResolvedValueOnce(cleanupPreview());
    calls.post.mockResolvedValueOnce(cleanupResult({ removed_ids: [SET_A], cleanup_complete: true }));
    await state.previewCleanup();
    await state.confirmCleanup();
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.comparison.value).toBe(null);
    expect(state.beforeId.value).toBe('');
    expect(state.afterId.value).toBe('');
    delayed.resolve({ result_hash: HASH_A });
    await running;
    expect(state.comparison.value).toBe(null);
  });

  it('修订摘要绑定当前显示结果与有序 ID；反转 ID 后使用反向顺序和新哈希', async () => {
    const { state, calls } = await selectedBackups();
    const files = captureDownloads();
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    calls.table.comparison = () => ({ result_hash: HASH_A });
    await state.compare();
    await state.downloadReport();
    expect(calls.original).toHaveBeenLastCalledWith(
      `/api/admin/system-backups/sets/${SET_A}/projects/7/comparison/report?before_id=${RECORD_A}&after_id=${RECORD_B}&result_hash=${HASH_A}`,
    );
    expect(files.clicks).toHaveLength(1);
    expect(files.clicks[0]).toMatchObject({ download: 'system-backup-comparison.docx' });

    state.beforeId.value = RECORD_B;
    state.afterId.value = RECORD_A;
    expect(state.comparison.value).toBe(null);
    await state.downloadReport();
    expect(calls.original).toHaveBeenCalledTimes(1);
    calls.table.comparison = () => ({ result_hash: HASH_B });
    await state.compare();
    await state.downloadReport();
    expect(calls.original).toHaveBeenLastCalledWith(
      `/api/admin/system-backups/sets/${SET_A}/projects/7/comparison/report?before_id=${RECORD_B}&after_id=${RECORD_A}&result_hash=${HASH_B}`,
    );
    expect(files.clicks).toHaveLength(2);
  });

  it('迟到修订摘要成功或错误不影响新显示结果，同对重跑也按代次丢弃', async () => {
    const { state, calls } = await selectedBackups();
    const files = captureDownloads();
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    const sameResult = { result_hash: HASH_A };
    calls.table.comparison = () => sameResult;
    await state.compare();
    const firstDisplayed = state.comparison.value;

    const reportEdit = deferred();
    calls.original.mockReturnValueOnce(reportEdit.promise);
    const downloading = state.downloadReport();
    await settle();
    state.beforeId.value = OTHER_ID;
    reportEdit.resolve({ blob: new Blob(['late']), sha256: ARTIFACT_HASH });
    await downloading;
    expect(files.clicks).toHaveLength(0);
    expect(files.create).not.toHaveBeenCalled();

    state.beforeId.value = RECORD_A;
    await state.compare();
    expect(state.comparison.value).toBe(firstDisplayed);
    const reportRerun = deferred();
    calls.original.mockReturnValueOnce(reportRerun.promise);
    const oldDownload = state.downloadReport();
    await settle();
    await state.compare();
    reportRerun.resolve({ blob: new Blob(['late']), sha256: ARTIFACT_HASH });
    await oldDownload;
    expect(files.clicks).toHaveLength(0);
    expect(files.create).not.toHaveBeenCalled();

    const reportError = deferred();
    calls.original.mockReturnValueOnce(reportError.promise);
    const errorDownload = state.downloadReport();
    await settle();
    await state.compare();
    reportError.reject(Object.assign(new Error('报告失败'), { status: 500 }));
    await errorDownload;
    expect(state.error.value).toBe('');
    expect(ElMessage.error).not.toHaveBeenCalled();

    const reportSwitch = deferred();
    calls.original.mockReturnValueOnce(reportSwitch.promise);
    const switchDownload = state.downloadReport();
    await settle();
    state.openProject(project({ project_id: 8, name: '项目B' }));
    await settle();
    reportSwitch.reject(Object.assign(new Error('报告失败'), { status: 500 }));
    await switchDownload;
    expect(state.error.value).toBe('');
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('实时面板上的比较 403 仍按原有方式失去访问权限，即使请求已被编辑失效', async () => {
    const { state, calls, onAccessLost } = await selectedBackups();
    state.beforeId.value = RECORD_A;
    state.afterId.value = RECORD_B;
    const delayed = deferred();
    calls.table.comparison = () => delayed.promise;
    const running = state.compare();
    await settle();
    state.beforeId.value = OTHER_ID;
    expect(state.comparisonLoading.value).toBe(false);
    delayed.reject(Object.assign(new Error('权限失效'), { status: 403 }));
    await running;
    expect(onAccessLost).toHaveBeenCalledTimes(1);
    expect(state.expanded.value).toBe(false);
    expect(state.comparisonLoading.value).toBe(false);
    expect(state.comparison.value).toBe(null);
    expect(state.beforeId.value).toBe('');
    expect(ElMessage.error).toHaveBeenCalledWith('备份比较被拒绝：权限失效');
  });
});
