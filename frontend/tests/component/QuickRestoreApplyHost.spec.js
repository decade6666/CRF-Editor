// C6 S4c-2b：留档页在恢复完成后刷新相关读取；结果未确认时只刷新恢复回执，离开再回来仍可在回执中查到这次恢复。
// 只替换外部边界：api 对象；恢复样例与对话框测试共用 quickRestoreFixtures.js，宿主查找辅助在 quickRestoreHarness.js。
import { describe, it, expect, vi } from 'vitest';
import { defineComponent, h, KeepAlive, ref } from 'vue';
import { mount, flushPromises } from '@vue/test-utils';
import { ElPagination } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import DesignBaselinesView from '../../src/components/DesignBaselinesView.vue';
import DesignBaselineComparison from '../../src/components/DesignBaselineComparison.vue';
import {
  PROTECTION_ID,
  RESTORE_TARGET_ID,
  restorePreview,
  restoreReceipt,
  restoreTarget,
} from './quickRestoreFixtures.js';
import { body, clickBody, deferred, failure, previewButton, quickRow, selectProject } from './quickRestoreHarness.js';

const PROJECTS = '/api/admin/design-baseline-projects';
const HISTORY = (offset) => `/api/admin/projects/11/design-history?limit=20&offset=${offset}`;
const RECEIPTS = '/api/admin/projects/11/quick-history/restores?limit=20';
const LOOKUP_PREFIX = '/api/admin/projects/11/quick-history/restores/';
const STATUS = '/api/admin/quick-history/status?limit=20&offset=0';
const ROWS = [quickRow(RESTORE_TARGET_ID, 9, 'scheduled'), quickRow(PROTECTION_ID, 8, 'restore_protection')];
const BUSY = failure(409, 'BASELINE_BUSY', '项目留档正在读取、生成或清理，请稍后重试');

function receiptFor(sent) {
  const receipt = restoreReceipt(sent.request_id);
  return { ...receipt, detail: { ...receipt.detail, review_id: sent.review_id } };
}

// 恢复回执条目（RestoreReceiptItem）：列表只给保护快照是否仍保留，不给其校验值和明细。
function receiptItem(requestId) {
  const receipt = restoreReceipt(requestId);
  return {
    request_id: receipt.request_id,
    committed_at: receipt.committed_at,
    actor_username: receipt.actor_username,
    target: receipt.target,
    protection: { id: receipt.protection.id, retained: true },
    resulting_revision: receipt.resulting_revision,
    retired_proposals: receipt.retired_proposals,
  };
}

// history 决定项目 11 的历史列表（默认 ROWS），preview 与 apply 决定预览和恢复请求的应答（都收到请求地址），
// receipts 决定回执列表读取的应答，lookup 决定结果查询的应答；状态卡的读取不返回，只计数。
function hostRoutes({
  history = () => ROWS,
  preview = () => restorePreview(),
  apply = receiptFor,
  receipts = () => [],
  lookup = () => Promise.reject(BUSY),
} = {}) {
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
    if (url.startsWith(PROJECTS))
      return {
        items: [
          { id: 11, name: '项目A', owner_username: '用户A' },
          { id: 12, name: '项目B', owner_username: '用户B' },
        ],
        total: 2,
      };
    if (url.includes('design-history?')) {
      const rows = url.includes('/projects/11/') ? history() : [];
      const total = rows.length ? 25 : 0;
      return { items: rows, total, formal_total: 0, quick_total: total, limit: 20, offset: 0 };
    }
    if (url === RECEIPTS) {
      const items = await receipts();
      return { items, total: items.length, limit: 20, next_before: null };
    }
    if (url.startsWith(LOOKUP_PREFIX)) return lookup(url);
    if (url === STATUS) return new Promise(() => {});
    throw new Error(`unexpected GET ${url}`);
  });
  const post = vi.spyOn(api, 'post').mockImplementation(async (url, sent) => {
    if (url.endsWith('/restore-preview')) return preview(url);
    if (url.endsWith('/restore')) return apply(sent, url);
    throw new Error(`unexpected POST ${url}`);
  });
  return { get, post };
}

// keepAlive 为真时把留档页放进 KeepAlive，shown 控制停用与重新启用。
async function mountHost({ keepAlive = false } = {}) {
  const shown = ref(true);
  const wrapper = keepAlive
    ? mount(defineComponent({ setup: () => () => h(KeepAlive, () => (shown.value ? h(DesignBaselinesView) : null)) }))
    : mount(DesignBaselinesView);
  await flushPromises();
  const host = keepAlive ? wrapper.findComponent(DesignBaselinesView) : wrapper;
  await selectProject(host);
  return { host, shown };
}

