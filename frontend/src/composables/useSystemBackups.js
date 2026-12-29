// C7 系统完整备份（全局管理员）前端组合函数：冻结 HTTP 合同的状态/集合/记录/比较/完整传输/策略与清理确认。
// 所有请求经 useApi（子路径安全）；只在页面活动 + 当前会话有效时发布结果，离开/切换/角色丢失或会话变化
// 都使在途响应失效；未知写入结果只按请求编号查询，绝不自动重发。真实文件选择器与浏览器交互延后 C5。
import { computed, onScopeDispose, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api, getApiSessionGeneration, SYSTEM_BACKUP_DOWNLOAD_CAP } from './useApi.js';
import { failureText, listenForAuthChange, newRequestId as newBackupRequestId } from './adminHelpers.js';

export { failureText, newBackupRequestId, SYSTEM_BACKUP_DOWNLOAD_CAP };

export const SYSTEM_BACKUPS_BASE = '/api/admin/system-backups';
export const SYSTEM_BACKUP_PAGE_SIZE = 20;
// 活动页展开时仅用于状态/进度的有界轮询间隔；不新增配置，也不是任务调度器。
export const SYSTEM_BACKUP_POLL_INTERVAL_MS = 5000;

export const RUN_STATUS_LABELS = Object.freeze({
  accepted: '已受理',
  capturing: '采集数据',
  rendering: '生成原件',
  verifying: '校验',
  publishing: '发布',
  complete: '已完成',
  failed: '失败',
  interrupted: '服务中断终止',
  cancelled: '已取消',
});

export const RUN_ORIGIN_LABELS = Object.freeze({ manual: '手动', scheduled: '定时' });

const RUN_STATUSES = Object.keys(RUN_STATUS_LABELS);
const RUN_ORIGINS = Object.keys(RUN_ORIGIN_LABELS);
const HEX32 = /^[0-9a-f]{32}$/;
const HEX64 = /^[0-9a-f]{64}$/;
const HHMM = /^([01][0-9]|2[0-3]):[0-5][0-9]$/;

const isObject = (value) => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const isString = (value) => typeof value === 'string';
const isInt = (value) => Number.isSafeInteger(value);
const isCount = (value) => isInt(value) && value >= 0;
const isPositive = (value) => isInt(value) && value >= 1;
const isHex32 = (value) => isString(value) && HEX32.test(value);
const isHex64 = (value) => isString(value) && HEX64.test(value);
const isWarnings = (value) =>
  Array.isArray(value) && value.every((item) => isObject(item) && isString(item.code) && isString(item.detail));
const isHhmm = (value) => isString(value) && HHMM.test(value);

// 浏览器是否提供用户可写的文件流能力（File System Access 的用户选择可写句柄）。
export function supportsSystemBackupDownload(scope = typeof window === 'undefined' ? {} : window) {
  return Boolean(scope && typeof scope.showSaveFilePicker === 'function');
}

export function isAccessLoss(failure) {
  return failure?.status === 401 || failure?.status === 403;
}
export function isDefiniteRefusal(failure) {
  return Number.isInteger(failure?.status) && failure.status >= 400 && failure.status < 500;
}
const CLOSED_REFUSAL_PAIRS = new Set([
  'SYSTEM_BACKUP_INVALID_INPUT:400',
  'SYSTEM_BACKUP_NOT_FOUND:404',
  'SYSTEM_BACKUP_BUSY:409',
  'SYSTEM_BACKUP_UNAVAILABLE:409',
  'SYSTEM_BACKUP_STALE_STATE:409',
  'SYSTEM_BACKUP_PREVIEW_EXPIRED:409',
  'SYSTEM_BACKUP_PREVIEW_MISMATCH:409',
  'SYSTEM_BACKUP_PROTECTED:409',
  'SYSTEM_BACKUP_PREVIEW_LIMIT:413',
  'SYSTEM_BACKUP_REQUEST_LIMIT:413',
  'SYSTEM_BACKUP_REQUEST_CONFLICT:409',
]);
export function isClosedRefusal(failure) {
  return (
    isString(failure?.code) &&
    Number.isInteger(failure?.status) &&
    CLOSED_REFUSAL_PAIRS.has(`${failure.code}:${failure.status}`)
  );
}

// ── 冻结 DTO 校验 ──

export function isPolicyBody(policy) {
  if (!isObject(policy)) return false;
  const { schedule, age, size } = policy;
  if (!isObject(schedule) || !isObject(age) || !isObject(size)) return false;
  if (typeof schedule.enabled !== 'boolean' || !isHhmm(schedule.time)) return false;
  if (typeof age.enabled !== 'boolean' || !isPositive(age.days)) return false;
  if (typeof size.enabled !== 'boolean') return false;
  if (size.bytes !== null && !isPositive(size.bytes)) return false;
  if (size.enabled && !isPositive(size.bytes)) return false;
  return true;
}

export function isPolicyResponse(value) {
  return isObject(value) && isCount(value.generation) && isPolicyBody(value.policy);
}

export function isRunRecord(value) {
  if (!isObject(value)) return false;
  if (!isHex32(value.id) || !RUN_ORIGINS.includes(value.origin) || !RUN_STATUSES.includes(value.status)) return false;
  if (!isString(value.created_at)) return false;
  for (const key of ['capture_started_at', 'capture_completed_at', 'completed_at']) {
    if (value[key] !== null && !isString(value[key])) return false;
  }
  if (value.set_id !== null && !isHex32(value.set_id)) return false;
  if (!isObject(value.progress) || !isInt(value.progress.projects_done)) return false;
  if (value.progress.projects_total !== null && !isInt(value.progress.projects_total)) return false;
  if (value.error !== null && !(isObject(value.error) && isString(value.error.code) && isString(value.error.detail)))
    return false;
  return isWarnings(value.warnings);
}

