// 快速历史（C6）状态、保留策略、清理预估、恢复回执、恢复预览与过期提案作废的纯展示规则：标签、精确字节与十进制 MB、
// 策略请求体校验、回执与预览结构校验、失败分类。
// 代码集与服务器封闭 DTO（schemas/design_quick_history.py、design_quick_restore.py）一致；未知代码原样显示为「其他」，空值从不当作成功。

export const MAX_POLICY_INTEGER = Number.MAX_SAFE_INTEGER;
const DECIMAL_MEGABYTE_DIGITS = 6;
const POLICY_INTEGER_PATTERN = /^[1-9][0-9]*$/;
const POLICY_INTERVAL_SECONDS = 300;
const OPAQUE_ID_PATTERN = /^[0-9a-f]{32}$/;
const DIGEST_PATTERN = /^[0-9a-f]{64}$/;
const RECEIPT_TARGET_ORIGINS = Object.freeze(['scheduled', 'restore_protection']);
const REVISION_TAG_PATTERN = /^"crf-design-v1:p[1-9][0-9]*:([0-9a-f]{32}):r([0-9]+)"$/;
const SHORT_DIGEST_LENGTH = 12;
const SHORT_INCARNATION_LENGTH = 8;

export const QUICK_CAPTURE_LABELS = Object.freeze({
  captured: '已生成新快照',
  unchanged: '设计未变化，未生成',
  checked: '内容与最新快照相同，未生成',
  skipped_busy: '项目繁忙，本轮跳过',
  skipped_recycled: '项目在回收站，已跳过',
  skipped_unowned: '项目无归属，已跳过',
  skipped_changed: '写入前项目设计或状态有变化，本轮跳过',
  deadline_exceeded: '超出单项目时限，本轮未完成',
  failed_limit: '设计超出快照大小限制，未生成',
  failed_invalid: '设计数据无法生成有效快照',
  failed_storage: '磁盘空间不足或写入失败，未生成',
  failed_internal: '内部错误，未生成',
});

export const QUICK_CLEANUP_LABELS = Object.freeze({
  cleanup_complete: '清理完成，规则已满足',
  cleanup_partial: '已清理一批，仍有待清理记录',
  cleanup_suspended: '清理已暂停',
  limits_unmet: '规则未满足（剩余记录受保护）',
});

export const QUICK_CLEANUP_REASON_LABELS = Object.freeze({
  changed: '写入前项目设计或状态有变化',
  cleanup_failed: '清理出错',
  deadline_exceeded: '超出时限',
  latest_unusable: '最新定时快照不可用，为安全起见暂停清理',
  safety_unconfigured: '安全预算尚未配置，自动清理与自动快照已暂停',
  accounting_unavailable: '用量核算不可用，自动清理已暂停',
});

// F9: the finite set of composite cleanup causes the quota/reserve pause path records. The base
// reason is the recorded refusal; the suffix is the ordinary retention outcome (anchor unusable or
// a cleanup fault). Exact strings only; any other value keeps the honest unknown fallback.
const QUICK_CLEANUP_COMPOSITE_LABELS = Object.freeze({
  safety_scheduled_limit: '定时快照预算已用尽，本次未采集；自动清理按现有策略处理旧记录',
  safety_scheduled_limit_latest_unusable: '定时快照预算已用尽，本次未采集；最新定时快照不可用，清理已暂停、未删除记录',
  safety_scheduled_limit_cleanup_failed: '定时快照预算已用尽，本次未采集；自动清理出错，未删除记录',
  safety_protection_reserve: '保护预算需要保留空间，本次未采集；自动清理按现有策略处理旧记录',
  safety_protection_reserve_latest_unusable:
    '保护预算需要保留空间，本次未采集；最新定时快照不可用，清理已暂停、未删除记录',
  safety_protection_reserve_cleanup_failed: '保护预算需要保留空间，本次未采集；自动清理出错，未删除记录',
});

// Cleanup-cause cell: the finite composite map first, then the existing base/legacy map, else Other.
export function describeCleanupReason(reason) {
  if (reason === null || reason === undefined) return '无记录';
  if (Object.prototype.hasOwnProperty.call(QUICK_CLEANUP_COMPOSITE_LABELS, reason))
    return QUICK_CLEANUP_COMPOSITE_LABELS[reason];
  return codeLabel(QUICK_CLEANUP_REASON_LABELS, reason);
}

