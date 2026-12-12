// 快速历史安全预算（H2）的纯展示/校验规则：闭集响应、严格请求体、失败分类与准入说明。
// 代码集与服务器封闭 DTO（schemas/design_quick_history.py）一致；未知代码保留原文，空值从不当作成功。
import { codeLabel, formatQuotaBytes } from './quickHistoryLabels.js';

const DIGEST_BYTES_PATTERN = /^[1-9][0-9]*$/;
const SAFETY_LIMIT_MAX = Number.MAX_SAFE_INTEGER;
const SAFETY_TEXT_MAX = '9,007,199,254,740,991';

export const CAPTURE_ADMISSION_LABELS = Object.freeze({
  advisory_ready: '预算已配置，实际准入仍按本次快照判断',
  unconfigured: '尚未配置安全预算，自动快照与自动清理暂停',
  scheduled_limit: '定时快照预算已用尽',
  protection_reserve: '需要为保护预算保留空间，本次不采集',
  storage_floor: '磁盘可用空间低于安全底线',
  storage_unavailable: '无法读取磁盘可用空间',
  accounting_unavailable: '用量核算不可用',
  observed_scheduled_limit: '最近检查因定时快照预算暂停',
  observed_protection_reserve: '最近检查因保护预算保留空间暂停',
});

export const RESTORE_ADMISSION_LABELS = Object.freeze({
  advisory_ready: '预算已配置；恢复时按实际保护大小判断',
  unconfigured: '尚未配置安全预算，不能执行新的恢复',
  protection_limit: '保护快照预算已用尽，不能执行新的恢复',
  storage_floor: '磁盘可用空间低于安全底线',
  storage_unavailable: '无法读取磁盘可用空间',
  accounting_unavailable: '用量核算不可用',
});

export const ACCOUNTING_STATE_LABELS = Object.freeze({ valid: '核算有效', unavailable: '核算不可用' });

const isByteOrNull = (value) => value === null || (Number.isSafeInteger(value) && value >= 0);
const isLimitOrNull = (value) => value === null || (Number.isSafeInteger(value) && value >= 1);

// Capture labels a configured view may carry, grouped by the requirement each makes on the
// returned current/observed fields. Keep this DERIVED from returned facts only.
const CONFIGURED_CAPTURE_CODES = Object.freeze({
  advisory_ready: [],
  scheduled_limit: ['scheduled'],
  protection_reserve: ['reserve', 'scheduled_below'],
  storage_floor: ['storage'],
  storage_unavailable: ['storage'],
  observed_scheduled_limit: ['observed_scheduled', 'scheduled_below'],
  observed_protection_reserve: ['observed_reserve', 'scheduled_below'],
});
const CONFIGURED_RESTORE_CODES = Object.freeze({
  advisory_ready: [],
  protection_limit: ['protection'],
  storage_floor: ['storage'],
  storage_unavailable: ['storage'],
});
const RESTORE_BY_CURRENT_STORAGE = new Set(['storage_floor', 'storage_unavailable']);

// Coherence of a returned, configured pair: one sampled view answers both admissions. The
// storage_* restore labels are only reachable when capture is not itself a current quota label.
const STORAGE_RESTORE = new Set(['storage_floor', 'storage_unavailable']);
function coherentPair(capture, restore) {
  if (capture === 'protection_reserve') return restore === 'advisory_ready';
  if (capture === 'scheduled_limit')
    return restore === 'advisory_ready' || restore === 'protection_limit' || STORAGE_RESTORE.has(restore);
  if (capture === 'storage_floor') return restore === 'storage_floor' || restore === 'protection_limit';
  if (capture === 'storage_unavailable') return restore === 'storage_unavailable' || restore === 'protection_limit';
  // advisory_ready / observed labels.
  return restore === 'advisory_ready' || restore === 'protection_limit';
}

