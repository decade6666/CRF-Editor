// E1 手动刷新项目列表：真实 App + 真实 useApi + 合成 fetch（不替换 App/useApi，不使用真实服务）。
// 仅在项目列表结果确为当前读取并已安装后提示：已选项目只确认列表已更新，未选项目沿用原提示；
// 维护 503 与其他当前失败使用固定安全文案；过期、被取代、切换选择/会话/登录或卸载后的回复静默忽略。
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { ElMessage } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import LoginView from '../../src/components/LoginView.vue';
import FieldsTab from '../../src/components/FieldsTab.vue';
import App from '../../src/App.vue';
import { PROJECTS, buttonByText, deferred, fakeJwt, openSettings, settle } from './appTestHarness.js';

const OWNER = { username: 'synthetic', is_admin: false };
const MAINTENANCE_MESSAGE = '服务正在维护，项目列表暂未刷新，请稍后手动重试';
const GENERIC_MESSAGE = '项目列表刷新失败，请稍后手动重试';
const LIST_UPDATED = '项目列表已更新';
const DATA_REFRESHED = '数据已刷新';
const DESIGN_REVISION_HEADER = { 'X-CRF-Design-Revision': '"opaque-project-state:original"' };

function projectRow(id, name) {
  return { id, name, version: '1.0', db_type: '其他' };
}

function jsonResponse(body, { status = 200, headers = {} } = {}) {
  return new Response(JSON.stringify(body), { status, headers });
}

function maintenanceResponse(code) {
  return jsonResponse({ code, detail: 'SYNTHETIC_DETAIL' }, { status: 503 });
}

function defaultFetchResponse(url, method) {
  if (url === '/api/organization-presets') return jsonResponse([]);
  if (/^\/api\/projects\/\d+$/.test(url)) {
    const id = Number(url.split('/').pop());
    const project = PROJECTS.find((item) => item.id === id) ?? projectRow(id, `项目${id}`);
    return jsonResponse(project, { headers: DESIGN_REVISION_HEADER });
  }
  if (/^\/api\/projects\/\d+\/(field-definitions|codelists|units)$/.test(url)) {
    return jsonResponse([], { headers: DESIGN_REVISION_HEADER });
  }
  throw new Error(`未脚本化 fetch: ${method} ${url}`);
}

async function mountPage({
  initial = [projectRow(5, '原项目')],
  select = false,
  listReplies = [],
  routes = {},
  editMode = false,
} = {}) {
  api.clearAllCache();
  localStorage.setItem('crf_token', fakeJwt());
  if (editMode) localStorage.setItem('crf_edit_mode', 'true');
  const calls = [];
  let startupListRead = false;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init = {}) => {
    const method = init.method || 'GET';
    const target = String(url);
    calls.push(`${method} ${target}`);
    const override = routes[`${method} ${target}`] ?? routes[target];
    if (method === 'GET' && target === '/api/auth/me') return jsonResponse(OWNER);
    if (method === 'GET' && target === '/api/projects') {
      if (!startupListRead) {
        startupListRead = true;
        return jsonResponse(initial);
      }
      const next = listReplies.shift();
      if (next) return next();
      const waiting = deferred();
      return waiting.promise;
    }
    if (override) return override();
    return defaultFetchResponse(target, method);
  });
  const wrapper = mount(App, { global: { stubs: { WordImportDialog: true } } });
  await settle();
  if (select) {
    await wrapper.get('.project-select-btn').trigger('click');
    await settle();
  }
  return { wrapper, calls };
}

async function clickRefresh(wrapper) {
  await wrapper.get('[aria-label="刷新数据"]').trigger('click');
  await settle();
}

function projectNames(wrapper) {
  return wrapper.findAll('.project-item-name').map((node) => node.text());
}

function activeProjectName(wrapper) {
  const item = wrapper.find('.project-item.active .project-item-name');
  return item.exists() ? item.text() : null;
}

const successMessages = () => ElMessage.success.mock.calls.map(([message]) => message);
const errorMessages = () => ElMessage.error.mock.calls.map(([message]) => message);

