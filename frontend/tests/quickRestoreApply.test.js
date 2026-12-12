// C6 S4c-2b：执行恢复的回执校验、结果分类与项目字段名（纯函数）；错误代码、状态与字段从后端源码读取核对。
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as labels from '../src/composables/quickHistoryLabels.js';
import {
  PROTECTION_ID,
  RESTORE_TARGET_ID,
  REVIEW_ID,
  invalidRestoreReceipts,
  restoreReceipt,
} from './component/quickRestoreFixtures.js';

const REQUEST_ID = 'f0'.repeat(16);
const OWN = Object.freeze({ requestId: REQUEST_ID, targetId: RESTORE_TARGET_ID, reviewId: REVIEW_ID });
const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
const failure = (status, code, message = '服务器说明') => ({ status, code, message });
const classify = (status, code, attempt = 1) => labels.describeApplyFailure(failure(status, code), { attempt });

describe('恢复回执', () => {
  it('与服务器封闭 DTO 一致的回执有效；请求编号、恢复目标与审阅编号都与本次一致才是这次恢复的回执', () => {
    const own = restoreReceipt(REQUEST_ID);
    assert.equal(labels.isRestoreReceipt(own), true);
    assert.equal(labels.isOwnRestoreReceipt(own, OWN), true);
    const protectionTarget = restoreReceipt(REQUEST_ID, {
      target: { id: PROTECTION_ID, origin: 'restore_protection', content_hash: 'c3'.repeat(32) },
    });
    assert.equal(labels.isOwnRestoreReceipt(protectionTarget, { ...OWN, targetId: PROTECTION_ID }), true);
    for (const [name, value] of [
      ['请求编号不同', restoreReceipt('f1'.repeat(16))],
      ['恢复目标不同', protectionTarget],
      ['审阅编号不同', restoreReceipt(REQUEST_ID, { detail: { ...own.detail, review_id: 'd5'.repeat(16) } })],
    ]) {
      assert.equal(labels.isRestoreReceipt(value), true, name);
      assert.equal(labels.isOwnRestoreReceipt(value, OWN), false, name);
    }
  });

  it('回执任一处与服务器封闭 DTO 不符都不算恢复已完成', () => {
    for (const [name, value] of invalidRestoreReceipts(REQUEST_ID)) {
      assert.equal(labels.isRestoreReceipt(value), false, name);
      assert.equal(labels.isOwnRestoreReceipt(value, OWN), false, name);
    }
  });

  it('回执明细的计数类别与服务器 RestoreTable 一致，失效提案上限与服务器相同', () => {
    const schema = read('../../backend/src/schemas/design_quick_restore.py');
    const tables = [...schema.match(/^RestoreTable = Literal\[([\s\S]*?)\]$/m)[1].matchAll(/"([a-z_]+)"/g)].map(
      (match) => match[1],
    );
    assert.deepEqual(Object.keys(restoreReceipt(REQUEST_ID).detail.tables), tables);
    assert.deepEqual(labels.RESTORE_TABLES, tables);
    const receiptBlock = schema.match(/^class RestoreReceipt\(ClosedModel\):[\s\S]*?(?=^class )/m)[0];
    const cap = Number(receiptBlock.match(/retired_proposals: int = Field\(ge=0, le=(\d+)\)/)[1]);
    assert.equal(labels.isRestoreReceipt(restoreReceipt(REQUEST_ID, { retired_proposals: cap })), true);
    assert.equal(labels.isRestoreReceipt(restoreReceipt(REQUEST_ID, { retired_proposals: cap + 1 })), false);
  });
});

