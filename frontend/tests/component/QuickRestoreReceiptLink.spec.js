import { describe, it, expect, vi } from 'vitest';
import { defineComponent, h, KeepAlive, ref } from 'vue';
import { mount, flushPromises, DOMWrapper } from '@vue/test-utils';
import { ElSelect } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import DesignBaselinesView from '../../src/components/DesignBaselinesView.vue';
import QuickRestoreReceipts from '../../src/components/QuickRestoreReceipts.vue';

const PROTECTION = 'c'.repeat(32);
const SCHEDULED = 'b'.repeat(32);
const RECEIPTS = '/api/admin/projects/11/quick-history/restores?limit=20';
const REVISION = `"crf-design-v1:p11:${'e'.repeat(32)}:r42"`;
const SNAPSHOT = {
  schema_version: 1,
  project: { id: 11, name: '项目A' },
  asset_references: { company_logo: null },
  tables: {
    form: [
      { id: 21, name: '表单', code: 'FORM', domain: 'Lb', paper_orientation: 'portrait', annotation_positions: null },
    ],
    form_field: [{ id: 51, form_id: 21, field_definition_id: 41, order_index: 1, inline_mark: 0 }],
    field_definition: [{ id: 41, variable_name: 'FIELD', label: '字段', field_type: '文本' }],
    codelist: [],
    codelist_option: [],
    unit: [],
    visit: [],
    visit_form: [],
    field: [],
  },
};

function quickRow(id, captureSeq, origin) {
  return {
    id,
    project_id: 11,
    capture_seq: captureSeq,
    created_at: '2026-12-01T08:00:00Z',
    source_revision: REVISION,
    creator_user_id: null,
    creator_name: '',
    label: origin === 'restore_protection' ? '恢复前保护' : '自动快照',
    remark: '',
    kind: 'data_only',
    origin,
    storage_source: 'live_history',
    codec: 'quick-zlib-v1',
    snapshot_schema: 1,
    restorable_version: 1,
    stored_bytes: 1024,
    expanded_bytes: 2048,
    content_hash: '1'.repeat(64),
    restorable_hash: '2'.repeat(64),
    capabilities: {
      schema_version: 1,
      kind: 'data_only',
      origin,
      storage_source: 'live_history',
      design: true,
      layout: false,
      assets: false,
      originals: [],
    },
  };
}

function receiptItem(overrides = {}) {
  return {
    request_id: '1'.repeat(32),
    committed_at: '2026-12-01T08:00:00.000000Z',
    actor_username: 'admin',
    target: { id: SCHEDULED, origin: 'scheduled', content_hash: 'a1'.repeat(32) },
    protection: { id: PROTECTION, retained: true },
    resulting_revision: REVISION,
    retired_proposals: 2,
    ...overrides,
  };
}

const PROTECTION_ROW = quickRow(PROTECTION, 11, 'restore_protection');
const SCHEDULED_ROW = quickRow(SCHEDULED, 9, 'scheduled');

function setup({ rows = [PROTECTION_ROW], receipt = receiptItem(), receipts = async () => null } = {}) {
  return vi.spyOn(api, 'get').mockImplementation(async (url) => {
    if (url.startsWith('/api/admin/design-baseline-projects'))
      return { items: [{ id: 11, name: '项目A', owner_username: '用户A' }], total: 1 };
    if (url === RECEIPTS) return receipts();
    if (url.includes('/design-history/')) {
      const row = rows.find((item) => url.endsWith(`/${item.id}`));
      const restoreReceipt = row.origin === 'restore_protection' ? receipt : null;
      return { ...row, snapshot: SNAPSHOT, restore_receipt: restoreReceipt };
    }
    if (url.includes('design-history?'))
      return { items: rows, total: rows.length, formal_total: 0, quick_total: rows.length, limit: 20, offset: 0 };
    throw new Error(`unexpected GET ${url}`);
  });
}

async function selectProject(wrapper) {
  const select = wrapper.findAllComponents(ElSelect).find((item) => item.attributes('data-test') === 'archive-project');
  select.vm.$emit('update:modelValue', 11);
  await flushPromises();
}

async function mountHost() {
  const wrapper = mount(DesignBaselinesView);
  await flushPromises();
  await selectProject(wrapper);
  return wrapper;
}

async function click(scope, text, index = 0) {
  const target = scope.findAll('button').filter((node) => node.text() === text)[index];
  if (!target) throw new Error(`missing button ${text}`);
  await target.trigger('click');
  await flushPromises();
}

const dialogReceipt = () => new DOMWrapper(document.body).find('[data-test="detail-restore-receipt"]');

