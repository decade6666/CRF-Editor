import { computed, onScopeDispose, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api, getApiSessionGeneration } from './useApi.js';
import { buildPolicyBody, isPolicyResponse, policyForm, policyTightens, samePolicy } from './quickHistoryLabels.js';

// C6 S4a-2：全局自动快照状态/保留策略与单项目清理预估。只在管理员显式操作时读取；
// 策略保存的 5xx/连接中断一律视为结果未确认，只读取一次服务器策略，绝不自动重发。
export const QUICK_STATUS_PAGE_SIZE = 20;
const STATUS_URL = '/api/admin/quick-history/status';
const POLICY_URL = '/api/admin/quick-history/policy';
const TIGHTEN_DETAIL =
  '保存后，运行中的自动任务会从下一轮起按新策略检查，可能删除更多定时快照，删除后无法找回；' +
  '每个项目最新一条已校验的定时快照、恢复前保护快照和进行中审阅的快照不会被自动删除。确认保存？';
const UNCONFIRMED_AFTER_RESET =
  '策略保存请求返回前本页已重置，未确认是否已保存；请展开「自动快照状态（全局）」或点击「刷新状态」，核对服务器当前策略';
const NOT_SENT_AFTER_RESET = '确认期间本页已重置，保存请求未发送，策略未保存';
const REFUSED_AFTER_RESET = '策略保存请求返回前本页已重置；服务器拒绝了该请求，策略未保存：';

export const isAccessLoss = (failure) => failure?.status === 401 || failure?.status === 403;
export const isDefiniteRefusal = (failure) =>
  Number.isInteger(failure?.status) && failure.status >= 400 && failure.status < 500;
export const failureText = (failure) => failure?.message || '请求失败';

function isQuickStatus(value) {
  return Boolean(
    value &&
    typeof value.automatic_capture_available === 'boolean' &&
    typeof value.round?.recorded === 'boolean' &&
    isPolicyResponse(value.policy) &&
    Array.isArray(value.items) &&
    value.items.every(
      (item) => Number.isSafeInteger(item?.project_id) && item.origins?.scheduled && item.origins?.restore_protection,
    ) &&
    Number.isSafeInteger(value.total),
  );
}

function isCleanupPreview(value, projectId) {
  return Boolean(
    value &&
    value.project_id === projectId &&
    typeof value.evaluated_at === 'string' &&
    isPolicyResponse(value.policy) &&
    typeof value.automatic_cleanup_available === 'boolean' &&
    value.origins?.scheduled &&
    value.origins?.restore_protection &&
    value.limits_unmet &&
    value.full_plan &&
    value.next_batch,
  );
}

// 与既有留档宿主一致：会话失效或其他标签页更换令牌时清空敏感状态。
export function listenForAuthChange(handler) {
  const listener = (event) => {
    if (event?.type === 'storage' && event.key !== null && event.key !== 'crf_token') return;
    handler();
  };
  window.addEventListener('crf:auth-expired', listener);
  window.addEventListener('storage', listener);
  return () => {
    window.removeEventListener('crf:auth-expired', listener);
    window.removeEventListener('storage', listener);
  };
}

