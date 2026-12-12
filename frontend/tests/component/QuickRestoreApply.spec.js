// C6 S4c-2b：恢复预览之后的二次确认、执行恢复与结果（成功、明确未执行、结果未确认与结果查询）。
// 只替换外部边界：api 对象；挂载与查找辅助在 quickRestoreHarness.js，服务器响应样例在 quickRestoreFixtures.js。
import { describe, it, expect, vi } from 'vitest';
import { defineComponent, ref } from 'vue';
import { flushPromises, mount } from '@vue/test-utils';
import { ElDialog, ElMessage } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import { restoreRetirementText } from '../../src/composables/quickHistoryLabels.js';
import { useQuickRestoreReview } from '../../src/composables/useQuickRestoreReview.js';
import {
  PROTECTION_ID,
  RESTORE_TARGET_ID,
  REVIEW_ID,
  REVIEW_TOKEN,
  restorePreview,
  restoreReceipt,
  restoreTarget,
} from './quickRestoreFixtures.js';
import {
  PREVIEW_URL,
  REAL_TRANSITION,
  ROW,
  body,
  bodyButton,
  bodyText,
  clickBody,
  deferred,
  departures,
  dialogOpen,
  expireSession,
  failure,
  open,
  reaches,
  setup,
  shownPreview,
} from './quickRestoreHarness.js';

const APPLY_URL = `/api/admin/projects/11/quick-history/${RESTORE_TARGET_ID}/restore`;
const lookupUrl = (requestId) => `/api/admin/projects/11/quick-history/restores/${requestId}`;
const PROTECTION_ROW = { ...ROW, id: PROTECTION_ID, origin: 'restore_protection', capture_seq: 8, label: '恢复前保护' };
const OTHER_REVIEW = Object.freeze({
  id: 'd5'.repeat(16),
  token: 'c7'.repeat(32),
  expires_at: '2026-12-01T08:20:00.000000Z',
});
const CONFIRM_LINES = [
  '整个项目设计将替换为所审阅快照中的内容，包括项目基本信息的 10 个字段：项目名称、版本号、数据库类型、试验名称、CRF版本、CRF版本日期、方案编号、筛选号格式、申办方、数据管理单位。',
  '恢复前会先把当前设计保存为一条恢复前保护快照；自动清理不会删除它，需要时可以从它恢复回来。',
  '项目编号、项目在列表中的位置、项目 Logo 与上传文件、项目负责人与生命周期状态（如是否在回收站）保持不变。',
  '浏览器本地保存的版式与草稿不在快照中：既不会被保存，也不会被恢复。',
  '其他浏览器或标签页中已打开的编辑页面会保留尚未保存的输入，但必须重新加载后才能保存。',
  '这次恢复不会运行保留期自动清理。',
  '确认后只发送一次恢复请求；结果确认前不能关闭本窗口，页面不会自动重试。',
];
const UNKNOWN_NOTE =
  '页面不会再次发送恢复请求，也不把服务器错误或连接中断当作「未执行」：只有查询到这次恢复的完成记录（恢复已完成），' +
  '或服务器写明没有这次恢复的完成记录（未提交），才算确认了结果。确认之前不能关闭本窗口或预览其他记录；' +
  '「查询恢复结果」只读取记录，不会再次恢复。';
const LOOKUP_BUSY = failure(409, 'BASELINE_BUSY', '项目留档正在读取、生成或清理，请稍后重试');
const STILL_UNKNOWN = '项目 #11 的恢复结果仍未确认；本页已切换或关闭，可回到该项目在恢复回执中查看是否已完成';
const LATE_DONE = '项目 #11 的恢复已完成；结果返回前本页已切换或关闭，可在恢复回执中查看';

// 服务器回执：请求编号与审阅编号取自本页实际发送的请求体。
function receiptFor(sent, overrides = {}) {
  const receipt = restoreReceipt(sent.request_id, overrides);
  return { ...receipt, detail: { ...receipt.detail, review_id: sent.review_id } };
}

// POST 按地址分流：预览返回审阅；执行按 apply 应答（默认返回这次请求的回执）。GET 只用于结果查询。
function restoring({ apply = (sent) => receiptFor(sent), preview = () => restorePreview(), lookup, global } = {}) {
  return setup({
    respond: (url, sent) => {
      if (url.endsWith('/restore-preview')) return preview(url);
      if (url.endsWith('/restore')) return apply(sent, url);
      throw new Error(`unexpected POST ${url}`);
    },
    lookup,
    global,
  });
}

const applyCalls = (post) => post.mock.calls.filter(([url]) => url.endsWith('/restore'));
const sentBody = (post, index = 0) => applyCalls(post)[index][1];
const focusedText = () => document.activeElement?.textContent?.trim();
const randomIds = (random) => random.mock.calls.filter(([array]) => array?.length === 16);

async function confirmRestore() {
  await clickBody('确认恢复…');
  await clickBody('确认恢复');
}