// The capture/restore implication each code makes on a configured view, checked only from returned
// fields (no disk/payload thresholds). A stale observed_* count is legitimate and never requires the
// CURRENT unused reserve to be positive.
function configuredAdmissionsHold(value, scheduledFull, protectionFull, reservePositive, pauses) {
  const capture = value.capture_admission;
  const restore = value.restore_admission;
  const scheduledObserved = pauses.scheduled_limit_count > 0;
  const reserveObserved = pauses.protection_reserve_count > 0;
  const requirements = CONFIGURED_CAPTURE_CODES[capture];
  if (!requirements) return false;
  for (const need of requirements) {
    if (need === 'scheduled' && !scheduledFull) return false;
    if (need === 'scheduled_below' && scheduledFull) return false;
    if (need === 'reserve' && !reservePositive) return false;
    if (need === 'observed_scheduled' && !scheduledObserved) return false;
    if (need === 'observed_reserve' && (scheduledObserved || !reserveObserved)) return false;
  }
  const restoreNeeds = CONFIGURED_RESTORE_CODES[restore];
  if (restoreNeeds === undefined) return false;
  for (const need of restoreNeeds) {
    if (need === 'protection' && !protectionFull) return false;
  }
  if (!RESTORE_BY_CURRENT_STORAGE.has(restore) && restore !== 'protection_limit' && protectionFull) return false;
  // Current-quota codes are mutually exclusive labels, not just implications.
  if (capture === 'advisory_ready' && (scheduledObserved || reserveObserved)) return false;
  if (capture === 'observed_scheduled_limit' && !scheduledObserved) return false;
  if (capture === 'observed_protection_reserve' && (scheduledObserved || !reserveObserved)) return false;
  return coherentPair(capture, restore);
}

// 服务器封闭视图：核算不可用时预算与用量全为 NULL；两个准入必须是有标签的已知代码。
export function isSafetyView(value) {
  if (!value || typeof value !== 'object') return false;
  if (!Object.prototype.hasOwnProperty.call(ACCOUNTING_STATE_LABELS, value.accounting_state)) return false;
  const numbers = [
    'scheduled_limit_bytes',
    'protection_limit_bytes',
    'scheduled_stored_bytes',
    'protection_stored_bytes',
    'scheduled_headroom_bytes',
    'protection_headroom_bytes',
  ];
  if (!numbers.every((name) => isByteOrNull(value[name]))) return false;
  if (!isByteOrNull(value.scheduled_snapshot_count) || !isByteOrNull(value.protection_snapshot_count)) return false;
  if (typeof value.configured !== 'boolean' && value.configured !== null) return false;
  if (!Object.prototype.hasOwnProperty.call(CAPTURE_ADMISSION_LABELS, value.capture_admission)) return false;
  if (!Object.prototype.hasOwnProperty.call(RESTORE_ADMISSION_LABELS, value.restore_admission)) return false;
  if (value.accounting_state === 'unavailable') {
    // An unavailable ledger exposes no partial number at all and both admissions must say so.
    const nullables = [
      'scheduled_limit_bytes',
      'protection_limit_bytes',
      'scheduled_stored_bytes',
      'protection_stored_bytes',
      'scheduled_snapshot_count',
      'protection_snapshot_count',
      'scheduled_headroom_bytes',
      'protection_headroom_bytes',
    ];
    if (!nullables.every((name) => value[name] === null)) return false;
    if (value.observed_capture_pauses !== null) return false;
    if (value.configured !== null) return false;
    return value.capture_admission === 'accounting_unavailable' && value.restore_admission === 'accounting_unavailable';
  }
  if (typeof value.configured !== 'boolean') return false;
  // Valid accounting always carries real nonnegative usage and counts; admission codes never claim
  // accounting_unavailable (that state belongs only to the unavailable branch above).
  const usage = [
    'scheduled_stored_bytes',
    'protection_stored_bytes',
    'scheduled_snapshot_count',
    'protection_snapshot_count',
  ];
  if (!usage.every((name) => Number.isSafeInteger(value[name]) && value[name] >= 0)) return false;
  if (value.capture_admission === 'accounting_unavailable' || value.restore_admission === 'accounting_unavailable') {
    return false;
  }
  // Configured means both positive limits and both non-NULL headrooms; unconfigured means all four NULL.
  const configuredShape =
    isLimitOrNull(value.scheduled_limit_bytes) &&
    value.scheduled_limit_bytes !== null &&
    isLimitOrNull(value.protection_limit_bytes) &&
    value.protection_limit_bytes !== null &&
    isByteOrNull(value.scheduled_headroom_bytes) &&
    value.scheduled_headroom_bytes !== null &&
    isByteOrNull(value.protection_headroom_bytes) &&
    value.protection_headroom_bytes !== null;
  const unconfiguredShape = [
    'scheduled_limit_bytes',
    'protection_limit_bytes',
    'scheduled_headroom_bytes',
    'protection_headroom_bytes',
  ].every((name) => value[name] === null);
  if (!(value.configured ? configuredShape : unconfiguredShape)) return false;
  // Admission codes must agree with the configured discriminator: unconfigured iff not configured.
  const admissions = [value.capture_admission, value.restore_admission];
  if (admissions.includes('unconfigured') !== (value.configured === false)) return false;
  const pauses = value.observed_capture_pauses;
  if (
    !pauses ||
    !Number.isSafeInteger(pauses.scheduled_limit_count) ||
    pauses.scheduled_limit_count < 0 ||
    !Number.isSafeInteger(pauses.protection_reserve_count) ||
    pauses.protection_reserve_count < 0 ||
    (pauses.latest_checked_at !== null && typeof pauses.latest_checked_at !== 'string')
  ) {
    return false;
  }
  if (!value.configured) {
    // Both admissions must say unconfigured; any other code is incoherent with the NULL pair.
    return value.capture_admission === 'unconfigured' && value.restore_admission === 'unconfigured';
  }
  // Exact derived headrooms: each returned headroom equals max(limit - stored, 0).
  const exact = (limit, stored, headroom) => headroom === Math.max(limit - stored, 0);
  if (
    !exact(value.scheduled_limit_bytes, value.scheduled_stored_bytes, value.scheduled_headroom_bytes) ||
    !exact(value.protection_limit_bytes, value.protection_stored_bytes, value.protection_headroom_bytes)
  ) {
    return false;
  }
  const scheduledFull = value.scheduled_stored_bytes >= value.scheduled_limit_bytes;
  const protectionFull = value.protection_stored_bytes >= value.protection_limit_bytes;
  const reservePositive = value.protection_stored_bytes < value.protection_limit_bytes;
  // Quota codes are exact current-state equivalences: the producer labels a side "exhausted"
  // iff stored >= limit, and current-limit priority means no ready/storage/observed label may
  // replace that label on the exhausted side.
  if ((value.capture_admission === 'scheduled_limit') !== scheduledFull) return false;
  if ((value.restore_admission === 'protection_limit') !== protectionFull) return false;
  return configuredAdmissionsHold(value, scheduledFull, protectionFull, reservePositive, pauses);
}

