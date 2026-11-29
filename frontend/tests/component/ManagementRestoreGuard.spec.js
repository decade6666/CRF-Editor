// Real components + real useApi/Response headers. The scripted transport never refreshes a write tag.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { ref } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import UnitsTab from '../../src/components/UnitsTab.vue';
import ProjectInfoTab from '../../src/components/ProjectInfoTab.vue';
import CodelistQuickEditDialog from '../../src/components/CodelistQuickEditDialog.vue';
import { api } from '../../src/composables/useApi.js';
import { buttonByText, chooseFiles, formItem, settle } from './appTestHarness.js';

const sortable = vi.hoisted(() => ({ instances: [] }));
vi.mock('sortablejs', () => ({ default: { create: (_element, options) => {
  sortable.instances.push(options);
  return { destroy() {}, option() {} };
} } }));

const BEFORE = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r3"';
const REPLACED = '"crf-design-v1:p5:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb:r100"';
const project = (name = '当前详情') => ({ id: 5, name, version: '1', db_type: '其他', company_logo_path: null });
const unit = (symbol = '原单位') => ({ id: 2, project_id: 5, code: 'KG', symbol, order_index: 1 });
const dictionary = () => ({ id: 3, name: '原字典', description: '', options: [{ id: 4, code: '1', decode: '原标签' }] });

function transport({ omitRevision = false } = {}) {
  const state = { revision: BEFORE, project: project(), units: [unit()], dictionary: dictionary(), writes: [], reads: [] };
  const response = (data, status = 200) => new Response(status === 204 ? null : JSON.stringify(data), {
    status,
    headers: omitRevision || status >= 400 ? {} : { 'X-CRF-Design-Revision': state.revision },
  });
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
    const method = options.method || 'GET';
    if (method === 'GET') {
      state.reads.push(url);
      if (url === '/api/projects/5') return response(state.project);
      if (url === '/api/projects/5/units') return response(state.units);
      if (url === '/api/organization-presets' || url.endsWith('/references') || url.includes('/references?')) return response([]);
      throw new Error(`Unscripted read: ${url}`);
    }
    if (method === 'POST' && url.includes('/batch-references')) {
      return response(Object.fromEntries(JSON.parse(options.body).ids.map((id) => [id, []])));
    }
    const entry = { url, method, revision: options.headers?.['If-Match'], body: options.body };
    state.writes.push(entry);
    if (method === 'POST' && url === '/api/projects/5/units') {
      const created = { id: 9, project_id: 5, ...JSON.parse(options.body), order_index: state.units.length + 1 };
      state.units.push(created);
      return response(created);
    }
    const identity = (tag) => /^"crf-design-v1:p5:([0-9a-f]{32}):r[0-9]+"$/.exec(tag || '')?.[1];
    if (!entry.revision) return response({ detail: '缺少已加载的设计状态', code: 'PRECONDITION_REQUIRED' }, 428);
    if (!identity(entry.revision) || identity(entry.revision) !== identity(state.revision)) {
      return response({ detail: '项目已恢复或替换，当前输入已保留，请明确重新载入', code: 'STALE_STATE' }, 409);
    }
    if (method === 'POST' && url === '/api/projects/5/units/reorder') {
      state.units = JSON.parse(options.body).map((id, index) => ({ ...state.units.find((row) => row.id === id), order_index: index + 1 }));
      return response(null, 204);
    }
    if (method === 'PUT' && url === '/api/projects/5/profile') {
      state.project = { ...state.project, ...JSON.parse(options.body.get('metadata')) };
      return response(state.project);
    }
    if (method === 'PUT' && url === '/api/units/2') {
      state.units[0] = { ...state.units[0], ...JSON.parse(options.body) };
      return response(state.units[0]);
    }
    if (method === 'PUT' && url === '/api/projects/5/codelists/3/snapshot') {
      state.dictionary = { ...state.dictionary, ...JSON.parse(options.body) };
      return response(state.dictionary);
    }
    if (method === 'DELETE' && url === '/api/units/2') {
      state.units = [];
      return response(null, 204);
    }
    throw new Error(`Unscripted write: ${method} ${url}`);
  });
  state.rotate = () => {
    state.revision = REPLACED;
    state.project = project('恢复后的项目');
    state.units = [unit('恢复后的单位')];
    state.dictionary = { ...dictionary(), name: '恢复后的字典' };
  };
  return state;
}