export const QUICK_ROUND_LABELS = Object.freeze({
  disabled: '已停用',
  completed: '已完成',
  stopped: '已中止（服务停止）',
  failed_internal: '内部错误',
});

export const QUICK_LIFECYCLE_LABELS = Object.freeze({
  active: '活动',
  recycled: '在回收站',
  unowned: '无归属',
});

export const QUICK_VERIFICATION_LABELS = Object.freeze({
  not_checked: '未校验',
  valid: '校验有效',
  unusable: '无法使用',
});

export const QUICK_EXCLUSION_LABELS = Object.freeze({
  disabled: '两项清理规则均已关闭，没有清理候选',
  unowned: '项目无归属，已排除在自动清理之外',
  safety_unconfigured: '安全预算尚未配置，当前不允许任何自动清理',
  accounting_unavailable: '用量核算不可用，当前不允许任何自动清理',
});

export function codeLabel(labels, code, empty = '无记录') {
  if (code === null || code === undefined) return empty;
  return Object.prototype.hasOwnProperty.call(labels, code) ? labels[code] : `其他（${code}）`;
}

// F9: the finite set of known automatic capture pauses. Capture status stays NULL for these while
// cleanup_status/cleanup_reason independently record the actual retention outcome. Exact strings
// only: any other NULL-capture combination keeps the honest unknown fallback instead of a prefix guess.
const PROJECT_CAPTURE_PAUSES = Object.freeze({
  safety_unconfigured: '安全预算尚未配置，自动快照与自动清理已暂停',
  safety_scheduled_limit: '定时快照预算已用尽，本轮未自动生成新快照（旧记录仍按策略清理）',
  safety_scheduled_limit_latest_unusable: '定时快照预算已用尽，本轮未自动生成新快照；最新定时快照不可用，清理已暂停',
  safety_scheduled_limit_cleanup_failed: '定时快照预算已用尽，本轮未自动生成新快照；自动清理出错',
  safety_protection_reserve: '需要为保护预算保留空间，本轮未自动生成新快照（旧记录仍按策略清理）',
  safety_protection_reserve_latest_unusable:
    '需要为保护预算保留空间，本轮未自动生成新快照；最新定时快照不可用，清理已暂停',
  safety_protection_reserve_cleanup_failed: '需要为保护预算保留空间，本轮未自动生成新快照；自动清理出错',
});

// The reason column alone cannot tell "no record" from a known pause; a real capture status or a
// non-pause reason keeps its ordinary label so actual failures and deletions are not misread.
export function describeProjectCapture(row) {
  const code = row?.capture_status ?? null;
  if (code !== null) return codeLabel(QUICK_CAPTURE_LABELS, code);
  if (!row?.recorded) return '尚无记录';
  return codeLabel(PROJECT_CAPTURE_PAUSES, row?.cleanup_reason ?? null, '无记录');
}

const groupDigits = (digits) => digits.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const isByteCount = (value) => Number.isSafeInteger(value) && value >= 0;
const MAX_POLICY_TEXT = groupDigits(String(MAX_POLICY_INTEGER));

export function formatExactBytes(bytes) {
  return isByteCount(bytes) ? `${groupDigits(String(bytes))} 字节` : '无效数值';
}

// 1 MB = 1,000,000 字节：按十进制位移换算，任何安全整数都能精确表示，不经浮点除法。
export function formatDecimalMegabytes(bytes) {
  if (!isByteCount(bytes)) return '无效数值';
  const digits = String(bytes).padStart(DECIMAL_MEGABYTE_DIGITS + 1, '0');
  const whole = digits.slice(0, -DECIMAL_MEGABYTE_DIGITS);
  const fraction = digits.slice(-DECIMAL_MEGABYTE_DIGITS).replace(/0+$/, '');
  return `${groupDigits(whole)}${fraction ? `.${fraction}` : ''} MB`;
}

export function formatQuotaBytes(bytes) {
  if (bytes === null || bytes === undefined) return '不适用';
  if (!isByteCount(bytes)) return '无效数值';
  return `${formatExactBytes(bytes)}（${formatDecimalMegabytes(bytes)}）`;
}