describe('执行恢复的结果分类', () => {
  it('明确未执行只有封闭表中的 4xx：繁忙与审阅不可用只在本审阅第一次请求时算', () => {
    for (const [status, code, kind, repreview] of [
      [401, undefined, 'access'],
      [403, undefined, 'access'],
      [404, undefined, 'refused', false],
      [422, undefined, 'refused', true],
      [413, 'BASELINE_LIMIT_EXCEEDED', 'refused', true],
      [404, 'RESTORE_REVIEW_NOT_FOUND', 'refused', true],
      [409, 'RESTORE_REVIEW_STALE', 'refused', true],
      [413, 'RESTORE_PROPOSAL_LIMIT_EXCEEDED', 'refused', true],
      [422, 'RESTORE_PLAN_INVALID', 'refused', false],
      [409, 'RESTORE_REVIEW_UNUSABLE', 'refused', true],
      [409, 'BASELINE_BUSY', 'busy'],
    ]) {
      const described = classify(status, code);
      assert.equal(described.kind, kind, `${status} ${code}`);
      if (kind === 'refused') assert.equal(described.repreview, repreview, `${status} ${code}`);
    }
    // 非首次请求（第一次繁忙后再次确认）：繁忙与审阅不可用都不能证明这次没有执行。
    assert.equal(classify(409, 'BASELINE_BUSY', 2).kind, 'unknown');
    assert.equal(classify(409, 'RESTORE_REVIEW_UNUSABLE', 2).kind, 'unknown');
    assert.equal(classify(409, 'RESTORE_REVIEW_STALE', 2).kind, 'refused');
    assert.equal(classify(401, undefined, 2).kind, 'access');
  });

  it('其余一切都是结果未确认：任何 5xx、冲突、未列出的代码或状态、代码与状态不配对、连接中断', () => {
    for (const [status, code] of [
      [409, 'RESTORE_REQUEST_CONFLICT'],
      [507, 'RESTORE_STORAGE_FULL'],
      [500, 'RESTORE_APPLY_INVALID'],
      [500, 'RESTORE_APPLY_FAILED'],
      [500, 'RESTORE_OUTCOME_UNKNOWN'],
      [500, 'RESTORE_MAP_INVALID'],
      [500, 'RESTORE_SCHEMA_UNSUPPORTED'],
      [500, undefined],
      [502, undefined],
      [429, undefined],
      [409, 'SOMETHING_NEW'],
      [404, 'QUICK_SNAPSHOT_NOT_FOUND'],
      [500, 'RESTORE_REVIEW_STALE'],
      [503, 'BASELINE_BUSY'],
      [409, 'BASELINE_LIMIT_EXCEEDED'],
      [403, 'ADMIN_REQUIRED'],
      [401, 'RESTORE_REVIEW_STALE'],
      [400, undefined],
    ])
      assert.equal(classify(status, code).kind, 'unknown', `${status} ${code}`);
    const transport = labels.describeApplyFailure(new TypeError('Failed to fetch'), { attempt: 1 });
    assert.deepEqual(transport, { kind: 'unknown', message: '连接中断或无法读取服务器响应。' });
    // useApi 对无法解析的成功响应抛出不带状态的错误：同样是结果未确认，且不显示浏览器原始错误文字。
    const unreadable = labels.describeApplyFailure(new Error('服务器返回非 JSON 格式: <html>'), { attempt: 1 });
    assert.deepEqual(unreadable, { kind: 'unknown', message: '连接中断或无法读取服务器响应。' });
  });

  it('每类结果写明是否执行与下一步；结果未确认时只引述服务器说明，不读成未执行', () => {
    const message = (status, code, attempt) => classify(status, code, attempt).message;
    assert.equal(
      message(409, 'BASELINE_BUSY'),
      '服务器说明。未执行恢复，页面不会自动重试；审阅仍在有效期内时可以再次确认恢复（沿用同一请求编号）。',
    );
    assert.equal(message(409, 'RESTORE_REVIEW_STALE'), '服务器说明。未执行恢复，页面不会自动重试。');
    assert.equal(message(422), '服务器说明。未执行恢复，页面不会自动重试。');
    assert.equal(message(404), '项目不存在或已进入回收站，未执行恢复。');
    assert.equal(
      message(413, 'RESTORE_PROPOSAL_LIMIT_EXCEEDED'),
      '服务器说明。未执行恢复，页面不会自动重试；重新预览后可以先作废过期超过 2 小时的提案。',
    );
    assert.equal(
      message(422, 'RESTORE_PLAN_INVALID'),
      '服务器说明。未执行恢复；原因不是暂时繁忙，页面不会自动重试，也没有强制恢复的途径。',
    );
    assert.equal(message(500, 'RESTORE_APPLY_FAILED'), '服务器返回 500：服务器说明。');
    assert.equal(message(409, 'BASELINE_BUSY', 2), '服务器返回 409：服务器说明。');
    // 网关返回空响应体时 useApi 的错误说明为空字符串：以「请求失败」代替。
    assert.equal(
      labels.describeApplyFailure({ status: 502, message: '' }, { attempt: 1 }).message,
      '服务器返回 502：请求失败。',
    );
  });

  it('结果查询：只有服务器写明没有完成记录（RESTORE_REQUEST_NOT_FOUND）才算未提交，并原样显示其说明', () => {
    const text = '没有找到这次恢复的完成记录（未提交或不属于当前管理员）；请勿自动重试，需要时请重新预览后再确认';
    assert.deepEqual(labels.describeOutcomeLookupFailure(failure(404, 'RESTORE_REQUEST_NOT_FOUND', text)), {
      kind: 'not_committed',
      message: text,
    });
    assert.equal(labels.describeOutcomeLookupFailure(failure(401)).kind, 'access');
    assert.equal(labels.describeOutcomeLookupFailure(failure(403)).kind, 'access');
    for (const [status, code] of [
      [404, undefined],
      [409, 'BASELINE_BUSY'],
      [500, undefined],
      [502, undefined],
      [404, 'QUICK_SNAPSHOT_NOT_FOUND'],
      [410, 'RESTORE_REQUEST_NOT_FOUND'],
    ])
      assert.equal(labels.describeOutcomeLookupFailure(failure(status, code)).kind, 'unknown', `${status} ${code}`);
    assert.equal(
      labels.describeOutcomeLookupFailure(failure(409, 'BASELINE_BUSY')).message,
      '查询未完成（服务器返回 409：服务器说明）。恢复结果仍未确认，可以稍后再次查询；也可以重新加载页面，之后在恢复回执中查看。',
    );
    assert.equal(
      labels.describeOutcomeLookupFailure(new TypeError('Failed to fetch')).message,
      '查询未完成（连接中断或无法读取服务器响应）。恢复结果仍未确认，可以稍后再次查询；也可以重新加载页面，之后在恢复回执中查看。',
    );
  });

  it('封闭表中的错误代码与状态与后端定义一致', () => {
    const sources = [
      read('../../backend/src/services/design_restore_apply_service.py'),
      read('../../backend/src/services/design_restore_plan.py'),
      read('../../backend/src/services/design_restore_receipt_service.py'),
      read('../../backend/src/services/design_quick_safety_service.py'),
      read('../../backend/src/routers/design_baselines.py'),
    ].join('\n');
    const statuses = (code) => [
      ...new Set([...sources.matchAll(new RegExp(`"${code}",\\s*(\\d{3})`, 'g'))].map((match) => Number(match[1]))),
    ];
    for (const [code, status] of [
      ['RESTORE_REVIEW_NOT_FOUND', 404],
      ['RESTORE_REVIEW_UNUSABLE', 409],
      ['RESTORE_REVIEW_STALE', 409],
      ['RESTORE_REQUEST_CONFLICT', 409],
      ['BASELINE_BUSY', 409],
      ['RESTORE_PROPOSAL_LIMIT_EXCEEDED', 413],
      ['BASELINE_LIMIT_EXCEEDED', 413],
      ['RESTORE_PLAN_INVALID', 422],
      ['RESTORE_STORAGE_FULL', 507],
      ['RESTORE_APPLY_FAILED', 500],
      ['RESTORE_OUTCOME_UNKNOWN', 500],
      ['RESTORE_REQUEST_NOT_FOUND', 404],
      ['QUICK_SAFETY_UNCONFIGURED', 409],
      ['QUICK_SAFETY_PROTECTION_LIMIT', 409],
      ['QUICK_SAFETY_ACCOUNTING_UNAVAILABLE', 409],
    ])
      assert.deepEqual(statuses(code), [status], code);
    // 控制请求格式错误是不带代码的 422（RESTORE_APPLY_SUFFIX 的拒绝说明）。
    assert.match(sources, /RESTORE_APPLY_SUFFIX: "恢复确认请求格式不正确，请检查审阅编号、确认凭据和请求编号"/);
  });
});

describe('恢复改写的项目基本信息', () => {
  it('十个字段与服务器 PROJECT_RESTORE_COLUMNS 同序，名称与项目信息页一致', () => {
    const plan = read('../../backend/src/services/design_restore_plan.py');
    const columns = [...plan.match(/^PROJECT_RESTORE_COLUMNS = \(([\s\S]*?)\)$/m)[1].matchAll(/"([a-z_]+)"/g)].map(
      (match) => match[1],
    );
    assert.equal(columns.length, 10);
    assert.deepEqual(Object.keys(labels.RESTORE_PROJECT_FIELD_LABELS), columns);
    const info = read('../src/components/ProjectInfoTab.vue');
    for (const [key, label] of Object.entries(labels.RESTORE_PROJECT_FIELD_LABELS))
      assert.match(info, new RegExp(`<el-form-item label="${label}">[\\s\\S]{0,120}?v-model="form\\.${key}"`), key);
  });
});