describe('恢复对话框：二次确认', () => {
  it('审阅显示后提供「确认恢复…」；确认步骤写明恢复范围与后果，焦点在「返回审阅」，不发送请求', async () => {
    const { wrapper, post } = restoring();
    await open(wrapper);
    expect(bodyText()).toContain('预览不会修改项目设计；只有在二次确认后才会执行恢复。');
    expect(bodyText()).toContain('须在有效期内确认恢复；过期后需要重新预览。');
    await clickBody('确认恢复…');
    const step = body().find('[data-test="restore-confirm"]');
    expect(bodyText()).toContain('确认恢复：快速记录 #9');
    for (const line of CONFIRM_LINES) expect(step.text()).toContain(line);
    expect(step.text()).toContain(restoreRetirementText(0));
    expect(shownPreview()).toBe(false);
    expect(focusedText()).toBe('返回审阅');
    expect(bodyButton('关闭')).toBeUndefined();
    expect(applyCalls(post)).toHaveLength(0);
  });

  it('按 Enter 不会确认恢复；「返回审阅」回到审阅，焦点回到「确认恢复…」，仍不发送请求', async () => {
    const { wrapper, post } = restoring();
    await open(wrapper);
    await clickBody('确认恢复…');
    for (const target of [document.activeElement, document]) {
      target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true }));
      target.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', code: 'Enter', bubbles: true }));
    }
    await flushPromises();
    expect(applyCalls(post)).toHaveLength(0);
    expect(body().find('[data-test="restore-confirm"]').exists()).toBe(true);
    await clickBody('返回审阅');
    expect(shownPreview()).toBe(true);
    expect(focusedText()).toBe('确认恢复…');
    expect(applyCalls(post)).toHaveLength(0);
  });

  it('预览生成中或预览被拒绝时不提供「确认恢复…」', async () => {
    const delayed = deferred();
    const { wrapper } = restoring({ preview: () => delayed.promise });
    await open(wrapper);
    expect(bodyButton('确认恢复…')).toBeUndefined();
    delayed.reject(failure(409, 'RESTORE_REVIEW_STALE', '项目设计已变化'));
    await flushPromises();
    expect(body().find('[data-test="restore-refusal"]').exists()).toBe(true);
    expect(bodyButton('确认恢复…')).toBeUndefined();
  });

  it('确认步骤写明恰好失效的提案数，恢复到恢复前保护快照（再修复）按同样的回执完成', async () => {
    const protectionTarget = { id: PROTECTION_ID, origin: 'restore_protection', content_hash: 'a1'.repeat(32) };
    const { wrapper, post } = restoring({
      preview: () =>
        restorePreview({
          target: restoreTarget({ id: PROTECTION_ID, origin: 'restore_protection', capture_seq: 8 }),
          retirement_count: 3,
        }),
      apply: (sent) => receiptFor(sent, { target: protectionTarget, retired_proposals: 3 }),
    });
    await open(wrapper, PROTECTION_ROW);
    await clickBody('确认恢复…');
    expect(body().find('[data-test="restore-confirm"]').text()).toContain(restoreRetirementText(3));
    await clickBody('确认恢复');
    expect(applyCalls(post).map(([url]) => url)).toEqual([
      `/api/admin/projects/11/quick-history/${PROTECTION_ID}/restore`,
    ]);
    const done = body().find('[data-test="restore-done"]').text();
    expect(done).toContain('项目设计已恢复为恢复前保护快照 #8 的内容');
    expect(done).toContain('3 条 Agent 共享定义变更提案已失效。');
  });
});