export function readPolicyInteger(text) {
  const value = String(text ?? '').trim();
  if (!value) return { value: null, error: '' };
  const number = POLICY_INTEGER_PATTERN.test(value) ? Number(value) : Number.NaN;
  if (!Number.isSafeInteger(number)) return { value: null, error: `必须是 1 到 ${MAX_POLICY_TEXT} 的整数` };
  return { value: number, error: '' };
}

export function policyForm(policy) {
  return {
    ageEnabled: policy.age.enabled,
    ageDays: String(policy.age.days),
    sizeEnabled: policy.size.enabled,
    sizeBytes: policy.size.bytes === null ? '' : String(policy.size.bytes),
  };
}

// 服务器要求完整请求体：关闭的天数规则也必须带合法天数；关闭的容量规则可保留合法上限或为 null。
export function buildPolicyBody(form) {
  const days = readPolicyInteger(form.ageDays);
  const bytes = readPolicyInteger(form.sizeBytes);
  const errors = [];
  if (days.error) errors.push(`保留天数${days.error}`);
  else if (days.value === null) errors.push(`请填写保留天数（1 到 ${MAX_POLICY_TEXT} 的整数）`);
  if (bytes.error) errors.push(`存储上限${bytes.error}字节数`);
  else if (form.sizeEnabled && bytes.value === null) errors.push('开启按容量清理时必须填写存储上限（字节）');
  if (errors.length) return { body: null, errors };
  return {
    body: {
      age: { enabled: Boolean(form.ageEnabled), days: days.value },
      size: { enabled: Boolean(form.sizeEnabled), bytes: bytes.value },
    },
    errors,
  };
}

const isPolicyInteger = (value) => Number.isSafeInteger(value) && value >= 1;

export function isPolicyResponse(value) {
  return Boolean(
    value &&
    typeof value === 'object' &&
    typeof value.age?.enabled === 'boolean' &&
    isPolicyInteger(value.age.days) &&
    typeof value.size?.enabled === 'boolean' &&
    (value.size.bytes === null ? !value.size.enabled : isPolicyInteger(value.size.bytes)) &&
    value.interval_seconds === POLICY_INTERVAL_SECONDS,
  );
}

export function samePolicy(left, right) {
  return (
    left.age.enabled === right.age.enabled &&
    left.age.days === right.age.days &&
    left.size.enabled === right.size.enabled &&
    left.size.bytes === right.size.bytes
  );
}

// 新策略可能在下一轮删除更多定时快照：新开启规则、天数变少或容量上限变小；无比较基准时按收紧处理。
export function policyTightens(before, after) {
  if (!before) return true;
  const age = after.age.enabled && (!before.age.enabled || after.age.days < before.age.days);
  const size = after.size.enabled && (!before.size.enabled || after.size.bytes < before.size.bytes);
  return age || size;
}

// 容量规则只按定时快照的存储（压缩后）字节计，不含展开大小。
export function describePolicy(policy) {
  const age = policy.age.enabled
    ? `按天数清理：已开启，保留最近 ${policy.age.days} 天`
    : `按天数清理：已关闭；保存的 ${policy.age.days} 天不生效`;
  let size = '按容量清理：已关闭';
  if (policy.size.enabled)
    size = `按容量清理：已开启，每个项目的定时快照存储上限 ${formatQuotaBytes(policy.size.bytes)}`;
  else if (policy.size.bytes !== null)
    size = `按容量清理：已关闭；保存的存储上限 ${formatQuotaBytes(policy.size.bytes)}不生效`;
  return [age, size, `检查间隔：${policy.interval_seconds} 秒（固定）`];
}

export function describeUnmet(value) {
  if (value === null || value === undefined) return '不适用（规则未开启）';
  return value ? '未满足' : '已满足';
}

export function describeOrigin(stats) {
  const pastAge = stats.past_age_count === null ? '不适用' : `${stats.past_age_count} 条`;
  return `${stats.count} 条 · 存储 ${formatQuotaBytes(stats.stored_bytes)} · 展开 ${formatQuotaBytes(stats.expanded_bytes)} · 超出保留天数：${pastAge}`;
}

const matchesText = (pattern, value) => typeof value === 'string' && pattern.test(value);

// 回执中的恢复目标：编号与校验值格式正确，来源是两类快速记录之一；回执条目与完整回执共用。
const isReceiptTarget = (target) =>
  matchesText(OPAQUE_ID_PATTERN, target?.id) &&
  RECEIPT_TARGET_ORIGINS.includes(target.origin) &&
  matchesText(DIGEST_PATTERN, target.content_hash);

