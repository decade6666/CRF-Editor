// E09a 普通工作区维护保护：真实 App + 真实 useApi + 合成 fetch（不替换 App/useApi，不使用真实服务）。
// 精确维护 503 暂停已挂载工作区的新写入、刷新与项目切换；原生模态对话框保留草稿，
// 只允许手动身份检查或带内联确认的退出；真实 401 仍走既有登录过期流程。
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { ElMessage } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import LoginView from '../../src/components/LoginView.vue';
import FieldsTab from '../../src/components/FieldsTab.vue';
import App from '../../src/App.vue';
import { chooseFiles, deferred, fakeJwt, openSettings, settle } from './appTestHarness.js';

const OWNER = { username: 'synthetic', is_admin: false };
const REV1 = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r1"';
const REV2 = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r2"';
const PROJECT = { id: 5, name: '原项目', version: '1.0', db_type: '其他' };
const OTHER_PROJECT = { id: 7, name: '另一项目', version: '1.0', db_type: '其他' };
const STORED_FIELD = {
  id: 31,
  variable_name: 'HEIGHT',
  label: 'stored',
  field_type: '文本',
  integer_digits: null,
  decimal_digits: null,
  date_format: null,
  checkbox_label: null,
  codelist_id: null,
  unit_id: null,
  order_index: 1,
  is_log_row: 0,
  codelist: null,
  unit: null,
};
const EDIT_RELOAD_FAILED = '字段已保存，但列表刷新失败，请刷新后核对，勿重复提交';
const CREATE_RELOAD_FAILED = '字段已新增，但列表刷新失败，请刷新后核对，勿重复提交';
const SYNTHETIC_DETAIL = 'SYNTHETIC_DETAIL';

function jsonResponse(body, { status = 200, headers = {} } = {}) {
  return new Response(JSON.stringify(body), { status, headers });
}

function maintenanceResponse(code) {
  return jsonResponse({ code, detail: SYNTHETIC_DETAIL }, { status: 503 });
}

function createServer({ projects = [PROJECT, OTHER_PROJECT] } = {}) {
  const state = {
    calls: [],
    meCalls: 0,
    me: () => jsonResponse(OWNER),
    projectList: projects,
    fieldDefinitionsFail: false,
    failFieldReadsAfterWrite: false,
    listMaintenance: null,
    syntheticGetMaintenance: null,
    fields: [STORED_FIELD],
    writes: [],
  };
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init = {}) => {
    const method = init.method || 'GET';
    const target = String(url);
    const key = `${method} ${target}`;
    state.calls.push(key);
    if (method === 'GET' && target === '/api/auth/me') {
      state.meCalls += 1;
      return state.me(init);
    }
    if (method === 'GET' && target === '/api/organization-presets') return jsonResponse([]);
    if (method === 'GET' && target === '/api/admin/users') return jsonResponse([]);
    if (method === 'GET' && target === '/api/projects') {
      if (state.listMaintenance) return maintenanceResponse(state.listMaintenance);
      return jsonResponse(state.projectList);
    }
    if (method === 'GET' && /^\/api\/projects\/\d+$/.test(target)) {
      const id = Number(target.split('/').pop());
      const project = state.projectList.find((item) => item.id === id) ?? PROJECT;
      return jsonResponse(project, { headers: { 'X-CRF-Design-Revision': REV1 } });
    }
    if (method === 'GET' && target === '/api/projects/5/field-definitions') {
      if (state.fieldDefinitionsFail || state.failFieldReadsAfterWrite) {
        return maintenanceResponse('recovery_blocked');
      }
      return jsonResponse(state.fields, { headers: { 'X-CRF-Design-Revision': REV1 } });
    }
    if (method === 'GET' && (target === '/api/projects/5/codelists' || target === '/api/projects/5/units')) {
      return jsonResponse([], { headers: { 'X-CRF-Design-Revision': REV1 } });
    }
    if (method === 'GET' && target === '/api/field-definitions/31/references') return jsonResponse([]);
    if (method === 'GET' && target === '/api/synthetic') {
      if (state.syntheticGetMaintenance) return maintenanceResponse(state.syntheticGetMaintenance);
      return jsonResponse({ ok: true });
    }
    if (method === 'PUT' && target === '/api/projects/5/field-definitions/31') {
      const body = JSON.parse(init.body);
      state.writes.push(['PUT', target, body]);
      state.failFieldReadsAfterWrite = true;
      return jsonResponse({ ...STORED_FIELD, ...body }, { headers: { 'X-CRF-Design-Revision': REV2 } });
    }
    if (method === 'POST' && target === '/api/projects/5/field-definitions') {
      const body = JSON.parse(init.body);
      state.writes.push(['POST', target, body]);
      state.failFieldReadsAfterWrite = true;
      return jsonResponse({ ...body, id: 99, order_index: 2 }, { headers: { 'X-CRF-Design-Revision': REV2 } });
    }
    if (method === 'POST' && target === '/api/synthetic') {
      state.writes.push(['POST', target]);
      return jsonResponse({ ok: true });
    }
    if (method === 'PUT' && target === '/api/synthetic') {
      state.writes.push(['PUT', target]);
      return jsonResponse({ ok: true });
    }
    if (method === 'PATCH' && target === '/api/synthetic') {
      state.writes.push(['PATCH', target]);
      return jsonResponse({ ok: true });
    }
    if (method === 'DELETE' && target === '/api/synthetic') {
      state.writes.push(['DELETE', target]);
      return jsonResponse(null, { status: 204 });
    }
    throw new Error(`未脚本化 fetch: ${key}`);
  });
  return state;
}

async function mountWorkspace({ state = createServer(), token = true } = {}) {
  api.clearAllCache();
  if (token) localStorage.setItem('crf_token', fakeJwt());
  localStorage.setItem('crf_edit_mode', 'true');
  const wrapper = mount(App, { attachTo: document.body, global: { stubs: { WordImportDialog: true } } });
  await settle();
  await settle();
  return { wrapper, state };
}

function maintenanceDialog() {
  return document.querySelector('dialog.recovery-maintenance-dialog');
}

function dialogText() {
  return maintenanceDialog()?.textContent || '';
}

function dialogButton(text) {
  const dialog = maintenanceDialog();
  expect(dialog, '应显示原生维护对话框').toBeTruthy();
  const button = [...dialog.querySelectorAll('button')].find((node) => node.textContent.trim() === text);
  expect(button, `对话框应渲染按钮「${text}」`).toBeTruthy();
  return button;
}

async function clickDialogButton(text) {
  dialogButton(text).click();
  await settle();
  await settle();
}

async function beginCheck() {
  await clickDialogButton('重新检查');
  expect(dialogText()).toContain('登录');
  expect(dialogText()).toContain('未保存');
}

async function confirmCheck() {
  await clickDialogButton('确认检查');
}