async function clickSave(wrapper) {
  await buttonByText(wrapper, '保存').trigger('click');
  await settle();
}

async function selectUnit(wrapper) {
  await wrapper.get('.el-table__body-wrapper tbody tr.el-table__row').trigger('click');
  await settle();
}

beforeEach(() => {
  sortable.instances.length = 0;
  localStorage.setItem('crf_token', 'management-test-session');
  api.clearAllCache();
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm');
});

describe('RWG ProjectInfo · detail-derived draft and frozen profile seed', () => {
  it('initializes metadata from one detail body/tag instead of an older App project-list object', async () => {
    const state = transport();
    const wrapper = mount(ProjectInfoTab, { props: { project: project('过期列表名称') } });
    await settle();

    expect(formItem(wrapper, '项目名称').get('input').element.value).toBe('当前详情');
    await clickSave(wrapper);
    expect(state.writes[0].revision).toBe(BEFORE);
    expect(JSON.parse(state.writes[0].body.get('metadata')).name).toBe('当前详情');
  });

  it('409 and same-id parent refresh retain the draft and original tag until explicit reload', async () => {
    const state = transport();
    const wrapper = mount(ProjectInfoTab, { props: { project: project() } });
    await settle();
    await formItem(wrapper, '项目名称').get('input').setValue('我的未保存名称');
    state.rotate();

    await clickSave(wrapper);
    await wrapper.setProps({ project: project('父列表的新名称') });
    await settle();
    expect(formItem(wrapper, '项目名称').get('input').element.value).toBe('我的未保存名称');
    await clickSave(wrapper);
    expect(state.writes.map((write) => write.revision)).toEqual([BEFORE, BEFORE]);
    expect(state.project.name).toBe('恢复后的项目');

    await buttonByText(wrapper, '重新载入资料').trigger('click');
    await settle();
    expect(formItem(wrapper, '项目名称').get('input').element.value).toBe('恢复后的项目');
    await formItem(wrapper, '项目名称').get('input').setValue('重新载入后编辑');
    await clickSave(wrapper);
    expect(state.writes.at(-1).revision).toBe(REPLACED);
    expect(state.project.name).toBe('重新载入后编辑');
  });
});

