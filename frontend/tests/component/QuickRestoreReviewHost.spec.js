// C6 S4c-2a：留档页为每条快速记录提供「预览恢复」；对话框按项目重建，访问丢失与目标缺失交由宿主处理。
// 只替换外部边界：api 对象；恢复预览样例与对话框测试共用 quickRestoreFixtures.js，宿主查找辅助在 quickRestoreHarness.js。
import { describe, it, expect, vi } from 'vitest';
import { defineComponent, h, KeepAlive, ref } from 'vue';
import { mount, flushPromises, DOMWrapper } from '@vue/test-utils';
import { ElDialog, ElSelect } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import DesignBaselinesView from '../../src/components/DesignBaselinesView.vue';
import QuickRestoreReviewDialog from '../../src/components/QuickRestoreReviewDialog.vue';
import { RESTORE_TARGET_ID, restorePreview } from './quickRestoreFixtures.js';
import {
  PREVIEW_URL,
  REVISION,
  failure,
  previewButton,
  quickRow,
  selectProject,
  shownPreview,
} from './quickRestoreHarness.js';

const PROTECTION = 'c'.repeat(32);
const HISTORY = '/api/admin/projects/11/design-history?limit=20&offset=0';

function formalRow() {
  return {
    id: 'a'.repeat(32),
    project_id: 11,
    kind: 'formal_pair',
    label: '已保存留档',
    remark: '',
    creator_name: '管理员',
    created_at: '2026-11-20T01:00:00Z',
    origin: 'manual',
    content_hash: 'c'.repeat(64),
    layout_hash: 'd'.repeat(64),
    asset_hash: null,
    source_revision: REVISION,
    artifacts: [
      { kind: 'ecrf', byte_count: 8, sha256: 'e'.repeat(64) },
      { kind: 'acrf', byte_count: 8, sha256: 'f'.repeat(64) },
    ],
  };
}

const ROWS = [formalRow(), quickRow(RESTORE_TARGET_ID, 9, 'scheduled'), quickRow(PROTECTION, 8, 'restore_protection')];

function setup({ preview = async () => restorePreview() } = {}) {
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
    if (url.startsWith('/api/admin/design-baseline-projects'))
      return {
        items: [
          { id: 11, name: '项目A', owner_username: '用户A' },
          { id: 12, name: '项目B', owner_username: '用户B' },
        ],
        total: 2,
      };
    if (url.includes('design-history?')) {
      const rows = url.includes('/projects/11/') ? ROWS : [];
      const quick = rows.filter((row) => row.kind === 'data_only').length;
      return {
        items: rows,
        total: rows.length,
        formal_total: rows.length - quick,
        quick_total: quick,
        limit: 20,
        offset: 0,
      };
    }
    throw new Error(`unexpected GET ${url}`);
  });
  const post = vi.spyOn(api, 'post').mockImplementation(async (url) => {
    if (url.endsWith('/restore-preview')) return preview(url);
    throw new Error(`unexpected POST ${url}`);
  });
  return { get, post };
}

async function mountHost() {
  const wrapper = mount(DesignBaselinesView);
  await flushPromises();
  await selectProject(wrapper);
  return wrapper;
}

const tableRows = (wrapper) => wrapper.findAll('.archive-table .el-table__body tbody tr');