// 恢复回执条目（RestoreReceiptItem）：编号、提交时间、执行管理员、校验值、恢复后版本与数量；任何字段不符都整条不显示。
export function isRestoreReceiptItem(value) {
  return Boolean(
    value &&
    matchesText(OPAQUE_ID_PATTERN, value.request_id) &&
    typeof value.committed_at === 'string' &&
    typeof value.actor_username === 'string' &&
    isReceiptTarget(value.target) &&
    matchesText(OPAQUE_ID_PATTERN, value.protection?.id) &&
    typeof value.protection.retained === 'boolean' &&
    typeof value.resulting_revision === 'string' &&
    Number.isSafeInteger(value.retired_proposals) &&
    value.retired_proposals >= 0,
  );
}

export function shortDigest(hash) {
  return hash.slice(0, SHORT_DIGEST_LENGTH);
}

// 设计版本标签 "crf-design-v1:p{项目}:{实例}:r{版本号}" 缩写为「r版本号 · 实例前 8 位…」；无法识别时原样显示。
export function shortRevision(tag) {
  const match = REVISION_TAG_PATTERN.exec(tag);
  return match ? `r${match[2]} · ${match[1].slice(0, SHORT_INCARNATION_LENGTH)}…` : tag;
}

// ── 恢复预览与过期提案作废（C6 S4c-2a） ──

// 九类设计数据：键序即服务器 RestoreTable（DESIGN_TABLES）的固定顺序，逐类计数和改号键都按此顺序返回。
export const RESTORE_TABLE_LABELS = Object.freeze({
  unit: '单位',
  codelist: '字典',
  codelist_option: '字典选项',
  field_definition: '字段库定义',
  form: '表单',
  form_field: '表单字段',
  field: '旧版字段',
  visit: '访视',
  visit_form: '访视-表单关联',
});
export const RESTORE_TABLES = Object.freeze(Object.keys(RESTORE_TABLE_LABELS));

// 逐类计数：保留 = 同一编号（子表还须属于同一上级）；其余快照记录新建、其余当前记录删除；改号重建是两边共有的编号。
export const RESTORE_COUNT_COLUMNS = Object.freeze([
  ['survivors', '保留（编号不变）'],
  ['targets', '按快照新建'],
  ['obsolete', '删除'],
  ['rebound', '改号重建'],
]);

export const RESTORE_EXCLUSION_LABELS = Object.freeze({
  list_position: '项目在项目列表中的位置不变',
  logo_and_files: '项目 Logo 与上传文件保持当前状态',
  owner_and_lifecycle: '项目负责人与生命周期状态（如是否在回收站）保持当前状态',
  browser_local_layout_and_drafts: '浏览器本地保存的版式与草稿不在快照中，不会恢复',
  online_state: '在线编辑版本只前进、不回退：恢复会产生新的设计版本',
});

export const RESTORE_ADVISORY_LABELS = Object.freeze({
  duplicate_project_name: '恢复后的项目名称与另一个未回收的项目相同；恢复不会自动改名',
});

// 差异计数（DifferenceCounts）的全部字段，与服务器封闭 DTO 同序。
export const DIFFERENCE_COUNT_KEYS = Object.freeze([
  'total',
  'added',
  'removed',
  'changed',
  'moved',
  'semantic',
  'layout',
  'order',
  'delivery',
  'uncertain',
]);

const MAX_RETIRED_PROPOSALS = 5000;
// 作废结果的两项剩余计数最多读 5001 行，5001 表示超过 5000。
const PROPOSAL_COUNT_CAP = 5001;
const isCount = (value, max = Number.MAX_SAFE_INTEGER) => Number.isSafeInteger(value) && value >= 0 && value <= max;
const isKnownCode = (labels, code) => Object.prototype.hasOwnProperty.call(labels, code);
const isListOf = (value, check) => Array.isArray(value) && value.every(check);

function isRestoreTarget(target, targetId) {
  return Boolean(
    target &&
    matchesText(OPAQUE_ID_PATTERN, target.id) &&
    target.id === targetId &&
    RECEIPT_TARGET_ORIGINS.includes(target.origin) &&
    Number.isSafeInteger(target.capture_seq) &&
    target.capture_seq > 0 &&
    typeof target.created_at === 'string' &&
    typeof target.source_revision === 'string' &&
    matchesText(DIGEST_PATTERN, target.content_hash),
  );
}