describe('RWG ProjectInfo · late responses preserve newer input and Logo drafts', () => {
  it('a held profile response cannot clear newer metadata or authorize it with the response tag', async () => {
    const state = transport();
    const wrapper = mount(ProjectInfoTab, { props: { project: project() } });
    await settle();
    await formItem(wrapper, '项目名称').get('input').setValue('已提交名称');
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const result = await baseFetch(url, options);
      if (options.method === 'PUT' && !finish) return new Promise((resolve) => {
        finish = () => {
          result.headers.set('X-CRF-Design-Revision', state.revision);
          resolve(result);
        };
      });
      return result;
    });
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();
    await formItem(wrapper, '项目名称').get('input').setValue('请求之后的新草稿');
    state.revision = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r4"';
    finish();
    await settle();

    expect(formItem(wrapper, '项目名称').get('input').element.value).toBe('请求之后的新草稿');
    await clickSave(wrapper);
    expect(state.writes.map((write) => write.revision)).toEqual([BEFORE, BEFORE]);
    expect(state.project.name).toBe('请求之后的新草稿');
  });

  it('a held save cannot clear a subsequently chosen upload', async () => {
    transport();
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:new-draft');
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
    const wrapper = mount(ProjectInfoTab, { props: { project: project() } });
    await settle();
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const result = await baseFetch(url, options);
      if (options.method === 'PUT') return new Promise((resolve) => { finish = () => resolve(result); });
      return result;
    });
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();
    const file = new File(['new bitmap'], 'new.png', { type: 'image/png' });
    await chooseFiles(wrapper.get('input[type="file"]'), [file]);
    finish();
    await settle();

    expect(wrapper.get('img[alt="项目 Logo"]').attributes('src')).toBe('blob:new-draft');
    expect(URL.revokeObjectURL).not.toHaveBeenCalledWith('blob:new-draft');
  });

  it('a late original Logo cannot overwrite a newer uploaded preview', async () => {
    const state = transport();
    state.project.company_logo_path = 'logos/original.png';
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:new-draft');
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation((url, options = {}) => {
      if (url === '/api/projects/5/logo') return new Promise((resolve) => { finish = resolve; });
      return baseFetch(url, options);
    });
    const wrapper = mount(ProjectInfoTab, { props: { project: project() } });
    await settle();
    await chooseFiles(wrapper.get('input[type="file"]'), [new File(['new'], 'new.png', { type: 'image/png' })]);
    finish(new Response(new Blob(['old'])));
    await settle();

    expect(wrapper.get('img[alt="项目 Logo"]').attributes('src')).toBe('blob:new-draft');
    expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
  });

  it('a committed response without a tag blocks repeat save until explicit detail reload', async () => {
    const state = transport();
    const wrapper = mount(ProjectInfoTab, { props: { project: project() } });
    await settle();
    await formItem(wrapper, '项目名称').get('input').setValue('已提交但需核对');
    const baseFetch = globalThis.fetch.getMockImplementation();
    let omitOnce = true;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const result = await baseFetch(url, options);
      if (options.method === 'PUT' && omitOnce) {
        omitOnce = false;
        return new Response(JSON.stringify(state.project));
      }
      return result;
    });
    await clickSave(wrapper);
    expect(formItem(wrapper, '项目名称').get('input').element.value).toBe('已提交但需核对');
    expect(buttonByText(wrapper, '保存').attributes('disabled')).toBeDefined();
    expect(ElMessage.error.mock.calls.at(-1)?.[0]).toContain('操作已提交');
    expect(ElMessage.error.mock.calls.at(-1)?.[0]).not.toContain('保存失败');
    await clickSave(wrapper);
    expect(state.writes).toHaveLength(1);
    expect(wrapper.emitted('updated')).toBeUndefined();

    state.rotate();
    await buttonByText(wrapper, '重新载入资料').trigger('click');
    await settle();
    expect(formItem(wrapper, '项目名称').get('input').element.value).toBe('恢复后的项目');
    await clickSave(wrapper);
    expect(state.writes.at(-1).revision).toBe(REPLACED);
  });

  it('a disposed profile host cannot publish a late save into its former parent', async () => {
    transport();
    const wrapper = mount(ProjectInfoTab, { props: { project: project() } });
    await settle();
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const result = await baseFetch(url, options);
      if (options.method === 'PUT') return new Promise((resolve) => { finish = () => resolve(result); });
      return result;
    });
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();
    wrapper.unmount();
    finish();
    await settle();

    expect(wrapper.emitted('updated')).toBeUndefined();
    expect(ElMessage.success).not.toHaveBeenCalled();
  });
});

describe('RWG Units · card and confirmation retain their originating seeds', () => {
  it('a fresh list cannot upgrade an open dirty card after two refused saves', async () => {
    const state = transport();
    const refreshKey = ref(0);
    const wrapper = mount(UnitsTab, { props: { projectId: 5 }, global: { provide: { refreshKey } } });
    await settle();
    await selectUnit(wrapper);
    await formItem(wrapper, '单位符号').get('input').setValue('我的单位草稿');
    state.rotate();
    await clickSave(wrapper);
    api.invalidateCache('/api/projects/5/units');
    refreshKey.value += 1;
    await settle();
    expect(formItem(wrapper, '单位符号').get('input').element.value).toBe('我的单位草稿');
    await clickSave(wrapper);

    expect(state.writes.map((write) => write.revision)).toEqual([BEFORE, BEFORE]);
    expect(state.units[0].symbol).toBe('恢复后的单位');
    await selectUnit(wrapper);
    await formItem(wrapper, '单位符号').get('input').setValue('重新选择后的编辑');
    await clickSave(wrapper);
    expect(state.writes.at(-1).revision).toBe(REPLACED);
    expect(state.units[0].symbol).toBe('重新选择后的编辑');
  });

  it('a missing loaded tag keeps the card input and sends no mutation', async () => {
    const state = transport({ omitRevision: true });
    const wrapper = mount(UnitsTab, { props: { projectId: 5 } });
    await settle();
    await selectUnit(wrapper);
    await formItem(wrapper, '单位符号').get('input').setValue('仍在编辑');

    await clickSave(wrapper);

    expect(state.writes).toEqual([]);
    expect(formItem(wrapper, '单位符号').get('input').element.value).toBe('仍在编辑');
    expect(ElMessage.error).toHaveBeenCalled();
  });

  it('a held delete confirmation cannot borrow a refreshed replacement row tag', async () => {
    const state = transport();
    const refreshKey = ref(0);
    const wrapper = mount(UnitsTab, { props: { projectId: 5 }, global: { provide: { refreshKey } } });
    await settle();
    let confirm;
    ElMessageBox.confirm.mockImplementationOnce(() => new Promise((resolve) => { confirm = resolve; }));
    await wrapper.get('button[aria-label="删除"]').trigger('click');
    await settle();
    state.rotate();
    api.invalidateCache('/api/projects/5/units');
    refreshKey.value += 1;
    await settle();
    confirm('confirm');
    await settle();

    expect(state.writes).toHaveLength(1);
    expect(state.writes[0].revision).toBe(BEFORE);
    expect(state.units[0].symbol).toBe('恢复后的单位');
  });
});