export function isRunResult(value) {
  return isObject(value) && isHex32(value.run_id) && RUN_STATUSES.includes(value.status);
}

const isStorageCount = (value) => value === null || isCount(value);
const isStorageSummary = (value) =>
  isObject(value) &&
  isStorageCount(value.free_bytes) &&
  (value.same_device === null || typeof value.same_device === 'boolean') &&
  isStorageCount(value.c6_reserve_bytes) &&
  isCount(value.retained_bytes) &&
  isCount(value.manual_bytes) &&
  isCount(value.protection_bytes) &&
  isCount(value.staging_bytes) &&
  isCount(value.transport_bytes) &&
  isCount(value.residual_bytes);

// 未知/null 与实测 0 必须可区分：free/same_device/c6 允许 null（未知/不适用），其余计数必须为实测整数。
export function isStatusResponse(value) {
  if (!isObject(value)) return false;
  if (typeof value.available !== 'boolean' || typeof value.busy !== 'boolean') return false;
  if (value.active_run !== null && !isRunRecord(value.active_run)) return false;
  if (value.last_outcome !== null && !isRunRecord(value.last_outcome)) return false;
  if (value.next_due !== null) {
    const due = value.next_due;
    if (
      !isObject(due) ||
      !isString(due.local_date) ||
      !isHhmm(due.time) ||
      !isString(due.zone) ||
      !isInt(due.offset_minutes)
    )
      return false;
  }
  if (!isString(value.observed_zone) || !isInt(value.offset_minutes)) return false;
  if (value.clock_warning !== null && !isString(value.clock_warning)) return false;
  if (!isStorageSummary(value.storage)) return false;
  return isWarnings(value.warnings);
}

export function isPaged(value, itemValidator) {
  if (!isObject(value) || !Array.isArray(value.items)) return false;
  if (!isCount(value.total) || !isPositive(value.page)) return false;
  if (!isInt(value.limit) || value.limit < 1 || value.limit > 100) return false;
  return value.items.every(itemValidator);
}

export function isSetSummary(value) {
  if (!isObject(value)) return false;
  if (!isHex32(value.id) || !isHex32(value.run_id) || !RUN_ORIGINS.includes(value.origin)) return false;
  if (!isString(value.captured_at)) return false;
  if (value.completed_at !== null && !isString(value.completed_at)) return false;
  for (const key of ['byte_count', 'project_count', 'active_project_count']) if (!isCount(value[key])) return false;
  if (!isHex64(value.manifest_sha256) || typeof value.usable !== 'boolean') return false;
  if (!Array.isArray(value.protected_reasons) || !value.protected_reasons.every(isString)) return false;
  return typeof value.cleanup_complete === 'boolean';
}

export const isSetPage = (value) => isPaged(value, isSetSummary);

export function isSetProject(value) {
  return (
    isObject(value) &&
    isPositive(value.project_id) &&
    isString(value.name) &&
    typeof value.deleted === 'boolean' &&
    isHex32(value.incarnation) &&
    isCount(value.records_count)
  );
}

export const isProjectPage = (value) => isPaged(value, isSetProject);

export function isHistoryRecordInfo(value) {
  if (!isObject(value)) return false;
  if (!isString(value.id) || !value.id || !isString(value.label) || !isString(value.created_at)) return false;
  if (!isHex64(value.content_hash)) return false;
  if (!['formal_pair', 'data_only'].includes(value.kind)) return false;
  if (!['manual', 'scheduled', 'restore_protection'].includes(value.origin)) return false;
  if (!['live_history', 'full_set'].includes(value.storage_source)) return false;
  if (!isObject(value.capabilities)) return false;
  if (value.layout_hash !== null && !isHex64(value.layout_hash)) return false;
  if (!['server_automatic', 'explicit', 'uncaptured'].includes(value.layout_mode)) return false;
  if (value.asset_hash !== null && !isHex64(value.asset_hash)) return false;
  if (!Array.isArray(value.artifacts)) return false;
  return value.artifacts.every(
    (item) =>
      isObject(item) && ['ecrf', 'acrf'].includes(item.kind) && isCount(item.byte_count) && isHex64(item.sha256),
  );
}

export const isRecordPage = (value) => isPaged(value, isHistoryRecordInfo);

export function isRecordDetail(value) {
  return (
    isObject(value) &&
    isHex32(value.set_id) &&
    isPositive(value.project_id) &&
    isHex32(value.project_incarnation) &&
    isHistoryRecordInfo(value.record) &&
    isObject(value.snapshot) &&
    isObject(value.column_widths)
  );
}

export function isCleanupPreview(value) {
  if (!isObject(value)) return false;
  if (!isHex32(value.preview_id) || !isHex64(value.preview_hash) || !isString(value.expires_at)) return false;
  if (!isCount(value.catalog_generation)) return false;
  if (!isCount(value.eligible_bytes) || !isCount(value.projected_retained_bytes)) return false;
  if (
    !Array.isArray(value.eligible) ||
    !value.eligible.every((item) => isObject(item) && isHex32(item.id) && isCount(item.byte_count))
  )
    return false;
  if (
    !Array.isArray(value.protected) ||
    !value.protected.every(
      (item) => isObject(item) && isHex32(item.id) && Array.isArray(item.reasons) && item.reasons.every(isString),
    )
  )
    return false;
  return isWarnings(value.warnings);
}