async function confirmFor(host, captureSeq = 9) {
  await previewButton(host, captureSeq).trigger('click');
  await flushPromises();
  await clickBody('确认恢复…');
}

const applyCalls = (post) => post.mock.calls.filter(([url]) => url.endsWith('/restore'));
const readsAfter = (get, count) => get.mock.calls.slice(count).map(([url]) => url);
const receiptTexts = (host) => host.findAll('[data-test="restore-receipt"]').map((node) => node.text());
const contextVersion = (host) => host.findComponent(DesignBaselineComparison).props('contextVersion');
const hostButton = (host, labels) => host.findAll('button').find((node) => labels.includes(node.text()));

describe('留档页：恢复完成后的刷新', () => {
  it('清空读取缓存后重新读取第一页历史、项目列表与恢复回执，比较重新开始；自动快照状态收起时不读取', async () => {
    const clear = vi.spyOn(api, 'clearAllCache');
    const { get } = hostRoutes();
    const { host } = await mountHost();
    host.findComponent(ElPagination).vm.$emit('current-change', 2);
    await flushPromises();
    expect(get).toHaveBeenLastCalledWith(HISTORY(20));
    const version = contextVersion(host);
    await confirmFor(host);
    const reads = get.mock.calls.length;
    await clickBody('确认恢复');
    const after = readsAfter(get, reads);
    expect(after.filter((url) => url === HISTORY(0))).toHaveLength(1);
    expect(after.filter((url) => url.startsWith(PROJECTS))).toHaveLength(1);
    expect(after.filter((url) => url === RECEIPTS)).toHaveLength(1);
    expect(after).not.toContain(STATUS);
    expect(after.some((url) => url.startsWith(LOOKUP_PREFIX))).toBe(false);
    expect(contextVersion(host)).toBe(version + 1);
    expect(clear).toHaveBeenCalledTimes(1);
    expect(clear.mock.invocationCallOrder[0]).toBeLessThan(get.mock.invocationCallOrder[reads]);
  });

  it('恢复完成后回执列表显示这次恢复', async () => {
    let committed = [];
    const { post } = hostRoutes({
      apply: (sent) => {
        committed = [receiptItem(sent.request_id)];
        return receiptFor(sent);
      },
      receipts: () => committed,
    });
    const { host } = await mountHost();
    await confirmFor(host);
    await clickBody('确认恢复');
    expect(receiptTexts(host)).toHaveLength(1);
    expect(receiptTexts(host)[0]).toContain(`请求编号：${applyCalls(post)[0][1].request_id}`);
  });

  // 再修复（M-4 c）：恢复到 #9 后，刷新后的列表才出现这次恢复保存的恢复前保护快照 #10（与回执一致）；
  // 关闭后把项目恢复到它，这次恢复又保存新的保护快照 #11。
  it('恢复完成并关闭后，可从刷新后的列表恢复到这次恢复保存的恢复前保护快照：新的审阅与新的请求编号', async () => {
    const scheduled = quickRow(RESTORE_TARGET_ID, 9, 'scheduled');
    const protectionReview = { ...restorePreview().review, id: 'd5'.repeat(16) };
    const protection = { id: PROTECTION_ID, origin: 'restore_protection', content_hash: 'c3'.repeat(32) };
    const doneText = () => body().find('[data-test="restore-done"]').text();
    let restored = false;
    const { get, post } = hostRoutes({
      history: () => (restored ? [quickRow(PROTECTION_ID, 10, 'restore_protection'), scheduled] : [scheduled]),
      preview: (url) =>
        url.includes(PROTECTION_ID)
          ? restorePreview({
              target: restoreTarget({ id: PROTECTION_ID, origin: 'restore_protection', capture_seq: 10 }),
              review: protectionReview,
            })
          : restorePreview(),
      apply: (sent, url) => {
        const receipt = receiptFor(sent);
        if (!url.includes(PROTECTION_ID)) {
          restored = true;
          return receipt;
        }
        return {
          ...receipt,
          target: protection,
          protection: { id: 'd'.repeat(32), content_hash: 'c4'.repeat(32) },
          detail: { ...receipt.detail, protection_capture_seq: 11 },
        };
      },
    });
    const { host } = await mountHost();
    expect(previewButton(host, 10).exists()).toBe(false);
    await confirmFor(host, 9);
    await clickBody('确认恢复');
    expect(doneText()).toContain('恢复前的设计已保存为恢复前保护快照 #10');
    await clickBody('关闭');
    expect(previewButton(host, 10).exists()).toBe(true);
    const reads = get.mock.calls.length;
    await confirmFor(host, 10);
    await clickBody('确认恢复');
    const [first, second] = applyCalls(post);
    expect(first[0]).toBe(`/api/admin/projects/11/quick-history/${RESTORE_TARGET_ID}/restore`);
    expect(second[0]).toBe(`/api/admin/projects/11/quick-history/${PROTECTION_ID}/restore`);
    expect(second[1].review_id).toBe(protectionReview.id);
    expect(second[1].request_id).toMatch(/^[0-9a-f]{32}$/);
    expect(second[1].request_id).not.toBe(first[1].request_id);
    expect(doneText()).toContain('项目设计已恢复为恢复前保护快照 #10 的内容');
    expect(doneText()).toContain('恢复前的设计已保存为恢复前保护快照 #11');
    expect(readsAfter(get, reads).filter((url) => url === HISTORY(0))).toHaveLength(1);
  });

  it('自动快照状态已展开时，恢复完成后重新读取当前页状态', async () => {
    const { get } = hostRoutes();
    const { host } = await mountHost();
    await hostButton(host, ['展开自动快照状态']).trigger('click');
    await flushPromises();
    expect(get.mock.calls.filter(([url]) => url === STATUS)).toHaveLength(1);
    await confirmFor(host);
    await clickBody('确认恢复');
    expect(get.mock.calls.filter(([url]) => url === STATUS)).toHaveLength(2);
  });

  it('恢复在途时宿主不发出任何读取', async () => {
    const pending = deferred();
    const { get, post } = hostRoutes({ apply: () => pending.promise });
    const { host } = await mountHost();
    await confirmFor(host);
    const reads = get.mock.calls.length;
    await clickBody('确认恢复');
    await flushPromises();
    expect(get.mock.calls.length).toBe(reads);
    pending.resolve(receiptFor(applyCalls(post)[0][1]));
    await flushPromises();
    expect(readsAfter(get, reads)).toContain(HISTORY(0));
  });
});