describe('恢复前保护快照与恢复回执的双向链接', () => {
  it('恢复前保护快照的详情直接显示保存它的那次恢复回执', async () => {
    setup();
    const wrapper = await mountHost();
    await click(wrapper, '查看设计');
    const text = dialogReceipt().text();
    expect(text).toContain('这条恢复前保护快照由 admin 于 2026-12-01T08:00:00.000000Z（UTC）执行的恢复保存');
    expect(text).toContain('恢复目标为定时快照（设计校验值 a1a1a1a1a1a1）');
    expect(text).toContain(
      '该次恢复使项目中全部待审批或已批准、尚未应用的 Agent 共享定义变更提案失效（共 2 条，含未过期的）',
    );
    expect(text).toContain('恢复后版本 r42 · eeeeeeee…');
    expect(text).toContain(`请求编号 ${'1'.repeat(32)}`);
  });

  it('该次恢复没有提案失效时写明当时没有这类提案，不写“全部…失效（共 0 条）”', async () => {
    setup({ receipt: receiptItem({ retired_proposals: 0 }) });
    const wrapper = await mountHost();
    await click(wrapper, '查看设计');
    const text = dialogReceipt().text();
    expect(text).toContain(
      '该次恢复时项目中没有待审批或已批准、尚未应用的 Agent 共享定义变更提案，没有提案失效，恢复后版本 r42',
    );
    expect(text).not.toContain('共 0 条');
  });

  it('恢复前保护快照没有回执时写明无记录', async () => {
    setup({ receipt: null });
    const wrapper = await mountHost();
    await click(wrapper, '查看设计');
    expect(dialogReceipt().text()).toBe('恢复回执：无记录');
  });

  it('关闭恢复前保护快照的详情后回执行随对话框移除', async () => {
    setup();
    const wrapper = await mountHost();
    await click(wrapper, '查看设计');
    expect(dialogReceipt().exists()).toBe(true);
    await click(new DOMWrapper(document.body), '关闭');
    expect(dialogReceipt().exists()).toBe(false);
  });

  it('定时快照的详情不显示恢复回执', async () => {
    setup({ rows: [SCHEDULED_ROW] });
    const wrapper = await mountHost();
    await click(wrapper, '查看设计');
    expect(new DOMWrapper(document.body).text()).toContain('快速历史设计');
    expect(dialogReceipt().exists()).toBe(false);
  });

  it('详情里的回执格式不符时不显示其内容并写明原因', async () => {
    setup({ receipt: { request_id: 'bogus' } });
    const wrapper = await mountHost();
    await click(wrapper, '查看设计');
    expect(dialogReceipt().text()).toBe('恢复回执格式不正确，未显示');
  });

  it('详情里的回执指向另一条保护快照时不显示其内容并写明原因', async () => {
    setup({ receipt: receiptItem({ protection: { id: 'f'.repeat(32), retained: true } }) });
    const wrapper = await mountHost();
    await click(wrapper, '查看设计');
    expect(dialogReceipt().text()).toBe('恢复回执与这条快照不对应，未显示');
  });

  it('离开 KeepAlive 页面再返回后回执清空，也不自动重新读取', async () => {
    const get = setup({ receipts: async () => ({ items: [receiptItem()], total: 1, limit: 20, next_before: null }) });
    const shown = ref(true);
    const wrapper = mount(
      defineComponent({ setup: () => () => h(KeepAlive, () => (shown.value ? h(DesignBaselinesView) : null)) }),
    );
    await flushPromises();
    const host = wrapper.findComponent(DesignBaselinesView);
    await selectProject(host);
    await click(host, '读取恢复回执');
    expect(host.findAll('[data-test="restore-receipt"]')).toHaveLength(1);
    shown.value = false;
    await flushPromises();
    shown.value = true;
    await flushPromises();
    expect(host.findAll('[data-test="restore-receipt"]')).toEqual([]);
    expect(host.findAll('button').some((node) => node.text() === '读取恢复回执')).toBe(true);
    expect(get.mock.calls.filter(([url]) => url === RECEIPTS)).toHaveLength(1);
  });

  it('选中项目后才显示回执区；点击读取前不发回执请求', async () => {
    const get = setup({ receipts: async () => ({ items: [], total: 0, limit: 20, next_before: null }) });
    const wrapper = mount(DesignBaselinesView);
    await flushPromises();
    expect(wrapper.findComponent(QuickRestoreReceipts).exists()).toBe(false);
    await selectProject(wrapper);
    expect(wrapper.findComponent(QuickRestoreReceipts).exists()).toBe(true);
    expect(get.mock.calls.map(([url]) => url)).not.toContain(RECEIPTS);
    await click(wrapper, '读取恢复回执');
    expect(get).toHaveBeenLastCalledWith(RECEIPTS);
  });

  it.each([
    ['查看保护快照', PROTECTION, '这条恢复前保护快照由 admin'],
    ['查看目标记录', SCHEDULED, '没有 Word 原件'],
  ])('回执中的「%s」打开当前历史页里对应记录的详情', async (label, id, shown) => {
    const get = setup({
      rows: [PROTECTION_ROW, SCHEDULED_ROW],
      receipts: async () => ({ items: [receiptItem()], total: 1, limit: 20, next_before: null }),
    });
    const wrapper = await mountHost();
    await click(wrapper, '读取恢复回执');
    await click(wrapper, label);
    expect(get).toHaveBeenLastCalledWith(`/api/admin/projects/11/design-history/${id}`);
    expect(new DOMWrapper(document.body).text()).toContain(shown);
  });

  it('回执读取被拒绝（403）时宿主撤销当前项目选择', async () => {
    setup({
      receipts: async () => {
        throw Object.assign(new Error('无权访问'), { status: 403 });
      },
    });
    const wrapper = await mountHost();
    await click(wrapper, '读取恢复回执');
    expect(wrapper.findComponent(QuickRestoreReceipts).exists()).toBe(false);
  });
});