function recordAuthExpired() {
  const events = [];
  const listener = () => events.push('expired');
  window.addEventListener('crf:auth-expired', listener);
  return { events, stop: () => window.removeEventListener('crf:auth-expired', listener) };
}

async function expectNoAutomaticRetry(calls, listReads) {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  await vi.advanceTimersByTimeAsync(60000);
  await settle();
  expect(calls.filter((call) => call === 'GET /api/projects')).toHaveLength(listReads);
}

const lateOutcomes = [
  ['成功', () => jsonResponse([projectRow(5, '迟到结果')])],
  ['维护失败', () => maintenanceResponse('recovery_blocked')],
];

beforeEach(() => {
  api.clearAllCache();
  localStorage.clear();
});

describe('手动刷新项目列表 · 成功与同步顺序', () => {
  it('启动读取加载项目列表且不显示刷新提示', async () => {
    const { wrapper } = await mountPage({ initial: [projectRow(5, '原项目')] });

    expect(projectNames(wrapper)).toEqual(['原项目']);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
  });

  it('点击刷新先同步清空缓存，列表返回前不提示，未选项目成功只提示数据已刷新一次', async () => {
    const reply = deferred();
    const clearBeforeFetch = [];
    const originalClear = api.clearAllCache;
    const { wrapper, calls } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => reply.promise],
    });
    const clearSpy = vi.spyOn(api, 'clearAllCache').mockImplementation(() => {
      clearBeforeFetch.push(calls.length);
      originalClear.call(api);
    });
    const callsBefore = calls.length;

    await clickRefresh(wrapper);

    expect(clearSpy).toHaveBeenCalledTimes(1);
    expect(clearBeforeFetch).toEqual([callsBefore]);
    expect(calls.filter((call) => call === 'GET /api/projects')).toHaveLength(2);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
    expect(projectNames(wrapper)).toEqual(['原项目']);

    reply.resolve(jsonResponse([projectRow(5, '新项目')]));
    await settle();

    expect(projectNames(wrapper)).toEqual(['新项目']);
    expect(activeProjectName(wrapper)).toBeNull();
    expect(successMessages()).toEqual([DATA_REFRESHED]);
    expect(errorMessages()).toEqual([]);
    expect(localStorage.getItem('crf_token')).toBeTruthy();
  });

  it('已选项目成功只提示项目列表已更新，同 id 新行仍保持选中', async () => {
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      select: true,
      listReplies: [() => jsonResponse([projectRow(5, '新名字')])],
    });

    await clickRefresh(wrapper);

    expect(projectNames(wrapper)).toEqual(['新名字']);
    expect(activeProjectName(wrapper)).toBe('新名字');
    expect(wrapper.get('.project-item.active .project-select-btn').attributes('aria-current')).toBe('true');
    expect(successMessages()).toEqual([LIST_UPDATED]);
    expect(successMessages()).not.toContain(DATA_REFRESHED);
    expect(errorMessages()).toEqual([]);
  });
});