async function expectMaintenanceDialogOpen() {
  await settle();
  await settle();
  const dialog = maintenanceDialog();
  expect(dialog, '应显示原生维护对话框').toBeTruthy();
  expect(dialog.open, '原生对话框应以模态方式打开').toBe(true);
  expect(dialog).toBeInstanceOf(HTMLDialogElement);
  expect(dialog.getAttribute('aria-modal')).toBe('true');
  const titleId = dialog.getAttribute('aria-labelledby');
  const descId = dialog.getAttribute('aria-describedby');
  expect(titleId && dialog.querySelector(`#${titleId}`)?.textContent).toBeTruthy();
  expect(descId && dialog.querySelector(`#${descId}`)?.textContent).toBeTruthy();
  expect(dialogText()).toContain('维护');
  expect(dialogText()).toContain('登录');
  expect(dialogText()).not.toContain(SYNTHETIC_DETAIL);
  expect(dialog.contains(document.activeElement) || document.activeElement === dialog).toBe(true);
  const cancel = new Event('cancel', { cancelable: true });
  expect(dialog.dispatchEvent(cancel), '原生 cancel（Esc）必须被阻止').toBe(false);
  expect(dialog.open).toBe(true);
}

async function openFieldsTab(wrapper) {
  await wrapper.get('.project-select-btn').trigger('click');
  await settle();
  await wrapper.get('#tab-fields').trigger('click');
  await settle();
  await settle();
}

function draftInput(wrapper) {
  return wrapper
    .getComponent(FieldsTab)
    .findAll('.el-form-item')
    .find((node) => node.find('.el-form-item__label').text() === '标签')
    .get('input');
}

async function addDraft(wrapper, value = '未保存输入') {
  const fields = wrapper.getComponent(FieldsTab);
  await fields.get('[aria-label="新增字段"]').trigger('click');
  await settle();
  await draftInput(wrapper).setValue(value);
  await settle();
}

async function openHeldWorkspace({ dirty = true } = {}) {
  const state = createServer();
  const { wrapper } = await mountWorkspace({ state });
  await openFieldsTab(wrapper);
  if (dirty) await addDraft(wrapper);
  state.fieldDefinitionsFail = true;
  await wrapper.get('[aria-label="刷新数据"]').trigger('click');
  await expectMaintenanceDialogOpen();
  return { wrapper, state };
}

function successMessages() {
  return ElMessage.success.mock.calls.map(([message]) => message);
}

function errorMessages() {
  return ElMessage.error.mock.calls.map(([message]) => message);
}

function warningMessages() {
  return ElMessage.warning.mock.calls.map(([message]) => message);
}

function callsAfter(state, start) {
  return state.calls.slice(start);
}

function recordAuthExpired() {
  const events = [];
  const listener = () => events.push('expired');
  window.addEventListener('crf:auth-expired', listener);
  return { events, stop: () => window.removeEventListener('crf:auth-expired', listener) };
}

function dispatchBeforeUnload() {
  const event = new Event('beforeunload', { cancelable: true });
  const dispatched = window.dispatchEvent(event);
  return { dispatched, defaultPrevented: event.defaultPrevented };
}

async function clickRefresh(wrapper) {
  await wrapper.get('[aria-label="刷新数据"]').trigger('click');
  await settle();
  await settle();
}

beforeEach(() => {
  localStorage.clear();
  api.clearAllCache();
});