describe('RWG Units · drag and batch commands retain original loaded rows', () => {
  it('a drag begun before replacement submits only its original tag and reports the refusal', async () => {
    const state = transport();
    state.units.push({ ...unit('第二单位'), id: 8, order_index: 2 });
    const wrapper = mount(UnitsTab, { props: { projectId: 5 } });
    await settle();
    const drag = sortable.instances.at(-1);
    drag.onStart();
    state.rotate();
    await drag.onEnd({ oldIndex: 0, newIndex: 1 });
    await settle();

    expect(state.writes).toHaveLength(1);
    expect(state.writes[0].revision).toBe(BEFORE);
    expect(state.writes[0].url).toBe('/api/projects/5/units/reorder');
    expect(ElMessage.warning.mock.calls.at(-1)?.[0]).toContain('重新载入');
    expect(wrapper.text()).toContain('恢复后的单位');
  });

  it('a held batch confirmation cannot borrow tags from a replacement list', async () => {
    const state = transport();
    const refreshKey = ref(0);
    const wrapper = mount(UnitsTab, { props: { projectId: 5 }, global: { provide: { refreshKey } } });
    await settle();
    await wrapper.get('.el-table__body-wrapper tbody tr.el-table__row .el-checkbox input').setValue(true);
    let confirm;
    ElMessageBox.confirm.mockImplementationOnce(() => new Promise((resolve) => { confirm = resolve; }));
    await wrapper.get('[aria-label="批量删除单位"]').trigger('click');
    await settle();
    state.rotate();
    api.invalidateCache('/api/projects/5/units');
    refreshKey.value += 1;
    await settle();
    confirm('confirm');
    await settle();

    expect(state.writes).toHaveLength(1);
    expect(state.writes[0].revision).toBe(BEFORE);
    expect(state.writes[0].url).toBe('/api/projects/5/units/batch-delete');
    expect(state.units[0].symbol).toBe('恢复后的单位');
  });
});

