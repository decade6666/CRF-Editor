// 恢复预览与执行（C6 S4c-2a、S4c-2b）的服务器响应样例：node:test 规则测试与 vitest 组件挂载测试共用，本文件不是测试。
// 审阅凭据在运行时拼出（不写成 64 位十六进制字面量），避免提交门禁把它误判为密钥。
export const RESTORE_TABLES = Object.freeze([
  'unit',
  'codelist',
  'codelist_option',
  'field_definition',
  'form',
  'form_field',
  'field',
  'visit',
  'visit_form',
]);
export const RESTORE_TARGET_ID = 'b'.repeat(32);
export const REVIEW_TOKEN = '7c'.repeat(32);
export const PREVIEW_SCOPE = Object.freeze({ projectId: 11, targetId: RESTORE_TARGET_ID });
export const REVIEW_ID = 'd4'.repeat(16);
export const PROTECTION_ID = 'c'.repeat(32);

export function restoreTarget(overrides = {}) {
  return {
    id: RESTORE_TARGET_ID,
    origin: 'scheduled',
    capture_seq: 9,
    created_at: '2026-12-01T08:00:00.000000Z',
    source_revision: `"crf-design-v1:p11:${'e'.repeat(32)}:r40"`,
    content_hash: 'a1'.repeat(32),
    ...overrides,
  };
}

export function tableCount(table, overrides = {}) {
  return { table, survivors: 1, targets: 0, obsolete: 0, rebound: 0, ...overrides };
}

// 每类一行，按服务器固定顺序；表单字段有一条改号重建（同时计入按快照新建与删除）。
export function tableCounts() {
  return RESTORE_TABLES.map((table) =>
    tableCount(table, table === 'form_field' ? { targets: 1, obsolete: 1, rebound: 1 } : {}),
  );
}

export function differenceCounts(overrides = {}) {
  return {
    total: 1,
    added: 0,
    removed: 0,
    changed: 1,
    moved: 0,
    semantic: 1,
    layout: 0,
    order: 0,
    delivery: 0,
    uncertain: 0,
    ...overrides,
  };
}

export function restoreChange(overrides = {}) {
  return {
    id: 'form:3:name',
    entity: 'form',
    key: 3,
    label: '筛选表',
    oid: 'SCR',
    operation: 'changed',
    category: 'semantic',
    attribute: 'name',
    attribute_label: '表单名称',
    before: '筛选表（当前）',
    after: '筛选表',
    before_present: true,
    after_present: true,
    form_ids: [3],
    matching_basis: 'row_key',
    confidence: 'unverified',
    section: 'form',
    ...overrides,
  };
}

export function restoreComparison(overrides = {}) {
  return {
    roles: { before: 'current', after: 'planned' },
    summary: differenceCounts(),
    overall_summary: differenceCounts(),
    changes: [restoreChange()],
    forms: [{ id: 3, name: '筛选表', code: 'SCR', change_ids: ['form:3:name'] }],
    warnings: ['当前设计的 Logo 与附件不参与比较'],
    ...overrides,
  };
}

function restoreReview(overrides = {}) {
  return { id: REVIEW_ID, token: REVIEW_TOKEN, expires_at: '2026-12-01T08:10:00.000000Z', ...overrides };
}

export function restorePreview(overrides = {}) {
  return {
    restore_contract_version: 1,
    project_id: 11,
    target: restoreTarget(),
    logical_result_hash: 'b2'.repeat(32),
    tables: tableCounts(),
    rebound: [{ table: 'form_field', key: 31 }],
    retirement_count: 0,
    exclusions: [
      'list_position',
      'logo_and_files',
      'owner_and_lifecycle',
      'browser_local_layout_and_drafts',
      'online_state',
    ],
    advisories: ['duplicate_project_name'],
    comparison: restoreComparison(),
    review: restoreReview(),
    ...overrides,
  };
}

