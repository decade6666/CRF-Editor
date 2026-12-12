// C6 S4c-2a：单条快速记录的恢复预览与过期提案作废（二次确认与执行见 QuickRestoreApply.spec.js）。
// 只替换外部边界：api 对象与 ElMessageBox.confirm；挂载与查找辅助在 quickRestoreHarness.js，
// 服务器响应样例与 node:test 规则测试共用 quickRestoreFixtures.js。
import { describe, it, expect, vi, onTestFinished } from 'vitest';
import { flushPromises } from '@vue/test-utils';
import { ElMessage, ElMessageBox } from 'element-plus';
import { RESTORE_EXCLUSION_LABELS } from '../../src/composables/quickHistoryLabels.js';
import {
  RESTORE_TABLES,
  REVIEW_TOKEN,
  differenceCounts,
  invalidRestorePreviews,
  restoreChange,
  restoreComparison,
  restorePreview,
  restoreTarget,
  tableCount,
} from './quickRestoreFixtures.js';
import {
  PREVIEW_URL,
  REAL_TRANSITION,
  ROW,
  body,
  bodyButton,
  bodyText,
  clickBody,
  closeControls,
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

const RETIRE_URL = '/api/admin/projects/11/quick-history/proposal-retirement';
const MALFORMED = '恢复预览结果与所选记录或预期格式不符，未显示；请重新预览。';
const MALFORMED_RETIREMENT =
  '作废已返回，但结果格式不正确，未确认作废数量；页面不会自动重试，可再次执行以查看剩余数量。';
const NOT_SENT = '项目 #11 的过期提案作废请求未发送：确认期间本页已切换或关闭';
const PROPOSALS_TEXT = '待失效的 Agent 共享定义变更提案超过 5000 条，不能预览恢复';
const LATE_UNCONFIRMED =
  '项目 #11 的过期提案作废结果未确认；结果返回前本页已切换或关闭，可回到该项目再次执行以查看剩余数量';

describe('恢复预览对话框（预览与过期提案作废）', () => {
  it('点击后立即打开对话框并显示生成中；只向所选记录发送一次空请求体', async () => {
    const delayed = deferred();
    const { wrapper, post } = setup();
    post.mockReturnValueOnce(delayed.promise);
    await open(wrapper);
    expect(dialogOpen(wrapper)).toBe(true);
    expect(bodyText()).toContain('预览恢复：快速记录 #9');
    expect(bodyText()).toContain('正在生成恢复预览');
    expect(bodyText()).toContain('预览不会修改项目设计；只有在二次确认后才会执行恢复。');
    expect(bodyText()).not.toContain('不执行恢复');
    expect(bodyButton('重新预览')).toBeUndefined();
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith(PREVIEW_URL, {});
    delayed.resolve(restorePreview());
    await flushPromises();
    expect(bodyText()).not.toContain('正在生成恢复预览');
    expect(shownPreview()).toBe(true);
  });

  it('预览成功后写明恢复目标、有效期、恢复范围、逐类计数与图例、改号原编号、不会恢复的内容与同名提示', async () => {
    const { wrapper } = setup();
    await open(wrapper);
    const text = bodyText();
    expect(text).toContain('定时快照 #9，创建于 2026-12-01T08:00:00.000000Z（UTC）');
    expect(text).toContain('采集时设计版本 r40 · eeeeeeee…，设计校验值 a1a1a1a1a1a1');
    expect(text).toContain('这次审阅约 10 分钟内有效（至 2026-12-01T08:10:00.000000Z，UTC，以服务器为准）');
    expect(text).toContain(
      '恢复会把项目基本信息（如名称、试验名称、方案编号、CRF 版本）和下列设计数据改为快照中的内容',
    );
    expect(text).toContain(`恢复后的设计校验值：${'b2'.repeat(32)}`);
    const table = body().find('[data-test="restore-counts"]');
    expect(table.findAll('thead th').map((cell) => cell.text())).toEqual([
      '数据类别',
      '保留（编号不变）',
      '按快照新建',
      '删除',
      '改号重建',
    ]);
    const rows = table.findAll('tbody tr').map((row) => row.findAll('th, td').map((cell) => cell.text()));
    expect(rows.map(([label]) => label)).toEqual([
      '单位',
      '字典',
      '字典选项',
      '字段库定义',
      '表单',
      '表单字段',
      '旧版字段',
      '访视',
      '访视-表单关联',
    ]);
    expect(rows[0]).toEqual(['单位', '1', '0', '0', '0']);
    expect(rows[5]).toEqual(['表单字段', '1', '1', '1', '1']);
    // 与服务器的保留规则一致：子表还须属于同一上级，访视-表单关联还须指向同一表单。
    expect(text).toContain(
      '保留（编号不变）：编号相同（子表还须属于同一上级；访视-表单关联还须指向同一表单）的记录保留编号，内容改为快照中的值。',
    );
    expect(text).toContain('改号重建：快照和当前都有这个编号，但不是同一条记录（例如所属上级不同）');
    expect(text).toContain('改号重建的原编号（共 1 条）');
    expect(text).toContain('表单字段：#31');
    for (const label of Object.values(RESTORE_EXCLUSION_LABELS)) expect(text).toContain(label);
    expect(body().find('[data-test="restore-advisory"]').text()).toContain(
      '恢复后的项目名称与另一个未回收的项目相同；恢复不会自动改名',
    );
    expect(text).toContain(
      '项目中目前没有待审批或已批准、尚未应用的 Agent 共享定义变更提案；按此审阅恢复不会使提案失效。',
    );
  });

  it('写明恢复会使多少条提案失效；没有改号重建或同名项目时写明对应情况', async () => {
    const { wrapper } = setup({
      respond: () =>
        restorePreview({
          retirement_count: 3,
          advisories: [],
          rebound: [],
          tables: RESTORE_TABLES.map((table) => tableCount(table)),
        }),
    });
    await open(wrapper);
    expect(bodyText()).toContain(
      '按此审阅恢复时，将使项目中全部 3 条待审批或已批准、尚未应用的 Agent 共享定义变更提案失效（含未过期的），它们在 Agent 授权中显示为已拒绝。',
    );
    expect(bodyText()).toContain('没有需要改号重建的记录。');
    expect(body().find('[data-test="restore-advisory"]').exists()).toBe(false);
  });

  it('差异明细方向为当前 → 恢复后，各组默认收起，共享明细的锚点只指向本对话框内', async () => {
    const shared = restoreChange({
      id: 'library:unit:5',
      entity: 'unit',
      key: 5,
      label: '毫克',
      oid: null,
      attribute_label: '单位名称',
      form_ids: [3, 4],
      section: 'library',
    });
    const comparison = restoreComparison({
      summary: differenceCounts({ total: 2, changed: 2, semantic: 2 }),
      overall_summary: differenceCounts({ total: 2, changed: 2, semantic: 2 }),
      changes: [shared, restoreChange()],
      forms: [
        { id: 3, name: '筛选表', code: 'SCR', change_ids: [shared.id, 'form:3:name'] },
        { id: 4, name: '随访表', code: null, change_ids: [shared.id] },
      ],
    });
    const { wrapper } = setup({ respond: () => restorePreview({ comparison }) });
    await open(wrapper);
    expect(bodyText()).toContain('方向为当前设计 → 恢复后设计：起点值是当前设计，终点值是恢复后设计');
    expect(bodyText()).toContain(
      '共 2 项差异：新增 0；移除 0；属性变化 2；移动 0；设计语义 2；版式 0；顺序 0；交付文件 0；身份待核对 0。',
    );
    expect(bodyText()).toContain('当前设计的 Logo 与附件不参与比较');
    const groups = body().findAll('details.comparison-group');
    expect(groups).toHaveLength(6);
    expect(groups.some((group) => group.element.open)).toBe(false);
    const detail = body().find('article.comparison-change');
    expect(detail.attributes('id')).toMatch(/^restore-preview-.+-change-library:unit:5$/);
    const references = body()
      .findAll('[data-test="comparison-reference"]')
      .map((link) => link.attributes('href'));
    expect(references).toEqual([`#${detail.attributes('id')}`, `#${detail.attributes('id')}`]);
  });

  it('审阅凭据不显示，也不进入组件状态或浏览器存储（只留在闭包中，供二次确认时发送）', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    const { wrapper } = setup();
    await open(wrapper);
    expect(shownPreview()).toBe(true);
    expect(document.body.innerHTML).not.toContain(REVIEW_TOKEN);
    expect(reaches(wrapper.vm.$.setupState, REVIEW_TOKEN)).toBe(false);
    expect(JSON.stringify(setItem.mock.calls)).not.toContain(REVIEW_TOKEN);
  });

  it.each(invalidRestorePreviews())('预览结果格式不符（%s）时整份不显示，可重新预览', async (_name, value) => {
    const { wrapper, post } = setup({ respond: () => value });
    await open(wrapper);
    expect(body().find('[data-test="restore-refusal"]').text()).toContain(MALFORMED);
    expect(shownPreview()).toBe(false);
    expect(bodyButton('重新预览')).toBeTruthy();
    expect(post).toHaveBeenCalledTimes(1);
  });

  it('页面停用时不打开对话框，也不发送预览请求', async () => {
    const { wrapper, post } = setup({ props: { active: false } });
    await open(wrapper);
    expect(post).not.toHaveBeenCalled();
    expect(dialogOpen(wrapper)).toBe(false);
  });

  it('关闭后再次打开从空白开始，不显示上一次的预览', async () => {
    const { wrapper, post } = setup();
    await open(wrapper);
    expect(shownPreview()).toBe(true);
    await clickBody('关闭');
    expect(dialogOpen(wrapper)).toBe(false);
    const delayed = deferred();
    post.mockReturnValueOnce(delayed.promise);
    await open(wrapper);
    expect(shownPreview()).toBe(false);
    expect(bodyText()).toContain('正在生成恢复预览');
  });

  it('新的预览取代在途预览：先返回的旧结果不显示', async () => {
    const first = deferred();
    const second = deferred();
    const other = { ...ROW, id: 'c'.repeat(32), capture_seq: 8 };
    const { wrapper, post } = setup();
    post.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    await open(wrapper);
    await open(wrapper, other);
    first.resolve(restorePreview());
    await flushPromises();
    expect(shownPreview()).toBe(false);
    expect(bodyText()).toContain('预览恢复：快速记录 #8');
    // 旧请求结束不能改动新请求的状态：新的预览仍在生成中，不提供「重新预览」。
    expect(bodyText()).toContain('正在生成恢复预览…');
    expect(bodyButton('重新预览')).toBeUndefined();
    second.resolve(restorePreview({ target: restoreTarget({ id: other.id, capture_seq: 8 }) }));
    await flushPromises();
    expect(bodyText()).toContain('定时快照 #8');
  });

  it.each(departures)('预览在途时%s：迟到的预览静默丢弃', async (_name, depart) => {
    const delayed = deferred();
    const { wrapper, post } = setup();
    post.mockReturnValueOnce(delayed.promise);
    await open(wrapper);
    await depart(wrapper);
    delayed.resolve(restorePreview());
    await flushPromises();
    if (wrapper.exists()) expect(dialogOpen(wrapper)).toBe(false);
    expect(shownPreview()).toBe(false);
    expect(post).toHaveBeenCalledTimes(1);
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(ElMessage.warning).not.toHaveBeenCalled();
  });

  it('页面停用后迟到的拒绝也静默丢弃，不通知宿主', async () => {
    const delayed = deferred();
    const { wrapper, post } = setup();
    post.mockReturnValueOnce(delayed.promise);
    await open(wrapper);
    await wrapper.setProps({ active: false });
    delayed.reject(failure(403));
    await flushPromises();
    expect(wrapper.emitted('access-lost')).toBeUndefined();
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  const lateClosedPreviews = closeControls.flatMap(([name, closeBy]) => [
    [name, '预览结果', closeBy, (pending) => pending.resolve(restorePreview())],
    [
      name,
      '「记录不存在」',
      closeBy,
      (pending) => pending.reject(failure(404, 'QUICK_SNAPSHOT_NOT_FOUND', '快速记录不存在')),
    ],
  ]);
  it.each(lateClosedPreviews)(
    '预览在途时按%s：对话框立即关闭，关闭动画期间返回的%s静默丢弃，不通知宿主',
    async (_name, _outcome, closeBy, settle) => {
      const delayed = deferred();
      const { wrapper, post } = setup({ global: REAL_TRANSITION });
      post.mockReturnValueOnce(delayed.promise);
      await open(wrapper);
      await closeBy();
      expect(dialogOpen(wrapper)).toBe(false);
      settle(delayed);
      await flushPromises();
      expect(dialogOpen(wrapper)).toBe(false);
      expect(shownPreview()).toBe(false);
      expect(bodyText()).not.toContain('快速记录不存在');
      expect(wrapper.emitted('target-missing')).toBeUndefined();
      expect(post).toHaveBeenCalledTimes(1);
    },
  );

  // 右上角关闭与 Esc 经 before-close 直接移除对话框（与「关闭」按钮相同）：卸载时 Element Plus 归还焦点并解除滚动锁定。
  // 锁定类名挂在共享的 body 上，Element Plus 在卸载约 200 ms 后才移除：先等此前用例的对话框解除完毕，避免互相干扰。
  it.each(closeControls)('按%s关闭后：焦点回到打开前的元素，页面滚动锁定随对话框移除而解除', async (_name, closeBy) => {
    const locked = 'el-popup-parent--hidden';
    const afterUnlockDelay = () => new Promise((resolve) => setTimeout(resolve, 250));
    await afterUnlockDelay();
    document.body.classList.remove(locked);
    const trigger = document.createElement('button');
    document.body.append(trigger);
    onTestFinished(() => trigger.remove());
    trigger.focus();
    const { wrapper } = setup({ global: REAL_TRANSITION });
    await open(wrapper);
    expect(document.body.classList.contains(locked)).toBe(true);
    expect(document.activeElement).not.toBe(trigger);
    await closeBy();
    expect(dialogOpen(wrapper)).toBe(false);
    expect(document.activeElement).toBe(trigger);
    await afterUnlockDelay();
    expect(document.body.classList.contains(locked)).toBe(false);
  });
});

describe('恢复预览被拒绝时的说明与下一步', () => {
  const rejected = (error) => () => {
    throw error;
  };

  // 直接拒绝路径：403，以及未伴随会话失效事件的 401（请求发出后同一标签页已续期令牌，useApi 不再发出事件）；
  // 发送时的令牌仍是当前令牌的 401 见下一条用例。
  it.each([401, 403])('预览被 %s 拒绝：关闭对话框、提示并通知宿主', async (status) => {
    const { wrapper } = setup({ respond: rejected(failure(status)) });
    await open(wrapper);
    expect(dialogOpen(wrapper)).toBe(false);
    expect(ElMessage.error).toHaveBeenCalledWith(`恢复预览被拒绝：服务器拒绝（${status}）`);
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
  });

  it('预览遇到登录过期（401 先发出会话失效事件）：对话框随会话清空，不提示也不通知宿主', async () => {
    const { wrapper } = setup({ respond: expireSession });
    await open(wrapper);
    expect(dialogOpen(wrapper)).toBe(false);
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(ElMessage.warning).not.toHaveBeenCalled();
    expect(wrapper.emitted('access-lost')).toBeUndefined();
  });

  it('待失效提案超过 5000 条：显示服务器说明与原因，并提供作废步骤，但不自动作废', async () => {
    const { wrapper, post } = setup({
      respond: rejected(failure(413, 'RESTORE_PROPOSAL_LIMIT_EXCEEDED', PROPOSALS_TEXT)),
    });
    await open(wrapper);
    expect(body().find('[data-test="restore-refusal"]').text()).toContain(
      `${PROPOSALS_TEXT}。恢复会使项目中全部待审批或已批准、尚未应用的 Agent 共享定义变更提案失效，包括尚未过期的`,
    );
    expect(bodyText()).toContain('只在你确认后执行一次，不会自动执行或重试');
    expect(bodyButton('作废过期提案…')).toBeTruthy();
    expect(bodyButton('重新预览')).toBeTruthy();
    expect(post).toHaveBeenCalledTimes(1);
  });

  it('预览结果超出上限：写明不会截断、没有强制恢复的途径，也不提供重新预览', async () => {
    const { wrapper } = setup({ respond: rejected(failure(413, 'COMPARISON_LIMIT_EXCEEDED')) });
    await open(wrapper);
    expect(bodyText()).toContain('差异与改号条目合计超过 20,000 项，或数据超过 8 MiB');
    expect(bodyText()).toContain('结果不会截断显示，也没有强制恢复的途径');
    expect(bodyButton('重新预览')).toBeUndefined();
  });

  it('记录已不存在：写明可能已被清理，通知宿主重新读取当前页，不提供重新预览', async () => {
    const { wrapper } = setup({
      respond: rejected(failure(404, 'QUICK_SNAPSHOT_NOT_FOUND', '快速快照不存在或不属于本项目')),
    });
    await open(wrapper);
    expect(bodyText()).toContain(
      '快速快照不存在或不属于本项目。这条记录可能已被自动清理或删除；页面会重新读取当前页列表。',
    );
    expect(wrapper.emitted('target-missing')).toHaveLength(1);
    expect(bodyButton('重新预览')).toBeUndefined();
  });

  it('项目不存在或已进入回收站：写明不能预览，不通知宿主重新读取', async () => {
    const { wrapper } = setup({ respond: rejected(failure(404, undefined, '项目不存在或已回收')) });
    await open(wrapper);
    expect(bodyText()).toContain('项目不存在或已进入回收站，不能预览恢复。');
    expect(wrapper.emitted('target-missing')).toBeUndefined();
    expect(bodyButton('重新预览')).toBeUndefined();
  });

  it.each([
    [413, 'SNAPSHOT_LIMIT_EXCEEDED'],
    [422, 'RESTORE_PLAN_INVALID'],
    [422, 'SNAPSHOT_INVALID'],
    [409, 'SNAPSHOT_SCHEMA_UNSUPPORTED'],
    [500, 'RESTORE_SCHEMA_UNSUPPORTED'],
    [500, 'BASELINE_INTEGRITY_FAILED'],
  ])('目前不能恢复（%s %s）：写明不是暂时繁忙且没有强制恢复的途径', async (status, code) => {
    const { wrapper } = setup({ respond: rejected(failure(status, code, '恢复后的设计不满足当前约束')) });
    await open(wrapper);
    expect(bodyText()).toContain(
      '恢复后的设计不满足当前约束。原因不是暂时繁忙，页面不会自动重试，也没有强制恢复的途径。',
    );
    expect(bodyButton('重新预览')).toBeUndefined();
  });

  it.each(['RESTORE_REVIEW_STALE', 'BASELINE_BUSY', 'RESTORE_REVIEW_LIMIT_EXCEEDED'])(
    '暂时不能预览（%s）：不自动重试，管理员点击「重新预览」才再次请求',
    async (code) => {
      const { wrapper, post } = setup();
      post.mockRejectedValueOnce(failure(409, code, '项目正在写入，请稍后重新预览恢复'));
      await open(wrapper);
      expect(bodyText()).toContain('项目正在写入，请稍后重新预览恢复。页面不会自动重试。');
      expect(post).toHaveBeenCalledTimes(1);
      await clickBody('重新预览');
      expect(post).toHaveBeenCalledTimes(2);
      expect(post).toHaveBeenLastCalledWith(PREVIEW_URL, {});
      expect(shownPreview()).toBe(true);
    },
  );

  it.each([
    [
      '审阅结果未确认',
      failure(500, 'RESTORE_REVIEW_FAILED', '恢复审阅结果未确认，未返回审阅凭据；请重新预览，不要自动重试'),
      '恢复审阅结果未确认，未返回审阅凭据；请重新预览，不要自动重试。',
    ],
    [
      '服务器内部错误',
      failure(500, undefined, '请求失败'),
      '恢复预览未完成，未取得审阅凭据：请求失败。页面不会自动重试，请重新预览。',
    ],
    [
      '连接中断',
      new TypeError('Failed to fetch'),
      '恢复预览未完成，未取得审阅凭据：连接中断或无法读取服务器响应。页面不会自动重试，请重新预览。',
    ],
  ])('预览未取得审阅凭据（%s）：写明结果，只在点击后重新预览', async (_name, error, message) => {
    const { wrapper, post } = setup();
    post.mockRejectedValueOnce(error);
    await open(wrapper);
    expect(bodyText()).toContain(message);
    expect(bodyText()).not.toContain('Failed to fetch');
    expect(bodyButton('重新预览')).toBeTruthy();
    expect(post).toHaveBeenCalledTimes(1);
  });
});

describe('过期提案作废（只在预览被待失效提案上限阻止时出现）', () => {
  // 预览总是被提案上限阻止；作废请求的结果由 retire 决定（可抛出失败）。
  function setupBlocked(retire = () => ({ retired: 5000, remaining: 5001, proposal_count: 5001 }), { global } = {}) {
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const result = setup({
      global,
      respond: (url) => {
        if (url === RETIRE_URL) return retire();
        throw failure(413, 'RESTORE_PROPOSAL_LIMIT_EXCEEDED', PROPOSALS_TEXT);
      },
    });
    return { ...result, confirm };
  }

  it('作废前须确认，确认框写明范围、终态与审计；取消不发送请求', async () => {
    const { wrapper, post, confirm } = setupBlocked();
    confirm.mockRejectedValueOnce('cancel');
    await open(wrapper);
    await clickBody('作废过期提案…');
    expect(confirm).toHaveBeenCalledWith(
      expect.stringContaining('过期超过 2 小时、仍为待审批或已批准且尚未应用的 Agent 共享定义变更提案标记为已拒绝'),
      '作废过期提案',
      expect.objectContaining({ type: 'warning', confirmButtonText: '作废过期提案', cancelButtonText: '暂不作废' }),
    );
    const [message] = confirm.mock.calls[0];
    expect(message).toContain('拒绝是终态：之后不能再审批或应用，每条都会记入 Agent 审计');
    expect(message).toContain('未过期或过期不足 2 小时的提案不受影响');
    expect(message).toContain('每次最多处理 5000 条');
    expect(post).toHaveBeenCalledTimes(1);
    expect(bodyButton('作废过期提案…')).toBeTruthy();
    // 取消后按钮立即恢复可用（不残留加载状态），「重新预览」也重新出现。
    expect(bodyButton('作废过期提案…').attributes('disabled')).toBeUndefined();
    expect(bodyButton('作废过期提案…').classes()).not.toContain('is-loading');
    expect(bodyButton('重新预览')).toBeTruthy();
  });

  it('确认后只发送一次空请求体；仍超过 5000 条时写明数量，可再次作废但不自动执行', async () => {
    const { wrapper, post, confirm } = setupBlocked();
    await open(wrapper);
    await clickBody('作废过期提案…');
    expect(post.mock.calls).toEqual([
      [PREVIEW_URL, {}],
      [RETIRE_URL, {}],
    ]);
    const text = body().find('[data-test="restore-retirement"]').text();
    expect(text).toContain('本次作废 5000 条。');
    expect(text).toContain(
      '过期超过 2 小时、仍待作废的提案：超过 5000 条；项目中待失效的提案（含未过期的）：超过 5000 条。',
    );
    expect(text).toContain('可以再次作废（每次最多 5000 条），不会自动执行。');
    await flushPromises();
    expect(post).toHaveBeenCalledTimes(2);
    await clickBody('再次作废过期提案…');
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(post).toHaveBeenCalledTimes(3);
    expect(post).toHaveBeenLastCalledWith(RETIRE_URL, {});
  });

  it('作废按钮在重新渲染前连续点击两次：只弹一次确认、只发送一次作废', async () => {
    const { wrapper, post, confirm } = setupBlocked();
    await open(wrapper);
    const button = bodyButton('作废过期提案…');
    button.element.click();
    button.element.click();
    await flushPromises();
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(post.mock.calls.filter(([url]) => url === RETIRE_URL)).toEqual([[RETIRE_URL, {}]]);
  });

  it('作废被拒绝后再次作废成功：先前的失败说明不再显示', async () => {
    let attempts = 0;
    const { wrapper } = setupBlocked(() => {
      attempts += 1;
      if (attempts === 1) throw failure(409, 'BASELINE_BUSY', '项目正在写入，请稍后重新作废过期提案');
      return { retired: 12, remaining: 3, proposal_count: 4990 };
    });
    await open(wrapper);
    await clickBody('作废过期提案…');
    expect(bodyText()).toContain('项目正在写入，请稍后重新作废过期提案。未作废任何提案；页面不会自动重试。');
    await clickBody('作废过期提案…');
    expect(bodyText()).not.toContain('未作废任何提案');
    expect(bodyText()).toContain('本次作废 12 条。');
  });

  it.each([
    [
      '失败',
      () => {
        throw failure(502, undefined, '请求失败');
      },
      '作废结果未确认（请求失败）；页面不会自动重试，可再次执行以查看剩余数量。',
    ],
    ['结果格式不符', () => ({ retired: 'x' }), MALFORMED_RETIREMENT],
  ])('再次作废%s：上一次的数量不再显示，只说明这一次的结局', async (_name, second, message) => {
    let attempts = 0;
    const { wrapper } = setupBlocked(() => {
      attempts += 1;
      return attempts === 1 ? { retired: 5000, remaining: 5001, proposal_count: 5001 } : second();
    });
    await open(wrapper);
    await clickBody('作废过期提案…');
    expect(bodyText()).toContain('本次作废 5000 条。');
    await clickBody('再次作废过期提案…');
    const text = body().find('[data-test="restore-retirement"]').text();
    expect(text).toContain(message);
    expect(text).not.toContain('本次作废');
    expect(text).not.toContain('仍待作废的提案');
    expect(bodyButton('作废过期提案…')).toBeTruthy();
  });

  it('再次作废时取消确认：不发送请求，上一次的数量与下一步仍然显示', async () => {
    const { wrapper, post, confirm } = setupBlocked();
    await open(wrapper);
    await clickBody('作废过期提案…');
    confirm.mockRejectedValueOnce('cancel');
    await clickBody('再次作废过期提案…');
    expect(post).toHaveBeenCalledTimes(2);
    const text = body().find('[data-test="restore-retirement"]').text();
    expect(text).toContain('本次作废 5000 条。');
    expect(text).toContain('可以再次作废（每次最多 5000 条），不会自动执行。');
    expect(bodyButton('再次作废过期提案…')).toBeTruthy();
  });

  it('其余提案尚未过期：写明恢复仍被阻止，不再提供作废，仍可重新预览', async () => {
    const { wrapper } = setupBlocked(() => ({ retired: 0, remaining: 0, proposal_count: 5001 }));
    await open(wrapper);
    await clickBody('作废过期提案…');
    expect(bodyText()).toContain('恢复仍被阻止：其余提案尚未过期或过期不足 2 小时，本页不能作废');
    expect(bodyButton('作废过期提案…')).toBeUndefined();
    expect(bodyButton('再次作废过期提案…')).toBeUndefined();
    expect(bodyButton('重新预览')).toBeTruthy();
  });

  it('待失效提案已不超过 5000 条：提示可以重新预览，管理员点击后才预览', async () => {
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    let blocked = true;
    const { wrapper, post } = setup({
      respond: (url) => {
        if (url === RETIRE_URL) return { retired: 12, remaining: 3, proposal_count: 4990 };
        if (blocked) throw failure(413, 'RESTORE_PROPOSAL_LIMIT_EXCEEDED', PROPOSALS_TEXT);
        return restorePreview({ retirement_count: 4990 });
      },
    });
    await open(wrapper);
    await clickBody('作废过期提案…');
    expect(bodyText()).toContain('待失效的提案已不超过 5000 条，可以重新预览恢复。');
    expect(bodyButton('再次作废过期提案…')).toBeUndefined();
    expect(post).toHaveBeenCalledTimes(2);
    blocked = false;
    await clickBody('重新预览');
    expect(post).toHaveBeenCalledTimes(3);
    expect(post).toHaveBeenLastCalledWith(PREVIEW_URL, {});
    expect(shownPreview()).toBe(true);
    expect(body().find('[data-test="restore-retirement"]').exists()).toBe(false);
  });

  it.each([
    [
      '项目正在写入',
      () => failure(409, 'BASELINE_BUSY', '项目正在写入，请稍后重新作废过期提案'),
      '项目正在写入，请稍后重新作废过期提案。未作废任何提案；页面不会自动重试。',
    ],
    ['项目不存在', () => failure(404, undefined, '项目不存在或已回收'), '项目不存在或已进入回收站，未作废提案。'],
    [
      '结果未确认',
      () => failure(500, 'PROPOSAL_RETIREMENT_FAILED', '过期提案作废未完成或结果未确认，请重新执行以查看剩余数量'),
      '过期提案作废未完成或结果未确认，请重新执行以查看剩余数量。页面不会自动重试。',
    ],
    [
      '请求被拒绝',
      () => failure(422, undefined, '过期提案作废请求格式不正确，请提交空请求体'),
      '作废请求被拒绝，未作废提案：过期提案作废请求格式不正确，请提交空请求体。',
    ],
    [
      '网关错误',
      () => failure(502, undefined, '请求失败'),
      '作废结果未确认（请求失败）；页面不会自动重试，可再次执行以查看剩余数量。',
    ],
    [
      '连接中断',
      () => new TypeError('Failed to fetch'),
      '作废结果未确认（连接中断或无法读取服务器响应）；页面不会自动重试，可再次执行以查看剩余数量。',
    ],
  ])('作废失败（%s）：写明是否已写入，不自动重试，可再次执行', async (_name, error, message) => {
    const { wrapper, post } = setupBlocked(() => {
      throw error();
    });
    await open(wrapper);
    await clickBody('作废过期提案…');
    expect(body().find('[data-test="restore-retirement"]').text()).toContain(message);
    expect(post).toHaveBeenCalledTimes(2);
    expect(bodyButton('作废过期提案…')).toBeTruthy();
  });

  it.each([
    ['超出范围', { retired: 5001, remaining: 0, proposal_count: 0 }],
    ['剩余多于待失效', { retired: 1, remaining: 3, proposal_count: 2 }],
    ['空响应', null],
  ])('作废结果格式不符（%s）：不显示数量，写明结果未确认', async (_name, value) => {
    const { wrapper } = setupBlocked(() => value);
    await open(wrapper);
    await clickBody('作废过期提案…');
    const text = body().find('[data-test="restore-retirement"]').text();
    expect(text).toContain(MALFORMED_RETIREMENT);
    expect(text).not.toContain('本次作废');
    expect(bodyButton('作废过期提案…')).toBeTruthy();
  });

  it('作废被拒绝（403）：关闭对话框、提示并通知宿主', async () => {
    const { wrapper } = setupBlocked(() => {
      throw failure(403, undefined, '无权访问');
    });
    await open(wrapper);
    await clickBody('作废过期提案…');
    expect(dialogOpen(wrapper)).toBe(false);
    expect(ElMessage.error).toHaveBeenCalledWith('过期提案作废被拒绝：无权访问');
    expect(wrapper.emitted('access-lost')).toHaveLength(1);
  });

  it('作废遇到登录过期（401 先发出会话失效事件）：对话框随会话清空，一条提示写明请求被拒绝、未作废', async () => {
    const { wrapper } = setupBlocked(expireSession);
    await open(wrapper);
    await clickBody('作废过期提案…');
    expect(dialogOpen(wrapper)).toBe(false);
    expect(ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(ElMessage.warning).toHaveBeenCalledWith(
      '项目 #11 的过期提案作废请求被拒绝，未作废提案；结果返回前本页已切换或关闭',
    );
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(wrapper.emitted('access-lost')).toBeUndefined();
  });

  it.each(departures)('确认期间%s：作废请求不发送，并提示', async (_name, depart) => {
    const decision = deferred();
    const { wrapper, post, confirm } = setupBlocked();
    confirm.mockReturnValueOnce(decision.promise);
    await open(wrapper);
    await clickBody('作废过期提案…');
    await depart(wrapper);
    decision.resolve('confirm');
    await flushPromises();
    expect(post).toHaveBeenCalledTimes(1);
    expect(ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(ElMessage.warning).toHaveBeenCalledWith(NOT_SENT);
  });

  it('确认期间切换项目、随后取消确认：不发送请求，也不提示「未发送」', async () => {
    const decision = deferred();
    const { wrapper, post, confirm } = setupBlocked();
    confirm.mockReturnValueOnce(decision.promise);
    await open(wrapper);
    await clickBody('作废过期提案…');
    await wrapper.setProps({ projectId: 12 });
    decision.reject('cancel');
    await flushPromises();
    expect(post).toHaveBeenCalledTimes(1);
    expect(ElMessage.warning).not.toHaveBeenCalled();
    expect(dialogOpen(wrapper)).toBe(false);
  });

  it.each(departures)('作废请求在途时%s：结果不显示，用一条提示说明已完成', async (_name, depart) => {
    const delayed = deferred();
    const { wrapper, post } = setupBlocked();
    await open(wrapper);
    post.mockReturnValueOnce(delayed.promise);
    await clickBody('作废过期提案…');
    await depart(wrapper);
    delayed.resolve({ retired: 7, remaining: 0, proposal_count: 5001 });
    await flushPromises();
    expect(ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(ElMessage.warning).toHaveBeenCalledWith(
      '项目 #11 的过期提案作废已完成（本次作废 7 条）；结果返回前本页已切换或关闭',
    );
    expect(bodyText()).not.toContain('本次作废 7 条。');
  });

  it.each(closeControls)(
    '作废请求在途时按%s：对话框立即关闭，关闭动画期间返回的结果用一条提示说明',
    async (_name, closeBy) => {
      const delayed = deferred();
      const { wrapper, post } = setupBlocked(undefined, { global: REAL_TRANSITION });
      await open(wrapper);
      post.mockReturnValueOnce(delayed.promise);
      await clickBody('作废过期提案…');
      await closeBy();
      expect(dialogOpen(wrapper)).toBe(false);
      delayed.resolve({ retired: 7, remaining: 0, proposal_count: 5001 });
      await flushPromises();
      expect(ElMessage.warning).toHaveBeenCalledTimes(1);
      expect(ElMessage.warning).toHaveBeenCalledWith(
        '项目 #11 的过期提案作废已完成（本次作废 7 条）；结果返回前本页已切换或关闭',
      );
      expect(bodyText()).not.toContain('本次作废 7 条。');
      expect(post).toHaveBeenCalledTimes(2);
    },
  );

  it.each([
    [
      '明确拒绝',
      (pending) => pending.reject(failure(409, 'BASELINE_BUSY')),
      '项目 #11 的过期提案作废请求被拒绝，未作废提案；结果返回前本页已切换或关闭',
    ],
    ['服务器错误', (pending) => pending.reject(failure(502)), LATE_UNCONFIRMED],
    ['连接中断', (pending) => pending.reject(new TypeError('Failed to fetch')), LATE_UNCONFIRMED],
    ['格式不符', (pending) => pending.resolve({ retired: 'x' }), LATE_UNCONFIRMED],
  ])('关闭后迟到的作废结果（%s）用一条提示说明结局', async (_name, settle, message) => {
    const delayed = deferred();
    const { wrapper, post } = setupBlocked();
    await open(wrapper);
    post.mockReturnValueOnce(delayed.promise);
    await clickBody('作废过期提案…');
    await clickBody('关闭');
    settle(delayed);
    await flushPromises();
    expect(ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(ElMessage.warning).toHaveBeenCalledWith(message);
    expect(wrapper.emitted('access-lost')).toBeUndefined();
  });
});