describe('维护保护 · 已挂载工作区暂停写入与刷新', () => {
  it('字段刷新返回维护 503 时显示原生模态对话框、保留草稿，并阻止刷新、切换项目与保存', async () => {
    const { wrapper, state } = await openHeldWorkspace();
    const start = state.calls.length;

    expect(draftInput(wrapper).element.value).toBe('未保存输入');
    expect(wrapper.get('.project-item.active .project-select-btn').text()).toBe('原项目');
    expect(wrapper.get('.el-tabs__item.is-active').text()).toBe('字段');
    expect(localStorage.getItem('crf_token')).toBeTruthy();
    expect(successMessages()).toContain('项目列表已更新');
    expect(successMessages()).not.toContain('数据已刷新');
    expect(successMessages()).not.toContain('保存成功');
    expect(dialogText()).not.toContain(SYNTHETIC_DETAIL);
    expect(dispatchBeforeUnload().defaultPrevented).toBe(true);

    await clickRefresh(wrapper);
    await wrapper.findAll('.project-select-btn')[1].trigger('click');
    await settle();
    const save = wrapper
      .getComponent(FieldsTab)
      .findAll('button')
      .find((node) => node.text() === '保存');
    await save.trigger('click');
    await settle();
    await settle();

    expect(callsAfter(state, start)).toEqual([]);
    expect(draftInput(wrapper).element.value).toBe('未保存输入');
    expect(wrapper.get('.project-item.active .project-select-btn').text()).toBe('原项目');
    expect(successMessages()).not.toContain('保存成功');
    expect(successMessages()).not.toContain('数据已刷新');
    expect(errorMessages().join('')).not.toContain(SYNTHETIC_DETAIL);
    expect(warningMessages().join('')).not.toContain(SYNTHETIC_DETAIL);
  });

  it('保护期间编辑已有字段点击保存同样零请求，草稿保持', async () => {
    const state = createServer();
    const { wrapper } = await mountWorkspace({ state });
    await openFieldsTab(wrapper);
    const fields = wrapper.getComponent(FieldsTab);
    await fields.get('.el-table__body-wrapper tbody tr').trigger('click');
    await settle();
    const label = () =>
      wrapper
        .getComponent(FieldsTab)
        .findAll('.el-form-item')
        .find((node) => node.find('.el-form-item__label').text() === '标签')
        .get('input');
    await label().setValue('编辑中草稿');
    await settle();
    state.fieldDefinitionsFail = true;
    await clickRefresh(wrapper);
    await expectMaintenanceDialogOpen();
    const start = state.calls.length;

    const save = wrapper
      .getComponent(FieldsTab)
      .findAll('button')
      .find((node) => node.text() === '保存');
    await save.trigger('click');
    await settle();
    await settle();

    expect(callsAfter(state, start)).toEqual([]);
    expect(label().element.value).toBe('编辑中草稿');
    expect(successMessages()).not.toContain('保存成功');
    expect(errorMessages().join('')).not.toContain(SYNTHETIC_DETAIL);
  });

  it('所有共享写方法（含元数据变体）在保护期间本地拒绝且不发请求，令牌被替换后仍暂停', async () => {
    const { state } = await openHeldWorkspace();
    const start = state.calls.length;
    const form = new FormData();
    form.append('metadata', JSON.stringify({ name: 'draft' }));

    const attempts = [
      () => api.post('/api/synthetic', {}),
      () => api.put('/api/synthetic', {}),
      () => api.patch('/api/synthetic', {}),
      () => api.del('/api/synthetic'),
      () => api.postWithMetadata('/api/synthetic', {}, { revision: REV1 }),
      () => api.putWithMetadata('/api/projects/5/profile', form, { revision: REV1 }),
      () => api.patchWithMetadata('/api/synthetic', {}, { revision: REV1 }),
      () => api.delWithMetadata('/api/synthetic', { revision: REV1 }),
      () => api.postWithTransitionMetadata('/api/synthetic', {}),
    ];
    for (const attempt of attempts) {
      await expect(attempt()).rejects.toMatchObject({ status: 503 });
      await expect(attempt()).rejects.toSatisfy((error) => {
        expect(error.message).toContain('维护');
        expect(error.message).not.toContain(SYNTHETIC_DETAIL);
        return true;
      });
    }
    expect(callsAfter(state, start)).toEqual([]);

    const replacement = `${fakeJwt()}-replacement`;
    localStorage.setItem('crf_token', replacement);
    await expect(api.post('/api/synthetic', {})).rejects.toMatchObject({ status: 503 });
    await expect(api.putWithMetadata('/api/synthetic', {}, { revision: REV1 })).rejects.toMatchObject({
      status: 503,
    });
    expect(callsAfter(state, start)).toEqual([]);
    expect(localStorage.getItem('crf_token')).toBe(replacement);
  });

  it('初始字段读取即返回维护时打开保护，刷新与保存都保持零请求', async () => {
    const state = createServer();
    state.fieldDefinitionsFail = true;
    const { wrapper } = await mountWorkspace({ state });
    await openFieldsTab(wrapper);
    await expectMaintenanceDialogOpen();
    const start = state.calls.length;

    await addDraft(wrapper, '维护期草稿');
    const save = wrapper
      .getComponent(FieldsTab)
      .findAll('button')
      .find((node) => node.text() === '保存');
    await save.trigger('click');
    await settle();
    await clickRefresh(wrapper);
    await wrapper.findAll('.project-select-btn')[1].trigger('click');
    await settle();
    await settle();

    expect(callsAfter(state, start)).toEqual([]);
    expect(draftInput(wrapper).element.value).toBe('维护期草稿');
    expect(successMessages()).not.toContain('保存成功');
    expect(successMessages()).not.toContain('数据已刷新');
    expect(errorMessages().join('')).not.toContain(SYNTHETIC_DETAIL);
  });

  it('重新检查先显示 401 丢失确认；取消零请求，确认后单飞成功并保留草稿且不自动刷新或重放写入', async () => {
    const { wrapper, state } = await openHeldWorkspace();
    const pending = deferred();
    state.me = () => pending.promise;
    const beforeCheck = state.calls.length;

    await beginCheck();
    expect(callsAfter(state, beforeCheck)).toEqual([]);
    await clickDialogButton('取消');
    expect(maintenanceDialog()?.open).toBe(true);
    expect(dialogButton('重新检查')).toBeTruthy();
    expect(draftInput(wrapper).element.value).toBe('未保存输入');
    expect(callsAfter(state, beforeCheck)).toEqual([]);

    await beginCheck();
    const confirm = dialogButton('确认检查');
    confirm.click();
    confirm.click();
    await settle();
    expect(state.calls.slice(beforeCheck)).toEqual(['GET /api/auth/me']);
    expect(state.meCalls).toBe(2);

    pending.resolve(jsonResponse(OWNER));
    await settle();
    await settle();

    expect(maintenanceDialog()).toBeNull();
    expect(state.calls.slice(beforeCheck)).toEqual(['GET /api/auth/me']);
    expect(draftInput(wrapper).element.value).toBe('未保存输入');
    expect(wrapper.get('.project-item.active .project-select-btn').text()).toBe('原项目');
    expect(localStorage.getItem('crf_token')).toBeTruthy();
    expect(dispatchBeforeUnload().defaultPrevented).toBe(false);
    expect(successMessages()).not.toContain('保存成功');

    const afterResume = state.calls.length;
    await api.post('/api/synthetic', {});
    expect(callsAfter(state, afterResume)).toEqual(['POST /api/synthetic']);
  });

  it('保护期间主题切换等本地控件仍可用且不发请求', async () => {
    const { wrapper, state } = await openHeldWorkspace();
    const start = state.calls.length;
    const toggle = wrapper.get('[aria-label="切换到暗色模式"]');
    await toggle.trigger('click');
    await settle();

    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(callsAfter(state, start)).toEqual([]);
    expect(draftInput(wrapper).element.value).toBe('未保存输入');
  });
});