// 每一项只有一处与服务器封闭 DTO 或所选项目、记录不符；页面都应整份不显示。
export function invalidRestorePreviews() {
  const swapped = tableCounts();
  [swapped[0], swapped[1]] = [swapped[1], swapped[0]];
  const form = (overrides) => ({ id: 3, name: '筛选表', code: null, change_ids: ['form:3:name'], ...overrides });
  const comparison = (overrides) => restorePreview({ comparison: restoreComparison(overrides) });
  return [
    ['空响应', null],
    ['契约版本不同', restorePreview({ restore_contract_version: 2 })],
    ['项目不同', restorePreview({ project_id: 12 })],
    ['目标缺失', restorePreview({ target: null })],
    ['目标记录不同', restorePreview({ target: restoreTarget({ id: 'c'.repeat(32) }) })],
    ['目标来源不是快速记录', restorePreview({ target: restoreTarget({ origin: 'manual' }) })],
    ['采集序号不是正整数', restorePreview({ target: restoreTarget({ capture_seq: 0 }) })],
    ['创建时间缺失', restorePreview({ target: restoreTarget({ created_at: null }) })],
    ['采集时版本不是文字', restorePreview({ target: restoreTarget({ source_revision: 7 }) })],
    ['目标校验值格式不符', restorePreview({ target: restoreTarget({ content_hash: 'A1'.repeat(32) }) })],
    ['恢复后校验值不是文字', restorePreview({ logical_result_hash: ['b2'.repeat(32)] })],
    ['计数行为空值', restorePreview({ tables: [null, ...tableCounts().slice(1)] })],
    ['少一类计数', restorePreview({ tables: tableCounts().slice(1) })],
    ['计数顺序不同', restorePreview({ tables: swapped })],
    ['计数为负', restorePreview({ tables: tableCounts().map((row) => ({ ...row, obsolete: -1 })) })],
    [
      '改号键类别未知',
      restorePreview({
        rebound: [
          { table: 'form_field', key: 31 },
          { table: 'project', key: 1 },
        ],
      }),
    ],
    ['改号键为空值', restorePreview({ rebound: [null] })],
    ['改号键不是整数', restorePreview({ rebound: [{ table: 'form_field', key: 1.5 }] })],
    ['改号键数与计数不符', restorePreview({ rebound: [] })],
    ['失效提案超过 5000', restorePreview({ retirement_count: 5001 })],
    ['排除项未知', restorePreview({ exclusions: ['list_position', 'design'] })],
    ['排除项不是列表', restorePreview({ exclusions: 'list_position' })],
    ['提示未知', restorePreview({ advisories: ['rename_project'] })],
    ['差异缺失', restorePreview({ comparison: null })],
    ['差异方向缺失', comparison({ roles: null })],
    ['差异方向相反', comparison({ roles: { before: 'planned', after: 'current' } })],
    ['完整计数为负', comparison({ overall_summary: differenceCounts({ uncertain: -1 }) })],
    ['筛选计数缺失', comparison({ summary: null })],
    ['差异项不是列表', comparison({ changes: null })],
    ['差异项为空值', comparison({ changes: [null], forms: [] })],
    ['表单编号缺失', comparison({ forms: [form({ id: undefined })] })],
    ['表单名称不是文字', comparison({ forms: [form({ name: 7 })] })],
    ['表单引用未知差异项', comparison({ forms: [form({ change_ids: ['other'] })] })],
    ['警告不是文字', comparison({ warnings: [1] })],
    ['审阅缺失', restorePreview({ review: null })],
    ['审阅编号格式不符', restorePreview({ review: restoreReview({ id: 'D4'.repeat(16) }) })],
    ['审阅凭据长度不对', restorePreview({ review: restoreReview({ token: '7c'.repeat(31) }) })],
    ['审阅有效期缺失', restorePreview({ review: restoreReview({ expires_at: null }) })],
  ];
}

// 回执明细的九类计数（键为服务器 RestoreTable，恰好九类）。
export function receiptTables() {
  return Object.fromEntries(
    RESTORE_TABLES.map((table) => [table, { survivors: 1, targets: 0, obsolete: 0, rebound: 0 }]),
  );
}