// 逐类计数按固定顺序；改号键的类别已知、编号为整数，且每类的改号键数等于该类的改号重建计数。
function isRestoreTables(tables, rebound) {
  return (
    isListOf(tables, (row) => Boolean(row) && RESTORE_COUNT_COLUMNS.every(([key]) => isCount(row[key]))) &&
    tables.length === RESTORE_TABLES.length &&
    tables.every((row, index) => row.table === RESTORE_TABLES[index]) &&
    isListOf(rebound, (item) => isKnownCode(RESTORE_TABLE_LABELS, item?.table) && Number.isSafeInteger(item.key)) &&
    tables.every((row) => rebound.filter((item) => item.table === row.table).length === row.rebound)
  );
}

const isDifferenceCounts = (counts) => Boolean(counts) && DIFFERENCE_COUNT_KEYS.every((key) => isCount(counts[key]));

// 差异方向固定为「当前 → 恢复后」；表单只能引用本结果中的差异项，否则分组展示会缺项。
function isRestoreComparison(comparison) {
  if (comparison?.roles?.before !== 'current' || comparison.roles.after !== 'planned') return false;
  if (!isDifferenceCounts(comparison.summary) || !isDifferenceCounts(comparison.overall_summary)) return false;
  if (!isListOf(comparison.changes, (change) => typeof change?.id === 'string')) return false;
  const ids = new Set(comparison.changes.map((change) => change.id));
  return (
    isListOf(
      comparison.forms,
      (form) =>
        Number.isSafeInteger(form?.id) &&
        typeof form.name === 'string' &&
        isListOf(form.change_ids, (id) => ids.has(id)),
    ) && isListOf(comparison.warnings, (warning) => typeof warning === 'string')
  );
}

// 审阅凭据（64 位小写十六进制）在此校验格式；页面只把它放在闭包中，随二次确认后的恢复请求发送，不显示、不写入存储。
const isRestoreReview = (review) =>
  matchesText(OPAQUE_ID_PATTERN, review?.id) &&
  matchesText(DIGEST_PATTERN, review.token) &&
  typeof review.expires_at === 'string';

// 恢复预览（RestorePreviewResponse）：须对应所选项目和所选记录，结构与服务器封闭 DTO 一致；任何一处不符都整份不显示。
export function isRestorePreview(value, { projectId, targetId }) {
  return Boolean(
    value &&
    value.restore_contract_version === 1 &&
    value.project_id === projectId &&
    isRestoreTarget(value.target, targetId) &&
    matchesText(DIGEST_PATTERN, value.logical_result_hash) &&
    isRestoreTables(value.tables, value.rebound) &&
    isCount(value.retirement_count, MAX_RETIRED_PROPOSALS) &&
    isListOf(value.exclusions, (code) => isKnownCode(RESTORE_EXCLUSION_LABELS, code)) &&
    isListOf(value.advisories, (code) => isKnownCode(RESTORE_ADVISORY_LABELS, code)) &&
    isRestoreComparison(value.comparison) &&
    isRestoreReview(value.review),
  );
}

// 恢复审阅时绑定了全部待失效提案；提案集合在确认前变化时审阅作废，所以这里的数量就是恢复时失效的数量。
export function restoreRetirementText(count) {
  if (count === 0)
    return '项目中目前没有待审批或已批准、尚未应用的 Agent 共享定义变更提案；按此审阅恢复不会使提案失效。';
  return `按此审阅恢复时，将使项目中全部 ${count} 条待审批或已批准、尚未应用的 Agent 共享定义变更提案失效（含未过期的），它们在 Agent 授权中显示为已拒绝。`;
}

// 带 HTTP 状态的失败显示服务器说明；没有状态（连接中断、响应无法解析）时不显示浏览器的原始错误文字。
const serverText = (failure) =>
  Number.isInteger(failure?.status) ? failure.message || '请求失败' : '连接中断或无法读取服务器响应';
const isCodelessNotFound = (failure) => failure?.status === 404 && failure.code === undefined;

