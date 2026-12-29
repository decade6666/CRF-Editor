import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue';
import { api, getApiSessionGeneration } from './useApi.js';
import { failureText, isAccessLoss, isDefiniteRefusal, listenForAuthChange } from './useQuickHistoryControls.js';

// C6 H3：回收站项目的快速历史预清理。读取摘要 -> 一次确认 -> 按服务器给出的精确批次逐批清理，
// 每批提交后重新读取；停止、关闭、切项目、会话变化与卸载都会结束或丢弃在途结果。
// 5xx/连接中断只视为结果未确认，绝不自动重发；重新读取后必须重新确认才会继续。
export const PURGE_BLOCK_REASON_LABELS = Object.freeze({
  history_bytes: '快速历史超过大小上限',
  history_rows: '快速历史条数超过上限',
});
const BLOCK_REASONS = new Set(Object.keys(PURGE_BLOCK_REASON_LABELS));
const MALFORMED_SUMMARY = '快速历史信息与该项目不符或格式不正确，未更新显示；请重新读取。';

export function purgeBlockReasonLabel(reason) {
  if (reason === null || reason === undefined || reason === '') return '';
  return Object.prototype.hasOwnProperty.call(PURGE_BLOCK_REASON_LABELS, reason)
    ? PURGE_BLOCK_REASON_LABELS[reason]
    : '快速历史超过限制';
}

const safeCount = (value) => (Number.isSafeInteger(value) && value >= 0 ? value : 0);
const safeSeq = (value) => (Number.isSafeInteger(value) && value >= 0 ? value : null);

function normalizeBatch(batch) {
  if (!batch || typeof batch !== 'object') {
    return {
      snapshot_ids: [],
      count: 0,
      stored_bytes: 0,
      scheduled_count: 0,
      protection_count: 0,
      first_capture_seq: null,
      last_capture_seq: null,
    };
  }
  const ids = Array.isArray(batch.snapshot_ids)
    ? batch.snapshot_ids.filter((id) => typeof id === 'string' && id.length > 0)
    : [];
  return {
    snapshot_ids: ids,
    count: safeCount(batch.count) || ids.length,
    stored_bytes: safeCount(batch.stored_bytes),
    scheduled_count: safeCount(batch.scheduled_count),
    protection_count: safeCount(batch.protection_count),
    first_capture_seq: safeSeq(batch.first_capture_seq),
    last_capture_seq: safeSeq(batch.last_capture_seq),
  };
}

export function normalizeSummary(value, projectId) {
  if (!value || typeof value !== 'object' || value.project_id !== projectId) return null;
  const reason = value.purge_block_reason ?? null;
  if (reason !== null && !BLOCK_REASONS.has(reason)) return null;
  return {
    project_id: value.project_id,
    project_name: typeof value.project_name === 'string' ? value.project_name : '',
    stored_bytes: safeCount(value.stored_bytes),
    snapshots: safeCount(value.snapshots),
    reviews: safeCount(value.reviews),
    receipts: safeCount(value.receipts),
    limit_bytes: safeCount(value.limit_bytes),
    limit_rows: safeCount(value.limit_rows),
    purge_block_reason: reason,
    pinned_count: safeCount(value.pinned_count),
    protection_count: safeSeq(value.protection_count),
    last_capture_seq: safeSeq(value.last_capture_seq),
    batch: normalizeBatch(value.batch),
  };
}

export function normalizeCleanupResult(value) {
  if (
    !value ||
    typeof value !== 'object' ||
    !Number.isSafeInteger(value.deleted_count) ||
    value.deleted_count < 0 ||
    !Number.isSafeInteger(value.deleted_bytes) ||
    value.deleted_bytes < 0
  ) {
    return null;
  }
  const reason = value.purge_block_reason ?? null;
  if (reason !== null && !BLOCK_REASONS.has(reason)) return null;
  return {
    deleted_count: value.deleted_count,
    deleted_bytes: value.deleted_bytes,
    purge_block_reason: reason,
  };
}

function highestSequenceOf(summary) {
  if (!summary) return null;
  return summary.last_capture_seq ?? summary.batch?.last_capture_seq ?? null;
}

function cannotHelpFor(summary) {
  return Boolean(summary && summary.limit_rows > 0 && summary.receipts > summary.limit_rows);
}

function failureDetail(failure) {
  if (!failure || typeof failure !== 'object') return null;
  if (failure.code === 'RECYCLED_HISTORY_CHANGED' || failure.code === 'BASELINE_BUSY') {
    return { code: failure.code, message: failure.message };
  }
  const raw = typeof failure.message === 'string' ? failure.message.trim() : '';
  if (!raw.startsWith('{')) return null;
  try {
    const parsed = JSON.parse(raw);
    const detail = parsed?.detail && typeof parsed.detail === 'object' ? parsed.detail : parsed;
    return detail && typeof detail.code === 'string' ? detail : null;
  } catch {
    return null;
  }
}