// 严格请求体：两个 1..MAX_SAFE_INTEGER 的正整数与必须为 true/false 的确认；空值不是无限。
export function readSafetyLimit(text) {
  const value = String(text ?? '').trim();
  if (!value) return { value: null, error: '请填写正整数字节数，留空表示尚未配置' };
  if (!DIGEST_BYTES_PATTERN.test(value)) return { value: null, error: `必须是 1 到 ${SAFETY_TEXT_MAX} 的整数` };
  const number = Number(value);
  if (!Number.isSafeInteger(number) || number < 1 || number > SAFETY_LIMIT_MAX)
    return { value: null, error: `必须是 1 到 ${SAFETY_TEXT_MAX} 的整数` };
  return { value: number, error: '' };
}

export function safetyForm(view) {
  return {
    scheduledLimit: view.scheduled_limit_bytes === null ? '' : String(view.scheduled_limit_bytes),
    protectionLimit: view.protection_limit_bytes === null ? '' : String(view.protection_limit_bytes),
  };
}

export function buildSafetyBody(form, confirmed) {
  const scheduled = readSafetyLimit(form.scheduledLimit);
  const protection = readSafetyLimit(form.protectionLimit);
  const errors = [];
  if (scheduled.error) errors.push(`定时快照预算${scheduled.error}`);
  if (protection.error) errors.push(`保护快照预算${protection.error}`);
  if (confirmed !== true && confirmed !== false) errors.push('确认项必须显式选择');
  if (errors.length) return { body: null, errors };
  return {
    body: {
      scheduled_limit_bytes: scheduled.value,
      protection_limit_bytes: protection.value,
      confirm_over_usage_pause: confirmed,
    },
    errors,
  };
}

// 提交的两个预算中任一低于服务器显示的当前用量，就需要显式确认暂停。
export function needsOverUsageConfirmation(view, limits) {
  if (!view || !limits) return false;
  const below = (limit, usage) => Number.isSafeInteger(usage) && limit < usage;
  return (
    below(limits.scheduled_limit_bytes, view.scheduled_stored_bytes) ||
    below(limits.protection_limit_bytes, view.protection_stored_bytes)
  );
}