describe('维护保护 · 手动身份检查结果', () => {
  it.each(['recovery_in_progress', 'recovery_blocked'])(
    '手动检查仍返回 %s 时保持保护、固定提示且不自动重试',
    async (code) => {
      const { wrapper, state } = await openHeldWorkspace();
      state.me = () => maintenanceResponse(code);
      const beforeCheck = state.calls.length;

      await beginCheck();
      await confirmCheck();

      expect(maintenanceDialog()?.open).toBe(true);
      expect(state.calls.slice(beforeCheck)).toEqual(['GET /api/auth/me']);
      expect(dialogText()).not.toContain(SYNTHETIC_DETAIL);
      expect(dialogText()).toContain('维护');
      expect(errorMessages().join('')).not.toContain(SYNTHETIC_DETAIL);
      expect(draftInput(wrapper).element.value).toBe('未保存输入');
      await expect(api.post('/api/synthetic', {})).rejects.toMatchObject({ status: 503 });
      expect(callsAfter(state, beforeCheck)).toEqual(['GET /api/auth/me']);
    },
  );

  it('检查期间出现更新的维护通知时，旧的成功检查不能释放保护', async () => {
    const { wrapper, state } = await openHeldWorkspace();
    const pending = deferred();
    state.me = () => pending.promise;
    state.listMaintenance = 'recovery_in_progress';

    await beginCheck();
    dialogButton('确认检查').click();
    await settle();
    await expect(api.get('/api/projects')).rejects.toMatchObject({ status: 503 });
    await settle();
    pending.resolve(jsonResponse(OWNER));
    await settle();
    await settle();

    expect(maintenanceDialog()?.open).toBe(true);
    const start = state.calls.length;
    await expect(api.post('/api/synthetic', {})).rejects.toMatchObject({ status: 503 });
    expect(state.calls.length).toBe(start);
  });

  it('检查期间令牌被替换时，迟到的成功不释放保护也不覆盖新令牌', async () => {
    const { wrapper, state } = await openHeldWorkspace();
    const pending = deferred();
    state.me = () => pending.promise;
    const replacement = `${fakeJwt()}-replacement`;

    await beginCheck();
    dialogButton('确认检查').click();
    await settle();
    localStorage.setItem('crf_token', replacement);
    pending.resolve(jsonResponse(OWNER));
    await settle();
    await settle();

    expect(maintenanceDialog()?.open).toBe(true);
    expect(localStorage.getItem('crf_token')).toBe(replacement);
    await expect(api.post('/api/synthetic', {})).rejects.toMatchObject({ status: 503 });
  });

  it('检查期间令牌被替换时，迟到的 401 不清除替换令牌也不登出', async () => {
    const expired = recordAuthExpired();
    try {
      const { wrapper, state } = await openHeldWorkspace();
      const pending = deferred();
      state.me = () => pending.promise;
      const replacement = `${fakeJwt()}-replacement`;

      await beginCheck();
      dialogButton('确认检查').click();
      await settle();
      localStorage.setItem('crf_token', replacement);
      pending.resolve(jsonResponse({ detail: '未授权' }, { status: 401 }));
      await settle();
      await settle();

      expect(maintenanceDialog()?.open).toBe(true);
      expect(localStorage.getItem('crf_token')).toBe(replacement);
      expect(expired.events).toEqual([]);
      expect(dialogText()).not.toContain(SYNTHETIC_DETAIL);
    } finally {
      expired.stop();
    }
  });

  it('检查开始前令牌已被替换时本地拒绝检查且不发请求', async () => {
    const { wrapper, state } = await openHeldWorkspace();
    const replacement = `${fakeJwt()}-replacement`;
    localStorage.setItem('crf_token', replacement);
    const start = state.calls.length;

    await beginCheck();
    await confirmCheck();

    expect(callsAfter(state, start)).toEqual([]);
    expect(maintenanceDialog()?.open).toBe(true);
    expect(localStorage.getItem('crf_token')).toBe(replacement);
    expect(dialogText()).not.toContain(SYNTHETIC_DETAIL);
    expect(dialogText()).toContain('登录状态已变化');
  });

  const invalidIdentities = [
    ['不同用户名', () => jsonResponse({ username: 'other-user', is_admin: false })],
    ['管理员身份', () => jsonResponse({ username: OWNER.username, is_admin: true })],
    ['缺少字段', () => jsonResponse({})],
    ['非对象响应', () => jsonResponse(null)],
    ['普通失败', () => jsonResponse({ detail: SYNTHETIC_DETAIL }, { status: 500 })],
  ];

  it.each(invalidIdentities)('手动检查返回%s时保持保护且不泄露明细', async (_label, response) => {
    const expired = recordAuthExpired();
    try {
      const { state } = await openHeldWorkspace();
      state.me = response;
      const beforeCheck = state.calls.length;

      await beginCheck();
      await confirmCheck();

      expect(maintenanceDialog()?.open).toBe(true);
      expect(localStorage.getItem('crf_token')).toBeTruthy();
      expect(expired.events).toEqual([]);
      expect(state.calls.slice(beforeCheck)).toEqual(['GET /api/auth/me']);
      expect(dialogText()).not.toContain(SYNTHETIC_DETAIL);
      expect(errorMessages().join('')).not.toContain(SYNTHETIC_DETAIL);
      expect(warningMessages().join('')).not.toContain(SYNTHETIC_DETAIL);
    } finally {
      expired.stop();
    }
  });

  it('手动检查遇到当前会话 401 时沿用登录过期流程并关闭维护对话框', async () => {
    const expired = recordAuthExpired();
    try {
      const { wrapper, state } = await openHeldWorkspace();
      state.me = () => jsonResponse({ detail: '未授权' }, { status: 401 });

      await beginCheck();
      await confirmCheck();

      expect(expired.events).toEqual(['expired']);
      expect(localStorage.getItem('crf_token')).toBeNull();
      expect(wrapper.findComponent(LoginView).exists()).toBe(true);
      expect(maintenanceDialog()).toBeNull();
      expect(dispatchBeforeUnload().defaultPrevented).toBe(false);
      expect(dialogText()).not.toContain(SYNTHETIC_DETAIL);
    } finally {
      expired.stop();
    }
  });
});

describe('维护保护 · 退出确认、替换会话与卸载清理', () => {
  it('退出登录先显示内联确认；取消保留保护，确认后退出并清理监听', async () => {
    const { wrapper, state } = await openHeldWorkspace();
    const start = state.calls.length;

    await clickDialogButton('退出登录');
    expect(dialogText()).toContain('确认退出');
    expect(localStorage.getItem('crf_token')).toBeTruthy();
    expect(draftInput(wrapper).element.value).toBe('未保存输入');
    expect(callsAfter(state, start)).toEqual([]);

    await clickDialogButton('取消');
    expect(maintenanceDialog()?.open).toBe(true);
    expect(dialogButton('重新检查')).toBeTruthy();
    expect(localStorage.getItem('crf_token')).toBeTruthy();
    expect(draftInput(wrapper).element.value).toBe('未保存输入');

    await clickDialogButton('退出登录');
    await clickDialogButton('确认退出');

    expect(localStorage.getItem('crf_token')).toBeNull();
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);
    expect(maintenanceDialog()).toBeNull();
    expect(dispatchBeforeUnload().defaultPrevented).toBe(false);
    expect(callsAfter(state, start)).toEqual([]);
  });

  it('替换会话后的退出确认只离开本页，保留替换令牌并要求重新检查', async () => {
    const { wrapper, state } = await openHeldWorkspace();
    const expired = recordAuthExpired();
    try {
      const replacement = `${fakeJwt()}-replacement`;
      localStorage.setItem('crf_token', replacement);
      const start = state.calls.length;
      await clickDialogButton('退出登录');
      expect(dialogText()).toContain('未保存');
      await clickDialogButton('取消');
      expect(maintenanceDialog()?.open).toBe(true);
      expect(draftInput(wrapper).element.value).toBe('未保存输入');
      await expect(api.post('/api/synthetic', {})).rejects.toMatchObject({ status: 503 });
      await clickDialogButton('退出登录');
      await clickDialogButton('确认退出');

      expect(localStorage.getItem('crf_token')).toBe(replacement);
      expect(expired.events).toEqual([]);
      expect(maintenanceDialog()).toBeNull();
      expect(wrapper.get('.recovery-hold').text()).toContain('登录状态已变化');
      expect(wrapper.findComponent(FieldsTab).exists()).toBe(false);
      expect(dispatchBeforeUnload().defaultPrevented).toBe(false);
      expect(callsAfter(state, start)).toEqual([]);
      expect(state.calls.filter((call) => call === 'GET /api/auth/me')).toHaveLength(1);
    } finally {
      expired.stop();
    }
  });

  it('卸载时清理对话框、beforeunload 警告、通知处理与写入暂停，迟到检查不发布状态', async () => {
    const { wrapper, state } = await openHeldWorkspace();
    const pending = deferred();
    state.me = () => pending.promise;
    await beginCheck();
    dialogButton('确认检查').click();
    await settle();
    expect(dispatchBeforeUnload().defaultPrevented).toBe(true);
    wrapper.unmount();
    await settle();
    pending.resolve(jsonResponse(OWNER));
    await settle();
    await settle();

    expect(maintenanceDialog()).toBeNull();
    expect(dispatchBeforeUnload().defaultPrevented).toBe(false);
    state.syntheticGetMaintenance = 'recovery_in_progress';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    expect(maintenanceDialog()).toBeNull();
    const start = state.calls.length;
    await api.post('/api/synthetic', {});
    expect(callsAfter(state, start)).toEqual(['POST /api/synthetic']);
  });

  it('保护期间延迟到达的项目文件选择不会发起导入请求', async () => {
    const state = createServer();
    const { wrapper } = await mountWorkspace({ state });
    const settings = await openSettings(wrapper);
    const input = settings.get('input[aria-label="导入项目数据库文件"]');
    state.syntheticGetMaintenance = 'recovery_in_progress';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    await expectMaintenanceDialogOpen();
    const start = state.calls.length;

    await chooseFiles(input, [new File(['sqlite'], 'projects.db', { type: 'application/octet-stream' })]);
    await settle();
    await settle();

    expect(callsAfter(state, start)).toEqual([]);
    expect(successMessages().join('')).not.toContain('导入成功');
    expect(errorMessages().join('')).not.toContain('导入成功');
  });

  it('管理员工作区与启动保留屏收到维护 503 时不打开普通工作区保护', async () => {
    const state = createServer();
    state.me = () => jsonResponse({ username: 'root', is_admin: true });
    const { wrapper } = await mountWorkspace({ state });
    expect(wrapper.find('.admin-shell').exists()).toBe(true);
    state.syntheticGetMaintenance = 'recovery_blocked';

    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    await settle();

    expect(maintenanceDialog()).toBeNull();
    expect(dispatchBeforeUnload().defaultPrevented).toBe(false);
    const start = state.calls.length;
    await api.post('/api/synthetic', {});
    expect(callsAfter(state, start)).toEqual(['POST /api/synthetic']);
  });

  it('启动身份校验维护保留屏不打开普通工作区保护', async () => {
    const state = createServer();
    state.me = () => maintenanceResponse('recovery_blocked');
    const { wrapper } = await mountWorkspace({ state });

    expect(wrapper.find('.recovery-hold').exists()).toBe(true);
    expect(maintenanceDialog()).toBeNull();
    expect(dispatchBeforeUnload().defaultPrevented).toBe(false);
    const start = state.calls.length;
    await api.post('/api/synthetic', {});
    expect(callsAfter(state, start)).toEqual(['POST /api/synthetic']);
  });
});

