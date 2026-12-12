// C6 恢复对话框（S4c-2a 预览与作废、S4c-2b 确认与执行）及其留档页宿主的组件测试共用的挂载与查找辅助；本文件不是测试。
// 只替换外部边界：api 对象（POST 按 respond 应答，GET 按 lookup 应答，未路由的 GET 直接失败）；服务器响应样例在 quickRestoreFixtures.js。
import { vi } from 'vitest';
import { nextTick } from 'vue';
import { mount, flushPromises, DOMWrapper } from '@vue/test-utils';
import { ElDialog, ElSelect } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import QuickRestoreReviewDialog from '../../src/components/QuickRestoreReviewDialog.vue';
import { RESTORE_TARGET_ID, restorePreview } from './quickRestoreFixtures.js';

export const PREVIEW_URL = `/api/admin/projects/11/quick-history/${RESTORE_TARGET_ID}/restore-preview`;
export const ROW = {
  id: RESTORE_TARGET_ID,
  project_id: 11,
  kind: 'data_only',
  origin: 'scheduled',
  capture_seq: 9,
  label: '自动快照',
};

export function failure(status, code, message = `服务器拒绝（${status}）`) {
  return Object.assign(new Error(message), { status, code });
}

// 生产路径：useApi 对仍属当前会话的 401 先清除令牌并发出会话失效事件，再抛出错误（_checkStatus）。
export function expireSession() {
  return Promise.resolve().then(() => {
    localStorage.removeItem('crf_token');
    window.dispatchEvent(new CustomEvent('crf:auth-expired'));
    throw failure(401, undefined, '登录已过期，请重新登录');
  });
}

export function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((done, fail) => {
    resolve = done;
    reject = fail;
  });
  return { promise, resolve, reject };
}

export function setup({ respond = () => restorePreview(), lookup, props = {}, global } = {}) {
  const post = vi.spyOn(api, 'post').mockImplementation(async (url, body) => respond(url, body));
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
    if (lookup) return lookup(url);
    throw new Error(`unexpected GET ${url}`);
  });
  const wrapper = mount(QuickRestoreReviewDialog, { props: { projectId: 11, active: true, ...props }, global });
  return { wrapper, post, get };
}

// 模拟宿主点击「预览恢复」：调用对话框公开的 preview(row)。
export async function open(wrapper, row = ROW) {
  wrapper.vm.preview(row);
  await flushPromises();
}

export const body = () => new DOMWrapper(document.body);
export const bodyText = () => body().text();
export const bodyButton = (text) =>
  body()
    .findAll('button')
    .find((node) => node.text() === text);
// 对话框只在有预览目标时渲染；关闭、离开或丢失权限后整体移除。
export const dialogOpen = (wrapper) => wrapper.findComponent(ElDialog).exists();
export const shownPreview = () => body().find('[data-test="restore-preview"]').exists();

export async function clickBody(text) {
  const target = bodyButton(text);
  if (!target) throw new Error(`missing button ${text}`);
  await target.trigger('click');
  await flushPromises();
}

// 在组件状态中查找字符串：跳过函数，按对象身份去环。
export function reaches(value, needle, seen = new WeakSet()) {
  if (typeof value === 'string') return value.includes(needle);
  if (!value || typeof value !== 'object' || seen.has(value)) return false;
  seen.add(value);
  return Object.values(value).some((item) => reaches(item, needle, seen));
}

export const departures = [
  [
    '关闭对话框',
    async (wrapper) => {
      wrapper.findComponent(ElDialog).vm.$emit('update:modelValue', false);
      await flushPromises();
    },
  ],
  ['页面停用', async (wrapper) => wrapper.setProps({ active: false })],
  ['切换项目', async (wrapper) => wrapper.setProps({ projectId: 12 })],
  ['会话失效', async () => window.dispatchEvent(new CustomEvent('crf:auth-expired'))],
  ['跨标签页退出', async () => window.dispatchEvent(new StorageEvent('storage', { key: 'crf_token' }))],
  ['静默会话变化', async () => localStorage.setItem('crf_token', 'restore-review-session-change')],
  ['卸载', async (wrapper) => wrapper.unmount()],
];

// 右上角关闭与 Esc 走 Element Plus 自己的关闭流程：update:modelValue 要到关闭动画结束后才发出，
// 只有不替换过渡组件时才能复现动画期间的窗口。关闭后只等待微任务，不让动画在结果返回前结束。
export const REAL_TRANSITION = { stubs: { transition: false } };
export const closeControls = [
  ['右上角关闭', () => body().find('.el-dialog__headerbtn').trigger('click')],
  [
    'Esc',
    async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true }));
      await nextTick();
    },
  ],
];

// ── 留档页宿主（DesignBaselinesView）测试共用 ──

export const REVISION = `"crf-design-v1:p11:${'e'.repeat(32)}:r42"`;

// 历史列表中的一条快速记录，与服务器 design-history 条目同形。
export function quickRow(id, captureSeq, origin) {
  return {
    id,
    project_id: 11,
    capture_seq: captureSeq,
    created_at: '2026-12-01T08:00:00Z',
    source_revision: REVISION,
    creator_user_id: null,
    creator_name: '',
    label: origin === 'restore_protection' ? '恢复前保护' : '自动快照',
    remark: '',
    kind: 'data_only',
    origin,
    storage_source: 'live_history',
    codec: 'quick-zlib-v1',
    snapshot_schema: 1,
    restorable_version: 1,
    stored_bytes: 1024,
    expanded_bytes: 2048,
    content_hash: '1'.repeat(64),
    restorable_hash: '2'.repeat(64),
    capabilities: {
      schema_version: 1,
      kind: 'data_only',
      origin,
      storage_source: 'live_history',
      design: true,
      layout: false,
      assets: false,
      originals: [],
    },
  };
}

export async function selectProject(wrapper, id = 11) {
  const select = wrapper.findAllComponents(ElSelect).find((item) => item.attributes('data-test') === 'archive-project');
  select.vm.$emit('update:modelValue', id);
  await flushPromises();
}

export const previewButton = (wrapper, captureSeq) => wrapper.find(`button[aria-label="预览恢复记录 #${captureSeq}"]`);
