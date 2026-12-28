// 系统回档整页流程：真实 App、面板与 useApi，只有 fetch 是合成的。
// 覆盖确认后的维护、登录失效、重新登录查询，以及离开后迟到的响应。
import { describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { ElMessageBox, ElRadioGroup, ElSelect } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import App from '../../src/App.vue';
import LoginView from '../../src/components/LoginView.vue';
import { buttonByText, deferred, fakeJwt, settle } from './appTestHarness.js';

const SET = 'a'.repeat(32);
const HASH = 'c'.repeat(64);
const RECOVERY = '/api/admin/system-recovery';
const PASSWORD = ['synthetic', 'backup', 'pass'].join('-');
const PRIVATE = 'SYNTHETIC_DETAIL';

const json = (body, status = 200) => new Response(JSON.stringify(body), { status });
const encode = (value) => Buffer.from(JSON.stringify(value)).toString('base64url');
// 带登录身份声明的令牌；nonce 不同即另一个令牌，但身份相同（其他标签页续期）。
const identityToken = (nonce) =>
  `${encode({ alg: 'HS256' })}.${encode({
    sub: '1',
    username: 'admin',
    ver: 1,
    recovery_generation: 'a'.repeat(64),
    exp: Math.floor(Date.now() / 1000) + 3600,
    nonce,
  })}.sig`;
const replaceToken = (token) => {
  localStorage.setItem('crf_token', token);
  window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token', newValue: token }));
};
const maintenance = () => json({ code: 'recovery_in_progress', detail: PRIVATE }, 503);
const receipt = (requestId, phase) => ({
  request_id: requestId,
  target_kind: 'full_set',
  target_id: SET,
  actor_username: 'admin',
  phase,
  created_at: '2026-12-24T01:00:00Z',
});

// 登录失效只由 state.gate 决定；其余响应固定。
function createServer({ confirm }) {
  const state = { calls: [], bodies: [], requests: [], gate: null };
  const routes = {
    'GET /api/auth/me': () => json({ username: 'admin', is_admin: true }),
    'POST /api/auth/login': () => json({ access_token: fakeJwt() }),
    [`GET ${RECOVERY}/capability`]: () =>
      json({ available: true, reason: null, retained_pairs: 0, retained_pairs_limit: 4 }),
    [`GET ${RECOVERY}/requests`]: () => json({ items: state.requests, total: state.requests.length }),
    [`GET ${RECOVERY}/protections`]: () => json({ items: [] }),
    [`POST ${RECOVERY}/confirm`]: (body) => confirm(body, state),
    [`POST ${RECOVERY}/preview`]: () =>
      json({
        review_id: '1'.repeat(32),
        token: ['synthetic', 'review'].join('-'),
        expires_at: new Date(Date.now() + 600000).toISOString(),
        expires_in_seconds: 600,
        target_kind: 'full_set',
        target_id: SET,
        expected_manifest_sha256: HASH,
        compatibility_digest: 'd'.repeat(64),
        contract_digest: 'e'.repeat(64),
        login_username: 'admin',
        impact: {
          project_count: 1,
          database_bytes: 1,
          free_bytes: 3,
          required_bytes: 2,
          quick_history_paused: false,
          quick_restore_paused: true,
          recycle_cleanup_enabled: true,
          retained_pairs: 0,
          retained_pairs_limit: 4,
          replaced_protection: null,
        },
      }),
  };
  vi.spyOn(window, 'fetch').mockImplementation(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${String(url)}`;
    state.calls.push(key);
    if (init.body) state.bodies.push([key, JSON.parse(init.body)]);
    if (state.gate) return state.gate();
    if (routes[key]) return routes[key](init.body && JSON.parse(init.body));
    if (key.includes('/system-backups/sets?')) {
      return json({
        items: [{ id: SET, captured_at: '2026-12-20T02:00:00Z', usable: true, manifest_sha256: HASH }],
        total: 1,
      });
    }
    // 用户管理与归档列表不属于本流程，返回空列表。
    if (key.startsWith('GET /api/admin/design-baseline-projects') && state.projects) {
      return json({ items: state.projects, total: state.projects.length });
    }
    return json(key.startsWith('GET /api/admin/design-') ? { items: [], total: 0 } : []);
  });
  return state;
}

async function openPanel(wrapper) {
  await wrapper.findComponent(ElRadioGroup).vm.$emit('update:modelValue', 'archives');
  await vi.waitFor(() => buttonByText(wrapper, '展开系统回档'));
  await buttonByText(wrapper, '展开系统回档').trigger('click');
  await settle();
}

async function openPreview(token = fakeJwt()) {
  api.clearAllCache();
  localStorage.setItem('crf_token', token);
  const wrapper = mount(App, { attachTo: document.body });
  await settle();
  await openPanel(wrapper);
  const panel = wrapper.find('.system-recovery');
  await panel.findComponent(ElSelect).vm.$emit('update:modelValue', `full_set:${SET}`);
  await panel.find('input[aria-label="备份时期的管理员账号"]').setValue('admin');
  await panel.find('input[aria-label="当时的密码"]').setValue(PASSWORD);
  await buttonByText(panel, '检查并预览影响').trigger('click');
  await settle();
  return { wrapper, panel };
}

async function start(state, token) {
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
  const { wrapper, panel } = await openPreview(token);
  await panel.find('.system-recovery-preview input[type="checkbox"]').setValue(true);
  await buttonByText(panel, '回档整个系统').trigger('click');
  await settle();
  return { wrapper, requestId: state.bodies.find(([key]) => key.endsWith('/confirm'))[1].request_id };
}

const confirms = (state) => state.calls.filter((key) => key === `POST ${RECOVERY}/confirm`);

async function signInAgain(wrapper) {
  const login = wrapper.findComponent(LoginView);
  await login.find('input[autocomplete="username"]').setValue('admin');
  await login.find('input[autocomplete="current-password"]').setValue(PASSWORD);
  await login.find('form').trigger('submit');
  await settle();
}

describe('系统回档整页流程', () => {
  it('维护不退出登录；会话失效后重新登录，只读查询到同一请求的结果', async () => {
    const state = createServer({ confirm: (body) => json(receipt(body.request_id, 'accepted'), 202) });
    const { wrapper, requestId } = await start(state);
    expect(wrapper.find('.system-recovery-outcome').text()).toContain('已受理，尚未完成');

    state.gate = maintenance;
    await buttonByText(wrapper, '刷新回档状态').trigger('click');
    await settle();
    expect(wrapper.find('.admin-shell').exists()).toBe(true);
    expect(wrapper.find('.system-recovery-outcome').text()).toContain('已受理，尚未完成');
    expect(wrapper.text()).toContain('服务正在维护');
    expect(wrapper.text()).not.toContain(PRIVATE);

    state.gate = () => json({ detail: PRIVATE }, 401);
    await buttonByText(wrapper, '刷新回档状态').trigger('click');
    await settle();
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);

    state.gate = null;
    state.requests = [receipt(requestId, 'completed')];
    await signInAgain(wrapper);
    await openPanel(wrapper);
    expect(wrapper.find('.system-recovery').text()).toContain(requestId);
    expect(wrapper.find('.system-recovery').text()).toContain('回档已完成');
    expect(confirms(state)).toHaveLength(1);
  });

  it('确认时服务已进入维护：显示结果未确认，不退出登录，也不重发', async () => {
    const state = createServer({ confirm: maintenance });
    const { wrapper, requestId } = await start(state);
    expect(wrapper.find('.admin-shell').exists()).toBe(true);
    expect(wrapper.find('.system-recovery-outcome').text()).toContain('结果未确认，请勿重复提交');

    state.requests = [receipt(requestId, 'aborted_before_switch')];
    await buttonByText(wrapper, '刷新回档状态').trigger('click');
    await settle();
    expect(wrapper.find('.system-recovery-outcome').text()).toContain('数据没有变化');
    expect(confirms(state)).toHaveLength(1);
  });

  it('无关的 503 只说明读取失败：不算维护、不退出登录，也不改变本次结果', async () => {
    const state = createServer({ confirm: (body) => json(receipt(body.request_id, 'accepted'), 202) });
    const { wrapper } = await start(state);
    state.gate = () => json({ detail: '合成的其他故障' }, 503);
    await buttonByText(wrapper, '刷新回档状态').trigger('click');
    await settle();
    expect(wrapper.find('.admin-shell').exists()).toBe(true);
    expect(wrapper.find('.system-recovery').text()).toContain('回档状态读取失败');
    expect(wrapper.text()).not.toContain('服务正在维护');
    expect(wrapper.find('.system-recovery-outcome').text()).toContain('已受理，尚未完成');
  });

  it('重新登录后，旧会话迟到的确认结果不显示在新页面', async () => {
    const late = deferred();
    const state = createServer({ confirm: () => late.promise });
    const { wrapper, requestId } = await start(state);
    state.gate = () => json({ detail: PRIVATE }, 401);
    await buttonByText(wrapper, '刷新回档状态').trigger('click');
    await settle();
    state.gate = null;
    await signInAgain(wrapper);
    await openPanel(wrapper);

    late.resolve(json(receipt(requestId, 'accepted'), 202));
    await flushPromises();
    await settle();
    expect(wrapper.find('.system-recovery-outcome').exists()).toBe(false);
    expect(wrapper.find('.admin-shell').exists()).toBe(true);
    expect(wrapper.text()).not.toContain(requestId);
    expect(confirms(state)).toHaveLength(1);
  });

  it('切换归档项目再切回：来源和预览不变，也不多读回档接口', async () => {
    const state = createServer({ confirm: (body) => json(receipt(body.request_id, 'accepted'), 202) });
    state.projects = [
      { id: 11, name: '项目A', owner_username: '用户A' },
      { id: 12, name: '项目B', owner_username: '用户B' },
    ];
    const { wrapper } = await openPreview();
    const panel = wrapper.find('.system-recovery');
    const recoveryCalls = () => state.calls.filter((key) => key.includes(RECOVERY));
    const shown = panel.find('.system-recovery-preview').text();
    const before = recoveryCalls().length;
    const select = wrapper.findAllComponents(ElSelect).find((item) => !panel.element.contains(item.element));
    for (const id of [11, 12, 11]) {
      await select.vm.$emit('update:modelValue', id);
      await settle();
      expect(state.calls.at(-1)).toContain(`/${id}/`);
    }
    expect(recoveryCalls()).toHaveLength(before);
    expect(wrapper.findAll('.system-recovery')).toHaveLength(1);
    expect(panel.find('.system-recovery-preview').text()).toBe(shown);
    expect(panel.findComponent(ElSelect).props('modelValue')).toBe(`full_set:${SET}`);
  });

  it('备份时期的密码只出现在预览请求里', async () => {
    const state = createServer({ confirm: (body) => json(receipt(body.request_id, 'accepted'), 202) });
    const { wrapper } = await start(state);
    const panel = wrapper.find('.system-recovery');
    const carrying = state.bodies.filter(([, body]) => JSON.stringify(body).includes(PASSWORD)).map(([key]) => key);
    expect(carrying).toEqual([`POST ${RECOVERY}/preview`]);
    expect(wrapper.html()).not.toContain(PASSWORD);
    expect(panel.find('input[aria-label="当时的密码"]').element.value).toBe('');
    expect(panel.find('input[aria-label="备份时期的管理员账号"]').element.value).toBe('admin');
    expect(JSON.stringify({ ...localStorage })).not.toContain(PASSWORD);
  });

  it('确认在途时其他标签页换成同一身份的令牌：仍显示已受理和请求编号，只发送一次，也不退出登录', async () => {
    const pending = deferred();
    const state = createServer({ confirm: () => pending.promise });
    const { wrapper, requestId } = await start(state, identityToken(1));
    replaceToken(identityToken(2));
    await settle();
    pending.resolve(json(receipt(requestId, 'accepted'), 202));
    await settle();
    const outcome = wrapper.find('.system-recovery-outcome');
    expect(outcome.exists()).toBe(true);
    expect(outcome.text()).toContain('已受理，尚未完成');
    expect(outcome.text()).toContain(requestId);
    expect(confirms(state)).toHaveLength(1);
    expect(wrapper.find('.admin-shell').exists()).toBe(true);
    expect(wrapper.findComponent(LoginView).exists()).toBe(false);
  });
});
