import { describe, it, expect, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { ElMessage } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import QuickRestoreReceipts from '../../src/components/QuickRestoreReceipts.vue';

const FIRST_PAGE = '/api/admin/projects/11/quick-history/restores?limit=20';
const TARGET = 'b'.repeat(32);
const PROTECTION = 'c'.repeat(32);
const REVISION = `"crf-design-v1:p11:${'e'.repeat(32)}:r42"`;

function receipt(request, overrides = {}) {
  return {
    request_id: request.repeat(32),
    committed_at: '2026-12-01T08:00:00.000000Z',
    actor_username: 'admin',
    target: { id: TARGET, origin: 'scheduled', content_hash: 'a1'.repeat(32) },
    protection: { id: PROTECTION, retained: true },
    resulting_revision: REVISION,
    retired_proposals: 2,
    ...overrides,
  };
}

function page(items, overrides = {}) {
  return { items, total: items.length, limit: 20, next_before: null, ...overrides };
}

function quickRow(id, captureSeq, origin) {
  return { id, project_id: 11, kind: 'data_only', origin, capture_seq: captureSeq, label: '快速记录' };
}

function setup({ respond = () => page([receipt('1')]), rows = [] } = {}) {
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => respond(url));
  const wrapper = mount(QuickRestoreReceipts, { props: { projectId: 11, active: true, rows } });
  return { wrapper, get };
}

function failure(status, code) {
  return Object.assign(new Error(`服务器拒绝（${status}）`), { status, code });
}

async function click(wrapper, text) {
  const target = wrapper.findAll('button').find((node) => node.text() === text);
  if (!target) throw new Error(`missing button ${text}`);
  await target.trigger('click');
  await flushPromises();
}

const button = (wrapper, text) => wrapper.findAll('button').find((node) => node.text() === text);
const receiptTexts = (wrapper) => wrapper.findAll('[data-test="restore-receipt"]').map((node) => node.text());

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((done, fail) => {
    resolve = done;
    reject = fail;
  });
  return { promise, resolve, reject };
}

