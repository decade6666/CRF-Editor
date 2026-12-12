import { describe, it, expect, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { defineComponent, h, KeepAlive, ref } from 'vue';
import { ElMessage, ElMessageBox, ElOption, ElPagination, ElSelect } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import DesignBaselinesView from '../../src/components/DesignBaselinesView.vue';
import DesignBaselinePreview from '../../src/components/DesignBaselinePreview.vue';

const SCHEDULED = 'b'.repeat(32);
const PROTECTION = 'c'.repeat(32);
const DELETE_URL = `/api/admin/projects/11/quick-history/${SCHEDULED}`;
const FIRST_PAGE = '/api/admin/projects/11/design-history?limit=20&offset=0';
const NOT_SENT = '确认期间本页已切换或重置，项目「项目A」的快速记录 #12 的删除请求未发送';
const SNAPSHOT = {
  schema_version: 1,
  project: { id: 11, name: '冻结项目' },
  asset_references: { company_logo: null },
  tables: {
    form: [{ id: 21, name: '快速表单', code: 'FORM', domain: 'Lb', paper_orientation: 'portrait' }],
    form_field: [{ id: 51, form_id: 21, field_definition_id: 41, order_index: 1, inline_mark: 0 }],
    field_definition: [{ id: 41, variable_name: 'FIELD', label: '快速字段', field_type: '文本' }],
    codelist: [],
    codelist_option: [],
    unit: [],
    visit: [],
    visit_form: [],
    field: [],
  },
};

function quick(overrides = {}) {
  return {
    id: SCHEDULED,
    project_id: 11,
    kind: 'data_only',
    origin: 'scheduled',
    capture_seq: 12,
    label: '快速记录12',
    remark: '',
    created_at: '2026-11-19T01:00:00Z',
    creator_name: '',
    stored_bytes: 1024,
    expanded_bytes: 2048,
    content_hash: '1'.repeat(64),
    restorable_hash: '2'.repeat(64),
    ...overrides,
  };
}

const protection = () =>
  quick({ id: PROTECTION, origin: 'restore_protection', capture_seq: 11, label: '恢复前保护11' });

const formal = () => ({
  id: 'a'.repeat(32),
  project_id: 11,
  kind: 'formal_pair',
  label: '已保存留档',
  remark: '',
  creator_name: '管理员',
  created_at: '2026-11-20T01:00:00Z',
  origin: 'manual',
  artifacts: [],
});

function deleted(overrides = {}) {
  return { deleted: true, id: SCHEDULED, capture_seq: 12, origin: 'scheduled', stored_bytes: 1024, ...overrides };
}

function routes(rows = [quick(), protection()]) {
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
    if (url.startsWith('/api/admin/design-baseline-projects'))
      return {
        items: [
          { id: 11, name: '项目A', owner_username: '用户A' },
          { id: 12, name: '项目B', owner_username: '用户B' },
        ],
        total: 2,
      };
    if (url.includes('/design-history?')) {
      const items = rows.filter((row) => row.project_id === Number(url.match(/projects\/(\d+)/)[1]));
      const formalTotal = items.filter((row) => row.kind === 'formal_pair').length;
      return {
        items,
        total: items.length,
        formal_total: formalTotal,
        quick_total: items.length - formalTotal,
        limit: 20,
        offset: 0,
      };
    }
    if (url.endsWith(`/design-history/${SCHEDULED}`)) return { ...quick(), snapshot: SNAPSHOT };
    throw new Error(`unexpected GET ${url}`);
  });
  vi.spyOn(api, 'post').mockRejectedValue(new Error('unexpected POST'));
  vi.spyOn(api, 'put').mockRejectedValue(new Error('unexpected PUT'));
  const del = vi.spyOn(api, 'del').mockResolvedValue(deleted());
  return { get, del };
}

const historyReads = (calls) => calls.get.mock.calls.filter(([url]) => url.includes('/design-history?')).length;