describe('维护保护 · 字段库已提交写入后的刷新失败', () => {
  it('编辑保存已提交但字段重读失败时保留草稿、不报保存成功且不泄露明细', async () => {
    const state = createServer();
    const { wrapper } = await mountWorkspace({ state });
    await openFieldsTab(wrapper);
    const fields = wrapper.getComponent(FieldsTab);
    await fields.get('.el-table__body-wrapper tbody tr').trigger('click');
    await settle();
    const label = () =>
      wrapper
        .getComponent(FieldsTab)
        .findAll('.el-form-item')
        .find((node) => node.find('.el-form-item__label').text() === '标签')
        .get('input');
    expect(label().element.value).toBe('stored');
    await label().setValue('modified');
    await settle();
    const beforeSave = state.calls.length;

    const save = wrapper
      .getComponent(FieldsTab)
      .findAll('button')
      .find((node) => node.text() === '保存');
    await save.trigger('click');
    await expectMaintenanceDialogOpen();

    expect(state.writes.map(([method]) => method)).toEqual(['PUT']);
    expect(label().element.value).toBe('modified');
    expect(successMessages()).not.toContain('保存成功');
    expect(warningMessages()).toContain(EDIT_RELOAD_FAILED);
    expect(warningMessages()).not.toContain(CREATE_RELOAD_FAILED);
    expect(errorMessages().join('')).not.toContain(SYNTHETIC_DETAIL);
    expect(warningMessages().join('')).not.toContain(SYNTHETIC_DETAIL);
    expect(callsAfter(state, beforeSave).filter((call) => call.startsWith('PUT '))).toHaveLength(1);

    const afterWrite = state.calls.length;
    await beginCheck();
    await confirmCheck();
    expect(maintenanceDialog()).toBeNull();
    expect(callsAfter(state, afterWrite)).toEqual(['GET /api/auth/me']);
    expect(label().element.value).toBe('modified');
    expect(successMessages()).not.toContain('保存成功');
  });

  it('新增已提交但字段重读失败时保留草稿、不报新增成功并保持新增与编辑区分', async () => {
    const state = createServer();
    const { wrapper } = await mountWorkspace({ state });
    await openFieldsTab(wrapper);
    await addDraft(wrapper, '新字段草稿');
    const beforeSave = state.calls.length;

    const save = wrapper
      .getComponent(FieldsTab)
      .findAll('button')
      .find((node) => node.text() === '保存');
    await save.trigger('click');
    await expectMaintenanceDialogOpen();

    expect(state.writes.map(([method]) => method)).toEqual(['POST']);
    expect(draftInput(wrapper).element.value).toBe('新字段草稿');
    expect(successMessages()).not.toContain('新增成功');
    expect(successMessages()).not.toContain('保存成功');
    expect(warningMessages()).toContain(CREATE_RELOAD_FAILED);
    expect(warningMessages()).not.toContain(EDIT_RELOAD_FAILED);
    expect(errorMessages().join('')).not.toContain(SYNTHETIC_DETAIL);
    expect(callsAfter(state, beforeSave).filter((call) => call.startsWith('POST '))).toHaveLength(1);
  });
});