describe('手动刷新项目列表 · 当前失败与 401', () => {
  const failureCases = [
    ['维护恢复中 503', () => maintenanceResponse('recovery_in_progress'), MAINTENANCE_MESSAGE],
    ['维护阻塞 503', () => maintenanceResponse('recovery_blocked'), MAINTENANCE_MESSAGE],
    ['普通 500', () => jsonResponse({ detail: 'SYNTHETIC_DETAIL' }, { status: 500 }), GENERIC_MESSAGE],
    [
      '未编码 503',
      () => jsonResponse({ code: 'SERVICE_GLITCH', detail: 'SYNTHETIC_DETAIL' }, { status: 503 }),
      GENERIC_MESSAGE,
    ],
    ['传输失败', () => Promise.reject(new Error('SYNTHETIC_DETAIL')), GENERIC_MESSAGE],
  ];

  it.each(failureCases)('%s：固定安全提示一次，保留列表、选择、令牌且不自动重试', async (_label, reply, expected) => {
    const { wrapper, calls } = await mountPage({
      initial: [projectRow(5, '原项目')],
      select: true,
      listReplies: [reply],
    });
    const callsBefore = calls.length;

    await clickRefresh(wrapper);

    expect(calls.slice(callsBefore)).toEqual(['GET /api/projects']);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([expected]);
    expect(errorMessages().join('')).not.toContain('SYNTHETIC_DETAIL');
    expect(errorMessages().join('')).not.toContain('recovery_');
    expect(projectNames(wrapper)).toEqual(['原项目']);
    expect(activeProjectName(wrapper)).toBe('原项目');
    expect(localStorage.getItem('crf_token')).toBeTruthy();
    await expectNoAutomaticRetry(calls, 2);
    expect(errorMessages()).toEqual([expected]);
  });

  it('当前 401 只走既有会话过期流程，不显示刷新成功或失败提示', async () => {
    const expired = recordAuthExpired();
    try {
      const { wrapper, calls } = await mountPage({
        initial: [projectRow(5, '原项目')],
        select: true,
        listReplies: [() => jsonResponse({ detail: '未授权' }, { status: 401 })],
      });

      await clickRefresh(wrapper);

      expect(expired.events).toEqual(['expired']);
      expect(localStorage.getItem('crf_token')).toBeNull();
      expect(wrapper.findComponent(LoginView).exists()).toBe(true);
      expect(successMessages()).toEqual([]);
      expect(errorMessages()).toEqual([]);
      await expectNoAutomaticRetry(calls, 2);
    } finally {
      expired.stop();
    }
  });
});

describe('手动刷新项目列表 · 重叠点击与同会话续期', () => {
  it.each([
    ['成功', () => jsonResponse([projectRow(5, '旧结果')]), '旧结果'],
    ['维护', () => maintenanceResponse('recovery_blocked'), '旧结果'],
  ])('较新的点击成功后，较早点击的迟到%s不覆盖列表也不提示', async (_label, olderReply, olderName) => {
    const older = deferred();
    const newer = deferred();
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => older.promise, () => newer.promise],
    });

    await clickRefresh(wrapper);
    await clickRefresh(wrapper);
    newer.resolve(jsonResponse([projectRow(5, '新结果')]));
    await settle();
    older.resolve(olderReply());
    await settle();

    expect(projectNames(wrapper)).toEqual(['新结果']);
    expect(projectNames(wrapper)).not.toContain(olderName);
    expect(successMessages()).toEqual([DATA_REFRESHED]);
    expect(errorMessages()).toEqual([]);
  });

  it('较新的点击失败后，较早点击的迟到成功不覆盖原列表也不提示', async () => {
    const older = deferred();
    const newer = deferred();
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => older.promise, () => newer.promise],
    });

    await clickRefresh(wrapper);
    await clickRefresh(wrapper);
    newer.resolve(maintenanceResponse('recovery_in_progress'));
    await settle();
    older.resolve(jsonResponse([projectRow(5, '旧结果')]));
    await settle();

    expect(projectNames(wrapper)).toEqual(['原项目']);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([MAINTENANCE_MESSAGE]);
  });

  it('同一响应内令牌续期仍属于当前会话，列表成功安装并提示一次', async () => {
    const renewed = `${fakeJwt()}-renewed`;
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => jsonResponse([projectRow(5, '新项目')], { headers: { 'X-Refreshed-Token': renewed } })],
    });

    await clickRefresh(wrapper);

    expect(localStorage.getItem('crf_token')).toBe(renewed);
    expect(projectNames(wrapper)).toEqual(['新项目']);
    expect(successMessages()).toEqual([DATA_REFRESHED]);
    expect(errorMessages()).toEqual([]);
  });

  it('其他标签页续期后再次刷新成功，续期前发出的迟到回复静默忽略', async () => {
    const earlier = deferred();
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => earlier.promise, () => jsonResponse([projectRow(5, '续期后')])],
    });

    await clickRefresh(wrapper);
    const renewed = `${fakeJwt()}-renewed`;
    localStorage.setItem('crf_token', renewed);
    await clickRefresh(wrapper);
    expect(successMessages()).toEqual([DATA_REFRESHED]);
    expect(projectNames(wrapper)).toEqual(['续期后']);

    earlier.resolve(jsonResponse([projectRow(5, '续期前迟到')]));
    await settle();

    expect(projectNames(wrapper)).toEqual(['续期后']);
    expect(successMessages()).toEqual([DATA_REFRESHED]);
    expect(errorMessages()).toEqual([]);
    expect(localStorage.getItem('crf_token')).toBe(renewed);
  });
});