const cannotRestore = (text) => `${text}。原因不是暂时繁忙，页面不会自动重试，也没有强制恢复的途径。`;
const retryLater = (text) => `${text}。页面不会自动重试。`;
// 预览错误矩阵中有专门含义的服务器代码；其余失败（含未知代码与连接中断）都按「未取得审阅凭据」处理。
const PREVIEW_REFUSALS = Object.freeze({
  RESTORE_PROPOSAL_LIMIT_EXCEEDED: [
    'proposals',
    (text) =>
      `${text}。恢复会使项目中全部待审批或已批准、尚未应用的 Agent 共享定义变更提案失效，包括尚未过期的，一次最多 5000 条；` +
      '可以先作废过期超过 2 小时的提案，再重新预览。',
  ],
  COMPARISON_LIMIT_EXCEEDED: [
    'too_large',
    () =>
      '预览结果超出处理上限（差异与改号条目合计超过 20,000 项，或数据超过 8 MiB），目前不能恢复这条记录；' +
      '结果不会截断显示，也没有强制恢复的途径。',
  ],
  QUICK_SNAPSHOT_NOT_FOUND: [
    'target_missing',
    (text) => `${text}。这条记录可能已被自动清理或删除；页面会重新读取当前页列表。`,
  ],
  SNAPSHOT_LIMIT_EXCEEDED: ['cannot_restore', cannotRestore],
  RESTORE_PLAN_INVALID: ['cannot_restore', cannotRestore],
  SNAPSHOT_INVALID: ['cannot_restore', cannotRestore],
  SNAPSHOT_SCHEMA_UNSUPPORTED: ['cannot_restore', cannotRestore],
  RESTORE_SCHEMA_UNSUPPORTED: ['cannot_restore', cannotRestore],
  BASELINE_INTEGRITY_FAILED: ['cannot_restore', cannotRestore],
  RESTORE_REVIEW_STALE: ['retry_later', retryLater],
  BASELINE_BUSY: ['retry_later', retryLater],
  RESTORE_REVIEW_LIMIT_EXCEEDED: ['retry_later', retryLater],
  // 服务器说明已写明未返回审阅凭据并要求重新预览：原样显示，不重复前缀。
  RESTORE_REVIEW_FAILED: ['not_pinned', (text) => `${text}。`],
});

// 预览失败分类：每类写明原因与下一步；页面从不自动重试。access 由调用方清空页面并交还宿主处理。
export function describePreviewRefusal(failure) {
  const text = serverText(failure);
  if (failure?.status === 401 || failure?.status === 403) return { kind: 'access', message: text };
  if (isKnownCode(PREVIEW_REFUSALS, failure?.code)) {
    const [kind, message] = PREVIEW_REFUSALS[failure.code];
    return { kind, message: message(text) };
  }
  if (isCodelessNotFound(failure))
    return { kind: 'project_missing', message: '项目不存在或已进入回收站，不能预览恢复。' };
  return { kind: 'not_pinned', message: `恢复预览未完成，未取得审阅凭据：${text}。页面不会自动重试，请重新预览。` };
}

// 作废结果（ProposalRetirementResponse）：剩余可作废的提案属于待失效提案，所以前者不会多于后者。
export function isRetirementResult(value) {
  return Boolean(
    value &&
    isCount(value.retired, MAX_RETIRED_PROPOSALS) &&
    isCount(value.remaining, PROPOSAL_COUNT_CAP) &&
    isCount(value.proposal_count, PROPOSAL_COUNT_CAP) &&
    value.remaining <= value.proposal_count,
  );
}

export const proposalCountText = (count) =>
  count > MAX_RETIRED_PROPOSALS ? `超过 ${MAX_RETIRED_PROPOSALS} 条` : `${count} 条`;

const RETIREMENT_NEXT_STEPS = Object.freeze({
  repreview: '待失效的提案已不超过 5000 条，可以重新预览恢复。',
  again: '可以再次作废（每次最多 5000 条），不会自动执行。',
  // 项目负责人在 Agent 授权中只能拒绝仍待审批、未过期且基线未失效的提案（服务器 decide_change）。
  blocked:
    '恢复仍被阻止：其余提案尚未过期或过期不足 2 小时，本页不能作废；可等它们过期超过 2 小时后再作废。' +
    '其中仍待审批、尚未过期且生成后项目内容没有变化的提案，也可由项目负责人在 Agent 授权中拒绝。',
});

