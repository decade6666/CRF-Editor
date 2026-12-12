import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as labels from '../src/composables/quickHistoryLabels.js';
import * as fixtures from './component/quickRestoreFixtures.js';

const MAX_TEXT = '9,007,199,254,740,991';

describe('快速历史状态与策略的展示规则', () => {
  it('代码标签不可变且与服务器的封闭代码集一致', () => {
    const sets = {
      QUICK_CAPTURE_LABELS: [
        'captured',
        'unchanged',
        'checked',
        'skipped_busy',
        'skipped_recycled',
        'skipped_unowned',
        'skipped_changed',
        'deadline_exceeded',
        'failed_limit',
        'failed_invalid',
        'failed_storage',
        'failed_internal',
      ],
      QUICK_CLEANUP_LABELS: ['cleanup_complete', 'cleanup_partial', 'cleanup_suspended', 'limits_unmet'],
      QUICK_CLEANUP_REASON_LABELS: [
        'changed',
        'cleanup_failed',
        'deadline_exceeded',
        'latest_unusable',
        'safety_unconfigured',
        'accounting_unavailable',
      ],
      QUICK_ROUND_LABELS: ['disabled', 'completed', 'stopped', 'failed_internal'],
      QUICK_LIFECYCLE_LABELS: ['active', 'recycled', 'unowned'],
      QUICK_VERIFICATION_LABELS: ['not_checked', 'valid', 'unusable'],
      QUICK_EXCLUSION_LABELS: ['disabled', 'unowned', 'safety_unconfigured', 'accounting_unavailable'],
    };
    for (const [name, codes] of Object.entries(sets)) {
      assert.ok(Object.isFrozen(labels[name]), name);
      assert.deepEqual(Object.keys(labels[name]).sort(), [...codes].sort(), name);
      assert.ok(
        Object.values(labels[name]).every((text) => typeof text === 'string' && text.length > 0),
        name,
      );
    }
  });

  it('空值显示无记录，未知代码保留原文显示为其他，不当作成功', () => {
    assert.equal(labels.codeLabel(labels.QUICK_CAPTURE_LABELS, null), '无记录');
    assert.equal(labels.codeLabel(labels.QUICK_CAPTURE_LABELS, undefined), '无记录');
    assert.equal(labels.codeLabel(labels.QUICK_CLEANUP_LABELS, null, '不适用'), '不适用');
    assert.equal(labels.codeLabel(labels.QUICK_CAPTURE_LABELS, 'future_code'), '其他（future_code）');
    assert.equal(labels.codeLabel(labels.QUICK_CAPTURE_LABELS, 'toString'), '其他（toString）');
    assert.equal(labels.codeLabel(labels.QUICK_CAPTURE_LABELS, 'captured'), labels.QUICK_CAPTURE_LABELS.captured);
  });

  for (const [bytes, exact, megabytes] of [
    [0, '0 字节', '0 MB'],
    [1, '1 字节', '0.000001 MB'],
    [999_999, '999,999 字节', '0.999999 MB'],
    [1_000_000, '1,000,000 字节', '1 MB'],
    [1_234_567, '1,234,567 字节', '1.234567 MB'],
    [500_000_000, '500,000,000 字节', '500 MB'],
    [Number.MAX_SAFE_INTEGER, `${MAX_TEXT} 字节`, '9,007,199,254.740991 MB'],
  ]) {
    it(`容量按精确字节和十进制 MB 展示：${bytes}`, () => {
      assert.equal(labels.formatExactBytes(bytes), exact);
      assert.equal(labels.formatDecimalMegabytes(bytes), megabytes);
      assert.equal(labels.formatQuotaBytes(bytes), `${exact}（${megabytes}）`);
    });
  }

  it('无效或缺失的字节数不伪造数值', () => {
    for (const value of [-1, 1.5, Number.MAX_SAFE_INTEGER + 1, '12', Number.NaN]) {
      assert.equal(labels.formatExactBytes(value), '无效数值', String(value));
      assert.equal(labels.formatDecimalMegabytes(value), '无效数值', String(value));
      assert.equal(labels.formatQuotaBytes(value), '无效数值', String(value));
    }
    assert.equal(labels.formatQuotaBytes(null), '不适用');
    assert.equal(labels.formatQuotaBytes(undefined), '不适用');
  });

  it('策略整数只接受 1 到 2^53−1 的十进制整数', () => {
    assert.equal(labels.MAX_POLICY_INTEGER, Number.MAX_SAFE_INTEGER);
    assert.deepEqual(labels.readPolicyInteger(''), { value: null, error: '' });
    assert.deepEqual(labels.readPolicyInteger('   '), { value: null, error: '' });
    assert.deepEqual(labels.readPolicyInteger(' 30 '), { value: 30, error: '' });
    assert.deepEqual(labels.readPolicyInteger(String(Number.MAX_SAFE_INTEGER)), {
      value: Number.MAX_SAFE_INTEGER,
      error: '',
    });
    for (const text of ['0', '-1', '1.5', '1e3', '007', '9007199254740992', 'abc', '１２']) {
      const result = labels.readPolicyInteger(text);
      assert.equal(result.value, null, text);
      assert.ok(result.error.includes(`1 到 ${MAX_TEXT}`), text);
    }
  });

  it('策略表单从服务器策略填入并生成完整请求体', () => {
    const form = labels.policyForm({
      age: { enabled: true, days: 7 },
      size: { enabled: false, bytes: null },
      interval_seconds: 300,
    });
    assert.deepEqual(form, { ageEnabled: true, ageDays: '7', sizeEnabled: false, sizeBytes: '' });
    assert.deepEqual(labels.buildPolicyBody(form), {
      body: { age: { enabled: true, days: 7 }, size: { enabled: false, bytes: null } },
      errors: [],
    });
    assert.deepEqual(labels.buildPolicyBody({ ...form, sizeBytes: '500000000' }).body.size, {
      enabled: false,
      bytes: 500000000,
    });
    assert.deepEqual(labels.buildPolicyBody({ ...form, sizeEnabled: true, sizeBytes: '500000000' }).body.size, {
      enabled: true,
      bytes: 500000000,
    });
  });

  it('不完整或越界的策略不生成请求体，关闭的规则也必须保留合法天数', () => {
    const base = { ageEnabled: true, ageDays: '7', sizeEnabled: false, sizeBytes: '' };
    for (const [patch, keyword] of [
      [{ ageDays: '' }, '保留天数'],
      [{ ageDays: '0' }, '保留天数'],
      [{ ageEnabled: false, ageDays: '' }, '保留天数'],
      [{ sizeEnabled: true, sizeBytes: '' }, '存储上限'],
      [{ sizeBytes: '1.5' }, '存储上限'],
    ]) {
      const result = labels.buildPolicyBody({ ...base, ...patch });
      assert.equal(result.body, null, JSON.stringify(patch));
      assert.ok(
        result.errors.some((text) => text.includes(keyword)),
        JSON.stringify(patch),
      );
    }
  });

  it('只接受与服务器契约一致的策略响应，并能比较是否为同一策略', () => {
    const valid = {
      age: { enabled: false, days: 1 },
      size: { enabled: true, bytes: Number.MAX_SAFE_INTEGER },
      interval_seconds: 300,
    };
    assert.equal(labels.isPolicyResponse(valid), true);
    for (const value of [
      null,
      [],
      {},
      { ...valid, interval_seconds: 60 },
      { ...valid, age: { enabled: 'true', days: 1 } },
      { ...valid, age: { enabled: true, days: 0 } },
      { ...valid, size: { enabled: true, bytes: null } },
      { ...valid, size: { enabled: false, bytes: 1.5 } },
    ]) {
      assert.equal(labels.isPolicyResponse(value), false, JSON.stringify(value));
    }
    assert.equal(labels.samePolicy(valid, { age: { enabled: false, days: 1 }, size: valid.size }), true);
    assert.equal(labels.samePolicy(valid, { age: { enabled: true, days: 1 }, size: valid.size }), false);
    assert.equal(labels.samePolicy(valid, { age: valid.age, size: { enabled: true, bytes: 1 } }), false);
  });

  it('只有收紧保留条件或缺少比较基准时才需要额外确认', () => {
    const current = { age: { enabled: true, days: 7 }, size: { enabled: false, bytes: null } };
    const sized = { ...current, size: { enabled: true, bytes: 100 } };
    assert.equal(labels.policyTightens(current, current), false);
    assert.equal(labels.policyTightens(current, { ...current, age: { enabled: true, days: 30 } }), false);
    assert.equal(labels.policyTightens(current, { ...current, age: { enabled: false, days: 7 } }), false);
    assert.equal(labels.policyTightens(current, { ...current, age: { enabled: true, days: 6 } }), true);
    assert.equal(labels.policyTightens(current, { ...current, size: { enabled: true, bytes: 10 } }), true);
    assert.equal(labels.policyTightens(sized, { ...sized, size: { enabled: true, bytes: 99 } }), true);
    assert.equal(labels.policyTightens(sized, { ...sized, size: { enabled: true, bytes: 101 } }), false);
    assert.equal(labels.policyTightens({ ...current, age: { enabled: false, days: 30 } }, current), true);
    assert.equal(labels.policyTightens(null, current), true);
  });

  it('策略摘要说明每项规则是否生效，关闭时保存的数值不生效', () => {
    assert.deepEqual(
      labels.describePolicy({
        age: { enabled: true, days: 7 },
        size: { enabled: false, bytes: null },
        interval_seconds: 300,
      }),
      ['按天数清理：已开启，保留最近 7 天', '按容量清理：已关闭', '检查间隔：300 秒（固定）'],
    );
    assert.deepEqual(
      labels.describePolicy({
        age: { enabled: false, days: 30 },
        size: { enabled: true, bytes: 500000000 },
        interval_seconds: 300,
      }),
      [
        '按天数清理：已关闭；保存的 30 天不生效',
        '按容量清理：已开启，每个项目的定时快照存储上限 500,000,000 字节（500 MB）',
        '检查间隔：300 秒（固定）',
      ],
    );
    assert.equal(
      labels.describePolicy({
        age: { enabled: true, days: 7 },
        size: { enabled: false, bytes: 1000000 },
        interval_seconds: 300,
      })[1],
      '按容量清理：已关闭；保存的存储上限 1,000,000 字节（1 MB）不生效',
    );
  });

  it('写入前的变化包括设计与项目状态，不只说成设计变化', () => {
    assert.match(labels.QUICK_CAPTURE_LABELS.skipped_changed, /设计或状态/);
    assert.match(labels.QUICK_CLEANUP_REASON_LABELS.changed, /设计或状态/);
  });

  it('规则满足情况区分不适用、已满足和未满足', () => {
    assert.equal(labels.describeUnmet(null), '不适用（规则未开启）');
    assert.equal(labels.describeUnmet(false), '已满足');
    assert.equal(labels.describeUnmet(true), '未满足');
  });

  it('来源统计使用精确字节，未启用天数规则时超龄数显示不适用', () => {
    assert.equal(
      labels.describeOrigin({ count: 2, stored_bytes: 1000, expanded_bytes: 2500000, past_age_count: null }),
      '2 条 · 存储 1,000 字节（0.001 MB） · 展开 2,500,000 字节（2.5 MB） · 超出保留天数：不适用',
    );
    assert.equal(
      labels.describeOrigin({ count: 0, stored_bytes: 0, expanded_bytes: 0, past_age_count: 0 }),
      '0 条 · 存储 0 字节（0 MB） · 展开 0 字节（0 MB） · 超出保留天数：0 条',
    );
  });

  it('状态卡与清理预估只通过统一 API 读取和保存策略，不写浏览器存储或渲染 HTML', () => {
    const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
    const composable = read('../src/composables/useQuickHistoryControls.js');
    const source = [
      read('../src/composables/quickHistoryLabels.js'),
      composable,
      read('../src/components/QuickHistoryControls.vue'),
      read('../src/components/QuickCleanupPreview.vue'),
    ].join('\n');
    assert.doesNotMatch(source, /v-html|\bfetch\s*\(|localStorage|sessionStorage|api\.(post|patch|del)\(/);
    assert.match(composable, /api\.get\(/);
    assert.match(composable, /api\.put\(/);
  });
});

describe('恢复回执的展示规则', () => {
  const receipt = (overrides = {}) => ({
    request_id: '1'.repeat(32),
    committed_at: '2026-12-01T08:00:00.000000Z',
    actor_username: 'admin',
    target: { id: 'b'.repeat(32), origin: 'scheduled', content_hash: 'a1'.repeat(32) },
    protection: { id: 'c'.repeat(32), retained: true },
    resulting_revision: `"crf-design-v1:p11:${'e'.repeat(32)}:r42"`,
    retired_proposals: 0,
    ...overrides,
  });

  it('只接受与服务器封闭结构一致的回执条目', () => {
    assert.equal(labels.isRestoreReceiptItem(receipt()), true);
    const protectionTarget = receipt({ target: { ...receipt().target, origin: 'restore_protection' } });
    assert.equal(labels.isRestoreReceiptItem(protectionTarget), true);
    const invalid = [
      null,
      receipt({ request_id: 'A'.repeat(32) }),
      receipt({ request_id: ['1'.repeat(32)] }),
      receipt({ committed_at: null }),
      receipt({ actor_username: 7 }),
      receipt({ target: null }),
      receipt({ target: { ...receipt().target, id: 'B'.repeat(32) } }),
      receipt({ target: { ...receipt().target, origin: 'manual' } }),
      receipt({ target: { ...receipt().target, content_hash: 'z'.repeat(64) } }),
      receipt({ protection: null }),
      receipt({ protection: { id: 'c'.repeat(31), retained: true } }),
      receipt({ protection: { id: 'c'.repeat(32), retained: 'yes' } }),
      receipt({ resulting_revision: null }),
      receipt({ retired_proposals: -1 }),
      receipt({ retired_proposals: 1.5 }),
    ];
    for (const item of invalid) assert.equal(labels.isRestoreReceiptItem(item), false);
  });

  it('校验值和恢复后版本按固定规则缩短，无法识别的版本原样显示', () => {
    assert.equal(labels.shortDigest('a1'.repeat(32)), 'a1a1a1a1a1a1');
    assert.equal(labels.shortRevision(`"crf-design-v1:p11:${'e'.repeat(32)}:r42"`), 'r42 · eeeeeeee…');
    assert.equal(labels.shortRevision('opaque-tag'), 'opaque-tag');
  });

  it('回执代码只读：不使用 v-html、浏览器存储、令牌或写请求', () => {
    const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
    const source = [
      read('../src/composables/useQuickRestoreReceipts.js'),
      read('../src/components/QuickRestoreReceipts.vue'),
    ].join('\n');
    assert.doesNotMatch(source, /v-html|\bfetch\s*\(|localStorage|sessionStorage|token|api\.(post|put|patch|del)\(/);
    assert.match(source, /api\.get\(/);
  });
});

describe('恢复预览与过期提案作废的展示规则', () => {
  const TABLES = fixtures.RESTORE_TABLES;
  const scope = fixtures.PREVIEW_SCOPE;
  const preview = fixtures.restorePreview;

  it('表名、排除项与提示的标签与服务器封闭代码集一致且不可变', () => {
    const schema = readFileSync(new URL('../../backend/src/schemas/design_quick_restore.py', import.meta.url), 'utf8');
    const literal = (name) =>
      [...schema.match(new RegExp(`${name} = Literal\\[([^\\]]*)\\]`))[1].matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    assert.deepEqual(literal('RestoreTable'), TABLES);
    assert.deepEqual(labels.RESTORE_TABLES, TABLES);
    assert.deepEqual(Object.keys(labels.RESTORE_TABLE_LABELS), TABLES);
    assert.deepEqual(Object.keys(labels.RESTORE_EXCLUSION_LABELS), literal('RestoreExclusion'));
    assert.match(schema, /advisories: list\[Literal\["duplicate_project_name"\]\]/);
    assert.deepEqual(Object.keys(labels.RESTORE_ADVISORY_LABELS), ['duplicate_project_name']);
    const differences = readFileSync(
      new URL('../../backend/src/schemas/design_comparison.py', import.meta.url),
      'utf8',
    );
    const fields = differences.match(/class DifferenceCounts\(ClosedModel\):\n((?: {4}\w+: int = 0\n)+)/)[1];
    assert.deepEqual(
      labels.DIFFERENCE_COUNT_KEYS,
      [...fields.matchAll(/(\w+): int/g)].map((m) => m[1]),
    );
    for (const map of [
      labels.RESTORE_TABLES,
      labels.RESTORE_TABLE_LABELS,
      labels.RESTORE_EXCLUSION_LABELS,
      labels.RESTORE_ADVISORY_LABELS,
      labels.DIFFERENCE_COUNT_KEYS,
    ])
      assert.ok(Object.isFrozen(map));
  });

  it('只接受与所选项目和记录一致的完整预览', () => {
    assert.equal(labels.isRestorePreview(preview(), scope), true);
    const protection = preview({ target: fixtures.restoreTarget({ origin: 'restore_protection' }), advisories: [] });
    assert.equal(labels.isRestorePreview(protection, scope), true);
    const empty = preview({
      tables: TABLES.map((table) => fixtures.tableCount(table)),
      rebound: [],
      comparison: fixtures.restoreComparison({
        summary: fixtures.differenceCounts({ total: 0, changed: 0, semantic: 0 }),
        changes: [],
        forms: [],
      }),
    });
    assert.equal(labels.isRestorePreview(empty, scope), true);
    for (const [name, item] of fixtures.invalidRestorePreviews())
      assert.equal(labels.isRestorePreview(item, scope), false, name);
  });

  it('预览失败按状态与服务器代码分类，每类都写明下一步且不自动重试', () => {
    const refusal = (status, code, message = '服务器说明') => labels.describePreviewRefusal({ status, code, message });
    assert.equal(refusal(401).kind, 'access');
    assert.equal(refusal(403).kind, 'access');
    const proposals = refusal(413, 'RESTORE_PROPOSAL_LIMIT_EXCEEDED');
    assert.equal(proposals.kind, 'proposals');
    assert.match(proposals.message, /^服务器说明。.*包括尚未过期的.*过期超过 2 小时/);
    const tooLarge = refusal(413, 'COMPARISON_LIMIT_EXCEEDED');
    assert.equal(tooLarge.kind, 'too_large');
    assert.match(tooLarge.message, /20,000 项.*8 MiB.*没有强制恢复的途径/);
    // 上限同时取决于当前设计：写明「目前」不能恢复，而不是这条记录永远不能恢复。
    assert.match(tooLarge.message, /，目前不能恢复这条记录；/);
    const missing = refusal(404, 'QUICK_SNAPSHOT_NOT_FOUND');
    assert.equal(missing.kind, 'target_missing');
    assert.match(missing.message, /^服务器说明。.*重新读取当前页列表/);
    assert.deepEqual(refusal(404), { kind: 'project_missing', message: '项目不存在或已进入回收站，不能预览恢复。' });
    const cannot = [
      [413, 'SNAPSHOT_LIMIT_EXCEEDED'],
      [422, 'RESTORE_PLAN_INVALID'],
      [422, 'SNAPSHOT_INVALID'],
      [409, 'SNAPSHOT_SCHEMA_UNSUPPORTED'],
      [500, 'RESTORE_SCHEMA_UNSUPPORTED'],
      [500, 'BASELINE_INTEGRITY_FAILED'],
    ];
    for (const [status, code] of cannot)
      assert.deepEqual(refusal(status, code), {
        kind: 'cannot_restore',
        message: '服务器说明。原因不是暂时繁忙，页面不会自动重试，也没有强制恢复的途径。',
      });
    for (const code of ['RESTORE_REVIEW_STALE', 'BASELINE_BUSY', 'RESTORE_REVIEW_LIMIT_EXCEEDED'])
      assert.deepEqual(refusal(409, code), { kind: 'retry_later', message: '服务器说明。页面不会自动重试。' });
    // 服务器的“审阅结果未确认”已写明未返回凭据并要求重新预览：原样显示，不重复前缀。
    assert.deepEqual(refusal(500, 'RESTORE_REVIEW_FAILED'), { kind: 'not_pinned', message: '服务器说明。' });
    for (const [status, code] of [
      [500, undefined],
      [502, undefined],
      [422, undefined],
      [413, 'BASELINE_LIMIT_EXCEEDED'],
    ])
      assert.deepEqual(refusal(status, code), {
        kind: 'not_pinned',
        message: '恢复预览未完成，未取得审阅凭据：服务器说明。页面不会自动重试，请重新预览。',
      });
    const transport = labels.describePreviewRefusal(new TypeError('Failed to fetch'));
    assert.equal(transport.kind, 'not_pinned');
    assert.match(transport.message, /未取得审阅凭据：连接中断或无法读取服务器响应。/);
  });

  it('恢复会使全部待失效提案失效；0 条时写明没有这类提案', () => {
    assert.equal(
      labels.restoreRetirementText(3),
      '按此审阅恢复时，将使项目中全部 3 条待审批或已批准、尚未应用的 Agent 共享定义变更提案失效（含未过期的），它们在 Agent 授权中显示为已拒绝。',
    );
    assert.equal(
      labels.restoreRetirementText(0),
      '项目中目前没有待审批或已批准、尚未应用的 Agent 共享定义变更提案；按此审阅恢复不会使提案失效。',
    );
  });

  it('作废结果只接受服务器的计数范围，5001 读作超过 5000', () => {
    const result = (overrides = {}) => ({ retired: 5000, remaining: 5001, proposal_count: 5001, ...overrides });
    assert.equal(labels.isRetirementResult(result()), true);
    assert.equal(labels.isRetirementResult(result({ retired: 0, remaining: 0, proposal_count: 0 })), true);
    for (const item of [
      null,
      result({ retired: 5001 }),
      result({ retired: -1 }),
      result({ remaining: 5002 }),
      result({ remaining: 3, proposal_count: 2 }),
      result({ proposal_count: 1.5 }),
      result({ proposal_count: '1' }),
    ])
      assert.equal(labels.isRetirementResult(item), false);
    assert.equal(labels.proposalCountText(5001), '超过 5000 条');
    assert.equal(labels.proposalCountText(5000), '5000 条');
  });

  it('数量上限、作废批量、作废宽限与审阅时限按服务器常量校验和显示', () => {
    const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
    const previewService = read('../../backend/src/services/design_restore_preview_service.py');
    const retirementService = read('../../backend/src/services/design_proposal_retirement_service.py');
    const constant = (source, pattern) => Number(source.match(pattern)[1]);
    const reviewSeconds = constant(previewService, /^REVIEW_SECONDS = (\d+)$/m);
    const limit = constant(previewService, /^MAX_RETIRABLE_PROPOSALS = (\d+)$/m);
    const batch = constant(retirementService, /^RETIREMENT_BATCH = (\d+)$/m);
    const marginHours = constant(retirementService, /^RETIREMENT_MARGIN = timedelta\(hours=(\d+)\)$/m);
    assert.match(retirementService, /^COUNT_CAP = MAX_RETIRABLE_PROPOSALS \+ 1$/m);
    const cap = limit + 1;
    // 校验边界：本次作废至多一批；两项剩余计数至多读到上限加一；预览的待失效数不超过上限。
    const result = (overrides = {}) => ({ retired: batch, remaining: cap, proposal_count: cap, ...overrides });
    assert.equal(labels.isRetirementResult(result()), true);
    for (const overrides of [{ retired: batch + 1 }, { remaining: cap + 1 }, { proposal_count: cap + 1 }])
      assert.equal(labels.isRetirementResult(result(overrides)), false, JSON.stringify(overrides));
    assert.equal(labels.isRestorePreview(preview({ retirement_count: limit }), scope), true);
    assert.equal(labels.isRestorePreview(preview({ retirement_count: limit + 1 }), scope), false);
    assert.equal(labels.proposalCountText(cap), `超过 ${limit} 条`);
    assert.equal(labels.describeRetirement(result({ remaining: 0, proposal_count: limit })).next, 'repreview');
    assert.equal(labels.describeRetirement(result({ remaining: 0 })).next, 'blocked');
    // 恢复相关文案中的每一处时限、批量与上限数字都与服务器一致（不只第一处）。
    const refusal = labels.describePreviewRefusal({
      status: 413,
      code: 'RESTORE_PROPOSAL_LIMIT_EXCEEDED',
      message: '说明',
    });
    const steps = [result(), result({ remaining: 0, proposal_count: limit }), result({ remaining: 0 })].flatMap(
      (value) => labels.describeRetirement(value).lines,
    );
    const applyRefusal = labels.describeApplyFailure(
      { status: 413, code: 'RESTORE_PROPOSAL_LIMIT_EXCEEDED', message: '说明' },
      { attempt: 1 },
    );
    const composable = read('../src/composables/useQuickRestoreReview.js');
    const dialog = read('../src/components/QuickRestoreReviewDialog.vue');
    const texts = [refusal.message, applyRefusal.message, ...steps, composable, dialog].join('\n');
    for (const [pattern, expected] of [
      [/(\d+) 小时/g, marginHours],
      [/每次最多(?:处理)? (\d+)\s+条/g, batch],
      [/(?:一次最多|超过) (\d+) 条/g, limit],
    ]) {
      const found = [...texts.matchAll(pattern)].map((match) => Number(match[1]));
      assert.ok(found.length > 0, String(pattern));
      assert.deepEqual([...new Set(found)], [expected], String(pattern));
    }
    assert.match(dialog, new RegExp(`这次审阅约 ${reviewSeconds / 60} 分钟内有效`));
  });

  it('作废后写明本次数量、剩余数量和下一步：重新预览、再次作废或仍被阻止', () => {
    assert.deepEqual(labels.describeRetirement({ retired: 5000, remaining: 5001, proposal_count: 5001 }), {
      next: 'again',
      lines: [
        '本次作废 5000 条。',
        '过期超过 2 小时、仍待作废的提案：超过 5000 条；项目中待失效的提案（含未过期的）：超过 5000 条。',
        '可以再次作废（每次最多 5000 条），不会自动执行。',
      ],
    });
    const blocked = labels.describeRetirement({ retired: 0, remaining: 0, proposal_count: 5001 });
    assert.equal(blocked.next, 'blocked');
    // 项目负责人只能拒绝仍待审批、未过期且基线未失效的提案（agent_access_service.decide_change），文案写明这些条件。
    assert.equal(
      blocked.lines[2],
      '恢复仍被阻止：其余提案尚未过期或过期不足 2 小时，本页不能作废；可等它们过期超过 2 小时后再作废。' +
        '其中仍待审批、尚未过期且生成后项目内容没有变化的提案，也可由项目负责人在 Agent 授权中拒绝。',
    );
    // 待失效总数不超过 5000 时恢复预览不再被阻止，优先提示重新预览，即使仍有可作废的提案。
    const ready = labels.describeRetirement({ retired: 12, remaining: 3, proposal_count: 4990 });
    assert.equal(ready.next, 'repreview');
    assert.equal(ready.lines[1], '过期超过 2 小时、仍待作废的提案：3 条；项目中待失效的提案（含未过期的）：4990 条。');
    assert.equal(ready.lines[2], '待失效的提案已不超过 5000 条，可以重新预览恢复。');
  });

  it('作废失败按服务器结果说明是否已写入，从不自动重试', () => {
    const text = (status, code) => labels.retirementFailureText({ status, code, message: '服务器说明' });
    assert.equal(text(409, 'BASELINE_BUSY'), '服务器说明。未作废任何提案；页面不会自动重试。');
    assert.equal(text(404), '项目不存在或已进入回收站，未作废提案。');
    assert.equal(text(500, 'PROPOSAL_RETIREMENT_FAILED'), '服务器说明。页面不会自动重试。');
    assert.equal(text(422), '作废请求被拒绝，未作废提案：服务器说明。');
    assert.equal(text(502), '作废结果未确认（服务器说明）；页面不会自动重试，可再次执行以查看剩余数量。');
    assert.equal(
      labels.retirementFailureText(new TypeError('Failed to fetch')),
      '作废结果未确认（连接中断或无法读取服务器响应）；页面不会自动重试，可再次执行以查看剩余数量。',
    );
    // 网关返回空响应体时 useApi 的错误说明为空字符串：仍按 HTTP 结果分类，以「请求失败」代替说明。
    assert.equal(
      labels.retirementFailureText({ status: 502, message: '' }),
      '作废结果未确认（请求失败）；页面不会自动重试，可再次执行以查看剩余数量。',
    );
    assert.equal(
      labels.describePreviewRefusal({ status: 502, message: '' }).message,
      '恢复预览未完成，未取得审阅凭据：请求失败。页面不会自动重试，请重新预览。',
    );
  });

  it('恢复代码只调用预览、作废、执行与结果查询接口，凭据只在闭包中，不进入状态、存储、日志或 HTML', () => {
    const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
    const composable = read('../src/composables/useQuickRestoreReview.js');
    const views = [
      read('../src/components/QuickRestoreReviewDialog.vue'),
      read('../src/components/DesignComparisonGroups.vue'),
    ];
    const source = [composable, ...views].join('\n');
    assert.doesNotMatch(
      source,
      /v-html|\bfetch\s*\(|XMLHttpRequest|sendBeacon|\bWebSocket\b|\bEventSource\b|localStorage|sessionStorage|console\./,
    );
    // 组合函数是唯一的请求方：恰好一处 useApi 引入（只取 api 对象与会话代数）、三条 POST、一条结果查询 GET、
    // 一次清空读取缓存，以及唯一一处读取凭据（预览成功时放进闭包变量 held）。
    const allowed = [
      /import\s*\{\s*api\s*,\s*getApiSessionGeneration\s*\}\s*from\s*'\.\/useApi\.js';/g,
      /\bapi\.post\(\s*`\/api\/admin\/projects\/\$\{project\}\/quick-history\/\$\{row\.id\}\/restore-preview`/g,
      /\bapi\.post\(\s*`\/api\/admin\/projects\/\$\{project\}\/quick-history\/proposal-retirement`/g,
      /\bapi\.post\(\s*`\/api\/admin\/projects\/\$\{sent\.project\}\/quick-history\/\$\{sent\.targetId\}\/restore`/g,
      /\bapi\.get\(\s*`\/api\/admin\/projects\/\$\{sent\.project\}\/quick-history\/restores\/\$\{sent\.requestId\}`/g,
      /\bapi\.clearAllCache\(\);/g,
      /\bheld = \{ review_id: review\.id, token: review\.token \};/g,
    ];
    for (const pattern of allowed) assert.equal([...composable.matchAll(pattern)].length, 1, String(pattern));
    // 去掉这些之后，三个文件里不能再有 useApi 引用、api 标识符或凭据读取：别名、解构、可选链、下标、传参或其他方法都会失败。
    const rest = [allowed.reduce((text, pattern) => text.replace(pattern, ''), composable), ...views].join('\n');
    assert.doesNotMatch(rest, /useApi/);
    assert.doesNotMatch(rest, /(?<![\w$/])api(?![\w$/])/);
    assert.doesNotMatch(rest, /\.token\b|\btoken\s*[:=]|\[\s*['"`]token/);
    // 凭据闭包只在本文件内：声明一次，从不放进响应式状态、返回值或日志。
    assert.equal([...composable.matchAll(/\blet held = null;/g)].length, 1);
    assert.doesNotMatch(composable, /\.value\s*=[^;]*\bheld\b|\b(?:ref|shallowRef|reactive|computed)\([^)]*\bheld\b/);
    assert.doesNotMatch(composable.slice(composable.lastIndexOf('return {')), /\bheld\b/);
    const theme = readFileSync(new URL('../src/styles/main.css', import.meta.url), 'utf8');
    for (const color of new Set([...source.matchAll(/var\((--color-[a-z-]+)\)/g)].map((match) => match[1])))
      assert.ok(new RegExp(`${color}\\s*:`).test(theme), `缺少主题变量 ${color}`);
  });
});

describe('F9 项目行暂停解码（有限组合）', () => {
  const text = (capture, reason, recorded = true) =>
    labels.describeProjectCapture({ recorded, capture_status: capture, cleanup_reason: reason });

  it('未配置安全预算显示暂停，不显示“无记录”', () => {
    assert.match(text(null, 'safety_unconfigured'), /安全预算尚未配置/);
    assert.notEqual(text(null, 'safety_unconfigured'), '无记录');
  });

  it('配额/预留基础原因与已知后缀显示为已知暂停', () => {
    for (const reason of [
      'safety_scheduled_limit',
      'safety_scheduled_limit_latest_unusable',
      'safety_scheduled_limit_cleanup_failed',
      'safety_protection_reserve',
      'safety_protection_reserve_latest_unusable',
      'safety_protection_reserve_cleanup_failed',
    ]) {
      const decoded = text(null, reason);
      assert.match(decoded, /快照/);
      assert.doesNotMatch(decoded, /其他（/);
      assert.notEqual(decoded, '无记录');
    }
  });

  it('无暂停原因的真实状态与未知代码不被误读为暂停', () => {
    assert.equal(text('captured', null), labels.QUICK_CAPTURE_LABELS.captured);
    assert.equal(text('failed_internal', 'cleanup_failed'), labels.QUICK_CAPTURE_LABELS.failed_internal);
    assert.match(text(null, 'brand_new_reason'), /其他（brand_new_reason）/);
    // A project with no bookkeeping row at all still reads as no record, not a pause.
    assert.equal(text(null, 'safety_unconfigured', false), '尚无记录');
  });
});

describe('F9r2 实际清理原因（清理列）有限解码', () => {
  it('六个已知配额/预留基础与后缀原因都有明确说明，不显示其他', () => {
    for (const reason of [
      'safety_scheduled_limit',
      'safety_scheduled_limit_latest_unusable',
      'safety_scheduled_limit_cleanup_failed',
      'safety_protection_reserve',
      'safety_protection_reserve_latest_unusable',
      'safety_protection_reserve_cleanup_failed',
    ]) {
      const decoded = labels.describeCleanupReason(reason);
      assert.ok(decoded, reason);
      assert.doesNotMatch(decoded, /其他（/, reason);
      assert.match(decoded, /预算/, reason);
    }
  });

  it('既有原因与未知原因保持原语义，未知仍显示其他', () => {
    assert.equal(labels.describeCleanupReason('latest_unusable'), labels.QUICK_CLEANUP_REASON_LABELS.latest_unusable);
    assert.equal(labels.describeCleanupReason('cleanup_failed'), labels.QUICK_CLEANUP_REASON_LABELS.cleanup_failed);
    assert.match(labels.describeCleanupReason('mystery_reason'), /其他（mystery_reason）/);
    assert.equal(labels.describeCleanupReason(null), '无记录');
  });
});