describe('手动刷新项目列表 · 生命周期与选择变化后的迟到回复', () => {
  it.each(lateOutcomes)('会话过期并重新登录后，旧手动刷新的迟到%s不覆盖新列表也不提示', async (_label, lateReply) => {
    const stale = deferred();
    const { wrapper, calls } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => stale.promise, () => jsonResponse([projectRow(5, '重登后')])],
    });

    await clickRefresh(wrapper);
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    await settle();
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);
    const replacement = `${fakeJwt()}-second`;
    localStorage.setItem('crf_token', replacement);
    wrapper.getComponent(LoginView).vm.$emit('login-success');
    await settle();
    expect(projectNames(wrapper)).toEqual(['重登后']);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);

    stale.resolve(lateReply());
    await settle();

    expect(projectNames(wrapper)).toEqual(['重登后']);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
    expect(localStorage.getItem('crf_token')).toBe(replacement);
    expect(wrapper.findComponent(LoginView).exists()).toBe(false);
    expect(calls.filter((call) => call === 'GET /api/projects')).toHaveLength(3);
  });

  it.each(lateOutcomes)('本地退出登录后，迟到的手动刷新%s不安装也不提示', async (_label, lateReply) => {
    const pending = deferred();
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => pending.promise],
    });

    await clickRefresh(wrapper);
    const settings = await openSettings(wrapper);
    await buttonByText(settings, '退出登录').trigger('click');
    await settle();
    expect(successMessages()).toEqual(['已退出登录']);
    expect(errorMessages()).toEqual([]);
    expect(localStorage.getItem('crf_token')).toBeNull();
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);

    pending.resolve(lateReply());
    await settle();

    expect(successMessages()).toEqual(['已退出登录']);
    expect(errorMessages()).toEqual([]);
    expect(localStorage.getItem('crf_token')).toBeNull();
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);
  });

  it.each(lateOutcomes)('组件卸载后，迟到的手动刷新%s不安装也不提示', async (_label, lateReply) => {
    const pending = deferred();
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => pending.promise],
    });

    await clickRefresh(wrapper);
    wrapper.unmount();
    pending.resolve(lateReply());
    await settle();

    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
  });

  it.each(lateOutcomes)('会话令牌被替换后，迟到的手动刷新%s不安装也不提示', async (_label, lateReply) => {
    const pending = deferred();
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => pending.promise],
    });

    await clickRefresh(wrapper);
    const replacement = `${fakeJwt()}-changed`;
    localStorage.setItem('crf_token', replacement);
    pending.resolve(lateReply());
    await settle();

    expect(projectNames(wrapper)).toEqual(['原项目']);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
    expect(localStorage.getItem('crf_token')).toBe(replacement);
  });

  it.each(lateOutcomes)('等待期间切换选中项目后，迟到的手动刷新%s不覆盖列表也不提示', async (_label, lateReply) => {
    const pending = deferred();
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目'), projectRow(7, '另一项目')],
      select: true,
      listReplies: [() => pending.promise],
    });

    await clickRefresh(wrapper);
    await wrapper.findAll('.project-select-btn')[1].trigger('click');
    await settle();
    expect(activeProjectName(wrapper)).toBe('另一项目');

    pending.resolve(lateReply());
    await settle();

    expect(projectNames(wrapper)).toEqual(['原项目', '另一项目']);
    expect(activeProjectName(wrapper)).toBe('另一项目');
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
  });
});

