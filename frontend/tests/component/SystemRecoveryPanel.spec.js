import { describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { ElMessageBox, ElSelect } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import SystemRecoveryPanel from '../../src/components/SystemRecoveryPanel.vue';
import { buttonByText, deferred, settle } from './appTestHarness.js';

const SET = 'a'.repeat(32);
const OTHER = 'b'.repeat(32);
const REVIEW = '1'.repeat(32);
const PROT = '2'.repeat(32);
const HASH = 'c'.repeat(64);
const VICTIM_TIME = '2026-12-10T03:00:00Z';
const PROT_TIME = '2026-12-15T04:00:00Z';
const BASE = '/api/admin/system-recovery';
const PASSWORD = ['synthetic', 'backup', 'pass'].join('-');

const capability = (extra = {}) => ({
  available: true,
  reason: null,
  retained_pairs: 1,
  retained_pairs_limit: 4,
  ...extra,
});
const request = (extra = {}) => ({
  request_id: '7'.repeat(32),
  target_kind: 'full_set',
  target_id: SET,
  actor_username: 'admin',
  phase: 'completed',
  outcome: 'completed',
  created_at: '2026-12-24T01:00:00Z',
  updated_at: '2026-12-24T01:05:00Z',
  ...extra,
});
const review = (target = SET, extra = {}) => ({
  review_id: REVIEW,
  token: 'synthetic-token',
  expires_at: new Date(Date.now() + 600000).toISOString(),
  expires_in_seconds: 600,
  target_kind: 'full_set',
  target_id: target,
  expected_manifest_sha256: HASH,
  compatibility_digest: 'd'.repeat(64),
  contract_digest: 'e'.repeat(64),
  login_username: 'backup-admin',
  impact: {
    project_count: 2,
    database_bytes: 4096,
    free_bytes: 8192,
    required_bytes: 6144,
    quick_history_paused: true,
    quick_restore_paused: false,
    recycle_cleanup_enabled: false,
    retained_pairs: 1,
    retained_pairs_limit: 4,
    replaced_protection: null,
  },
  ...extra,
});
const failure = (status, code, message = '合成失败') => Object.assign(new Error(message), { status, code });

const encode = (value) => Buffer.from(JSON.stringify(value)).toString('base64url');
const loginToken = (claims = {}, nonce = 0) => {
  const payload = {
    sub: '1',
    username: 'admin',
    ver: 1,
    recovery_generation: 'a'.repeat(64),
    exp: Math.floor(Date.now() / 1000) + 3600,
    ...claims,
    nonce,
  };
  return `${encode({ alg: 'HS256' })}.${encode(payload)}.sig`;
};
const useToken = (token) => {
  if (token === null) localStorage.removeItem('crf_token');
  else localStorage.setItem('crf_token', token);
  window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token', newValue: token }));
};
const renewToken = (claims = {}, nonce = 1) => useToken(loginToken(claims, nonce));

const setRow = (id, captured_at, usable = true) => ({ id, captured_at, usable, manifest_sha256: HASH });
const defaultSets = () => [
  setRow(SET, '2026-12-20T02:00:00Z'),
  setRow(OTHER, '2026-12-19T02:00:00Z'),
  setRow('f'.repeat(32), '2026-12-18T02:00:00Z', false),
];

function script({ state = capability(), requests = [], sets, post, del, lookup, protections = [] } = {}) {
  const live = { state, requests, sets, lookup, protections };
  vi.spyOn(api, 'get').mockImplementation(async (url) => {
    if (url === `${BASE}/capability`) return live.state;
    if (url === `${BASE}/requests`) return { items: live.requests, total: live.requests.length };
    if (url === `${BASE}/protections`) return { items: live.protections };
    const single = new RegExp(`^${BASE}/requests/([0-9a-f]{32})$`).exec(url);
    if (single) {
      if (live.lookup) return live.lookup(single[1]);
      const found = live.requests.find((item) => item.request_id === single[1]);
      if (found) return found;
      throw failure(404, 'SYSTEM_RECOVERY_NOT_FOUND', '恢复请求不存在');
    }
    if (url.includes('/system-backups/sets?')) {
      const items = live.sets ?? defaultSets();
      return { items, total: items.length };
    }
    throw new Error(`未脚本化 GET: ${url}`);
  });
  vi.spyOn(api, 'post').mockImplementation(async (url, body) => post(url.slice(BASE.length), body));
  vi.spyOn(api, 'del').mockImplementation(async (url) => del?.(url));
  return live;
}

async function open(options) {
  const live = script(options);
  const wrapper = mount(SystemRecoveryPanel, { attachTo: document.body });
  await buttonByText(wrapper, '展开系统回档').trigger('click');
  await settle();
  return { wrapper, live };
}

async function choose(wrapper, id = SET, kind = 'full_set') {
  await wrapper.findComponent(ElSelect).vm.$emit('update:modelValue', `${kind}:${id}`);
  await wrapper.find('input[aria-label="备份时期的管理员账号"]').setValue('backup-admin');
  await wrapper.find('input[aria-label="当时的密码"]').setValue(PASSWORD);
}

async function previewed(wrapper) {
  await choose(wrapper);
  await buttonByText(wrapper, '检查并预览影响').trigger('click');
  await settle();
}

async function confirmed(wrapper) {
  await wrapper.find('input[type="checkbox"]').setValue(true);
  await buttonByText(wrapper, '回档整个系统').trigger('click');
  await settle();
}

const confirms = () => api.post.mock.calls.filter(([url]) => url.endsWith('/confirm'));
const answer = (confirm) => (path, body) => (path === '/preview' ? review(body.target_id) : confirm(body));

describe('系统回档面板', () => {
  it('折叠时不读取；展开后只列出可用备份', async () => {
    script();
    const wrapper = mount(SystemRecoveryPanel);
    await settle();
    expect(api.get).not.toHaveBeenCalled();
    await buttonByText(wrapper, '展开系统回档').trigger('click');
    await settle();
    expect(wrapper.findAllComponents({ name: 'ElOption' })).toHaveLength(2);
  });

  it.each([
    ['restart_required', '请先重启应用'],
    ['retained_limit', '较早的回档前保护还没有删除完，暂时不能回档。请重启应用后再试；如仍出现，请联系系统管理员。'],
    ['config_changed', '存储路径或内置管理员配置已改动'],
    ['unknown_code', '回档功能当前不可用'],
  ])('不可用（%s）时说明原因且不显示表单', async (reason, message) => {
    const { wrapper } = await open({ state: capability({ available: false, reason, retained_pairs: null }) });
    expect(wrapper.text()).toContain(message);
    expect(wrapper.find('input[aria-label="当时的密码"]').exists()).toBe(false);
  });

  it('预览显示影响，密码只发送一次且不留在页面上', async () => {
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    expect(api.post.mock.calls).toEqual([
      [
        `${BASE}/preview`,
        {
          target_kind: 'full_set',
          target_id: SET,
          expected_manifest_sha256: HASH,
          admin_username: 'backup-admin',
          admin_password: PASSWORD,
        },
      ],
    ]);
    expect(wrapper.find('input[aria-label="当时的密码"]').element.value).toBe('');
    for (const part of ['2 个项目', '最多等 3 分钟', '重新登录', 'Agent 授权全部失效', '自动快照会暂停', '1 / 4']) {
      expect(wrapper.text()).toContain(part);
    }
    expect(buttonByText(wrapper, '回档整个系统').attributes('disabled')).toBeDefined();
  });

  it.each([
    [true, false],
    [false, true],
  ])('分别说明自动快照（%s）和单项目恢复（%s）是否暂停', async (capture, restore) => {
    const impact = { ...review().impact, quick_history_paused: capture, quick_restore_paused: restore };
    const { wrapper } = await open({ post: () => review(SET, { impact }) });
    await previewed(wrapper);
    expect(wrapper.text().includes('自动快照会暂停')).toBe(capture);
    expect(wrapper.text().includes('暂时不能恢复单个项目')).toBe(restore);
  });

  it('回档影响说明切换前中止时数据不变，但可能需要重启', async () => {
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    expect(wrapper.find('.system-recovery-preview ul').text()).toContain(
      '如果在切换前中止（如等待超时或后续检查失败），数据不变，但可能需要重启应用才能恢复服务。',
    );
  });

  it('回档影响说明已进行超过 1 分钟的请求会让回档直接中止且不影响服务', async () => {
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    expect(wrapper.find('.system-recovery-preview ul').text()).toContain(
      '如有请求已进行超过 1 分钟，回档会直接中止，不影响服务，请稍后再试。',
    );
  });

  it('回档影响说明自动快照按当前日期清理及保留例外', async () => {
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    expect(wrapper.find('.system-recovery-preview ul').text()).toContain(
      '如果设置了保留天数，回档后的自动快照按当前日期计算。下次清理可能删除过期快照，但会保留每个项目最新的一份和有效恢复预览正在使用的快照。',
    );
  });

  it('回档影响提醒已删除或降权的账号与旧密码会重新生效，需立即检查管理员和停用账号', async () => {
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    expect(wrapper.find('.system-recovery-preview ul').text()).toContain(
      '备份之后删除或降权的账号、以及改过的旧密码都会重新生效，回档后请立即检查管理员账号和已停用账号。',
    );
  });

  it.each([true, false])('回收站自动清理开启（%s）时提醒旧的回收站项目可能很快被删除', async (enabled) => {
    const impact = { ...review().impact, recycle_cleanup_enabled: enabled };
    const { wrapper } = await open({ post: () => review(SET, { impact }) });
    await previewed(wrapper);
    expect(wrapper.text().includes('回收站自动清理已开启')).toBe(enabled);
  });

  it('同一轮内 A→B→A 切换来源会丢弃旧预览，迟到的响应也不显示', async () => {
    const pending = deferred();
    const { wrapper } = await open({ post: () => pending.promise });
    await choose(wrapper);
    await buttonByText(wrapper, '检查并预览影响').trigger('click');
    const select = wrapper.findComponent(ElSelect);
    select.vm.$emit('update:modelValue', `full_set:${OTHER}`);
    select.vm.$emit('update:modelValue', `full_set:${SET}`);
    pending.resolve(review());
    await settle();
    expect(wrapper.text()).not.toContain('回档影响');
  });

  it('来源不符的预览不显示；过期后不能确认', async () => {
    let target = OTHER;
    const { wrapper } = await open({
      post: () => review(target, { expires_in_seconds: 60 }),
    });
    await previewed(wrapper);
    expect(wrapper.text()).toContain('预览格式不符');
    target = SET;
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    await previewed(wrapper);
    expect(wrapper.text()).toContain('回档影响');
    await vi.advanceTimersByTimeAsync(60000);
    await settle();
    expect(wrapper.text()).toContain('预览已过期');
    expect(wrapper.text()).not.toContain('回档影响');
  });

  it('连续点击只弹一次确认、只发送一次；受理不等于完成', async () => {
    const answered = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(answered.promise);
    const { wrapper } = await open({
      post: answer((body) => request({ request_id: body.request_id, phase: 'accepted', outcome: null })),
    });
    await previewed(wrapper);
    await wrapper.find('input[type="checkbox"]').setValue(true);
    const button = buttonByText(wrapper, '回档整个系统');
    button.element.click();
    button.element.click();
    answered.resolve('confirm');
    await settle();
    expect(ElMessageBox.confirm).toHaveBeenCalledTimes(1);
    expect(confirms()).toHaveLength(1);
    expect(confirms()[0][1]).toMatchObject({ review_id: REVIEW, token: 'synthetic-token', confirmed: true });
    expect(wrapper.text()).toContain('已受理，尚未完成');
  });

  it('取消二次确认不发送请求', async () => {
    vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel');
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    await confirmed(wrapper);
    expect(confirms()).toHaveLength(0);
    expect(buttonByText(wrapper, '回档整个系统').attributes('disabled')).toBeUndefined();
  });

  it.each([
    ['断网', () => Promise.reject(new TypeError('synthetic network'))],
    ['维护 503', () => Promise.reject(failure(503, 'recovery_in_progress'))],
    ['结果未知 500', () => Promise.reject(failure(500, 'SYSTEM_RECOVERY_OUTCOME_UNKNOWN'))],
    ['无代码 409', () => Promise.reject(failure(409))],
    ['格式不符', () => ({ ok: true })],
    ['编号不符', () => request({ phase: 'accepted' })],
  ])('%s：显示结果未确认，锁住新的回档且不重发，查询后更新', async (_name, reply) => {
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const { wrapper, live } = await open({ post: answer(reply) });
    await previewed(wrapper);
    await confirmed(wrapper);
    expect(wrapper.text()).toContain('结果未确认，请勿重复提交');
    await choose(wrapper);
    expect(buttonByText(wrapper, '检查并预览影响').attributes('disabled')).toBeDefined();
    live.requests = [request({ request_id: confirms()[0][1].request_id, phase: 'rolled_back' })];
    await buttonByText(wrapper, '刷新回档状态').trigger('click');
    await settle();
    expect(wrapper.find('.system-recovery-outcome').text()).toContain('已退回回档前的数据');
    expect(confirms()).toHaveLength(1);
  });

  it('带约定代码的拒绝说明没有开始，可以重新预览', async () => {
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const { wrapper } = await open({
      post: answer(() => Promise.reject(failure(409, 'SYSTEM_RECOVERY_REVIEW_EXPIRED', '恢复确认已过期'))),
    });
    await previewed(wrapper);
    await confirmed(wrapper);
    expect(wrapper.text()).toContain('回档没有开始：恢复确认已过期');
    expect(wrapper.find('.system-recovery-outcome').exists()).toBe(false);
  });

  it.each([
    ['completed', '回档已完成'],
    ['aborted_before_switch', '数据没有变化'],
    ['rolled_back', '已退回回档前的数据'],
  ])('重复确认得到已有结果（%s）时按实际结果显示', async (phase, message) => {
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const { wrapper } = await open({
      post: answer((body) => request({ request_id: body.request_id, phase, outcome: phase })),
    });
    await previewed(wrapper);
    await confirmed(wrapper);
    expect(wrapper.find('.system-recovery-outcome').text()).toContain(message);
  });

  it('备份与当前版本不兼容时说明原因，不能确认', async () => {
    const reply = () => Promise.reject(failure(409, 'SYSTEM_RECOVERY_UNSUPPORTED', '合成的不兼容说明'));
    const { wrapper } = await open({ post: reply });
    await previewed(wrapper);
    expect(wrapper.text()).toContain('预览失败：合成的不兼容说明');
    expect(wrapper.text()).not.toContain('回档整个系统');
  });

  it('发送后离开页面：请求编号保留，迟到结果只更新本次回档', async () => {
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const pending = deferred();
    const { wrapper } = await open({ post: answer(() => pending.promise) });
    await previewed(wrapper);
    await confirmed(wrapper);
    await wrapper.setProps({ active: false });
    expect(wrapper.text()).toContain('结果未确认');
    const requestId = confirms()[0][1].request_id;
    expect(wrapper.text()).toContain(requestId);
    pending.resolve(request({ request_id: requestId, phase: 'accepted' }));
    await settle();
    expect(wrapper.text()).toContain('已受理，尚未完成');
    expect(wrapper.text()).toContain('展开系统回档');
  });

  it('二次确认期间离开页面则不发送', async () => {
    const answered = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(answered.promise);
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    await confirmed(wrapper);
    await wrapper.setProps({ active: false });
    await wrapper.setProps({ active: true });
    answered.resolve('confirm');
    await settle();
    expect(confirms()).toHaveLength(0);
  });

  it('失去权限时清空内容并通知宿主', async () => {
    const { wrapper } = await open({ post: () => Promise.reject(failure(403, 'ADMIN_REQUIRED')) });
    await previewed(wrapper);
    await flushPromises();
    expect(wrapper.emitted()['access-lost']).toHaveLength(1);
    expect(wrapper.find('#system-recovery-body').exists()).toBe(false);
  });

  it('四种最终结果分别显示', async () => {
    const phases = ['completed', 'aborted_before_switch', 'rolled_back', 'blocked'];
    const { wrapper } = await open({
      requests: phases.map((phase, index) => request({ phase, request_id: String(index).repeat(32) })),
    });
    for (const label of ['回档已完成', '数据没有变化', '已退回回档前的数据', '在服务器上处理']) {
      expect(wrapper.text()).toContain(label);
    }
  });
  describe('同一登录身份续期与真正换会话', () => {
    it('同一身份换到新令牌：保留面板、预览、请求编号和正在提交的结果', async () => {
      useToken(loginToken());
      const pending = deferred();
      vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
      const { wrapper } = await open({ post: answer(() => pending.promise) });
      await previewed(wrapper);
      renewToken();
      await settle();
      expect(wrapper.text()).toContain('回档影响');
      await confirmed(wrapper);
      const requestId = confirms()[0][1].request_id;
      expect(wrapper.text()).toContain(requestId);
      expect(wrapper.text()).toContain('正在提交');
      renewToken({}, 2);
      await settle();
      expect(wrapper.text()).toContain(requestId);
      expect(wrapper.text()).toContain('正在提交');
      pending.resolve(request({ request_id: requestId, phase: 'accepted' }));
      await settle();
      expect(wrapper.text()).toContain('已受理，尚未完成');
    });

    it('结果未确认后同一身份续期：仍锁住新的回档', async () => {
      useToken(loginToken());
      vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
      const { wrapper } = await open({ post: answer(() => Promise.reject(new TypeError('synthetic network'))) });
      await previewed(wrapper);
      await confirmed(wrapper);
      expect(wrapper.text()).toContain('结果未确认');
      renewToken();
      await settle();
      expect(wrapper.text()).toContain('结果未确认');
      await choose(wrapper);
      expect(buttonByText(wrapper, '检查并预览影响').attributes('disabled')).toBeDefined();
    });

    it.each([
      ['删除令牌', null],
      ['临时换人', loginToken({ sub: '2', username: 'other' })],
    ])('排队的存储事件记录了%s，即使存储已经恢复也清空面板', async (_name, newValue) => {
      useToken(loginToken());
      const { wrapper } = await open({ post: answer() });
      await previewed(wrapper);
      window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token', newValue }));
      await settle();
      expect(wrapper.find('#system-recovery-body').exists()).toBe(false);
      expect(api.del).not.toHaveBeenCalled();
    });

    it('换人后尚未收到存储事件，点取消也不能用新身份删除旧预览', async () => {
      useToken(loginToken());
      const { wrapper } = await open({ post: answer() });
      await previewed(wrapper);
      localStorage.setItem('crf_token', loginToken({ sub: '2', username: 'other' }));
      await buttonByText(wrapper, '取消').trigger('click');
      expect(api.del).not.toHaveBeenCalled();
      expect(wrapper.find('#system-recovery-body').exists()).toBe(false);
    });

    const clears = [
      ['退出登录', () => useToken(null)],
      ['换成另一个账号', () => renewToken({ username: 'other', sub: '2' })],
      ['认证版本变化', () => renewToken({ ver: 2 })],
      ['恢复代际变化', () => renewToken({ recovery_generation: 'b'.repeat(64) })],
      ['令牌无法读取', () => useToken('not-a-jwt')],
    ];

    it.each(clears)('%s：清空打开的面板和预览', async (_name, change) => {
      useToken(loginToken());
      const { wrapper } = await open({ post: answer() });
      await previewed(wrapper);
      expect(wrapper.text()).toContain('回档影响');
      change();
      await settle();
      expect(wrapper.find('#system-recovery-body').exists()).toBe(false);
      expect(wrapper.find('.system-recovery-preview').exists()).toBe(false);
    });

    it.each(clears)('%s：清空已发送的结果', async (_name, change) => {
      useToken(loginToken());
      vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
      const { wrapper } = await open({ post: answer(() => Promise.reject(new TypeError('synthetic network'))) });
      await previewed(wrapper);
      await confirmed(wrapper);
      expect(wrapper.text()).toContain('结果未确认');
      change();
      await settle();
      expect(wrapper.find('.system-recovery-outcome').exists()).toBe(false);
      expect(wrapper.find('#system-recovery-body').exists()).toBe(false);
    });
  });

  describe('预览有效期只看服务器剩余秒数', () => {
    it.each([
      ['快 1 小时', 3600000],
      ['慢 1 小时', -3600000],
    ])('电脑时钟%s不影响预览过期', async (_name, offset) => {
      const base = Date.now();
      const expiresAt = new Date(base + 600000).toISOString();
      vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] });
      vi.setSystemTime(base + offset);
      const { wrapper } = await open({ post: () => review(SET, { expires_at: expiresAt, expires_in_seconds: 60 }) });
      await previewed(wrapper);
      expect(wrapper.text()).toContain('回档影响');
      await vi.advanceTimersByTimeAsync(60000);
      await settle();
      expect(wrapper.text()).toContain('预览已过期');
      expect(wrapper.text()).not.toContain('回档影响');
    });

    it.each([
      ['缺少', undefined],
      ['负数', -1],
      ['小数', 1.5],
      ['字符串', '60'],
    ])('expires_in_seconds %s 的预览按格式不符拒绝', async (_name, value) => {
      const { wrapper } = await open({
        post: () => {
          const result = review();
          if (value === undefined) delete result.expires_in_seconds;
          else result.expires_in_seconds = value;
          return result;
        },
      });
      await previewed(wrapper);
      expect(wrapper.text()).toContain('预览格式不符');
      expect(wrapper.text()).not.toContain('回档影响');
    });
  });

  it('二次确认不默认聚焦确认按钮', async () => {
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    await confirmed(wrapper);
    expect(confirm.mock.calls[0][2]).toMatchObject({ autofocus: false });
  });

  it('真实二次确认框焦点落在对话框上，Esc 可取消且不发送', async () => {
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    await wrapper.find('input[type="checkbox"]').setValue(true);
    await buttonByText(wrapper, '回档整个系统').trigger('click');
    await settle();
    const box = document.body.querySelector('.el-message-box');
    expect(box).toBeTruthy();
    expect(document.activeElement).toBe(box);
    const labels = [...box.querySelectorAll('button')].map((node) => node.textContent.trim());
    expect(labels).toContain('开始回档');
    expect(labels).toContain('取消');
    box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true }));
    await settle();
    expect(confirms()).toHaveLength(0);
  });

  it('真实确认框打开时按住或重复按回车不会误触，聚焦确认按钮后连按只发送一次', async () => {
    const { wrapper } = await open({ post: answer(({ request_id }) => request({ request_id })) });
    await previewed(wrapper);
    await confirmed(wrapper);
    const box = document.body.querySelector('.el-message-box');
    expect(box).toBeTruthy();
    expect(document.activeElement).toBe(box);
    const enter = (repeat) => {
      const options = { key: 'Enter', code: 'Enter', repeat, bubbles: true, cancelable: true };
      document.activeElement.dispatchEvent(new KeyboardEvent('keydown', options));
    };
    enter(true);
    enter(false);
    enter(true);
    await settle();
    expect(confirms()).toHaveLength(0);
    const start = [...box.querySelectorAll('button')].find((node) => node.textContent.trim() === '开始回档');
    start.focus();
    expect(document.activeElement).toBe(start);
    enter(false);
    enter(true);
    enter(false);
    await settle();
    expect(confirms()).toHaveLength(1);
    expect(wrapper.text()).toContain('回档已完成');
  });

  it('预览说明所需空间、可用空间和保护保留规则，已满时说明将自动删除的保护', async () => {
    const impact = {
      ...review().impact,
      retained_pairs: 4,
      replaced_protection: { created_at: VICTIM_TIME },
    };
    const { wrapper } = await open({ post: () => review(SET, { impact }) });
    await previewed(wrapper);
    const text = wrapper.text();
    expect(text).toContain('可用 8.0 KB');
    expect(text).toContain('需要至少有 6.0 KB 可用');
    expect(text).toContain(
      '最多保留 4 份回档前保护（现在 4 份）。回档完成，或失败并退回后，都会新增一份；切换前中止不会新增，也不会删除较早的保护。',
    );
    expect(text).toContain(
      '保护已满：这次回档完成，或失败并退回后，会自动删除 2026-12-10T03:00:00Z（UTC）的回档前保护，删除后不能再回到那个状态。',
    );
    expect(text).toContain('较早的保护在回档结束后才删除，不会提前腾出空间；空间不足时会拒绝回档。');
    expect(text).not.toContain('最后一个保护名额');
    expect(text).not.toContain('目前还不能在应用里释放保护名额');
    expect(text).not.toContain('您这次选择的保护不会被删除');
  });

  it('未满时不说明将删除保护', async () => {
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    const text = wrapper.text();
    expect(text).toContain(
      '最多保留 4 份回档前保护（现在 1 份）。回档完成，或失败并退回后，都会新增一份；切换前中止不会新增，也不会删除较早的保护。',
    );
    expect(text).not.toContain('保护已满：');
    expect(text).not.toContain('会自动删除');
    expect(text).not.toContain('较早的保护在回档结束后才删除');
    expect(text).not.toContain('这是最后一个保护名额');
  });

  it('保留已满（4 / 4）但没有 retained_limit 原因时仍可预览和回档，并提示已满', async () => {
    const impact = {
      ...review().impact,
      retained_pairs: 4,
      replaced_protection: { created_at: VICTIM_TIME },
    };
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const { wrapper } = await open({
      state: capability({ available: true, reason: null, retained_pairs: 4, retained_pairs_limit: 4 }),
      post: (path, body) =>
        path === '/preview' ? review(SET, { impact }) : request({ request_id: body.request_id, phase: 'accepted' }),
    });
    await choose(wrapper);
    const previewButton = buttonByText(wrapper, '检查并预览影响');
    expect(previewButton.attributes('disabled')).toBeUndefined();
    await previewButton.trigger('click');
    await settle();
    expect(wrapper.text()).toContain('已保留的回档前保护：4 / 4（已满，下次回档会自动删除较早的一份）');
    expect(wrapper.text()).toContain(
      '保护已满：这次回档完成，或失败并退回后，会自动删除 2026-12-10T03:00:00Z（UTC）的回档前保护，删除后不能再回到那个状态。',
    );
    await wrapper.find('input[type="checkbox"]').setValue(true);
    expect(buttonByText(wrapper, '回档整个系统').attributes('disabled')).toBeUndefined();
    await confirmed(wrapper);
    expect(confirms()).toHaveLength(1);
  });

  it('retained_limit 时说明需重启且不能预览', async () => {
    const { wrapper } = await open({
      state: capability({ available: false, reason: 'retained_limit', retained_pairs: 4, retained_pairs_limit: 4 }),
    });
    expect(wrapper.text()).toContain(
      '较早的回档前保护还没有删除完，暂时不能回档。请重启应用后再试；如仍出现，请联系系统管理员。',
    );
    expect(wrapper.findAll('button').some((node) => node.text() === '检查并预览影响')).toBe(false);
    expect(wrapper.find('input[aria-label="当时的密码"]').exists()).toBe(false);
  });

  describe('预览中的自动删除保护', () => {
    const withImpact = (change) => {
      const result = review();
      change(result.impact);
      return result;
    };

    it.each([
      ['缺少字段', (impact) => delete impact.replaced_protection],
      ['字符串', (impact) => (impact.replaced_protection = VICTIM_TIME)],
      ['数组', (impact) => (impact.replaced_protection = [])],
      ['缺少时间', (impact) => (impact.replaced_protection = {})],
      ['时间不是文本', (impact) => (impact.replaced_protection = { created_at: 123 })],
      ['时间无法解析', (impact) => (impact.replaced_protection = { created_at: 'not-a-time' })],
      [
        '已满时为 null',
        (impact) => {
          impact.retained_pairs = 4;
          impact.replaced_protection = null;
        },
      ],
    ])('替换保护%s时按格式不符拒绝，不能确认', async (_name, change) => {
      const { wrapper } = await open({ post: () => withImpact(change) });
      await previewed(wrapper);
      expect(wrapper.text()).toContain('预览格式不符');
      expect(wrapper.text()).not.toContain('回档影响');
      expect(wrapper.find('.system-recovery-preview').exists()).toBe(false);
      expect(wrapper.findAll('button').some((node) => node.text() === '回档整个系统')).toBe(false);
    });
  });

  it('目标是回档前保护且将删除较早保护时，说明所选保护不会被删除', async () => {
    const impact = {
      ...review().impact,
      retained_pairs: 4,
      replaced_protection: { created_at: VICTIM_TIME },
    };
    const protections = [{ id: PROT, created_at: PROT_TIME, manifest_sha256: HASH }];
    const { wrapper } = await open({
      protections,
      post: (path) => {
        if (path === '/preview') return review(PROT, { target_kind: 'protection', impact });
        throw new Error(`未脚本化 POST: ${path}`);
      },
    });
    await choose(wrapper, PROT, 'protection');
    await buttonByText(wrapper, '检查并预览影响').trigger('click');
    await settle();
    const text = wrapper.text();
    expect(text).toContain(
      '保护已满：这次回档完成，或失败并退回后，会自动删除 2026-12-10T03:00:00Z（UTC）的回档前保护，删除后不能再回到那个状态。',
    );
    expect(text).toContain('您这次选择的保护不会被删除。');
  });

  it('最终确认框说明将自动删除的保护时间', async () => {
    const impact = {
      ...review().impact,
      retained_pairs: 4,
      replaced_protection: { created_at: VICTIM_TIME },
    };
    const { wrapper } = await open({ post: () => review(SET, { impact }) });
    await previewed(wrapper);
    await wrapper.find('input[type="checkbox"]').setValue(true);
    await buttonByText(wrapper, '回档整个系统').trigger('click');
    await settle();
    const box = document.body.querySelector('.el-message-box');
    expect(box).toBeTruthy();
    expect(box.textContent).toContain('并会自动删除 2026-12-10T03:00:00Z（UTC）的回档前保护。');
    box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true }));
    await settle();
    expect(confirms()).toHaveLength(0);
  });

  it('没有保护会被删除时最终确认框不说明自动删除', async () => {
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    await wrapper.find('input[type="checkbox"]').setValue(true);
    await buttonByText(wrapper, '回档整个系统').trigger('click');
    await settle();
    const box = document.body.querySelector('.el-message-box');
    expect(box).toBeTruthy();
    expect(box.textContent).not.toContain('自动删除');
    box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true }));
    await settle();
    expect(confirms()).toHaveLength(0);
  });

  it('记录只对已完成和已退回的请求显示保护已自动删除', async () => {
    const ids = {
      completed: '1'.repeat(32),
      rolledBack: '2'.repeat(32),
      aborted: '3'.repeat(32),
      blocked: '4'.repeat(32),
      kept: '5'.repeat(32),
      missing: '6'.repeat(32),
    };
    const requests = [
      request({ request_id: ids.completed, phase: 'completed', protection_removed: true }),
      request({ request_id: ids.rolledBack, phase: 'rolled_back', protection_removed: true }),
      request({ request_id: ids.aborted, phase: 'aborted_before_switch', protection_removed: true }),
      request({ request_id: ids.blocked, phase: 'blocked', protection_removed: true }),
      request({ request_id: ids.kept, phase: 'completed', protection_removed: false }),
      request({ request_id: ids.missing, phase: 'rolled_back' }),
    ];
    const { wrapper } = await open({ requests });
    const rowText = (id) => {
      const row = wrapper.findAll('tr').find((node) => node.text().includes(id));
      expect(row, `应显示请求 ${id}`).toBeTruthy();
      return row.text();
    };
    expect(rowText(ids.completed)).toContain('（回档前保护已自动删除）');
    expect(rowText(ids.rolledBack)).toContain('（回档前保护已自动删除）');
    expect(rowText(ids.aborted)).not.toContain('（回档前保护已自动删除）');
    expect(rowText(ids.blocked)).not.toContain('（回档前保护已自动删除）');
    expect(rowText(ids.kept)).not.toContain('（回档前保护已自动删除）');
    expect(rowText(ids.missing)).not.toContain('（回档前保护已自动删除）');
  });

  it('预览打开时刷新发现所选备份已不在列表：丢弃预览并说明原因', async () => {
    const { wrapper, live } = await open({ post: answer() });
    await previewed(wrapper);
    live.sets = [setRow(OTHER, '2026-12-19T02:00:00Z')];
    await buttonByText(wrapper, '刷新回档状态').trigger('click');
    await settle();
    expect(wrapper.text()).toContain('所选备份已不在可用列表中');
    expect(wrapper.text()).not.toContain('回档影响');
    expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false);
  });

  it('预览打开时刷新发现回档功能不可用：丢弃预览并说明原因', async () => {
    const { wrapper, live } = await open({ post: answer() });
    await previewed(wrapper);
    live.state = capability({ available: false, reason: 'restart_required', retained_pairs: null });
    await buttonByText(wrapper, '刷新回档状态').trigger('click');
    await settle();
    expect(wrapper.text()).toContain('预览已取消');
    expect(wrapper.text()).toContain('请先重启应用');
    expect(wrapper.text()).not.toContain('回档影响');
  });

  describe('带约定代码的拒绝先只读查询一次', () => {
    const refused = () => Promise.reject(failure(409, 'SYSTEM_RECOVERY_REVIEW_EXPIRED', '恢复确认已过期'));

    async function slowLookup() {
      useToken(loginToken());
      vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
      const pending = deferred();
      const lookup = vi.fn(() => pending.promise);
      const { wrapper, live } = await open({ post: answer(refused), lookup });
      await previewed(wrapper);
      await confirmed(wrapper);
      const id = confirms()[0][1].request_id;
      expect(lookup.mock.calls).toEqual([[id]]);
      return { wrapper, live, pending, lookup, id };
    }

    it('离开后再展开并刷新查到完成记录，迟到的查无记录不能抹掉结果', async () => {
      const { wrapper, live, pending, lookup, id } = await slowLookup();
      await wrapper.setProps({ active: false });
      await wrapper.setProps({ active: true });
      await buttonByText(wrapper, '展开系统回档').trigger('click');
      await settle();
      live.requests = [request({ request_id: id })];
      await buttonByText(wrapper, '刷新回档状态').trigger('click');
      await settle();
      expect(wrapper.find('.system-recovery-outcome').text()).toContain('回档已完成');
      pending.reject(failure(404, 'SYSTEM_RECOVERY_NOT_FOUND'));
      await settle();
      expect(wrapper.find('.system-recovery-outcome').text()).toContain('回档已完成');
      expect(wrapper.text()).not.toContain('回档没有开始');
      expect(lookup).toHaveBeenCalledTimes(1);
      expect(confirms()).toHaveLength(1);
    });

    it('查询未结束就换人，刷新不再追查旧请求，也不显示旧结果', async () => {
      const { wrapper, pending, lookup, id } = await slowLookup();
      renewToken({ sub: '2', username: 'other' });
      await settle();
      await buttonByText(wrapper, '展开系统回档').trigger('click');
      pending.resolve(request({ request_id: id }));
      await settle();
      await buttonByText(wrapper, '刷新回档状态').trigger('click');
      await settle();
      expect(wrapper.text()).not.toContain(id);
      expect(wrapper.text()).not.toContain('恢复确认已过期');
      expect(wrapper.find('.system-recovery-outcome').exists()).toBe(false);
      expect(lookup).toHaveBeenCalledTimes(1);
      expect(confirms()).toHaveLength(1);
    });

    it.each(['已受理', '不存在'])('查询失败仍显示拒绝原因，刷新只重查一次并处理%s', async (result) => {
      const { wrapper, pending, lookup, id } = await slowLookup();
      pending.reject(new TypeError('synthetic network'));
      await settle();
      const outcome = wrapper.find('.system-recovery-outcome');
      expect(outcome.text()).toContain('结果未确认');
      expect(outcome.text()).toContain('恢复确认已过期');
      renewToken();
      if (result === '已受理') lookup.mockResolvedValueOnce(request({ request_id: id, phase: 'accepted' }));
      else lookup.mockRejectedValueOnce(failure(404, 'SYSTEM_RECOVERY_NOT_FOUND'));
      await buttonByText(wrapper, '刷新回档状态').trigger('click');
      await settle();
      expect(lookup.mock.calls).toEqual([[id], [id]]);
      expect(wrapper.text()).toContain(result === '已受理' ? '已受理，尚未完成' : '回档没有开始：恢复确认已过期');
      expect(wrapper.text()).not.toContain('结果未确认');
      expect(confirms()).toHaveLength(1);
      expect(api.del).not.toHaveBeenCalled();
    });

    it('查到匹配记录：显示记录中的阶段，不说明没有开始', async () => {
      vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
      const { wrapper } = await open({
        post: answer(refused),
        lookup: (id) => request({ request_id: id, phase: 'accepted', outcome: null }),
      });
      await previewed(wrapper);
      await confirmed(wrapper);
      const requestId = confirms()[0][1].request_id;
      expect(api.get.mock.calls.filter(([url]) => url === `${BASE}/requests/${requestId}`)).toHaveLength(1);
      expect(wrapper.find('.system-recovery-outcome').text()).toContain('已受理，尚未完成');
      expect(wrapper.text()).not.toContain('回档没有开始');
      expect(confirms()).toHaveLength(1);
    });

    it('查到 404 且代码为 NOT_FOUND：说明回档没有开始', async () => {
      vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
      const { wrapper } = await open({
        post: answer(refused),
        lookup: () => Promise.reject(failure(404, 'SYSTEM_RECOVERY_NOT_FOUND', '恢复请求不存在')),
      });
      await previewed(wrapper);
      await confirmed(wrapper);
      const requestId = confirms()[0][1].request_id;
      expect(api.get.mock.calls.filter(([url]) => url === `${BASE}/requests/${requestId}`)).toHaveLength(1);
      expect(wrapper.text()).toContain('回档没有开始：恢复确认已过期');
      expect(wrapper.find('.system-recovery-outcome').exists()).toBe(false);
      expect(confirms()).toHaveLength(1);
    });

    it.each([
      ['查询失败', () => Promise.reject(failure(500, 'SYSTEM_RECOVERY_OUTCOME_UNKNOWN'))],
      ['查到的记录目标不符', (id) => request({ request_id: id, target_id: OTHER, phase: 'completed' })],
      ['查到的记录编号不符', () => request({ request_id: '9'.repeat(32), phase: 'completed' })],
      ['查到的记录格式不符', () => ({ ok: true })],
    ])('%s：按结果未确认处理', async (_name, lookup) => {
      vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
      const { wrapper } = await open({
        post: answer(() => Promise.reject(failure(409, 'SYSTEM_RECOVERY_BUSY', '已有操作'))),
        lookup,
      });
      await previewed(wrapper);
      await confirmed(wrapper);
      const requestId = confirms()[0][1].request_id;
      expect(api.get.mock.calls.filter(([url]) => url === `${BASE}/requests/${requestId}`)).toHaveLength(1);
      expect(wrapper.text()).toContain('结果未确认，请勿重复提交');
      expect(confirms()).toHaveLength(1);
    });
  });

  it.each([
    ['目标类型不符', (id) => request({ request_id: id, target_kind: 'protection', phase: 'completed' })],
    ['目标编号不符', (id) => request({ request_id: id, target_id: OTHER, phase: 'completed' })],
  ])('确认答复（%s）不算作已受理结果', async (_name, reply) => {
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const { wrapper } = await open({ post: answer((body) => reply(body.request_id)) });
    await previewed(wrapper);
    await confirmed(wrapper);
    expect(wrapper.text()).toContain('结果未确认，请勿重复提交');
    expect(wrapper.text()).not.toContain('回档已完成');
  });

  describe('预览请求在途时丢弃审阅', () => {
    it.each([
      ['离开页面', (wrapper) => wrapper.setProps({ active: false })],
      ['收起面板', (wrapper) => buttonByText(wrapper, '收起系统回档').trigger('click')],
      ['卸载', (wrapper) => wrapper.unmount()],
      ['切换来源', (wrapper) => wrapper.findComponent(ElSelect).vm.$emit('update:modelValue', `full_set:${OTHER}`)],
    ])('%s后预览才返回，同一身份只取消一次', async (_name, leave) => {
      useToken(loginToken());
      const pending = deferred();
      const { wrapper } = await open({ post: () => pending.promise });
      await previewed(wrapper);
      await leave(wrapper);
      renewToken();
      pending.resolve(review());
      await settle();
      expect(api.del.mock.calls).toEqual([[`${BASE}/reviews/${REVIEW}`]]);
    });

    it.each([
      ['退出登录', () => useToken(null)],
      ['换人', () => renewToken({ sub: '2', username: 'other' })],
    ])('离开后%s，预览再返回也不发送取消请求', async (_name, change) => {
      useToken(loginToken());
      const pending = deferred();
      const { wrapper } = await open({ post: () => pending.promise });
      await previewed(wrapper);
      wrapper.unmount();
      change();
      pending.resolve(review());
      await settle();
      expect(api.del).not.toHaveBeenCalled();
    });

    it('新预览已经显示，迟到的旧预览只取消旧编号', async () => {
      useToken(loginToken());
      const pending = deferred();
      const post = vi
        .fn()
        .mockReturnValueOnce(pending.promise)
        .mockResolvedValue(review(SET, { review_id: OTHER }));
      const { wrapper } = await open({ post });
      await previewed(wrapper);
      await buttonByText(wrapper, '收起系统回档').trigger('click');
      await buttonByText(wrapper, '展开系统回档').trigger('click');
      await settle();
      await previewed(wrapper);
      pending.resolve(review());
      await settle();
      expect(api.del.mock.calls).toEqual([[`${BASE}/reviews/${REVIEW}`]]);
      expect(wrapper.text()).toContain('回档影响');
      await buttonByText(wrapper, '取消').trigger('click');
      expect(api.del.mock.calls).toEqual([[`${BASE}/reviews/${REVIEW}`], [`${BASE}/reviews/${OTHER}`]]);
    });

    it('刷新时来源移出最近一页，标明总数并只取消一次在途预览', async () => {
      useToken(loginToken());
      const pending = deferred();
      const { wrapper } = await open({ post: () => pending.promise });
      await previewed(wrapper);
      const items = Array.from({ length: 100 }, (_, i) =>
        setRow(i.toString(16).padStart(32, '0'), '2026-12-21T02:00:00Z'),
      );
      api.get
        .mockResolvedValueOnce(capability())
        .mockResolvedValueOnce({ items: [] })
        .mockResolvedValueOnce({ items, total: 101 });
      await buttonByText(wrapper, '刷新回档状态').trigger('click');
      await settle();
      expect(wrapper.text()).toContain('只列出最近 100 组完整备份，共 101 组');
      await buttonByText(wrapper, '收起系统回档').trigger('click');
      pending.resolve(review());
      await settle();
      expect(api.del.mock.calls).toEqual([[`${BASE}/reviews/${REVIEW}`]]);
    });

    it('对同一来源重新预览前即取消已打开的预览', async () => {
      const pending = deferred();
      const post = vi.fn().mockResolvedValueOnce(review()).mockReturnValue(pending.promise);
      const { wrapper } = await open({ post });
      await previewed(wrapper);
      await previewed(wrapper);
      expect(api.del.mock.calls).toEqual([[`${BASE}/reviews/${REVIEW}`]]);
      pending.resolve(review(SET, { review_id: OTHER }));
      await settle();
      expect(wrapper.text()).toContain('回档影响');
    });
  });

  it('确认已经发出，收起、离开和卸载都不能取消该审阅', async () => {
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
    const pending = deferred();
    const { wrapper } = await open({ post: answer(() => pending.promise) });
    await previewed(wrapper);
    await confirmed(wrapper);
    expect(confirms()).toHaveLength(1);
    await buttonByText(wrapper, '收起系统回档').trigger('click');
    await wrapper.setProps({ active: false });
    wrapper.unmount();
    pending.resolve(request({ request_id: confirms()[0][1].request_id }));
    await settle();
    expect(api.del).not.toHaveBeenCalled();
    expect(confirms()).toHaveLength(1);
  });

  describe('离开时取消打开的预览', () => {
    it.each([
      ['离开页面', async (wrapper) => wrapper.setProps({ active: false })],
      ['收起面板', async (wrapper) => buttonByText(wrapper, '收起系统回档').trigger('click')],
      ['卸载', async (wrapper) => wrapper.unmount()],
    ])('%s：同一会话下取消一次', async (_name, leave) => {
      const del = vi.fn().mockResolvedValue(undefined);
      const { wrapper } = await open({ post: answer(), del });
      await previewed(wrapper);
      await leave(wrapper);
      await settle();
      expect(del.mock.calls).toEqual([[`${BASE}/reviews/${REVIEW}`]]);
    });

    it.each([
      ['退出登录', () => useToken(null)],
      ['换成另一个账号', () => renewToken({ username: 'other', sub: '2' })],
    ])('预览打开时%s：离开和卸载都不发送取消请求', async (_name, change) => {
      useToken(loginToken());
      const del = vi.fn().mockResolvedValue(undefined);
      const { wrapper } = await open({ post: answer(), del });
      await previewed(wrapper);
      change();
      await settle();
      expect(del).not.toHaveBeenCalled();
      await wrapper.setProps({ active: false });
      wrapper.unmount();
      await settle();
      expect(del).not.toHaveBeenCalled();
    });

    it('同一身份续期后离开仍取消打开的预览', async () => {
      useToken(loginToken());
      const del = vi.fn().mockResolvedValue(undefined);
      const { wrapper } = await open({ post: answer(), del });
      await previewed(wrapper);
      renewToken();
      await settle();
      expect(wrapper.text()).toContain('回档影响');
      await wrapper.setProps({ active: false });
      await settle();
      expect(del.mock.calls).toEqual([[`${BASE}/reviews/${REVIEW}`]]);
    });

    it('取消预览请求失败不影响离开', async () => {
      const del = vi.fn().mockRejectedValue(new Error('synthetic'));
      const { wrapper } = await open({ post: answer(), del });
      await previewed(wrapper);
      await wrapper.setProps({ active: false });
      await settle();
      expect(del).toHaveBeenCalledTimes(1);
      expect(wrapper.find('#system-recovery-body').exists()).toBe(false);
    });
  });

  it('二次确认期间预览过期：不发送', async () => {
    const answered = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(answered.promise);
    const { wrapper } = await open({ post: () => review(SET, { expires_in_seconds: 60 }) });
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    await previewed(wrapper);
    await confirmed(wrapper);
    await vi.advanceTimersByTimeAsync(60000);
    await settle();
    answered.resolve('confirm');
    await settle();
    expect(confirms()).toHaveLength(0);
  });

  it.each([
    ['退出登录', () => useToken(null)],
    ['换成另一个账号', () => renewToken({ username: 'other', sub: '2' })],
  ])('二次确认期间%s：不发送', async (_name, change) => {
    useToken(loginToken());
    const answered = deferred();
    vi.spyOn(ElMessageBox, 'confirm').mockReturnValue(answered.promise);
    const { wrapper } = await open({ post: answer() });
    await previewed(wrapper);
    await confirmed(wrapper);
    change();
    await settle();
    answered.resolve('confirm');
    await settle();
    expect(confirms()).toHaveLength(0);
  });
});