describe('留档页：结果未确认后的回执', () => {
  it('结果未确认时宿主只重新读取恢复回执（只读），不重新读取历史或项目列表', async () => {
    const { get } = hostRoutes({ apply: () => Promise.reject(new TypeError('Failed to fetch')) });
    const { host } = await mountHost();
    await confirmFor(host);
    const reads = get.mock.calls.length;
    await clickBody('确认恢复');
    const after = readsAfter(get, reads);
    expect(after.filter((url) => url === RECEIPTS)).toHaveLength(1);
    expect(after.filter((url) => url.startsWith(LOOKUP_PREFIX))).toHaveLength(1);
    expect(after.some((url) => url.includes('design-history?') || url.startsWith(PROJECTS))).toBe(false);
  });

  it.each([
    [
      '停用再启用页面',
      async ({ shown }) => {
        shown.value = false;
        await flushPromises();
        shown.value = true;
        await flushPromises();
      },
    ],
    [
      '切换项目 A→B→A',
      async ({ host }) => {
        await selectProject(host, 12);
        await selectProject(host, 11);
      },
    ],
  ])('结果未确认后%s：回执列表仍可查到这次恢复，恢复请求只发送过一次', async (_name, leaveAndReturn) => {
    let committed = [];
    let serverBusy = true;
    const { post } = hostRoutes({
      apply: (sent) => {
        committed = [receiptItem(sent.request_id)];
        return Promise.reject(failure(500, 'RESTORE_OUTCOME_UNKNOWN', '恢复结果未确认'));
      },
      receipts: () => (serverBusy ? Promise.reject(BUSY) : committed),
    });
    const { host, shown } = await mountHost({ keepAlive: true });
    await confirmFor(host);
    await clickBody('确认恢复');
    expect(receiptTexts(host)).toEqual([]);
    await leaveAndReturn({ shown, host });
    // 服务器上的恢复结束后，管理员点击读取回执即可看到这次恢复；页面从不再次发送恢复请求。
    serverBusy = false;
    await hostButton(host, ['读取恢复回执', '刷新恢复回执']).trigger('click');
    await flushPromises();
    expect(receiptTexts(host)).toHaveLength(1);
    expect(receiptTexts(host)[0]).toContain(`请求编号：${applyCalls(post)[0][1].request_id}`);
    expect(applyCalls(post)).toHaveLength(1);
  });
});

describe('留档页：恢复说明（F-2）', () => {
  it('页面说明写明可以预览后经二次确认恢复，不再声称不提供恢复', async () => {
    hostRoutes();
    const { host } = await mountHost();
    const text = host.text();
    expect(text).toContain('本页可查看快速记录、逐条永久删除，或预览后经二次确认恢复到某条快速记录');
    expect(text).not.toContain('暂不提供恢复');
  });
});