export function isPolicyPreview(value) {
  if (!isObject(value) || !isHex32(value.preview_id) || !isHex64(value.preview_hash)) return false;
  if (!isString(value.expires_at) || !isCount(value.current_generation) || !isPolicyBody(value.policy)) return false;
  const cleanup = value.cleanup;
  if (!isObject(cleanup)) return false;
  for (const key of ['eligible', 'protected', 'eligible_bytes', 'projected_retained_bytes'])
    if (!isCount(cleanup[key])) return false;
  return isWarnings(cleanup.warnings);
}

export function isCleanupResult(value) {
  if (!isObject(value) || typeof value.cleanup_complete !== 'boolean' || !isCount(value.residual_bytes)) return false;
  if (!Array.isArray(value.removed_ids) || !value.removed_ids.every(isHex32)) return false;
  return isWarnings(value.warnings);
}

export function classifyCleanupResult(result, expectedIds = []) {
  const removedIds = [...result.removed_ids];
  const removed = new Set(removedIds);
  const expected = [...expectedIds];
  const confirmedIds = expected.filter((id) => removed.has(id));
  const warningDetails = result.warnings.map((item) => `${item.code}：${item.detail}`).join('；');
  const hasNoSafePoint = result.warnings.some((item) => item.code === 'SYSTEM_BACKUP_NO_SAFE_POINT');
  let kind;
  if (hasNoSafePoint) kind = 'no-safe-point';
  else if (result.residual_bytes > 0) kind = 'residual';
  else if (confirmedIds.length < expected.length || !result.cleanup_complete) kind = 'partial';
  else if (expected.length === 0) kind = result.warnings.length ? 'warnings' : 'noop';
  else if (result.warnings.length) kind = 'warnings';
  else kind = 'complete';
  return {
    kind,
    removedIds,
    confirmedIds,
    expectedIds: expected,
    residualBytes: result.residual_bytes,
    warnings: result.warnings,
    warningDetails,
    cleanupComplete: result.cleanup_complete,
  };
}

// ── 策略表单 ──

const MAX_POLICY_INTEGER = Number.MAX_SAFE_INTEGER;
const readPositive = (text) => {
  const value = String(text ?? '').trim();
  if (!/^[1-9][0-9]*$/.test(value)) return null;
  const number = Number(value);
  return Number.isSafeInteger(number) ? number : null;
};

export function policyRequestBodyFrom(form) {
  const errors = [];
  if (!isHhmm(form?.scheduleTime)) errors.push('请填写合法的每日执行时间（HH:MM）');
  const days = readPositive(form?.ageDays);
  if (days === null) errors.push(`保留天数必须是 1 到 ${MAX_POLICY_INTEGER} 的整数`);
  const bytes = form?.sizeBytes === '' || form?.sizeBytes == null ? null : readPositive(form.sizeBytes);
  if (form?.sizeBytes != null && form?.sizeBytes !== '' && bytes === null)
    errors.push(`存储上限必须是 1 到 ${MAX_POLICY_INTEGER} 的整数`);
  if (form?.sizeEnabled && bytes === null) errors.push('开启按容量清理时必须填写存储上限（字节）');
  if (errors.length) return { body: null, errors };
  return {
    body: {
      schedule: { enabled: Boolean(form.scheduleEnabled), time: form.scheduleTime },
      age: { enabled: Boolean(form.ageEnabled), days },
      size: { enabled: Boolean(form.sizeEnabled), bytes },
    },
    errors,
  };
}

export function policyFormFrom(policy) {
  return {
    scheduleEnabled: policy.schedule.enabled,
    scheduleTime: policy.schedule.time,
    ageEnabled: policy.age.enabled,
    ageDays: String(policy.age.days),
    sizeEnabled: policy.size.enabled,
    sizeBytes: policy.size.bytes === null ? '' : String(policy.size.bytes),
  };
}

