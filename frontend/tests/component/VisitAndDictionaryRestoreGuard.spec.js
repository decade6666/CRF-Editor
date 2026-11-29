import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { ref } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import VisitsTab from '../../src/components/VisitsTab.vue';
import CodelistsTab from '../../src/components/CodelistsTab.vue';
import { api } from '../../src/composables/useApi.js';
import { body, buttonByText, dialogByTitle, formItem, settle } from './appTestHarness.js';

const sortable = vi.hoisted(() => ({ instances: [] }));
vi.mock('sortablejs', () => ({ default: { create: (_element, options) => {
  sortable.instances.push(options);
  return { destroy() {}, option() {} };
} } }));

const BEFORE = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r3"';
const REPLACED = '"crf-design-v1:p5:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb:r100"';

function stage({ mixedForms = false } = {}) {
  const state = {
    revision: BEFORE, writes: [],
    visits: [{ id: 1, name: '原访视', code: 'V1', sequence: 1 }],
    forms: [{ id: 7, name: '待添加表单', code: 'F1', order_index: 1 }],
    matrix: { 1: {} },
    codelists: [{ id: 3, name: '原字典', code: 'CL1', description: '', order_index: 1,
      options: [{ id: 4, code: '1', decode: '原选项', order_index: 1 }] }],
  };
  const respond = (data, status = 200, revision = state.revision) => new Response(status === 204 ? null : JSON.stringify(data), {
    status, headers: status < 400 ? { 'X-CRF-Design-Revision': revision } : {},
  });
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
    const method = options.method || 'GET';
    if (method === 'GET') {
      if (url === '/api/projects/5/visits') return respond(state.visits);
      if (url === '/api/projects/5/forms') return respond(state.forms, 200, mixedForms ? REPLACED : state.revision);
      if (url === '/api/projects/5/visit-form-matrix') return respond({ visits: state.visits, forms: state.forms, matrix: state.matrix });
      if (url === '/api/projects/5/codelists') return respond(state.codelists);
      if (url.endsWith('/references') || url.includes('/references?')) return respond([]);
      throw new Error(`Unscripted read: ${url}`);
    }
    const payload = options.body ? JSON.parse(options.body) : null;
    if (url.includes('/batch-references')) return respond(Object.fromEntries(payload.ids.map((id) => [id, []])));
    const call = { url, method, revision: options.headers?.['If-Match'], payload };
    state.writes.push(call);
    if (method === 'POST' && url === '/api/projects/5/visits') {
      const created = { id: 9, ...payload, sequence: state.visits.length + 1 };
      state.visits.push(created);
      return respond(created);
    }
    const identity = (tag) => /^"crf-design-v1:p5:([0-9a-f]{32}):r[0-9]+"$/.exec(tag || '')?.[1];
    if (!call.revision) return respond({ detail: '缺少已加载状态', code: 'PRECONDITION_REQUIRED' }, 428);
    if (!identity(call.revision) || identity(call.revision) !== identity(state.revision)) return respond({ detail: '项目已恢复，旧输入未提交，请明确重新载入', code: 'STALE_STATE' }, 409);
    const orderRows = (rows, key) => payload.map((id, index) => ({ ...rows.find((row) => row.id === id), [key]: index + 1 }));
    if (method === 'POST' && url === '/api/projects/5/visits/reorder') state.visits = orderRows(state.visits, 'sequence');
    else if (method === 'POST' && url === '/api/projects/5/codelists/reorder') state.codelists = orderRows(state.codelists, 'order_index');
    else if (method === 'POST' && url === '/api/projects/5/codelists/3/options/reorder') state.codelists[0].options = orderRows(state.codelists[0].options, 'order_index');
    else if (method === 'POST' && url === '/api/visits/1/forms/reorder') state.matrix[1] = Object.fromEntries(payload.map((id, index) => [id, index + 1]));
    else if (method === 'PUT' && url === '/api/projects/5/visits/1') Object.assign(state.visits[0], payload);
    else if (method === 'PUT' && url === '/api/projects/5/codelists/3') Object.assign(state.codelists[0], payload);
    else if (method === 'PUT' && url === '/api/projects/5/codelists/3/options/4') Object.assign(state.codelists[0].options[0], payload);
    else if (method === 'POST' && url === '/api/projects/5/codelists/3/options') state.codelists[0].options.push({ id: 9, ...payload });
    else if (method === 'DELETE' && url === '/api/projects/5/codelists/3/options/4') state.codelists[0].options = [];
    else if (method === 'POST' && url === '/api/projects/5/codelists/3/options/batch-delete') {
      state.codelists[0].options = state.codelists[0].options.filter((option) => !payload.ids.includes(option.id));
      return respond({ deleted: payload.ids.length });
    }
    else if (method === 'POST' && url === '/api/visits/1/forms/7') state.matrix[1][7] = 1;
    else if (method === 'DELETE' && url === '/api/visits/1/forms/7') delete state.matrix[1][7];
    else if (method === 'POST' && url.endsWith('/copy')) return respond({ id: 9 });
    else if (method === 'POST' && url.endsWith('/batch-delete')) return respond({ deleted: payload.ids.length });
    else throw new Error(`Unscripted write: ${method} ${url}`);
    return respond({ ok: true });
  });
  state.rotate = () => {
    state.revision = REPLACED;
    state.visits = [{ ...state.visits[0], name: '恢复后的访视' }];
    state.codelists = [{ ...state.codelists[0], name: '恢复后的字典', options: [{ id: 4, code: '1', decode: '恢复后的选项', order_index: 1 }] }];
  };
  return state;
}