// 作废后的下一步：待失效提案不超过 5000 条即可重新预览；否则仍有可作废的就再次作废，没有则仍被阻止。
export function describeRetirement({ retired, remaining, proposal_count: proposals }) {
  let next = 'blocked';
  if (proposals <= MAX_RETIRED_PROPOSALS) next = 'repreview';
  else if (remaining > 0) next = 'again';
  return {
    next,
    lines: [
      `本次作废 ${retired} 条。`,
      `过期超过 2 小时、仍待作废的提案：${proposalCountText(remaining)}；项目中待失效的提案（含未过期的）：${proposalCountText(proposals)}。`,
      RETIREMENT_NEXT_STEPS[next],
    ],
  };
}

// 作废失败：忙碌、项目不存在和其他明确拒绝（4xx）都没有写入；PROPOSAL_RETIREMENT_FAILED、其他 5xx 与连接中断的结果未确认。
export function retirementFailureText(failure) {
  const text = serverText(failure);
  if (failure?.code === 'BASELINE_BUSY') return `${text}。未作废任何提案；页面不会自动重试。`;
  if (isCodelessNotFound(failure)) return '项目不存在或已进入回收站，未作废提案。';
  if (failure?.code === 'PROPOSAL_RETIREMENT_FAILED') return `${text}。页面不会自动重试。`;
  if (failure?.status >= 400 && failure.status < 500) return `作废请求被拒绝，未作废提案：${text}。`;
  return `作废结果未确认（${text}）；页面不会自动重试，可再次执行以查看剩余数量。`;
}

// ── 二次确认、执行恢复与结果（C6 S4c-2b） ──

// 恢复会改写的项目基本信息：服务器 PROJECT_RESTORE_COLUMNS 的十个字段（同序），名称与项目信息页一致。
export const RESTORE_PROJECT_FIELD_LABELS = Object.freeze({
  name: '项目名称',
  version: '版本号',
  db_type: '数据库类型',
  trial_name: '试验名称',
  crf_version: 'CRF版本',
  crf_version_date: 'CRF版本日期',
  protocol_number: '方案编号',
  screening_number_format: '筛选号格式',
  sponsor: '申办方',
  data_management_unit: '数据管理单位',
});

// 回执明细的逐类计数：键恰好是九类设计数据，每类四项计数都是非负整数。
const isReceiptCounts = (tables) =>
  Boolean(tables) &&
  typeof tables === 'object' &&
  !Array.isArray(tables) &&
  Object.keys(tables).length === RESTORE_TABLES.length &&
  RESTORE_TABLES.every(
    (table) => Boolean(tables[table]) && RESTORE_COUNT_COLUMNS.every(([key]) => isCount(tables[table][key])),
  );

// 回执明细（ReceiptDetail）只有编号、校验值与计数，不含设计内容。
function isReceiptDetail(detail) {
  return Boolean(
    detail &&
    detail.receipt_version === 1 &&
    detail.restore_contract_version === 1 &&
    matchesText(OPAQUE_ID_PATTERN, detail.review_id) &&
    typeof detail.source_revision === 'string' &&
    Number.isSafeInteger(detail.protection_capture_seq) &&
    detail.protection_capture_seq >= 1 &&
    matchesText(DIGEST_PATTERN, detail.logical_result_hash) &&
    isCount(detail.detached_pointers) &&
    isReceiptCounts(detail.tables),
  );
}

// 恢复回执（RestoreReceipt）：执行、重放与结果查询返回同一份，结构须与服务器封闭 DTO 一致。
export function isRestoreReceipt(value) {
  return Boolean(
    value &&
    matchesText(OPAQUE_ID_PATTERN, value.request_id) &&
    typeof value.committed_at === 'string' &&
    typeof value.actor_username === 'string' &&
    isReceiptTarget(value.target) &&
    matchesText(OPAQUE_ID_PATTERN, value.protection?.id) &&
    matchesText(DIGEST_PATTERN, value.protection.content_hash) &&
    typeof value.resulting_revision === 'string' &&
    isCount(value.retired_proposals, MAX_RETIRED_PROPOSALS) &&
    isReceiptDetail(value.detail),
  );
}

// 这次恢复的回执：请求编号、恢复目标与审阅编号都与本页发送的一致，才算这次恢复已完成。
export function isOwnRestoreReceipt(value, { requestId, targetId, reviewId }) {
  return (
    isRestoreReceipt(value) &&
    value.request_id === requestId &&
    value.target.id === targetId &&
    value.detail.review_id === reviewId
  );
}