export function useSystemBackups(active, onAccessLost = () => {}) {
  const expanded = ref(false);
  const status = ref(null);
  const policy = ref(null);
  const loading = ref(false);
  const error = ref('');

  const sets = ref([]);
  const setsTotal = ref(0);
  const setsPage = ref(1);
  const selectedSet = ref(null);
  const selectionLoading = ref(false);
  const projects = ref([]);
  const projectsTotal = ref(0);
  const projectsPage = ref(1);
  const selectedProject = ref(null);
  const records = ref([]);
  const recordsTotal = ref(0);
  const recordsPage = ref(1);
  const selectedRecord = ref(null);

  const beforeId = ref('');
  const afterId = ref('');
  const comparison = ref(null);
  const comparisonLoading = ref(false);
  let comparisonTicket = 0;
  let comparisonVersion = 0;
  let comparisonOrder = null;

  const manualRequestId = ref('');
  const manualRunId = ref('');
  const manualStatus = ref('');
  const manualUnknown = ref(false);
  const manualBusy = ref(false);

  const editorOpen = ref(false);
  const policyForm = ref(null);
  const policyPreview = ref(null);
  const policySaving = ref(false);

  const cleanupPreview = ref(null);
  const cleanupBusy = ref(false);

  let lifetime = 0;
  let session = getApiSessionGeneration();
  let statusTicket = 0;
  let setsTicket = 0;
  let projectsTicket = 0;
  let recordsTicket = 0;
  let manualTicket = 0;
  let policyTicket = 0;
  let disposed = false;
  let pollTimer = null;
  // 每个整包下载拥有自己的取消控制器；会话/选择离开/重置都会中止尚未完成的下载。
  const activeDownloads = new Set();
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

  function invalidateComparison({ clearPair = false } = {}) {
    comparisonTicket += 1;
    comparisonVersion += 1;
    comparisonLoading.value = false;
    comparison.value = null;
    comparisonOrder = null;
    if (clearPair) {
      beforeId.value = '';
      afterId.value = '';
    }
  }

  function clearSelection({ keepSet = false } = {}) {
    projectsTicket += 1;
    recordsTicket += 1;
    selectionLoading.value = false;
    if (!keepSet) selectedSet.value = null;
    projects.value = [];
    projectsTotal.value = 0;
    projectsPage.value = 1;
    selectedProject.value = null;
    records.value = [];
    recordsTotal.value = 0;
    recordsPage.value = 1;
    selectedRecord.value = null;
    invalidateComparison({ clearPair: true });
  }

  // 重置一切：离开/收起/会话变化/卸载；在途请求过 current 守卫后自然丢弃。
  function cancelDownloads() {
    for (const controller of activeDownloads) {
      try {
        controller.abort();
      } catch {
        /* 已结束 */
      }
    }
    activeDownloads.clear();
  }

  function reset() {
    lifetime += 1;
    stopPolling();
    cancelDownloads();
    expanded.value = false;
    status.value = null;
    policy.value = null;
    loading.value = false;
    error.value = '';
    sets.value = [];
    setsTotal.value = 0;
    setsPage.value = 1;
    manualUnknown.value = false;
    manualBusy.value = false;
    manualRunId.value = '';
    manualStatus.value = '';
    editorOpen.value = false;
    policyForm.value = null;
    policyPreview.value = null;
    policySaving.value = false;
    cleanupPreview.value = null;
    cleanupBusy.value = false;
    clearSelection();
  }

  function loseAccess(failure, prefix) {
    reset();
    ElMessage.error(prefix + failureText(failure));
    onAccessLost();
  }

  async function loadStatus({ silent = false } = {}) {
    if (disposed || !active.value || !expanded.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const ticket = ++statusTicket;
    if (!silent) loading.value = true;
    try {
      const [nextStatus, nextPolicy] = await Promise.all([
        api.get(`${SYSTEM_BACKUPS_BASE}/status`),
        api.get(`${SYSTEM_BACKUPS_BASE}/policy`),
      ]);
      if (!current(scope) || ticket !== statusTicket) return;
      if (!isStatusResponse(nextStatus)) throw new Error('系统备份状态格式不符，未更新显示');
      if (!isPolicyResponse(nextPolicy)) throw new Error('系统备份策略格式不符，未更新显示');
      status.value = nextStatus;
      policy.value = nextPolicy;
      error.value = '';
    } catch (failure) {
      if (!current(scope) || ticket !== statusTicket) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '系统备份状态读取被拒绝：');
        return;
      }
      error.value = `系统备份状态读取失败：${failureText(failure)}`;
      if (!silent) ElMessage.error(error.value);
    } finally {
      if (current(scope) && ticket === statusTicket && !silent) loading.value = false;
    }
  }

  // 有界、非重叠的状态/进度轮询：只在页面活动 + 面板展开 + 当前会话有效时运行；
  // 上一次读取结束后才排下一个定时器，绝不并发叠加，也不是任务调度器或自动写操作。
  function stopPolling() {
    if (pollTimer !== null) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function schedulePoll() {
    stopPolling();
    if (disposed || !active.value || !expanded.value) return;
    pollTimer = setTimeout(() => {
      pollTimer = null;
      if (disposed || !active.value || !expanded.value) return;
      void loadStatus({ silent: true }).finally(() => {
        schedulePoll();
      });
    }, SYSTEM_BACKUP_POLL_INTERVAL_MS);
  }

  function toggle() {
    if (expanded.value) {
      reset();
      return;
    }
    if (disposed || !active.value) return;
    session = getApiSessionGeneration();
    expanded.value = true;
    void loadStatus().finally(() => {
      schedulePoll();
    });
  }

  async function requestManualBackup() {
    if (disposed || !active.value || !expanded.value || manualBusy.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    try {
      await ElMessageBox.confirm(
        '将立即为所有活动项目生成一次系统完整备份与双份原件，期间会短暂保护受管文件删除并占用服务器空间；完成后不会自动清理手动备份。确认开始？',
        '请求立即完整备份',
        { type: 'warning', confirmButtonText: '开始备份', cancelButtonText: '取消' },
      );
    } catch {
      return;
    }
    if (!current(scope)) {
      if (!disposed) ElMessage.warning('确认期间本页已切换或重置，备份请求未发送');
      return;
    }
    const requestId = newBackupRequestId();
    manualRequestId.value = requestId;
    manualRunId.value = '';
    manualStatus.value = '';
    manualUnknown.value = false;
    const ticket = ++manualTicket;
    manualBusy.value = true;
    try {
      const result = await api.post(`${SYSTEM_BACKUPS_BASE}/runs`, { request_id: requestId, confirmed: true });
      if (!current(scope) || ticket !== manualTicket) return;
      if (!isRunResult(result)) throw new Error('备份请求响应格式不符');
      manualRunId.value = result.run_id;
      manualStatus.value = result.status;
      ElMessage.success('已受理完整备份请求');
      void loadStatus();
    } catch (failure) {
      if (!current(scope) || ticket !== manualTicket) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '备份请求被拒绝：');
        return;
      }
      if (isDefiniteRefusal(failure)) {
        error.value = `备份请求未受理：${failureText(failure)}`;
        ElMessage.error(error.value);
        return;
      }
      // 5xx / 传输丢失 / 无法判定的响应：结果未确认，保留请求编号，绝不自动重发。
      manualUnknown.value = true;
      ElMessage.warning('备份请求结果未确认，页面不会自动重试；请点击「查询请求结果」核对');
    } finally {
      if (current(scope) && ticket === manualTicket) manualBusy.value = false;
    }
  }

  async function lookupRequest() {
    if (disposed || !active.value || !expanded.value || !manualRequestId.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const ticket = ++manualTicket;
    manualBusy.value = true;
    try {
      const result = await api.get(`${SYSTEM_BACKUPS_BASE}/runs/by-request/${manualRequestId.value}`);
      if (!current(scope) || ticket !== manualTicket) return;
      if (!isRunResult(result)) throw new Error('请求结果格式不符');
      manualRunId.value = result.run_id;
      manualStatus.value = result.status;
      manualUnknown.value = false;
      ElMessage.success('已按编号查询到备份请求');
      void loadStatus();
    } catch (failure) {
      if (!current(scope) || ticket !== manualTicket) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '请求结果查询被拒绝：');
        return;
      }
      if (failure?.status === 404) {
        manualUnknown.value = true;
        error.value = '未按该请求编号查到记录，结果仍未确认，页面不会自动重发';
        ElMessage.error(error.value);
        return;
      }
      manualUnknown.value = true;
      ElMessage.warning(`查询失败，结果仍未确认：${failureText(failure)}`);
    } finally {
      if (current(scope) && ticket === manualTicket) manualBusy.value = false;
    }
  }

  async function loadSets(nextPage = 1) {
    if (disposed || !active.value || !expanded.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const ticket = ++setsTicket;
    try {
      const result = await api.get(`${SYSTEM_BACKUPS_BASE}/sets?page=${nextPage}&limit=${SYSTEM_BACKUP_PAGE_SIZE}`);
      if (!current(scope) || ticket !== setsTicket) return;
      if (!isSetPage(result)) throw new Error('备份集合格式不符，未更新列表');
      sets.value = result.items;
      setsTotal.value = result.total;
      setsPage.value = result.page;
      if (!selectedSet.value && result.items.length) await openSet(result.items[0].id, scope);
    } catch (failure) {
      if (!current(scope) || ticket !== setsTicket) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '备份集合读取被拒绝：');
        return;
      }
      error.value = `备份集合读取失败：${failureText(failure)}`;
      ElMessage.error(error.value);
    }
  }

  async function openSet(setId, outerScope) {
    const scope = outerScope ?? stamp();
    if (!current(scope)) return;
    // 离开原集合的选择：中止仍在进行的整包下载，避免把旧集合写入原本命名的文件。
    if (selectedSet.value && selectedSet.value.id !== setId) cancelDownloads();
    clearSelection({ keepSet: true });
    const ticket = ++projectsTicket;
    selectionLoading.value = true;
    try {
      const result = await api.get(`${SYSTEM_BACKUPS_BASE}/sets/${setId}`);
      if (!current(scope) || ticket !== projectsTicket) return;
      if (!result || !isSetSummary(result.set) || result.set.id !== setId)
        throw new Error('备份集合详情与所选不一致，未更新');
      selectedSet.value = result.set;
    } catch (failure) {
      if (!current(scope) || ticket !== projectsTicket) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '备份集合详情读取被拒绝：');
        return;
      }
      error.value = `备份集合详情读取失败：${failureText(failure)}`;
      ElMessage.error(error.value);
    } finally {
      if (current(scope) && ticket === projectsTicket) selectionLoading.value = false;
    }
  }

  function isRowTargetReady(setId) {
    return !selectionLoading.value && Boolean(selectedSet.value) && selectedSet.value.id === setId;
  }

  async function loadSetProjects(nextPage = 1, rowId = null) {
    if (!selectedSet.value || disposed || !active.value || selectionLoading.value) return;
    if (rowId !== null && selectedSet.value.id !== rowId) return;
    const scope = stamp();
    if (!current(scope)) return;
    const setId = selectedSet.value.id;
    const ticket = ++projectsTicket;
    try {
      const result = await api.get(
        `${SYSTEM_BACKUPS_BASE}/sets/${setId}/projects?page=${nextPage}&limit=${SYSTEM_BACKUP_PAGE_SIZE}`,
      );
      if (!current(scope) || ticket !== projectsTicket) return;
      if (!isProjectPage(result)) throw new Error('备份项目格式不符，未更新列表');
      projects.value = result.items;
      projectsTotal.value = result.total;
      projectsPage.value = result.page;
      selectedProject.value = null;
      records.value = [];
      invalidateComparison({ clearPair: true });
    } catch (failure) {
      if (!current(scope) || ticket !== projectsTicket) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '备份项目读取被拒绝：');
        return;
      }
      error.value = `备份项目读取失败：${failureText(failure)}`;
      ElMessage.error(error.value);
    }
  }

  function sameProject(left, right) {
    return (
      Boolean(left && right) &&
      left.project_id === right.project_id &&
      left.incarnation === right.incarnation
    );
  }

  function openProject(row) {
    const changed = !sameProject(selectedProject.value, row);
    selectedProject.value = row;
    selectedRecord.value = null;
    records.value = [];
    recordsTotal.value = 0;
    recordsPage.value = 1;
    if (changed) invalidateComparison({ clearPair: true });
    void loadRecords(1);
  }

  function recordsBase() {
    const set = selectedSet.value;
    const project = selectedProject.value;
    if (!set || !project) return null;
    return `${SYSTEM_BACKUPS_BASE}/sets/${set.id}/projects/${project.project_id}/records`;
  }

  async function loadRecords(nextPage = 1) {
    const base = recordsBase();
    if (!base || disposed || !active.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const ticket = ++recordsTicket;
    try {
      const result = await api.get(`${base}?page=${nextPage}&limit=${SYSTEM_BACKUP_PAGE_SIZE}`);
      if (!current(scope) || ticket !== recordsTicket) return;
      if (!isRecordPage(result)) throw new Error('备份记录格式不符，未更新列表');
      records.value = result.items;
      recordsTotal.value = result.total;
      recordsPage.value = result.page;
    } catch (failure) {
      if (!current(scope) || ticket !== recordsTicket) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '备份记录读取被拒绝：');
        return;
      }
      error.value = `备份记录读取失败：${failureText(failure)}`;
      ElMessage.error(error.value);
    }
  }

  async function openRecord(row) {
    const base = recordsBase();
    if (!base || disposed || !active.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    try {
      const result = await api.get(`${base}/${row.id}`);
      if (!current(scope)) return;
      if (!isRecordDetail(result)) throw new Error('记录详情格式不符，未显示');
      if (result.record.id !== row.id || result.set_id !== selectedSet.value.id)
        throw new Error('记录详情与所选不一致，未显示');
      selectedRecord.value = result;
    } catch (failure) {
      if (!current(scope)) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '记录详情读取被拒绝：');
        return;
      }
      error.value = `记录详情读取失败：${failureText(failure)}`;
      ElMessage.error(error.value);
    }
  }

  async function downloadOriginal(row, kind) {
    const base = recordsBase();
    if (!base || disposed || !active.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    try {
      const original = await api.getOriginal(`${base}/${row.id}/originals/${kind}`);
      if (!current(scope)) return;
      const index = (row.artifacts || []).find((artifact) => artifact.kind === kind);
      if (!index || index.sha256 !== original.sha256 || index.byte_count !== original.blob.size)
        throw new Error('原件与当前索引不一致，未下载文件');
      const url = URL.createObjectURL(original.blob);
      try {
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = `system-backup-${row.id}-${kind}.docx`;
        anchor.click();
      } finally {
        URL.revokeObjectURL(url);
      }
    } catch (failure) {
      if (current(scope)) {
        error.value = `原件下载失败：${failureText(failure)}`;
        ElMessage.error(error.value);
      }
    }
  }

  function comparisonBase() {
    const set = selectedSet.value;
    const project = selectedProject.value;
    if (!set || !project) return null;
    return `${SYSTEM_BACKUPS_BASE}/sets/${set.id}/projects/${project.project_id}/comparison`;
  }

  async function compare(formId = '', category = '') {
    const base = comparisonBase();
    if (!base || !beforeId.value || !afterId.value || comparisonLoading.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const ticket = ++comparisonTicket;
    const orderedBefore = beforeId.value;
    const orderedAfter = afterId.value;
    comparisonLoading.value = true;
    try {
      const params = new URLSearchParams({ before_id: orderedBefore, after_id: orderedAfter });
      if (formId) params.set('form_id', String(formId));
      if (category) params.set('category', category);
      const result = await api.get(`${base}?${params}`);
      if (!current(scope) || ticket !== comparisonTicket) return;
      if (!result || !isHex64(result.result_hash)) throw new Error('比较结果格式不符，未显示');
      comparisonVersion += 1;
      comparisonOrder = { before: orderedBefore, after: orderedAfter };
      comparison.value = result;
    } catch (failure) {
      if (!current(scope)) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '备份比较被拒绝：');
        return;
      }
      if (ticket !== comparisonTicket) return;
      error.value = `比较失败：${failureText(failure)}`;
      ElMessage.error(error.value);
    } finally {
      if (current(scope) && ticket === comparisonTicket) comparisonLoading.value = false;
    }
  }

  async function downloadReport() {
    const set = selectedSet.value;
    const project = selectedProject.value;
    if (!set || !project || !comparison.value || disposed || !active.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const displayed = comparison.value;
    const displayedVersion = comparisonVersion;
    const order = comparisonOrder;
    if (!order) return;
    try {
      const params = new URLSearchParams({ before_id: order.before, after_id: order.after });
      params.set('result_hash', displayed.result_hash);
      const report = await api.getOriginal(
        `${SYSTEM_BACKUPS_BASE}/sets/${set.id}/projects/${project.project_id}/comparison/report?${params}`,
      );
      if (!current(scope) || comparisonVersion !== displayedVersion || comparison.value !== displayed) return;
      const url = URL.createObjectURL(report.blob);
      try {
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = 'system-backup-comparison.docx';
        anchor.click();
      } finally {
        URL.revokeObjectURL(url);
      }
    } catch (failure) {
      if (!current(scope) || comparisonVersion !== displayedVersion || comparison.value !== displayed) return;
      error.value = `修订摘要下载失败：${failureText(failure)}`;
      ElMessage.error(error.value);
    }
  }

  // 完整整包下载：仅在支持用户可写流的浏览器里，经真实用户动作取得句柄后调用。
  // 先冻结集 ID 与选择生命周期，每次 await 之后重新校验；句柄/写入流若已过期则中止，绝不写入错误文件。
  async function downloadFullSet(rowId = null) {
    if (!selectedSet.value || disposed || !active.value) return;
    if (selectionLoading.value) return;
    if (rowId !== null && selectedSet.value.id !== rowId) return;
    if (!supportsSystemBackupDownload()) {
      error.value = '当前浏览器不支持分块保存完整备份，请改用受支持的浏览器';
      ElMessage.error(error.value);
      return;
    }
    const scope = stamp();
    if (!current(scope)) return;
    const setId = selectedSet.value.id;
    const controller = new AbortController();
    activeDownloads.add(controller);
    let handle = null;
    let writable = null;
    const isLive = () => !controller.signal.aborted && current(scope) && selectedSet.value?.id === setId;
    try {
      handle = await window.showSaveFilePicker({
        suggestedName: `system-backup-${setId}.zip`,
        types: [{ description: 'ZIP 备份包', accept: { 'application/zip': ['.zip'] } }],
      });
      if (!isLive()) {
        if (handle && typeof handle.remove === 'function') {
          try {
            await handle.remove();
          } catch {
            /* 句柄已失效 */
          }
        }
        return;
      }
      writable = await handle.createWritable();
      if (!isLive()) {
        await abortWritable(writable);
        return;
      }
      const result = await api.downloadSystemBackup(`${SYSTEM_BACKUPS_BASE}/sets/${setId}/download`, writable, {
        maxBytes: SYSTEM_BACKUP_DOWNLOAD_CAP,
        signal: controller.signal,
      });
      if (!isLive()) return;
      ElMessage.success(`完整备份已保存（${result.bytesWritten} 字节）`);
    } catch (failure) {
      if (writable) await abortWritable(writable);
      if (!current(scope)) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '完整备份下载被拒绝：');
        return;
      }
      if (failure?.status === 499) return;
      error.value = `完整备份下载失败：${failureText(failure)}`;
      ElMessage.error(error.value);
    } finally {
      activeDownloads.delete(controller);
    }
  }

  async function abortWritable(writable) {
    try {
      if (writable && typeof writable.abort === 'function') await writable.abort();
    } catch {
      /* sink 可能已关闭或已中止 */
    }
  }

  function openPolicyEditor() {
    if (!policy.value || editorOpen.value) return;
    editorOpen.value = true;
    policyForm.value = policyFormFrom(policy.value.policy);
    policyPreview.value = null;
  }

  function closePolicyEditor() {
    policyTicket += 1;
    editorOpen.value = false;
    policyForm.value = null;
    policyPreview.value = null;
    policySaving.value = false;
  }

  async function previewPolicy() {
    if (!policy.value || !policyForm.value || policySaving.value) return;
    const body = policyRequestBodyFrom(policyForm.value).body;
    if (!body) return;
    const scope = stamp();
    if (!current(scope)) return;
    const ticket = ++policyTicket;
    policySaving.value = true;
    try {
      const result = await api.post(`${SYSTEM_BACKUPS_BASE}/policy/preview`, {
        expected_generation: policy.value.generation,
        policy: body,
      });
      if (!current(scope) || ticket !== policyTicket) return;
      if (!isPolicyPreview(result)) throw new Error('策略预览格式不符');
      policyPreview.value = { ...result, policy_body: body };
    } catch (failure) {
      if (!current(scope) || ticket !== policyTicket) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '策略预览被拒绝：');
        return;
      }
      error.value = `策略预览失败：${failureText(failure)}`;
      ElMessage.error(error.value);
    } finally {
      if (current(scope) && ticket === policyTicket) policySaving.value = false;
    }
  }

  async function savePolicy() {
    if (!policy.value || !policyPreview.value || policySaving.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const preview = policyPreview.value;
    try {
      await ElMessageBox.confirm(
        '保存后运行中的备份任务从下一轮开始按新策略检查和清理；被清理的定时完整备份无法找回。确认保存？',
        '保存完整备份策略',
        { type: 'warning', confirmButtonText: '保存', cancelButtonText: '取消' },
      );
    } catch {
      return;
    }
    if (!current(scope)) {
      if (!disposed) ElMessage.warning('确认期间本页已切换或重置，策略保存请求未发送');
      return;
    }
    policySaving.value = true;
    try {
      const result = await api.put(`${SYSTEM_BACKUPS_BASE}/policy`, {
        expected_generation: policy.value.generation,
        policy: preview.policy_body,
        preview_id: preview.preview_id,
        preview_hash: preview.preview_hash,
        confirmed: true,
      });
      if (!current(scope)) return;
      if (!isPolicyResponse(result)) throw new Error('策略保存响应格式不符');
      policy.value = result;
      closePolicyEditor();
      ElMessage.success('完整备份策略已保存');
    } catch (failure) {
      if (!current(scope)) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '策略保存被拒绝：');
        return;
      }
      error.value = `策略保存结果未确认：${failureText(failure)}`;
      ElMessage.error(error.value);
    } finally {
      policySaving.value = false;
    }
  }

  async function previewCleanup() {
    if (disposed || !active.value || cleanupBusy.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    cleanupBusy.value = true;
    try {
      const result = await api.post(`${SYSTEM_BACKUPS_BASE}/cleanup/preview`, {});
      if (!current(scope)) return;
      if (!isCleanupPreview(result)) throw new Error('清理预览格式不符');
      cleanupPreview.value = result;
    } catch (failure) {
      if (!current(scope)) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '清理预览被拒绝：');
        return;
      }
      error.value = `清理预览失败：${failureText(failure)}`;
      ElMessage.error(error.value);
    } finally {
      if (current(scope)) cleanupBusy.value = false;
    }
  }

  function cleanupOutcomeMessage(outcome) {
    const removedCount = outcome.confirmedIds.length;
    const expectedCount = outcome.expectedIds.length;
    const details = outcome.warningDetails ? `：${outcome.warningDetails}` : '';
    if (outcome.kind === 'complete') return '定时清理已执行';
    if (outcome.kind === 'warnings') {
      return `定时清理已完成，但存在警告（已确认删除 ${removedCount} 组）：${outcome.warningDetails}`;
    }
    if (outcome.kind === 'no-safe-point') return '定时清理未执行：未建立安全保留点，未删除任何集合';
    if (outcome.kind === 'noop') return '定时清理未执行：没有可清理的集合，未删除任何内容';
    if (outcome.kind === 'residual') {
      return `定时清理未完成：仍有 ${outcome.residualBytes} 字节残留（已确认删除 ${removedCount} 组）${details}`;
    }
    return `定时清理未完成：已确认删除 ${removedCount}/${expectedCount} 组${details}`;
  }

  function deleteOutcomeMessage(outcome, targetId) {
    const targetConfirmed = outcome.removedIds.includes(targetId);
    const details = outcome.warningDetails ? `：${outcome.warningDetails}` : '';
    if (outcome.kind === 'complete') return '完整备份集合已删除';
    if (outcome.kind === 'warnings') return `完整备份集合已删除，但存在警告${details}`;
    if (outcome.kind === 'residual') {
      return targetConfirmed
        ? `删除已确认，但仍有 ${outcome.residualBytes} 字节残留${details}`
        : `删除未完成：仍有 ${outcome.residualBytes} 字节残留，未确认目标集合已删除${details}`;
    }
    if (outcome.kind === 'no-safe-point') return '删除未执行：未建立安全保留点，未删除任何集合';
    if (targetConfirmed) return `删除未完成：已确认删除目标集合，但操作未完整完成${details}`;
    return `删除未完成：未确认目标集合已删除${details}`;
  }

  function applyRemovalOutcome(outcome, reloadPage) {
    if (selectedSet.value && outcome.removedIds.includes(selectedSet.value.id)) {
      cancelDownloads();
      clearSelection();
    }
    void loadSets(reloadPage);
  }

  async function confirmCleanup() {
    if (!cleanupPreview.value || cleanupBusy.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    const preview = cleanupPreview.value;
    try {
      await ElMessageBox.confirm('将永久删除清理预览中列出的定时完整备份组，无法找回。确认执行？', '执行定时清理', {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
      });
    } catch {
      return;
    }
    if (!current(scope)) return;
    cleanupBusy.value = true;
    try {
      const result = await api.post(`${SYSTEM_BACKUPS_BASE}/cleanup`, {
        preview_id: preview.preview_id,
        preview_hash: preview.preview_hash,
        confirmed: true,
      });
      if (!current(scope)) return;
      if (!isCleanupResult(result)) throw new Error('清理结果格式不符');
      const outcome = classifyCleanupResult(
        result,
        preview.eligible.map((item) => item.id),
      );
      cleanupPreview.value = null;
      const message = cleanupOutcomeMessage(outcome);
      if (outcome.kind === 'complete') {
        error.value = '';
        ElMessage.success(message);
      } else {
        error.value = message;
        ElMessage.warning(message);
      }
      applyRemovalOutcome(outcome, setsPage.value);
    } catch (failure) {
      if (!current(scope)) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '清理执行被拒绝：');
        return;
      }
      if (isClosedRefusal(failure)) {
        error.value = `清理未执行：${failureText(failure)}`;
        ElMessage.error(error.value);
        return;
      }
      error.value = `清理结果未确认：${failureText(failure)}`;
      ElMessage.error(error.value);
    } finally {
      if (current(scope)) cleanupBusy.value = false;
    }
  }

  async function deleteSet(setId) {
    if (disposed || !active.value || cleanupBusy.value) return;
    const scope = stamp();
    if (!current(scope)) return;
    try {
      const preview = await api.post(`${SYSTEM_BACKUPS_BASE}/sets/${setId}/delete/preview`, {});
      if (!current(scope)) return;
      if (!isCleanupPreview(preview)) throw new Error('删除预览格式不符');
      await ElMessageBox.confirm('将永久删除该完整备份集合及其文件，无法找回。确认删除？', '删除完整备份集合', {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
      });
      if (!current(scope)) return;
      const result = await api.del(`${SYSTEM_BACKUPS_BASE}/sets/${setId}`, {
        data: { preview_id: preview.preview_id, preview_hash: preview.preview_hash, confirmed: true },
        withResponse: true,
      });
      if (!current(scope)) return;
      if (!isCleanupResult(result)) throw new Error('删除结果格式不符');
      const outcome = classifyCleanupResult(result, [setId]);
      const message = deleteOutcomeMessage(outcome, setId);
      if (outcome.kind === 'complete') {
        error.value = '';
        ElMessage.success(message);
      } else {
        error.value = message;
        ElMessage.warning(message);
      }
      applyRemovalOutcome(outcome, 1);
    } catch (failure) {
      if (!current(scope)) return;
      if (isAccessLoss(failure)) {
        loseAccess(failure, '删除集合被拒绝：');
        return;
      }
      if (isClosedRefusal(failure)) {
        error.value = `删除未执行：${failureText(failure)}`;
        ElMessage.error(error.value);
        return;
      }
      error.value = `删除结果未确认：${failureText(failure)}`;
      ElMessage.error(error.value);
    }
  }

  const canCompare = computed(() =>
    Boolean(selectedSet.value && selectedProject.value && beforeId.value && afterId.value),
  );

  watch(active, reset, { flush: 'sync' });
  watch(
    [beforeId, afterId],
    () => {
      invalidateComparison();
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

  return {
    expanded,
    status,
    policy,
    loading,
    error,
    sets,
    setsTotal,
    setsPage,
    selectedSet,
    selectionLoading,
    isRowTargetReady,
    projects,
    projectsTotal,
    projectsPage,
    selectedProject,
    records,
    recordsTotal,
    recordsPage,
    selectedRecord,
    beforeId,
    afterId,
    comparison,
    comparisonLoading,
    canCompare,
    manualRequestId,
    manualRunId,
    manualStatus,
    manualUnknown,
    manualBusy,
    editorOpen,
    policyForm,
    policyPreview,
    policySaving,
    cleanupPreview,
    cleanupBusy,
    toggle,
    loadStatus,
    requestManualBackup,
    lookupRequest,
    loadSets,
    openSet,
    loadSetProjects,
    openProject,
    loadRecords,
    openRecord,
    downloadOriginal,
    compare,
    downloadReport,
    downloadFullSet,
    openPolicyEditor,
    closePolicyEditor,
    previewPolicy,
    savePolicy,
    previewCleanup,
    confirmCleanup,
    deleteSet,
  };
}