describe('手动刷新项目列表 · 非手动调用方', () => {
  it('非手动读取失败仍向调用方抛出错误，不显示刷新提示', async () => {
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => maintenanceResponse('recovery_blocked')],
    });

    const pending = wrapper.vm.loadProjects();
    await expect(pending).rejects.toMatchObject({ status: 503, code: 'recovery_blocked' });

    expect(projectNames(wrapper)).toEqual(['原项目']);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
  });

  it('较新的手动刷新失败不会丢弃较早非手动读取的有效列表', async () => {
    const olderNonManual = deferred();
    const manual = deferred();
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => olderNonManual.promise, () => manual.promise],
    });

    const nonManualRead = wrapper.vm.loadProjects();
    await clickRefresh(wrapper);
    manual.resolve(maintenanceResponse('recovery_in_progress'));
    await settle();
    expect(errorMessages()).toEqual([MAINTENANCE_MESSAGE]);
    expect(projectNames(wrapper)).toEqual(['原项目']);

    olderNonManual.resolve(jsonResponse([projectRow(5, '非手动新列表')]));
    await nonManualRead;
    await settle();

    expect(projectNames(wrapper)).toEqual(['非手动新列表']);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([MAINTENANCE_MESSAGE]);
  });

  it('较新的手动刷新成功后，较早非手动读取的迟到成功不覆盖列表', async () => {
    const olderNonManual = deferred();
    const manual = deferred();
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => olderNonManual.promise, () => manual.promise],
    });

    const nonManualRead = wrapper.vm.loadProjects();
    await clickRefresh(wrapper);
    manual.resolve(jsonResponse([projectRow(5, '手动新列表')]));
    await settle();
    expect(projectNames(wrapper)).toEqual(['手动新列表']);
    expect(successMessages()).toEqual([DATA_REFRESHED]);

    olderNonManual.resolve(jsonResponse([projectRow(5, '非手动旧列表')]));
    await nonManualRead;
    await settle();

    expect(projectNames(wrapper)).toEqual(['手动新列表']);
    expect(successMessages()).toEqual([DATA_REFRESHED]);
    expect(errorMessages()).toEqual([]);
  });

  it.each(lateOutcomes)('手动刷新后其他调用方读取成功，迟到的手动%s不安装也不提示', async (_label, lateReply) => {
    const manual = deferred();
    const other = deferred();
    const { wrapper } = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies: [() => manual.promise, () => other.promise],
    });

    await clickRefresh(wrapper);
    const otherRead = wrapper.vm.loadProjects();
    other.resolve(jsonResponse([projectRow(5, '其他读取结果')]));
    await otherRead;
    await settle();
    expect(projectNames(wrapper)).toEqual(['其他读取结果']);

    manual.resolve(lateReply());
    await settle();

    expect(projectNames(wrapper)).toEqual(['其他读取结果']);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
  });
});