export function admissionText(view) {
  const capture = codeLabel(CAPTURE_ADMISSION_LABELS, view.capture_admission);
  const restore = codeLabel(RESTORE_ADMISSION_LABELS, view.restore_admission);
  const pauses = view.observed_capture_pauses;
  const observed = [];
  if (pauses?.scheduled_limit_count) observed.push(`${pauses.scheduled_limit_count} 个项目`);
  if (pauses?.protection_reserve_count) observed.push(`${pauses.protection_reserve_count} 个项目（保护预留）`);
  const time = pauses?.latest_checked_at ? `，时间 ${pauses.latest_checked_at}（UTC）` : '';
  const observedText =
    view.accounting_state === 'valid' && observed.length
      ? `最近检查因预算暂停：定时限制 ${pauses.scheduled_limit_count} 个项目，保护预留 ${pauses.protection_reserve_count} 个项目${time}；预算变更后以下一轮检查为准。`
      : '';
  return [`自动快照准入：${capture}`, `恢复准入：${restore}`, observedText].filter(Boolean);
}

export function describeSafetyFacts(view) {
  const lines = [];
  lines.push(`核算状态：${codeLabel(ACCOUNTING_STATE_LABELS, view.accounting_state)}`);
  if (view.accounting_state === 'unavailable') return lines;
  const configured = view.configured ? '已配置' : '未配置（会自动暂停新采集、自动清理与新的恢复）';
  lines.push(`预算：${configured}`);
  if (view.configured) {
    lines.push(
      `定时快照预算：${formatQuotaBytes(view.scheduled_limit_bytes)}；已用 ${formatQuotaBytes(view.scheduled_stored_bytes)}（${view.scheduled_snapshot_count} 条）；剩余 ${formatQuotaBytes(view.scheduled_headroom_bytes)}`,
    );
    lines.push(
      `保护快照预算：${formatQuotaBytes(view.protection_limit_bytes)}；已用 ${formatQuotaBytes(view.protection_stored_bytes)}（${view.protection_snapshot_count} 条）；剩余 ${formatQuotaBytes(view.protection_headroom_bytes)}`,
    );
  }
  lines.push(...admissionText(view));
  return lines;
}

// 保存失败的分类：401/403 交还宿主；409 的已知代码都明确未保存；其余（5xx/连接中断/未知代码/200 不符）
// 是结果未确认，只能读取一次核对，绝不自动重发。
const SAFETY_REFUSALS = Object.freeze({
  QUICK_SAFETY_BUSY: '安全预算正在被其他管理员保存，本次未保存；页面不会自动重试，请重新读取后再保存。',
  QUICK_SAFETY_CONFIRMATION_REQUIRED: '提交的预算低于当前用量，本次未保存；请重新读取当前用量后再次确认。',
  QUICK_SAFETY_ACCOUNTING_UNAVAILABLE: '用量核算不可用，本次未保存，也未修复任何数据。',
});
const SAFETY_UNCONFIRMED =
  '保存结果未确认：服务器没有给出可确认且一致的响应，预算可能已保存，也可能未保存。页面不会自动重发；请核对服务器当前读取到的预算。';

export function describeSafetySaveFailure(failure) {
  if (failure?.status === 401 || failure?.status === 403)
    return { kind: 'access', message: failure.message || '请求失败' };
  if (failure?.status === 409 && Object.prototype.hasOwnProperty.call(SAFETY_REFUSALS, failure.code)) {
    return { kind: 'refused', message: SAFETY_REFUSALS[failure.code] };
  }
  if (Number.isInteger(failure?.status) && failure.status >= 400 && failure.status < 500 && failure.status !== 409) {
    return {
      kind: 'refused',
      message: `预算未保存：${failure.message || '请求被拒绝'}。页面不会自动重试。`,
    };
  }
  return { kind: 'unknown', message: SAFETY_UNCONFIRMED };
}

export function isOwnSafetyResult(value, body) {
  return Boolean(
    isSafetyView(value) &&
    value.scheduled_limit_bytes === body.scheduled_limit_bytes &&
    value.protection_limit_bytes === body.protection_limit_bytes,
  );
}
