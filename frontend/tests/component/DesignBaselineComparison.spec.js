import { describe, it, expect, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { effectScope, ref } from 'vue';
import { ElMessage, ElPagination, ElSelect } from 'element-plus';
import { captureDownloads } from './appTestHarness.js';
import { api } from '../../src/composables/useApi.js';
import { useDesignBaselineComparison } from '../../src/composables/useDesignBaselineComparison.js';
import DesignBaselineComparison from '../../src/components/DesignBaselineComparison.vue';
import DesignBaselinesView from '../../src/components/DesignBaselinesView.vue';

const BEFORE = 'a'.repeat(32);
const AFTER = 'b'.repeat(32);
const THIRD = 'c'.repeat(32);
const HASH = '1'.repeat(64);
const REPORT_HASH = '9'.repeat(64);
const BASE = '/api/admin/projects/11/design-baselines/comparison';
const PAIR = `before_id=${BEFORE}&after_id=${AFTER}`;

function record(id = BEFORE, label = '旧留档') {
  return {
    id,
    label,
    created_at: '2026-11-28T00:00:00Z',
    content_hash: (id === BEFORE ? '2' : '3').repeat(64),
    kind: 'formal_pair',
    origin: 'manual',
    storage_source: 'live_history',
    capabilities: {
      schema_version: 1,
      kind: 'formal_pair',
      origin: 'manual',
      storage_source: 'live_history',
      design: true,
      layout: true,
      assets: true,
      originals: ['ecrf', 'acrf'],
    },
    layout_hash: '4'.repeat(64),
    asset_hash: null,
    artifacts: [
      { kind: 'ecrf', byte_count: 8, sha256: '5'.repeat(64) },
      { kind: 'acrf', byte_count: 9, sha256: '6'.repeat(64) },
    ],
  };
}

function change(overrides = {}) {
  return {
    id: 'shared-label',
    entity: 'field_definition',
    key: 41,
    label: '共享字段',
    oid: 'FIELD',
    operation: 'changed',
    category: 'semantic',
    attribute: 'label',
    attribute_label: '字段标签',
    before: '<img src=x onerror=alert(1)>',
    after: '<script>不是脚本</script>',
    before_present: true,
    after_present: true,
    form_ids: [21, 22],
    matching_basis: 'row_key',
    confidence: 'unverified',
    section: 'library',
    ...overrides,
  };
}

function counts(total = 1) {
  return {
    total,
    added: 0,
    removed: 0,
    changed: total,
    moved: 0,
    semantic: total,
    layout: 0,
    order: 0,
    delivery: 0,
    uncertain: total,
  };
}

function result(overrides = {}) {
  const changes = overrides.changes || [change()];
  const formChanges = (id) => changes.filter((item) => item.form_ids.includes(id)).map((item) => item.id);
  return {
    contract_version: 1,
    project_id: 11,
    before: record(),
    after: record(AFTER, '新留档'),
    filters: { form_id: null, category: null },
    summary: counts(),
    overall_summary: counts(),
    changes,
    forms: [
      { id: 21, name: '表单一', code: 'F1', change_ids: formChanges(21) },
      { id: 22, name: '表单二', code: null, change_ids: formChanges(22) },
      { id: 23, name: '未变化表单', code: null, change_ids: [] },
    ],
    warnings: ['行键相同不代表连续身份。'],
    result_hash: HASH,
    ...overrides,
  };
}

function setup() {
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
    const query = new URL(url, 'http://test.local').searchParams;
    return result({
      before: record(query.get('before_id')),
      after: record(query.get('after_id'), '新留档'),
      filters: { form_id: query.has('form_id') ? Number(query.get('form_id')) : null, category: query.get('category') },
    });
  });
  const original = vi.spyOn(api, 'getOriginal').mockResolvedValue({ blob: new Blob(['report']), sha256: REPORT_HASH });
  const wrapper = mount(DesignBaselineComparison, {
    props: { active: true, projectId: 11, rows: [record(), record(AFTER, '新留档')], page: 1 },
  });
  return { wrapper, get, original };
}

