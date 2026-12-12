import { describe, it, expect, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { effectScope, ref } from 'vue';
import { ElMessage, ElOption, ElSelect } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import { useDesignBaselineComparison } from '../../src/composables/useDesignBaselineComparison.js';
import DesignBaselineComparison from '../../src/components/DesignBaselineComparison.vue';

const FORMAL = 'a'.repeat(32);
const LATER = 'd'.repeat(32);
const QUICK = 'b'.repeat(32);
const PROTECTION = 'c'.repeat(32);
const EARLIER_QUICK = 'e'.repeat(32);
const HASH = '1'.repeat(64);
const FORMAL_URL = '/api/admin/projects/11/design-baselines/comparison';
const MIXED_URL = '/api/admin/projects/11/design-history/comparison';
const QUICK_LIMITS = '只含设计数据，没有 Word 原件，也未保存 Logo、附件或独立列宽';
const NO_REPORT = '含快速记录的比较不提供 Word 修订摘要';
const UNCAPTURED_WARNING =
  '至少一侧为数据快照，未采集的原件、Logo 文件和浏览器独立列宽不可比较；这不表示文件被删除或损坏。';

function formal(id, label, created_at) {
  return { id, project_id: 11, kind: 'formal_pair', origin: 'manual', label, created_at };
}

function quick(id, capture_seq, origin, label, created_at) {
  return { id, project_id: 11, kind: 'data_only', origin, capture_seq, label, created_at };
}

const ROWS = [
  formal(FORMAL, '正式留档', '2026-11-28T00:00:00Z'),
  formal(LATER, '后续留档', '2026-11-29T00:00:00Z'),
  quick(QUICK, 12, 'scheduled', '自动快照', '2026-11-30T00:00:00Z'),
  quick(PROTECTION, 11, 'restore_protection', '恢复前保护', '2026-11-29T12:00:00Z'),
  quick(EARLIER_QUICK, 9, 'scheduled', '自动快照', '2026-11-29T00:00:00Z'),
];

// 与后端 HistoryRecordInfo 一致：快速记录只采集设计数据（无版式、资源和原件），也不带采集序号。
function info(id) {
  const row = ROWS.find((item) => item.id === id);
  const paired = row.kind === 'formal_pair';
  return {
    id,
    label: row.label,
    created_at: row.created_at,
    content_hash: '2'.repeat(64),
    kind: row.kind,
    origin: row.origin,
    storage_source: 'live_history',
    capabilities: {
      schema_version: 1,
      kind: row.kind,
      origin: row.origin,
      storage_source: 'live_history',
      design: true,
      layout: paired,
      assets: paired,
      originals: paired ? ['ecrf', 'acrf'] : [],
    },
    layout_hash: paired ? '4'.repeat(64) : null,
    layout_mode: paired ? 'server_automatic' : 'uncaptured',
    asset_hash: null,
    artifacts: paired
      ? [
          { kind: 'ecrf', byte_count: 8, sha256: '5'.repeat(64) },
          { kind: 'acrf', byte_count: 9, sha256: '6'.repeat(64) },
        ]
      : [],
  };
}

const COUNT_KEYS = ['total', 'added', 'removed', 'changed', 'moved', 'semantic', 'layout', 'order', 'delivery', 'uncertain'];
const NONE = Object.fromEntries(COUNT_KEYS.map((key) => [key, 0]));

// 模拟服务器并核对路由：两条正式留档只走正式比较，含快速记录只走组合历史比较，走错即失败。
function comparison(url) {
  const { pathname, searchParams } = new URL(url, 'http://test.local');
  const before = info(searchParams.get('before_id'));
  const after = info(searchParams.get('after_id'));
  const route = before.kind === 'formal_pair' && after.kind === 'formal_pair' ? FORMAL_URL : MIXED_URL;
  if (pathname !== route) throw new Error(`错误的比较路由：${pathname}`);
  return {
    contract_version: 1,
    project_id: 11,
    before,
    after,
    filters: {
      form_id: searchParams.has('form_id') ? Number(searchParams.get('form_id')) : null,
      category: searchParams.get('category'),
    },
    summary: NONE,
    overall_summary: NONE,
    changes: [],
    forms: [{ id: 21, name: '表单一', code: 'F1', change_ids: [] }],
    warnings: route === MIXED_URL ? [UNCAPTURED_WARNING] : [],
    result_hash: HASH,
  };
}

function setup(respond = comparison) {
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => respond(url));
  const report = { blob: new Blob(['report']), sha256: '9'.repeat(64) };
  const original = vi.spyOn(api, 'getOriginal').mockResolvedValue(report);
  const wrapper = mount(DesignBaselineComparison, { props: { active: true, projectId: 11, rows: ROWS, page: 1 } });
  return { wrapper, get, original };
}

