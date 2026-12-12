import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api, getApiSessionGeneration } from './useApi.js';
import { comparisonGroups } from './useDesignBaselineComparison.js';
import { newRequestId } from './useDesignBaselines.js';
import {
  describeApplyFailure,
  describeOutcomeLookupFailure,
  describePreviewRefusal,
  describeRetirement,
  isOwnRestoreReceipt,
  isRestorePreview,
  isRetirementResult,
  retirementFailureText,
} from './quickHistoryLabels.js';
import { failureText, isAccessLoss, isDefiniteRefusal, listenForAuthChange } from './useQuickHistoryControls.js';

// C6 S4c-2a/S4c-2b：单条快速记录的恢复预览、过期提案作废、二次确认与执行恢复。
// 预览响应里的一次性审阅凭据只放进闭包变量 held（不进入响应式状态，不显示，不写入存储），只随二次确认后的恢复请求发送；
// 同一管理员的新预览由服务器取代旧审阅。恢复请求在途或结果未确认时对话框锁定：不能关闭，也不能用新的预览取代。
const MALFORMED_PREVIEW = '恢复预览结果与所选记录或预期格式不符，未显示；请重新预览。';
const MALFORMED_RETIREMENT =
  '作废已返回，但结果格式不正确，未确认作废数量；页面不会自动重试，可再次执行以查看剩余数量。';
const RETIREMENT_CONFIRM =
  '将把本项目中过期超过 2 小时、仍为待审批或已批准且尚未应用的 Agent 共享定义变更提案标记为已拒绝。' +
  '拒绝是终态：之后不能再审批或应用，每条都会记入 Agent 审计；未过期或过期不足 2 小时的提案不受影响；' +
  '每次最多处理 5000 条。确认作废？';
const MISMATCHED_RESULT = '恢复请求已返回，但结果与这次恢复不符或格式不正确。';
const MISMATCHED_LOOKUP =
  '查询到的完成记录与这次恢复不符或格式不正确，恢复结果仍未确认；可以稍后再次查询，或重新加载页面后在恢复回执中核对。';
const notSent = (project) => `项目 #${project} 的过期提案作废请求未发送：确认期间本页已切换或关闭`;
const LEFT = '；结果返回前本页已切换或关闭';
const stillUnknown = (project) =>
  `项目 #${project} 的恢复结果仍未确认；本页已切换或关闭，可回到该项目在恢复回执中查看是否已完成`;
// 可以通过重新预览改变结果的情况；目标缺失、项目缺失、结果过大和不能恢复都不提供。
const REPREVIEW_KINDS = Object.freeze(['proposals', 'retry_later', 'not_pinned', 'malformed']);
const LOCKED_PHASES = Object.freeze(['sending', 'unknown']);