describe('留档页的恢复预览入口', () => {
  it('只有快速记录行在「查看设计」与「删除记录」之间提供「预览恢复」，按采集序号标注', async () => {
    setup();
    const wrapper = await mountHost();
    const rows = tableRows(wrapper);
    expect(rows[0].findAll('button').map((node) => node.text())).toEqual([
      '查看设计',
      '下载 eCRF',
      '下载 aCRF',
      '删除整对',
    ]);
    expect(rows[1].findAll('button').map((node) => node.text())).toEqual(['查看设计', '预览恢复', '删除记录']);
    expect(rows[2].findAll('button').map((node) => node.text())).toEqual(['查看设计', '预览恢复', '删除记录']);
    expect(previewButton(wrapper, 9).exists()).toBe(true);
    expect(previewButton(wrapper, 8).exists()).toBe(true);
    // 表格列会用空行（row = {}）额外渲染一次插槽：快速记录操作不能以「#undefined」出现在表格的隐藏区域。
    const labels = wrapper.findAll('.archive-table button').map((node) => node.attributes('aria-label'));
    expect(labels.filter((label) => /^(预览恢复记录|删除记录) #/.test(label))).toEqual([
      '预览恢复记录 #9',
      '删除记录 #9',
      '预览恢复记录 #8',
      '删除记录 #8',
    ]);
  });

  it('点击「预览恢复」打开对话框，只向该记录发送一次预览请求，不读取或改动历史列表', async () => {
    const { get, post } = setup();
    const wrapper = await mountHost();
    const reads = get.mock.calls.length;
    await previewButton(wrapper, 9).trigger('click');
    await flushPromises();
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith(PREVIEW_URL, {});
    expect(wrapper.findComponent(QuickRestoreReviewDialog).findComponent(ElDialog).exists()).toBe(true);
    expect(shownPreview()).toBe(true);
    expect(get.mock.calls.length).toBe(reads);
  });

  it('记录已不存在时宿主重新读取当前页历史列表', async () => {
    const { get } = setup({
      preview: async () => {
        throw failure(404, 'QUICK_SNAPSHOT_NOT_FOUND', '快速快照不存在或不属于本项目');
      },
    });
    const wrapper = await mountHost();
    const reads = get.mock.calls.filter(([url]) => url === HISTORY).length;
    await previewButton(wrapper, 9).trigger('click');
    await flushPromises();
    expect(get.mock.calls.filter(([url]) => url === HISTORY)).toHaveLength(reads + 1);
    expect(new DOMWrapper(document.body).text()).toContain('这条记录可能已被自动清理或删除');
  });

  it('预览被拒绝（403）时与留档列表一样清空项目选择，对话框随之移除', async () => {
    setup({
      preview: async () => {
        throw failure(403);
      },
    });
    const wrapper = await mountHost();
    await previewButton(wrapper, 9).trigger('click');
    await flushPromises();
    const select = wrapper
      .findAllComponents(ElSelect)
      .find((item) => item.attributes('data-test') === 'archive-project');
    expect(select.props('modelValue')).toBeNull();
    expect(wrapper.findComponent(QuickRestoreReviewDialog).exists()).toBe(false);
  });

  it('切换项目后对话框按新项目重建，旧项目的迟到预览不显示', async () => {
    let resolve;
    setup({
      preview: () =>
        new Promise((done) => {
          resolve = done;
        }),
    });
    const wrapper = await mountHost();
    await previewButton(wrapper, 9).trigger('click');
    await flushPromises();
    await selectProject(wrapper, 12);
    expect(wrapper.findComponent(QuickRestoreReviewDialog).props('projectId')).toBe(12);
    resolve(restorePreview());
    await flushPromises();
    expect(shownPreview()).toBe(false);
    expect(wrapper.findComponent(QuickRestoreReviewDialog).findComponent(ElDialog).exists()).toBe(false);
  });

  it('离开 KeepAlive 页面时对话框关闭并清空，返回后不自动重新预览', async () => {
    const { post } = setup();
    const shown = ref(true);
    const wrapper = mount(
      defineComponent({ setup: () => () => h(KeepAlive, () => (shown.value ? h(DesignBaselinesView) : null)) }),
    );
    await flushPromises();
    const host = wrapper.findComponent(DesignBaselinesView);
    await selectProject(host);
    await previewButton(host, 9).trigger('click');
    await flushPromises();
    expect(shownPreview()).toBe(true);
    shown.value = false;
    await flushPromises();
    shown.value = true;
    await flushPromises();
    expect(shownPreview()).toBe(false);
    expect(host.findComponent(QuickRestoreReviewDialog).findComponent(ElDialog).exists()).toBe(false);
    expect(post).toHaveBeenCalledTimes(1);
  });
});