// 失败的来源：带 HTTP 状态时引述状态与服务器说明；没有状态时是连接中断或响应无法读取。
const failureSource = (failure) =>
  Number.isInteger(failure?.status) ? `服务器返回 ${failure.status}：${serverText(failure)}` : serverText(failure);
const notApplied = (text) => `${text}。未执行恢复，页面不会自动重试。`;
const refused = (repreview, message) => ({ kind: 'refused', repreview, message });
const unconfirmed = (failure) => ({ kind: 'unknown', message: `${failureSource(failure)}。` });

// 执行恢复的明确拒绝（封闭表，键为「状态 代码」）：值为 [能否通过重新预览改变结果, 说明]。
const APPLY_REFUSALS = Object.freeze({
  '409 QUICK_SAFETY_UNCONFIGURED': [true, notApplied],
  '409 QUICK_SAFETY_PROTECTION_LIMIT': [true, notApplied],
  '409 QUICK_SAFETY_ACCOUNTING_UNAVAILABLE': [true, notApplied],
  '413 BASELINE_LIMIT_EXCEEDED': [true, notApplied],
  '404 RESTORE_REVIEW_NOT_FOUND': [true, notApplied],
  '409 RESTORE_REVIEW_STALE': [true, notApplied],
  '413 RESTORE_PROPOSAL_LIMIT_EXCEEDED': [
    true,
    (text) => `${text}。未执行恢复，页面不会自动重试；重新预览后可以先作废过期超过 2 小时的提案。`,
  ],
  '422 RESTORE_PLAN_INVALID': [
    false,
    (text) => `${text}。未执行恢复；原因不是暂时繁忙，页面不会自动重试，也没有强制恢复的途径。`,
  ],
});

// 执行恢复的结果分类：只有封闭表中的 4xx 是「未执行」；审阅不可用与繁忙只在本审阅的第一次请求时算，
// 之后同一请求编号的这两种拒绝不能证明此前的请求没有执行。其余一切（任何 5xx、连接中断、无法读取的响应、
// 未列出的代码或状态，以及代码与状态不配对）都是「结果未确认」。access 由调用方清空页面并交还宿主处理。
export function describeApplyFailure(failure, { attempt }) {
  const status = failure?.status;
  if (!Number.isInteger(status) || status < 400 || status >= 500) return unconfirmed(failure);
  const text = serverText(failure);
  if (failure.code === undefined) {
    if (status === 401 || status === 403) return { kind: 'access', message: text };
    if (status === 404) return refused(false, '项目不存在或已进入回收站，未执行恢复。');
    if (status === 422) return refused(true, notApplied(text));
    return unconfirmed(failure);
  }
  const key = `${status} ${failure.code}`;
  if (isKnownCode(APPLY_REFUSALS, key)) return refused(APPLY_REFUSALS[key][0], APPLY_REFUSALS[key][1](text));
  if (attempt !== 1) return unconfirmed(failure);
  if (key === '409 RESTORE_REVIEW_UNUSABLE') return refused(true, notApplied(text));
  if (key === '409 BASELINE_BUSY')
    return {
      kind: 'busy',
      message: `${text}。未执行恢复，页面不会自动重试；审阅仍在有效期内时可以再次确认恢复（沿用同一请求编号）。`,
    };
  return unconfirmed(failure);
}

// 结果查询（只读）：只有服务器写明没有这次恢复的完成记录（404 RESTORE_REQUEST_NOT_FOUND）才算未提交，并原样显示其说明；
// 繁忙、不带代码的 404、5xx、连接中断与其他拒绝都仍是结果未确认。
export function describeOutcomeLookupFailure(failure) {
  if (failure?.status === 401 || failure?.status === 403) return { kind: 'access', message: serverText(failure) };
  if (failure?.status === 404 && failure.code === 'RESTORE_REQUEST_NOT_FOUND')
    return { kind: 'not_committed', message: serverText(failure) };
  return {
    kind: 'unknown',
    message:
      `查询未完成（${failureSource(failure)}）。恢复结果仍未确认，可以稍后再次查询；` +
      '也可以重新加载页面，之后在恢复回执中查看。',
  };
}