export function useQuickRestoreReview(
  { projectId, active },
  { onAccessLost, onTargetMissing, onRestored, onOutcomeUnknown },
) {
  const visible = ref(false);
  const target = shallowRef(null);
  const result = shallowRef(null);
  const groups = shallowRef([]);
  const refusal = shallowRef(null);
  const loading = ref(false);
  const retiring = ref(false);
  const retirement = shallowRef(null);
  const retirementError = ref('');
  // 恢复阶段：null 为审阅，confirm 为二次确认，sending 为请求在途，unknown 为结果未确认，
  // refused 为明确未执行（或查询确认未提交），done 为已完成（outcome 为回执）。
  const phase = ref(null);
  const outcome = shallowRef(null);
  // 第一次请求繁忙时的说明：审阅与请求编号保留，由管理员决定是否再次确认。
  const notice = ref('');
  const checking = ref(false);
  const checkMessage = ref('');
  // 关闭、新的预览、切换项目、停用页面、会话变化与卸载都会递增 lifetime；在途请求只在发出时的 lifetime 内发布结果。
  let lifetime = 0;
  let session = getApiSessionGeneration();
  // 一次性审阅凭据：预览成功时放入；恢复有了结局（完成、未执行、结果未确认）或任一生命周期结束时丢弃。
  let held = null;
  // 本次审阅的恢复请求：首次确认时固定项目、记录、审阅与请求编号，之后对同一审阅的再次确认原样使用；不含凭据。
  let request = null;

  const locked = computed(() => LOCKED_PHASES.includes(phase.value));
  const canRepreview = computed(() => {
    if (loading.value || retiring.value) return false;
    if (phase.value === 'refused') return outcome.value.repreview;
    if (phase.value !== null) return false;
    return result.value !== null || REPREVIEW_KINDS.includes(refusal.value?.kind);
  });
  const canConfirm = computed(() => phase.value === null && result.value !== null && !loading.value);
  // 作废步骤只在预览被提案上限阻止时出现；作废后仍有可作废的提案才再次提供。
  const canRetire = computed(
    () => refusal.value?.kind === 'proposals' && (retirement.value === null || retirement.value.next === 'again'),
  );

  function discard() {
    // 结果未确认时离开：结果不会丢失（服务器回执与本页无关），用一条提示写明仍未确认。
    if (phase.value === 'unknown') ElMessage.warning(stillUnknown(request.project));
    lifetime += 1;
    held = null;
    request = null;
    phase.value = null;
    outcome.value = null;
    notice.value = '';
    checking.value = false;
    checkMessage.value = '';
    target.value = null;
    result.value = null;
    groups.value = [];
    refusal.value = null;
    retirement.value = null;
    retirementError.value = '';
    loading.value = false;
    retiring.value = false;
    visible.value = false;
  }

  // 同一标签页内的会话变化不会触发事件：请求前后都核对会话代数。
  function syncSession() {
    const latest = getApiSessionGeneration();
    if (latest === session) return;
    session = latest;
    discard();
  }

  function current(scope) {
    syncSession();
    return scope === lifetime;
  }

  function loseAccess(failure, prefix) {
    discard();
    ElMessage.error(prefix + failureText(failure));
    onAccessLost();
  }

  async function requestPreview(row, project, scope) {
    loading.value = true;
    try {
      const value = await api.post(`/api/admin/projects/${project}/quick-history/${row.id}/restore-preview`, {});
      if (!current(scope)) return;
      if (!isRestorePreview(value, { projectId: project, targetId: row.id })) {
        refusal.value = { kind: 'malformed', message: MALFORMED_PREVIEW };
        return;
      }
      // 展示只取有效期；审阅编号与凭据只进入闭包，供二次确认后的恢复请求使用。
      const { review, ...plan } = value;
      held = { review_id: review.id, token: review.token };
      result.value = { ...plan, expiresAt: review.expires_at };
      groups.value = comparisonGroups(plan.comparison);
    } catch (failure) {
      if (!current(scope)) return;
      const described = describePreviewRefusal(failure);
      if (described.kind === 'access') {
        loseAccess(failure, '恢复预览被拒绝：');
        return;
      }
      refusal.value = described;
      if (described.kind === 'target_missing') onTargetMissing();
    } finally {
      if (current(scope)) loading.value = false;
    }
  }

  // 打开对话框并读取预览；新的预览（含「重新预览」）先作废在途请求和上一次的结果，迟到结果静默丢弃。
  // 恢复请求在途或结果未确认时不受理，在途的恢复不会被新的预览取代。
  function preview(row) {
    syncSession();
    if (!active.value || locked.value) return Promise.resolve();
    discard();
    target.value = row;
    visible.value = true;
    return requestPreview(row, projectId.value, lifetime);
  }

  const repreview = () => preview(target.value);
  const close = () => {
    if (!locked.value) visible.value = false;
  };
  const startConfirm = () => {
    if (canConfirm.value) phase.value = 'confirm';
  };
  const cancelConfirm = () => {
    if (phase.value === 'confirm') phase.value = null;
  };

  // 恢复已提交（执行返回或查询到的回执与本次一致）：恢复改变了项目设计与项目信息，先清空全部读取缓存；
  // 本页仍在时显示结果并通知宿主刷新，已离开时用一条提示写明，不静默丢失。
  function committed(receipt, sent, scope) {
    api.clearAllCache();
    if (!current(scope)) {
      ElMessage.success(`项目 #${sent.project} 的恢复已完成${LEFT}，可在恢复回执中查看`);
      return;
    }
    held = null;
    request = null;
    result.value = null;
    groups.value = [];
    notice.value = '';
    checkMessage.value = '';
    outcome.value = receipt;
    phase.value = 'done';
    onRestored();
  }

  // 明确未执行或查询确认未提交：审阅作废（凭据与请求编号一起丢弃），只能按 repreview 重新预览或关闭。
  function refuse({ message, repreview: again }) {
    held = null;
    request = null;
    result.value = null;
    groups.value = [];
    notice.value = '';
    outcome.value = { message, repreview: again };
    phase.value = 'refused';
  }

  // 结果未确认：不再发送恢复请求（凭据随即丢弃）；自动查询一次结果，并通知宿主重新读取恢复回执（都只读）。
  function unconfirmed(message, sent, scope) {
    if (!current(scope)) {
      ElMessage.warning(`项目 #${sent.project} 的恢复结果未确认${LEFT}，可回到该项目在恢复回执中查看是否已完成`);
      return;
    }
    held = null;
    result.value = null;
    groups.value = [];
    outcome.value = { message, repreview: false };
    phase.value = 'unknown';
    onOutcomeUnknown();
    void checkOutcome();
  }

  function settleFailure(failure, sent, scope) {
    const described = describeApplyFailure(failure, { attempt: sent.attempt });
    if (described.kind === 'unknown') {
      unconfirmed(described.message, sent, scope);
      return;
    }
    if (!current(scope)) {
      ElMessage.warning(`项目 #${sent.project} 的恢复未执行（${failureText(failure)}）${LEFT}`);
      return;
    }
    if (described.kind === 'access') loseAccess(failure, '恢复未执行：');
    else if (described.kind === 'busy') {
      phase.value = null;
      notice.value = described.message;
    } else refuse(described);
  }

  // 二次确认后发送恢复请求：首次确认时生成请求编号；第一次请求繁忙后的再次确认原样发送同一路径与请求体
  // （服务器按请求编号重放，不会重复恢复）。页面从不自动发送或重发。只有请求本身的失败参与结果分类：
  // 结果处理（含通知宿主刷新）中的异常交回调用方，不能被读成连接中断。
  async function apply() {
    syncSession();
    if (phase.value !== 'confirm' || !held) return;
    if (!request)
      request = {
        project: result.value.project_id,
        targetId: result.value.target.id,
        reviewId: held.review_id,
        requestId: newRequestId(),
        attempt: 0,
      };
    request = { ...request, attempt: request.attempt + 1 };
    const sent = request;
    const scope = lifetime;
    phase.value = 'sending';
    notice.value = '';
    let value;
    try {
      value = await api.post(`/api/admin/projects/${sent.project}/quick-history/${sent.targetId}/restore`, {
        ...held,
        request_id: sent.requestId,
      });
    } catch (failure) {
      settleFailure(failure, sent, scope);
      return;
    }
    if (isOwnRestoreReceipt(value, sent)) committed(value, sent, scope);
    else unconfirmed(MISMATCHED_RESULT, sent, scope);
  }

  function settleLookupFailure(failure) {
    const described = describeOutcomeLookupFailure(failure);
    if (described.kind === 'access') loseAccess(failure, '恢复结果查询被拒绝：');
    else if (described.kind === 'not_committed') refuse({ message: described.message, repreview: true });
    else checkMessage.value = described.message;
  }

  // 查询这次恢复的结果（只读，从不发送恢复请求）：回执一致即已完成；服务器写明没有完成记录即未提交；其余仍未确认。
  // 与执行相同，只有查询本身的失败参与分类。
  async function checkOutcome() {
    syncSession();
    if (phase.value !== 'unknown' || checking.value) return;
    const sent = request;
    const scope = lifetime;
    checking.value = true;
    checkMessage.value = '';
    let value;
    try {
      value = await api.get(`/api/admin/projects/${sent.project}/quick-history/restores/${sent.requestId}`);
    } catch (failure) {
      if (current(scope)) settleLookupFailure(failure);
      return;
    } finally {
      if (current(scope)) checking.value = false;
    }
    if (isOwnRestoreReceipt(value, sent)) committed(value, sent, scope);
    else if (current(scope)) checkMessage.value = MISMATCHED_LOOKUP;
  }

  // 作废返回前本页已关闭、切换或卸载：不发布结果，用一条提示写明这次写入的结局，不静默丢失。outcome 为 null 表示结果未确认。
  function reportLateRetirement(project, outcome) {
    const lead = `项目 #${project} 的过期提案作废`;
    const left = '；结果返回前本页已切换或关闭';
    if (outcome === null) ElMessage.warning(`${lead}结果未确认${left}，可回到该项目再次执行以查看剩余数量`);
    else ElMessage.warning(lead + outcome + left);
  }

  async function postRetirement(project, scope) {
    // 上一次的数量与说明都在本次开始时清除，失败或格式不符时不会被读成这一次的结果。
    retirement.value = null;
    retirementError.value = '';
    try {
      const value = await api.post(`/api/admin/projects/${project}/quick-history/proposal-retirement`, {});
      if (!current(scope)) {
        reportLateRetirement(project, isRetirementResult(value) ? `已完成（本次作废 ${value.retired} 条）` : null);
        return;
      }
      if (isRetirementResult(value)) retirement.value = describeRetirement(value);
      else retirementError.value = MALFORMED_RETIREMENT;
    } catch (failure) {
      if (!current(scope)) {
        reportLateRetirement(project, isDefiniteRefusal(failure) ? '请求被拒绝，未作废提案' : null);
        return;
      }
      if (isAccessLoss(failure)) loseAccess(failure, '过期提案作废被拒绝：');
      else retirementError.value = retirementFailureText(failure);
    }
  }

  // 作废只在管理员确认后发送一次；确认期间本页已切换或关闭时不发送。结果未确认时由管理员再次执行查看剩余数量。
  async function retire() {
    syncSession();
    if (retiring.value || !canRetire.value) return;
    const scope = lifetime;
    const project = projectId.value;
    retiring.value = true;
    try {
      await ElMessageBox.confirm(RETIREMENT_CONFIRM, '作废过期提案', {
        type: 'warning',
        confirmButtonText: '作废过期提案',
        cancelButtonText: '暂不作废',
      });
    } catch {
      if (current(scope)) retiring.value = false;
      return;
    }
    if (!current(scope)) {
      ElMessage.warning(notSent(project));
      return;
    }
    await postRetirement(project, scope);
    if (current(scope)) retiring.value = false;
  }

  // 对话框的任何关闭方式（关闭按钮、右上角、Esc）都作废在途请求并清空内容；恢复锁定期间 close 不受理。
  watch(
    visible,
    (open) => {
      if (!open) discard();
    },
    { flush: 'sync' },
  );
  watch([projectId, active], discard, { flush: 'sync' });
  const stopListening = listenForAuthChange(() => {
    discard();
    session = getApiSessionGeneration();
  });
  onScopeDispose(() => {
    discard();
    stopListening();
  });

  return {
    visible,
    target,
    result,
    groups,
    refusal,
    loading,
    retiring,
    retirement,
    retirementError,
    phase,
    outcome,
    notice,
    checking,
    checkMessage,
    locked,
    canRepreview,
    canConfirm,
    canRetire,
    preview,
    repreview,
    retire,
    close,
    startConfirm,
    cancelConfirm,
    apply,
    checkOutcome,
  };
}
