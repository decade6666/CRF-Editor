// C8 整套系统回档（全局管理员）前端组合函数：能力、来源、预览、一次确认、结果查询。
// 确认请求只发送一次；没有收到明确答复就是“结果未确认”，只能查询，绝不自动重发。
// 离开页面、收起面板或会话变化会使在途响应失效，但不会把已发送的确认变回“未发送”。
import { computed, onScopeDispose, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { copyTextToClipboard } from './clipboardCopy.js';
import { decodeJwtPayload } from './useSessionTimer.js';
import { api, getApiSessionGeneration } from './useApi.js';
import { SYSTEM_BACKUPS_BASE, isAccessLoss, newBackupRequestId } from './useSystemBackups.js';

export const SYSTEM_RECOVERY_BASE = '/api/admin/system-recovery';
export const RECOVERY_SET_LIMIT = 100;

export const RECOVERY_REASON_TEXT = Object.freeze({
  restart_required: '上次回档没有正常结束，请先重启应用；重启前定时备份和自动快照可能不会运行。',
  retained_limit: '较早的回档前保护还没有删除完，暂时不能回档。请重启应用后再试；如仍出现，请联系系统管理员。',
  busy: '正在进行完整备份或另一次回档，请稍后刷新。',
  config_changed: '存储路径或内置管理员配置已改动，请先重启应用再回档。',
  not_production: '只有生产模式运行的服务可以回档。',
  unsupported_platform: '当前操作系统不支持回档，仅支持 Linux。',
  unsupported_filesystem: '当前磁盘文件系统不支持回档。',
  unsafe_path:
    '数据或备份目录不符合回档要求，其他功能不受影响。每一级目录都必须属于 root 或运行服务的账户，其他用户不能写入，也不能是符号链接。',
  path_overlap: '数据库、上传、历史和备份目录互相重叠，不能回档，其他功能不受影响。',
  initialize_failed: '回档功能没有启用成功，其他功能不受影响。请检查备份目录的权限和可用空间，然后重启应用。',
  version_unknown:
    '无法确认当前应用版本（安装目录缺少 frontend/package.json 或内容不正确），暂时不能回档。请补齐该文件后重新做一次完整备份。',
  unavailable: '回档功能当前不可用，请联系系统管理员。',
});

export const RECOVERY_PHASE_LABELS = Object.freeze({
  accepted: '已受理，尚未完成',
  admission_closed: '处理中，尚未完成',
  quiescent: '处理中，尚未完成',
  protection_verified: '处理中，尚未完成',
  staged_verified: '处理中，尚未完成',
  auth_fenced: '处理中，尚未完成',
  switching: '处理中，尚未完成',
  verifying: '处理中，尚未完成',
  rolling_back: '正在退回回档前的状态',
  completed: '回档已完成',
  aborted_before_switch: '未回档：切换前已中止，数据没有变化',
  rolled_back: '未回档：已退回回档前的数据，所有人需要重新登录',
  blocked: '已停止：需要系统管理员在服务器上处理',
});

const HEX32 = /^[0-9a-f]{32}$/;
const HEX64 = /^[0-9a-f]{64}$/;
const isObject = (value) => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const isText = (value) => typeof value === 'string' && value.length > 0;
const isCount = (value) => Number.isSafeInteger(value) && value >= 0;
const hex = (pattern, value) => typeof value === 'string' && pattern.test(value);
const currentToken = () => (typeof localStorage === 'undefined' ? null : localStorage.getItem('crf_token'));

export function recoveryReasonText(reason) {
  return RECOVERY_REASON_TEXT[reason] || RECOVERY_REASON_TEXT.unavailable;
}

// 能识别一次登录的令牌声明：用户、认证版本和（如有）恢复代际；读不出来返回 null。
export function tokenIdentity(token) {
  if (!isText(token)) return null;
  const payload = decodeJwtPayload(token);
  if (!isObject(payload)) return null;
  const { sub, username, ver, recovery_generation: generation } = payload;
  if (!isText(sub) || !isText(username) || !isCount(ver)) return null;
  if (generation !== undefined && !isText(generation)) return null;
  return JSON.stringify([sub, username, ver, generation ?? null]);
}

export function isCapability(value) {
  return (
    isObject(value) &&
    typeof value.available === 'boolean' &&
    (value.available ? value.reason === null : isText(value.reason)) &&
    (value.retained_pairs === null || isCount(value.retained_pairs)) &&
    isCount(value.retained_pairs_limit)
  );
}

export function isRecoveryRequest(value) {
  return (
    isObject(value) &&
    hex(HEX32, value.request_id) &&
    hex(HEX32, value.target_id) &&
    ['full_set', 'protection'].includes(value.target_kind) &&
    Object.hasOwn(RECOVERY_PHASE_LABELS, value.phase) &&
    isText(value.actor_username) &&
    isText(value.created_at) &&
    (value.protection_removed === undefined || typeof value.protection_removed === 'boolean')
  );
}

export function isRecoveryPreview(value, target) {
  const impact = value?.impact;
  return (
    isObject(value) &&
    hex(HEX32, value.review_id) &&
    isText(value.token) &&
    Number.isFinite(Date.parse(value.expires_at)) &&
    isCount(value.expires_in_seconds) &&
    value.target_kind === target.kind &&
    value.target_id === target.id &&
    value.expected_manifest_sha256 === target.manifest &&
    hex(HEX64, value.compatibility_digest) &&
    hex(HEX64, value.contract_digest) &&
    isText(value.login_username) &&
    isObject(impact) &&
    ['project_count', 'database_bytes', 'free_bytes', 'required_bytes', 'retained_pairs', 'retained_pairs_limit'].every(
      (key) => isCount(impact[key]),
    ) &&
    ['quick_history_paused', 'quick_restore_paused', 'recycle_cleanup_enabled'].every(
      (key) => typeof impact[key] === 'boolean',
    ) &&
    Object.hasOwn(impact, 'replaced_protection') &&
    (impact.replaced_protection === null
      ? impact.retained_pairs < impact.retained_pairs_limit
      : isObject(impact.replaced_protection) &&
        isText(impact.replaced_protection.created_at) &&
        Number.isFinite(Date.parse(impact.replaced_protection.created_at)))
  );
}

// 只有带约定代码的拒绝才说明“没有受理”；其余一律按结果未确认处理。
export function isRecoveryRefusal(failure) {
  if (!isText(failure?.code) || !failure.code.startsWith('SYSTEM_RECOVERY_')) return false;
  return (failure.status >= 400 && failure.status < 500) || failure.status === 507;
}

const NOT_FOUND = 'SYSTEM_RECOVERY_NOT_FOUND';
const previewTargetKey = (review) => `${review.target_kind}:${review.target_id}`;

const text = (failure) => failure?.message || '请求失败';
const setTarget = (item) => ({ kind: 'full_set', id: item.id, manifest: item.manifest_sha256, time: item.captured_at });
const protectionTarget = (item) => ({
  kind: 'protection',
  id: item.id,
  manifest: item.manifest_sha256,
  time: item.created_at,
});

export function useSystemRecovery(active, onAccessLost = () => {}) {
  const expanded = ref(false);
  const loading = ref(false);
  const error = ref('');
  const capability = ref(null);
  const targets = ref([]);
  const setsTotal = ref(0);
  const requests = ref([]);
  const targetKey = ref('');
  const username = ref('');
  const password = ref('');
  const preview = ref(null);
  const previewBusy = ref(false);
  const acknowledged = ref(false);
  const confirmBusy = ref(false);
  // 只在拒绝后查询不明时附带原因和目标标识，不保留预览或确认令牌。
  const outcome = ref(null);

  let disposed = false;
  let lifetime = 0;
  let previewTicket = 0;
  let session = getApiSessionGeneration();
  // 同一登录身份续期只更新 api 世代；会话纪元只在真正换会话时递增。
  let epoch = 0;
  let identity = tokenIdentity(currentToken());
  let expiryTimer = null;

  const target = computed(() => targets.value.find((item) => `${item.kind}:${item.id}` === targetKey.value) || null);
  const outcomeText = computed(() => {
    if (!outcome.value) return '';
    if (outcome.value.state === 'sending') return '正在提交，请勿重复操作';
    if (outcome.value.state === 'unknown') return '结果未确认，请勿重复提交；请稍后重新登录并查询结果';
    return RECOVERY_PHASE_LABELS[outcome.value.state];
  });
  // 结果未确认时不能再发起另一次回档。
  const pending = computed(() => ['sending', 'unknown'].includes(outcome.value?.state));
  const locked = computed(() => confirmBusy.value || pending.value);
  const canPreview = computed(
    () =>
      Boolean(capability.value?.available && target.value && username.value.trim() && password.value) && !locked.value,
  );

  function sync(storageEvent) {
    const latest = getApiSessionGeneration();
    if (latest !== session || storageEvent) {
      const next = tokenIdentity(currentToken());
      // 存储事件可能排队：即使当前值已换回原身份，中途退出或换人仍须重置。
      const renewed =
        identity !== null && next === identity && (!storageEvent || tokenIdentity(storageEvent.newValue) === identity);
      session = latest;
      identity = next;
      if (!renewed) {
        epoch += 1;
        reset();
        outcome.value = null;
      }
    }
    return epoch;
  }
  const stamp = () => ({ session: sync(), lifetime });
  const current = (scope) =>
    !disposed && active.value && expanded.value && scope.session === sync() && scope.lifetime === lifetime;

  function clearPreview() {
    previewTicket += 1;
    clearTimeout(expiryTimer);
    preview.value = null;
    previewBusy.value = false;
    acknowledged.value = false;
  }

  // 丢弃预览并通知服务器取消该次审阅；失败忽略，审阅最多保留 10 分钟。
  function cancelReview(reviewId) {
    if (hex(HEX32, reviewId)) void api.del(`${SYSTEM_RECOVERY_BASE}/reviews/${reviewId}`).catch(() => {});
  }

  function dropPreview() {
    const reviewId = preview.value?.review_id;
    clearPreview();
    cancelReview(reviewId);
  }

  function reset() {
    lifetime += 1;
    clearPreview();
    expanded.value = false;
    loading.value = false;
    error.value = '';
    capability.value = null;
    targets.value = [];
    setsTotal.value = 0;
    requests.value = [];
    targetKey.value = '';
    username.value = '';
    password.value = '';
    confirmBusy.value = false;
    if (outcome.value?.state === 'sending') outcome.value = { ...outcome.value, state: 'unknown' };
  }

  function fail(failure, prefix) {
    if (isAccessLoss(failure)) {
      reset();
      onAccessLost();
      return;
    }
    error.value = `${prefix}：${text(failure)}`;
  }

  async function load(recheck = false) {
    const scope = stamp();
    if (!current(scope) || loading.value) return;
    loading.value = true;
    error.value = '';
    const retry = outcome.value;
    try {
      const [nextCapability, nextRequests] = await Promise.all([
        api.get(`${SYSTEM_RECOVERY_BASE}/capability`),
        api.get(`${SYSTEM_RECOVERY_BASE}/requests`),
      ]);
      if (!current(scope)) return;
      if (!isCapability(nextCapability) || !nextRequests?.items?.every?.(isRecoveryRequest)) {
        throw new Error('服务器返回的回档状态格式不符');
      }
      capability.value = nextCapability;
      requests.value = nextRequests.items;
      const known = nextRequests.items.find((item) => item.request_id === outcome.value?.requestId);
      if (known) outcome.value = { requestId: known.request_id, state: known.phase };
      else if (recheck && retry?.refusal && retry === outcome.value) {
        await settleRefusal(scope, retry.requestId, retry.refusal);
        if (!current(scope)) return;
      }
      if (!nextCapability.available) {
        targets.value = [];
        const hadPreview = Boolean(preview.value);
        dropPreview();
        if (hadPreview) error.value = `回档功能当前不可用，预览已取消：${recoveryReasonText(nextCapability.reason)}`;
        return;
      }
      const [sets, protections] = await Promise.all([
        api.get(`${SYSTEM_BACKUPS_BASE}/sets?page=1&limit=${RECOVERY_SET_LIMIT}`),
        api.get(`${SYSTEM_RECOVERY_BASE}/protections`),
      ]);
      if (!current(scope)) return;
      targets.value = [
        ...sets.items.filter((item) => item.usable).map(setTarget),
        ...protections.items.map(protectionTarget),
      ].filter((item) => hex(HEX32, item.id) && hex(HEX64, item.manifest));
      setsTotal.value = sets.total;
      const openReview = preview.value;
      if (openReview && !targets.value.some((item) => `${item.kind}:${item.id}` === previewTargetKey(openReview))) {
        dropPreview();
        error.value = '所选备份已不在可用列表中，预览已取消，请重新选择。';
      }
    } catch (failure) {
      if (current(scope)) fail(failure, '回档状态读取失败');
    } finally {
      if (current(scope)) loading.value = false;
    }
  }

  async function requestPreview() {
    const scope = stamp();
    if (!current(scope) || !canPreview.value || previewBusy.value) return;
    dropPreview();
    const ticket = previewTicket;
    const chosen = target.value;
    const body = {
      target_kind: chosen.kind,
      target_id: chosen.id,
      expected_manifest_sha256: chosen.manifest,
      admin_username: username.value.trim(),
      admin_password: password.value,
    };
    // 密码只用于这一次请求，不留在页面上。
    password.value = '';
    previewBusy.value = true;
    error.value = '';
    const owns = () => current(scope) && ticket === previewTicket;
    try {
      const result = await api.post(`${SYSTEM_RECOVERY_BASE}/preview`, body);
      if (!owns()) {
        if (sync() === scope.session) cancelReview(result?.review_id);
        return;
      }
      if (!isRecoveryPreview(result, chosen)) throw new Error('服务器返回的预览格式不符，未显示');
      preview.value = result;
      // 只用服务器给出的剩余秒数和本地计时，不受电脑时钟快慢影响。
      expiryTimer = setTimeout(() => {
        clearPreview();
        error.value = '预览已过期，请重新预览';
      }, result.expires_in_seconds * 1000);
    } catch (failure) {
      if (owns()) fail(failure, '预览失败');
    } finally {
      if (owns()) previewBusy.value = false;
    }
  }

  function cancelPreview() {
    sync();
    dropPreview();
  }

  // 确认后只接受属于本次请求、且目标与已确认预览一致的结果；否则按未确认处理。
  function confirmAnswer(review, requestId, result) {
    const own = (value) =>
      isRecoveryRequest(value) &&
      value.request_id === requestId &&
      value.target_kind === review.target_kind &&
      value.target_id === review.target_id;
    return own(result) ? result.phase : 'unknown';
  }

  // 刷新可能已经查到结果，迟到的确认或查询不得覆盖它。
  function settle(scope, requestId, state, refusal) {
    if (sync() !== scope.session || outcome.value?.requestId !== requestId || !pending.value) return;
    if (state === null) {
      outcome.value = null;
      if (current(scope)) error.value = `回档没有开始：${refusal.reason}`;
      return;
    }
    outcome.value = { requestId, state, refusal: state === 'unknown' ? refusal : undefined };
  }

  // 带约定代码的拒绝也可能是浏览器重复提交后、先前一份已被受理的答复：先只读查询一次。
  async function settleRefusal(scope, requestId, refusal) {
    let phase;
    try {
      const answer = await api.get(`${SYSTEM_RECOVERY_BASE}/requests/${requestId}`);
      phase = confirmAnswer(refusal, requestId, answer);
    } catch (failure) {
      phase = failure?.status === 404 && failure?.code === NOT_FOUND ? null : 'unknown';
    }
    settle(scope, requestId, phase, refusal);
  }

  async function confirmRestore() {
    const scope = stamp();
    const review = preview.value;
    if (!current(scope) || !review || !acknowledged.value || locked.value) return;
    if (!target.value) {
      dropPreview();
      error.value = '所选备份已不在可用列表中，预览已取消，请重新选择。';
      return;
    }
    confirmBusy.value = true;
    const owns = () => current(scope) && preview.value === review;
    const removed = review.impact.replaced_protection;
    const removal = removed ? `并会自动删除 ${removed.created_at}（UTC）的回档前保护。` : '';
    try {
      await ElMessageBox.confirm(
        `整个系统将回到 ${target.value.time} 的备份状态，所有人都会退出登录。${removal}确定开始回档吗？`,
        '再次确认系统回档',
        { type: 'warning', confirmButtonText: '开始回档', cancelButtonText: '取消', autofocus: false },
      );
    } catch {
      if (current(scope)) confirmBusy.value = false;
      return;
    }
    if (!owns()) {
      if (current(scope)) confirmBusy.value = false;
      return;
    }
    const requestId = newBackupRequestId();
    const names = ['review_id', 'token', 'target_kind', 'target_id', 'expected_manifest_sha256'];
    const body = { request_id: requestId, confirmed: true };
    for (const name of [...names, 'compatibility_digest', 'contract_digest']) body[name] = review[name];
    outcome.value = { requestId, state: 'sending' };
    clearPreview();
    try {
      const result = await api.post(`${SYSTEM_RECOVERY_BASE}/confirm`, body);
      settle(scope, requestId, confirmAnswer(review, requestId, result));
    } catch (failure) {
      if (current(scope) && isAccessLoss(failure)) fail(failure, '回档结果未确认');
      if (isRecoveryRefusal(failure) && sync() === scope.session && pending.value) {
        const { target_kind, target_id } = review;
        await settleRefusal(scope, requestId, { target_kind, target_id, reason: text(failure) });
      } else settle(scope, requestId, 'unknown');
    }
    if (current(scope)) confirmBusy.value = false;
  }

  // 离开页面、收起面板或卸载：同一会话下丢弃预览时通知服务器取消一次；换会话时 reset 已清空且不发送。
  function leave() {
    sync();
    if (preview.value) dropPreview();
    reset();
  }

  function toggle() {
    sync();
    if (expanded.value) {
      leave();
      return;
    }
    expanded.value = true;
    void load();
  }

  const onAuthChange = (event) => {
    if (event.type !== 'storage') sync();
    else if (event.key === null || event.key === 'crf_token') sync(event);
  };
  window.addEventListener('crf:auth-expired', onAuthChange);
  window.addEventListener('storage', onAuthChange);
  // 换了来源，旧预览不再适用；同步执行，避免同一轮渲染内 A→B→A 漏掉一次变化。
  watch(targetKey, () => void cancelPreview(), { flush: 'sync' });
  watch(
    active,
    (value) => {
      if (!value) leave();
    },
    { flush: 'sync' },
  );
  onScopeDispose(() => {
    leave();
    disposed = true;
    window.removeEventListener('crf:auth-expired', onAuthChange);
    window.removeEventListener('storage', onAuthChange);
  });

  async function copyRequestId() {
    if (await copyTextToClipboard(outcome.value.requestId)) ElMessage.success('已复制请求编号');
    else ElMessage.error('复制失败，请手动选择编号');
  }

  return {
    expanded,
    loading,
    error,
    capability,
    targets,
    setsTotal,
    requests,
    targetKey,
    username,
    password,
    preview,
    previewBusy,
    acknowledged,
    confirmBusy,
    outcome,
    outcomeText,
    locked,
    canPreview,
    toggle,
    load,
    requestPreview,
    cancelPreview,
    confirmRestore,
    copyRequestId,
  };
}