async function select(wrapper, name, value) {
  const target = wrapper.findAllComponents(ElSelect).find((node) => node.attributes('data-test') === name);
  if (!target) throw new Error(`missing select ${name}`);
  target.vm.$emit('update:modelValue', value);
  await flushPromises();
}

async function compared(wrapper, before, after) {
  await select(wrapper, 'comparison-before', before);
  await select(wrapper, 'comparison-after', after);
  await wrapper.find('[data-test="comparison-run"]').trigger('click');
  await flushPromises();
}

const quickNotes = (wrapper) => wrapper.findAll('[data-test="comparison-quick-side"]').map((node) => node.text());

describe('管理员组合历史的混合比较', () => {
  it('两种来源的快速记录和正式留档都可作为起点和终点，选项写明序号与记录类型', () => {
    const { wrapper } = setup();
    const selects = wrapper
      .findAllComponents(ElSelect)
      .filter((node) => ['comparison-before', 'comparison-after'].includes(node.attributes('data-test')));
    expect(selects).toHaveLength(2);
    for (const target of selects)
      expect(target.findAllComponents(ElOption).map((option) => option.props('label'))).toEqual([
        '正式留档 · 正式双原件 · 2026-11-28T00:00:00Z',
        '后续留档 · 正式双原件 · 2026-11-29T00:00:00Z',
        '自动快照 #12 · 仅设计数据 · 2026-11-30T00:00:00Z',
        '恢复前保护 #11 · 仅设计数据 · 2026-11-29T12:00:00Z',
        '自动快照 #9 · 仅设计数据 · 2026-11-29T00:00:00Z',
      ]);
  });

  it('正式留档和快速记录以外的记录类型不作为选项，选中其编号也不能比较', async () => {
    const unknown = { ...ROWS[0], id: 'f'.repeat(32), kind: 'unknown_kind', label: '未知记录' };
    const { wrapper } = setup();
    await wrapper.setProps({ rows: [...ROWS, unknown] });
    const before = wrapper.findAllComponents(ElSelect).find((node) => node.attributes('data-test') === 'comparison-before');
    expect(before.findAllComponents(ElOption).map((option) => option.props('value'))).toEqual([
      FORMAL,
      LATER,
      QUICK,
      PROTECTION,
      EARLIER_QUICK,
    ]);
    await select(wrapper, 'comparison-before', unknown.id);
    await select(wrapper, 'comparison-after', FORMAL);
    expect(wrapper.find('[data-test="comparison-run"]').attributes('disabled')).toBeDefined();
  });

  it('正式留档与快速记录配对：按所选方向只请求组合历史比较，标题带快速记录的采集序号', async () => {
    const { wrapper, get } = setup();
    await compared(wrapper, FORMAL, QUICK);
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith(`${MIXED_URL}?before_id=${FORMAL}&after_id=${QUICK}`);
    expect(wrapper.find('[data-test="comparison-pair"]').text()).toBe('正式留档 → 自动快照 #12');
  });

  it('两条快速记录（含恢复前保护）配对同样使用组合历史比较', async () => {
    const { wrapper, get } = setup();
    await compared(wrapper, PROTECTION, QUICK);
    expect(get).toHaveBeenCalledWith(`${MIXED_URL}?before_id=${PROTECTION}&after_id=${QUICK}`);
    expect(quickNotes(wrapper)).toHaveLength(2);
  });

  it('两条同名自动快照：结果标题、逐侧说明和来源明细都用采集序号区分', async () => {
    const { wrapper } = setup();
    await compared(wrapper, EARLIER_QUICK, QUICK);
    expect(wrapper.find('[data-test="comparison-pair"]').text()).toBe('自动快照 #9 → 自动快照 #12');
    const notes = quickNotes(wrapper);
    expect(notes[0]).toContain('比较起点是快速记录「自动快照 #9」，创建于 2026-11-29T00:00:00Z（UTC）');
    expect(notes[1]).toContain('比较终点是快速记录「自动快照 #12」，创建于 2026-11-30T00:00:00Z（UTC）');
    expect(wrapper.findAll('.comparison-record h5').map((node) => node.text())).toEqual([
      '比较起点：自动快照 #9',
      '比较终点：自动快照 #12',
    ]);
  });

  it('两条正式留档仍使用正式比较，Word 修订摘要照常可用、没有快速记录说明', async () => {
    const { wrapper, get } = setup();
    await compared(wrapper, FORMAL, LATER);
    expect(get).toHaveBeenCalledWith(`${FORMAL_URL}?before_id=${FORMAL}&after_id=${LATER}`);
    const button = wrapper.find('[data-test="comparison-report"]');
    expect(button.attributes('disabled')).toBeUndefined();
    expect(button.attributes('aria-describedby')).toBeUndefined();
    expect(wrapper.find('[data-test="comparison-report-unavailable"]').exists()).toBe(false);
    expect(wrapper.text()).toContain('Word 修订摘要由当前这对留档和筛选单独生成');
    expect(quickNotes(wrapper)).toEqual([]);
  });

  it.each([
    ['快速记录 → 正式留档', QUICK, FORMAL],
    ['正式留档 → 快速记录', FORMAL, QUICK],
    ['恢复前保护 → 快速记录', PROTECTION, QUICK],
  ])('含快速记录的结果（%s）停用 Word 修订摘要，原因写在页面上并关联到按钮', async (_name, before, after) => {
    const { wrapper, get } = setup();
    await compared(wrapper, before, after);
    expect(get).toHaveBeenCalledWith(`${MIXED_URL}?before_id=${before}&after_id=${after}`);
    const button = wrapper.find('[data-test="comparison-report"]');
    const reason = wrapper.find('[data-test="comparison-report-unavailable"]');
    expect(button.attributes('disabled')).toBeDefined();
    expect(reason.text()).toContain(NO_REPORT);
    expect(reason.attributes('id')).toBeTruthy();
    expect(button.attributes('aria-describedby')).toBe(reason.attributes('id'));
    expect(wrapper.text()).not.toContain('Word 修订摘要由当前这对留档和筛选单独生成');
  });

  it.each([
    ['起点', QUICK, FORMAL, '比较起点是快速记录「自动快照 #12」，创建于 2026-11-30T00:00:00Z（UTC）'],
    ['终点', FORMAL, PROTECTION, '比较终点是快速记录「恢复前保护 #11」，创建于 2026-11-29T12:00:00Z（UTC）'],
  ])('快速记录在%s时，结果上方明示该侧只含设计数据', async (_name, before, after, side) => {
    const { wrapper } = setup();
    await compared(wrapper, before, after);
    const notes = quickNotes(wrapper);
    expect(notes).toHaveLength(1);
    expect(notes[0]).toContain(side);
    expect(notes[0]).toContain(QUICK_LIMITS);
  });

  it('比较按钮、重新比较提示和来源明细用“记录”统称正式留档和快速记录', async () => {
    const { wrapper } = setup();
    expect(wrapper.find('[data-test="comparison-run"]').text()).toBe('比较所选记录');
    expect(wrapper.text()).toContain('改选记录或筛选后，请显式重新比较');
    await compared(wrapper, FORMAL, QUICK);
    expect(wrapper.find('.comparison-metadata summary').text()).toContain('记录来源、能力与校验值');
  });

  it('表单与类别筛选同样作用于组合历史比较', async () => {
    const { wrapper, get } = setup();
    await compared(wrapper, FORMAL, QUICK);
    await select(wrapper, 'comparison-form', 21);
    await select(wrapper, 'comparison-category', 'semantic');
    await wrapper.find('[data-test="comparison-run"]').trigger('click');
    await flushPromises();
    expect(get).toHaveBeenLastCalledWith(
      `${MIXED_URL}?before_id=${FORMAL}&after_id=${QUICK}&form_id=21&category=semantic`,
    );
  });

  it.each([
    ['终点：所选快速记录被说成正式留档', FORMAL, QUICK, { after: { ...info(QUICK), kind: 'formal_pair' } }],
    ['起点：所选正式留档被说成快速记录', FORMAL, LATER, { before: { ...info(FORMAL), kind: 'data_only' } }],
  ])('服务器返回的记录类型与所选不一致（%s）时不显示结果', async (_name, before, after, conflict) => {
    const { wrapper } = setup((url) => ({ ...comparison(url), ...conflict }));
    await compared(wrapper, before, after);
    expect(wrapper.find('[data-test="comparison-result"]').exists()).toBe(false);
    expect(ElMessage.error).toHaveBeenCalledWith('比较失败：比较结果与当前选择不一致，请重新比较');
  });

  it('即使直接调用下载，含快速记录的结果也不请求 Word 修订摘要', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (url) => comparison(url));
    const original = vi.spyOn(api, 'getOriginal');
    const scope = effectScope();
    const inputs = { active: ref(true), projectId: ref(11), rows: ref(ROWS), page: ref(1), contextVersion: ref(0) };
    const state = scope.run(() => useDesignBaselineComparison(inputs));
    state.beforeId.value = QUICK;
    state.afterId.value = FORMAL;
    await state.compare();
    expect(state.result.value?.before.id).toBe(QUICK);
    expect(state.reportAvailable.value).toBe(false);
    await state.downloadReport();
    expect(original).not.toHaveBeenCalled();
    scope.stop();
  });
});