describe('RWG review regressions · real request and input ownership', () => {
  it.each(['ordinal', 'drag'])('a committed %s order publishes after an intervening list refresh', async (mode) => {
    const state = transport();
    state.units.push({ ...unit('第二单位'), id: 8, order_index: 2 });
    const refreshKey = ref(0);
    const wrapper = mount(UnitsTab, { props: { projectId: 5 }, global: { provide: { refreshKey } } });
    await settle();
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    let suppliedTag;
    globalThis.fetch.mockImplementation((url, options = {}) => {
      if (options.method === 'POST' && url.endsWith('/reorder')) {
        suppliedTag = options.headers['If-Match'];
        return new Promise((resolve) => { finish = async () => resolve(await baseFetch(url, options)); });
      }
      return baseFetch(url, options);
    });
    let pending;
    if (mode === 'ordinal') {
      await wrapper.findAll('.ordinal-cell')[0].trigger('dblclick');
      const input = wrapper.get('.el-input-number input');
      await input.setValue('2');
      await input.trigger('keyup.enter');
    } else {
      const events = sortable.instances.at(-1);
      events.onStart();
      pending = events.onEnd({ oldIndex: 0, newIndex: 1 });
    }
    await settle();
    expect(finish).toBeTypeOf('function');
    api.invalidateCache('/api/projects/5/units');
    refreshKey.value += 1;
    await settle();
    expect(wrapper.findAll('.el-table__row')[0].text()).toContain('原单位');
    await finish();
    if (pending) await pending;
    await settle();

    expect(state.units[0].id).toBe(8);
    expect(wrapper.findAll('.el-table__row')[0].text()).toContain('第二单位');
    expect(wrapper.find('.el-input-number').exists()).toBe(false);
    expect(suppliedTag).toBe(BEFORE);
    expect(state.writes).toHaveLength(1);
  });

  it('an ordinal whose displayed projection changed before Enter closes with a visible refusal', async () => {
    const state = transport();
    state.units.push({ ...unit('第二单位'), id: 8, order_index: 2 });
    const refreshKey = ref(0);
    const wrapper = mount(UnitsTab, { props: { projectId: 5 }, global: { provide: { refreshKey } } });
    await settle();
    await wrapper.findAll('.ordinal-cell')[0].trigger('dblclick');
    const input = wrapper.get('.el-input-number input');
    await input.setValue('2');
    state.units[0].symbol = '外部刷新单位';
    api.invalidateCache('/api/projects/5/units');
    refreshKey.value += 1;
    await settle();
    await input.trigger('keyup.enter');
    await settle();

    expect(state.writes).toHaveLength(0);
    expect(wrapper.find('.el-input-number').exists()).toBe(false);
    expect(ElMessage.warning.mock.calls.at(-1)?.[0]).toContain('列表已更新');
    expect(wrapper.findAll('.el-table__row')[0].text()).toContain('外部刷新单位');
  });

  it('a stale drop restores rendered row order without writing a reordered replacement list', async () => {
    const state = transport();
    state.units.push({ ...unit('第二单位'), id: 8, order_index: 2 });
    const refreshKey = ref(0);
    const wrapper = mount(UnitsTab, { props: { projectId: 5 }, global: { provide: { refreshKey } } });
    await settle();
    const events = sortable.instances.at(-1);
    events.onStart();
    state.units[0].symbol = '外部刷新单位';
    api.invalidateCache('/api/projects/5/units');
    refreshKey.value += 1;
    await settle();
    // Model the DOM move made by Sortable before its onEnd callback.
    const tbody = wrapper.get('.el-table__body-wrapper tbody').element;
    tbody.appendChild(tbody.querySelector('.el-table__row'));
    await events.onEnd({ oldIndex: 0, newIndex: 1 });
    await settle();

    expect(state.writes).toHaveLength(0);
    expect(ElMessage.warning.mock.calls.at(-1)?.[0]).toContain('列表已更新');
    expect(wrapper.findAll('.el-table__row')[0].text()).toContain('外部刷新单位');
  });

  it('ordinal Enter then blur still restores and reports a failed in-flight POST', async () => {
    const state = transport();
    state.units.push({ ...unit('第二单位'), id: 8, order_index: 2 });
    const { wrapper } = { wrapper: mount(UnitsTab, { props: { projectId: 5 } }) };
    await settle();
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation((url, options = {}) => {
      if (options.method === 'POST' && url.endsWith('/reorder')) return new Promise((resolve) => { finish = resolve; });
      return baseFetch(url, options);
    });
    await wrapper.findAll('.ordinal-cell')[0].trigger('dblclick');
    const input = wrapper.get('.el-input-number input');
    await input.setValue('2');
    await input.trigger('keyup.enter');
    await settle();
    await input.trigger('blur');
    finish(new Response(JSON.stringify({ detail: '暂不可用' }), { status: 500 }));
    await settle();

    const names = wrapper.findAll('.el-table__body-wrapper tbody tr.el-table__row').map((row) => row.text());
    expect(names[0]).toContain('原单位');
    expect(ElMessage.warning).toHaveBeenCalledWith('排序保存失败，已恢复');
  });

  it('an identity-rejected ordinal explains replacement and explicit reload', async () => {
    const state = transport();
    state.units.push({ ...unit('第二单位'), id: 8, order_index: 2 });
    const wrapper = mount(UnitsTab, { props: { projectId: 5 } });
    await settle();
    state.rotate();
    await wrapper.findAll('.ordinal-cell')[0].trigger('dblclick');
    const input = wrapper.get('.el-input-number input');
    await input.setValue('2');
    await input.trigger('keyup.enter');
    await settle();

    const message = ElMessage.warning.mock.calls.at(-1)?.[0];
    expect(message).toContain('项目');
    expect(message).toContain('重新载入');
  });

  it('a refused old reorder cannot roll a fresh replacement list back when recovery reads fail', async () => {
    const state = transport();
    state.units.push({ ...unit('第二单位'), id: 8, order_index: 2 });
    const refreshKey = ref(0);
    const wrapper = mount(UnitsTab, { props: { projectId: 5 }, global: { provide: { refreshKey } } });
    await settle();
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    let failReads = false;
    globalThis.fetch.mockImplementation((url, options = {}) => {
      if (options.method === 'POST' && url.endsWith('/reorder')) return new Promise((resolve) => { finish = resolve; });
      if (!options.method && url.endsWith('/units') && failReads) return Promise.resolve(new Response('{}', { status: 503 }));
      return baseFetch(url, options);
    });
    await wrapper.findAll('.ordinal-cell')[0].trigger('dblclick');
    const input = wrapper.get('.el-input-number input');
    await input.setValue('2');
    await input.trigger('keyup.enter');
    await settle();
    state.rotate();
    api.invalidateCache('/api/projects/5/units');
    refreshKey.value += 1;
    await settle();
    failReads = true;
    finish(new Response(JSON.stringify({ detail: '项目已恢复', code: 'STALE_STATE' }), { status: 409 }));
    await settle();

    expect(wrapper.text()).toContain('恢复后的单位');
    expect(wrapper.text()).not.toContain('第二单位');
  });

  it('a superseded save reload cannot reseed the unit card from the pre-save list', async () => {
    transport();
    const refreshKey = ref(0);
    const wrapper = mount(UnitsTab, { props: { projectId: 5 }, global: { provide: { refreshKey } } });
    await settle();
    await selectUnit(wrapper);
    await formItem(wrapper, '单位符号').get('input').setValue('保存后的新符号');
    const baseFetch = globalThis.fetch.getMockImplementation();
    const held = [];
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const result = await baseFetch(url, options);
      if (!options.method && url === '/api/projects/5/units') return new Promise((resolve) => held.push(() => resolve(result)));
      return result;
    });
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();
    api.invalidateCache('/api/projects/5/units');
    refreshKey.value += 1;
    await settle();
    expect(held).toHaveLength(2);
    held[0]();
    await settle();
    const afterSuperseded = formItem(wrapper, '单位符号').get('input').element.value;
    held[1]();
    await settle();

    expect(afterSuperseded).toBe('保存后的新符号');
    expect(formItem(wrapper, '单位符号').get('input').element.value).toBe('保存后的新符号');
  });

  it('departed auth during detail loading releases only its own busy flag without installing old data', async () => {
    transport();
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const result = await baseFetch(url, options);
      if (url === '/api/projects/5') return new Promise((resolve) => { finish = () => resolve(result); });
      return result;
    });
    const wrapper = mount(ProjectInfoTab, { props: { project: project() } });
    await settle();
    localStorage.setItem('crf_token', 'new-auth-session');
    finish();
    await settle();

    expect(buttonByText(wrapper, '重新载入资料').attributes('disabled')).toBeUndefined();
    expect(formItem(wrapper, '项目名称').get('input').element.value).not.toBe('当前详情');
    expect(wrapper.emitted('updated')).toBeUndefined();
  });

  it('departed auth during profile save releases busy without emitting into the new session', async () => {
    transport();
    const wrapper = mount(ProjectInfoTab, { props: { project: project() } });
    await settle();
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const result = await baseFetch(url, options);
      if (options.method === 'PUT') return new Promise((resolve) => { finish = () => resolve(result); });
      return result;
    });
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();
    localStorage.setItem('crf_token', 'new-auth-session');
    finish();
    await settle();

    expect(buttonByText(wrapper, '重新载入资料').attributes('disabled')).toBeUndefined();
    expect(wrapper.emitted('updated')).toBeUndefined();
  });

  it('a committed fresh unit still appears after selection changes without taking over that card', async () => {
    transport();
    const wrapper = mount(UnitsTab, { props: { projectId: 5 } });
    await settle();
    await wrapper.get('[aria-label="新增单位"]').trigger('click');
    await formItem(wrapper, '单位符号').get('input').setValue('已创建的新单位');
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const result = await baseFetch(url, options);
      if (options.method === 'POST') return new Promise((resolve) => { finish = () => resolve(result); });
      return result;
    });
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();
    await selectUnit(wrapper);
    finish();
    await settle();

    expect(wrapper.text()).toContain('已创建的新单位');
    expect(formItem(wrapper, '单位符号').get('input').element.value).toBe('原单位');
  });
});