async function mountTab(component, extraProps = {}) {
  const refreshKey = ref(0);
  const wrapper = mount(component, {
    attachTo: document.body,
    props: { projectId: 5, ...extraProps },
    global: { provide: { refreshKey, editMode: ref(true) } },
  });
  await settle();
  return { wrapper, refreshKey };
}

async function refresh(refreshKey) {
  api.invalidateCache('/api/projects/5');
  refreshKey.value += 1;
  await settle();
}

async function selectFirstRow(wrapper) {
  await wrapper.get('.el-table__body-wrapper tbody tr.el-table__row').trigger('click');
  await settle();
}

async function singleVisit(wrapper) {
  await wrapper.get('.visit-flow-header .el-switch').trigger('click');
  await settle();
  await selectFirstRow(wrapper);
  await wrapper.get('.el-select').trigger('click');
  await settle();
  const option = body().findAll('.el-select-dropdown__item').find((entry) => entry.text().includes('待添加表单'));
  expect(option).toBeTruthy();
  await option.trigger('click');
  await settle();
}

beforeEach(() => {
  sortable.instances.length = 0;
  localStorage.setItem('crf_token', 'visit-dictionary-seed-session');
  api.clearAllCache();
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
});

describe('RWG management orders · project publication versus projection rollback', () => {
  it.each(['success', 'refused'])('an option order %s after switching dictionaries never takes over the newer selection', async (outcome) => {
    const state = stage();
    state.codelists[0].options.push({ id: 5, code: '2', decode: '第二选项', order_index: 2 });
    state.codelists.push({ id: 8, name: '另一字典', order_index: 2, options: [{ id: 10, code: 'X', decode: '另一选项', order_index: 1 }] });
    const { wrapper } = await mountTab(CodelistsTab);
    await selectFirstRow(wrapper);
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation((url, options = {}) => {
      if (options.method === 'POST' && url.endsWith('/options/reorder')) return new Promise((resolve) => {
        finish = async () => resolve(outcome === 'success' ? await baseFetch(url, options) : new Response('{"detail":"写入被拒绝"}', { status: 500 }));
      });
      return baseFetch(url, options);
    });
    await wrapper.findAll('.el-table')[1].findAll('.ordinal-cell')[0].trigger('dblclick');
    const input = wrapper.findAll('.el-table')[1].get('.el-input-number input');
    await input.setValue('2');
    await input.trigger('keyup.enter');
    await settle();
    await wrapper.findAll('.el-table')[0].findAll('.el-table__row')[1].trigger('click');
    await settle();
    await finish();
    await settle();

    expect(wrapper.findAll('.el-table')[1].text()).toContain('另一选项');
    expect(wrapper.findAll('.el-table')[1].text()).not.toContain('第二选项');
    await selectFirstRow(wrapper);
    expect(wrapper.findAll('.el-table')[1].findAll('.el-table__row')[0].text()).toContain(outcome === 'success' ? '第二选项' : '原选项');
  });

  it.each([
    ['visits', 'ordinal'], ['visits', 'drag'],
    ['dictionaries', 'ordinal'], ['dictionaries', 'drag'],
    ['options', 'ordinal'], ['options', 'drag'],
    ['relations', 'ordinal'], ['relations', 'drag'],
  ])('a committed %s %s still refreshes after another projection is installed', async (kind, mode) => {
    const state = stage();
    state.visits.push({ id: 2, name: '第二访视', code: 'V2', sequence: 2 });
    state.matrix[2] = {};
    state.forms.push({ id: 8, name: '第二表单', code: 'F2', order_index: 2 });
    state.codelists.push({ id: 8, name: '第二字典', order_index: 2, options: [] });
    state.codelists[0].options.push({ id: 5, code: '2', decode: '第二选项', order_index: 2 });
    if (kind === 'relations') state.matrix[1] = { 7: 1, 8: 2 };
    const dictionaries = kind === 'dictionaries' || kind === 'options';
    const { wrapper, refreshKey } = await mountTab(dictionaries ? CodelistsTab : VisitsTab, kind === 'relations' ? { workspace: 'flow' } : {});
    if (kind === 'relations') {
      await wrapper.get('.visit-flow-header .el-switch').trigger('click');
      await settle();
    }
    if (kind === 'relations' || kind === 'options') await selectFirstRow(wrapper);
    const tableIndex = kind === 'relations' || kind === 'options' ? 1 : 0;
    const table = () => wrapper.findAll('.el-table')[tableIndex];
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation((url, options = {}) => {
      if (options.method === 'POST' && url.endsWith('/reorder')) return new Promise((resolve) => { finish = async () => resolve(await baseFetch(url, options)); });
      return baseFetch(url, options);
    });
    let pending;
    if (mode === 'ordinal') {
      await table().findAll('.ordinal-cell')[0].trigger('dblclick');
      const input = table().get('.el-input-number input');
      await input.setValue('2');
      await input.trigger('keyup.enter');
    } else {
      const events = sortable.instances.at(-1);
      events.onStart();
      pending = events.onEnd({ oldIndex: 0, newIndex: 1 });
    }
    await settle();
    expect(finish).toBeTypeOf('function');
    await refresh(refreshKey);
    await finish();
    if (pending) await pending;
    await settle();

    const expected = { visits: '第二访视', dictionaries: '第二字典', options: '第二选项', relations: '第二表单' }[kind];
    expect(table().findAll('.el-table__row')[0].text()).toContain(expected);
    expect(table().find('.el-input-number').exists()).toBe(false);
    expect(state.writes).toHaveLength(1);
    expect(state.writes[0].revision).toBe(BEFORE);
  });
});