describe('维护保护 · 已挂载页面的交互边界', () => {
  it('维护层禁止原生关闭并拦截 Escape 和编辑快捷键，意外关闭时恢复保护', async () => {
    const { state } = await openHeldWorkspace();
    const dialog = maintenanceDialog();
    expect(dialog.getAttribute('closedby')).toBe('none');
    for (const key of ['Escape', 'z', 'Y']) {
      const event = new KeyboardEvent('keydown', { key, ctrlKey: key !== 'Escape', cancelable: true, bubbles: true });
      expect(dialog.dispatchEvent(event)).toBe(false);
    }
    expect(dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true }))).toBe(
      true,
    );
    dialog.close();
    await settle();
    expect(dialog.open).toBe(true);
    const before = state.calls.length;
    await expect(api.patch('/api/synthetic', {})).rejects.toMatchObject({ status: 503 });
    expect(callsAfter(state, before)).toEqual([]);
  });

  it('退出确认时另有维护通知，不撤掉退出确认；新令牌被移除后可确认离开', async () => {
    const { wrapper, state } = await openHeldWorkspace();
    await clickDialogButton('退出登录');
    state.syntheticGetMaintenance = 'recovery_blocked';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    await settle();
    expect(dialogText()).toContain('确认退出');
    localStorage.removeItem('crf_token');
    await clickDialogButton('确认退出');
    expect(wrapper.findComponent(LoginView).exists()).toBe(true);
    expect(maintenanceDialog()).toBeNull();
    expect(dispatchBeforeUnload().defaultPrevented).toBe(false);
  });

  it('保护期间不能打开导入选择器，迟到的选择也被清空', async () => {
    const { wrapper, state } = await mountWorkspace();
    const settings = await openSettings(wrapper);
    const input = settings.get('input[aria-label="导入项目数据库文件"]');
    const open = vi.spyOn(input.element, 'click');
    state.syntheticGetMaintenance = 'recovery_blocked';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    await settle();
    const before = state.calls.length;
    await settings.get('[aria-label="导入项目"]').trigger('click');
    expect(open).not.toHaveBeenCalled();
    await chooseFiles(input, [new File(['test'], 'draft.db')]);
    expect(input.element.value).toBe('');
    expect(callsAfter(state, before)).toEqual([]);
  });

  it('等待离开项目确认时进入维护，不得切换项目', async () => {
    const { wrapper, state } = await mountWorkspace();
    await wrapper.get('.project-select-btn').trigger('click');
    await settle();
    const pending = deferred();
    const canLeaveProject = vi.fn(() => pending.promise);
    wrapper.vm.activateTab('designer');
    wrapper.vm.formDesignerTabRef = { canLeaveProject };
    const switching = wrapper.vm.selectProject(OTHER_PROJECT);
    expect(canLeaveProject).toHaveBeenCalledTimes(1);
    state.syntheticGetMaintenance = 'recovery_blocked';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    pending.resolve(true);
    await switching;
    await settle();
    expect(wrapper.get('.project-item.active .project-select-btn').text()).toBe('原项目');
    expect(maintenanceDialog()?.open).toBe(true);
  });

  it('会话变更提示替换工作区时不会遗留看不见的写入锁', async () => {
    const { wrapper, state } = await openHeldWorkspace();
    wrapper.vm.showIdentityHold('changed');
    await settle();
    expect(maintenanceDialog()).toBeNull();
    expect(dispatchBeforeUnload().defaultPrevented).toBe(false);
    expect(wrapper.get('.recovery-hold').text()).toContain('登录状态已变化');
    state.fieldDefinitionsFail = false;
    await wrapper.get('.recovery-hold-actions button').trigger('click');
    await settle();
    await api.post('/api/synthetic', {});
    expect(state.writes).toHaveLength(1);
  });

  it('较早的请求晚于不同令牌返回维护响应，不锁住新的会话', async () => {
    const { state } = await mountWorkspace();
    const pending = deferred();
    state.me = () => pending.promise;
    const read = api.get('/api/auth/me');
    localStorage.setItem('crf_token', `${fakeJwt()}-other`);
    pending.resolve(maintenanceResponse('recovery_blocked'));
    await expect(read).rejects.toMatchObject({ status: 503 });
    await settle();
    expect(maintenanceDialog()).toBeNull();
    await api.post('/api/synthetic', {});
    expect(state.writes).toHaveLength(1);
  });
});

describe('维护保护 · 已提交的字段不能按新字段再次提交', () => {
  it('新增确认后重读失败，恢复交互再保存时按原编号修改，不重复新增', async () => {
    const { wrapper, state } = await mountWorkspace();
    await openFieldsTab(wrapper);
    await addDraft(wrapper, '已提交草稿');
    const save = wrapper
      .getComponent(FieldsTab)
      .findAll('button')
      .find((button) => button.text() === '保存');
    await save.trigger('click');
    await expectMaintenanceDialogOpen();
    const created = { ...STORED_FIELD, ...state.writes[0][2], id: 99 };
    const fetchBefore = globalThis.fetch.getMockImplementation();
    const sent = [];
    globalThis.fetch.mockImplementation(async (url, init = {}) => {
      sent.push(`${init.method || 'GET'} ${url}`);
      if (url === '/api/field-definitions/99/references') return jsonResponse([]);
      if (url === '/api/projects/5/field-definitions/99' && init.method === 'PUT') {
        return jsonResponse(created, { headers: { 'X-CRF-Design-Revision': REV2 } });
      }
      if (url.endsWith('/field-definitions') && !init.method) {
        return jsonResponse([created], { headers: { 'X-CRF-Design-Revision': REV1 } });
      }
      return fetchBefore(url, init);
    });
    await beginCheck();
    await confirmCheck();
    expect(sent).toEqual(['GET /api/auth/me']);
    await clickRefresh(wrapper);
    expect(draftInput(wrapper).element.value).toBe('已提交草稿');
    await save.trigger('click');
    await settle();
    expect(sent.filter((item) => !item.startsWith('GET '))).toEqual(['PUT /api/projects/5/field-definitions/99']);
    expect(state.writes).toHaveLength(1);
  });

  it('列表中旧字段序号缺失或相同，维护后保留原项目和正在修改的字段', async () => {
    const state = createServer();
    state.fields = [33, 32, 31].map((id) => ({ ...STORED_FIELD, id, order_index: null, label: `原文${id}` }));
    const { wrapper } = await mountWorkspace({ state });
    await openFieldsTab(wrapper);
    const fields = wrapper.getComponent(FieldsTab);
    await fields.get('.el-table__body-wrapper tbody tr').trigger('click');
    await settle();
    expect(draftInput(wrapper).element.value).toBe('原文31');
    await draftInput(wrapper).setValue('保留输入');
    state.fieldDefinitionsFail = true;
    await clickRefresh(wrapper);
    await expectMaintenanceDialogOpen();
    await beginCheck();
    await confirmCheck();
    expect(draftInput(wrapper).element.value).toBe('保留输入');
    expect(state.writes).toEqual([]);
  });
});