describe('RWG Units · auth departure at each real command boundary', () => {
  it.each(['references', 'confirmation', 'mutation'])('save %s departure cancels only the obsolete completion', async (phase) => {
    const state = transport();
    const wrapper = mount(UnitsTab, { props: { projectId: 5 } });
    await settle();
    await selectUnit(wrapper);
    await formItem(wrapper, '单位符号').get('input').setValue('旧会话输入');
    const baseFetch = globalThis.fetch.getMockImplementation();
    const refs = [{ form_name: '表单', form_code: 'F', field_label: '字段', field_var: 'X' }];
    const respond = (data) => new Response(JSON.stringify(data), { headers: { 'X-CRF-Design-Revision': BEFORE } });
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      if (url === '/api/units/2/references') {
        if (phase === 'references') return new Promise((resolve) => { finish = () => resolve(respond(refs)); });
        return respond(refs);
      }
      const result = await baseFetch(url, options);
      if (options.method === 'PUT' && phase === 'mutation') return new Promise((resolve) => { finish = () => resolve(result); });
      return result;
    });
    if (phase === 'confirmation') ElMessageBox.confirm.mockImplementationOnce(() => new Promise((resolve) => { finish = () => resolve('confirm'); }));
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();
    const readsAtDeparture = state.reads.length;
    localStorage.setItem('crf_token', 'another-session');
    finish();
    await settle();

    expect(state.writes).toHaveLength(phase === 'mutation' ? 1 : 0);
    expect(state.reads).toHaveLength(readsAtDeparture);
    expect(formItem(wrapper, '单位符号').get('input').element.value).toBe('旧会话输入');
    expect(ElMessage.error).not.toHaveBeenCalled();
  });

  it.each(['references', 'confirmation', 'mutation'])('delete %s departure cannot act on the new session', async (phase) => {
    const state = transport();
    const wrapper = mount(UnitsTab, { props: { projectId: 5 } });
    await settle();
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      if (phase === 'references' && url.includes('/references?')) return new Promise((resolve) => { finish = () => resolve(new Response('[]')); });
      const result = await baseFetch(url, options);
      if (phase === 'mutation' && options.method === 'DELETE') return new Promise((resolve) => { finish = () => resolve(result); });
      return result;
    });
    if (phase === 'confirmation') ElMessageBox.confirm.mockImplementationOnce(() => new Promise((resolve) => { finish = () => resolve('confirm'); }));
    await wrapper.get('[aria-label="删除"]').trigger('click');
    await settle();
    const readsAtDeparture = state.reads.length;
    localStorage.setItem('crf_token', 'another-session');
    finish();
    await settle();

    expect(state.writes).toHaveLength(phase === 'mutation' ? 1 : 0);
    expect(state.reads).toHaveLength(readsAtDeparture);
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(ElMessage.success).not.toHaveBeenCalled();
  });

  it.each([false, true])('a list read failure is reported only while current (departed=%s)', async (departed) => {
    transport();
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation((url, options = {}) => {
      if (url.endsWith('/units')) return new Promise((_resolve, reject) => { finish = reject; });
      return baseFetch(url, options);
    });
    const wrapper = mount(UnitsTab, { props: { projectId: 5 } });
    await settle();
    if (departed) wrapper.unmount();
    finish(new Error('列表网络不可用'));
    await settle();

    expect(ElMessage.error).toHaveBeenCalledTimes(departed ? 0 : 1);
    if (!departed) expect(ElMessage.error).toHaveBeenCalledWith('单位列表刷新失败：列表网络不可用');
  });
});

