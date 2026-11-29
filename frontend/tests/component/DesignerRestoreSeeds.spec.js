import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { ref } from 'vue';
import { ElMessage } from 'element-plus';
import FieldsTab from '../../src/components/FieldsTab.vue';
import FormDesignerTab from '../../src/components/FormDesignerTab.vue';
import CodelistQuickEditDialog from '../../src/components/CodelistQuickEditDialog.vue';
import { api } from '../../src/composables/useApi.js';
import { stageDesignServer } from './designServerFixture.js';
import { buttonByText, formItem, settle } from './appTestHarness.js';

vi.mock('sortablejs', () => ({ default: { create: () => ({ destroy() {}, option() {} }) } }));

async function mountEditor(component, { choice = false } = {}) {
  const server = stageDesignServer({ transitionMetadata: true });
  if (choice) {
    server.state.definitions[0].field_type = '单选';
    server.state.definitions[0].codelist_id = 3;
    server.state.codelists = [{ id: 3, name: '初始字典', description: '', options: [{ id: 4, code: '1', decode: '标签' }] }];
  }
  const refreshKey = ref(0);
  const wrapper = mount(component, {
    attachTo: document.body,
    props: { projectId: 1 },
    global: { provide: { refreshKey, editMode: ref(true), projectDbType: ref('其他') } },
  });
  await settle();
  return { wrapper, server, refreshKey };
}

beforeEach(() => {
  localStorage.setItem('crf_token', 'designer-seed-session');
  api.clearAllCache();
});

describe('RWG whole-form copy · exact source snapshot', () => {
  it('sends the displayed forms tag, not a freshly fetched tag after an ordinary remote edit', async () => {
    const { wrapper, server } = await mountEditor(FormDesignerTab);
    const opened = server.revision();
    server.remote((state) => { state.forms[0].name = '服务器当前名称'; });
    const readsBefore = server.calls.filter((call) => call.method === 'GET').length;

    await wrapper.get('[aria-label="复制"]').trigger('click');
    await settle();

    const copies = server.writes().filter((call) => call.url.endsWith('/copy'));
    expect(copies).toHaveLength(1);
    expect(copies[0].revision).toBe(opened);
    expect(copies[0].accepted).toBe(true);
    expect(server.calls.slice(readsBefore).find((call) => call.method !== 'GET')?.revision).toBe(opened);
    expect(wrapper.text()).toContain('服务器当前名称_copy');
  });

  it('an incarnation change refuses the old source without a second POST or a hidden reload', async () => {
    const { wrapper, server } = await mountEditor(FormDesignerTab);
    const opened = server.revision();
    server.recreateProject();
    server.state.forms[0].name = '恢复后的同编号表单';
    const count = server.calls.length;

    await wrapper.get('[aria-label="复制"]').trigger('click');
    await settle();

    const attempts = server.calls.slice(count);
    expect(attempts).toHaveLength(1);
    expect(attempts[0].revision).toBe(opened);
    expect(attempts[0].accepted).toBe(false);
    expect(server.state.forms).toHaveLength(1);
    expect(ElMessage.error).toHaveBeenCalled();
  });
});

describe.each([['field library', FieldsTab], ['designer', FormDesignerTab]])('RWG shared dictionary host · %s', (_label, component) => {
  it('passes the displayed library tag at opening and retains it across a parent refresh', async () => {
    const { wrapper, server, refreshKey } = await mountEditor(component, { choice: true });
    if (component === FormDesignerTab) {
      await wrapper.vm.selectFormById(7);
      await settle();
      await buttonByText(wrapper, '设计表单').trigger('click');
      await settle();
      await wrapper.get('.ff-item').trigger('click');
    } else {
      await wrapper.get('.el-table__body-wrapper tbody tr.el-table__row').trigger('click');
    }
    await settle();
    const opened = server.revision();
    await wrapper.get('[aria-label="编辑字典"]').trigger('click');
    await settle();
    const child = wrapper.findAllComponents(CodelistQuickEditDialog).find((entry) => entry.props('mode') === 'edit');
    expect(child.props('revision')).toBe(opened);
    await formItem(child, '名称').get('input').setValue('保留我的字典草稿');
    const snapshotWrites = [];
    const baseFetch = globalThis.fetch.getMockImplementation();
    globalThis.fetch.mockImplementation(async (url, options = {}) => {
      if (options.method === 'PUT' && url.endsWith('/snapshot')) {
        snapshotWrites.push({ url, revision: options.headers?.['If-Match'] });
        return new Response(JSON.stringify({ detail: '项目已恢复，请保留输入后重新打开', code: 'STALE_STATE' }), { status: 409 });
      }
      return baseFetch(url, options);
    });
    server.recreateProject();
    server.state.codelists[0].name = '恢复后的字典';
    api.invalidateCache('/api/projects/1');
    refreshKey.value += 1;
    await settle();

    await buttonByText(child, '确定').trigger('click');
    await settle();

    expect(snapshotWrites).toEqual([{ url: '/api/projects/1/codelists/3/snapshot', revision: opened }]);
    expect(formItem(child, '名称').get('input').element.value).toBe('保留我的字典草稿');
    expect(server.state.codelists[0].name).toBe('恢复后的字典');
  });
});