describe('RWG visits · frozen card and multi-projection commands', () => {
  it.each(['whole-first', 'matrix-first'])('an older whole load cannot replace a newer committed matrix (%s)', async (order) => {
    const state = stage();
    const { wrapper, refreshKey } = await mountTab(VisitsTab, { workspace: 'flow' });
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finishWhole;
    let finishMatrix;
    let matrixReads = 0;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const response = await baseFetch(url, options);
      if (options.method === 'POST') state.revision = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r4"';
      if (!options.method && url.endsWith('/visits') && !finishWhole) return new Promise((resolve) => { finishWhole = () => resolve(response); });
      if (!options.method && url.endsWith('/visit-form-matrix') && ++matrixReads === 2) return new Promise((resolve) => { finishMatrix = () => resolve(response); });
      return response;
    });
    await refresh(refreshKey);
    await wrapper.get('.matrix-cell').trigger('click');
    await settle();
    expect(state.matrix[1][7]).toBe(1);
    expect(finishWhole).toBeTypeOf('function');
    expect(finishMatrix).toBeTypeOf('function');

    const completions = order === 'whole-first' ? [finishWhole, finishMatrix] : [finishMatrix, finishWhole];
    for (const finish of completions) { finish(); await settle(); }

    expect(wrapper.get('.matrix-cell').classes()).toContain('checked');
    await wrapper.get('.matrix-cell').trigger('click');
    await settle();
    expect(state.writes).toHaveLength(2);
    expect(state.writes[1].method).toBe('DELETE');
    expect(state.writes[1].revision).toBe('"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r4"');
  });

  it('parent refresh after409 cannot reseed a dirty visit card', async () => {
    const state = stage();
    const { wrapper, refreshKey } = await mountTab(VisitsTab);
    await selectFirstRow(wrapper);
    await formItem(wrapper, '访视名称').get('input').setValue('我的访视草稿');
    state.rotate();
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();
    await refresh(refreshKey);
    expect(formItem(wrapper, '访视名称').get('input').element.value).toBe('我的访视草稿');
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();

    expect(state.writes.map((call) => call.revision)).toEqual([BEFORE, BEFORE]);
    expect(state.visits[0].name).toBe('恢复后的访视');
  });

  it('a successful save reload cannot replace visit input typed while that reload was pending', async () => {
    const state = stage();
    const { wrapper } = await mountTab(VisitsTab);
    await selectFirstRow(wrapper);
    await formItem(wrapper, '访视名称').get('input').setValue('已提交名称');
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const result = await baseFetch(url, options);
      if (!options.method && url === '/api/projects/5/visits') return new Promise((resolve) => { finish = () => resolve(result); });
      return result;
    });
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();
    await formItem(wrapper, '访视名称').get('input').setValue('重读期间的新输入');
    finish();
    await settle();

    expect(state.visits[0].name).toBe('已提交名称');
    expect(formItem(wrapper, '访视名称').get('input').element.value).toBe('重读期间的新输入');
  });

  it('an older creation cannot take over a reopened equal-content visit draft', async () => {
    const state = stage();
    const { wrapper } = await mountTab(VisitsTab);
    await wrapper.get('[aria-label="新增访视"]').trigger('click');
    await formItem(wrapper, '访视名称').get('input').setValue('同名新草稿');
    await formItem(wrapper, 'OID').get('input').setValue('NEWV');
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const result = await baseFetch(url, options);
      if (options.method === 'POST') return new Promise((resolve) => { finish = () => resolve(result); });
      return result;
    });
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();
    await buttonByText(wrapper, '取消').trigger('click');
    await wrapper.get('[aria-label="新增访视"]').trigger('click');
    await formItem(wrapper, '访视名称').get('input').setValue('同名新草稿');
    await formItem(wrapper, 'OID').get('input').setValue('NEWV');
    finish();
    await settle();

    expect(state.writes).toHaveLength(1);
    expect(wrapper.get('.pane-tool-slot').text()).toContain('新增访视');
    expect(formItem(wrapper, '访视名称').get('input').element.value).toBe('同名新草稿');
    expect(wrapper.findAll('.el-table__row').some((row) => row.text().includes('同名新草稿'))).toBe(true);
  });

  it('a matrix cell sends the exact displayed matrix tag', async () => {
    const state = stage();
    const { wrapper } = await mountTab(VisitsTab, { workspace: 'flow' });

    await wrapper.get('.matrix-cell').trigger('click');
    await settle();

    expect(state.writes).toHaveLength(1);
    expect(state.writes[0].revision).toBe(BEFORE);
    expect(state.matrix[1][7]).toBe(1);
  });

  it('a same-incarnation revision advance does not reject a displayed matrix command', async () => {
    const state = stage();
    const { wrapper } = await mountTab(VisitsTab, { workspace: 'flow' });
    state.revision = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r99"';

    await wrapper.get('.matrix-cell').trigger('click');
    await settle();

    expect(state.writes).toHaveLength(1);
    expect(state.writes[0].revision).toBe(BEFORE);
    expect(state.matrix[1][7]).toBe(1);
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('a single-visit add rejects mixed visit and form incarnations locally', async () => {
    const state = stage({ mixedForms: true });
    const { wrapper } = await mountTab(VisitsTab, { workspace: 'flow' });
    await singleVisit(wrapper);

    await buttonByText(wrapper, '添加').trigger('click');
    await settle();

    expect(state.writes).toEqual([]);
    expect(ElMessage.error).toHaveBeenCalled();
  });

  it('a chosen old form cannot borrow a fresh tag from a refreshed selector', async () => {
    const state = stage();
    const { wrapper, refreshKey } = await mountTab(VisitsTab, { workspace: 'flow' });
    await singleVisit(wrapper);
    state.rotate();
    await refresh(refreshKey);

    await buttonByText(wrapper, '添加').trigger('click');
    await settle();

    expect(state.writes.every((call) => call.revision === BEFORE)).toBe(true);
    expect(state.matrix[1][7]).toBeUndefined();
  });
});