describe('RWG ProjectInfo · explicit reload cancellation and late failures', () => {
  it.each(['cancel', 'close', new Error('确认暂不可用')])('rejected reload confirmation preserves the original input (%s)', async (reason) => {
    const state = transport();
    const wrapper = mount(ProjectInfoTab, { props: { project: project() } });
    await settle();
    await formItem(wrapper, '项目名称').get('input').setValue('保留的草稿');
    const reads = state.reads.length;
    ElMessageBox.confirm.mockRejectedValueOnce(reason);

    await buttonByText(wrapper, '重新载入资料').trigger('click');
    await settle();

    expect(formItem(wrapper, '项目名称').get('input').element.value).toBe('保留的草稿');
    expect(state.reads).toHaveLength(reads);
    expect(state.writes).toEqual([]);
    expect(ElMessage.error).toHaveBeenCalledTimes(reason instanceof Error ? 1 : 0);
  });

  it('a late refused save is silent after auth departure and releases its own busy flag', async () => {
    transport();
    const wrapper = mount(ProjectInfoTab, { props: { project: project() } });
    await settle();
    const baseFetch = globalThis.fetch.getMockImplementation();
    let finish;
    globalThis.fetch.mockImplementation((url, options = {}) => {
      if (options.method === 'PUT') return new Promise((resolve) => { finish = resolve; });
      return baseFetch(url, options);
    });
    await buttonByText(wrapper, '保存').trigger('click');
    await settle();
    localStorage.setItem('crf_token', 'another-session');
    finish(new Response(JSON.stringify({ detail: '旧会话失败' }), { status: 409 }));
    await settle();

    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(wrapper.emitted('updated')).toBeUndefined();
    expect(buttonByText(wrapper, '重新载入资料').attributes('disabled')).toBeUndefined();
  });
});