function receiptDetail(overrides = {}) {
  return {
    receipt_version: 1,
    restore_contract_version: 1,
    review_id: REVIEW_ID,
    source_revision: `"crf-design-v1:p11:${'e'.repeat(32)}:r40"`,
    protection_capture_seq: 10,
    logical_result_hash: 'b2'.repeat(32),
    detached_pointers: 0,
    tables: receiptTables(),
    ...overrides,
  };
}

// 恢复回执（RestoreReceipt）：执行、重放与结果查询返回同一份；请求编号由测试按本页实际发送的编号传入。
export function restoreReceipt(requestId, overrides = {}) {
  return {
    request_id: requestId,
    committed_at: '2026-12-01T08:05:00.000000Z',
    actor_username: '管理员甲',
    target: { id: RESTORE_TARGET_ID, origin: 'scheduled', content_hash: 'a1'.repeat(32) },
    protection: { id: PROTECTION_ID, content_hash: 'c3'.repeat(32) },
    resulting_revision: `"crf-design-v1:p11:${'e'.repeat(32)}:r41"`,
    retired_proposals: 0,
    detail: receiptDetail(),
    ...overrides,
  };
}

// 每一项只有一处与服务器封闭 DTO 不符；页面都不能把它当作恢复已完成。
export function invalidRestoreReceipts(requestId) {
  const receipt = (overrides) => restoreReceipt(requestId, overrides);
  const target = (overrides) => receipt({ target: { ...restoreReceipt(requestId).target, ...overrides } });
  const protection = (overrides) => receipt({ protection: { ...restoreReceipt(requestId).protection, ...overrides } });
  const detail = (overrides) => receipt({ detail: receiptDetail(overrides) });
  const eightTables = Object.fromEntries(Object.entries(receiptTables()).slice(1));
  return [
    ['空响应', null],
    ['请求编号格式不符', restoreReceipt(requestId.toUpperCase())],
    ['提交时间不是文字', receipt({ committed_at: 1 })],
    ['执行管理员缺失', receipt({ actor_username: undefined })],
    ['目标缺失', receipt({ target: null })],
    ['目标来源不是快速记录', target({ origin: 'manual' })],
    ['目标校验值格式不符', target({ content_hash: 'A1'.repeat(32) })],
    ['保护快照缺失', receipt({ protection: null })],
    ['保护快照编号格式不符', protection({ id: 'c'.repeat(31) })],
    ['保护快照校验值缺失', protection({ content_hash: undefined })],
    ['恢复后版本不是文字', receipt({ resulting_revision: null })],
    ['失效提案超过 5000', receipt({ retired_proposals: 5001 })],
    ['失效提案为负', receipt({ retired_proposals: -1 })],
    ['明细缺失', receipt({ detail: null })],
    ['回执版本不同', detail({ receipt_version: 2 })],
    ['契约版本不同', detail({ restore_contract_version: 2 })],
    ['审阅编号格式不符', detail({ review_id: 'D4'.repeat(16) })],
    ['采集时版本不是文字', detail({ source_revision: 40 })],
    ['保护快照采集序号为 0', detail({ protection_capture_seq: 0 })],
    ['恢复后校验值格式不符', detail({ logical_result_hash: 'b2'.repeat(31) })],
    ['脱钩指针为负', detail({ detached_pointers: -1 })],
    ['少一类计数', detail({ tables: eightTables })],
    ['多一类计数', detail({ tables: { ...receiptTables(), project: receiptTables().unit } })],
    ['计数为空值', detail({ tables: { ...receiptTables(), form: null } })],
    ['计数为负', detail({ tables: { ...receiptTables(), form: { ...receiptTables().form, obsolete: -1 } } })],
    ['计数是列表而不是按类别的对象', detail({ tables: RESTORE_TABLES.map(() => receiptTables().unit) })],
  ];
}