describe('恢复对话框：发送恢复请求', () => {
  it('确认后只发送一次：请求体为审阅编号、凭据与随机生成的请求编号；连点也只发送一次', async () => {
    const random = vi.spyOn(globalThis.crypto, 'getRandomValues');
    const pending = deferred();
    const { wrapper, post } = restoring({ apply: () => pending.promise });
    await open(wrapper);
    await clickBody('确认恢复…');
    const confirm = bodyButton('确认恢复');
    // 两次点击在同一轮事件中派发（重新渲染之前），第二次由恢复自身的阶段判断拦下。
    confirm.trigger('click');
    await confirm.trigger('click');
    await flushPromises();
    expect(applyCalls(post)).toHaveLength(1);
    const [url, sent] = applyCalls(post)[0];
    expect(url).toBe(APPLY_URL);
    expect(Object.keys(sent).sort()).toEqual(['request_id', 'review_id', 'token']);
    expect(sent.review_id).toBe(REVIEW_ID);
    expect(sent.token).toBe(REVIEW_TOKEN);
    const [[bytes]] = randomIds(random);
    expect(sent.request_id).toBe([...bytes].map((value) => value.toString(16).padStart(2, '0')).join(''));
    expect(sent.request_id).toMatch(/^[0-9a-f]{32}$/);
    expect(bodyText()).toContain('正在恢复');
    expect(bodyButton('关闭')).toBeUndefined();
    expect(bodyButton('返回审阅')).toBeUndefined();
    expect(bodyButton('重新预览')).toBeUndefined();
    pending.resolve(receiptFor(sent));
    await flushPromises();
    expect(body().find('[data-test="restore-done"]').exists()).toBe(true);
  });

  it('恢复在途时不能关闭或改为预览其他记录：没有右上角关闭，Esc、关闭事件与 preview 都被拒绝', async () => {
    const pending = deferred();
    const { wrapper, post } = restoring({ apply: () => pending.promise, global: REAL_TRANSITION });
    await open(wrapper);
    await confirmRestore();
    expect(body().find('.el-dialog__headerbtn').exists()).toBe(false);
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true }));
    await flushPromises();
    wrapper.findComponent(ElDialog).vm.$emit('update:modelValue', false);
    await flushPromises();
    wrapper.vm.preview(PROTECTION_ROW);
    await flushPromises();
    expect(dialogOpen(wrapper)).toBe(true);
    expect(wrapper.findComponent(ElDialog).props('modelValue')).toBe(true);
    expect(post.mock.calls.filter(([url]) => url === PREVIEW_URL)).toHaveLength(1);
    expect(post).toHaveBeenCalledTimes(2);
    pending.resolve(receiptFor(sentBody(post)));
    await flushPromises();
    expect(body().find('[data-test="restore-done"]').exists()).toBe(true);
    await clickBody('关闭');
    expect(dialogOpen(wrapper)).toBe(false);
  });

  it('凭据只随确认请求发送一次：不显示，不进入组件状态或浏览器存储；结果未确认后不再发送', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    const { wrapper, post } = restoring({
      apply: () => Promise.reject(new TypeError('Failed to fetch')),
      lookup: () => Promise.reject(new TypeError('Failed to fetch')),
    });
    await open(wrapper);
    await clickBody('确认恢复…');
    expect(document.body.innerHTML).not.toContain(REVIEW_TOKEN);
    expect(reaches(wrapper.vm.$.setupState, REVIEW_TOKEN)).toBe(false);
    await clickBody('确认恢复');
    await clickBody('查询恢复结果');
    expect(document.body.innerHTML).not.toContain(REVIEW_TOKEN);
    expect(reaches(wrapper.vm.$.setupState, REVIEW_TOKEN)).toBe(false);
    expect(JSON.stringify(setItem.mock.calls)).not.toContain(REVIEW_TOKEN);
    expect(post.mock.calls.filter(([, sent]) => JSON.stringify(sent ?? {}).includes(REVIEW_TOKEN))).toHaveLength(1);
  });
});

