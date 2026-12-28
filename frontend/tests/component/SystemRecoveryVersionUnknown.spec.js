import { describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { api } from '../../src/composables/useApi.js';
import { recoveryReasonText } from '../../src/composables/useSystemRecovery.js';
import SystemRecoveryPanel from '../../src/components/SystemRecoveryPanel.vue';
import { buttonByText, settle } from './appTestHarness.js';

const BASE = '/api/admin/system-recovery';
const MESSAGE =
  '无法确认当前应用版本（安装目录缺少 frontend/package.json 或内容不正确），暂时不能回档。请补齐该文件后重新做一次完整备份。';

describe('系统回档版本未知提示', () => {
  it('版本未知时显示指定说明且不显示回档表单', async () => {
    expect(recoveryReasonText('version_unknown')).toBe(MESSAGE);
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === `${BASE}/capability`) {
        return { available: false, reason: 'version_unknown', retained_pairs: null, retained_pairs_limit: 4 };
      }
      if (url === `${BASE}/requests`) return { items: [], total: 0 };
      throw new Error(`未脚本化 GET: ${url}`);
    });
    vi.spyOn(api, 'post').mockRejectedValue(new Error('不应发送请求'));
    vi.spyOn(api, 'del').mockResolvedValue({});
    const wrapper = mount(SystemRecoveryPanel, { attachTo: document.body });
    await buttonByText(wrapper, '展开系统回档').trigger('click');
    await settle();
    expect(wrapper.text()).toContain(MESSAGE);
    expect(wrapper.find('input[aria-label="当时的密码"]').exists()).toBe(false);
  });
});