describe('手动刷新项目列表 · 真实字段草稿与刷新信号', () => {
  async function mountDirtyField({ listReplies = [], fieldOverride = null } = {}) {
    const routes = fieldOverride ? { '/api/projects/5/field-definitions': fieldOverride } : {};
    const page = await mountPage({
      initial: [projectRow(5, '原项目')],
      listReplies,
      routes,
      editMode: true,
    });
    const { wrapper, calls } = page;
    await wrapper.get('.project-select-btn').trigger('click');
    await settle();
    await wrapper.get('#tab-fields').trigger('click');
    await settle();
    const fields = wrapper.getComponent(FieldsTab);
    await fields.get('[aria-label="新增字段"]').trigger('click');
    await settle();
    const draftInput = () =>
      wrapper
        .getComponent(FieldsTab)
        .findAll('.el-form-item')
        .find((node) => node.find('.el-form-item__label').text() === '标签')
        .get('input');
    await draftInput().setValue('未保存输入');
    await settle();
    return { wrapper, calls, draftInput };
  }

  const FIELD_REFRESH_URLS = [
    'GET /api/projects',
    'GET /api/projects/5/codelists',
    'GET /api/projects/5/field-definitions',
    'GET /api/projects/5/units',
  ].sort();

  it('列表读取等待期间先广播字段重载且保留未保存输入，列表成功后只提示项目列表已更新', async () => {
    const listReply = deferred();
    const { wrapper, calls, draftInput } = await mountDirtyField({ listReplies: [() => listReply.promise] });
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
    const start = calls.length;

    await wrapper.get('[aria-label="刷新数据"]').trigger('click');
    await settle();

    expect(calls.slice(start).sort()).toEqual(FIELD_REFRESH_URLS);
    expect(calls.slice(start).every((call) => call.startsWith('GET '))).toBe(true);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
    expect(draftInput().element.value).toBe('未保存输入');
    expect(activeProjectName(wrapper)).toBe('原项目');
    expect(wrapper.get('.el-tabs__item.is-active').text()).toBe('字段');

    listReply.resolve(jsonResponse([projectRow(5, '新项目')]));
    await settle();

    expect(projectNames(wrapper)).toEqual(['新项目']);
    expect(activeProjectName(wrapper)).toBe('新项目');
    expect(successMessages()).toEqual([LIST_UPDATED]);
    expect(successMessages()).not.toContain(DATA_REFRESHED);
    expect(errorMessages()).toEqual([]);
    expect(draftInput().element.value).toBe('未保存输入');
    expect(wrapper.get('.el-tabs__item.is-active').text()).toBe('字段');
    expect(localStorage.getItem('crf_token')).toBeTruthy();
    expect(calls.slice(start).filter((call) => !call.startsWith('GET '))).toEqual([]);
  });

  it('列表维护失败时只提示固定维护文案一次，草稿、选择与页签保持不变', async () => {
    const { wrapper, calls, draftInput } = await mountDirtyField({
      listReplies: [() => maintenanceResponse('recovery_blocked')],
    });
    const start = calls.length;

    await clickRefresh(wrapper);

    expect(calls.slice(start).sort()).toEqual(FIELD_REFRESH_URLS);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([MAINTENANCE_MESSAGE]);
    expect(errorMessages().join('')).not.toContain('SYNTHETIC_DETAIL');
    expect(projectNames(wrapper)).toEqual(['原项目']);
    expect(activeProjectName(wrapper)).toBe('原项目');
    expect(draftInput().element.value).toBe('未保存输入');
    expect(wrapper.get('.el-tabs__item.is-active').text()).toBe('字段');
    expect(localStorage.getItem('crf_token')).toBeTruthy();
  });

  it('列表成功但字段页读取失败时只确认项目列表已更新，不误报数据已刷新', async () => {
    let fieldReads = 0;
    const { wrapper, calls, draftInput } = await mountDirtyField({
      listReplies: [() => jsonResponse([projectRow(5, '新项目')])],
      fieldOverride: () => {
        fieldReads += 1;
        return fieldReads === 1
          ? jsonResponse([], { headers: DESIGN_REVISION_HEADER })
          : maintenanceResponse('recovery_blocked');
      },
    });
    const start = calls.length;

    await clickRefresh(wrapper);

    expect(calls.slice(start).sort()).toEqual(FIELD_REFRESH_URLS);
    expect(projectNames(wrapper)).toEqual(['新项目']);
    expect(successMessages()).toEqual([LIST_UPDATED]);
    expect(successMessages()).not.toContain(DATA_REFRESHED);
    expect(draftInput().element.value).toBe('未保存输入');
    expect(activeProjectName(wrapper)).toBe('新项目');
    expect(wrapper.get('.el-tabs__item.is-active').text()).toBe('字段');
    expect(localStorage.getItem('crf_token')).toBeTruthy();
  });
});

