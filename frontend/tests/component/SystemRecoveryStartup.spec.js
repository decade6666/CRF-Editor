// E0 启动身份校验：真实 App + 真实 useApi + 合成 fetch（不替换 App/useApi，不使用真实服务）。
// 维护 503（精确 recovery_blocked / recovery_in_progress）保留已存储会话但不打开工作区；
// 检查期间身份被替换时保持中立；真实 401 与其他错误沿用既有行为。
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import LoginView from '../../src/components/LoginView.vue';
import { api } from '../../src/composables/useApi.js';
import { deferred, fakeJwt, settle } from './appTestHarness.js';

const IDENTITY_URL = '/api/auth/me';
const OWNER = { username: 'owner', is_admin: false };

function identityResponse({ status = 200, body = {}, refreshed = null } = {}) {
  return {
    status,
    ok: status >= 200 && status < 300,
    headers: { get: (name) => (String(name).toLowerCase() === 'x-refreshed-token' ? refreshed : null) },
    text: async () => (typeof body === 'string' ? body : JSON.stringify(body)),
  };
}

function maintenance(code) {
  return identityResponse({ status: 503, body: { detail: '后台维护明细不应显示', code } });
}

function scriptFetch(routes) {
  const calls = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${url}`;
    calls.push({ url: String(url), method: init.method || 'GET' });
    const route = routes[key];
    if (!route) throw new Error(`未脚本化 fetch: ${key}`);
    return route(init);
  });
  return calls;
}

const identityCalls = (calls) => calls.filter((call) => call.url === IDENTITY_URL);
const callsTo = (calls, url) => calls.filter((call) => call.url === url);

async function mountRealApp(routes, { token = true } = {}) {
  if (token) localStorage.setItem('crf_token', fakeJwt());
  const calls = scriptFetch(routes);
  const { default: App } = await import('../../src/App.vue');
  const wrapper = mount(App, { global: { stubs: { WordImportDialog: true } } });
  await settle();
  return { wrapper, calls };
}

function recordAuthExpired() {
  const events = [];
  const listener = () => events.push('crf:auth-expired');
  window.addEventListener('crf:auth-expired', listener);
  return { events, stop: () => window.removeEventListener('crf:auth-expired', listener) };
}

const holdRegion = (wrapper) => wrapper.find('[role="status"]');
const workspaceVisible = (wrapper) =>
  wrapper.find('[aria-label="刷新数据"]').exists() || wrapper.find('.admin-shell').exists();

function holdButtons(wrapper) {
  const region = holdRegion(wrapper);
  return region.exists() ? region.findAll('button').map((node) => node.text()) : [];
}

function buttonByText(wrapper, text) {
  const button = wrapper.findAll('button').find((node) => node.text() === text);
  expect(button, `应渲染按钮「${text}」`).toBeTruthy();
  return button;
}

beforeEach(() => {
  api.clearAllCache();
  localStorage.clear();
});

describe('启动身份校验 · 维护 503 保留会话', () => {
  it.each(['recovery_in_progress', 'recovery_blocked'])(
    '启动时 %s 保留会话、不打开工作区、不自动重试',
    async (code) => {
      const expired = recordAuthExpired();
      try {
        const { wrapper, calls } = await mountRealApp({ [`GET ${IDENTITY_URL}`]: () => maintenance(code) });

        expect(identityCalls(calls)).toHaveLength(1);
        expect(calls).toHaveLength(1);
        expect(localStorage.getItem('crf_token')).toBeTruthy();
        expect(expired.events).toEqual([]);
        expect(wrapper.findComponent(LoginView).exists()).toBe(false);
        expect(workspaceVisible(wrapper)).toBe(false);
        expect(wrapper.find('.settings-dialog').exists()).toBe(false);

        expect(holdButtons(wrapper)).toEqual(['重新检查', '退出登录']);
        const region = holdRegion(wrapper);
        expect(region.attributes('aria-live')).toBe('polite');
        expect(region.text()).toContain('维护');
        expect(region.text()).not.toContain(code);
        expect(region.text()).not.toContain('后台维护明细不应显示');
        for (const button of region.findAll('button')) {
          expect(button.element.tagName).toBe('BUTTON');
          expect(button.element.disabled).toBe(false);
        }

        await settle();
        await settle();
        expect(identityCalls(calls)).toHaveLength(1);
      } finally {
        expired.stop();
      }
    },
  );

  it.each(['recovery_in_progress', 'recovery_blocked'])('登录后 %s 同样保留新会话', async (code) => {
    const { wrapper, calls } = await mountRealApp(
      { [`GET ${IDENTITY_URL}`]: () => maintenance(code) },
      { token: false },
    );
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);

    localStorage.setItem('crf_token', fakeJwt());
    wrapper.findComponent(LoginView).vm.$emit('login-success');
    await settle();

    expect(identityCalls(calls)).toHaveLength(1);
    expect(localStorage.getItem('crf_token')).toBeTruthy();
    expect(wrapper.findComponent(LoginView).exists()).toBe(false);
    expect(workspaceVisible(wrapper)).toBe(false);
    expect(holdButtons(wrapper)).toEqual(['重新检查', '退出登录']);
  });

  it('非编码 503 与其他错误沿用既有行为：清除令牌回到登录页', async () => {
    const expired = recordAuthExpired();
    try {
      const { wrapper, calls } = await mountRealApp({
        [`GET ${IDENTITY_URL}`]: () =>
          identityResponse({ status: 503, body: { detail: '网关错误', code: 'SERVICE_GLITCH' } }),
      });

      expect(identityCalls(calls)).toHaveLength(1);
      expect(wrapper.findComponent(LoginView).exists()).toBe(true);
      expect(localStorage.getItem('crf_token')).toBeNull();
      expect(holdRegion(wrapper).exists()).toBe(false);
      expect(expired.events).toEqual([]);
    } finally {
      expired.stop();
    }
  });

  it('传输失败沿用既有行为并回到登录页', async () => {
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: () => Promise.reject(new Error('网络错误')),
    });

    expect(identityCalls(calls)).toHaveLength(1);
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);
    expect(localStorage.getItem('crf_token')).toBeNull();
    expect(holdRegion(wrapper).exists()).toBe(false);
  });

  it('真实 401 走既有会话过期路径', async () => {
    const expired = recordAuthExpired();
    try {
      const { wrapper, calls } = await mountRealApp({
        [`GET ${IDENTITY_URL}`]: () => identityResponse({ status: 401, body: { detail: '未授权' } }),
      });

      expect(identityCalls(calls)).toHaveLength(1);
      expect(expired.events).toEqual(['crf:auth-expired']);
      expect(localStorage.getItem('crf_token')).toBeNull();
      expect(wrapper.findComponent(LoginView).exists()).toBe(true);
      expect(holdRegion(wrapper).exists()).toBe(false);
    } finally {
      expired.stop();
    }
  });
});

describe('启动身份校验 · 成功进入对应工作区', () => {
  it('普通用户成功进入项目工作台并只读取项目列表', async () => {
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: () => identityResponse({ body: OWNER }),
      'GET /api/projects': () => identityResponse({ body: [] }),
    });

    expect(identityCalls(calls)).toHaveLength(1);
    expect(callsTo(calls, '/api/projects')).toHaveLength(1);
    expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(true);
    expect(wrapper.findComponent(LoginView).exists()).toBe(false);
    expect(holdRegion(wrapper).exists()).toBe(false);
  });

  it('管理员成功进入管理工作台且不读取项目列表', async () => {
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: () => identityResponse({ body: { username: 'root', is_admin: true } }),
      'GET /api/admin/users': () => identityResponse({ body: [] }),
    });

    expect(wrapper.find('.admin-shell').exists()).toBe(true);
    expect(callsTo(calls, '/api/projects')).toHaveLength(0);
    expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(false);
  });

  it('登录成功后进入工作区且不再触发身份读取', async () => {
    const { wrapper, calls } = await mountRealApp(
      {
        [`GET ${IDENTITY_URL}`]: () => identityResponse({ body: OWNER }),
        'GET /api/projects': () => identityResponse({ body: [] }),
      },
      { token: false },
    );
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);

    localStorage.setItem('crf_token', fakeJwt());
    wrapper.findComponent(LoginView).vm.$emit('login-success');
    await settle();

    expect(identityCalls(calls)).toHaveLength(1);
    expect(callsTo(calls, '/api/projects')).toHaveLength(1);
    expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(true);
    expect(wrapper.findComponent(LoginView).exists()).toBe(false);
    expect(holdRegion(wrapper).exists()).toBe(false);
  });

  it('同会话令牌刷新不视为会话变化', async () => {
    const refreshed = `${fakeJwt()}-refreshed`;
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: () => identityResponse({ body: OWNER, refreshed }),
      'GET /api/projects': () => identityResponse({ body: [] }),
    });

    expect(localStorage.getItem('crf_token')).toBe(refreshed);
    expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(true);
    expect(holdRegion(wrapper).exists()).toBe(false);
    expect(identityCalls(calls)).toHaveLength(1);
  });
});

describe('启动身份校验 · 手动重新检查与本地退出', () => {
  it('维护保留屏可本地退出登录且不发新请求', async () => {
    const { wrapper, calls } = await mountRealApp({ [`GET ${IDENTITY_URL}`]: () => maintenance('recovery_blocked') });

    await buttonByText(wrapper, '退出登录').trigger('click');
    await settle();

    expect(wrapper.findComponent(LoginView).exists()).toBe(true);
    expect(localStorage.getItem('crf_token')).toBeNull();
    expect(identityCalls(calls)).toHaveLength(1);
  });

  it('重新检查单飞：同一轮两次点击只发一个身份请求，重复 503 后仍可成功进入', async () => {
    let mode = 'hold';
    const pending = deferred();
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: () => {
        if (mode === 'hold') return maintenance('recovery_in_progress');
        if (mode === 'pending') return pending.promise;
        return identityResponse({ body: OWNER });
      },
      'GET /api/projects': () => identityResponse({ body: [] }),
    });
    expect(identityCalls(calls)).toHaveLength(1);

    mode = 'pending';
    const recheck = buttonByText(wrapper, '重新检查');
    recheck.element.click();
    recheck.element.click();
    expect(identityCalls(calls)).toHaveLength(2);

    pending.resolve(maintenance('recovery_in_progress'));
    await settle();
    expect(holdButtons(wrapper)).toEqual(['重新检查', '退出登录']);
    expect(identityCalls(calls)).toHaveLength(2);

    mode = 'ok';
    await buttonByText(wrapper, '重新检查').trigger('click');
    await settle();

    expect(identityCalls(calls)).toHaveLength(3);
    expect(callsTo(calls, '/api/projects')).toHaveLength(1);
    expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(true);
    expect(holdRegion(wrapper).exists()).toBe(false);
  });

  it('管理员重新检查成功进入管理工作台且不读取项目列表', async () => {
    let mode = 'hold';
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: () =>
        mode === 'hold'
          ? maintenance('recovery_blocked')
          : identityResponse({ body: { username: 'root', is_admin: true } }),
      'GET /api/admin/users': () => identityResponse({ body: [] }),
    });
    expect(holdRegion(wrapper).exists()).toBe(true);

    mode = 'ok';
    await buttonByText(wrapper, '重新检查').trigger('click');
    await settle();

    expect(identityCalls(calls)).toHaveLength(2);
    expect(callsTo(calls, '/api/projects')).toHaveLength(0);
    expect(wrapper.find('.admin-shell').exists()).toBe(true);
    expect(holdRegion(wrapper).exists()).toBe(false);
  });

  it('重复维护后真实 401 回到登录页', async () => {
    const expired = recordAuthExpired();
    try {
      let mode = 'hold';
      const { wrapper, calls } = await mountRealApp({
        [`GET ${IDENTITY_URL}`]: () =>
          mode === 'hold'
            ? maintenance('recovery_blocked')
            : identityResponse({ status: 401, body: { detail: '未授权' } }),
      });

      await buttonByText(wrapper, '重新检查').trigger('click');
      await settle();
      expect(holdButtons(wrapper)).toEqual(['重新检查', '退出登录']);

      mode = 'unauthorized';
      await buttonByText(wrapper, '重新检查').trigger('click');
      await settle();

      expect(localStorage.getItem('crf_token')).toBeNull();
      expect(expired.events).toEqual(['crf:auth-expired']);
      expect(wrapper.findComponent(LoginView).exists()).toBe(true);
      expect(holdRegion(wrapper).exists()).toBe(false);
      expect(identityCalls(calls)).toHaveLength(3);
    } finally {
      expired.stop();
    }
  });

  it('手动重新检查遇到普通错误时清除令牌回到登录页', async () => {
    const expired = recordAuthExpired();
    try {
      let mode = 'hold';
      const { wrapper, calls } = await mountRealApp({
        [`GET ${IDENTITY_URL}`]: () =>
          mode === 'hold'
            ? maintenance('recovery_in_progress')
            : identityResponse({ status: 500, body: { detail: '服务器错误' } }),
      });

      mode = 'error';
      await buttonByText(wrapper, '重新检查').trigger('click');
      await settle();

      expect(identityCalls(calls)).toHaveLength(2);
      expect(localStorage.getItem('crf_token')).toBeNull();
      expect(expired.events).toEqual([]);
      expect(wrapper.findComponent(LoginView).exists()).toBe(true);
      expect(holdRegion(wrapper).exists()).toBe(false);
    } finally {
      expired.stop();
    }
  });
});

describe('启动身份校验 · 迟到/被取代的回复', () => {
  it('检查中身份被替换时迟到成功不打开工作区并保持中立，随后可手动检查', async () => {
    const expired = recordAuthExpired();
    try {
      const pending = deferred();
      let identityAttempt = 0;
      const { wrapper, calls } = await mountRealApp({
        [`GET ${IDENTITY_URL}`]: () => {
          identityAttempt += 1;
          return identityAttempt === 1 ? pending.promise : identityResponse({ body: OWNER });
        },
        'GET /api/projects': () => identityResponse({ body: [] }),
      });
      expect(wrapper.find('.auth-loading').exists()).toBe(true);

      const replacement = `${fakeJwt()}-replacement`;
      localStorage.setItem('crf_token', replacement);
      pending.resolve(identityResponse({ body: { username: 'earlier-admin', is_admin: true } }));
      await settle();

      expect(localStorage.getItem('crf_token')).toBe(replacement);
      expect(expired.events).toEqual([]);
      expect(wrapper.findComponent(LoginView).exists()).toBe(false);
      expect(workspaceVisible(wrapper)).toBe(false);
      const region = holdRegion(wrapper);
      expect(region.text()).toContain('登录状态已变化');
      expect(region.text()).not.toContain('维护');
      expect(identityCalls(calls)).toHaveLength(1);

      await buttonByText(wrapper, '重新检查').trigger('click');
      await settle();
      expect(identityCalls(calls)).toHaveLength(2);
      expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(true);
      expect(holdRegion(wrapper).exists()).toBe(false);
    } finally {
      expired.stop();
    }
  });

  it('身份被替换后迟到的旧 401 不清除新令牌也不登出', async () => {
    const expired = recordAuthExpired();
    try {
      const pending = deferred();
      const { wrapper } = await mountRealApp({ [`GET ${IDENTITY_URL}`]: () => pending.promise });

      const replacement = `${fakeJwt()}-replacement`;
      localStorage.setItem('crf_token', replacement);
      pending.resolve(identityResponse({ status: 401, body: { detail: '旧会话' } }));
      await settle();

      expect(localStorage.getItem('crf_token')).toBe(replacement);
      expect(expired.events).toEqual([]);
      expect(wrapper.findComponent(LoginView).exists()).toBe(false);
      expect(holdRegion(wrapper).text()).toContain('登录状态已变化');
    } finally {
      expired.stop();
    }
  });

  it('检查中令牌被移除时迟到的成功回到未登录状态', async () => {
    const pending = deferred();
    const { wrapper, calls } = await mountRealApp({ [`GET ${IDENTITY_URL}`]: () => pending.promise });

    localStorage.removeItem('crf_token');
    pending.resolve(identityResponse({ body: { username: 'earlier-admin', is_admin: true } }));
    await settle();

    expect(identityCalls(calls)).toHaveLength(1);
    expect(localStorage.getItem('crf_token')).toBeNull();
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);
    expect(workspaceVisible(wrapper)).toBe(false);
    expect(holdRegion(wrapper).exists()).toBe(false);
  });

  it('会话过期事件取代在途检查后，迟到成功不得进入工作区', async () => {
    const pending = deferred();
    const { wrapper } = await mountRealApp({ [`GET ${IDENTITY_URL}`]: () => pending.promise });

    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    await settle();
    expect(localStorage.getItem('crf_token')).toBeNull();
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);

    pending.resolve(identityResponse({ body: { username: 'late-admin', is_admin: true } }));
    await settle();

    expect(wrapper.find('.admin-shell').exists()).toBe(false);
    expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(false);
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);
  });

  it('卸载后的迟到检查不再发布状态', async () => {
    const expired = recordAuthExpired();
    try {
      const pending = deferred();
      const { wrapper } = await mountRealApp({ [`GET ${IDENTITY_URL}`]: () => pending.promise });

      wrapper.unmount();
      pending.resolve(identityResponse({ body: { username: 'late-admin', is_admin: true } }));
      await settle();

      expect(expired.events).toEqual([]);
    } finally {
      expired.stop();
    }
  });
});

// ── R1：重叠检查的生命周期（追加用例；以上既有用例保持原样） ──
const CURRENT_PROJECT = { id: 42, name: '当前项目', version: '1.0', db_type: '其他' };
const PREVIOUS_PROJECT = { id: 91, name: '旧项目列表', version: '1.0', db_type: '其他' };

function identityRoute(...answers) {
  let index = 0;
  return () => {
    const answer = answers[Math.min(index, answers.length - 1)];
    index += 1;
    return answer();
  };
}

function projectNames(wrapper) {
  return wrapper.findAll('.project-item-name').map((node) => node.text());
}

async function reloginAs(wrapper) {
  window.dispatchEvent(new CustomEvent('crf:auth-expired'));
  await settle();
  expect(wrapper.findComponent(LoginView).exists()).toBe(true);
  const replacement = `${fakeJwt()}-current`;
  localStorage.setItem('crf_token', replacement);
  wrapper.findComponent(LoginView).vm.$emit('login-success');
  await settle();
  return replacement;
}

describe('启动身份校验 · 重叠检查的生命周期', () => {
  it('重新登录后旧管理员回复迟到：保留新令牌并停留在新工作区', async () => {
    const previous = deferred();
    const current = deferred();
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: identityRoute(
        () => previous.promise,
        () => current.promise,
      ),
      'GET /api/projects': () => identityResponse({ body: [CURRENT_PROJECT] }),
      'GET /api/admin/users': () => identityResponse({ body: [] }),
    });

    const replacement = await reloginAs(wrapper);
    current.resolve(identityResponse({ body: { username: 'current-owner', is_admin: false } }));
    await settle();
    expect(projectNames(wrapper)).toEqual(['当前项目']);

    previous.resolve(identityResponse({ body: { username: 'old-admin', is_admin: true } }));
    await settle();

    expect(localStorage.getItem('crf_token')).toBe(replacement);
    expect(localStorage.getItem('crf_last_username')).toBe('current-owner');
    expect(wrapper.find('.admin-shell').exists()).toBe(false);
    expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(true);
    expect(calls.some((call) => call.url.startsWith('/api/admin/'))).toBe(false);
    expect(identityCalls(calls)).toHaveLength(2);
  });

  it('同一轮先旧后新：旧管理员回复不抢先安装管理页，新会话随后完成', async () => {
    const previous = deferred();
    const current = deferred();
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: identityRoute(
        () => previous.promise,
        () => current.promise,
      ),
      'GET /api/projects': () => identityResponse({ body: [CURRENT_PROJECT] }),
      'GET /api/admin/users': () => identityResponse({ body: [] }),
    });

    const replacement = await reloginAs(wrapper);
    previous.resolve(identityResponse({ body: { username: 'old-admin', is_admin: true } }));
    current.resolve(identityResponse({ body: { username: 'current-owner', is_admin: false } }));
    await settle();

    expect(localStorage.getItem('crf_token')).toBe(replacement);
    expect(localStorage.getItem('crf_last_username')).toBe('current-owner');
    expect(wrapper.find('.admin-shell').exists()).toBe(false);
    expect(projectNames(wrapper)).toEqual(['当前项目']);
    expect(callsTo(calls, '/api/projects')).toHaveLength(1);
    expect(calls.some((call) => call.url.startsWith('/api/admin/'))).toBe(false);
  });

  it('同一轮先新后旧：新会话完成后旧管理员回复迟到，不替换工作区也不清令牌', async () => {
    const previous = deferred();
    const current = deferred();
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: identityRoute(
        () => previous.promise,
        () => current.promise,
      ),
      'GET /api/projects': () => identityResponse({ body: [CURRENT_PROJECT] }),
      'GET /api/admin/users': () => identityResponse({ body: [] }),
    });

    const replacement = await reloginAs(wrapper);
    current.resolve(identityResponse({ body: { username: 'current-owner', is_admin: false } }));
    previous.resolve(identityResponse({ body: { username: 'old-admin', is_admin: true } }));
    await settle();

    expect(localStorage.getItem('crf_token')).toBe(replacement);
    expect(localStorage.getItem('crf_last_username')).toBe('current-owner');
    expect(wrapper.find('.admin-shell').exists()).toBe(false);
    expect(projectNames(wrapper)).toEqual(['当前项目']);
    expect(callsTo(calls, '/api/projects')).toHaveLength(1);
    expect(calls.some((call) => call.url.startsWith('/api/admin/'))).toBe(false);
  });

  it('旧检查的启动项目读取完成时不得解除新检查的加载屏', async () => {
    const previous = deferred();
    const current = deferred();
    const projects = deferred();
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: identityRoute(
        () => previous.promise,
        () => current.promise,
      ),
      'GET /api/projects': () => projects.promise,
    });
    expect(wrapper.find('.auth-loading').exists()).toBe(true);

    previous.resolve(identityResponse({ body: { username: 'earlier-owner', is_admin: false } }));
    await settle();
    expect(wrapper.find('.auth-loading').exists()).toBe(true);

    await reloginAs(wrapper);
    expect(identityCalls(calls)).toHaveLength(2);
    expect(wrapper.find('.auth-loading').exists()).toBe(true);

    projects.resolve(identityResponse({ body: [] }));
    await settle();
    expect(wrapper.find('.auth-loading').exists()).toBe(true);
    expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(false);

    current.resolve(identityResponse({ body: { username: 'current-owner', is_admin: false } }));
    await settle();
    expect(wrapper.find('.auth-loading').exists()).toBe(false);
    expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(true);
    expect(identityCalls(calls)).toHaveLength(2);
  });

  it('卸载后的迟到完成不改变已持久化的用户名，也不触发会话过期', async () => {
    const expired = recordAuthExpired();
    try {
      const pending = deferred();
      const { wrapper, calls } = await mountRealApp({ [`GET ${IDENTITY_URL}`]: () => pending.promise });
      localStorage.setItem('crf_last_username', 'kept-owner');
      const token = localStorage.getItem('crf_token');

      wrapper.unmount();
      pending.resolve(identityResponse({ body: { username: 'late-admin', is_admin: true } }));
      await settle();

      expect(localStorage.getItem('crf_last_username')).toBe('kept-owner');
      expect(localStorage.getItem('crf_token')).toBe(token);
      expect(expired.events).toEqual([]);
      expect(identityCalls(calls)).toHaveLength(1);
    } finally {
      expired.stop();
    }
  });

  it('令牌被移除后迟到的维护 503 不显示维护保留屏', async () => {
    const expired = recordAuthExpired();
    try {
      const pending = deferred();
      const { wrapper, calls } = await mountRealApp({ [`GET ${IDENTITY_URL}`]: () => pending.promise });

      localStorage.removeItem('crf_token');
      pending.resolve(maintenance('recovery_blocked'));
      await settle();

      expect(wrapper.findComponent(LoginView).exists()).toBe(true);
      expect(holdRegion(wrapper).exists()).toBe(false);
      expect(localStorage.getItem('crf_token')).toBeNull();
      expect(expired.events).toEqual([]);
      expect(identityCalls(calls)).toHaveLength(1);
    } finally {
      expired.stop();
    }
  });

  it('令牌被替换后迟到的普通失败不清除新令牌，只保持中立', async () => {
    const expired = recordAuthExpired();
    try {
      const pending = deferred();
      const { wrapper, calls } = await mountRealApp({ [`GET ${IDENTITY_URL}`]: () => pending.promise });

      const replacement = `${fakeJwt()}-replacement`;
      localStorage.setItem('crf_token', replacement);
      pending.resolve(identityResponse({ status: 500, body: { detail: '服务器错误' } }));
      await settle();

      expect(localStorage.getItem('crf_token')).toBe(replacement);
      expect(expired.events).toEqual([]);
      expect(wrapper.findComponent(LoginView).exists()).toBe(false);
      expect(workspaceVisible(wrapper)).toBe(false);
      expect(holdRegion(wrapper).text()).toContain('登录状态已变化');
      expect(identityCalls(calls)).toHaveLength(1);
    } finally {
      expired.stop();
    }
  });

  it('旧普通用户回复迟到不得替换已进入的管理工作区', async () => {
    const previous = deferred();
    const current = deferred();
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: identityRoute(
        () => previous.promise,
        () => current.promise,
      ),
      'GET /api/admin/users': () => identityResponse({ body: [] }),
      'GET /api/projects': () => identityResponse({ body: [CURRENT_PROJECT] }),
    });

    await reloginAs(wrapper);
    current.resolve(identityResponse({ body: { username: 'root', is_admin: true } }));
    await settle();
    expect(wrapper.find('.admin-shell').exists()).toBe(true);

    previous.resolve(identityResponse({ body: { username: 'old-owner', is_admin: false } }));
    await settle();

    expect(wrapper.find('.admin-shell').exists()).toBe(true);
    expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(false);
    expect(callsTo(calls, '/api/projects')).toHaveLength(0);
    expect(localStorage.getItem('crf_last_username')).toBe('root');
  });
});

describe('启动身份校验 · 项目列表归属', () => {
  it.each(['启动', '重新检查', '登录', '改登管理员', '旧读取失败'])(
    '%s：旧请求收尾不能影响已登录的新账号',
    async (entry) => {
      const oldList = deferred();
      const admin = entry === '改登管理员';
      const firstCheck = () => identityResponse({ body: OWNER });
      const { wrapper, calls } = await mountRealApp(
        {
          [`GET ${IDENTITY_URL}`]: identityRoute(
            ...(entry === '重新检查' ? [() => maintenance('recovery_blocked')] : []),
            firstCheck,
            () => identityResponse({ body: { username: 'second', is_admin: admin } }),
          ),
          'GET /api/projects': identityRoute(
            () => oldList.promise,
            () => identityResponse({ body: [CURRENT_PROJECT] }),
          ),
          'GET /api/admin/users': () => identityResponse({ body: [] }),
        },
        { token: entry !== '登录' },
      );
      if (entry === '登录') {
        localStorage.setItem('crf_token', fakeJwt());
        wrapper.getComponent(LoginView).vm.$emit('login-success');
      } else if (entry === '重新检查') {
        await buttonByText(wrapper, '重新检查').trigger('click');
      }
      await settle();
      expect(callsTo(calls, '/api/projects')).toHaveLength(1);
      const replacement = await reloginAs(wrapper);
      const expectedNames = admin ? [] : [CURRENT_PROJECT.name];
      expect(projectNames(wrapper)).toEqual(expectedNames);

      if (entry === '旧读取失败') oldList.reject(new Error('旧项目请求中断'));
      else oldList.resolve(identityResponse({ body: [PREVIOUS_PROJECT] }));
      await settle();

      expect(projectNames(wrapper)).toEqual(expectedNames);
      expect(wrapper.find('.admin-shell').exists()).toBe(admin);
      expect(localStorage.getItem('crf_token')).toBe(replacement);
      expect(localStorage.getItem('crf_last_username')).toBe('second');
      expect(identityCalls(calls)).toHaveLength(entry === '重新检查' ? 3 : 2);
      expect(callsTo(calls, '/api/projects')).toHaveLength(admin ? 1 : 2);
    },
  );

  it.each(['启动', '登录'])('%s：项目读取期间替换会话时不展示旧项目', async (entry) => {
    const pending = deferred();
    const { wrapper } = await mountRealApp(
      {
        [`GET ${IDENTITY_URL}`]: () => identityResponse({ body: OWNER }),
        'GET /api/projects': () => pending.promise,
      },
      { token: entry === '启动' },
    );
    if (entry === '登录') await reloginAs(wrapper);
    const next = `${fakeJwt()}-changed`;
    localStorage.setItem('crf_token', next);
    pending.resolve(identityResponse({ body: [PREVIOUS_PROJECT] }));
    await settle();
    expect(workspaceVisible(wrapper)).toBe(false);
    expect(holdRegion(wrapper).text()).toContain('登录状态已变化');
    expect(localStorage.getItem('crf_token')).toBe(next);
    expect(wrapper.find('.auth-loading').exists()).toBe(false);
  });

  it('普通用户登录完成后仍可在同一会话刷新项目', async () => {
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: () => identityResponse({ body: OWNER }),
      'GET /api/projects': identityRoute(
        () => identityResponse({ body: [PREVIOUS_PROJECT] }),
        () => identityResponse({ body: [CURRENT_PROJECT] }),
      ),
    });
    expect(projectNames(wrapper)).toEqual([PREVIOUS_PROJECT.name]);
    await wrapper.get('[aria-label="刷新数据"]').trigger('click');
    await settle();
    expect(projectNames(wrapper)).toEqual([CURRENT_PROJECT.name]);
    expect(callsTo(calls, '/api/projects')).toHaveLength(2);
  });

  it('当前会话项目刷新失败时保留已有列表并向调用方报告错误', async () => {
    const { ElMessage } = await import('element-plus');
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: () => identityResponse({ body: OWNER }),
      'GET /api/projects': identityRoute(
        () => identityResponse({ body: [CURRENT_PROJECT] }),
        () => identityResponse({ status: 500, body: { detail: '读取列表失败' } }),
      ),
      [`POST /api/projects/${CURRENT_PROJECT.id}/copy`]: () => identityResponse({ body: PREVIOUS_PROJECT }),
    });
    await wrapper.get('[aria-label="复制项目"]').trigger('click');
    await settle();
    expect(callsTo(calls, '/api/projects')).toHaveLength(2);
    expect(projectNames(wrapper)).toEqual([CURRENT_PROJECT.name]);
    expect(ElMessage.error).toHaveBeenCalledWith('项目复制失败: 读取列表失败');
    expect(ElMessage.success).not.toHaveBeenCalled();
  });

  it.each([401, 500, 503])('过期后已重新登录，旧身份检查返回 %i 不改变新会话', async (status) => {
    const previous = deferred();
    const { wrapper, calls } = await mountRealApp({
      [`GET ${IDENTITY_URL}`]: identityRoute(
        () => previous.promise,
        () => identityResponse({ body: OWNER }),
      ),
      'GET /api/projects': () => identityResponse({ body: [CURRENT_PROJECT] }),
    });
    const replacement = await reloginAs(wrapper);
    previous.resolve(identityResponse({ status, body: { code: 'recovery_blocked' } }));
    await settle();
    expect(projectNames(wrapper)).toEqual([CURRENT_PROJECT.name]);
    expect(localStorage.getItem('crf_token')).toBe(replacement);
    expect(holdRegion(wrapper).exists()).toBe(false);
    expect(identityCalls(calls)).toHaveLength(2);
  });
});

it('另一标签页续期后普通刷新可以更新列表，续期前发出的迟到回复不能覆盖它', async () => {
  const earlier = deferred();
  const { wrapper, calls } = await mountRealApp({
    [`GET ${IDENTITY_URL}`]: () => identityResponse({ body: OWNER }),
    'GET /api/projects': identityRoute(
      () => identityResponse({ body: [] }),
      () => earlier.promise,
      () => identityResponse({ body: [CURRENT_PROJECT] }),
    ),
  });
  const refresh = wrapper.get('[aria-label="刷新数据"]');
  await refresh.trigger('click');
  expect(callsTo(calls, '/api/projects')).toHaveLength(2);

  const renewed = `${fakeJwt()}-renewed`;
  localStorage.setItem('crf_token', renewed);
  await refresh.trigger('click');
  await settle();
  const afterRenewal = projectNames(wrapper);
  earlier.resolve(identityResponse({ body: [PREVIOUS_PROJECT] }));
  await settle();

  expect(afterRenewal).toEqual([CURRENT_PROJECT.name]);
  expect(projectNames(wrapper)).toEqual([CURRENT_PROJECT.name]);
  expect(localStorage.getItem('crf_token')).toBe(renewed);
  expect(callsTo(calls, '/api/projects')).toHaveLength(3);
  expect(identityCalls(calls)).toHaveLength(1);
});
