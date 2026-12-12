import { computed, onScopeDispose, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { api, getApiSessionGeneration } from './useApi.js';
import { isRestoreReceiptItem } from './quickHistoryLabels.js';
import { failureText, isAccessLoss, listenForAuthChange } from './useQuickHistoryControls.js';

// C6 S4c-1/S4c-2b：单项目恢复回执（只读）。回执由服务器在恢复提交时写入数据库，与本页是否打开无关；
// 在管理员点击时读取，按服务器给出的 next_before 翻到较早的一页，较新的一页按本页记下的位置重新读取；
// 本页的恢复有结果（已完成或结果未确认）时，宿主调用 reload() 以新的 lifetime 重读第一页（页面停用时不读取）。
export const RESTORE_RECEIPT_PAGE_SIZE = 20;

const isPageCursor = (value) => value === null || (Number.isSafeInteger(value) && value > 0);

function isReceiptList(value) {
  return Boolean(
    value &&
    Array.isArray(value.items) &&
    value.items.every(isRestoreReceiptItem) &&
    Number.isSafeInteger(value.total) &&
    value.total >= 0 &&
    isPageCursor(value.next_before),
  );
}

function failureMessage(failure) {
  if (failure?.status === 404) return '项目不存在或已进入回收站，无法读取恢复回执';
  if (failure?.status === 409 && failure.code === 'BASELINE_BUSY')
    return '项目历史正忙（可能正在恢复或删除记录），回执列表未更新，请稍后手动刷新';
  return `恢复回执读取失败，列表未更新：${failureText(failure)}`;
}

export function useQuickRestoreReceipts({ projectId, active }, onAccessLost) {
  const items = ref([]);
  const total = ref(0);
  // 每页的起点：第一页为 null，之后依次是服务器给出的 next_before；空数组表示尚未读取。
  const cursors = ref([]);
  const nextBefore = ref(null);
  const loading = ref(false);
  const error = ref('');
  const loaded = computed(() => cursors.value.length > 0);
  const page = computed(() => cursors.value.length);
  // 切换项目、停用页面、会话变化和卸载都会递增 lifetime；读取结果只在发出时的 lifetime 内发布。
  let lifetime = 0;
  let session = getApiSessionGeneration();

  function clearList() {
    items.value = [];
    total.value = 0;
    cursors.value = [];
    nextBefore.value = null;
  }

  function reset() {
    lifetime += 1;
    clearList();
    loading.value = false;
    error.value = '';
  }

  // 同一标签页内的会话变化不会触发事件，读取前后都核对会话代数。
  function syncSession() {
    const latest = getApiSessionGeneration();
    if (latest === session) return;
    session = latest;
    reset();
  }

  function current(scope) {
    syncSession();
    return scope === lifetime;
  }

  // 每个 lifetime 同时只有一个读取；离开后迟到的结果连同其失败一起丢弃。
  async function load(stack) {
    syncSession();
    if (loading.value) return;
    const scope = lifetime;
    const before = stack[stack.length - 1];
    const query = new URLSearchParams({ limit: String(RESTORE_RECEIPT_PAGE_SIZE) });
    if (before !== null) query.set('before', String(before));
    loading.value = true;
    error.value = '';
    try {
      const result = await api.get(`/api/admin/projects/${projectId.value}/quick-history/restores?${query}`);
      if (!current(scope)) return;
      if (!isReceiptList(result)) throw new Error('恢复回执与预期格式不符');
      items.value = result.items;
      total.value = result.total;
      nextBefore.value = result.next_before;
      cursors.value = stack;
    } catch (failure) {
      if (!current(scope)) return;
      if (isAccessLoss(failure)) {
        reset();
        ElMessage.error(`恢复回执读取被拒绝：${failureText(failure)}`);
        onAccessLost();
        return;
      }
      if (failure?.status === 404) clearList();
      error.value = failureMessage(failure);
    } finally {
      if (current(scope)) loading.value = false;
    }
  }

  const refresh = () => load([null]);
  const older = () => load([...cursors.value, nextBefore.value]);
  const newer = () => load(cursors.value.slice(0, -1));
  // 丢弃当前列表与在途读取，再从第一页重读。
  function reload() {
    reset();
    return active.value ? load([null]) : Promise.resolve();
  }

  watch([projectId, active], reset, { flush: 'sync' });
  const stopListening = listenForAuthChange(reset);
  onScopeDispose(() => {
    reset();
    stopListening();
  });

  return { items, total, page, loaded, nextBefore, loading, error, refresh, older, newer, reload };
}