export function useQuickHistoryStatus(active, onAccessLost = () => {}) {
  const expanded = ref(false);
  const status = ref(null);
  const page = ref(1);
  const loading = ref(false);
  const error = ref('');
  const editing = ref(false);
  const form = ref(null);
  const saving = ref(false);
  const saveError = ref('');
  const saveUnknown = ref(false);
  const serverPolicy = ref(null);
  const serverPolicyError = ref('');
  const rereading = ref(false);
  const summaryUnconfirmed = ref(false);
  const draft = computed(() => (form.value ? buildPolicyBody(form.value) : { body: null, errors: [] }));
  // 保存与状态读取、服务器策略读取互斥，避免以读取前的策略为基准；摘要待核对时只允许在「结果未确认」的编辑区内
  // 显式再次保存（那里与页面上已读取到的每一份策略比较收紧）。
  const saveBlocked = computed(
    () =>
      !editing.value ||
      !draft.value.body ||
      saving.value ||
      loading.value ||
      rereading.value ||
      (summaryUnconfirmed.value && !saveUnknown.value),
  );
  let lifetime = 0;
  let statusTicket = 0;
  let unconfirmedTicket = 0;
  let policyTicket = 0;
  let session = getApiSessionGeneration();
  let disposed = false;

  function closeEditor() {
    policyTicket += 1;
    editing.value = false;
    form.value = null;
    saveError.value = '';
    saveUnknown.value = false;
    serverPolicy.value = null;
    serverPolicyError.value = '';
    rereading.value = false;
  }

  // 收起、离开页面、会话变化和卸载都清空状态；进行中的保存只丢弃结果，`saving` 由该请求自己结束，保证同时只有一个 PUT。
  function reset() {
    lifetime += 1;
    expanded.value = false;
    status.value = null;
    page.value = 1;
    loading.value = false;
    error.value = '';
    summaryUnconfirmed.value = false;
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
    !disposed && active.value && expanded.value && scope.session === currentSession() && scope.lifetime === lifetime;

  function loseAccess(failure, prefix) {
    reset();
    ElMessage.error(prefix + failureText(failure));
    onAccessLost();
  }

  async function load(nextPage = 1) {
    if (disposed || !active.value || !expanded.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const ticket = ++statusTicket;
    loading.value = true;
    try {
      const result = await api.get(
        `${STATUS_URL}?limit=${QUICK_STATUS_PAGE_SIZE}&offset=${(nextPage - 1) * QUICK_STATUS_PAGE_SIZE}`,
      );
      if (!current(scope) || ticket !== statusTicket) return;
      if (!isQuickStatus(result)) throw new Error('自动快照状态格式不符，未更新显示');
      status.value = result;
      page.value = nextPage;
      error.value = '';
      if (ticket > unconfirmedTicket) summaryUnconfirmed.value = false;
    } catch (failure) {
      if (!current(scope) || ticket !== statusTicket) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '自动快照状态读取被拒绝：');
        return;
      }
      error.value = `自动快照状态读取失败：${failureText(failure)}`;
      ElMessage.error(error.value);
    } finally {
      if (current(scope) && ticket === statusTicket) loading.value = false;
    }
  }

  function toggle() {
    if (expanded.value) {
      reset();
      return;
    }
    if (disposed || !active.value) return;
    session = getApiSessionGeneration();
    expanded.value = true;
    void load(1);
  }

  function openEditor() {
    if (!status.value || summaryUnconfirmed.value) return;
    closeEditor();
    form.value = policyForm(status.value.policy);
    editing.value = true;
  }

  async function rereadPolicy() {
    if (!editing.value || rereading.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const ticket = ++policyTicket;
    rereading.value = true;
    serverPolicyError.value = '';
    try {
      const result = await api.get(POLICY_URL);
      if (!current(scope) || ticket !== policyTicket) return;
      if (!isPolicyResponse(result)) throw new Error('服务器策略格式不符');
      serverPolicy.value = result;
    } catch (failure) {
      if (!current(scope) || ticket !== policyTicket) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '策略读取被拒绝：');
        return;
      }
      serverPolicy.value = null;
      serverPolicyError.value = `未能读取服务器当前策略：${failureText(failure)}`;
    } finally {
      if (current(scope) && ticket === policyTicket) rereading.value = false;
    }
  }

  // 摘要可能早于一次结果未在本页确认的保存：记下当时最新的状态读取编号，只有之后发出的读取成功才解除。
  function markSummaryUnconfirmed() {
    summaryUnconfirmed.value = true;
    unconfirmedTicket = statusTicket;
  }

  async function markUnknown() {
    markSummaryUnconfirmed();
    saveUnknown.value = true;
    saveError.value = '';
    ElMessage.warning('保存结果未确认，页面不会自动重发；请核对服务器当前读取到的策略');
    // 只认本次保存结束后发出的读取：作废保存前仍在进行的手动读取和旧读数。
    policyTicket += 1;
    rereading.value = false;
    serverPolicy.value = null;
    serverPolicyError.value = '';
    await rereadPolicy();
  }

  // 结果返回前本页已重置（收起、离开、会话变化）：不发布结果；仍挂载时提示本页未确认，不静默丢失写入结果。
  // 卡片若已重新展开，当前摘要来自这次返回之前发出的读取，可能早于该保存：标记待核对，直到之后发出的读取成功。
  function reportUnconfirmedSave() {
    if (disposed) return;
    ElMessage.warning(UNCONFIRMED_AFTER_RESET);
    if (expanded.value) markSummaryUnconfirmed();
  }

  // 重置后才返回的明确拒绝（4xx）：策略肯定未保存，摘要不受影响，不标记待核对。
  function reportRefusedAfterReset(failure) {
    if (!disposed) ElMessage.warning(REFUSED_AFTER_RESET + failureText(failure));
  }

  async function putPolicy(body, scope) {
    saveError.value = '';
    try {
      const result = await api.put(POLICY_URL, body);
      if (!current(scope)) {
        reportUnconfirmedSave();
        return;
      }
      if (!isPolicyResponse(result) || !samePolicy(result, body)) {
        await markUnknown();
        return;
      }
      // 保存前发出的状态读取可能带回旧策略：先作废，再发布已确认的策略。
      statusTicket += 1;
      loading.value = false;
      status.value = { ...status.value, policy: result };
      summaryUnconfirmed.value = false;
      closeEditor();
      ElMessage.success('保留策略已保存；运行中的自动任务从下一轮开始应用');
    } catch (failure) {
      if (!current(scope)) {
        if (isDefiniteRefusal(failure)) reportRefusedAfterReset(failure);
        else reportUnconfirmedSave();
        return;
      }
      if (isAccessLoss(failure)) loseAccess(failure, '策略保存被拒绝：');
      else if (isDefiniteRefusal(failure)) saveError.value = `策略未保存：${failureText(failure)}`;
      else await markUnknown();
    }
  }

  // 收紧检查：平时与当前显示的策略比较。此前的保存结果未确认时，与页面上已读取到的每一份策略（保存结束后读取的
  // 服务器策略、之后刷新的摘要）逐一比较，任一更严格，或读不到服务器策略，都要确认。返回空串表示不需确认。
  function tighteningLead(body) {
    const shown = status.value?.policy ?? null;
    if (!saveUnknown.value) return policyTightens(shown, body) ? '新策略比当前显示的策略更严格。' : '';
    if (!serverPolicy.value) return '未能确认服务器当前策略，新策略可能更严格。';
    if (policyTightens(serverPolicy.value, body) || policyTightens(shown, body))
      return '此前的保存结果未确认；新策略比页面上已读取到的策略更严格。';
    return '';
  }

  async function savePolicy() {
    if (saveBlocked.value) return;
    const body = draft.value.body;
    const lead = tighteningLead(body);
    const scope = stamp();
    if (!current(scope)) return;
    saving.value = true;
    try {
      if (lead) {
        try {
          await ElMessageBox.confirm(lead + TIGHTEN_DETAIL, '收紧保留策略', {
            type: 'warning',
            confirmButtonText: '保存并收紧',
            cancelButtonText: '返回修改',
          });
        } catch {
          return;
        }
        if (!current(scope)) {
          if (!disposed) ElMessage.warning(NOT_SENT_AFTER_RESET);
          return;
        }
      }
      await putPolicy(body, scope);
    } finally {
      saving.value = false;
    }
  }

  watch(active, reset, { flush: 'sync' });
  const stopListening = listenForAuthChange(() => {
    reset();
    session = getApiSessionGeneration();
  });
  onScopeDispose(() => {
    disposed = true;
    reset();
    stopListening();
  });

  return {
    expanded,
    status,
    page,
    loading,
    error,
    editing,
    form,
    draft,
    saving,
    saveError,
    saveUnknown,
    serverPolicy,
    serverPolicyError,
    rereading,
    summaryUnconfirmed,
    saveBlocked,
    toggle,
    load,
    openEditor,
    closeEditor,
    savePolicy,
    rereadPolicy,
  };
}

