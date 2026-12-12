// 安全预算（H2）自定义组合函数：读取、编辑、严格确认、一次核对与生命周期/会话守卫。
import { computed, onScopeDispose, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { api, getApiSessionGeneration } from './useApi.js';
import {
  buildSafetyBody,
  describeSafetySaveFailure,
  isOwnSafetyResult,
  isSafetyView,
  needsOverUsageConfirmation,
  safetyForm,
} from './quickHistorySafety.js';

export const SAFETY_URL = '/api/admin/quick-history/safety';

// 宿主卸载/失效时清空所有敏感状态；读取与保存都带生命周期+会话+票据守卫，迟到的结果一律丢弃。
export function useQuickHistorySafety(active, onAccessLost = () => {}) {
  const view = ref(null);
  const loading = ref(false);
  const error = ref('');
  const editing = ref(false);
  const form = ref(null);
  const saving = ref(false);
  const saveError = ref('');
  const saveUnknown = ref(false);
  const serverView = ref(null);
  const rereading = ref(false);
  const confirmed = ref(false);
  const needsConfirmation = ref(false);
  const draft = computed(() => {
    if (!form.value) return { body: null, errors: [] };
    return buildSafetyBody(form.value, confirmed.value);
  });
  const saveBlocked = computed(
    () =>
      !editing.value ||
      !draft.value.body ||
      saving.value ||
      loading.value ||
      rereading.value ||
      (needsConfirmation.value && !confirmed.value),
  );
  let lifetime = 0;
  let ticket = 0;
  let rereadTicket = 0;
  let saveTicket = 0;
  let session = getApiSessionGeneration();
  let disposed = false;

  function closeEditor() {
    // Invalidate any pending load and release its busy flag: an abandoned request's own finally
    // will later be skipped, so it must not leave loading stuck true forever.
    ticket += 1;
    loading.value = false;
    rereading.value = false;
    saveUnknown.value = false;
    editing.value = false;
    form.value = null;
    saveError.value = '';
    serverView.value = null;
    confirmed.value = false;
    needsConfirmation.value = false;
  }

  function reset() {
    lifetime += 1;
    // A new lifetime owns its own busy state; an in-flight save of the old lifetime is orphaned.
    saveTicket += 1;
    saving.value = false;
    view.value = null;
    loading.value = false;
    error.value = '';
    closeEditor();
  }

  function currentSession() {
    const latest = getApiSessionGeneration();
    if (!disposed && latest !== session) {
      session = latest;
      reset();
    }
    return latest;
  }

  const stamp = () => ({ lifetime, session: currentSession() });
  const current = (scope) =>
    !disposed && active.value && scope.session === currentSession() && scope.lifetime === lifetime;

  function loseAccess(failure, prefix) {
    reset();
    ElMessage.error(prefix + (failure?.message || '请求失败'));
    onAccessLost();
  }

  async function load() {
    if (disposed || !active.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const request = ++ticket;
    loading.value = true;
    try {
      const result = await api.get(SAFETY_URL);
      if (!current(scope) || request !== ticket) return;
      if (!isSafetyView(result)) throw new Error('安全预算格式不符，未更新显示');
      view.value = result;
      error.value = '';
      // A guarded manual read while editing must re-evaluate confirmation against the fresh usage
      // for the untouched draft; the user still has to explicitly confirm and save.
      if (editing.value) {
        confirmed.value = false;
        evaluateConfirmation();
      }
    } catch (failure) {
      if (!current(scope) || request !== ticket) return;
      if (failure?.status === 401 || failure?.status === 403) {
        loseAccess(failure, '安全预算读取被拒绝：');
        return;
      }
      error.value = `安全预算读取失败：${failure?.message || '请求失败'}`;
      ElMessage.error(error.value);
    } finally {
      if (current(scope) && request === ticket) loading.value = false;
    }
  }

  function openEditor() {
    if (!view.value) return;
    closeEditor();
    form.value = safetyForm(view.value);
    editing.value = true;
    evaluateConfirmation();
  }

  // 任意预算编辑都重置确认，避免把旧确认用于新草稿。
  function editField(name, value) {
    if (!form.value) return;
    form.value = { ...form.value, [name]: value };
    confirmed.value = false;
    evaluateConfirmation();
  }

  function evaluateConfirmation() {
    const limits = form.value ? draft.value.body : null;
    needsConfirmation.value = Boolean(limits && needsOverUsageConfirmation(view.value, limits));
  }

  function setConfirmed(value) {
    confirmed.value = value === true;
    evaluateConfirmation();
  }

  async function rereadServer() {
    if (!editing.value || rereading.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const request = ++rereadTicket;
    rereading.value = true;
    try {
      const result = await api.get(SAFETY_URL);
      if (!current(scope) || request !== rereadTicket) return;
      if (!isSafetyView(result)) throw new Error('安全预算格式不符');
      serverView.value = result;
    } catch (failure) {
      if (!current(scope) || request !== rereadTicket) return;
      if (failure?.status === 401 || failure?.status === 403) {
        loseAccess(failure, '安全预算读取被拒绝：');
        return;
      }
      serverView.value = null;
    } finally {
      if (current(scope) && request === rereadTicket) rereading.value = false;
    }
  }

  async function markUnknown() {
    saveUnknown.value = true;
    saveError.value = '';
    ElMessage.warning('保存结果未确认，页面不会自动重发；请核对服务器当前读取到的预算');
    serverView.value = null;
    rereadTicket += 1;
    rereading.value = false;
    await rereadServer();
  }

  async function refreshAfterRefusal() {
    // A definite 409 keeps the draft; one guarded read exposes current usage and recomputes
    // whether the unchanged limits now require explicit confirmation. No auto-true, no PUT.
    const scope = stamp();
    if (!current(scope)) return;
    const request = ++rereadTicket;
    rereading.value = true;
    try {
      const result = await api.get(SAFETY_URL);
      if (!current(scope) || request !== rereadTicket) return;
      if (!isSafetyView(result)) return;
      view.value = result;
      confirmed.value = false;
      evaluateConfirmation();
    } catch (failure) {
      if (!current(scope) || request !== rereadTicket) return;
      if (failure?.status === 401 || failure?.status === 403) {
        loseAccess(failure, '安全预算读取被拒绝：');
      }
    } finally {
      if (current(scope) && request === rereadTicket) rereading.value = false;
    }
  }

  async function put(body, scope) {
    saveError.value = '';
    try {
      const result = await api.put(SAFETY_URL, body);
      if (!current(scope)) return;
      if (!isOwnSafetyResult(result, body)) {
        await markUnknown();
        return;
      }
      view.value = result;
      error.value = '';
      closeEditor();
      ElMessage.success('安全预算已保存；新检查从下一轮开始按新预算暂停');
    } catch (failure) {
      if (!current(scope)) return;
      const outcome = describeSafetySaveFailure(failure);
      if (outcome.kind === 'access') {
        loseAccess(failure, '安全预算保存被拒绝：');
      } else if (outcome.kind === 'refused') {
        saveError.value = outcome.message;
        if (failure?.code === 'QUICK_SAFETY_CONFIRMATION_REQUIRED') {
          await refreshAfterRefusal();
        }
      } else {
        await markUnknown();
      }
    }
  }

  async function save() {
    if (saveBlocked.value) return;
    const body = draft.value.body;
    const scope = stamp();
    if (!current(scope)) return;
    const request = ++saveTicket;
    saving.value = true;
    try {
      await put(body, scope);
    } finally {
      // The busy flag belongs to this save's own operation: a stale finally must never clear
      // the loading state of a later save, even within the same lifetime.
      if (request === saveTicket) saving.value = false;
    }
  }

  watch(active, reset, { flush: 'sync' });
  const listener = (event) => {
    if (event?.type === 'storage' && event.key !== null && event.key !== 'crf_token') return;
    reset();
    session = getApiSessionGeneration();
  };
  window.addEventListener('crf:auth-expired', listener);
  window.addEventListener('storage', listener);
  onScopeDispose(() => {
    disposed = true;
    reset();
    window.removeEventListener('crf:auth-expired', listener);
    window.removeEventListener('storage', listener);
  });

  return {
    view,
    loading,
    error,
    editing,
    form,
    saving,
    saveError,
    saveUnknown,
    serverView,
    rereading,
    confirmed,
    needsConfirmation,
    draft,
    saveBlocked,
    load,
    openEditor,
    editField,
    setConfirmed,
    save,
    rereadServer,
    closeEditor,
  };
}