function deferred() {
  let resolve;
  const promise = new Promise((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function projectSelect(wrapper) {
  return wrapper.findAllComponents(ElSelect).find((item) => item.attributes('data-test') === 'archive-project');
}

async function selected(wrapper, id = 11) {
  projectSelect(wrapper).vm.$emit('update:modelValue', id);
  await flushPromises();
}

async function mounted() {
  const wrapper = mount(DesignBaselinesView);
  await flushPromises();
  await selected(wrapper);
  return wrapper;
}

function rowButtons(wrapper, index) {
  return wrapper.findAll('.archive-table .el-table__body tbody tr')[index].findAll('button');
}

async function rowButton(wrapper, index, text) {
  const target = rowButtons(wrapper, index).find((node) => node.text() === text);
  if (!target) throw new Error(`missing row button ${text}`);
  await target.trigger('click');
  await flushPromises();
}

const deleteButtons = (wrapper) => wrapper.findAll('.archive-table button').filter((node) => node.text() === '删除记录');

function failure(message, status, code) {
  return Object.assign(new Error(message), { status, ...(code ? { code } : {}) });
}

describe('快速记录的显式删除', () => {
  it('两种来源的快速行都可删除；取消不发请求，确认文字说明永久损失、回执保留、序号不复用和审阅占用', async () => {
    const calls = routes();
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    const wrapper = await mounted();
    // S4c-2a 在「查看设计」与「删除记录」之间加入「预览恢复」（只预览，不执行恢复）。
    expect([0, 1].map((index) => rowButtons(wrapper, index).map((node) => node.text()))).toEqual([
      ['查看设计', '预览恢复', '删除记录'],
      ['查看设计', '预览恢复', '删除记录'],
    ]);
    const reads = historyReads(calls);
    await rowButton(wrapper, 1, '删除记录');
    const [text, title, options] = confirm.mock.calls[0];
    expect(title).toBe('删除快速记录');
    expect(text).toContain('项目「项目A」的快速记录「恢复前保护11」（#11）');
    for (const phrase of [
      '永久删除',
      '无法再查看、比较或恢复',
      '恢复回执仍会保留',
      '采集序号不会被重新使用',
      '正在被恢复审阅使用的记录不能删除',
    ])
      expect(text).toContain(phrase);
    expect(options).toMatchObject({ type: 'warning', confirmButtonText: '删除记录', cancelButtonText: '保留记录' });
    expect(deleteButtons(wrapper).map((node) => node.attributes('aria-label'))).toEqual([
      '删除记录 #12',
      '删除记录 #11',
    ]);
    expect(calls.del).not.toHaveBeenCalled();
    expect(historyReads(calls)).toBe(reads);
    expect(deleteButtons(wrapper).every((node) => node.attributes('disabled') === undefined)).toBe(true);
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(ElMessage.warning).not.toHaveBeenCalled();
  });

  it('所选项目已不在当前载入的项目列表中（另一页或已被移除）时，确认文字改用项目编号指明对象', async () => {
    const calls = routes();
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    const wrapper = await mounted();
    const ordinary = calls.get.getMockImplementation();
    calls.get.mockImplementation(async (url) =>
      url.startsWith('/api/admin/design-baseline-projects')
        ? { items: [{ id: 12, name: '项目B', owner_username: '用户B' }], total: 1 }
        : ordinary(url),
    );
    await wrapper
      .findAll('button')
      .find((node) => node.text() === '刷新项目')
      .trigger('click');
    await flushPromises();
    await rowButton(wrapper, 0, '删除记录');
    expect(confirm.mock.calls[0][0]).toContain('将永久删除项目 #11 的快速记录「快速记录12」（#12）');
    expect(calls.del).not.toHaveBeenCalled();
  });

  it('确认后按行绑定的精确地址和请求体只删除一次；身份一致时关闭该记录详情并只刷新一次', async () => {
    const calls = routes();
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    await rowButton(wrapper, 0, '查看设计');
    expect(wrapper.findComponent(DesignBaselinePreview).exists()).toBe(true);
    const reads = historyReads(calls);
    await rowButton(wrapper, 0, '删除记录');
    expect(calls.del).toHaveBeenCalledTimes(1);
    expect(calls.del).toHaveBeenCalledWith(DELETE_URL, { data: { confirm_history_loss: true }, withResponse: true });
    expect(wrapper.findComponent(DesignBaselinePreview).exists()).toBe(false);
    expect(ElMessage.success).toHaveBeenCalledWith('快速记录 #12 已删除');
    expect(historyReads(calls)).toBe(reads + 1);
    expect(calls.get).toHaveBeenLastCalledWith(FIRST_PAGE);
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('删除其他记录时不关闭正在查看的详情', async () => {
    const calls = routes();
    calls.del.mockResolvedValue(
      deleted({ id: PROTECTION, capture_seq: 11, origin: 'restore_protection', stored_bytes: 1024 }),
    );
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    await rowButton(wrapper, 0, '查看设计');
    await rowButton(wrapper, 1, '删除记录');
    expect(calls.del).toHaveBeenCalledWith(`/api/admin/projects/11/quick-history/${PROTECTION}`, {
      data: { confirm_history_loss: true },
      withResponse: true,
    });
    expect(ElMessage.success).toHaveBeenCalledWith('快速记录 #11 已删除');
    expect(wrapper.findComponent(DesignBaselinePreview).exists()).toBe(true);
  });

  it('删除响应与所选行不一致时，也关闭该记录已打开的详情', async () => {
    const calls = routes();
    calls.del.mockResolvedValue(deleted({ capture_seq: 13 }));
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    await rowButton(wrapper, 0, '查看设计');
    expect(wrapper.findComponent(DesignBaselinePreview).exists()).toBe(true);
    await rowButton(wrapper, 0, '删除记录');
    expect(ElMessage.success).not.toHaveBeenCalled();
    expect(wrapper.findComponent(DesignBaselinePreview).exists()).toBe(false);
  });

  it.each([
    ['编号', deleted({ id: 'd'.repeat(32) })],
    ['序号', deleted({ capture_seq: 13 })],
    ['来源', deleted({ origin: 'restore_protection' })],
    ['删除标记', deleted({ deleted: false })],
    ['空响应', null],
  ])('删除响应的%s与所选行不一致：不报成功，按结果未确认处理并只刷新一次', async (_name, response) => {
    const calls = routes();
    calls.del.mockResolvedValue(response);
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    const reads = historyReads(calls);
    await rowButton(wrapper, 0, '删除记录');
    expect(ElMessage.success).not.toHaveBeenCalled();
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('快速记录 #12 的删除结果未确认'));
    expect(wrapper.text()).toContain('与所选记录不一致');
    expect(calls.del).toHaveBeenCalledTimes(1);
    expect(historyReads(calls)).toBe(reads + 1);
  });

  const REFUSED = '快速记录 #12 未执行删除：';
  const UNKNOWN = '快速记录 #12 的删除结果未确认';
  it.each([
    ['409 审阅占用', failure('快速历史正在用于审阅，暂时不能删除', 409, 'BASELINE_BUSY'), REFUSED],
    ['404 不存在', failure('快速快照不存在或不属于本项目', 404, 'QUICK_SNAPSHOT_NOT_FOUND'), REFUSED],
    [
      '500 结果未确认',
      failure('快速历史删除结果未确认，请重新读取列表核对，不要自动重试', 500, 'QUICK_SNAPSHOT_DELETE_FAILED'),
      UNKNOWN,
    ],
    ['502 网关', failure('请求失败', 502), UNKNOWN],
    ['传输中断', new TypeError('Failed to fetch'), UNKNOWN],
  ])('%s：只发一次删除、只刷新一次，并如实说明结果', async (_name, error, wording) => {
    const calls = routes();
    calls.del.mockRejectedValue(error);
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    const reads = historyReads(calls);
    await rowButton(wrapper, 0, '删除记录');
    expect(calls.del).toHaveBeenCalledTimes(1);
    expect(historyReads(calls)).toBe(reads + 1);
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining(wording));
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining(error.message));
    expect(ElMessage.success).not.toHaveBeenCalled();
    expect(deleteButtons(wrapper).every((node) => node.attributes('disabled') === undefined)).toBe(true);
  });

  it.each([401, 403])('删除被 %s 拒绝且会话未结束：清空项目选择、记录和项目列表，不再刷新', async (status) => {
    const calls = routes();
    calls.del.mockRejectedValue(failure('需要重新认证', status));
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    const reads = historyReads(calls);
    await rowButton(wrapper, 0, '删除记录');
    expect(calls.del).toHaveBeenCalledTimes(1);
    expect(historyReads(calls)).toBe(reads);
    expect(projectSelect(wrapper).props('modelValue')).toBe(null);
    expect(projectSelect(wrapper).findAllComponents(ElOption)).toHaveLength(0);
    expect(wrapper.find('.archive-table').text()).not.toContain('快速记录12');
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('快速记录 #12 未执行删除：需要重新认证'));
  });

  it('真实 401 先触发会话失效：清空项目与列表，不刷新、不报错，页面未卸载时只给一次迟到提示', async () => {
    const calls = routes();
    calls.del.mockImplementation(async () => {
      window.dispatchEvent(new CustomEvent('crf:auth-expired'));
      throw failure('登录已过期，请重新登录', 401);
    });
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    const reads = historyReads(calls);
    await rowButton(wrapper, 0, '删除记录');
    expect(calls.del).toHaveBeenCalledTimes(1);
    expect(historyReads(calls)).toBe(reads);
    expect(projectSelect(wrapper).props('modelValue')).toBe(null);
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(ElMessage.warning).toHaveBeenCalledWith(
      '项目「项目A」的快速记录 #12 未执行删除（结果返回前本页已切换或重置）：登录已过期，请重新登录',
    );
  });

  it.each([
    ['结果未确认', 20, () => Promise.reject(failure('请求失败', 502))],
    ['明确拒绝', 20, () => Promise.reject(failure('快速历史正在用于审阅，暂时不能删除', 409, 'BASELINE_BUSY'))],
    ['身份一致的成功', 0, () => deleted()],
    ['身份不一致的成功响应', 20, () => deleted({ capture_seq: 13 })],
  ])('在第 2 页删除，%s：重新读取 offset=%s 的那一页', async (_name, offset, settle) => {
    const calls = routes();
    const ordinary = calls.get.getMockImplementation();
    calls.get.mockImplementation(async (url) =>
      url.includes('/design-history?') ? { ...(await ordinary(url)), total: 25, quick_total: 25 } : ordinary(url),
    );
    calls.del.mockImplementation(settle);
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    wrapper.findComponent(ElPagination).vm.$emit('current-change', 2);
    await flushPromises();
    const reads = historyReads(calls);
    await rowButton(wrapper, 0, '删除记录');
    expect(historyReads(calls)).toBe(reads + 1);
    expect(calls.get).toHaveBeenLastCalledWith(`/api/admin/projects/11/design-history?limit=20&offset=${offset}`);
  });

  it('删除在途时翻到第 1 页：结果返回后仍重新读取点击时所在的第 2 页', async () => {
    const calls = routes();
    const ordinary = calls.get.getMockImplementation();
    calls.get.mockImplementation(async (url) =>
      url.includes('/design-history?') ? { ...(await ordinary(url)), total: 25, quick_total: 25 } : ordinary(url),
    );
    const delayed = deferred();
    calls.del.mockReturnValue(delayed.promise);
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    wrapper.findComponent(ElPagination).vm.$emit('current-change', 2);
    await flushPromises();
    await rowButton(wrapper, 0, '删除记录');
    wrapper.findComponent(ElPagination).vm.$emit('current-change', 1);
    await flushPromises();
    expect(calls.get).toHaveBeenLastCalledWith(FIRST_PAGE);
    delayed.resolve(deleted({ capture_seq: 13 }));
    await flushPromises();
    expect(calls.get).toHaveBeenLastCalledWith('/api/admin/projects/11/design-history?limit=20&offset=20');
  });

  it('第 2 页的删除被拒且列表已缩到 20 条以内：分页器把页码移回仍存在的第 1 页并读取，不停在空页', async () => {
    const calls = routes();
    const ordinary = calls.get.getMockImplementation();
    let shrunk = false;
    calls.get.mockImplementation(async (url) => {
      if (!url.includes('/design-history?')) return ordinary(url);
      const listed = await ordinary(url);
      if (!shrunk) return { ...listed, total: 25, quick_total: 25 };
      const remaining = url.endsWith('offset=20') ? [] : listed.items.filter((row) => row.id !== SCHEDULED);
      return { ...listed, items: remaining, total: 20, quick_total: 20 };
    });
    calls.del.mockImplementation(async () => {
      shrunk = true;
      throw failure('快速快照不存在或不属于本项目', 404, 'QUICK_SNAPSHOT_NOT_FOUND');
    });
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    wrapper.findComponent(ElPagination).vm.$emit('current-change', 2);
    await flushPromises();
    const reads = historyReads(calls);
    await rowButton(wrapper, 0, '删除记录');
    await flushPromises();
    expect(historyReads(calls)).toBe(reads + 2);
    expect(calls.get).toHaveBeenLastCalledWith(FIRST_PAGE);
    expect(deleteButtons(wrapper).map((node) => node.attributes('aria-label'))).toEqual(['删除记录 #11']);
    expect(wrapper.text()).not.toContain('当前无历史记录');
    expect(wrapper.findComponent(ElPagination).exists()).toBe(false);
    expect(wrapper.text()).toContain('快速记录 #12 未执行删除：快速快照不存在');
  });

  it('先被拒绝、再次删除成功后，清除旧的拒绝横幅', async () => {
    const calls = routes();
    calls.del
      .mockRejectedValueOnce(failure('快速历史正在用于审阅，暂时不能删除', 409, 'BASELINE_BUSY'))
      .mockResolvedValueOnce(deleted());
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    await rowButton(wrapper, 0, '删除记录');
    expect(wrapper.text()).toContain('快速记录 #12 未执行删除：快速历史正在用于审阅');
    await rowButton(wrapper, 0, '删除记录');
    expect(ElMessage.success).toHaveBeenCalledWith('快速记录 #12 已删除');
    expect(wrapper.text()).not.toContain('未执行删除');
  });

  it('删除在途时离开再返回：按钮恢复可用，第二次删除独立进行，第一次的迟到结果不结束第二次', async () => {
    const calls = routes();
    const first = deferred();
    const second = deferred();
    calls.del.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    const enabled = () => deleteButtons(wrapper).every((node) => node.attributes('disabled') === undefined);
    await rowButton(wrapper, 0, '删除记录');
    expect(enabled()).toBe(false);
    await selected(wrapper, 12);
    await selected(wrapper, 11);
    expect(enabled()).toBe(true);
    await rowButton(wrapper, 1, '删除记录');
    expect(calls.del).toHaveBeenCalledTimes(2);
    expect(enabled()).toBe(false);
    first.resolve(deleted());
    await flushPromises();
    expect(ElMessage.warning).toHaveBeenCalledWith(
      '项目「项目A」的快速记录 #12 已删除；结果返回前本页已切换或重置，列表未刷新',
    );
    expect(enabled()).toBe(false);
    second.resolve(deleted({ id: PROTECTION, capture_seq: 11, origin: 'restore_protection' }));
    await flushPromises();
    expect(ElMessage.success).toHaveBeenCalledWith('快速记录 #11 已删除');
    expect(enabled()).toBe(true);
    expect(calls.del).toHaveBeenCalledTimes(2);
  });

  const departures = [
    ['切换项目', async (wrapper) => selected(wrapper, 12)],
    [
      '项目 A→B→A',
      async (wrapper) => {
        await selected(wrapper, 12);
        await selected(wrapper, 11);
      },
    ],
    ['会话失效', async () => window.dispatchEvent(new CustomEvent('crf:auth-expired'))],
    ['跨标签页退出', async () => window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' }))],
    ['静默会话变化', async () => localStorage.setItem('crf_token', 'unit-quick-delete-session-change')],
  ];

  it.each(departures)('确认框返回前%s：迟到的确认不发送删除，并提示请求未发送', async (_name, depart) => {
    const calls = routes();
    const delayed = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(delayed.promise);
    const wrapper = await mounted();
    const removing = rowButton(wrapper, 0, '删除记录');
    await depart(wrapper);
    delayed.resolve('confirm');
    await removing;
    await flushPromises();
    expect(calls.del).not.toHaveBeenCalled();
    expect(ElMessage.warning).toHaveBeenCalledWith(NOT_SENT);
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('确认框返回前离开 KeepAlive 页面再返回：迟到的确认不发送删除', async () => {
    const calls = routes();
    const delayed = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(delayed.promise);
    const shown = ref(true);
    const wrapper = mount(
      defineComponent({ setup: () => () => h(KeepAlive, () => (shown.value ? h(DesignBaselinesView) : null)) }),
    );
    await flushPromises();
    const host = wrapper.findComponent(DesignBaselinesView);
    await selected(host);
    const removing = rowButton(host, 0, '删除记录');
    shown.value = false;
    await flushPromises();
    shown.value = true;
    await flushPromises();
    delayed.resolve('confirm');
    await removing;
    await flushPromises();
    expect(calls.del).not.toHaveBeenCalled();
    expect(ElMessage.warning).toHaveBeenCalledWith(NOT_SENT);
  });

  it('确认框返回前卸载：不发送删除，也不提示', async () => {
    const calls = routes();
    const delayed = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(delayed.promise);
    const wrapper = await mounted();
    const removing = rowButton(wrapper, 0, '删除记录');
    wrapper.unmount();
    delayed.resolve('confirm');
    await removing;
    await flushPromises();
    expect(calls.del).not.toHaveBeenCalled();
    expect(ElMessage.warning).not.toHaveBeenCalled();
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it.each([
    ['身份一致的成功', () => deleted(), '项目「项目A」的快速记录 #12 已删除；结果返回前本页已切换或重置，列表未刷新'],
    [
      '明确拒绝',
      () => Promise.reject(failure('快速历史正在用于审阅，暂时不能删除', 409, 'BASELINE_BUSY')),
      '项目「项目A」的快速记录 #12 未执行删除（结果返回前本页已切换或重置）：快速历史正在用于审阅，暂时不能删除',
    ],
    [
      '5xx',
      () => Promise.reject(failure('请求失败', 502)),
      '项目「项目A」的快速记录 #12 的删除结果未确认；结果返回前本页已切换或重置，请回到该项目重新读取记录核对',
    ],
    [
      '身份不一致的成功',
      () => deleted({ capture_seq: 13 }),
      '项目「项目A」的快速记录 #12 的删除结果未确认；结果返回前本页已切换或重置，请回到该项目重新读取记录核对',
    ],
  ])('删除请求返回前切换项目，%s：只提示一次，不刷新、不重发、不改动新项目', async (_name, settle, message) => {
    const calls = routes();
    const delayed = deferred();
    calls.del.mockReturnValue(delayed.promise.then(settle));
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    await rowButton(wrapper, 0, '删除记录');
    await selected(wrapper, 12);
    const reads = historyReads(calls);
    delayed.resolve();
    await flushPromises();
    expect(calls.del).toHaveBeenCalledTimes(1);
    expect(historyReads(calls)).toBe(reads);
    expect(ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(ElMessage.warning).toHaveBeenCalledWith(message);
    expect(ElMessage.success).not.toHaveBeenCalled();
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(projectSelect(wrapper).props('modelValue')).toBe(12);
  });

  it('删除请求返回前卸载：不提示、不刷新', async () => {
    const calls = routes();
    const delayed = deferred();
    calls.del.mockReturnValue(delayed.promise);
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    await rowButton(wrapper, 0, '删除记录');
    const reads = historyReads(calls);
    wrapper.unmount();
    delayed.resolve(deleted());
    await flushPromises();
    expect(historyReads(calls)).toBe(reads);
    expect(ElMessage.success).not.toHaveBeenCalled();
    expect(ElMessage.warning).not.toHaveBeenCalled();
  });

  it('同一按钮连续点击两次只弹一次确认、只发一次删除', async () => {
    const calls = routes();
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    const target = rowButtons(wrapper, 0).find((node) => node.text() === '删除记录');
    target.element.click();
    target.element.click();
    await flushPromises();
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(calls.del).toHaveBeenCalledTimes(1);
  });

  it('删除确认或请求未结束时，快速与正式删除按钮都暂不可用；结束后恢复', async () => {
    const calls = routes([formal(), quick(), protection()]);
    const delayed = deferred();
    calls.del.mockReturnValue(delayed.promise);
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const wrapper = await mounted();
    await rowButton(wrapper, 1, '删除记录');
    const removals = () =>
      wrapper.findAll('.archive-table button').filter((node) => ['删除记录', '删除整对'].includes(node.text()));
    expect(removals()).toHaveLength(3);
    expect(removals().every((node) => node.attributes('disabled') !== undefined)).toBe(true);
    delayed.resolve(deleted());
    await flushPromises();
    expect(calls.del).toHaveBeenCalledTimes(1);
    expect(removals().every((node) => node.attributes('disabled') === undefined)).toBe(true);
  });
});