export function useQuickCleanupPreview({ projectId, active }, onAccessLost = () => {}) {
  const preview = ref(null);
  const loading = ref(false);
  const error = ref('');
  let lifetime = 0;
  let ticket = 0;
  let session = getApiSessionGeneration();
  let disposed = false;

  function reset() {
    lifetime += 1;
    preview.value = null;
    loading.value = false;
    error.value = '';
  }

  function currentSession() {
    const latest = getApiSessionGeneration();
    if (!disposed && latest !== session) {
      session = latest;
      reset();
    }
    return latest;
  }

  const stamp = () => ({ lifetime, projectId: projectId.value, session: currentSession() });
  const current = (scope) =>
    !disposed &&
    active.value &&
    scope.session === currentSession() &&
    scope.lifetime === lifetime &&
    scope.projectId === projectId.value;

  function failureMessage(failure) {
    if (failure?.status === 404) return '项目不存在或已进入回收站，无法读取清理预估';
    if (failure?.status === 409 && failure.code === 'BASELINE_BUSY')
      return '项目历史正忙（可能正在恢复或删除记录），请稍后手动重新读取';
    return `清理预估读取失败：${failureText(failure)}`;
  }

  async function load() {
    if (disposed || !active.value || !Number.isSafeInteger(projectId.value) || loading.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const request = ++ticket;
    loading.value = true;
    error.value = '';
    try {
      const result = await api.get(`/api/admin/projects/${scope.projectId}/quick-history/cleanup-preview`);
      if (!current(scope) || request !== ticket) return;
      if (!isCleanupPreview(result, scope.projectId)) throw new Error('清理预估与当前项目不一致或格式不符，未显示');
      preview.value = result;
    } catch (failure) {
      if (!current(scope) || request !== ticket) return;
      if (isAccessLoss(failure)) {
        reset();
        ElMessage.error(`清理预估读取被拒绝：${failureText(failure)}`);
        onAccessLost();
        return;
      }
      if (failure?.status === 404) preview.value = null;
      error.value = failureMessage(failure);
      ElMessage.error(error.value);
    } finally {
      if (current(scope) && request === ticket) loading.value = false;
    }
  }

  watch(
    [projectId, active],
    () => {
      reset();
      session = getApiSessionGeneration();
    },
    { flush: 'sync' },
  );
  const stopListening = listenForAuthChange(() => {
    reset();
    session = getApiSessionGeneration();
  });
  onScopeDispose(() => {
    disposed = true;
    reset();
    stopListening();
  });

  return { preview, loading, error, load };
}