describe('RWG shared dictionary edit · opening tag and failure input', () => {
  it.each(['missing-tag', 'unreadable-body'])('a committed %s result keeps the draft and reports submission rather than failure', async (failure) => {
    const state = transport();
    const afterChange = vi.fn();
    const baseFetch = globalThis.fetch.getMockImplementation();
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      const response = await baseFetch(url, options);
      if (options.method === 'PUT') return failure === 'missing-tag'
        ? new Response('{}', { status: 200 })
        : new Response('not-json', { status: 200, headers: { 'X-CRF-Design-Revision': BEFORE } });
      return response;
    });
    const wrapper = mount(CodelistQuickEditDialog, { props: {
      modelValue: true, projectId: 5, mode: 'edit', codelistId: 3,
      codelists: [dictionary()], revision: BEFORE, afterChange,
    } });
    await settle();
    await formItem(wrapper.get('.el-dialog'), '名称').get('input').setValue('已经提交的字典草稿');
    await buttonByText(wrapper.get('.el-dialog'), '确定').trigger('click');
    await settle();

    expect(state.writes).toHaveLength(1);
    expect(afterChange).not.toHaveBeenCalled();
    expect(formItem(wrapper.get('.el-dialog'), '名称').get('input').element.value).toBe('已经提交的字典草稿');
    const message = ElMessage.error.mock.calls.at(-1)?.[0];
    expect(message).toContain('已提交');
    expect(message).not.toMatch(/保存未完成|保存失败/);
    expect(message).toContain('重新打开');
  });

  it('parent refresh after409 cannot reseed the original modal; explicit reopen may use fresh data', async () => {
    const state = transport();
    const afterChange = vi.fn().mockResolvedValue(undefined);
    const wrapper = mount(CodelistQuickEditDialog, { props: {
      modelValue: true, projectId: 5, mode: 'edit', codelistId: 3,
      codelists: [dictionary()], revision: BEFORE, afterChange,
    } });
    await settle();
    const modal = () => wrapper.get('.el-dialog');
    const name = () => formItem(modal(), '名称').get('input');
    await name().setValue('我的字典草稿');
    state.rotate();
    await buttonByText(modal(), '确定').trigger('click');
    await settle();
    await wrapper.setProps({ codelists: [state.dictionary], revision: REPLACED });
    await settle();

    expect(name().element.value).toBe('我的字典草稿');
    await buttonByText(modal(), '确定').trigger('click');
    await settle();
    expect(state.writes.map((write) => write.revision)).toEqual([BEFORE, BEFORE]);
    expect(afterChange).not.toHaveBeenCalled();
    expect(state.dictionary.name).toBe('恢复后的字典');
  });
});