describe('维护保护 · 多窗口焦点和异步保存', () => {
  it('已打开的设置窗口尝试重新聚焦时，焦点留在维护确认中，检查结束后恢复', async () => {
    const { wrapper, state } = await mountWorkspace();
    const settings = await openSettings(wrapper);
    const background = settings.get('[aria-label="导入项目"]').element;
    background.focus();
    state.syntheticGetMaintenance = 'recovery_in_progress';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    await settle();
    const dialog = maintenanceDialog();
    expect(dialog.open).toBe(true);
    await beginCheck();
    background.focus();
    await settle();
    expect(dialog.contains(document.activeElement)).toBe(true);
    await confirmCheck();
    expect(maintenanceDialog()).toBeNull();
    background.focus();
    expect(document.activeElement).toBe(background);
  });

  it('保存请求遇到维护暂停后保留正在新增的输入，恢复时不补发', async () => {
    const { wrapper, state } = await mountWorkspace();
    await openFieldsTab(wrapper);
    await addDraft(wrapper, '提交没有确认');
    const original = globalThis.fetch.getMockImplementation();
    const writes = [];
    globalThis.fetch.mockImplementation(async (url, init = {}) => {
      if (init.method === 'POST') {
        writes.push(url);
        return maintenanceResponse('recovery_blocked');
      }
      return original(url, init);
    });
    const save = wrapper
      .getComponent(FieldsTab)
      .findAll('button')
      .find((button) => button.text() === '保存');
    await save.trigger('click');
    await expectMaintenanceDialogOpen();
    expect(errorMessages().join('')).not.toContain(SYNTHETIC_DETAIL);
    expect(successMessages()).toEqual([]);
    await beginCheck();
    await confirmCheck();
    expect(writes).toEqual(['/api/projects/5/field-definitions']);
    expect(draftInput(wrapper).element.value).toBe('提交没有确认');
    expect(state.writes).toEqual([]);
  });

  it('保存成功但新版本信息缺失时保留输入并警告，不自动提交或读回', async () => {
    const { wrapper } = await mountWorkspace();
    await openFieldsTab(wrapper);
    await addDraft(wrapper, '未核实');
    const writes = [];
    globalThis.fetch.mockImplementation(async (url, init) => {
      writes.push(`${init.method} ${url}`);
      return jsonResponse({ id: 99 });
    });
    const save = wrapper
      .getComponent(FieldsTab)
      .findAll('button')
      .find((button) => button.text() === '保存');
    await save.trigger('click');
    await settle();
    expect(writes).toEqual(['POST /api/projects/5/field-definitions']);
    expect(errorMessages()).toContain('字段已提交，请刷新后核对，勿重复提交');
    expect(draftInput(wrapper).element.value).toBe('未核实');
    expect(successMessages()).toEqual([]);
  });

  it('维护到达前等待引用检查时重复点击保存，不发送第二个请求', async () => {
    const { wrapper, state } = await mountWorkspace();
    await openFieldsTab(wrapper);
    const fields = wrapper.getComponent(FieldsTab);
    await fields.get('.el-table__body-wrapper tbody tr').trigger('click');
    await draftInput(wrapper).setValue('不重复');
    const original = globalThis.fetch.getMockImplementation();
    const pending = deferred();
    let count = 0;
    globalThis.fetch.mockImplementation(async (url, init = {}) => {
      if (url.endsWith('/references')) {
        count += 1;
        return pending.promise;
      }
      return original(url, init);
    });
    const save = fields.findAll('button').find((button) => button.text() === '保存');
    save.element.click();
    save.element.click();
    await settle();
    expect(count).toBe(1);
    pending.resolve(maintenanceResponse('recovery_in_progress'));
    await expectMaintenanceDialogOpen();
    expect(draftInput(wrapper).element.value).toBe('不重复');
    expect(state.writes).toEqual([]);
  });
});

