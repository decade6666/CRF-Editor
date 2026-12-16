import { describe, it, expect, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { defineComponent, h, KeepAlive, ref } from 'vue';
import { ElSelect } from 'element-plus';
import { api } from '../../src/composables/useApi.js';
import { settle } from './appTestHarness.js';
import DesignBaselinesView from '../../src/components/DesignBaselinesView.vue';
import SystemBackupsPanel from '../../src/components/SystemBackupsPanel.vue';

const HEX32 = 'a'.repeat(32);
const HEX64 = 'c'.repeat(64);

function policy() {
  return {
    schedule: { enabled: true, time: '02:00' },
    age: { enabled: true, days: 30 },
    size: { enabled: false, bytes: null },
  };
}

function status() {
  return {
    available: true,
    busy: false,
    active_run: null,
    next_due: null,
    observed_zone: 'CST',
    offset_minutes: 480,
    clock_warning: null,
    last_outcome: null,
    storage: {
      free_bytes: 1,
      same_device: true,
      c6_reserve_bytes: 0,
      retained_bytes: 0,
      manual_bytes: 0,
      protection_bytes: 0,
      staging_bytes: 0,
      transport_bytes: 0,
      residual_bytes: 0,
    },
    warnings: [],
  };
}

// DesignBaselinesView 首次激活会读取管理员项目列表；系统备份面板展开后才读取状态/策略。
function setup({ statusCalls = 0 } = {}) {
  const get = vi.spyOn(api, 'get').mockImplementation(async (url) => {
    if (url.startsWith('/api/admin/design-baseline-projects')) return { items: [], total: 0 };
    if (url.includes('design-history?')) return { items: [], total: 0, formal_total: 0, quick_total: 0 };
    if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
    if (url.endsWith('/status')) {
      statusCalls += 1;
      return status();
    }
    if (url.includes('/sets?')) return { items: [], total: 0, page: 1, limit: 20 };
    throw new Error(`unexpected GET ${url}`);
  });
  return { get, statusCalls: () => statusCalls };
}

async function expand(wrapper) {
  const button = wrapper.findAll('button').find((node) => node.text() === '展开全局备份状态');
  if (!button) throw new Error('missing expand button');
  await button.trigger('click');
  await flushPromises();
}

describe('DesignBaselinesView 宿主接入全局备份面板', () => {
  it('在同一“备份与留档”页渲染一次全局备份面板，且不受所选项目影响', async () => {
    setup();
    const wrapper = mount(DesignBaselinesView);
    await settle();
    expect(wrapper.findAllComponents(SystemBackupsPanel)).toHaveLength(1);
    // 未选择项目也能见到面板标题
    expect(wrapper.text()).toContain('系统完整备份（全局）');
  });

  it('折叠时不轮询状态；展开后只在自己活动时读取', async () => {
    const calls = setup();
    const wrapper = mount(DesignBaselinesView);
    await settle();
    expect(calls.get.mock.calls.some(([url]) => url.endsWith('/status'))).toBe(false);
    await expand(wrapper);
    await settle();
    expect(calls.get.mock.calls.some(([url]) => url.endsWith('/status'))).toBe(true);
  });

  it('KeepAlive 离开再进入后不重挂载面板，且停止后台轮询', async () => {
    const calls = setup();
    const shown = ref(true);
    const wrapper = mount(
      defineComponent({ setup: () => () => h(KeepAlive, () => (shown.value ? h(DesignBaselinesView) : null)) }),
    );
    await settle();
    const host = wrapper.findComponent(DesignBaselinesView);
    await expand(host);
    await settle();
    const panelElement = host.findComponent(SystemBackupsPanel).element;
    const before = calls.get.mock.calls.filter(([url]) => url.endsWith('/status')).length;

    shown.value = false;
    await settle();
    // 离开期间不新增状态读取（面板 active 变 false）
    const afterLeave = calls.get.mock.calls.filter(([url]) => url.endsWith('/status')).length;
    shown.value = true;
    await settle();

    // 实例保留、未重挂载
    expect(wrapper.findComponent(SystemBackupsPanel).element === panelElement).toBe(true);
    expect(afterLeave).toBe(before);
  });

  it('access-lost 由面板上升到宿主，不影响归档项目列表渲染', async () => {
    const calls = setup();
    const get = calls.get;
    get.mockRejectedValueOnce(Object.assign(new Error('需要管理员权限'), { status: 403 }));
    get.mockImplementation(async (url) => {
      if (url.startsWith('/api/admin/design-baseline-projects')) return { items: [], total: 0 };
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      if (url.endsWith('/status')) throw Object.assign(new Error('需要管理员权限'), { status: 403 });
      if (url.includes('design-history?')) return { items: [], total: 0, formal_total: 0, quick_total: 0 };
      throw new Error(`unexpected GET ${url}`);
    });
    const wrapper = mount(DesignBaselinesView);
    await settle();
    await expand(wrapper);
    await settle();
    // 面板自身处理拒绝，宿主仍能展示“备份与留档”标题
    expect(wrapper.text()).toContain('备份与留档');
  });
});

describe('DesignBaselinesView 全局备份面板宿主生命周期', () => {
  it('面板 access-lost 清空宿主所选项目并保留归档标题', async () => {
    const calls = setup();
    const get = calls.get;
    get.mockImplementation(async (url) => {
      if (url.startsWith('/api/admin/design-baseline-projects'))
        return { items: [{ id: 11, name: '项目A', owner_username: '用户A' }], total: 1 };
      if (url.endsWith('/policy')) return { generation: 1, policy: policy() };
      if (url.endsWith('/status')) return status();
      if (url.includes('/sets?')) return { items: [], total: 0, page: 1, limit: 20 };
      if (url.includes('design-history?')) return { items: [], total: 0, formal_total: 0, quick_total: 0 };
      throw new Error(`unexpected GET ${url}`);
    });
    const wrapper = mount(DesignBaselinesView);
    await settle();
    const select = wrapper
      .findAllComponents(ElSelect)
      .find((node) => node.attributes('data-test') === 'archive-project');
    expect(select).toBeTruthy();
    expect(select.props('modelValue')).toBe(null);
    select.vm.$emit('update:modelValue', 11);
    await settle();
    expect(select.props('modelValue')).toBe(11);
    const panel = wrapper.findComponent(SystemBackupsPanel);
    expect(panel.props('active')).toBe(true);
    panel.vm.$emit('access-lost');
    await settle();
    expect(select.props('modelValue')).toBe(null);
    expect(wrapper.text()).toContain('备份与留档');
  });
});