describe('RWG dictionary/options · frozen modal and source rows', () => {
  it('an option committed after closing/reopening its modal still publishes without replacing the new draft', async () => {
    const state = stage();
    const { wrapper, refreshKey } = await mountTab(CodelistsTab);
    await selectFirstRow(wrapper);
    await wrapper.get('[aria-label="新增选项"]').trigger('click');
    await settle();
    let modal = dialogByTitle(wrapper, '新增选项');
    await formItem(modal, '标签').get('input').setValue('已提交选项');
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const response = await baseFetch(url, options);
      if (options.method === 'POST' && url.endsWith('/options')) return new Promise((resolve) => { finish = () => resolve(response); });
      return response;
    });
    await buttonByText(modal, '确定').trigger('click');
    await settle();
    expect(state.writes).toHaveLength(1);
    await buttonByText(modal, '取消').trigger('click');
    await settle();
    await wrapper.get('[aria-label="新增选项"]').trigger('click');
    await settle();
    modal = dialogByTitle(wrapper, '新增选项');
    await formItem(modal, '标签').get('input').setValue('下一份选项草稿');
    finish();
    await settle();

    expect(wrapper.findAll('.el-table')[1].text()).toContain('已提交选项');
    expect(formItem(modal, '标签').get('input').element.value).toBe('下一份选项草稿');
    expect(modal.isVisible()).toBe(true);
    expect(refreshKey.value).toBeGreaterThan(0);
    expect(state.writes).toHaveLength(1);
  });

  it.each(['single', 'batch'])('a committed %s option delete publishes after dictionary selection changes', async (mode) => {
    const state = stage();
    state.codelists.push({ id: 8, name: '另一字典', order_index: 2, options: [{ id: 10, code: 'X', decode: '另一选项', order_index: 1 }] });
    const { wrapper, refreshKey } = await mountTab(CodelistsTab);
    await selectFirstRow(wrapper);
    const optionsTable = wrapper.findAll('.el-table')[1];
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const response = await baseFetch(url, options);
      if (options.method === 'DELETE' || (options.method === 'POST' && url.endsWith('/options/batch-delete'))) return new Promise((resolve) => { finish = () => resolve(response); });
      return response;
    });
    if (mode === 'batch') {
      await optionsTable.get('.el-table__row .el-checkbox input').setValue(true);
      await wrapper.get('[aria-label="批量删除选项"]').trigger('click');
    } else await optionsTable.get('[aria-label="删除"]').trigger('click');
    await settle();
    expect(finish).toBeTypeOf('function');
    await wrapper.findAll('.el-table')[0].findAll('.el-table__row')[1].trigger('click');
    await settle();
    finish();
    await settle();

    expect(wrapper.findAll('.el-table')[1].text()).toContain('另一选项');
    expect(refreshKey.value).toBeGreaterThan(0);
    await selectFirstRow(wrapper);
    expect(wrapper.findAll('.el-table')[1].text()).not.toContain('原选项');
    expect(state.writes).toHaveLength(1);
  });

  it('dictionary edit preserves original input and tag after409 plus fresh parent list', async () => {
    const state = stage();
    const { wrapper, refreshKey } = await mountTab(CodelistsTab);
    await wrapper.get('[aria-label="编辑"]').trigger('click');
    await settle();
    const modal = dialogByTitle(wrapper, '编辑字典');
    await formItem(modal, '名称').get('input').setValue('我的字典名称');
    state.rotate();
    await buttonByText(modal, '确定').trigger('click');
    await settle();
    await refresh(refreshKey);
    await buttonByText(modal, '确定').trigger('click');
    await settle();

    expect(state.writes.map((call) => call.revision)).toEqual([BEFORE, BEFORE]);
    expect(formItem(modal, '名称').get('input').element.value).toBe('我的字典名称');
    expect(state.codelists[0].name).toBe('恢复后的字典');
  });

  it('option creation targets the dictionary seed captured when its modal opened', async () => {
    const state = stage();
    const { wrapper, refreshKey } = await mountTab(CodelistsTab);
    await selectFirstRow(wrapper);
    await wrapper.get('[aria-label="新增选项"]').trigger('click');
    await settle();
    const modal = dialogByTitle(wrapper, '新增选项');
    await formItem(modal, '标签').get('input').setValue('我的新选项');
    state.rotate();
    await refresh(refreshKey);

    await buttonByText(modal, '确定').trigger('click');
    await settle();

    expect(state.writes).toHaveLength(1);
    expect(state.writes[0].revision).toBe(BEFORE);
    expect(formItem(modal, '标签').get('input').element.value).toBe('我的新选项');
    expect(state.codelists[0].options).toHaveLength(1);
  });

  it('an older same-incarnation dictionary modal tag remains a valid management precondition', async () => {
    const state = stage();
    const { wrapper } = await mountTab(CodelistsTab);
    await wrapper.get('[aria-label="编辑"]').trigger('click');
    await settle();
    const modal = dialogByTitle(wrapper, '编辑字典');
    await formItem(modal, '名称').get('input').setValue('普通并发后仍可保存');
    state.revision = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r99"';

    await buttonByText(modal, '确定').trigger('click');
    await settle();

    expect(state.writes).toHaveLength(1);
    expect(state.writes[0].revision).toBe(BEFORE);
    expect(state.codelists[0].name).toBe('普通并发后仍可保存');
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it('dictionary copy carries its source row tag with no prewrite refresh', async () => {
    const state = stage();
    const { wrapper } = await mountTab(CodelistsTab);

    await wrapper.get('[aria-label="复制"]').trigger('click');
    await settle();

    expect(state.writes).toHaveLength(1);
    expect(state.writes[0].revision).toBe(BEFORE);
  });
});