// E09a 续期补强：首个维护通知不得绑定启动时的旧会话（外部续期/换号先发生），
// 维护 503 的归属按“请求发出时的会话世代”判定；401 与刷新令牌写回仍严格按请求令牌。
describe('维护保护 · 续期与维护通知归属', () => {
  async function draftWorkspace(value) {
    const state = createServer();
    const { wrapper } = await mountWorkspace({ state });
    await openFieldsTab(wrapper);
    await addDraft(wrapper, value);
    return { wrapper, state };
  }

  it('外部续期先于首次通知：同账号手动检查只发一次 GET，释放保护并保留草稿', async () => {
    const { wrapper, state } = await draftWorkspace('外部续期草稿');
    const renewed = `${fakeJwt()}-renew-external-same`;
    localStorage.setItem('crf_token', renewed);
    await expect(api.get('/api/projects')).resolves.toEqual(state.projectList);
    state.syntheticGetMaintenance = 'recovery_in_progress';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    await expectMaintenanceDialogOpen();
    const start = state.calls.length;

    await beginCheck();
    await confirmCheck();

    expect(callsAfter(state, start)).toEqual(['GET /api/auth/me']);
    expect(maintenanceDialog()).toBeNull();
    expect(draftInput(wrapper).element.value).toBe('外部续期草稿');
    expect(state.writes).toEqual([]);
    expect(dispatchBeforeUnload().defaultPrevented).toBe(false);
  });

  it.each([
    ['其他账号', { ...OWNER, username: 'other-synthetic' }],
    ['管理员', { ...OWNER, is_admin: true }],
  ])('外部续期先于首次通知：%s 实际消耗一次 GET 并保持保护、零写入', async (_label, identity) => {
    const { wrapper, state } = await draftWorkspace('外部续期保留草稿');
    const renewed = `${fakeJwt()}-renew-external-identity`;
    localStorage.setItem('crf_token', renewed);
    await expect(api.get('/api/projects')).resolves.toEqual(state.projectList);
    state.me = () => jsonResponse(identity);
    state.syntheticGetMaintenance = 'recovery_blocked';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    await expectMaintenanceDialogOpen();
    const start = state.calls.length;

    await beginCheck();
    await confirmCheck();

    expect(callsAfter(state, start)).toEqual(['GET /api/auth/me']);
    expect(state.meCalls).toBe(2);
    expect(maintenanceDialog()?.open).toBe(true);
    expect(draftInput(wrapper).element.value).toBe('外部续期保留草稿');
    await expect(api.post('/api/synthetic', {})).rejects.toMatchObject({ status: 503 });
    expect(state.writes).toEqual([]);
    expect(localStorage.getItem('crf_token')).toBe(renewed);
  });

  it('外部续期先于首次通知：释放后再次保护，确认退出仍保护替换会话', async () => {
    const { wrapper, state } = await draftWorkspace('退出保护草稿');
    const renewed = `${fakeJwt()}-renew-external-exit`;
    localStorage.setItem('crf_token', renewed);
    await expect(api.get('/api/projects')).resolves.toEqual(state.projectList);
    state.syntheticGetMaintenance = 'recovery_in_progress';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    await expectMaintenanceDialogOpen();
    await beginCheck();
    await confirmCheck();
    expect(maintenanceDialog()).toBeNull();
    state.syntheticGetMaintenance = 'recovery_blocked';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    await expectMaintenanceDialogOpen();
    const start = state.calls.length;

    await clickDialogButton('退出登录');
    expect(dialogText()).toContain('未保存');
    await clickDialogButton('确认退出');

    expect(localStorage.getItem('crf_token')).toBe(renewed);
    expect(wrapper.get('.recovery-hold').text()).toContain('登录状态已变化');
    expect(wrapper.findComponent(FieldsTab).exists()).toBe(false);
    expect(callsAfter(state, start)).toEqual([]);
  });

  it('页面内续期先于旧字段 503：仍打开保护，保存零请求且草稿保留', async () => {
    const { wrapper, state } = await draftWorkspace('页面内续期草稿');
    const renewed = `${fakeJwt()}-renew-inpage-list`;
    const original = globalThis.fetch.getMockImplementation();
    const field = deferred();
    let fieldStarted = false;
    globalThis.fetch.mockImplementation(async (url, init = {}) => {
      if (url === '/api/projects') {
        return jsonResponse(state.projectList, { headers: { 'X-Refreshed-Token': renewed } });
      }
      if (String(url).endsWith('/field-definitions') && !init.method) {
        fieldStarted = true;
        return field.promise;
      }
      return original(url, init);
    });
    await clickRefresh(wrapper);
    expect(fieldStarted).toBe(true);
    expect(localStorage.getItem('crf_token')).toBe(renewed);
    field.resolve(maintenanceResponse('recovery_blocked'));
    await settle();
    await settle();
    await expectMaintenanceDialogOpen();
    const start = state.calls.length;
    const save = wrapper
      .getComponent(FieldsTab)
      .findAll('button')
      .find((button) => button.text() === '保存');
    await save.trigger('click');
    await settle();
    await settle();

    expect(callsAfter(state, start)).toEqual([]);
    expect(draftInput(wrapper).element.value).toBe('页面内续期草稿');
    expect(state.writes).toEqual([]);
  });

  const renewalCases = [
    ['get', 'GET', '/api/renew-get', () => api.get('/api/renew-get')],
    ['cachedGet', 'GET', '/api/renew-cached', () => api.cachedGet('/api/renew-cached')],
    ['post', 'POST', '/api/renew-post', () => api.post('/api/renew-post', {})],
    ['put', 'PUT', '/api/renew-put', () => api.put('/api/renew-put', {})],
    ['patch', 'PATCH', '/api/renew-patch', () => api.patch('/api/renew-patch', {})],
    ['del', 'DELETE', '/api/renew-del', () => api.del('/api/renew-del')],
    [
      'download',
      'GET',
      '/api/admin/system-backups/sets/renewal/download',
      () =>
        api.downloadSystemBackup('/api/admin/system-backups/sets/renewal/download', {
          write: vi.fn(),
          close: vi.fn(),
          abort: vi.fn(),
        }),
    ],
  ];

  it.each(renewalCases)('页面内续期后共享方法 %s 的旧 503 仍触发保护', async (_name, method, url, startRequest) => {
    const { wrapper, state } = await draftWorkspace('续期方法草稿');
    const renewed = `${fakeJwt()}-renew-method-${method.toLowerCase()}`;
    const original = globalThis.fetch.getMockImplementation();
    const pending = deferred();
    let dispatched = false;
    globalThis.fetch.mockImplementation(async (target, init = {}) => {
      const verb = init.method || 'GET';
      if (String(target) === url && verb === method) {
        dispatched = true;
        return pending.promise;
      }
      if (String(target) === '/api/projects' && verb === 'GET') {
        return jsonResponse(state.projectList, { headers: { 'X-Refreshed-Token': renewed } });
      }
      return original(target, init);
    });
    const request = startRequest();
    await settle();
    expect(dispatched).toBe(true);
    expect(localStorage.getItem('crf_token')).not.toBe(renewed);
    await expect(api.get('/api/projects')).resolves.toEqual(state.projectList);
    expect(localStorage.getItem('crf_token')).toBe(renewed);
    pending.resolve(maintenanceResponse('recovery_blocked'));
    await expect(request).rejects.toMatchObject({ status: 503 });
    await settle();
    await settle();

    await expectMaintenanceDialogOpen();
    expect(draftInput(wrapper).element.value).toBe('续期方法草稿');
    expect(state.writes).toEqual([]);
  });

  it('响应体解析期间外部换令牌：旧维护 503 不触发保护', async () => {
    const state = createServer();
    await mountWorkspace({ state });
    const original = globalThis.fetch.getMockImplementation();
    const body = deferred();
    let parsing = false;
    globalThis.fetch.mockImplementation(async (target, init = {}) => {
      if (String(target) === '/api/renew-body' && (init.method || 'GET') === 'GET') {
        return {
          status: 503,
          ok: false,
          headers: new Headers(),
          text: () => {
            parsing = true;
            return body.promise;
          },
        };
      }
      return original(target, init);
    });
    const request = api.get('/api/renew-body');
    await settle();
    expect(parsing).toBe(true);
    localStorage.setItem('crf_token', `${fakeJwt()}-switch-during-body-parse`);
    body.resolve(JSON.stringify({ code: 'recovery_blocked', detail: SYNTHETIC_DETAIL }));
    await expect(request).rejects.toMatchObject({ status: 503 });
    await settle();

    expect(maintenanceDialog()).toBeNull();
    await api.post('/api/synthetic', {});
    expect(state.writes).toEqual([['POST', '/api/synthetic']]);
  });

  it('已有保护后外部换令牌，新的维护通知不重绑原会话', async () => {
    const { wrapper, state } = await draftWorkspace('重绑保护草稿');
    state.syntheticGetMaintenance = 'recovery_in_progress';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    await expectMaintenanceDialogOpen();
    const replacement = `${fakeJwt()}-newer-notice-external`;
    localStorage.setItem('crf_token', replacement);
    state.syntheticGetMaintenance = 'recovery_blocked';
    await expect(api.get('/api/synthetic')).rejects.toMatchObject({ status: 503 });
    await settle();
    const start = state.calls.length;

    await beginCheck();
    await confirmCheck();

    expect(callsAfter(state, start)).toEqual([]);
    expect(maintenanceDialog()?.open).toBe(true);
    expect(localStorage.getItem('crf_token')).toBe(replacement);
    expect(dialogText()).toContain('登录状态已变化');
    expect(draftInput(wrapper).element.value).toBe('重绑保护草稿');
  });

  it('页面内续期后迟到的 401 与成功写回仍严格比较请求令牌', async () => {
    const expired = recordAuthExpired();
    try {
      const state = createServer();
      const { wrapper } = await mountWorkspace({ state });
      const renewed = `${fakeJwt()}-strict-renewal`;
      const lateRefreshed = `${fakeJwt()}-strict-late-refresh`;
      const original = globalThis.fetch.getMockImplementation();
      const pending401 = deferred();
      const pendingOk = deferred();
      globalThis.fetch.mockImplementation(async (target, init = {}) => {
        const verb = init.method || 'GET';
        if (String(target) === '/api/strict-late-401') return pending401.promise;
        if (String(target) === '/api/strict-late-ok') return pendingOk.promise;
        if (String(target) === '/api/projects' && verb === 'GET') {
          return jsonResponse(state.projectList, { headers: { 'X-Refreshed-Token': renewed } });
        }
        return original(target, init);
      });
      const late401 = api.get('/api/strict-late-401');
      const lateOk = api.get('/api/strict-late-ok');
      await settle();
      await expect(api.get('/api/projects')).resolves.toEqual(state.projectList);
      expect(localStorage.getItem('crf_token')).toBe(renewed);
      pending401.resolve(jsonResponse({ detail: '未授权' }, { status: 401 }));
      await expect(late401).rejects.toMatchObject({ status: 401 });
      expect(localStorage.getItem('crf_token')).toBe(renewed);
      expect(expired.events).toEqual([]);
      pendingOk.resolve(jsonResponse({ ok: true }, { headers: { 'X-Refreshed-Token': lateRefreshed } }));
      await expect(lateOk).resolves.toEqual({ ok: true });
      await settle();

      expect(localStorage.getItem('crf_token')).toBe(renewed);
      expect(maintenanceDialog()).toBeNull();
      expect(wrapper.findComponent(LoginView).exists()).toBe(false);
    } finally {
      expired.stop();
    }
  });
});