async function select(wrapper, name, value) {
  const target = wrapper.findAllComponents(ElSelect).find((node) => node.attributes('data-test') === name);
  if (!target) throw new Error(`missing select ${name}`);
  target.vm.$emit('update:modelValue', value);
  await flushPromises();
}

async function pair(wrapper, before = BEFORE, after = AFTER) {
  await select(wrapper, 'comparison-before', before);
  await select(wrapper, 'comparison-after', after);
}

async function click(wrapper, name) {
  await wrapper.find(`[data-test="${name}"]`).trigger('click');
  await flushPromises();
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

function isolated() {
  const scope = effectScope();
  const inputs = {
    active: ref(true),
    projectId: ref(11),
    rows: ref([record(), record(AFTER, '新留档')]),
    page: ref(1),
    contextVersion: ref(0),
  };
  const state = scope.run(() => useDesignBaselineComparison(inputs));
  return { scope, inputs, state };
}

describe('管理员留档历史差异', () => {
  it('初始说明身份边界，不自动比较或下载，只有两个不同留档才可比较', async () => {
    const { wrapper, get, original } = setup();
    expect(wrapper.text()).toContain('行键和 OID');
    expect(wrapper.text()).toContain('删除、导入或恢复');
    expect(wrapper.text()).toContain('不会猜测重命名');
    expect(wrapper.text()).toContain('可选择当前项目的正式留档或快速记录');
    expect(wrapper.find('[data-test="comparison-form"]').text()).toContain('全部表单');
    expect(wrapper.find('[data-test="comparison-category"]').text()).toContain('全部类别');
    expect(wrapper.find('[data-test="comparison-run"]').attributes('disabled')).toBeDefined();
    await pair(wrapper, BEFORE, BEFORE);
    expect(wrapper.find('[data-test="comparison-run"]').attributes('disabled')).toBeDefined();
    await pair(wrapper);
    expect(wrapper.find('[data-test="comparison-run"]').attributes('disabled')).toBeUndefined();
    expect(get).not.toHaveBeenCalled();
    expect(original).not.toHaveBeenCalled();
  });

  it('同一服务器结果展示方向、设计及原件校验值，共享明细只出现一次且用户文本不作为 HTML', async () => {
    const { wrapper, get } = setup();
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    expect(get).toHaveBeenCalledExactlyOnceWith(`${BASE}?${PAIR}`);
    expect(wrapper.find('[data-test="comparison-pair"]').text()).toContain('旧留档 → 新留档');
    expect(wrapper.find('[data-test="comparison-counts"]').text()).toContain('完整比较：1 项');
    expect(wrapper.find('[data-test="comparison-counts"]').text()).toContain('当前筛选：1 项');
    expect(wrapper.findAll('.comparison-change')).toHaveLength(1);
    expect(wrapper.findAll('[data-test="comparison-reference"]')).toHaveLength(2);
    expect(wrapper.text()).toContain('<img src=x onerror=alert(1)>');
    expect(wrapper.text()).toContain('<script>不是脚本</script>');
    expect(wrapper.find('img, script').exists()).toBe(false);
    expect(wrapper.text()).toContain('留档行键');
    expect(wrapper.text()).toContain('未证实');
    expect(wrapper.text()).toContain('未变化表单');
    expect(wrapper.text()).toContain('当前范围无差异');
    for (const label of [
      '项目',
      '访视',
      '字段库、字典与单位',
      '交付文件',
      '设计校验值',
      '原件 SHA-256',
      HASH,
      '5'.repeat(64),
    ])
      expect(wrapper.text()).toContain(label);
    expect(wrapper.findAll('button').some((node) => /恢复|合并|保存修改/.test(node.text()))).toBe(false);
  });

  it('表单和类别筛选清除旧结果，报告绑定已显示的同一对留档、筛选与结果校验值', async () => {
    const { wrapper, get, original } = setup();
    const files = captureDownloads();
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    await select(wrapper, 'comparison-form', 21);
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(false);
    await select(wrapper, 'comparison-category', 'layout');
    get.mockResolvedValue(result({ filters: { form_id: 21, category: 'layout' }, summary: counts(0), changes: [] }));
    await click(wrapper, 'comparison-run');
    expect(get).toHaveBeenLastCalledWith(`${BASE}?${PAIR}&form_id=21&category=layout`);
    expect(wrapper.find('[data-test="comparison-counts"]').text()).toContain('完整比较：1 项');
    expect(wrapper.find('[data-test="comparison-counts"]').text()).toContain('当前筛选：0 项');
    await click(wrapper, 'comparison-report');
    expect(original).toHaveBeenCalledExactlyOnceWith(
      `${BASE}/report?${PAIR}&form_id=21&category=layout&result_hash=${HASH}`,
    );
    expect(files.clicks).toEqual([
      { href: 'blob:crf-download', download: 'design-baseline-comparison.docx', attached: false },
    ]);
    expect(files.revoke).toHaveBeenCalledWith('blob:crf-download');
    expect(wrapper.text()).toContain(REPORT_HASH);
    expect(wrapper.text()).toContain('不是留档原件');
    await select(wrapper, 'comparison-category', '');
    expect(wrapper.text()).not.toContain(REPORT_HASH);
    expect(wrapper.find('[data-test="comparison-report"]').exists()).toBe(false);
    get.mockResolvedValue(result({ filters: { form_id: 21, category: null } }));
    await click(wrapper, 'comparison-run');
    expect(get).toHaveBeenLastCalledWith(`${BASE}?${PAIR}&form_id=21`);
  });

  it('跨页保留已选留档元数据，新页选择可比较，改选后不保留旧筛选或结果', async () => {
    const { wrapper, get } = setup();
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    await select(wrapper, 'comparison-form', 21);
    await wrapper.setProps({ page: 2, rows: [record(THIRD, '第三留档')] });
    expect(wrapper.find('[data-test="comparison-before"]').text()).toContain('旧留档');
    expect(wrapper.find('[data-test="comparison-after"]').text()).toContain('新留档');
    await select(wrapper, 'comparison-after', THIRD);
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(false);
    await click(wrapper, 'comparison-run');
    expect(get).toHaveBeenLastCalledWith(`${BASE}?before_id=${BEFORE}&after_id=${THIRD}`);
    expect(get).toHaveBeenCalledTimes(2);
  });

  it('当前页刷新后已选记录消失时保守取消该选择，不声称其他页记录已删除', async () => {
    const { wrapper } = setup();
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    await wrapper.setProps({ rows: [record(AFTER, '新留档')] });
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(false);
    expect(wrapper.find('[data-test="comparison-run"]').attributes('disabled')).toBeDefined();
    expect(wrapper.text()).toContain('留档列表已变化');
    expect(wrapper.text()).not.toContain('记录已删除');
  });

  it('反向比较明确使用用户选择的方向，而不是按时间或行顺序隐式纠正', async () => {
    const { wrapper, get } = setup();
    await pair(wrapper, AFTER, BEFORE);
    await click(wrapper, 'comparison-run');
    expect(get).toHaveBeenCalledWith(`${BASE}?before_id=${AFTER}&after_id=${BEFORE}`);
  });

  it('较晚记录作为起点时用中性方向标签和时间展示，不误称较早或较新', async () => {
    const { wrapper, get } = setup();
    const earlier = { ...record(BEFORE, '先采集记录'), created_at: '2026-11-01T00:00:00Z' };
    const later = { ...record(AFTER, '后采集记录'), created_at: '2026-11-20T00:00:00Z' };
    await wrapper.setProps({ rows: [earlier, later] });
    get.mockResolvedValue(result({ before: later, after: earlier }));
    await pair(wrapper, AFTER, BEFORE);
    await click(wrapper, 'comparison-run');
    expect(wrapper.findAll('.comparison-selectors > label > span').map((node) => node.text())).toEqual([
      '比较起点',
      '比较终点',
    ]);
    expect(wrapper.text()).toContain('按所选方向比较，不按创建时间重排');
    const metadata = wrapper.findAll('.comparison-record');
    expect(metadata[0].find('h5').text()).toBe('比较起点：后采集记录');
    expect(metadata[0].text()).toContain(later.created_at);
    expect(metadata[1].find('h5').text()).toBe('比较终点：先采集记录');
    expect(metadata[1].text()).toContain(earlier.created_at);
    expect(wrapper.find('[data-test="comparison-pair"]').text()).toBe('后采集记录 → 先采集记录');
  });

  it('没有差异和缺少快照能力均按服务端说明展示，不伪造原件损坏或删除', async () => {
    const { wrapper, get } = setup();
    // 与服务器能给出的快速记录形状一致：定时采集、只含设计数据。
    const quick = {
      ...record(BEFORE, '自动快照'),
      kind: 'data_only',
      origin: 'scheduled',
      layout_hash: null,
      layout_mode: 'uncaptured',
      artifacts: [],
      capabilities: {
        ...record().capabilities,
        kind: 'data_only',
        origin: 'scheduled',
        layout: false,
        assets: false,
        originals: [],
      },
    };
    get.mockResolvedValue(
      result({
        before: quick,
        summary: counts(0),
        overall_summary: counts(0),
        changes: [],
        warnings: ['快速快照未捕获版式和原件，相关区域不可比较。'],
      }),
    );
    await wrapper.setProps({ rows: [{ ...quick, capture_seq: 3 }, record(AFTER, '新留档')] });
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    expect(wrapper.text()).toContain('无差异');
    expect(wrapper.text()).toContain('未捕获');
    expect(wrapper.text()).toContain('相关区域不可比较');
    expect(wrapper.text()).not.toContain('原件已删除');
  });

  it('快速记录也作为比较选项，选中后与正式留档一样可以比较', async () => {
    const { wrapper } = setup();
    await wrapper.setProps({ rows: [record(), { ...record(AFTER, '快速数据'), kind: 'data_only', capture_seq: 12 }] });
    await pair(wrapper);
    expect(wrapper.find('[data-test="comparison-run"]').attributes('disabled')).toBeUndefined();
    expect(wrapper.find('[data-test="comparison-after"]').text()).toContain('快速数据 #12');
  });

  it.each([
    ['项目', { project_id: 12 }],
    ['契约版本', { contract_version: 2 }],
    ['旧留档', { before: record(THIRD) }],
    ['新留档', { after: record(THIRD) }],
    ['表单筛选', { filters: { form_id: 21, category: null } }],
    ['类别筛选', { filters: { form_id: null, category: 'semantic' } }],
    ['结果校验值', { result_hash: 'invalid' }],
  ])('拒绝与当前请求不一致的%s结果', async (_name, overrides) => {
    const { wrapper, get, original } = setup();
    get.mockResolvedValue(result(overrides));
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(false);
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('比较结果与当前选择不一致'));
    expect(original).not.toHaveBeenCalled();
  });

  it.each([401, 403])('比较被 %s 拒绝时清除敏感选择和详情并通知宿主', async (status) => {
    const { wrapper, get } = setup();
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    get.mockRejectedValue(Object.assign(new Error('访问被拒绝'), { status }));
    await click(wrapper, 'comparison-run');
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(false);
    expect(
      wrapper
        .findAllComponents(ElSelect)
        .find((node) => node.attributes('data-test') === 'comparison-before')
        .props('modelValue'),
    ).toBe('');
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('访问被拒绝'));
  });

  it('比较和报告失败均保持只读、不给自动重试，当前错误如实显示', async () => {
    const { wrapper, get, original } = setup();
    await pair(wrapper);
    get.mockRejectedValueOnce(new Error('范围超出限制'));
    await click(wrapper, 'comparison-run');
    expect(wrapper.text()).toContain('范围超出限制');
    expect(get).toHaveBeenCalledTimes(1);
    await click(wrapper, 'comparison-run');
    original.mockRejectedValue(new Error('报告生成失败'));
    await click(wrapper, 'comparison-report');
    expect(wrapper.text()).toContain('报告生成失败');
    expect(original).toHaveBeenCalledTimes(1);
  });

  it('生成比较和下载期间的重复点击不会重复请求，下载点击失败也释放对象 URL', async () => {
    const { wrapper, get, original } = setup();
    const compare = deferred();
    get.mockReturnValue(compare.promise);
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    await click(wrapper, 'comparison-run');
    expect(get).toHaveBeenCalledTimes(1);
    compare.resolve(result());
    await flushPromises();
    const download = deferred();
    original.mockReturnValue(download.promise);
    const files = captureDownloads();
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {
      throw new Error('下载被阻止');
    });
    await click(wrapper, 'comparison-report');
    await click(wrapper, 'comparison-report');
    expect(original).toHaveBeenCalledTimes(1);
    download.resolve({ blob: new Blob(['report']), sha256: REPORT_HASH });
    await flushPromises();
    expect(files.revoke).toHaveBeenCalledExactlyOnceWith('blob:crf-download');
    expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('下载被阻止'));
  });

  const departures = [
    ['项目切换', async (wrapper) => wrapper.setProps({ projectId: 12 })],
    [
      '项目 A→B→A',
      async (wrapper) => {
        await wrapper.setProps({ projectId: 12 });
        await wrapper.setProps({ projectId: 11 });
      },
    ],
    ['页面停用', async (wrapper) => wrapper.setProps({ active: false })],
    ['同步上下文代际', async (wrapper) => wrapper.setProps({ contextVersion: 2 })],
    ['会话过期', async () => window.dispatchEvent(new CustomEvent('crf:auth-expired'))],
    ['跨标签页登出', async () => window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' }))],
    ['跨标签页清空', async () => window.dispatchEvent(new StorageEvent('storage', { key: null }))],
    ['静默会话代际变化', async () => localStorage.setItem('crf_token', 'unit-session-change')],
    ['组件卸载', async (wrapper) => wrapper.unmount()],
  ];

  it.each(departures)('%s 后迟到的比较不会恢复敏感结果、错误或忙碌状态', async (_name, depart) => {
    const { wrapper, get } = setup();
    const delayed = deferred();
    get.mockReturnValue(delayed.promise);
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    await depart(wrapper);
    delayed.resolve(result());
    await flushPromises();
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(false);
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it.each(departures)('%s 后迟到的报告不会创建 URL、下载或提示错误', async (_name, depart) => {
    const { wrapper, original } = setup();
    const files = captureDownloads();
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    const delayed = deferred();
    original.mockReturnValue(delayed.promise);
    await click(wrapper, 'comparison-report');
    await depart(wrapper);
    delayed.resolve({ blob: new Blob(['report']), sha256: REPORT_HASH });
    await flushPromises();
    expect(files.create).not.toHaveBeenCalled();
    expect(files.clicks).toHaveLength(0);
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it.each(['比较', '报告'])('改变筛选后旧%s的迟到失败不会覆盖新比较的忙碌状态或提示', async (operation) => {
    const { wrapper, get, original } = setup();
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    const old = deferred();
    if (operation === '比较') {
      get.mockReturnValueOnce(old.promise);
      await click(wrapper, 'comparison-run');
    } else {
      original.mockReturnValueOnce(old.promise);
      await click(wrapper, 'comparison-report');
    }
    await select(wrapper, 'comparison-category', 'order');
    const fresh = deferred();
    get.mockReturnValueOnce(fresh.promise);
    await click(wrapper, 'comparison-run');
    old.reject(new Error('旧请求错误'));
    await flushPromises();
    expect(wrapper.find('[data-test="comparison-run"]').classes()).toContain('is-loading');
    expect(ElMessage.error).not.toHaveBeenCalled();
    fresh.resolve(result({ filters: { form_id: null, category: 'order' } }));
    await flushPromises();
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(true);
  });

  it('无关主题 storage 事件保留已展示结果与选择', async () => {
    const { wrapper } = setup();
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_theme', newValue: 'dark' }));
    await flushPromises();
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(true);
  });

  it('释放作用域后不再响应认证事件', () => {
    const { scope, state } = isolated();
    scope.stop();
    state.result.value = result();
    state.error.value = 'keep';
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' }));
    expect(state.result.value).not.toBe(null);
    expect(state.error.value).toBe('keep');
  });

  it('纯 composable 在释放作用域后保持已清空的公开状态，直接重复调用也不发请求', async () => {
    const get = vi.spyOn(api, 'get');
    const original = vi.spyOn(api, 'getOriginal');
    const { scope, inputs, state } = isolated();
    await state.compare();
    await state.downloadReport();
    expect(get).not.toHaveBeenCalled();
    state.beforeId.value = BEFORE;
    state.afterId.value = AFTER;
    const delayed = deferred();
    get.mockReturnValue(delayed.promise);
    const running = state.compare();
    scope.stop();
    delayed.resolve(result());
    await running;
    expect(state.result.value).toBe(null);
    expect(state.loading.value).toBe(false);
    expect(state.beforeId.value).toBe('');
    inputs.projectId.value = 11;
    await state.compare();
    await state.downloadReport();
    expect(get).toHaveBeenCalledTimes(1);
    expect(original).not.toHaveBeenCalled();
  });

  it('各类全局与表单差异只展示一次，保留不存在、null、空串以及身份歧义', async () => {
    const { wrapper, get } = setup();
    const changes = [
      change({
        id: 'project',
        section: 'project',
        category: 'semantic',
        form_ids: [],
        before: null,
        after: null,
        oid: null,
        confidence: 'ambiguous',
      }),
      change({
        id: 'visit',
        section: 'visit',
        operation: 'added',
        category: 'order',
        before: null,
        before_present: false,
        after: { id: 1 },
        matching_basis: 'unmatched',
      }),
      change({
        id: 'form',
        section: 'form',
        operation: 'removed',
        category: 'layout',
        after_present: false,
        before: '',
        after: null,
      }),
      change({
        id: 'file',
        section: 'delivery',
        operation: 'moved',
        category: 'delivery',
        matching_basis: 'record_metadata',
        confidence: 'not_applicable',
      }),
    ];
    get.mockResolvedValue(
      result({
        changes,
        warnings: [],
        before: { ...record(), asset_hash: '7'.repeat(64) },
        after: { ...record(AFTER, '新留档'), origin: 'scheduled', storage_source: 'full_set' },
      }),
    );
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    expect(wrapper.findAll('.comparison-change')).toHaveLength(4);
    expect(wrapper.text()).toContain('（不存在）');
    expect(wrapper.text()).toContain('null');
    expect(wrapper.text()).toContain('""');
    for (const label of [
      '新增',
      '移除',
      '移动',
      '身份存在歧义',
      '未匹配',
      '不适用实体身份判断',
      '定时',
      '完整备份集',
      '7'.repeat(64),
    ])
      expect(wrapper.text()).toContain(label);
    expect(wrapper.find('[aria-label="比较限制与警告"]').exists()).toBe(false);
  });

  it.each([
    ['server_automatic', '服务器自动版式'],
    ['explicit', '显式版式设置'],
    ['uncaptured', '未捕获版式'],
    [undefined, '未提供版式来源'],
  ])('分别显示版式来源 %s，并兼容旧响应缺少来源字段', async (mode, label) => {
    const { wrapper, get } = setup();
    get.mockResolvedValue(result({ before: { ...record(), ...(mode ? { layout_mode: mode } : {}) } }));
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    expect(wrapper.findAll('.comparison-record')[0].text()).toContain(`版式来源：${label}`);
    expect(wrapper.findAll('.comparison-record')[1].text()).toContain('版式来源：未提供版式来源');
  });

  it('跨页选中记录不可用时服务器 404 清除旧结果及选择，不重试或下载', async () => {
    const { wrapper, get, original } = setup();
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    await wrapper.setProps({ page: 2, rows: [record(THIRD, '第三留档')] });
    get.mockRejectedValue(Object.assign(new Error('所选留档不可用，请刷新记录后重新选择'), { status: 404 }));
    await click(wrapper, 'comparison-run');
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(false);
    expect(wrapper.find('[data-test="comparison-run"]').attributes('disabled')).toBeDefined();
    expect(wrapper.text()).toContain('所选留档不可用');
    expect(get).toHaveBeenCalledTimes(2);
    expect(original).not.toHaveBeenCalled();
  });

  it('报告经过真实统一 API 的 no-store 二进制读取，不把报告校验值误认为留档原件校验值', async () => {
    const read = api.get;
    const { wrapper, get, original } = setup();
    const ordinary = get.getMockImplementation();
    original.mockRestore();
    get.mockImplementation((url, options) => (url.includes('/report?') ? read(url, options) : ordinary(url, options)));
    const transport = vi
      .spyOn(window, 'fetch')
      .mockResolvedValue(new Response(new Blob(['report']), { headers: { 'X-CRF-Original-SHA256': REPORT_HASH } }));
    const files = captureDownloads();
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    await click(wrapper, 'comparison-report');
    expect(transport).toHaveBeenCalledExactlyOnceWith(
      `${BASE}/report?${PAIR}&result_hash=${HASH}`,
      expect.objectContaining({ cache: 'no-store' }),
    );
    expect(files.clicks[0].download).toBe('design-baseline-comparison.docx');
    expect(wrapper.text()).toContain(REPORT_HASH);
    expect(files.revoke).toHaveBeenCalledExactlyOnceWith('blob:crf-download');
  });

  it.each([401, 403])('报告被 %s 拒绝时也清空比较结果与标签并通知宿主', async (status) => {
    const { wrapper, original } = setup();
    const files = captureDownloads();
    await pair(wrapper);
    await click(wrapper, 'comparison-run');
    original.mockRejectedValue(Object.assign(new Error('管理员访问失效'), { status }));
    await click(wrapper, 'comparison-report');
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(false);
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(files.create).not.toHaveBeenCalled();
  });

  it('无消息的失败仍给出明确反馈，默认的权限失效回调可安全清空状态', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(Object.assign(new Error(), { status: 403 }));
    const { scope, state } = isolated();
    state.beforeId.value = BEFORE;
    state.afterId.value = AFTER;
    await state.compare();
    expect(state.error.value).toBe('比较失败：请求失败');
    expect(state.result.value).toBe(null);
    expect(state.recordOptions.value).toEqual([]);
    scope.stop();
  });

  it('开始新操作时已变化的会话会清空当前比较，未选项目和停用页面均不发请求', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue(result());
    const { scope, state, inputs } = isolated();
    state.beforeId.value = BEFORE;
    state.afterId.value = AFTER;
    await state.compare();
    localStorage.setItem('crf_token', 'unit-session-change');
    await state.downloadReport();
    expect(state.result.value).toBe(null);
    expect(get).toHaveBeenCalledTimes(1);
    inputs.projectId.value = null;
    await state.compare();
    inputs.projectId.value = 11;
    inputs.active.value = false;
    await state.compare();
    expect(get).toHaveBeenCalledTimes(1);
    scope.stop();
  });

  it('宿主传递真实历史页，父级同批项目 A→B→A 仍使旧比较失效', async () => {
    const delayed = deferred();
    const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url.includes('/comparison?')) return delayed.promise;
      if (url.startsWith('/api/admin/design-baseline-projects'))
        return {
          items: [
            { id: 11, name: '项目A' },
            { id: 12, name: '项目B' },
          ],
          total: 2,
        };
      const history = url.match(/^\/api\/admin\/projects\/(\d+)\/design-history\?limit=20&offset=(\d+)$/);
      if (history)
        return {
          items: [record(), record(AFTER, '新留档')].map((row) => ({ ...row, project_id: Number(history[1]) })),
          total: 40,
          formal_total: 40,
          quick_total: 0,
          limit: 20,
          offset: Number(history[2]),
        };
      throw new Error(`unexpected GET ${url}`);
    });
    const wrapper = mount(DesignBaselinesView);
    await flushPromises();
    await select(wrapper, 'archive-project', 11);
    const child = wrapper.findComponent(DesignBaselineComparison);
    await pair(child);
    await click(child, 'comparison-run');
    const pagination = wrapper.findAllComponents(ElPagination).find((node) => node.props('pageSize') === 20);
    pagination.vm.$emit('current-change', 2);
    await flushPromises();
    expect(child.props('page')).toBe(2);
    expect(child.find('[data-test="comparison-before"]').text()).toContain('旧留档');
    const projectSelect = wrapper
      .findAllComponents(ElSelect)
      .find((node) => node.attributes('data-test') === 'archive-project');
    projectSelect.vm.$emit('update:modelValue', 12);
    projectSelect.vm.$emit('update:modelValue', 11);
    await flushPromises();
    delayed.resolve(result());
    await flushPromises();
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(false);
    expect(get.mock.calls.filter(([url]) => url.includes('/comparison?'))).toHaveLength(1);
  });
});