describe('恢复对话框：成功与明确未执行', () => {
  it('恢复成功：显示回执摘要，清空全部读取缓存并通知宿主刷新；之后只能关闭', async () => {
    const clear = vi.spyOn(api, 'clearAllCache');
    const { wrapper, post, get } = restoring();
    await open(wrapper);
    await confirmRestore();
    const requestId = sentBody(post).request_id;
    expect(clear).toHaveBeenCalledTimes(1);
    expect(wrapper.emitted('restored')).toHaveLength(1);
    expect(wrapper.emitted('outcome-unknown')).toBeUndefined();
    const done = body().find('[data-test="restore-done"]').text();
    expect(done).toContain('恢复已完成');
    expect(done).toContain('项目设计已恢复为定时快照 #9 的内容：管理员甲 于 2026-12-01T08:05:00.000000Z（UTC）提交。');
    expect(done).toContain('恢复前的设计已保存为恢复前保护快照 #10，自动清理不会删除它。');
    expect(done).toContain(
      '恢复后的设计版本 r41 · eeeeeeee…，设计校验值 b2b2b2b2b2b2；没有 Agent 共享定义变更提案失效。',
    );
    expect(done).toContain('其他浏览器或标签页中已打开的编辑页面需要重新加载后才能保存。');
    expect(done).toContain(`请求编号 ${requestId}。`);
    expect(bodyText()).toContain('恢复结果：快速记录 #9');
    expect(shownPreview()).toBe(false);
    expect(bodyButton('确认恢复…')).toBeUndefined();
    expect(bodyButton('重新预览')).toBeUndefined();
    expect(get).not.toHaveBeenCalled();
    await clickBody('关闭');
    expect(dialogOpen(wrapper)).toBe(false);
  });

  it.each([
    ['请求编号不同', () => restoreReceipt('f1'.repeat(16))],
    [
      '恢复目标不同',
      (sent) =>
        receiptFor(sent, {
          target: { id: PROTECTION_ID, origin: 'restore_protection', content_hash: 'a1'.repeat(32) },
        }),
    ],
    ['审阅编号不同', (sent) => receiptFor({ ...sent, review_id: OTHER_REVIEW.id })],
    ['格式不符', () => ({ ok: true })],
  ])('执行返回的结果与这次恢复不符（%s）：结果未确认，不清缓存，自动查询一次结果', async (_name, apply) => {
    const clear = vi.spyOn(api, 'clearAllCache');
    const { wrapper, post, get } = restoring({ apply, lookup: () => Promise.reject(LOOKUP_BUSY) });
    await open(wrapper);
    await confirmRestore();
    const panel = body().find('[data-test="restore-unknown"]').text();
    expect(panel).toContain('恢复结果未确认');
    expect(panel).toContain('恢复请求已返回，但结果与这次恢复不符或格式不正确。');
    expect(clear).not.toHaveBeenCalled();
    expect(wrapper.emitted('restored')).toBeUndefined();
    expect(wrapper.emitted('outcome-unknown')).toHaveLength(1);
    expect(get.mock.calls).toEqual([[lookupUrl(sentBody(post).request_id)]]);
    expect(applyCalls(post)).toHaveLength(1);
  });

  it.each([
    ['确认请求格式错误', failure(422, undefined, '恢复确认请求格式不正确，请检查审阅编号、确认凭据和请求编号')],
    ['请求超过处理上限', failure(413, 'BASELINE_LIMIT_EXCEEDED', '留档请求超过处理上限')],
    ['审阅不存在', failure(404, 'RESTORE_REVIEW_NOT_FOUND', '恢复审阅不存在或不属于当前管理员，请重新预览')],
    [
      '审阅已过时',
      failure(409, 'RESTORE_REVIEW_STALE', '确认前项目设计、负责人、目标快照或 Agent 提案已变化，请重新预览'),
    ],
    ['审阅不可用', failure(409, 'RESTORE_REVIEW_UNUSABLE', '恢复审阅已使用或已过期，请重新预览后再确认')],
    [
      '待失效提案超过上限',
      failure(413, 'RESTORE_PROPOSAL_LIMIT_EXCEEDED', '待失效的 Agent 共享定义变更提案超过 5000 条，不能执行恢复'),
    ],
  ])('明确未执行（%s）：写明未执行，丢弃审阅，只能重新预览或关闭', async (_name, error) => {
    const { wrapper, post, get } = restoring({ apply: () => Promise.reject(error) });
    await open(wrapper);
    await confirmRestore();
    const alert = body().find('[data-test="restore-apply-refusal"]').text();
    expect(alert).toContain(error.message);
    expect(alert).toContain('未执行恢复');
    expect(shownPreview()).toBe(false);
    expect(bodyButton('确认恢复…')).toBeUndefined();
    expect(bodyButton('关闭')).toBeTruthy();
    expect(get).not.toHaveBeenCalled();
    expect(wrapper.emitted('outcome-unknown')).toBeUndefined();
    expect(wrapper.emitted('restored')).toBeUndefined();
    await clickBody('重新预览');
    expect(post.mock.calls.filter(([url]) => url === PREVIEW_URL)).toHaveLength(2);
    expect(applyCalls(post)).toHaveLength(1);
    expect(shownPreview()).toBe(true);
  });

  it.each([
    ['项目不存在', failure(404, undefined, 'Not Found'), '项目不存在或已进入回收站，未执行恢复。'],
    [
      '恢复方案无效',
      failure(422, 'RESTORE_PLAN_INVALID', '恢复后的设计不满足当前约束或无法安全执行，不能恢复'),
      '恢复后的设计不满足当前约束或无法安全执行，不能恢复。未执行恢复；原因不是暂时繁忙，页面不会自动重试，也没有强制恢复的途径。',
    ],
  ])('明确未执行且重新预览无济于事（%s）：只能关闭', async (_name, error, message) => {
    const { wrapper } = restoring({ apply: () => Promise.reject(error) });
    await open(wrapper);
    await confirmRestore();
    expect(body().find('[data-test="restore-apply-refusal"]').text()).toBe(message);
    expect(bodyButton('重新预览')).toBeUndefined();
    expect(bodyButton('关闭')).toBeTruthy();
  });

  it('第一次请求繁忙：未执行，审阅保留；再次确认原样发送同一路径与请求体（同一请求编号）', async () => {
    const random = vi.spyOn(globalThis.crypto, 'getRandomValues');
    const busy = failure(409, 'BASELINE_BUSY', '项目正在写入，请稍后重新确认恢复');
    let attempts = 0;
    const { wrapper, post } = restoring({
      apply: (sent) => (++attempts === 1 ? Promise.reject(busy) : receiptFor(sent)),
    });
    await open(wrapper);
    await confirmRestore();
    expect(body().find('[data-test="restore-busy"]').text()).toContain(
      '项目正在写入，请稍后重新确认恢复。未执行恢复，页面不会自动重试；审阅仍在有效期内时可以再次确认恢复（沿用同一请求编号）。',
    );
    expect(shownPreview()).toBe(true);
    expect(bodyButton('确认恢复…')).toBeUndefined();
    await clickBody('再次确认恢复…');
    await clickBody('确认恢复');
    const [first, second] = applyCalls(post);
    expect(second).toEqual(first);
    expect(randomIds(random)).toHaveLength(1);
    expect(body().find('[data-test="restore-done"]').exists()).toBe(true);
  });

  it.each([
    ['繁忙', failure(409, 'BASELINE_BUSY', '项目正在写入，请稍后重新确认恢复')],
    ['审阅不可用', failure(409, 'RESTORE_REVIEW_UNUSABLE', '恢复审阅已使用或已过期，请重新预览后再确认')],
  ])('再次确认后的%s不能证明没有执行：结果未确认并自动查询一次', async (_name, second) => {
    const busy = failure(409, 'BASELINE_BUSY', '项目正在写入，请稍后重新确认恢复');
    let attempts = 0;
    const { wrapper, post, get } = restoring({
      apply: () => Promise.reject(++attempts === 1 ? busy : second),
      lookup: () => Promise.reject(LOOKUP_BUSY),
    });
    await open(wrapper);
    await confirmRestore();
    await clickBody('再次确认恢复…');
    await clickBody('确认恢复');
    const panel = body().find('[data-test="restore-unknown"]').text();
    expect(panel).toContain(`服务器返回 409：${second.message}。`);
    expect(body().find('[data-test="restore-apply-refusal"]').exists()).toBe(false);
    expect(get.mock.calls).toEqual([[lookupUrl(sentBody(post).request_id)]]);
    expect(applyCalls(post)).toHaveLength(2);
  });

  // 第一次请求繁忙时请求编号有意保留给同一审阅的再次确认；改为重新预览后它必须随旧审阅一起丢弃。
  it.each([
    [
      '确认前已变化（未执行）',
      failure(409, 'RESTORE_REVIEW_STALE', '确认前项目设计、负责人、目标快照或 Agent 提案已变化，请重新预览'),
    ],
    ['第一次请求繁忙', failure(409, 'BASELINE_BUSY', '项目正在写入，请稍后重新确认恢复')],
  ])('%s后重新预览得到新的审阅：新的确认使用新的审阅与新的请求编号', async (_name, refusal) => {
    let previews = 0;
    let attempts = 0;
    const { wrapper, post } = restoring({
      preview: () => (++previews === 1 ? restorePreview() : restorePreview({ review: OTHER_REVIEW })),
      apply: (sent) => (++attempts === 1 ? Promise.reject(refusal) : receiptFor(sent)),
    });
    await open(wrapper);
    await confirmRestore();
    await clickBody('重新预览');
    await confirmRestore();
    const [first, second] = applyCalls(post).map(([, sent]) => sent);
    expect(second.review_id).toBe(OTHER_REVIEW.id);
    expect(second.token).toBe(OTHER_REVIEW.token);
    expect(second.request_id).toMatch(/^[0-9a-f]{32}$/);
    expect(second.request_id).not.toBe(first.request_id);
    expect(body().find('[data-test="restore-done"]').exists()).toBe(true);
  });

  it('执行被拒绝（403）：未执行，清空对话框并交由宿主处理', async () => {
    const { wrapper } = restoring({ apply: () => Promise.reject(failure(403, undefined, '需要管理员权限')) });
    await open(wrapper);
    await confirmRestore();
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(dialogOpen(wrapper)).toBe(false);
    expect(ElMessage.error).toHaveBeenCalledWith('恢复未执行：需要管理员权限');
  });

  it('执行时登录过期（401）：会话失效先清空对话框，迟到的拒绝用一条提示写明未执行', async () => {
    const { wrapper } = restoring({ apply: () => expireSession() });
    await open(wrapper);
    await confirmRestore();
    expect(dialogOpen(wrapper)).toBe(false);
    expect(ElMessage.warning).toHaveBeenCalledWith(
      '项目 #11 的恢复未执行（登录已过期，请重新登录）；结果返回前本页已切换或关闭',
    );
    expect(ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(wrapper.emitted('access-lost')).toBeUndefined();
  });
});

describe('恢复对话框：结果未确认与结果查询', () => {
  it.each([
    ['连接中断', new TypeError('Failed to fetch'), '连接中断或无法读取服务器响应。'],
    [
      '服务器错误',
      failure(500, 'RESTORE_APPLY_FAILED', '恢复未完成，未做任何修改；请刷新恢复记录确认后再决定是否重新预览'),
      '服务器返回 500：恢复未完成，未做任何修改；请刷新恢复记录确认后再决定是否重新预览。',
    ],
    [
      '磁盘已满',
      failure(507, 'RESTORE_STORAGE_FULL', '数据库所在磁盘空间不足，未执行恢复，也未删除任何历史记录'),
      '服务器返回 507：数据库所在磁盘空间不足，未执行恢复，也未删除任何历史记录。',
    ],
    [
      '请求编号冲突',
      failure(409, 'RESTORE_REQUEST_CONFLICT', '该恢复请求编号已用于另一次恢复，未执行本次恢复'),
      '服务器返回 409：该恢复请求编号已用于另一次恢复，未执行本次恢复。',
    ],
    ['网关错误', failure(502, undefined, ''), '服务器返回 502：请求失败。'],
    ['未列出的代码', failure(409, 'SOMETHING_NEW', '新的拒绝'), '服务器返回 409：新的拒绝。'],
  ])(
    '结果未确认（%s）：不能关闭，自动查询一次并通知宿主刷新回执，从不再次发送恢复请求',
    async (_name, error, message) => {
      const clear = vi.spyOn(api, 'clearAllCache');
      const { wrapper, post, get } = restoring({
        apply: () => Promise.reject(error),
        lookup: () => Promise.reject(LOOKUP_BUSY),
      });
      await open(wrapper);
      await confirmRestore();
      const panel = body().find('[data-test="restore-unknown"]').text();
      expect(panel).toContain('恢复结果未确认');
      expect(panel).toContain(message);
      expect(panel).toContain(UNKNOWN_NOTE);
      expect(panel).toContain(
        '查询未完成（服务器返回 409：项目留档正在读取、生成或清理，请稍后重试）。恢复结果仍未确认',
      );
      expect(get.mock.calls).toEqual([[lookupUrl(sentBody(post).request_id)]]);
      expect(wrapper.emitted('outcome-unknown')).toHaveLength(1);
      expect(clear).not.toHaveBeenCalled();
      expect(bodyButton('查询恢复结果')).toBeTruthy();
      expect(bodyButton('关闭')).toBeUndefined();
      expect(bodyButton('重新预览')).toBeUndefined();
      expect(body().find('.el-dialog__headerbtn').exists()).toBe(false);
      wrapper.findComponent(ElDialog).vm.$emit('update:modelValue', false);
      wrapper.vm.preview(ROW);
      await flushPromises();
      expect(dialogOpen(wrapper)).toBe(true);
      expect(post.mock.calls.filter(([url]) => url === PREVIEW_URL)).toHaveLength(1);
      expect(applyCalls(post)).toHaveLength(1);
    },
  );

  it('自动查询找到这次恢复的回执：恢复已完成，清空读取缓存并通知宿主刷新', async () => {
    const clear = vi.spyOn(api, 'clearAllCache');
    const { wrapper, post, get } = restoring({
      apply: () => Promise.reject(new TypeError('Failed to fetch')),
      lookup: () => receiptFor(sentBody(post)),
    });
    await open(wrapper);
    await confirmRestore();
    expect(body().find('[data-test="restore-done"]').text()).toContain('恢复已完成');
    expect(clear).toHaveBeenCalledTimes(1);
    expect(wrapper.emitted('restored')).toHaveLength(1);
    expect(wrapper.emitted('outcome-unknown')).toHaveLength(1);
    expect(get).toHaveBeenCalledTimes(1);
    expect(applyCalls(post)).toHaveLength(1);
  });

  it('查询结果为没有完成记录：原样显示服务器说明，只提供重新预览', async () => {
    const text = '没有找到这次恢复的完成记录（未提交或不属于当前管理员）；请勿自动重试，需要时请重新预览后再确认';
    const { wrapper, post, get } = restoring({
      apply: () => Promise.reject(failure(500, 'RESTORE_OUTCOME_UNKNOWN', '恢复结果未确认')),
      lookup: () => Promise.reject(failure(404, 'RESTORE_REQUEST_NOT_FOUND', text)),
    });
    await open(wrapper);
    await confirmRestore();
    expect(body().find('[data-test="restore-apply-refusal"]').text()).toBe(text);
    expect(body().find('[data-test="restore-unknown"]').exists()).toBe(false);
    expect(bodyButton('重新预览')).toBeTruthy();
    expect(bodyButton('查询恢复结果')).toBeUndefined();
    expect(bodyButton('确认恢复…')).toBeUndefined();
    expect(bodyButton('关闭')).toBeTruthy();
    expect(get).toHaveBeenCalledTimes(1);
    expect(applyCalls(post)).toHaveLength(1);
  });

  it.each([
    [
      '繁忙',
      () => Promise.reject(LOOKUP_BUSY),
      '查询未完成（服务器返回 409：项目留档正在读取、生成或清理，请稍后重试）',
    ],
    [
      '没有代码的 404',
      () => Promise.reject(failure(404, undefined, 'Not Found')),
      '查询未完成（服务器返回 404：Not Found）',
    ],
    ['服务器错误', () => Promise.reject(failure(500, undefined, '内部错误')), '查询未完成（服务器返回 500：内部错误）'],
    ['连接中断', () => Promise.reject(new TypeError('Failed to fetch')), '查询未完成（连接中断或无法读取服务器响应）'],
    ['回执不符', () => restoreReceipt('f1'.repeat(16)), '查询到的完成记录与这次恢复不符或格式不正确，恢复结果仍未确认'],
  ])(
    '查询未得到结果（%s）：仍未确认；「查询恢复结果」每次点击只查询一次，从不发送恢复请求',
    async (_name, first, message) => {
      const later = deferred();
      let lookups = 0;
      const { wrapper, post, get } = restoring({
        apply: () => Promise.reject(new TypeError('Failed to fetch')),
        lookup: () => (++lookups === 1 ? first() : later.promise),
      });
      await open(wrapper);
      await confirmRestore();
      expect(body().find('[data-test="restore-unknown"]').text()).toContain(message);
      const query = bodyButton('查询恢复结果');
      // 两次点击在同一轮事件中派发（按钮进入加载状态之前），第二次由查询自身的判断拦下。
      query.trigger('click');
      await query.trigger('click');
      await flushPromises();
      expect(get).toHaveBeenCalledTimes(2);
      expect(bodyText()).toContain('正在查询恢复结果');
      later.resolve(receiptFor(sentBody(post)));
      await flushPromises();
      expect(body().find('[data-test="restore-done"]').exists()).toBe(true);
      expect(applyCalls(post)).toHaveLength(1);
      expect(get.mock.calls.every(([url]) => url === lookupUrl(sentBody(post).request_id))).toBe(true);
    },
  );

  it('结果查询被拒绝（403）：清空对话框并交由宿主处理，提示结果仍未确认', async () => {
    const { wrapper } = restoring({
      apply: () => Promise.reject(new TypeError('Failed to fetch')),
      lookup: () => Promise.reject(failure(403, undefined, '需要管理员权限')),
    });
    await open(wrapper);
    await confirmRestore();
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
    expect(dialogOpen(wrapper)).toBe(false);
    expect(ElMessage.error).toHaveBeenCalledWith('恢复结果查询被拒绝：需要管理员权限');
    expect(ElMessage.warning).toHaveBeenCalledWith(STILL_UNKNOWN);
  });

  it('结果查询时登录过期（401）：会话失效先清空对话框，只提示一次结果仍未确认，不提示查询被拒绝也不交由宿主', async () => {
    const { wrapper, post } = restoring({
      apply: () => Promise.reject(new TypeError('Failed to fetch')),
      lookup: () => expireSession(),
    });
    await open(wrapper);
    await confirmRestore();
    expect(dialogOpen(wrapper)).toBe(false);
    expect(ElMessage.warning).toHaveBeenCalledWith(STILL_UNKNOWN);
    expect(ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(wrapper.emitted('access-lost')).toBeUndefined();
    expect(applyCalls(post)).toHaveLength(1);
  });
});

// 关闭在结果确认前被拒绝，所以离开只有生命周期结束这几种方式。
const leaving = departures.filter(([name]) => name !== '关闭对话框');
const lateOutcomes = [
  ['已完成', (sent) => receiptFor(sent), 'success', LATE_DONE],
  [
    '未执行',
    () => Promise.reject(failure(409, 'RESTORE_REVIEW_STALE', '确认前项目设计已变化，请重新预览')),
    'warning',
    '项目 #11 的恢复未执行（确认前项目设计已变化，请重新预览）；结果返回前本页已切换或关闭',
  ],
  [
    '结果未确认',
    () => Promise.reject(failure(500, 'RESTORE_OUTCOME_UNKNOWN', '恢复结果未确认')),
    'warning',
    '项目 #11 的恢复结果未确认；结果返回前本页已切换或关闭，可回到该项目在恢复回执中查看是否已完成',
  ],
];

describe.each(leaving)('恢复在途时%s', (_departure, depart) => {
  it.each(lateOutcomes)(
    '迟到的结果（%s）只用一条提示写明结局，不显示、不查询、不通知宿主',
    async (_name, answer, level, message) => {
      const clear = vi.spyOn(api, 'clearAllCache');
      const pending = deferred();
      const { wrapper, post, get } = restoring({ apply: () => pending.promise });
      await open(wrapper);
      await confirmRestore();
      await depart(wrapper);
      await flushPromises();
      pending.resolve(answer(sentBody(post)));
      await flushPromises();
      expect(ElMessage[level]).toHaveBeenCalledWith(message);
      expect(ElMessage.success.mock.calls.length + ElMessage.warning.mock.calls.length).toBe(1);
      expect(clear).toHaveBeenCalledTimes(level === 'success' ? 1 : 0);
      expect(get).not.toHaveBeenCalled();
      expect(wrapper.emitted('restored')).toBeUndefined();
      expect(wrapper.emitted('outcome-unknown')).toBeUndefined();
      expect(body().find('[data-test="restore-done"]').exists()).toBe(false);
      expect(body().find('[data-test="restore-unknown"]').exists()).toBe(false);
    },
  );
});

describe.each(leaving)('结果未确认时%s', (_departure, depart) => {
  it.each([
    ['失败', (lookup) => lookup.reject(failure(500, undefined, '内部错误'))],
    ['被拒绝（403）', (lookup) => lookup.reject(failure(403, undefined, '需要管理员权限'))],
    ['得到与这次恢复不符的记录', (lookup) => lookup.resolve(restoreReceipt('f1'.repeat(16)))],
  ])('只提示一次结果仍未确认；迟到的查询%s不显示，也不交由宿主', async (_name, settle) => {
    const clear = vi.spyOn(api, 'clearAllCache');
    const lookup = deferred();
    let lookups = 0;
    const { wrapper } = restoring({
      apply: () => Promise.reject(new TypeError('Failed to fetch')),
      lookup: () => (++lookups === 1 ? Promise.reject(LOOKUP_BUSY) : lookup.promise),
    });
    await open(wrapper);
    await confirmRestore();
    await clickBody('查询恢复结果');
    await depart(wrapper);
    await flushPromises();
    // 静默的会话变化要到下一次读取返回时才被发现，所以先让查询结束再核对提示。
    settle(lookup);
    await flushPromises();
    expect(ElMessage.warning).toHaveBeenCalledWith(STILL_UNKNOWN);
    expect(ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(ElMessage.success).not.toHaveBeenCalled();
    expect(clear).not.toHaveBeenCalled();
    expect(wrapper.emitted('access-lost')).toBeUndefined();
    expect(body().find('[data-test="restore-unknown"]').exists()).toBe(false);
  });

  it('迟到的查询找到这次恢复的回执：仍清空读取缓存，并提示恢复已完成', async () => {
    const clear = vi.spyOn(api, 'clearAllCache');
    const lookup = deferred();
    let lookups = 0;
    const { wrapper, post } = restoring({
      apply: () => Promise.reject(new TypeError('Failed to fetch')),
      lookup: () => (++lookups === 1 ? Promise.reject(LOOKUP_BUSY) : lookup.promise),
    });
    await open(wrapper);
    await confirmRestore();
    await clickBody('查询恢复结果');
    await depart(wrapper);
    await flushPromises();
    lookup.resolve(receiptFor(sentBody(post)));
    await flushPromises();
    expect(ElMessage.warning).toHaveBeenCalledWith(STILL_UNKNOWN);
    expect(ElMessage.success).toHaveBeenCalledWith(LATE_DONE);
    expect(clear).toHaveBeenCalledTimes(1);
    expect(wrapper.emitted('restored')).toBeUndefined();
    expect(body().find('[data-test="restore-done"]').exists()).toBe(false);
  });
});

// 只有恢复请求和结果查询本身的失败参与结果分类：结果处理（含通知宿主刷新）中的异常不能被读成连接中断。
// 直接挂载组合函数，宿主回调是普通函数；开发构建中 Vue 也会把事件处理器的异常重新抛出到 emit 的调用方。
describe('恢复结果处理中的异常', () => {
  function mountReview(onRestored) {
    const Probe = defineComponent({
      setup: () =>
        useQuickRestoreReview(
          { projectId: ref(11), active: ref(true) },
          { onAccessLost: () => {}, onTargetMissing: () => {}, onRestored, onOutcomeUnknown: () => {} },
        ),
      render: () => null,
    });
    return mount(Probe).vm;
  }

  it('宿主刷新出错时恢复仍显示为已完成：异常交回调用方，不读成结果未确认，也不查询结果', async () => {
    const post = vi
      .spyOn(api, 'post')
      .mockImplementation(async (url, sent) =>
        url.endsWith('/restore-preview') ? restorePreview() : receiptFor(sent),
      );
    const get = vi.spyOn(api, 'get').mockRejectedValue(new Error('unexpected GET'));
    const review = mountReview(() => {
      throw new Error('宿主刷新失败');
    });
    await review.preview(ROW);
    review.startConfirm();
    await expect(review.apply()).rejects.toThrow('宿主刷新失败');
    await flushPromises();
    expect(review.phase).toBe('done');
    expect(review.outcome.request_id).toBe(sentBody(post).request_id);
    expect(get).not.toHaveBeenCalled();
  });

  it('结果查询找到这次恢复的回执后宿主刷新出错：仍显示为已完成，异常交回调用方，不显示为查询未完成', async () => {
    const post = vi.spyOn(api, 'post').mockImplementation(async (url) => {
      if (url.endsWith('/restore-preview')) return restorePreview();
      throw new TypeError('Failed to fetch');
    });
    let lookups = 0;
    vi.spyOn(api, 'get').mockImplementation(async () => {
      if (++lookups === 1) throw LOOKUP_BUSY;
      return receiptFor(sentBody(post));
    });
    const review = mountReview(() => {
      throw new Error('宿主刷新失败');
    });
    await review.preview(ROW);
    review.startConfirm();
    await review.apply();
    await flushPromises();
    expect(review.phase).toBe('unknown');
    await expect(review.checkOutcome()).rejects.toThrow('宿主刷新失败');
    expect(review.phase).toBe('done');
    expect(review.outcome.request_id).toBe(sentBody(post).request_id);
    expect(review.checkMessage).toBe('');
    expect(lookups).toBe(2);
    expect(applyCalls(post)).toHaveLength(1);
  });
});