function readFailureMessage(failure) {
  if (failure?.status === 404) return '项目不存在或已不在回收站，无法清理快速历史。';
  if (isAccessLoss(failure)) return `快速历史读取被拒绝：${failureText(failure)}`;
  return `快速历史读取失败：${failureText(failure)}`;
}

function cleanupRefusalMessage(failure) {
  const detail = failureDetail(failure);
  if (failure?.status === 404) return '项目不存在或已不在回收站，无法清理快速历史。';
  if (isAccessLoss(failure)) return `清理快速历史被拒绝：${failureText(failure)}`;
  if (detail?.code === 'RECYCLED_HISTORY_CHANGED') return '快速历史已发生变化，本批未删除；请重新读取后再确认。';
  if (detail?.code === 'BASELINE_BUSY') return '该项目的历史正在被读取、生成或清理，本批未删除；请稍后重新读取。';
  return `清理未完成：${failureText(failure)}`;
}

export function useRecycledHistoryCleanup({ visible, projectId }, { onChanged = () => {} } = {}) {
  const summary = shallowRef(null);
  const loading = ref(false);
  const phase = ref('idle');
  const error = ref('');
  const outcome = shallowRef(null);
  const checked = ref(false);
  const running = ref(false);
  const sending = ref(false);
  const stopRequested = ref(false);
  const deletedCount = ref(0);
  const deletedBytes = ref(0);

  let lifetime = 0;
  let readTicket = 0;
  let session = getApiSessionGeneration();
  let disposed = false;
  let confirmedMaxSeq = null;
  let attempted = false;
  let changedEmitted = false;

  const cannotHelp = computed(() => cannotHelpFor(summary.value));
  const highestSeq = computed(() => highestSequenceOf(summary.value));
  const canStart = computed(() => {
    const value = summary.value;
    return Boolean(
      value &&
      value.purge_block_reason &&
      !cannotHelp.value &&
      value.batch.snapshot_ids.length > 0 &&
      !loading.value &&
      !running.value &&
      phase.value === 'ready',
    );
  });

  function flushChanged() {
    if (attempted && !changedEmitted) {
      changedEmitted = true;
      onChanged();
    }
  }

  function clearState() {
    summary.value = null;
    loading.value = false;
    phase.value = 'idle';
    error.value = '';
    outcome.value = null;
    checked.value = false;
    running.value = false;
    sending.value = false;
    stopRequested.value = false;
    deletedCount.value = 0;
    deletedBytes.value = 0;
    confirmedMaxSeq = null;
    attempted = false;
    changedEmitted = false;
    readTicket += 1;
  }

  function discard() {
    flushChanged();
    lifetime += 1;
    clearState();
  }

  function syncSession() {
    const latest = getApiSessionGeneration();
    if (!disposed && latest !== session) {
      session = latest;
      discard();
    }
    return latest;
  }

  function current(scope) {
    if (disposed || !visible.value) return false;
    const latest = getApiSessionGeneration();
    if (latest !== session) {
      session = latest;
      discard();
      return false;
    }
    return scope.session === latest && scope.lifetime === lifetime && scope.projectId === projectId.value;
  }

  const stamp = () => ({ lifetime, projectId: projectId.value, session: syncSession() });

  async function read() {
    syncSession();
    if (disposed || !visible.value || !Number.isSafeInteger(projectId.value) || loading.value || running.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const ticket = ++readTicket;
    loading.value = true;
    phase.value = 'loading';
    error.value = '';
    outcome.value = null;
    checked.value = false;
    confirmedMaxSeq = null;
    try {
      const result = await api.get(`/api/admin/recycled-projects/${scope.projectId}/quick-history`);
      if (!current(scope) || ticket !== readTicket) return;
      const normalized = normalizeSummary(result, scope.projectId);
      if (!normalized) {
        summary.value = null;
        phase.value = 'error';
        error.value = MALFORMED_SUMMARY;
        return;
      }
      summary.value = normalized;
      phase.value = 'ready';
    } catch (failure) {
      if (!current(scope) || ticket !== readTicket) return;
      summary.value = null;
      phase.value = 'error';
      error.value = readFailureMessage(failure);
    } finally {
      if (current(scope) && ticket === readTicket) loading.value = false;
    }
  }

  async function start() {
    syncSession();
    if (disposed || !visible.value || running.value || loading.value || !canStart.value || !checked.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const project = scope.projectId;
    confirmedMaxSeq = highestSequenceOf(summary.value);
    checked.value = false;
    stopRequested.value = false;
    changedEmitted = false;
    outcome.value = null;
    error.value = '';
    phase.value = 'running';
    running.value = true;
    try {
      while (current(scope)) {
        if (stopRequested.value) break;
        const value = summary.value;
        if (!value) break;
        if (!value.purge_block_reason) {
          outcome.value = { kind: 'under_limit' };
          break;
        }
        if (cannotHelpFor(value)) {
          outcome.value = { kind: 'cannot_help' };
          break;
        }
        const ids = value.batch.snapshot_ids;
        if (!Array.isArray(ids) || ids.length === 0) {
          outcome.value = { kind: 'nothing_left' };
          break;
        }
        const batchMax = value.batch.last_capture_seq;
        if (Number.isSafeInteger(batchMax) && Number.isSafeInteger(confirmedMaxSeq) && batchMax > confirmedMaxSeq) {
          outcome.value = { kind: 'needs_reconfirm', shownSeq: confirmedMaxSeq, batchSeq: batchMax };
          confirmedMaxSeq = null;
          break;
        }
        sending.value = true;
        attempted = true;
        let result;
        try {
          result = await api.post(`/api/admin/recycled-projects/${project}/quick-history/cleanup`, {
            snapshot_ids: [...ids],
            confirm_history_loss: true,
          });
        } catch (failure) {
          if (!current(scope)) {
            onChanged();
            return;
          }
          sending.value = false;
          confirmedMaxSeq = null;
          summary.value = null;
          if (isDefiniteRefusal(failure)) {
            phase.value = 'error';
            error.value = cleanupRefusalMessage(failure);
          } else {
            phase.value = 'unconfirmed';
            error.value = '';
          }
          break;
        }
        // 关闭时的刷新可能早于这一批提交；迟到的批次落定后再通知一次，回收站才不会停在旧数据。
        if (!current(scope)) {
          onChanged();
          return;
        }
        sending.value = false;
        const cleaned = normalizeCleanupResult(result);
        if (!cleaned) {
          confirmedMaxSeq = null;
          summary.value = null;
          phase.value = 'unconfirmed';
          error.value = '';
          break;
        }
        deletedCount.value += cleaned.deleted_count;
        deletedBytes.value += cleaned.deleted_bytes;
        let next;
        try {
          next = await api.get(`/api/admin/recycled-projects/${project}/quick-history`);
        } catch (failure) {
          if (!current(scope)) return;
          confirmedMaxSeq = null;
          summary.value = null;
          phase.value = 'error';
          error.value = `已清理 ${deletedCount.value} 条，但重新读取快速历史失败：${failureText(failure)}；请重新读取确认剩余状态，页面不会自动继续。`;
          break;
        }
        if (!current(scope)) return;
        const normalized = normalizeSummary(next, project);
        if (!normalized) {
          confirmedMaxSeq = null;
          summary.value = null;
          phase.value = 'error';
          error.value = `已清理 ${deletedCount.value} 条，但服务器返回的快速历史信息与该项目不符或格式不正确；请重新读取确认剩余状态，页面不会自动继续。`;
          break;
        }
        summary.value = normalized;
        if (stopRequested.value) break;
      }
      if (current(scope)) {
        if (stopRequested.value && !outcome.value) {
          const value = summary.value;
          if (!value?.purge_block_reason) outcome.value = { kind: 'under_limit' };
          else if (cannotHelpFor(value)) outcome.value = { kind: 'cannot_help' };
          else if (value.batch.snapshot_ids.length === 0) outcome.value = { kind: 'nothing_left' };
          else outcome.value = { kind: 'stopped' };
        }
        if (phase.value === 'running') phase.value = 'ready';
        if (outcome.value?.kind === 'stopped' || outcome.value?.kind === 'needs_reconfirm') confirmedMaxSeq = null;
      }
    } finally {
      if (scope.lifetime === lifetime) {
        running.value = false;
        sending.value = false;
      }
      flushChanged();
    }
  }

  function stop() {
    if (!running.value) return;
    stopRequested.value = true;
  }

  function close() {
    discard();
  }

  watch(
    [visible, projectId],
    ([open, id], previous) => {
      if (!open) {
        discard();
        return;
      }
      if (previous && previous[0] === true && previous[1] === id) return;
      discard();
      session = getApiSessionGeneration();
      if (Number.isSafeInteger(id)) void read();
    },
    // 不用 sync：两个 prop 会先后更新，同步触发会用旧项目多读一次；迟到结果另由 current() 拦截。
    { immediate: true },
  );
  const stopListening = listenForAuthChange(() => {
    discard();
    session = getApiSessionGeneration();
  });
  onScopeDispose(() => {
    disposed = true;
    discard();
    stopListening();
  });

  return {
    summary,
    loading,
    phase,
    error,
    outcome,
    checked,
    running,
    sending,
    stopRequested,
    deletedCount,
    deletedBytes,
    cannotHelp,
    highestSeq,
    canStart,
    read,
    start,
    stop,
    close,
  };
}