describe('手动刷新项目列表 · 迟到错误和工作台退出', () => {
  it('错误代码与维护相同但状态为 500 时只提示一般失败', async () => {
    const { wrapper } = await mountPage({
      listReplies: [() => jsonResponse({ code: 'recovery_blocked', detail: 'SYNTHETIC_DETAIL' }, { status: 500 })],
    });
    await clickRefresh(wrapper);
    expect(errorMessages()).toEqual([GENERIC_MESSAGE]);
    expect(successMessages()).toEqual([]);
    expect(projectNames(wrapper)).toEqual(['原项目']);
  });

  it('同一页面的并行读取已续期时，旧令牌的 401 不应提示、退出或替换列表', async () => {
    const pending = deferred();
    const renewed = `${fakeJwt()}-renewed`;
    const { wrapper } = await mountPage({
      listReplies: [() => pending.promise],
      routes: { '/api/organization-presets': () => jsonResponse([], { headers: { 'X-Refreshed-Token': renewed } }) },
    });
    await clickRefresh(wrapper);
    await api.get('/api/organization-presets');
    expect(localStorage.getItem('crf_token')).toBe(renewed);
    pending.resolve(jsonResponse({}, { status: 401 }));
    await settle();
    expect(localStorage.getItem('crf_token')).toBe(renewed);
    expect(projectNames(wrapper)).toEqual(['原项目']);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
  });

  const failures = [
    ['401', (read) => read.resolve(jsonResponse({}, { status: 401 }))],
    ['500', (read) => read.resolve(jsonResponse({ detail: 'SYNTHETIC_DETAIL' }, { status: 500 }))],
    ['断线', (read) => read.reject(new Error('SYNTHETIC_DETAIL'))],
  ];

  it.each(failures)('重登后旧请求的%s不影响新列表和会话', async (_label, fail) => {
    const pending = deferred();
    const { wrapper } = await mountPage({
      listReplies: [() => pending.promise, () => jsonResponse([projectRow(7, '新列表')])],
    });
    await clickRefresh(wrapper);
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    await settle();
    const replacement = `${fakeJwt()}-replacement`;
    localStorage.setItem('crf_token', replacement);
    wrapper.getComponent(LoginView).vm.$emit('login-success');
    await settle();
    expect(projectNames(wrapper)).toEqual(['新列表']);
    fail(pending);
    await settle();
    expect(localStorage.getItem('crf_token')).toBe(replacement);
    expect(projectNames(wrapper)).toEqual(['新列表']);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
  });

  it.each(lateOutcomes)('登录读取切到身份保留屏后，手动刷新%s不得再安装列表或弹出提示', async (_label, reply) => {
    const startup = deferred();
    const manual = deferred();
    const { wrapper, calls } = await mountPage({ listReplies: [() => startup.promise, () => manual.promise] });
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    await settle();
    localStorage.setItem('crf_token', `${fakeJwt()}-login`);
    wrapper.getComponent(LoginView).vm.$emit('login-success');
    await settle();
    localStorage.setItem('crf_token', `${fakeJwt()}-changed`);
    await clickRefresh(wrapper);
    expect(calls.filter((call) => call === 'GET /api/projects')).toHaveLength(3);
    startup.resolve(jsonResponse([]));
    await settle();
    expect(wrapper.get('.recovery-hold').text()).toContain('登录状态已变化');
    manual.resolve(reply());
    await settle();
    expect(wrapper.find('[aria-label="刷新数据"]').exists()).toBe(false);
    expect(wrapper.vm.projects).toEqual([]);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
  });

  it('组件卸载后不再安装成功的列表', async () => {
    const pending = deferred();
    const { wrapper } = await mountPage({ listReplies: [() => pending.promise] });
    await clickRefresh(wrapper);
    const vm = wrapper.vm;
    const prior = vm.projects;
    expect(prior[0].name).toBe('原项目');
    wrapper.unmount();
    pending.resolve(jsonResponse([projectRow(5, '已离开工作台')]));
    await settle();
    expect(vm.projects).toBe(prior);
    expect(successMessages()).toEqual([]);
    expect(errorMessages()).toEqual([]);
  });
});