describe('恢复回执列表（只读）', () => {
  it('挂载时不读取；点击「读取恢复回执」才读取当前项目的第一页', async () => {
    const { wrapper, get } = setup();
    expect(get).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain('回执只记录提交时间、执行管理员、编号、校验值和数量，不含设计内容');
    expect(wrapper.text()).toContain(
      '失效的提案是恢复时该项目全部待审批或已批准、尚未应用的 Agent 共享定义变更提案（含未过期的），在 Agent 授权中显示为已拒绝',
    );
    await click(wrapper, '读取恢复回执');
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith(FIRST_PAGE);
    expect(button(wrapper, '刷新恢复回执')).toBeTruthy();
  });

  it('每条回执写明提交时间、执行管理员、恢复目标、保护快照、失效提案数、恢复后版本和请求编号', async () => {
    const { wrapper } = setup();
    await click(wrapper, '读取恢复回执');
    const [text] = receiptTexts(wrapper);
    expect(text).toContain('提交时间（UTC）：2026-12-01T08:00:00.000000Z');
    expect(text).toContain('执行管理员：admin');
    expect(text).toContain('恢复目标：定时快照 · 设计校验值 a1a1a1a1a1a1');
    expect(text).toContain('恢复前保护快照：已保留');
    expect(text).toContain('失效的 Agent 共享定义变更提案：2 条');
    expect(text).toContain('恢复后版本：r42 · eeeeeeee…');
    expect(text).toContain(`请求编号：${'1'.repeat(32)}`);
    expect(wrapper.find('code[title]').attributes('title')).toBe(REVISION);
    expect(wrapper.find('[data-test="restore-receipts-summary"]').text()).toBe('共 1 条回执 · 第 1 页');
  });

  it('恢复后版本无法识别时原样显示完整值', async () => {
    const { wrapper } = setup({ respond: () => page([receipt('1', { resulting_revision: 'opaque-revision' })]) });
    await click(wrapper, '读取恢复回执');
    expect(receiptTexts(wrapper)[0]).toContain('恢复后版本：opaque-revision');
    expect(wrapper.find('code[title]').attributes('title')).toBe('opaque-revision');
  });

  it('没有回执时写明无记录，也不显示翻页', async () => {
    const { wrapper } = setup({ respond: () => page([], { total: 0 }) });
    await click(wrapper, '读取恢复回执');
    expect(wrapper.text()).toContain('无恢复回执记录');
    expect(button(wrapper, '较早的回执')).toBeUndefined();
  });

  it('保护快照已被删除时写明删除且回执仍保留，不提供查看入口', async () => {
    const retainedNot = receipt('1', { protection: { id: PROTECTION, retained: false } });
    const { wrapper } = setup({
      respond: () => page([retainedNot]),
      rows: [quickRow(PROTECTION, 11, 'restore_protection')],
    });
    await click(wrapper, '读取恢复回执');
    expect(receiptTexts(wrapper)[0]).toContain('恢复前保护快照：已删除（回执仍保留）');
    expect(button(wrapper, '查看保护快照')).toBeUndefined();
  });

  it('目标记录和保护快照在当前历史页时可直接打开，向宿主交出该行', async () => {
    const target = quickRow(TARGET, 9, 'scheduled');
    const protection = quickRow(PROTECTION, 11, 'restore_protection');
    const { wrapper } = setup({ rows: [protection, target] });
    await click(wrapper, '读取恢复回执');
    expect(button(wrapper, '查看目标记录').attributes('aria-label')).toBe('查看目标记录 #9');
    expect(button(wrapper, '查看保护快照').attributes('aria-label')).toBe('查看保护快照 #11');
    await click(wrapper, '查看目标记录');
    await click(wrapper, '查看保护快照');
    expect(wrapper.emitted('show-record')).toEqual([[target], [protection]]);
  });

  it('目标记录和保护快照不在当前历史页时写明，目标还可能已被删除，不提供查看入口', async () => {
    const { wrapper } = setup({ rows: [quickRow('d'.repeat(32), 3, 'scheduled')] });
    await click(wrapper, '读取恢复回执');
    const [text] = receiptTexts(wrapper);
    expect(text).toContain('（不在当前历史页；可能在其他页，也可能已被删除）');
    expect(text.match(/（不在当前历史页）/g)).toHaveLength(1);
    expect(button(wrapper, '查看目标记录')).toBeUndefined();
    expect(button(wrapper, '查看保护快照')).toBeUndefined();
  });

  it('按服务器给出的 next_before 翻到较早的回执，再按记下的位置回到较新的一页', async () => {
    const pages = {
      [FIRST_PAGE]: page([receipt('3')], { total: 3, next_before: 30 }),
      [`${FIRST_PAGE}&before=30`]: page([receipt('2')], { total: 3, next_before: 20 }),
      [`${FIRST_PAGE}&before=20`]: page([receipt('1')], { total: 3, next_before: null }),
    };
    const { wrapper, get } = setup({ respond: (url) => pages[url] });
    await click(wrapper, '读取恢复回执');
    expect(button(wrapper, '较新的回执').attributes('disabled')).toBeDefined();
    await click(wrapper, '较早的回执');
    await click(wrapper, '较早的回执');
    expect(get).toHaveBeenLastCalledWith(`${FIRST_PAGE}&before=20`);
    expect(wrapper.find('[data-test="restore-receipts-summary"]').text()).toBe('共 3 条回执 · 第 3 页');
    expect(button(wrapper, '较早的回执').attributes('disabled')).toBeDefined();
    await click(wrapper, '较新的回执');
    expect(get).toHaveBeenLastCalledWith(`${FIRST_PAGE}&before=30`);
    expect(receiptTexts(wrapper)[0]).toContain(`请求编号：${'2'.repeat(32)}`);
    await click(wrapper, '较新的回执');
    expect(get).toHaveBeenLastCalledWith(FIRST_PAGE);
    expect(wrapper.find('[data-test="restore-receipts-summary"]').text()).toBe('共 3 条回执 · 第 1 页');
  });

  it('较早一页读取失败时停在当前页，记下的位置不变', async () => {
    const pages = {
      [FIRST_PAGE]: page([receipt('3')], { total: 3, next_before: 30 }),
      [`${FIRST_PAGE}&before=30`]: page([receipt('2')], { total: 3, next_before: 20 }),
    };
    const { wrapper, get } = setup({ respond: (url) => pages[url] });
    await click(wrapper, '读取恢复回执');
    get.mockRejectedValueOnce(failure(500));
    await click(wrapper, '较早的回执');
    expect(wrapper.text()).toContain('恢复回执读取失败，列表未更新：服务器拒绝（500）');
    expect(wrapper.find('[data-test="restore-receipts-summary"]').text()).toBe('共 3 条回执 · 第 1 页');
    expect(receiptTexts(wrapper)[0]).toContain(`请求编号：${'3'.repeat(32)}`);
    await click(wrapper, '较早的回执');
    expect(get).toHaveBeenLastCalledWith(`${FIRST_PAGE}&before=30`);
    expect(wrapper.find('[data-test="restore-receipts-summary"]').text()).toBe('共 3 条回执 · 第 2 页');
  });

  it('两位管理员恰好使用同一请求编号时逐条显示，刷新后不串行', async () => {
    const shared = (actor) => receipt('1', { actor_username: actor });
    const pages = [page([receipt('3'), receipt('4')]), page([shared('admin'), shared('reviewer')])];
    const { wrapper } = setup({ respond: () => pages.shift() });
    await click(wrapper, '读取恢复回执');
    await click(wrapper, '刷新恢复回执');
    const texts = receiptTexts(wrapper);
    expect(texts).toHaveLength(2);
    expect(texts[0]).toContain('执行管理员：admin');
    expect(texts[1]).toContain('执行管理员：reviewer');
  });

  it('同一标签页会话变化后点击刷新：先清空旧回执，再以当前会话读取', async () => {
    const delayed = deferred();
    const { wrapper, get } = setup();
    await click(wrapper, '读取恢复回执');
    get.mockReturnValueOnce(delayed.promise);
    localStorage.setItem('crf_token', 'restore-receipts-new-session');
    await click(wrapper, '刷新恢复回执');
    expect(get).toHaveBeenCalledTimes(2);
    expect(receiptTexts(wrapper)).toEqual([]);
    expect(wrapper.find('[data-test="restore-receipts-summary"]').exists()).toBe(false);
    delayed.resolve(page([receipt('2')]));
    await flushPromises();
    expect(receiptTexts(wrapper)).toHaveLength(1);
    expect(receiptTexts(wrapper)[0]).toContain(`请求编号：${'2'.repeat(32)}`);
  });

  it('连续点击只发一次读取', async () => {
    const delayed = deferred();
    const { wrapper, get } = setup();
    get.mockReturnValueOnce(delayed.promise);
    const target = button(wrapper, '读取恢复回执');
    await Promise.all([target.trigger('click'), target.trigger('click')]);
    delayed.resolve(page([receipt('1')]));
    await flushPromises();
    expect(get).toHaveBeenCalledTimes(1);
    expect(receiptTexts(wrapper)).toHaveLength(1);
  });

  it('项目历史繁忙时中性提示，保留上次读取的回执且不自动重试', async () => {
    const { wrapper, get } = setup();
    await click(wrapper, '读取恢复回执');
    get.mockRejectedValueOnce(failure(409, 'BASELINE_BUSY'));
    await click(wrapper, '刷新恢复回执');
    expect(wrapper.text()).toContain('项目历史正忙（可能正在恢复或删除记录），回执列表未更新，请稍后手动刷新');
    expect(receiptTexts(wrapper)).toHaveLength(1);
    expect(get).toHaveBeenCalledTimes(2);
  });

  it('其他失败保留上次读取的回执并说明列表未更新', async () => {
    const { wrapper, get } = setup();
    await click(wrapper, '读取恢复回执');
    get.mockRejectedValueOnce(failure(500, 'INTERNAL'));
    await click(wrapper, '刷新恢复回执');
    expect(wrapper.text()).toContain('恢复回执读取失败，列表未更新：服务器拒绝（500）');
    expect(receiptTexts(wrapper)).toHaveLength(1);
  });

  it('项目不存在或已进入回收站时清空回执并说明原因', async () => {
    const { wrapper, get } = setup();
    await click(wrapper, '读取恢复回执');
    get.mockRejectedValueOnce(failure(404));
    await click(wrapper, '刷新恢复回执');
    expect(wrapper.text()).toContain('项目不存在或已进入回收站，无法读取恢复回执');
    expect(receiptTexts(wrapper)).toEqual([]);
    expect(button(wrapper, '读取恢复回执')).toBeTruthy();
  });

  it.each([401, 403])('读取被 %s 拒绝时清空回执并通知宿主', async (status) => {
    const { wrapper, get } = setup();
    await click(wrapper, '读取恢复回执');
    get.mockRejectedValueOnce(failure(status));
    await click(wrapper, '刷新恢复回执');
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(receiptTexts(wrapper)).toEqual([]);
    expect(ElMessage.error).toHaveBeenCalledWith(`恢复回执读取被拒绝：服务器拒绝（${status}）`);
  });

  it.each([
    ['条目不是数组', { items: 'x', total: 0, limit: 20, next_before: null }],
    [
      '目标来源不在封闭集合内',
      page([receipt('1', { target: { id: TARGET, origin: 'manual', content_hash: 'a1'.repeat(32) } })]),
    ],
    ['保护快照状态不是布尔值', page([receipt('1', { protection: { id: PROTECTION, retained: 'yes' } })])],
    ['总数为负', page([receipt('1')], { total: -1 })],
    ['翻页位置不是正整数', page([receipt('1')], { next_before: 0 })],
  ])('回执格式不符（%s）时不显示并说明', async (_name, payload) => {
    const { wrapper } = setup({ respond: () => payload });
    await click(wrapper, '读取恢复回执');
    expect(receiptTexts(wrapper)).toEqual([]);
    expect(wrapper.text()).toContain('恢复回执读取失败，列表未更新：恢复回执与预期格式不符');
    expect(wrapper.find('[data-test="restore-receipts-summary"]').exists()).toBe(false);
    expect(wrapper.text()).not.toContain('无恢复回执记录');
    expect(button(wrapper, '读取恢复回执')).toBeTruthy();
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
    ['静默会话变化', async () => localStorage.setItem('crf_token', 'restore-receipts-session-change')],
    ['卸载', async (wrapper) => wrapper.unmount()],
  ];
  it.each(departures)('%s后迟到的回执不发布', async (_name, depart) => {
    const delayed = deferred();
    const { wrapper, get } = setup();
    get.mockReturnValueOnce(delayed.promise);
    await click(wrapper, '读取恢复回执');
    await depart(wrapper);
    delayed.resolve(page([receipt('1')]));
    await flushPromises();
    if (wrapper.exists()) expect(receiptTexts(wrapper)).toEqual([]);
    expect(get).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it.each([403, 500])('页面停用后迟到的失败（%s）不通知宿主、不提示也不显示错误', async (status) => {
    const delayed = deferred();
    const { wrapper, get } = setup();
    get.mockReturnValueOnce(delayed.promise);
    await click(wrapper, '读取恢复回执');
    await wrapper.setProps({ active: false });
    delayed.reject(failure(status));
    await flushPromises();
    expect(wrapper.emitted('access-lost')).toBeUndefined();
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(wrapper.find('.el-alert').exists()).toBe(false);
  });

  it('切换项目后清空回执，且不自动读取新项目', async () => {
    const { wrapper, get } = setup();
    await click(wrapper, '读取恢复回执');
    await wrapper.setProps({ projectId: 12 });
    await flushPromises();
    expect(receiptTexts(wrapper)).toEqual([]);
    expect(get).toHaveBeenCalledTimes(1);
    expect(button(wrapper, '读取恢复回执')).toBeTruthy();
  });
});

// C6 S4c-2b：本页的恢复有结果（已完成或结果未确认）时，宿主调用组件暴露的 reload()。
describe('恢复有结果后由宿主重读', () => {
  it('reload 丢弃已显示的回执与在途读取，以新的读取周期重读第一页', async () => {
    const delayed = deferred();
    const { wrapper, get } = setup();
    await click(wrapper, '读取恢复回执');
    get.mockReturnValueOnce(delayed.promise);
    await button(wrapper, '刷新恢复回执').trigger('click');
    get.mockResolvedValueOnce(page([receipt('2')]));
    await wrapper.vm.reload();
    delayed.resolve(page([receipt('3')]));
    await flushPromises();
    expect(get.mock.calls.map(([url]) => url)).toEqual([FIRST_PAGE, FIRST_PAGE, FIRST_PAGE]);
    const texts = receiptTexts(wrapper);
    expect(texts).toHaveLength(1);
    expect(texts[0]).toContain('2'.repeat(32));
    expect(button(wrapper, '刷新恢复回执')).toBeTruthy();
  });

  it('页面停用时 reload 不读取', async () => {
    const { wrapper, get } = setup();
    await click(wrapper, '读取恢复回执');
    await wrapper.setProps({ active: false });
    await wrapper.vm.reload();
    await flushPromises();
    expect(get).toHaveBeenCalledTimes(1);
    expect(receiptTexts(wrapper)).toEqual([]);
  });
});
